"""Replay and determinism tests for the shipped example transcripts."""

from __future__ import annotations

import json
import unittest
from collections.abc import Callable
from typing import Any

from a2h.demo import (
    EXAMPLES_DIR,
    build_deny_path,
    build_expired_path,
    build_match_decline_path,
    build_multi_session,
    build_revoke_path,
    write_jsonl,
)
from a2h.schema import parse_time
from a2h.session import validate_transcript

NEW_EXAMPLES: dict[str, Callable[[], list[dict[str, Any]]]] = {
    "match-decline.jsonl": build_match_decline_path,
    "deny-path.jsonl": build_deny_path,
    "revoke-path.jsonl": build_revoke_path,
    "expired-path.jsonl": build_expired_path,
    "multi-session.jsonl": build_multi_session,
}


def _read_jsonl(name: str) -> list[dict[str, Any]]:
    path = EXAMPLES_DIR / name
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


class ExampleDeterminismTests(unittest.TestCase):
    def test_example_files_match_demo_builders(self) -> None:
        for name, builder in NEW_EXAMPLES.items():
            with self.subTest(example=name):
                path = EXAMPLES_DIR / name
                self.assertTrue(path.is_file(), path)
                self.assertEqual(
                    path.read_text(encoding="utf-8"),
                    write_jsonl(builder()),
                )

    def test_every_new_example_replays_without_errors(self) -> None:
        for name in NEW_EXAMPLES:
            with self.subTest(example=name):
                messages = _read_jsonl(name)
                result = validate_transcript(messages)
                self.assertEqual(len(result.delivered), len(messages))
                self.assertEqual(result.duplicates, 0)
                self.assertTrue(result.sessions)


class MatchDeclineExampleTests(unittest.TestCase):
    def test_decline_closes_session_without_negotiation(self) -> None:
        messages = _read_jsonl("match-decline.jsonl")
        result = validate_transcript(messages)
        self.assertEqual(len(result.delivered), 2)
        self.assertEqual(len(result.sessions), 1)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "declined")
        self.assertEqual(session.requests, {})
        self.assertEqual(session.grants, {})
        self.assertEqual(
            [message["type"] for message in messages],
            ["match.propose", "match.respond"],
        )
        self.assertEqual(messages[1]["payload"]["decision"], "decline")


class DenyPathExampleTests(unittest.TestCase):
    def test_disclosure_deny_creates_no_grant_and_session_closes(self) -> None:
        messages = _read_jsonl("deny-path.jsonl")
        result = validate_transcript(messages)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(messages[-1]["type"], "session.close")
        self.assertTrue(session.requests)
        self.assertTrue(all(request.answered for request in session.requests.values()))
        self.assertEqual(session.grants, {})
        self.assertEqual(session.claim_ids, set())
        responses = [
            message for message in messages if message["type"] == "disclosure.respond"
        ]
        self.assertEqual(len(responses), 1)
        self.assertEqual(responses[0]["payload"]["decision"], "deny")
        self.assertNotIn("grant", responses[0]["payload"])


class RevokePathExampleTests(unittest.TestCase):
    def test_grant_is_revoked_after_evidence_and_session_closes(self) -> None:
        messages = _read_jsonl("revoke-path.jsonl")
        result = validate_transcript(messages)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(len(session.grants), 1)
        grant = next(iter(session.grants.values()))
        self.assertIsNotNone(grant.revoked_at)
        self.assertIsNotNone(grant.revoke_message_id)
        self.assertIn(grant.revoke_message_id, session.message_ids)
        self.assertTrue(session.claim_ids)

        types = [message["type"] for message in messages]
        self.assertIn("evidence.share", types)
        self.assertIn("disclosure.revoke", types)
        self.assertLess(types.index("evidence.share"), types.index("disclosure.revoke"))
        last_revoke = max(
            index
            for index, message in enumerate(messages)
            if message["type"] == "disclosure.revoke"
        )
        self.assertNotIn(
            "evidence.share",
            [message["type"] for message in messages[last_revoke + 1 :]],
        )


class ExpiredPathExampleTests(unittest.TestCase):
    def test_proposal_expires_before_expired_close(self) -> None:
        messages = _read_jsonl("expired-path.jsonl")
        result = validate_transcript(messages)
        self.assertEqual(len(result.delivered), 2)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "expired")

        proposal = next(
            message for message in messages if message["type"] == "match.propose"
        )
        close = next(
            message for message in messages if message["type"] == "session.close"
        )
        self.assertEqual(close["payload"]["reason_code"], "expired")
        self.assertGreater(
            parse_time(close["sent_at"]),
            parse_time(proposal["payload"]["expires_at"]),
        )


class MultiSessionExampleTests(unittest.TestCase):
    def test_one_transcript_replays_into_two_independent_sessions(self) -> None:
        messages = _read_jsonl("multi-session.jsonl")
        result = validate_transcript(messages)
        self.assertEqual(len(result.sessions), 2)
        self.assertEqual(len(result.delivered), len(messages))
        self.assertEqual(result.duplicates, 0)
        self.assertEqual(
            set(result.sessions),
            {message["session_id"] for message in messages},
        )
        for session in result.sessions.values():
            with self.subTest(session_id=session.session_id):
                self.assertEqual(session.state, "closed")
                self.assertIsNotNone(session.close_reason)
                self.assertGreater(len(session.message_ids), 0)
        self.assertEqual(
            sum(len(session.message_ids) for session in result.sessions.values()),
            len(result.delivered),
        )


if __name__ == "__main__":
    unittest.main()
