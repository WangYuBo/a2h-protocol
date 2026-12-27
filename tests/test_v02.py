"""Tests for the signed a2h/0.2 format and verifiable authorization receipts."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

from jsonschema import Draft202012Validator

from a2h import ProtocolError
from a2h.cli import main
from a2h.schema import schema_root
from a2h.v02 import (
    PROTOCOL,
    authorization_subject,
    canonical_json,
    canonical_line,
    issue_authorization,
    load_trust,
    sign_row,
    trust_fingerprint,
    validate_v02_intent,
    verify_v02,
)
from v02_helpers import (
    CANDIDATE_AGENT,
    RECRUITER_AGENT,
    build_v02_happy_path,
    make_authorization,
    make_keyring,
    parse_log_bodies,
    rebuild_log_from_bodies,
)


def expect_code(test_case: unittest.TestCase, fn, code: str) -> ProtocolError:
    with test_case.assertRaises(ProtocolError) as caught:
        fn()
    test_case.assertEqual(caught.exception.code, code, str(caught.exception))
    return caught.exception


class V02SchemaTests(unittest.TestCase):
    def test_every_v02_schema_is_valid_draft_2020_12(self) -> None:
        root = schema_root() / "v0.2"
        files = sorted(root.rglob("*.schema.json"))
        self.assertEqual(len(files), 4 + 11)
        for path in files:
            with self.subTest(schema=str(path.relative_to(root))):
                schema = json.loads(path.read_text(encoding="utf-8"))
                Draft202012Validator.check_schema(schema)

    def test_payload_schema_files_match_message_types(self) -> None:
        from a2h.constants import MESSAGE_TYPES

        payload_dir = schema_root() / "v0.2" / "payloads"
        files = {
            path.name[: -len(".schema.json")]
            for path in payload_dir.glob("*.schema.json")
        }
        self.assertEqual(files, set(MESSAGE_TYPES))

    def test_row_schema_type_enum_matches_message_types(self) -> None:
        from a2h.constants import MESSAGE_TYPES

        row = json.loads(
            (schema_root() / "v0.2" / "row.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            set(row["$defs"]["body"]["properties"]["type"]["enum"]),
            set(MESSAGE_TYPES),
        )
        self.assertEqual(
            row["$defs"]["body"]["properties"]["protocol"]["const"], PROTOCOL
        )

    def test_v02_intent_accepts_protocol_and_rejects_v01(self) -> None:
        job = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/intents/recruiter-job.json")
            .read_text(encoding="utf-8")
        )
        job["protocol"] = PROTOCOL
        validate_v02_intent(job)
        job["protocol"] = "a2h/0.1"
        expect_code(self, lambda: validate_v02_intent(job), "schema_invalid")


class V02HappyPathTests(unittest.TestCase):
    def setUp(self) -> None:
        self.log, self.trust, self.keyring = build_v02_happy_path()

    def test_happy_path_verifies_offline(self) -> None:
        summary = verify_v02(self.log, self.trust)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["protocol"], PROTOCOL)
        self.assertEqual(summary["session_count"], 1)
        self.assertEqual(summary["message_count"], 15)
        self.assertEqual(summary["duplicates"], 0)
        self.assertEqual(len(summary["authorizations"]), 4)
        self.assertEqual(
            [item["mode"] for item in summary["authorizations"]],
            ["policy", "human", "human", "human"],
        )
        self.assertEqual(
            {item["receipt_id"] for item in summary["authorizations"]},
            {"rcpt_msg_004", "rcpt_msg_006", "rcpt_msg_011", "rcpt_msg_012"},
        )
        self.assertEqual(
            summary["trust_sha256"], trust_fingerprint(self.trust)
        )
        session = next(iter(summary["sessions"].values()))
        self.assertEqual(session["state"], "closed")

    def test_trust_fingerprint_is_pinned(self) -> None:
        fingerprint = trust_fingerprint(self.trust)
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(
            verify_v02(self.log, self.trust, trust_sha256=fingerprint)["ok"], True
        )
        expect_code(
            self,
            lambda: verify_v02(self.log, self.trust, trust_sha256="0" * 64),
            "trust_fingerprint_mismatch",
        )

    def test_trust_accepts_json_text_and_bytes(self) -> None:
        text = json.dumps(self.trust)
        self.assertTrue(verify_v02(self.log, text)["ok"])
        self.assertTrue(verify_v02(self.log, text.encode("utf-8"))["ok"])

    def test_authorization_subject_excludes_receipt(self) -> None:
        body = parse_log_bodies(self.log)[3]
        subject = authorization_subject(body)
        self.assertEqual(subject["action"], "disclosure.respond")
        self.assertEqual(subject["grant"]["purpose"], "matching")


class V02MessageSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.log, self.trust, self.keyring = build_v02_happy_path()
        self.bodies = parse_log_bodies(self.log)

    def test_tampered_message_payload_fails_signature(self) -> None:
        lines = self.log.splitlines()
        row = json.loads(lines[-1])
        row["body"]["payload"]["reason_code"] = "hired"
        lines[-1] = canonical_line(row)
        tampered = "\n".join(lines) + "\n"
        expect_code(
            self, lambda: verify_v02(tampered, self.trust), "v02_invalid_signature"
        )

    def test_message_signed_with_wrong_key_use_is_rejected(self) -> None:
        lines = self.log.splitlines()
        row = json.loads(lines[0])
        sender = row["body"]["from"]["agent_id"]
        kid, private_pem = self.keyring[(sender, "human")]
        lines[0] = canonical_line(
            sign_row(row["body"], private_key=private_pem, kid=kid)
        )
        tampered = "\n".join(lines) + "\n"
        expect_code(
            self, lambda: verify_v02(tampered, self.trust), "v02_key_use_mismatch"
        )

    def test_prev_hash_chain_mismatch_is_rejected(self) -> None:
        lines = self.log.splitlines()
        row = json.loads(lines[0])
        sender = row["body"]["from"]["agent_id"]
        kid, private_pem = self.keyring[(sender, "message")]
        row["body"]["prev"] = "0" * 64
        lines[0] = canonical_line(
            sign_row(row["body"], private_key=private_pem, kid=kid)
        )
        tampered = "\n".join(lines) + "\n"
        expect_code(
            self, lambda: verify_v02(tampered, self.trust), "v02_prev_mismatch"
        )

    def test_noncanonical_line_is_rejected(self) -> None:
        lines = self.log.splitlines()
        row = json.loads(lines[0])
        lines[0] = json.dumps(row, ensure_ascii=False, indent=2)
        tampered = "\n".join(lines) + "\n"
        expect_code(
            self, lambda: verify_v02(tampered, self.trust), "v02_invalid_format"
        )

    def test_missing_trailing_newline_and_blank_lines_are_rejected(self) -> None:
        expect_code(
            self, lambda: verify_v02(self.log.rstrip("\n"), self.trust), "v02_invalid_format"
        )
        expect_code(
            self, lambda: verify_v02(self.log + "\n", self.trust), "v02_invalid_format"
        )

    def test_message_trailing_data_in_transcript_replays_after_close_error(self) -> None:
        # A structurally valid but extra row after close is rejected by replay.
        extra = copy.deepcopy(self.bodies[-1])
        extra["id"] = "msg_extra"
        extra["idempotency_key"] = "idem_extra"
        rebuilt = rebuild_log_from_bodies(self.bodies + [extra], self.keyring)
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "session_closed"
        )


class V02AuthorizationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.log, self.trust, self.keyring = build_v02_happy_path()
        self.bodies = parse_log_bodies(self.log)

    def _replace_grant_authorization(self, body: dict, authorization: dict) -> None:
        body["payload"]["grant"]["authorization"] = authorization

    def test_receipt_signed_with_wrong_key_use_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        grant = body["payload"]["grant"]
        grant.pop("authorization", None)
        candidate = body["from"]["agent_id"]
        kid, private_pem = self.keyring[(candidate, "human")]
        authorization = issue_authorization(
            body,
            mode="policy",
            principal="principal:candidate-demo",
            issued_at="2026-12-25T09:09:00Z",
            expires_at="2026-12-26T09:00:00Z",
            private_key=private_pem,
            kid=kid,
            receipt_id="rcpt_wrong_key",
        )
        grant["authorization"] = authorization
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self,
            lambda: verify_v02(rebuilt, self.trust),
            "authorization_key_use_mismatch",
        )

    def test_missing_receipt_fails_schema(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        del body["payload"]["grant"]["authorization"]["receipt"]
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "schema_invalid"
        )

    def test_expired_receipt_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        grant = body["payload"]["grant"]
        grant.pop("authorization", None)
        authorization = make_authorization(
            body,
            self.keyring,
            mode="policy",
            principal="principal:candidate-demo",
            issued_at="2026-12-25T09:08:00Z",
            expires_at="2026-12-25T09:09:00Z",
            receipt_id="rcpt_expired",
        )
        grant["authorization"] = authorization
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_expired"
        )

    def test_receipt_scope_binding_mismatch_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        body["payload"]["grant"]["grant_id"] = "grant_changed"
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_mismatch"
        )

    def test_receipt_session_binding_mismatch_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        body["session_id"] = "ses_other_20261225_001"
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_mismatch"
        )

    def test_authorization_ref_mismatch_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        body["payload"]["grant"]["authorization"]["ref"] = "rcpt_other"
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_mismatch"
        )

    def test_authorization_mode_mismatch_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        body["payload"]["grant"]["authorization"]["mode"] = "human"
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_mismatch"
        )

    def test_tampered_receipt_signature_is_rejected(self) -> None:
        body = copy.deepcopy(self.bodies[3])
        signature = body["payload"]["grant"]["authorization"]["receipt"]["signature"]
        flipped = ("A" if signature[0] != "A" else "B") + signature[1:]
        body["payload"]["grant"]["authorization"]["receipt"]["signature"] = flipped
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body] + self.bodies[4:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_invalid_signature"
        )

    def test_receipt_replay_is_rejected(self) -> None:
        duplicate = copy.deepcopy(self.bodies[3])
        duplicate["id"] = "msg_004_replay"
        duplicate["idempotency_key"] = "idem_msg_004_replay"
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:4] + [duplicate], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_replayed"
        )

    def test_introduce_requires_human_authorization(self) -> None:
        body = copy.deepcopy(self.bodies[10])
        body["payload"]["authorization"]["mode"] = "policy"
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:10] + [body] + self.bodies[11:], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "schema_invalid"
        )

    def test_receipt_nonce_replay_is_rejected(self) -> None:
        # A second valid receipt with the same nonce but new receipt id and
        # a distinct subject cannot be built easily without changing the
        # transcript; verify nonce replay at the replay layer through a
        # duplicate copy using a fresh receipt_id reused nonce.
        body = copy.deepcopy(self.bodies[3])
        grant = body["payload"]["grant"]
        grant.pop("authorization", None)
        authorization = make_authorization(
            body,
            self.keyring,
            mode="policy",
            principal="principal:candidate-demo",
            issued_at="2026-12-25T09:09:00Z",
            expires_at="2026-12-26T09:00:00Z",
            receipt_id="rcpt_nonce_a",
            nonce="nonce-same",
        )
        grant["authorization"] = authorization
        duplicate = copy.deepcopy(body)
        duplicate["id"] = "msg_004_replay_nonce"
        duplicate["idempotency_key"] = "idem_msg_004_replay_nonce"
        grant2 = duplicate["payload"]["grant"]
        grant2.pop("authorization", None)
        grant2["authorization"] = make_authorization(
            duplicate,
            self.keyring,
            mode="policy",
            principal="principal:candidate-demo",
            issued_at="2026-12-25T09:09:00Z",
            expires_at="2026-12-26T09:00:00Z",
            receipt_id="rcpt_nonce_b",
            nonce="nonce-same",
        )
        rebuilt = rebuild_log_from_bodies(
            self.bodies[:3] + [body, duplicate], self.keyring
        )
        expect_code(
            self, lambda: verify_v02(rebuilt, self.trust), "authorization_replayed"
        )


class V02TrustManifestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.log, self.trust, self.keyring = build_v02_happy_path()

    def test_duplicate_key_id_is_rejected(self) -> None:
        trust = copy.deepcopy(self.trust)
        trust["agents"][CANDIDATE_AGENT]["keys"][0]["kid"] = "recruiter-message"
        expect_code(self, lambda: load_trust(trust), "v02_invalid_manifest")

    def test_duplicate_public_key_is_rejected(self) -> None:
        trust = copy.deepcopy(self.trust)
        trust["agents"][CANDIDATE_AGENT]["keys"][0]["public_key"] = (
            trust["agents"][RECRUITER_AGENT]["keys"][0]["public_key"]
        )
        expect_code(self, lambda: load_trust(trust), "v02_invalid_manifest")

    def test_invalid_manifest_schema_is_rejected(self) -> None:
        trust = copy.deepcopy(self.trust)
        trust["protocol"] = "a2h/0.1"
        expect_code(self, lambda: load_trust(trust), "schema_invalid")


class V02CanonicalTests(unittest.TestCase):
    def test_canonical_json_sorts_keys_and_keeps_unicode(self) -> None:
        self.assertEqual(
            canonical_json({"b": 1, "a": "支付"}), '{"a":"支付","b":1}'.encode("utf-8")
        )

    def test_canonical_json_rejects_floats_unsafe_ints_and_nan(self) -> None:
        for value in (1.5, float("nan"), 2**53, {1: "x"}):
            with self.subTest(value=value):
                expect_code(
                    self, lambda value=value: canonical_json(value), "v02_invalid_format"
                )


class V02ExampleTests(unittest.TestCase):
    def test_committed_example_verifies_with_pinned_fingerprint(self) -> None:
        from a2h.demo import EXAMPLES_DIR

        example_dir = EXAMPLES_DIR / "v02"
        log = (example_dir / "happy-path.jsonl").read_text(encoding="utf-8")
        trust = (example_dir / "trust.json").read_text(encoding="utf-8")
        fingerprint = trust_fingerprint(trust)
        summary = verify_v02(log, trust, trust_sha256=fingerprint)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["protocol"], PROTOCOL)
        self.assertEqual(summary["message_count"], 15)
        self.assertEqual(len(summary["authorizations"]), 4)


class V02CliTests(unittest.TestCase):
    def _run(self, *args: str) -> tuple[int, str, str]:
        stdout = io.StringIO()
        stderr = io.StringIO()
        with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
            code = main(list(args))
        return code, stdout.getvalue(), stderr.getvalue()

    def test_verify_v02_cli_success(self) -> None:
        log, trust, _ = build_v02_happy_path()
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "happy.jsonl"
            trust_path = Path(tmp) / "trust.json"
            log_path.write_text(log, encoding="utf-8")
            trust_path.write_text(json.dumps(trust), encoding="utf-8")
            code, stdout, stderr = self._run(
                "verify-v02", str(log_path), "--trust", str(trust_path)
            )
        self.assertEqual(code, 0, stderr)
        self.assertTrue(json.loads(stdout)["ok"])

    def test_verify_v02_cli_failure(self) -> None:
        log, trust, _ = build_v02_happy_path()
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "bad.jsonl"
            trust_path = Path(tmp) / "trust.json"
            log_path.write_text("not json\n", encoding="utf-8")
            trust_path.write_text(json.dumps(trust), encoding="utf-8")
            code, stdout, stderr = self._run(
                "verify-v02", str(log_path), "--trust", str(trust_path)
            )
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("v02_invalid_format", stderr)


if __name__ == "__main__":
    unittest.main()
