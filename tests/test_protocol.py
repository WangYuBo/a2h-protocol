"""Session replay, state-machine, authorization and idempotency tests."""

from __future__ import annotations

import copy
import json
import unittest

from a2h.demo import EXAMPLES_DIR
from a2h.errors import ProtocolError
from a2h.session import (
    _field_covers,
    _request_covers,
    validate_transcript,
)
from helpers import (
    CANDIDATE,
    RECRUITER,
    expect_error,
    happy,
    message,
    prefix_through,
)


class HappyPathTests(unittest.TestCase):
    def test_full_transcript_reaches_closed_with_expected_state(self) -> None:
        result = validate_transcript(happy())
        self.assertEqual(result.duplicates, 0)
        self.assertEqual(len(result.delivered), 15)
        session = next(iter(result.sessions.values()))

        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "other")
        self.assertEqual(session.accepted_channels, ["email"])
        self.assertEqual(len(session.contacts_shared), 2)
        self.assertEqual(len(session.requests), 2)
        self.assertTrue(all(request.answered for request in session.requests.values()))
        self.assertEqual(
            set(session.grants), {"grant_candidate_skills_001", "grant_job_budget_001"}
        )
        self.assertTrue(all(grant.revoked_at is None for grant in session.grants.values()))

    def test_state_progresses_through_expected_phases(self) -> None:
        states = {
            "msg_001": "proposed",
            "msg_002": "negotiating",
            "msg_010": "negotiating",
            "msg_012": "introduced",
            "msg_014": "introduced",
            "msg_015": "closed",
        }
        for message_id, expected_state in states.items():
            with self.subTest(message_id=message_id):
                result = validate_transcript(prefix_through(message_id))
                session = next(iter(result.sessions.values()))
                self.assertEqual(session.state, expected_state)

    def test_dialogue_does_not_create_authorization(self) -> None:
        result = validate_transcript(prefix_through("msg_010"))
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "negotiating")
        self.assertEqual(session.accepted_channels, [])
        self.assertEqual(session.contacts_shared, set())
        self.assertEqual(len(session.dialogue_ids), 2)

    def test_wildcard_grant_covers_concrete_skill_claim(self) -> None:
        result = validate_transcript(prefix_through("msg_007"))
        session = next(iter(result.sessions.values()))
        grant = session.grants["grant_candidate_skills_001"]
        self.assertIn("skills.*", grant.fields)
        self.assertIn("claim_candidate_go_001", session.claim_ids)


class MinimalPathExampleTests(unittest.TestCase):
    def test_minimal_path_needs_neither_disclosure_nor_introduction(self) -> None:
        path = EXAMPLES_DIR / "minimal-path.jsonl"
        messages = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        result = validate_transcript(messages)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "mismatch")
        self.assertEqual(session.requests, {})
        self.assertEqual(session.grants, {})
        self.assertEqual(session.claim_ids, set())
        self.assertEqual(session.dialogue_ids, {"min_dlg_001", "min_dlg_002"})
        self.assertEqual(session.accepted_channels, [])
        self.assertEqual(session.contacts_shared, set())


class FieldSelectorTests(unittest.TestCase):
    def test_field_cover_semantics(self) -> None:
        self.assertTrue(_field_covers("skills.*", "skills.go"))
        self.assertTrue(_field_covers("skills.*", "skills.go.concurrency"))
        self.assertTrue(_field_covers("skills.go", "skills.go"))
        self.assertFalse(_field_covers("skills.*", "skills"))
        self.assertFalse(_field_covers("skills.*", "skills_extra.go"))
        self.assertFalse(_field_covers("skills.go", "skills.rust"))

    def test_request_cover_semantics(self) -> None:
        self.assertTrue(_request_covers("experience.*", "experience.payments"))
        self.assertTrue(_request_covers("experience.*", "experience.payments.*"))
        self.assertTrue(_request_covers("experience.*", "experience.*"))
        self.assertFalse(_request_covers("experience.payments", "experience.*"))
        self.assertFalse(_request_covers("experience.*", "experience"))
        self.assertFalse(_request_covers("experience.*", "experience_extra.payments"))


class MatchProposalTests(unittest.TestCase):
    def test_response_after_proposal_expiry_is_rejected(self) -> None:
        messages = happy()
        messages[1]["sent_at"] = "2026-12-26T09:00:01Z"
        expect_error(self, messages, "proposal_expired")

    def test_expired_proposal_can_be_closed_as_expired(self) -> None:
        messages = prefix_through("msg_001")
        close = message(
            "msg_001e",
            "session.close",
            "2026-12-26T10:00:00Z",
            CANDIDATE,
            RECRUITER,
            {"reason_code": "expired", "message": "匹配提议已过期。"},
        )
        result = validate_transcript(messages + [close])
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "expired")

    def test_proposer_cannot_answer_own_proposal(self) -> None:
        messages = prefix_through("msg_001")
        response = copy.deepcopy(happy()[1])
        response["from"], response["to"] = (
            copy.deepcopy(RECRUITER),
            copy.deepcopy(CANDIDATE),
        )
        expect_error(self, messages + [response], "not_responder")

    def test_message_before_proposal_is_unknown_session(self) -> None:
        expect_error(self, [happy()[1]], "unknown_session")

    def test_session_id_cannot_be_reused(self) -> None:
        messages = prefix_through("msg_001")
        duplicate = copy.deepcopy(messages[0])
        duplicate["id"] = "msg_dup"
        duplicate["idempotency_key"] = "idem_dup"
        expect_error(self, messages + [duplicate], "duplicate_session")

    def test_intent_reference_must_match_sender_role(self) -> None:
        messages = prefix_through("msg_001")
        messages[0]["payload"]["proposer_intent"]["kind"] = "candidate"
        expect_error(self, messages, "intent_kind_mismatch")

    def test_same_role_parties_are_rejected(self) -> None:
        messages = prefix_through("msg_001")
        messages[0]["to"] = copy.deepcopy(RECRUITER)
        expect_error(self, messages, "invalid_parties")


class DisclosureTests(unittest.TestCase):
    def test_grant_cannot_exceed_requested_fields(self) -> None:
        messages = happy()
        messages[3]["payload"]["grant"]["fields"].append("contact.*")
        expect_error(self, messages, "grant_exceeds_request")

    def test_grant_cannot_broaden_an_exact_request_with_wildcard(self) -> None:
        messages = happy()
        messages[2]["payload"]["fields"] = ["skills.go"]
        messages[3]["payload"]["grant"]["fields"] = ["skills.*"]
        expect_error(self, messages, "grant_exceeds_request")

    def test_grant_purpose_must_match_request(self) -> None:
        messages = happy()
        messages[3]["payload"]["grant"]["purpose"] = "offer_discussion"
        expect_error(self, messages, "grant_purpose_mismatch")

    def test_grant_cannot_outlive_request(self) -> None:
        messages = happy()
        messages[3]["payload"]["grant"]["expires_at"] = "2026-12-27T09:00:00Z"
        expect_error(self, messages, "grant_exceeds_request")

    def test_contact_fields_cannot_use_generic_disclosure(self) -> None:
        messages = prefix_through("msg_002")
        request = message(
            "msg_003_contact",
            "disclosure.request",
            "2026-12-25T09:06:00Z",
            RECRUITER,
            CANDIDATE,
            {
                "request_id": "req_contact_001",
                "fields": ["contact.email"],
                "purpose": "matching",
                "reason": "尝试绕过介绍流程直接索要邮箱。",
                "expires_at": "2026-12-26T09:00:00Z",
            },
        )
        expect_error(self, messages + [request], "contact_requires_introduction")

    def test_contact_evidence_is_never_allowed_through_disclosure(self) -> None:
        messages = happy()
        messages[6]["payload"]["claims"][0]["field"] = "contact.email"
        expect_error(self, messages, "contact_requires_introduction")

    def test_identity_grant_requires_human_authorization(self) -> None:
        messages = happy()
        messages[2]["payload"]["fields"].append("identity.full_name")
        messages[3]["payload"]["grant"]["fields"].append("identity.full_name")
        expect_error(self, messages, "sensitive_field_requires_human")

    def test_identity_grant_is_allowed_with_human_authorization(self) -> None:
        messages = happy()
        messages[2]["payload"]["fields"].append("identity.full_name")
        messages[3]["payload"]["grant"]["fields"].append("identity.full_name")
        messages[3]["payload"]["grant"]["authorization"] = {
            "mode": "human",
            "ref": "approval:candidate-20261225-identity",
        }
        result = validate_transcript(messages)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertIn(
            "identity.full_name",
            session.grants["grant_candidate_skills_001"].fields,
        )

    def test_compensation_grant_requires_human_authorization(self) -> None:
        messages = happy()
        messages[4]["payload"]["fields"].append("compensation.expectation")
        messages[5]["payload"]["grant"]["fields"].append("compensation.expectation")
        messages[5]["payload"]["grant"]["authorization"] = {
            "mode": "policy",
            "ref": "policy:auto-comp",
        }
        expect_error(self, messages, "sensitive_field_requires_human")

    def test_deny_is_valid_and_creates_no_grant(self) -> None:
        messages = prefix_through("msg_003")
        deny = message(
            "msg_004d",
            "disclosure.respond",
            "2026-12-25T09:10:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "request_id": "req_candidate_skills_001",
                "decision": "deny",
                "reason_code": "too_sensitive",
            },
            reply_to="msg_003",
        )
        result = validate_transcript(messages + [deny])
        session = next(iter(result.sessions.values()))
        self.assertTrue(session.requests["req_candidate_skills_001"].answered)
        self.assertEqual(session.grants, {})

    def test_only_request_recipient_may_answer(self) -> None:
        messages = prefix_through("msg_003")
        response = copy.deepcopy(happy()[3])
        response["from"], response["to"] = (
            copy.deepcopy(RECRUITER),
            copy.deepcopy(CANDIDATE),
        )
        expect_error(self, messages + [response], "not_request_recipient")

    def test_request_can_only_be_answered_once(self) -> None:
        messages = prefix_through("msg_004")
        duplicate_response = copy.deepcopy(messages[-1])
        duplicate_response["id"] = "msg_004b"
        duplicate_response["idempotency_key"] = "idem_004b"
        duplicate_response["sent_at"] = "2026-12-25T09:10:30Z"
        duplicate_response["payload"]["grant"]["grant_id"] = "grant_duplicate"
        expect_error(self, messages + [duplicate_response], "request_already_answered")

    def test_response_after_request_expiry_is_rejected(self) -> None:
        messages = happy()
        messages[3]["sent_at"] = "2026-12-26T09:00:01Z"
        expect_error(self, messages, "disclosure_request_expired")


class EvidenceTests(unittest.TestCase):
    def test_evidence_outside_grant_is_rejected(self) -> None:
        messages = happy()
        messages[6]["payload"]["claims"][0]["field"] = "education.degree"
        expect_error(self, messages, "disclosure_outside_grant")

    def test_evidence_cannot_borrow_other_partys_grant(self) -> None:
        messages = happy()
        messages[7]["payload"]["claims"][0]["grant_ref"] = (
            "grant_candidate_skills_001"
        )
        expect_error(self, messages, "grant_party_mismatch")

    def test_evidence_after_grant_expiry_is_rejected(self) -> None:
        messages = happy()
        messages[6]["sent_at"] = "2026-12-26T09:00:01Z"
        expect_error(self, messages, "grant_expired")

    def test_evidence_with_duplicate_claim_id_is_rejected(self) -> None:
        messages = happy()
        claims = messages[6]["payload"]["claims"]
        claims[1]["claim_id"] = claims[0]["claim_id"]
        expect_error(self, messages, "duplicate_claim_id")

    def test_evidence_with_unknown_grant_is_rejected(self) -> None:
        messages = happy()
        messages[6]["payload"]["claims"][0]["grant_ref"] = "grant_missing"
        expect_error(self, messages, "unknown_grant")

    def test_revocation_blocks_later_evidence(self) -> None:
        revoke = message(
            "msg_004r",
            "disclosure.revoke",
            "2026-12-25T09:12:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "grant_id": "grant_candidate_skills_001",
                "reason_code": "consent_withdrawn",
            },
        )
        messages = happy()
        messages.insert(4, revoke)
        expect_error(self, messages, "grant_revoked")

    def test_revocation_after_disclosure_is_accepted_and_recorded(self) -> None:
        revoke = message(
            "msg_008r",
            "disclosure.revoke",
            "2026-12-25T09:18:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "grant_id": "grant_candidate_skills_001",
                "reason_code": "data_minimization",
            },
        )
        messages = happy()
        messages.insert(8, revoke)
        result = validate_transcript(messages)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertIsNotNone(session.grants["grant_candidate_skills_001"].revoked_at)
        self.assertIsNone(session.grants["grant_job_budget_001"].revoked_at)

    def test_only_grantor_can_revoke(self) -> None:
        messages = prefix_through("msg_004")
        revoke = message(
            "msg_004r",
            "disclosure.revoke",
            "2026-12-25T09:12:00Z",
            RECRUITER,
            CANDIDATE,
            {
                "grant_id": "grant_candidate_skills_001",
                "reason_code": "consent_withdrawn",
            },
        )
        expect_error(self, messages + [revoke], "not_grantor")

    def test_double_revocation_is_rejected(self) -> None:
        messages = prefix_through("msg_004")
        first = message(
            "msg_004r1",
            "disclosure.revoke",
            "2026-12-25T09:12:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "grant_id": "grant_candidate_skills_001",
                "reason_code": "consent_withdrawn",
            },
        )
        second = message(
            "msg_004r2",
            "disclosure.revoke",
            "2026-12-25T09:13:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "grant_id": "grant_candidate_skills_001",
                "reason_code": "other",
            },
        )
        expect_error(self, messages + [first, second], "grant_already_revoked")


class IntroductionAndContactTests(unittest.TestCase):
    def test_introduction_requires_negotiating_state(self) -> None:
        messages = prefix_through("msg_001") + [happy()[10]]
        expect_error(self, messages, "invalid_state")

    def test_accept_must_be_issued_by_counterparty(self) -> None:
        messages = prefix_through("msg_011")
        response = copy.deepcopy(happy()[11])
        response["from"], response["to"] = (
            copy.deepcopy(RECRUITER),
            copy.deepcopy(CANDIDATE),
        )
        expect_error(self, messages + [response], "not_introduction_responder")

    def test_expired_introduction_cannot_be_answered(self) -> None:
        messages = happy()
        messages[11]["sent_at"] = "2026-12-26T09:00:01Z"
        expect_error(self, messages, "introduction_expired")

    def test_expired_introduction_can_be_replaced(self) -> None:
        messages = prefix_through("msg_011")
        replacement = message(
            "msg_011b",
            "introduce.propose",
            "2026-12-26T09:05:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "channels": ["email"],
                "message": "上一份提议已过期，重新提议先交换邮箱。",
                "expires_at": "2026-12-27T09:00:00Z",
                "authorization": {
                    "mode": "human",
                    "ref": "approval:candidate-20261226-01",
                },
            },
        )
        result = validate_transcript(messages + [replacement])
        session = next(iter(result.sessions.values()))
        self.assertIsNotNone(session.introduction)
        self.assertEqual(session.introduction.proposal_message_id, "msg_011b")
        self.assertEqual(session.introduction.status, "pending")
        self.assertEqual(session.state, "negotiating")

    def test_accepted_channels_must_be_proposed(self) -> None:
        messages = happy()
        messages[11]["payload"]["channels"] = ["phone"]
        expect_error(self, messages, "channel_not_proposed")

    def test_accepted_channels_must_be_subset_of_proposal(self) -> None:
        messages = happy()
        messages[11]["payload"]["channels"] = ["email", "phone"]
        expect_error(self, messages, "channel_not_proposed")

    def test_second_introduction_while_one_is_pending_is_rejected(self) -> None:
        messages = prefix_through("msg_011")
        duplicate = copy.deepcopy(messages[-1])
        duplicate["id"] = "msg_011b"
        duplicate["idempotency_key"] = "idem_011b"
        duplicate["from"], duplicate["to"] = (
            copy.deepcopy(CANDIDATE),
            copy.deepcopy(RECRUITER),
        )
        duplicate["sent_at"] = "2026-12-25T09:26:00Z"
        expect_error(self, messages + [duplicate], "introduction_pending")

    def test_contact_share_requires_introduced_state(self) -> None:
        messages = prefix_through("msg_002")
        contact = message(
            "msg_contact_early",
            "contact.share",
            "2026-12-25T09:06:00Z",
            RECRUITER,
            CANDIDATE,
            {"channels": {"email": "recruiter@example.com"}},
        )
        expect_error(self, messages + [contact], "invalid_state")

    def test_contact_channels_must_equal_accepted_channels(self) -> None:
        messages = happy()
        messages[12]["payload"]["channels"] = {
            "im": [{"network": "wechat", "handle": "demo"}]
        }
        expect_error(self, messages, "contact_channel_mismatch")

    def test_contact_cannot_be_shared_twice_by_same_party(self) -> None:
        messages = happy()
        duplicate = message(
            "msg_014b",
            "contact.share",
            "2026-12-25T09:33:00Z",
            CANDIDATE,
            RECRUITER,
            {"channels": {"email": "second@example.org"}},
            reply_to="msg_012",
        )
        messages.insert(14, duplicate)
        expect_error(self, messages, "contact_already_shared")

    def test_contact_share_must_reply_to_acceptance(self) -> None:
        messages = happy()
        messages[12]["reply_to"] = "msg_011"
        expect_error(self, messages, "invalid_reply_to")


class ClosingAndIdempotencyTests(unittest.TestCase):
    def test_messages_after_close_are_rejected(self) -> None:
        messages = happy()
        late = message(
            "msg_016",
            "dialogue.message",
            "2026-12-25T09:40:00Z",
            CANDIDATE,
            RECRUITER,
            {
                "message_id": "dlg_late",
                "text": "还在吗？",
                "language": "zh-CN",
            },
        )
        expect_error(self, messages + [late], "session_closed")

    def test_close_after_close_is_rejected(self) -> None:
        messages = happy()
        late = message(
            "msg_016",
            "session.close",
            "2026-12-25T09:40:00Z",
            CANDIDATE,
            RECRUITER,
            {"reason_code": "other"},
        )
        expect_error(self, messages + [late], "session_closed")

    def test_decline_closes_session(self) -> None:
        messages = prefix_through("msg_001")
        decline = copy.deepcopy(happy()[1])
        decline["payload"] = {
            "decision": "decline",
            "reason_code": "compensation",
        }
        result = validate_transcript(messages + [decline])
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "declined")

    def test_exact_duplicate_delivery_is_ignored(self) -> None:
        messages = happy()
        result = validate_transcript(messages + [copy.deepcopy(messages[0])])
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(len(result.delivered), 15)

    def test_retry_with_same_idempotency_key_is_ignored(self) -> None:
        messages = prefix_through("msg_010")
        retry = copy.deepcopy(messages[-1])
        retry["id"] = "msg_010b"
        retry["sent_at"] = "2026-12-25T09:24:02Z"
        result = validate_transcript(messages + [retry])
        self.assertEqual(result.duplicates, 1)
        self.assertEqual(len(result.delivered), 10)

    def test_idempotency_conflict_is_rejected(self) -> None:
        messages = prefix_through("msg_010")
        conflict = copy.deepcopy(messages[-1])
        conflict["id"] = "msg_010c"
        conflict["payload"]["text"] = "改口：我要求双倍薪资。"
        expect_error(self, messages + [conflict], "idempotency_conflict")

    def test_reused_message_id_with_different_content_is_rejected(self) -> None:
        messages = prefix_through("msg_010")
        clash = copy.deepcopy(messages[-1])
        clash["payload"]["text"] = "不同内容"
        expect_error(self, messages + [clash], "duplicate_message_id")

    def test_non_object_message_is_rejected(self) -> None:
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(["not a message"])  # type: ignore[list-item]
        self.assertEqual(caught.exception.code, "invalid_message")


if __name__ == "__main__":
    unittest.main()
