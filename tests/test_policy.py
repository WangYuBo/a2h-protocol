"""Tests for the reference pre-send disclosure policy checker."""

from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone
from typing import Any

from a2h.approval import (
    ApprovalSigner,
    ApprovalVerifier,
    ReceiptReplayGuard,
    VerifiedApproval,
    generate_keypair,
)
from a2h.constants import CONTACT_NAMESPACE, HUMAN_ONLY_NAMESPACES
from a2h.errors import ProtocolError
from a2h.policy import (
    Decision,
    DisclosurePolicy,
    PolicyChecker,
    PolicyRequest,
    Sensitivity,
)
from a2h.schema import validate_message

BASE = datetime(2026, 12, 25, 9, 0, 0, tzinfo=timezone.utc)


def at(minutes: int) -> str:
    return (
        (BASE + timedelta(minutes=minutes))
        .astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )


def make_request(
    fields: tuple[str, ...] = ("skills.*",),
    *,
    purpose: str = "matching",
    sent_at: str | None = None,
    expires_at: str | None = None,
    request_id: str = "req_001",
    session_id: str | None = "ses_001",
) -> PolicyRequest:
    return PolicyRequest(
        fields=tuple(fields),
        purpose=purpose,
        expires_at=expires_at if expires_at is not None else at(120),
        sent_at=sent_at if sent_at is not None else at(0),
        request_id=request_id,
        session_id=session_id,
    )


def respond_envelope(
    payload: dict[str, Any],
    *,
    sent_at: str | None = None,
    session_id: str = "ses_001",
) -> dict[str, Any]:
    return {
        "protocol": "a2h/0.1",
        "id": "msg_resp_001",
        "type": "disclosure.respond",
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
        "idempotency_key": "idem_resp_001",
        "reply_to": "msg_req_001",
        "payload": payload,
    }


class PolicyTestCase(unittest.TestCase):
    def assertProtocolError(self, code: str, func: Any, *args: Any, **kwargs: Any) -> None:
        with self.assertRaises(ProtocolError) as caught:
            func(*args, **kwargs)
        self.assertEqual(caught.exception.code, code, str(caught.exception))


class AutoGrantTests(PolicyTestCase):
    def test_skills_fields_auto_granted_with_policy_authorization(self) -> None:
        checker = PolicyChecker()
        request = make_request(
            ("skills.*", "experience.payments", "availability.start_date")
        )
        decision = checker.evaluate(request, now=at(5))

        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.authorization_mode, "policy")
        self.assertEqual(decision.authorization_ref, "policy:reference-v0.1")
        self.assertEqual(decision.suggested_fields, request.fields)
        self.assertEqual(decision.suggested_expires_at, at(120))
        self.assertGreater(
            datetime.fromisoformat(decision.suggested_expires_at.replace("Z", "+00:00")),
            datetime.fromisoformat(at(5).replace("Z", "+00:00")),
        )
        self.assertIn("auto_approved", decision.reason_codes)
        self.assertEqual(decision.human_required_fields, ())
        self.assertIn("broad_wildcard", decision.warning_codes)

        payload = decision.to_disclosure_response_payload(
            "req_001", grant_id="grant_001"
        )
        self.assertEqual(payload["decision"], "grant")
        self.assertEqual(payload["grant"]["authorization"]["mode"], "policy")
        self.assertEqual(payload["grant"]["fields"], list(request.fields))
        validate_message(respond_envelope(payload))

    def test_narrowed_grant_can_be_checked_against_request(self) -> None:
        checker = PolicyChecker()
        request = make_request(("experience.*", "skills.go"))
        decision = checker.evaluate_grant(
            request,
            fields=("experience.payments", "skills.go"),
            expires_at=at(60),
            now=at(5),
        )

        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.suggested_fields, ("experience.payments", "skills.go"))
        self.assertEqual(decision.suggested_expires_at, at(60))
        self.assertIn("broad_wildcard", decision.warning_codes)

    def test_narrowed_grant_cannot_exceed_request(self) -> None:
        checker = PolicyChecker()
        request = make_request(("skills.go",))
        decision = checker.evaluate_grant(
            request,
            fields=("skills.*",),
            expires_at=at(60),
            now=at(5),
        )
        self.assertEqual(decision.decision, Decision.DENY)
        self.assertIn("grant_exceeds_request", decision.reason_codes)
        self.assertEqual(decision.suggested_fields, ())

    def test_public_internal_and_default_sensitivity_are_configurable(self) -> None:
        policy = DisclosurePolicy(
            purpose_rules={"matching": ("skills.*", "availability.*", "health.*")},
            auto_approve=("skills.*", "availability.*"),
            namespace_sensitivity={
                "skills": Sensitivity.PUBLIC,
                "availability": Sensitivity.INTERNAL,
            },
            default_sensitivity=Sensitivity.SENSITIVE,
        )
        checker = PolicyChecker(policy)
        self.assertEqual(checker.sensitivity_of("skills.go"), Sensitivity.PUBLIC)
        self.assertEqual(
            checker.sensitivity_of("availability.start_date"), Sensitivity.INTERNAL
        )
        self.assertEqual(checker.sensitivity_of("health.status"), Sensitivity.SENSITIVE)

        granted = checker.evaluate(
            make_request(("skills.go", "availability.start_date")), now=at(5)
        )
        self.assertEqual(granted.decision, Decision.GRANT)
        self.assertEqual(granted.authorization_mode, "policy")

        # Unknown namespaces use the fail-closed default sensitivity.
        health = checker.evaluate(make_request(("health.status",)), now=at(5))
        self.assertEqual(health.decision, Decision.REQUIRES_HUMAN)
        self.assertIn("sensitive_level_requires_human", health.reason_codes)
        self.assertEqual(health.human_required_fields, ("health.status",))

        # Explicitly lowering the configured default to internal lets listed
        # internal namespaces be auto-approved when they are whitelisted.
        internal_policy = DisclosurePolicy(
            purpose_rules={"matching": ("health.*",)},
            auto_approve=("health.*",),
            namespace_sensitivity={"health": Sensitivity.INTERNAL},
            default_sensitivity=Sensitivity.SENSITIVE,
        )
        health_auto = PolicyChecker(internal_policy).evaluate(
            make_request(("health.status",)), now=at(5)
        )
        self.assertEqual(health_auto.decision, Decision.GRANT)

    def test_request_can_be_built_from_disclosure_request_message(self) -> None:
        message = {
            "protocol": "a2h/0.1",
            "id": "msg_req_001",
            "type": "disclosure.request",
            "session_id": "ses_001",
            "from": {
                "agent_id": "https://agents.example/recruiter/demo-01",
                "role": "recruiter",
            },
            "to": {
                "agent_id": "https://agents.example/candidate/demo-01",
                "role": "candidate",
            },
            "sent_at": at(0),
            "idempotency_key": "idem_req_001",
            "payload": {
                "request_id": "req_001",
                "fields": [
                    "skills.*",
                    "experience.*",
                    "availability.start_date",
                ],
                "purpose": "matching",
                "reason": "评估技能、经验与到岗时间是否匹配岗位。",
                "expires_at": at(120),
            },
        }
        request = PolicyRequest.from_message(message)
        self.assertEqual(request.request_id, "req_001")
        self.assertEqual(request.session_id, "ses_001")
        decision = PolicyChecker().evaluate(request, now=at(5))
        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.suggested_expires_at, at(120))


class ProtocolGuardTests(PolicyTestCase):
    def test_identity_and_compensation_always_require_human(self) -> None:
        checker = PolicyChecker()
        cases = {
            "identity.name": "compliance_check",
            "compensation.budget": "matching",
        }
        for field, purpose in cases.items():
            with self.subTest(field=field):
                decision = checker.evaluate(
                    make_request((field,), purpose=purpose), now=at(5)
                )
                self.assertEqual(decision.decision, Decision.REQUIRES_HUMAN)
                self.assertIn(
                    "sensitive_field_requires_human", decision.reason_codes
                )
                self.assertIn(
                    "human_authorization_required", decision.reason_codes
                )
                self.assertEqual(decision.human_required_fields, (field,))
                self.assertEqual(decision.suggested_fields, (field,))
                self.assertEqual(decision.authorization_mode, "human")
                self.assertIsNone(decision.authorization_ref)
                self.assertProtocolError(
                    "human_authorization_required",
                    decision.to_disclosure_response_payload,
                    "req_001",
                )

        self.assertIn("identity", HUMAN_ONLY_NAMESPACES)
        self.assertIn("compensation", HUMAN_ONLY_NAMESPACES)

    def test_policy_configuration_cannot_weaken_protocol_human_only_guard(self) -> None:
        policy = DisclosurePolicy(
            auto_approve=("identity.*", "compensation.*"),
            namespace_sensitivity={
                "identity": Sensitivity.PUBLIC,
                "compensation": Sensitivity.PUBLIC,
            },
        )
        checker = PolicyChecker(policy)
        for field, purpose in (
            ("identity.name", "compliance_check"),
            ("compensation.budget", "matching"),
        ):
            with self.subTest(field=field):
                decision = checker.evaluate(
                    make_request((field,), purpose=purpose), now=at(5)
                )
                self.assertEqual(decision.decision, Decision.REQUIRES_HUMAN)
                self.assertIn(
                    "sensitive_field_requires_human", decision.reason_codes
                )

    def test_contact_namespace_is_always_denied(self) -> None:
        policy = DisclosurePolicy(
            auto_approve=("contact.*",),
            namespace_sensitivity={"contact": Sensitivity.PUBLIC},
            purpose_rules={"matching": ("skills.*", "contact.*")},
        )
        checker = PolicyChecker(policy)
        for field in ("contact", "contact.*", "contact.email"):
            with self.subTest(field=field):
                self.assertEqual(CONTACT_NAMESPACE, "contact")
                decision = checker.evaluate(
                    make_request((field,)), now=at(5)
                )
                self.assertEqual(decision.decision, Decision.DENY)
                self.assertIn(
                    "contact_requires_introduction", decision.reason_codes
                )
                self.assertEqual(decision.suggested_fields, ())
                payload = decision.to_disclosure_response_payload("req_001")
                self.assertEqual(payload["decision"], "deny")
                self.assertEqual(payload["reason_code"], "policy")
                self.assertNotIn("grant", payload)
                validate_message(respond_envelope(payload))

        narrowed = checker.evaluate_grant(
            make_request(("skills.go",)),
            fields=("contact.email",),
            expires_at=at(60),
            now=at(5),
        )
        self.assertEqual(narrowed.decision, Decision.DENY)
        self.assertIn("contact_requires_introduction", narrowed.reason_codes)

    def test_purpose_relevance_and_known_purpose_are_enforced(self) -> None:
        checker = PolicyChecker()
        irrelevant = checker.evaluate(
            make_request(("compensation.budget",), purpose="interview_coordination"),
            now=at(5),
        )
        self.assertEqual(irrelevant.decision, Decision.DENY)
        self.assertIn("purpose_not_relevant", irrelevant.reason_codes)
        self.assertEqual(
            irrelevant.to_disclosure_response_payload("req_001")["reason_code"],
            "not_needed",
        )

        irrelevant_skills = checker.evaluate(
            make_request(("skills.go",), purpose="offer_discussion"), now=at(5)
        )
        self.assertEqual(irrelevant_skills.decision, Decision.DENY)
        self.assertIn("purpose_not_relevant", irrelevant_skills.reason_codes)

        unknown = checker.evaluate(
            make_request(("skills.go",), purpose="marketing"), now=at(5)
        )
        self.assertEqual(unknown.decision, Decision.DENY)
        self.assertIn("purpose_not_allowed", unknown.reason_codes)

    def test_outside_auto_approve_whitelist_is_denied(self) -> None:
        policy = DisclosurePolicy(
            purpose_rules={"matching": ("skills.*", "experience.*")},
            auto_approve=("skills.*",),
            namespace_sensitivity={
                "skills": Sensitivity.INTERNAL,
                "experience": Sensitivity.INTERNAL,
            },
        )
        checker = PolicyChecker(policy)
        denied = checker.evaluate(make_request(("experience.payments",)), now=at(5))
        self.assertEqual(denied.decision, Decision.DENY)
        self.assertIn("outside_auto_approve", denied.reason_codes)
        self.assertEqual(denied.suggested_fields, ())
        payload = denied.to_disclosure_response_payload("req_001")
        self.assertEqual(payload["decision"], "deny")
        self.assertEqual(payload["reason_code"], "outside_mandate")
        validate_message(respond_envelope(payload))

        control = checker.evaluate(make_request(("skills.go",)), now=at(5))
        self.assertEqual(control.decision, Decision.GRANT)

    def test_local_human_only_namespace_requires_human(self) -> None:
        policy = DisclosurePolicy(
            purpose_rules={"matching": ("health.*",)},
            auto_approve=("health.*",),
            namespace_sensitivity={"health": Sensitivity.INTERNAL},
            extra_human_only_namespaces=("health",),
        )
        decision = PolicyChecker(policy).evaluate(
            make_request(("health.status",)), now=at(5)
        )
        self.assertEqual(decision.decision, Decision.REQUIRES_HUMAN)
        self.assertIn("sensitive_field_requires_human", decision.reason_codes)
        self.assertIn("health", policy.human_only_namespaces)

    def test_invalid_policy_configuration_raises(self) -> None:
        self.assertProtocolError(
            "policy_invalid",
            DisclosurePolicy,
            purpose_rules={"unknown": ("skills.*",)},
        )
        self.assertProtocolError(
            "policy_invalid",
            DisclosurePolicy,
            auto_approve=("*",),
        )
        self.assertProtocolError(
            "policy_invalid",
            DisclosurePolicy,
            max_request_ttl_seconds=0,
        )
        self.assertProtocolError(
            "policy_invalid",
            DisclosurePolicy,
            purpose_rules={"matching": ("Skills.*",)},
        )


class TtlAndTimingTests(PolicyTestCase):
    def test_request_ttl_over_policy_limit_is_denied(self) -> None:
        policy = DisclosurePolicy(
            max_request_ttl_seconds=3600, max_grant_ttl_seconds=1800
        )
        decision = PolicyChecker(policy).evaluate(
            make_request(("skills.go",), sent_at=at(0), expires_at=at(120)),
            now=at(5),
        )
        self.assertEqual(decision.decision, Decision.DENY)
        self.assertIn("ttl_exceeds_policy", decision.reason_codes)

    def test_protocol_time_relations_for_requests(self) -> None:
        checker = PolicyChecker()
        not_after = checker.evaluate(
            make_request(("skills.go",), sent_at=at(10), expires_at=at(10)),
            now=at(10),
        )
        self.assertEqual(not_after.decision, Decision.DENY)
        self.assertIn("invalid_time_range", not_after.reason_codes)

        expired = checker.evaluate(
            make_request(("skills.go",), sent_at=at(0), expires_at=at(60)),
            now=at(61),
        )
        self.assertEqual(expired.decision, Decision.DENY)
        self.assertIn("request_expired", expired.reason_codes)

        predates = checker.evaluate(
            make_request(("skills.go",), sent_at=at(10), expires_at=at(60)),
            now=at(5),
        )
        self.assertEqual(predates.decision, Decision.DENY)
        self.assertIn("causal_time", predates.reason_codes)

    def test_suggested_grant_ttl_is_capped_by_policy(self) -> None:
        policy = DisclosurePolicy(
            max_request_ttl_seconds=86400, max_grant_ttl_seconds=3600
        )
        decision = PolicyChecker(policy).evaluate(
            make_request(("skills.go",), sent_at=at(0), expires_at=at(120)),
            now=at(5),
        )
        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.suggested_expires_at, at(65))
        self.assertIn("ttl_capped", decision.warning_codes)

    def test_proposed_grant_expiry_is_checked_against_all_limits(self) -> None:
        policy = DisclosurePolicy(
            max_request_ttl_seconds=86400, max_grant_ttl_seconds=3600
        )
        checker = PolicyChecker(policy)
        request = make_request(("skills.go",), sent_at=at(0), expires_at=at(120))

        ok = checker.evaluate_grant(
            request,
            fields=("skills.go",),
            expires_at=at(65),
            now=at(5),
        )
        self.assertEqual(ok.decision, Decision.GRANT)
        self.assertEqual(ok.suggested_expires_at, at(65))

        too_long = checker.evaluate_grant(
            request,
            fields=("skills.go",),
            expires_at=at(66),
            now=at(5),
        )
        self.assertEqual(too_long.decision, Decision.DENY)
        self.assertIn("ttl_exceeds_policy", too_long.reason_codes)

        beyond_request = checker.evaluate_grant(
            request,
            fields=("skills.go",),
            expires_at=at(121),
            now=at(5),
        )
        self.assertEqual(beyond_request.decision, Decision.DENY)
        self.assertIn("grant_exceeds_request", beyond_request.reason_codes)

        not_future = checker.evaluate_grant(
            request,
            fields=("skills.go",),
            expires_at=at(5),
            now=at(5),
        )
        self.assertEqual(not_future.decision, Decision.DENY)
        self.assertIn("invalid_time_range", not_future.reason_codes)

    def test_no_grant_window_at_request_expiry(self) -> None:
        decision = PolicyChecker().evaluate(
            make_request(("skills.go",), sent_at=at(0), expires_at=at(60)),
            now=at(60),
        )
        self.assertEqual(decision.decision, Decision.DENY)
        self.assertIn("invalid_time_range", decision.reason_codes)


class WildcardWarningTests(PolicyTestCase):
    def test_namespace_wildcard_emits_broad_warning_but_can_grant(self) -> None:
        decision = PolicyChecker().evaluate(
            make_request(("skills.*",)), now=at(5)
        )
        self.assertEqual(decision.decision, Decision.GRANT)
        broad = [issue for issue in decision.warnings if issue.code == "broad_wildcard"]
        self.assertEqual(len(broad), 1)
        self.assertEqual(broad[0].field, "skills.*")

    def test_nested_wildcard_warns_and_wide_prefix_configuration_broadens(self) -> None:
        request = make_request(("experience.payments.*",))
        default = PolicyChecker().evaluate(request, now=at(5))
        self.assertEqual(default.decision, Decision.GRANT)
        self.assertIn("wildcard_selector", default.warning_codes)
        self.assertNotIn("broad_wildcard", default.warning_codes)

        wide_policy = DisclosurePolicy(wide_wildcard_prefixes=("experience",))
        wide = PolicyChecker(wide_policy).evaluate(request, now=at(5))
        self.assertEqual(wide.decision, Decision.GRANT)
        self.assertIn("broad_wildcard", wide.warning_codes)

    def test_root_wildcard_is_denied_with_warning_not_silently_granted(self) -> None:
        decision = PolicyChecker().evaluate(
            make_request(("*",)), now=at(5)
        )
        self.assertEqual(decision.decision, Decision.DENY)
        self.assertIn("invalid_selector", decision.reason_codes)
        self.assertIn("broad_wildcard", decision.warning_codes)

    def test_broad_request_warning_survives_narrowing(self) -> None:
        decision = PolicyChecker().evaluate_grant(
            make_request(("experience.*",)),
            fields=("experience.payments",),
            expires_at=at(60),
            now=at(5),
        )
        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.suggested_fields, ("experience.payments",))
        self.assertIn("broad_wildcard", decision.warning_codes)
        self.assertEqual(
            [issue.field for issue in decision.warnings if issue.code == "broad_wildcard"],
            ["experience.*"],
        )


class HumanAuthorizationFlowTests(PolicyTestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.private_pem, cls.public_pem = generate_keypair()

    def _sign_receipt(
        self,
        *,
        session_id: str = "ses_001",
        action: str = "disclosure.respond",
        purpose: str | None = "matching",
        fields: tuple[str, ...] = ("compensation.budget",),
        scope: dict[str, Any] | None = None,
        issued_at: str | None = None,
        expires_at: str | None = None,
        receipt_id: str = "rcpt_policy_001",
        nonce: str = "nonce_001",
    ) -> dict[str, Any]:
        signer = ApprovalSigner(self.private_pem, key_id="approval-test")
        return signer.sign_receipt(
            receipt_id=receipt_id,
            session_id=session_id,
            action=action,
            purpose=purpose,
            fields=fields,
            scope=scope if scope is not None else {"request_id": "req_001"},
            issued_at=issued_at if issued_at is not None else at(0),
            expires_at=expires_at if expires_at is not None else at(60),
            approver="principal:candidate-demo",
            principal="candidate:demo",
            nonce=nonce,
        )

    def _verify(
        self,
        receipt: dict[str, Any],
        *,
        now: str | None = None,
        session_id: str = "ses_001",
        action: str = "disclosure.respond",
        purpose: str | None = "matching",
        fields: tuple[str, ...] = ("compensation.budget",),
        scope: dict[str, Any] | None = None,
        replay_guard: ReceiptReplayGuard | None = None,
    ) -> VerifiedApproval:
        verifier = ApprovalVerifier(self.public_pem, key_id="approval-test")
        return verifier.verify_receipt(
            receipt,
            now=now if now is not None else at(5),
            session_id=session_id,
            action=action,
            purpose=purpose,
            fields=fields,
            scope=scope if scope is not None else {"request_id": "req_001"},
            replay_guard=replay_guard,
        )

    def test_human_approval_flow_generates_grant_and_authorization_ref(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.budget",))
        first = checker.evaluate(request, now=at(5))
        self.assertEqual(first.decision, Decision.REQUIRES_HUMAN)
        self.assertEqual(first.suggested_fields, ("compensation.budget",))
        self.assertEqual(first.suggested_expires_at, at(120))
        self.assertEqual(first.authorization_mode, "human")

        receipt = self._sign_receipt(
            fields=first.suggested_fields,
            expires_at=at(60),
        )
        guard = ReceiptReplayGuard()
        verified = self._verify(
            receipt,
            fields=first.suggested_fields,
            replay_guard=guard,
        )
        self.assertEqual(verified.authorization_ref, "approval:rcpt_policy_001")
        self.assertEqual(
            verified.authorization(),
            {"mode": "human", "ref": "approval:rcpt_policy_001"},
        )

        second = checker.evaluate(
            request, now=at(5), human_authorization=verified
        )
        self.assertEqual(second.decision, Decision.GRANT)
        self.assertEqual(second.authorization_mode, "human")
        self.assertEqual(second.authorization_ref, "approval:rcpt_policy_001")
        self.assertEqual(second.suggested_fields, ("compensation.budget",))
        self.assertEqual(second.suggested_expires_at, at(60))
        self.assertIn("human_approved", second.reason_codes)
        self.assertIn("approval_ttl_capped", second.warning_codes)

        payload = second.to_disclosure_response_payload(
            "req_001", grant_id="grant_human_001"
        )
        self.assertEqual(payload["decision"], "grant")
        self.assertEqual(
            payload["grant"]["authorization"],
            {"mode": "human", "ref": "approval:rcpt_policy_001"},
        )
        validate_message(respond_envelope(payload))

    def test_dialogue_model_suggestion_or_raw_mapping_cannot_authorize_human(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.budget",))
        fakes: list[Any] = [
            "候选人说可以披露",
            {"mode": "human", "ref": "dialogue:dlg_001"},
            {"mode": "human", "ref": "approval:fake"},
            {"message_id": "dlg_001", "text": "我同意披露薪资", "language": "zh-CN"},
            [{"suggestion": "approve"}],
            123,
        ]

        class FakeReceipt:
            action = "disclosure.respond"
            purpose = "matching"
            session_id = "ses_001"
            fields = ("compensation.budget",)
            expires_at = at(60)
            receipt_id = "fake"
            authorization_ref = "approval:fake"

        fakes.append(FakeReceipt())
        for fake in fakes:
            with self.subTest(fake=repr(fake)):
                decision = checker.evaluate(
                    request, now=at(5), human_authorization=fake
                )
                self.assertEqual(decision.decision, Decision.DENY)
                self.assertIn("human_authorization_untrusted", decision.reason_codes)
                self.assertEqual(decision.suggested_fields, ())
                payload = decision.to_disclosure_response_payload("req_001")
                self.assertEqual(payload["decision"], "deny")
                self.assertNotIn("grant", payload)
                validate_message(respond_envelope(payload))

        dialogue_envelope = {
            "protocol": "a2h/0.1",
            "id": "msg_009",
            "type": "dialogue.message",
            "session_id": "ses_001",
            "from": {
                "agent_id": "https://agents.example/candidate/demo-01",
                "role": "candidate",
            },
            "to": {
                "agent_id": "https://agents.example/recruiter/demo-01",
                "role": "recruiter",
            },
            "sent_at": at(5),
            "idempotency_key": "idem_009",
            "payload": {
                "message_id": "dlg_001",
                "text": "可以把我的薪资给招聘方。",
                "language": "zh-CN",
            },
        }
        self.assertProtocolError(
            "policy_invalid_request",
            PolicyRequest.from_message,
            dialogue_envelope,
        )

        with self.assertRaises(TypeError):
            VerifiedApproval({}, {}, _token=object())

    def test_policy_rechecks_session_purpose_action_fields_and_scope(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.budget",))

        other_session = self._sign_receipt(session_id="ses_other")
        verified_other = self._verify(
            other_session, session_id="ses_other"
        )
        wrong_session = checker.evaluate(
            request, now=at(5), human_authorization=verified_other
        )
        self.assertEqual(wrong_session.decision, Decision.DENY)
        self.assertIn(
            "human_authorization_session_mismatch", wrong_session.reason_codes
        )

        compliance = self._sign_receipt(purpose="compliance_check")
        verified_compliance = self._verify(compliance, purpose="compliance_check")
        wrong_purpose = checker.evaluate(
            request, now=at(5), human_authorization=verified_compliance
        )
        self.assertEqual(wrong_purpose.decision, Decision.DENY)
        self.assertIn(
            "human_authorization_purpose_mismatch", wrong_purpose.reason_codes
        )

        other_field = self._sign_receipt(fields=("compensation.expected",))
        verified_other_field = self._verify(
            other_field, fields=("compensation.expected",)
        )
        wrong_scope = checker.evaluate(
            request, now=at(5), human_authorization=verified_other_field
        )
        self.assertEqual(wrong_scope.decision, Decision.DENY)
        self.assertIn(
            "human_authorization_scope_mismatch", wrong_scope.reason_codes
        )

        intro_receipt = self._sign_receipt(
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        verified_intro = self._verify(
            intro_receipt,
            action="introduce.propose",
            purpose=None,
            fields=(),
            scope={"channels": ["email"]},
        )
        wrong_action = checker.evaluate(
            request, now=at(5), human_authorization=verified_intro
        )
        self.assertEqual(wrong_action.decision, Decision.DENY)
        self.assertIn(
            "human_authorization_action_mismatch", wrong_action.reason_codes
        )

        other_request_receipt = self._sign_receipt(
            scope={"request_id": "req_other"}
        )
        verified_other_request = self._verify(
            other_request_receipt, scope={"request_id": "req_other"}
        )
        wrong_request = checker.evaluate(
            request, now=at(5), human_authorization=verified_other_request
        )
        self.assertEqual(wrong_request.decision, Decision.DENY)
        self.assertIn(
            "human_authorization_scope_mismatch", wrong_request.reason_codes
        )

    def test_policy_rejects_expired_and_future_approval_receipts(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.budget",))

        short_receipt = self._sign_receipt(expires_at=at(20))
        verified_short = self._verify(short_receipt, now=at(5))
        expired = checker.evaluate(
            request, now=at(30), human_authorization=verified_short
        )
        self.assertEqual(expired.decision, Decision.DENY)
        self.assertIn("human_authorization_expired", expired.reason_codes)

        future_receipt = self._sign_receipt(issued_at=at(10), expires_at=at(60))
        verified_future = self._verify(future_receipt, now=at(10))
        not_yet = checker.evaluate(
            request, now=at(5), human_authorization=verified_future
        )
        self.assertEqual(not_yet.decision, Decision.DENY)
        self.assertIn("human_authorization_not_yet_valid", not_yet.reason_codes)

    def test_proposed_grant_cannot_outlive_approval_receipt(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.budget",))
        receipt = self._sign_receipt(expires_at=at(60))
        verified = self._verify(receipt, now=at(5))

        too_late = checker.evaluate_grant(
            request,
            fields=("compensation.budget",),
            expires_at=at(61),
            now=at(5),
            human_authorization=verified,
        )
        self.assertEqual(too_late.decision, Decision.DENY)
        self.assertIn(
            "human_authorization_scope_mismatch", too_late.reason_codes
        )

        ok = checker.evaluate_grant(
            request,
            fields=("compensation.budget",),
            expires_at=at(60),
            now=at(5),
            human_authorization=verified,
        )
        self.assertEqual(ok.decision, Decision.GRANT)
        self.assertEqual(ok.suggested_expires_at, at(60))

    def test_human_approval_can_be_narrowed_against_wildcard_request(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.*",))
        receipt = self._sign_receipt(fields=("compensation.budget",))
        verified = self._verify(receipt, fields=("compensation.budget",))
        decision = checker.evaluate_grant(
            request,
            fields=("compensation.budget",),
            expires_at=at(60),
            now=at(5),
            human_authorization=verified,
        )
        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.suggested_fields, ("compensation.budget",))
        self.assertEqual(decision.authorization_mode, "human")
        self.assertIn("human_approved", decision.reason_codes)
        self.assertIn("broad_wildcard", decision.warning_codes)

    def test_approval_wildcard_covers_concrete_disclosure_field(self) -> None:
        checker = PolicyChecker()
        request = make_request(("compensation.budget",))
        receipt = self._sign_receipt(fields=("compensation.*",))
        verified = self._verify(receipt, fields=("compensation.budget",))
        decision = checker.evaluate(
            request, now=at(5), human_authorization=verified
        )
        self.assertEqual(decision.decision, Decision.GRANT)
        self.assertEqual(decision.authorization_mode, "human")
        self.assertEqual(decision.authorization_ref, "approval:rcpt_policy_001")


if __name__ == "__main__":
    unittest.main()
