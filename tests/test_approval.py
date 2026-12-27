"""Tests for the reference local human-approval receipt module."""

from __future__ import annotations

import base64
import json
import stat
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from a2h.approval import (
    APPROVAL_ACTIONS,
    ApprovalSigner,
    ApprovalVerifier,
    ReceiptReplayGuard,
    VerifiedApproval,
    canonical_json,
    generate_keypair,
    load_private_key,
    load_public_key,
)
from a2h.errors import ProtocolError
from a2h.schema import validate_message

BASE = datetime(2026, 12, 25, 9, 0, 0, tzinfo=timezone.utc)


def at(minutes: int) -> str:
    return (
        (BASE + timedelta(minutes=minutes))
        .astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def envelope(
    message_type: str,
    payload: dict[str, Any],
    *,
    message_id: str = "msg_resp_001",
    sent_at: str | None = None,
    reply_to: str | None = None,
    session_id: str = "ses_001",
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "protocol": "a2h/0.1",
        "id": message_id,
        "type": message_type,
        "session_id": session_id,
        "from": {
            "agent_id": "https://agents.example/candidate/demo-01",
            "role": "candidate",
        },
        "to": {
            "agent_id": "https://agents.example/recruiter/demo-01",
            "role": "recruiter",
        },
        "sent_at": sent_at if sent_at is not None else at(5),
        "idempotency_key": f"idem_{message_id}",
        "payload": payload,
    }
    if reply_to is not None:
        message["reply_to"] = reply_to
    return message


class ApprovalTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.private_pem, cls.public_pem = generate_keypair()
        cls.signer = ApprovalSigner(cls.private_pem, key_id="approval-test")
        cls.verifier = ApprovalVerifier(cls.public_pem, key_id="approval-test")

    def assertProtocolError(
        self, code: str, func: Any, *args: Any, **kwargs: Any
    ) -> None:
        with self.assertRaises(ProtocolError) as caught:
            func(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, str(caught.exception))

    def sign(self, **overrides: Any) -> dict[str, Any]:
        params: dict[str, Any] = {
            "receipt_id": "rcpt_001",
            "session_id": "ses_001",
            "action": "disclosure.respond",
            "purpose": "matching",
            "fields": ("compensation.budget",),
            "scope": {"request_id": "req_001"},
            "issued_at": at(0),
            "expires_at": at(60),
            "approver": "principal:candidate-demo",
            "principal": "candidate:demo",
            "nonce": "nonce_001",
        }
        params.update(overrides)
        return self.signer.sign_receipt(**params)

    def verify(self, receipt: dict[str, Any], **overrides: Any) -> VerifiedApproval:
        params: dict[str, Any] = {
            "now": at(5),
            "session_id": "ses_001",
            "action": "disclosure.respond",
            "purpose": "matching",
            "fields": ("compensation.budget",),
            "scope": {"request_id": "req_001"},
        }
        params.update(overrides)
        return self.verifier.verify_receipt(receipt, **params)


class KeyHandlingTests(ApprovalTestCase):
    def test_ephemeral_keypair_pem_round_trip_with_temp_files(self) -> None:
        private_pem, public_pem = generate_keypair()
        with tempfile.TemporaryDirectory() as directory:
            private_path = Path(directory) / "approval-private.pem"
            public_path = Path(directory) / "approval-public.pem"
            private_path.write_text(private_pem, encoding="ascii")
            public_path.write_text(public_pem, encoding="ascii")
            private_path.chmod(0o600)

            self.assertEqual(stat.S_IMODE(private_path.stat().st_mode), 0o600)
            private_key = load_private_key(private_path.read_bytes())
            public_key = load_public_key(public_path.read_bytes())
            self.assertEqual(private_key.public_key().public_bytes_raw(), public_key.public_bytes_raw())

            signer = ApprovalSigner(private_key, key_id="temp-key")
            verifier = ApprovalVerifier(public_key, key_id="temp-key")
            receipt = signer.sign_receipt(
                receipt_id="rcpt_temp_001",
                session_id="ses_temp",
                action="introduce.propose",
                purpose=None,
                fields=(),
                scope={"channels": ["email"]},
                issued_at=at(0),
                expires_at=at(30),
                approver="principal:demo",
                principal="demo",
            )
            verified = verifier.verify_receipt(
                receipt,
                now=at(5),
                session_id="ses_temp",
                action="introduce.propose",
                purpose=None,
                fields=(),
                scope={"channels": ["email"]},
            )
            self.assertEqual(verified.key_id, "temp-key")

    def test_invalid_keys_and_configuration_are_rejected(self) -> None:
        self.assertProtocolError("approval_invalid_key", load_private_key, "not a pem")
        self.assertProtocolError("approval_invalid_key", load_public_key, "not a pem")
        self.assertProtocolError("approval_invalid_key", load_public_key, self.private_pem)
        self.assertProtocolError("approval_invalid_key", load_private_key, self.public_pem)
        self.assertProtocolError(
            "approval_invalid_key", ApprovalSigner, self.private_pem, key_id="bad key"
        )
        self.assertProtocolError(
            "approval_invalid_key", ApprovalVerifier, self.public_pem, key_id="bad key"
        )
        self.assertProtocolError(
            "approval_invalid_config",
            ApprovalVerifier,
            self.public_pem,
            clock_skew_seconds=-1,
        )


class SigningAndVerificationTests(ApprovalTestCase):
    def test_issue_and_verify_binds_required_fields_and_round_trips_json(self) -> None:
        receipt = self.sign()
        self.assertEqual(set(receipt), {"header", "payload", "signature"})
        self.assertEqual(
            receipt["header"],
            {
                "alg": "EdDSA",
                "kid": "approval-test",
                "typ": "a2h-approval-receipt",
                "v": "0.1",
            },
        )
        payload = receipt["payload"]
        self.assertEqual(payload["receipt_id"], "rcpt_001")
        self.assertEqual(payload["session_id"], "ses_001")
        self.assertEqual(payload["action"], "disclosure.respond")
        self.assertEqual(payload["purpose"], "matching")
        self.assertEqual(payload["fields"], ["compensation.budget"])
        self.assertEqual(payload["scope"], {"request_id": "req_001"})
        self.assertEqual(payload["issued_at"], at(0))
        self.assertEqual(payload["expires_at"], at(60))
        self.assertEqual(payload["approver"], "principal:candidate-demo")
        self.assertEqual(payload["principal"], "candidate:demo")
        self.assertEqual(payload["nonce"], "nonce_001")
        self.assertIsInstance(receipt["signature"], str)
        self.assertTrue(receipt["signature"])

        wire = json.loads(json.dumps(receipt))
        verified = self.verify(wire)
        self.assertEqual(verified.receipt_id, "rcpt_001")
        self.assertEqual(verified.session_id, "ses_001")
        self.assertEqual(verified.action, "disclosure.respond")
        self.assertEqual(verified.purpose, "matching")
        self.assertEqual(verified.fields, ("compensation.budget",))
        self.assertEqual(verified.scope, {"request_id": "req_001"})
        self.assertEqual(verified.approver, "principal:candidate-demo")
        self.assertEqual(verified.principal, "candidate:demo")
        self.assertEqual(verified.issued_at, at(0))
        self.assertEqual(verified.expires_at, at(60))
        self.assertEqual(verified.nonce, "nonce_001")
        self.assertEqual(verified.key_id, "approval-test")
        self.assertEqual(verified.to_receipt(), receipt)

        # Ed25519 is deterministic, so re-issuing identical content gives the
        # same canonical signing input and signature.
        self.assertEqual(self.sign(), receipt)

    def test_auto_generated_receipt_id_and_optional_nonce(self) -> None:
        receipt = self.sign(receipt_id=None, nonce=None)
        self.assertTrue(receipt["payload"]["receipt_id"].startswith("rcpt_"))
        self.assertNotIn("nonce", receipt["payload"])
        verified = self.verify(receipt)
        self.assertEqual(verified.nonce, None)
        self.assertLessEqual(len(verified.authorization_ref), 300)

    def test_tampered_payload_or_signature_is_rejected(self) -> None:
        receipt = self.sign()

        changed_fields = json.loads(json.dumps(receipt))
        changed_fields["payload"]["fields"] = ["compensation.*"]
        self.assertProtocolError(
            "approval_invalid_signature", self.verify, changed_fields
        )

        changed_scope = json.loads(json.dumps(receipt))
        changed_scope["payload"]["scope"]["request_id"] = "req_002"
        self.assertProtocolError(
            "approval_invalid_signature", self.verify, changed_scope
        )

        changed_signature = json.loads(json.dumps(receipt))
        raw = bytearray(
            base64.urlsafe_b64decode(
                changed_signature["signature"]
                + "=" * (-len(changed_signature["signature"]) % 4)
            )
        )
        raw[0] ^= 0x01
        changed_signature["signature"] = (
            base64.urlsafe_b64encode(bytes(raw)).rstrip(b"=").decode("ascii")
        )
        self.assertProtocolError(
            "approval_invalid_signature", self.verify, changed_signature
        )

    def test_wrong_key_and_wrong_key_id_are_rejected(self) -> None:
        receipt = self.sign()
        _, other_public_pem = generate_keypair()
        other_verifier = ApprovalVerifier(other_public_pem, key_id="approval-test")
        with self.assertRaises(ProtocolError) as caught:
            other_verifier.verify_receipt(
                receipt,
                now=at(5),
                session_id="ses_001",
                action="disclosure.respond",
                purpose="matching",
                fields=("compensation.budget",),
                scope={"request_id": "req_001"},
            )
        self.assertEqual(caught.exception.code, "approval_invalid_signature")

        wrong_kid_verifier = ApprovalVerifier(self.public_pem, key_id="other-kid")
        with self.assertRaises(ProtocolError) as caught:
            wrong_kid_verifier.verify_receipt(
                receipt,
                now=at(5),
                session_id="ses_001",
                action="disclosure.respond",
                purpose="matching",
                fields=("compensation.budget",),
                scope={"request_id": "req_001"},
            )
        self.assertEqual(caught.exception.code, "approval_key_mismatch")

    def test_malformed_receipt_structure_is_rejected(self) -> None:
        receipt = self.sign()

        missing = json.loads(json.dumps(receipt))
        del missing["signature"]
        self.assertProtocolError("approval_invalid_format", self.verify, missing)

        extra = json.loads(json.dumps(receipt))
        extra["extra"] = True
        self.assertProtocolError("approval_invalid_format", self.verify, extra)

        bad_alg = json.loads(json.dumps(receipt))
        bad_alg["header"]["alg"] = "HS256"
        self.assertProtocolError("approval_invalid_format", self.verify, bad_alg)

        bad_sig = json.loads(json.dumps(receipt))
        bad_sig["signature"] = "***"
        self.assertProtocolError("approval_invalid_format", self.verify, bad_sig)

        padded_sig = json.loads(json.dumps(receipt))
        padded_sig["signature"] = receipt["signature"] + "="
        self.assertProtocolError("approval_invalid_format", self.verify, padded_sig)

    def test_signer_rejects_invalid_receipt_inputs(self) -> None:
        cases = [
            ("approval_invalid_action", {"action": "bogus.action"}),
            ("approval_invalid_purpose", {"purpose": None}),
            ("approval_invalid_purpose", {"purpose": "marketing"}),
            ("approval_invalid_fields", {"fields": ()}),
            ("approval_invalid_fields", {"fields": ("*",)}),
            ("approval_invalid_fields", {"fields": ("Skills.go",)}),
            ("approval_invalid_fields", {"fields": "compensation.budget"}),
            (
                "approval_invalid_fields",
                {"fields": ("compensation.budget", "compensation.budget")},
            ),
            ("contact_requires_introduction", {"fields": ("contact.email",)}),
            (
                "approval_invalid_scope",
                {"scope": [("request_id", "req_001")]},
            ),
            (
                "approval_invalid_scope",
                {"scope": {"request_id": ""}},
            ),
            (
                "approval_invalid_format",
                {"receipt_id": "bad id"},
            ),
            (
                "invalid_time_range",
                {"issued_at": at(10), "expires_at": at(10)},
            ),
            ("invalid_timestamp", {"issued_at": "not-a-time"}),
        ]
        for code, overrides in cases:
            with self.subTest(code=code, overrides=overrides):
                self.assertProtocolError(code, self.sign, **overrides)

        introduce_cases = [
            {},
            {"channels": []},
            {"channels": ["fax"]},
            {"channels": ["email", "email"]},
        ]
        for scope in introduce_cases:
            with self.subTest(scope=scope):
                self.assertProtocolError(
                    "approval_invalid_scope",
                    self.sign,
                    action="introduce.propose",
                    purpose=None,
                    fields=(),
                    scope=scope,
                )

        self.assertProtocolError(
            "approval_invalid_fields",
            self.sign,
            action="introduce.propose",
            purpose=None,
            fields=("skills.go",),
            scope={"channels": ["email"]},
        )
        self.assertProtocolError(
            "approval_invalid_scope",
            self.sign,
            action="disclosure.revoke",
            purpose=None,
            fields=(),
            scope={},
        )

    def test_canonical_json_is_deterministic(self) -> None:
        self.assertEqual(
            canonical_json({"b": 1, "a": [2, 3]}),
            b'{"a":[2,3],"b":1}',
        )
        first = self.sign(scope={"b": 2, "a": 1})
        second = self.sign(scope={"a": 1, "b": 2})
        self.assertEqual(first["signature"], second["signature"])


class TimeValidationTests(ApprovalTestCase):
    def test_receipt_expiry_is_inclusive_and_future_receipts_are_rejected(self) -> None:
        receipt = self.sign(issued_at=at(0), expires_at=at(60))
        self.verify(receipt, now=at(0))
        self.verify(receipt, now=at(60))
        self.verify(
            receipt,
            now=BASE + timedelta(minutes=5),
        )
        self.assertProtocolError(
            "approval_expired", self.verify, receipt, now=at(61)
        )
        self.assertProtocolError(
            "approval_not_yet_valid", self.verify, receipt, now=at(-1)
        )

    def test_clock_skew_is_configurable(self) -> None:
        receipt = self.sign(issued_at=at(0), expires_at=at(60))
        skew_verifier = ApprovalVerifier(
            self.public_pem, key_id="approval-test", clock_skew_seconds=120
        )
        skewed = skew_verifier.verify_receipt(
            receipt,
            now=at(62),
            session_id="ses_001",
            action="disclosure.respond",
            purpose="matching",
            fields=("compensation.budget",),
            scope={"request_id": "req_001"},
        )
        self.assertEqual(skewed.receipt_id, "rcpt_001")
        self.assertProtocolError(
            "approval_expired",
            skew_verifier.verify_receipt,
            receipt,
            now=at(63),
            session_id="ses_001",
            action="disclosure.respond",
            purpose="matching",
            fields=("compensation.budget",),
            scope={"request_id": "req_001"},
        )


class BindingTests(ApprovalTestCase):
    def test_cross_session_purpose_and_action_fail(self) -> None:
        receipt = self.sign()
        self.assertProtocolError(
            "approval_session_mismatch",
            self.verify,
            receipt,
            session_id="ses_other",
        )
        self.assertProtocolError(
            "approval_purpose_mismatch",
            self.verify,
            receipt,
            purpose="compliance_check",
        )
        self.assertProtocolError(
            "approval_action_mismatch",
            self.verify,
            receipt,
            action="introduce.propose",
        )

    def test_disclosure_field_scope_matching(self) -> None:
        receipt = self.sign(fields=("compensation.budget",))
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            receipt,
            fields=("compensation.budget", "compensation.expected"),
        )
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            receipt,
            fields=("compensation.*",),
        )
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            receipt,
            fields=(),
        )

        wildcard_receipt = self.sign(fields=("compensation.*",))
        verified = self.verify(
            wildcard_receipt,
            fields=("compensation.budget", "compensation.expected"),
        )
        self.assertEqual(
            verified.fields, ("compensation.*",)
        )
        self.verify(wildcard_receipt, fields=("compensation.*",))

    def test_scope_binding_and_introduce_channel_subset(self) -> None:
        receipt = self.sign(scope={"request_id": "req_001", "grant_id": "grant_001"})
        self.verify(receipt, scope={"request_id": "req_001"})
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            receipt,
            scope={"request_id": "req_002"},
        )

        introduce = self.sign(
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email", "im"]},
        )
        self.verify(
            introduce,
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        self.verify(
            introduce,
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email", "im"]},
        )
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            introduce,
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["phone"]},
        )
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            introduce,
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email", "phone"]},
        )

        respond = self.sign(
            action="introduce.respond",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        self.verify(
            respond,
            action="introduce.respond",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )

    def test_disclosure_revoke_receipt_binds_grant_id(self) -> None:
        receipt = self.sign(
            action="disclosure.revoke",
            purpose=None,
            fields=(),
            scope={"grant_id": "grant_001"},
        )
        verified = self.verify(
            receipt,
            action="disclosure.revoke",
            purpose=None,
            fields=(),
            scope={"grant_id": "grant_001"},
        )
        self.assertEqual(verified.action, "disclosure.revoke")
        self.assertProtocolError(
            "approval_scope_mismatch",
            self.verify,
            receipt,
            action="disclosure.revoke",
            purpose=None,
            fields=(),
            scope={"grant_id": "grant_002"},
        )

    def test_introduce_and_revoke_requires_expected_scope_context(self) -> None:
        introduce = self.sign(
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        with self.assertRaises(ProtocolError) as caught:
            self.verifier.verify_receipt(
                introduce,
                now=at(5),
                session_id="ses_001",
                action="introduce.propose",
                purpose=None,
                fields=(),
            )
        self.assertEqual(caught.exception.code, "approval_scope_mismatch")

        revoke = self.sign(
            action="disclosure.revoke",
            purpose=None,
            fields=(),
            scope={"grant_id": "grant_001"},
        )
        with self.assertRaises(ProtocolError) as caught:
            self.verifier.verify_receipt(
                revoke,
                now=at(5),
                session_id="ses_001",
                action="disclosure.revoke",
                purpose=None,
                fields=(),
            )
        self.assertEqual(caught.exception.code, "approval_scope_mismatch")


class ReplayTests(ApprovalTestCase):
    def test_receipt_replay_is_detected_by_guard_and_snapshot(self) -> None:
        receipt = self.sign()
        guard = ReceiptReplayGuard()
        first = self.verify(receipt, replay_guard=guard)
        self.assertEqual(first.receipt_id, "rcpt_001")
        self.assertProtocolError(
            "approval_replayed",
            self.verify,
            receipt,
            replay_guard=guard,
        )
        snapshot = guard.snapshot()
        self.assertEqual(snapshot["seen_receipts"], ["rcpt_001"])
        self.assertEqual(snapshot["seen_nonces"], ["nonce_001"])

        restored = ReceiptReplayGuard(
            seen_receipts=snapshot["seen_receipts"],
            seen_nonces=snapshot["seen_nonces"],
        )
        self.assertProtocolError(
            "approval_replayed",
            self.verify,
            receipt,
            replay_guard=restored,
        )

    def test_nonce_reuse_with_a_different_receipt_id_is_rejected(self) -> None:
        first = self.sign(receipt_id="rcpt_001", nonce="nonce_shared")
        second = self.sign(receipt_id="rcpt_002", nonce="nonce_shared")
        guard = ReceiptReplayGuard()
        self.verify(first, replay_guard=guard)
        self.assertProtocolError(
            "approval_replayed",
            self.verify,
            second,
            replay_guard=guard,
        )

    def test_failed_verification_does_not_consume_receipt(self) -> None:
        receipt = self.sign()
        guard = ReceiptReplayGuard()
        self.assertProtocolError(
            "approval_session_mismatch",
            self.verify,
            receipt,
            session_id="ses_other",
            replay_guard=guard,
        )
        self.verify(receipt, replay_guard=guard)
        self.assertProtocolError(
            "approval_replayed",
            self.verify,
            receipt,
            replay_guard=guard,
        )

    def test_replay_guard_consume_is_directly_testable(self) -> None:
        guard = ReceiptReplayGuard()
        guard.consume("rcpt_a", "nonce_a")
        self.assertProtocolError(
            "approval_replayed", guard.consume, "rcpt_a", "nonce_b"
        )
        self.assertProtocolError(
            "approval_replayed", guard.consume, "rcpt_b", "nonce_a"
        )
        # Failed consume attempts must not partially record the other key.
        guard.consume("rcpt_b", "nonce_b")


class AuthorizationRefTests(ApprovalTestCase):
    def test_verified_receipt_generates_local_authorization_ref(self) -> None:
        receipt = self.sign()
        verified = self.verify(receipt)
        self.assertEqual(verified.authorization_ref, "approval:rcpt_001")
        self.assertLessEqual(len(verified.authorization_ref), 300)
        self.assertEqual(
            verified.authorization(),
            {"mode": "human", "ref": "approval:rcpt_001"},
        )

        respond_payload = {
            "request_id": "req_001",
            "decision": "grant",
            "grant": {
                "grant_id": "grant_001",
                "fields": ["compensation.budget"],
                "purpose": "matching",
                "expires_at": at(60),
                "authorization": verified.authorization(),
            },
        }
        validate_message(
            envelope(
                "disclosure.respond",
                respond_payload,
                reply_to="msg_req_001",
            )
        )

    def test_introduce_receipt_generates_human_authorization(self) -> None:
        receipt = self.sign(
            receipt_id="rcpt_intro_001",
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        verified = self.verify(
            receipt,
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        self.assertEqual(verified.authorization_ref, "approval:rcpt_intro_001")
        payload = {
            "channels": ["email"],
            "expires_at": at(60),
            "authorization": verified.authorization(),
            "message": "Principal approved exchanging email.",
        }
        validate_message(envelope("introduce.propose", payload))

    def test_verified_approval_cannot_be_constructed_directly(self) -> None:
        with self.assertRaises(TypeError):
            VerifiedApproval({}, {}, _token=object())

    def test_supported_actions_cover_human_protocol_actions(self) -> None:
        required = {
            "disclosure.respond",
            "introduce.propose",
            "introduce.respond",
            "disclosure.revoke",
        }
        self.assertTrue(required <= set(APPROVAL_ACTIONS))


if __name__ == "__main__":
    unittest.main()
