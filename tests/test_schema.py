"""JSON Schema and example-document tests."""

from __future__ import annotations

import copy
import json
import unittest

from jsonschema import Draft202012Validator

from a2h import ProtocolError, validate_intent, validate_message
from a2h.constants import MESSAGE_TYPES
from a2h.demo import EXAMPLES_DIR, build_happy_path, load_intents, write_jsonl
from a2h.schema import schema_root


class SchemaFileTests(unittest.TestCase):
    def test_every_schema_is_valid_draft_2020_12(self) -> None:
        files = sorted(schema_root().rglob("*.schema.json"))
        v01_files = [
            path for path in files if path.relative_to(schema_root()).parts[0] != "v0.2"
        ]
        v02_files = [
            path for path in files if path.relative_to(schema_root()).parts[0] == "v0.2"
        ]
        self.assertEqual(len(v01_files), 2 + len(MESSAGE_TYPES))
        self.assertEqual(len(v02_files), 4 + len(MESSAGE_TYPES))
        for path in files:
            with self.subTest(schema=str(path.relative_to(schema_root()))):
                schema = json.loads(path.read_text(encoding="utf-8"))
                Draft202012Validator.check_schema(schema)

    def test_message_types_match_payload_schema_files(self) -> None:
        payload_dir = schema_root() / "payloads"
        files = {
            path.name[: -len(".schema.json")]
            for path in payload_dir.glob("*.schema.json")
        }
        self.assertEqual(files, set(MESSAGE_TYPES))
        envelope = json.loads(
            (schema_root() / "envelope.schema.json").read_text(encoding="utf-8")
        )
        self.assertEqual(
            set(envelope["properties"]["type"]["enum"]), set(MESSAGE_TYPES)
        )

    def test_example_intents_are_valid(self) -> None:
        job, candidate = load_intents()
        self.assertEqual(job["kind"], "job")
        self.assertEqual(candidate["kind"], "candidate")
        validate_intent(job)
        validate_intent(candidate)

    def test_example_transcript_matches_demo_output(self) -> None:
        path = EXAMPLES_DIR / "happy-path.jsonl"
        expected_text = write_jsonl(build_happy_path())
        self.assertEqual(path.read_text(encoding="utf-8"), expected_text)


class IntentSchemaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.job, _ = load_intents()

    def test_expiry_must_follow_issue_time(self) -> None:
        intent = copy.deepcopy(self.job)
        intent["expires_at"] = "2026-01-01T00:00:00Z"
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        self.assertEqual(caught.exception.code, "invalid_time_range")

    def test_compensation_range_must_be_ordered(self) -> None:
        intent = copy.deepcopy(self.job)
        intent["facets"]["compensation"]["max"] = 100
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        self.assertEqual(caught.exception.code, "invalid_compensation_range")

    def test_required_public_field_is_enforced(self) -> None:
        intent = copy.deepcopy(self.job)
        del intent["summary"]
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        self.assertEqual(caught.exception.code, "schema_invalid")

    def test_unsigned_or_malformed_intent_is_rejected(self) -> None:
        intent = copy.deepcopy(self.job)
        intent["facets"]["unknown_facet"] = True
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        self.assertEqual(caught.exception.code, "schema_invalid")


class MessageSchemaTests(unittest.TestCase):
    def setUp(self) -> None:
        self.messages = build_happy_path()
        self.by_id = {message["id"]: message for message in self.messages}

    def assert_schema_invalid(self, message: dict) -> None:
        with self.assertRaises(ProtocolError) as caught:
            validate_message(message)
        self.assertEqual(caught.exception.code, "schema_invalid")

    def test_all_example_messages_validate(self) -> None:
        for message in self.messages:
            with self.subTest(message=message["id"]):
                validate_message(message)

    def test_unknown_message_type_is_rejected(self) -> None:
        message = copy.deepcopy(self.messages[0])
        message["type"] = "match.teleport"
        self.assert_schema_invalid(message)

    def test_third_party_attestation_requires_attestor(self) -> None:
        message = copy.deepcopy(self.by_id["msg_007"])
        del message["payload"]["claims"][1]["provenance"]["attestor"]
        self.assert_schema_invalid(message)

    def test_evidence_field_cannot_be_a_wildcard(self) -> None:
        message = copy.deepcopy(self.by_id["msg_007"])
        message["payload"]["claims"][0]["field"] = "skills.*"
        self.assert_schema_invalid(message)

    def test_introduction_requires_human_authorization(self) -> None:
        message = copy.deepcopy(self.by_id["msg_011"])
        message["payload"]["authorization"]["mode"] = "policy"
        self.assert_schema_invalid(message)

    def test_introduction_accept_requires_authorization_and_channels(self) -> None:
        message = copy.deepcopy(self.by_id["msg_012"])
        del message["payload"]["authorization"]
        self.assert_schema_invalid(message)

    def test_deny_with_grant_is_rejected(self) -> None:
        message = copy.deepcopy(self.by_id["msg_004"])
        message["payload"]["decision"] = "deny"
        message["payload"]["reason_code"] = "too_sensitive"
        self.assert_schema_invalid(message)

    def test_deny_requires_reason_code(self) -> None:
        message = copy.deepcopy(self.by_id["msg_004"])
        message["payload"] = {
            "request_id": "req_candidate_skills_001",
            "decision": "deny",
        }
        self.assert_schema_invalid(message)

    def test_extra_payload_property_is_rejected(self) -> None:
        message = copy.deepcopy(self.by_id["msg_009"])
        message["payload"]["priority"] = "urgent"
        self.assert_schema_invalid(message)


if __name__ == "__main__":
    unittest.main()
