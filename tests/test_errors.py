"""Stable machine-readable error objects and context propagation tests."""

from __future__ import annotations

import copy
import json
import unittest

from a2h import ProtocolError, validate_intent, validate_message, validate_transcript
from a2h.demo import build_happy_path, load_intents


class ProtocolErrorObjectTests(unittest.TestCase):
    def test_minimal_error_omits_empty_context_fields(self) -> None:
        error = ProtocolError("proposal_expired", "match.propose expired")
        self.assertEqual(error.code, "proposal_expired")
        self.assertEqual(error.detail, "match.propose expired")
        self.assertEqual(str(error), "[proposal_expired] match.propose expired")
        self.assertEqual(
            error.to_dict(),
            {
                "ok": False,
                "error": {
                    "code": "proposal_expired",
                    "message": "match.propose expired",
                },
            },
        )
        self.assertEqual(list(error.to_dict()["error"]), ["code", "message"])

    def test_full_error_to_dict_has_stable_structure(self) -> None:
        error = ProtocolError(
            "schema_invalid",
            "dialogue.message payload at $: nope",
            path="$.payload",
            message_id="msg_009",
            message_index=9,
        )
        result = error.to_dict()
        self.assertEqual(
            result,
            {
                "ok": False,
                "error": {
                    "code": "schema_invalid",
                    "message": "dialogue.message payload at $: nope",
                    "path": "$.payload",
                    "message_id": "msg_009",
                    "message_index": 9,
                },
            },
        )
        self.assertEqual(
            list(result["error"]),
            ["code", "message", "path", "message_id", "message_index"],
        )
        self.assertEqual(json.loads(json.dumps(result, ensure_ascii=False)), result)


class SchemaErrorContextTests(unittest.TestCase):
    def setUp(self) -> None:
        self.messages = build_happy_path()
        self.by_id = {message["id"]: message for message in self.messages}
        self.job, _ = load_intents()

    def test_envelope_error_has_json_path_and_message_id(self) -> None:
        message = copy.deepcopy(self.by_id["msg_001"])
        message["from"]["role"] = "boss"
        with self.assertRaises(ProtocolError) as caught:
            validate_message(message)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertEqual(error.path, "$.from.role")
        self.assertEqual(error.message_id, "msg_001")
        self.assertIsNone(error.message_index)
        self.assertIn("envelope at $.from.role", error.detail)

    def test_payload_extra_property_path_has_payload_prefix(self) -> None:
        message = copy.deepcopy(self.by_id["msg_009"])
        message["payload"]["priority"] = "urgent"
        with self.assertRaises(ProtocolError) as caught:
            validate_message(message)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertTrue(error.path.startswith("$.payload"))
        self.assertEqual(error.path, "$.payload")
        self.assertEqual(error.message_id, "msg_009")
        self.assertIn("dialogue.message payload at $", error.detail)

    def test_payload_field_type_error_has_indexed_path(self) -> None:
        message = copy.deepcopy(self.by_id["msg_003"])
        message["payload"]["fields"] = [123]
        with self.assertRaises(ProtocolError) as caught:
            validate_message(message)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertEqual(error.path, "$.payload.fields[0]")
        self.assertEqual(error.message_id, "msg_003")
        self.assertIn(
            "disclosure.request payload at $.fields[0]", error.detail
        )

    def test_intent_schema_error_path_starts_at_root(self) -> None:
        intent = copy.deepcopy(self.job)
        intent["facets"]["unknown_facet"] = True
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertEqual(error.path, "$.facets")
        self.assertIsNone(error.message_id)

    def test_intent_missing_required_field_reports_root_path(self) -> None:
        intent = copy.deepcopy(self.job)
        del intent["summary"]
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertEqual(error.path, "$")

    def test_intent_semantic_errors_include_known_paths(self) -> None:
        intent = copy.deepcopy(self.job)
        intent["expires_at"] = "2026-01-01T00:00:00Z"
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        self.assertEqual(caught.exception.code, "invalid_time_range")
        self.assertEqual(caught.exception.path, "$.expires_at")

        intent = copy.deepcopy(self.job)
        intent["issued_at"] = "2026-12-25 00:00:00Z"
        with self.assertRaises(ProtocolError) as caught:
            validate_intent(intent)
        self.assertEqual(caught.exception.code, "invalid_timestamp")
        self.assertEqual(caught.exception.path, "$.issued_at")


class TranscriptErrorContextTests(unittest.TestCase):
    def test_semantic_error_includes_message_id_and_index(self) -> None:
        messages = build_happy_path()
        messages[1]["sent_at"] = "2026-12-26T09:00:01Z"
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(messages)
        error = caught.exception
        self.assertEqual(error.code, "proposal_expired")
        self.assertEqual(error.path, "$.sent_at")
        self.assertEqual(error.message_id, "msg_002")
        self.assertEqual(error.message_index, 2)
        result = error.to_dict()
        self.assertEqual(result["ok"], False)
        self.assertEqual(result["error"]["message_id"], "msg_002")
        self.assertEqual(result["error"]["message_index"], 2)

    def test_schema_error_in_transcript_keeps_message_context(self) -> None:
        messages = build_happy_path()
        target_index = next(
            index
            for index, message in enumerate(messages)
            if message["id"] == "msg_009"
        )
        messages[target_index]["payload"]["priority"] = "urgent"
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(messages)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertEqual(error.path, "$.payload")
        self.assertEqual(error.message_id, "msg_009")
        self.assertEqual(error.message_index, target_index + 1)

    def test_invalid_timestamp_includes_path_and_context(self) -> None:
        messages = build_happy_path()
        messages[0]["sent_at"] = "2026-12-25 09:00:00Z"
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(messages)
        error = caught.exception
        self.assertEqual(error.code, "invalid_timestamp")
        self.assertEqual(error.path, "$.sent_at")
        self.assertEqual(error.message_id, "msg_001")
        self.assertEqual(error.message_index, 1)

    def test_non_object_message_has_index_without_message_id(self) -> None:
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(["not a message"])  # type: ignore[list-item]
        error = caught.exception
        self.assertEqual(error.code, "invalid_message")
        self.assertIsNone(error.message_id)
        self.assertEqual(error.message_index, 1)

    def test_non_string_id_is_not_reported_as_message_id(self) -> None:
        messages = build_happy_path()
        messages[0]["id"] = 123
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(messages)
        error = caught.exception
        self.assertEqual(error.code, "schema_invalid")
        self.assertEqual(error.path, "$.id")
        self.assertIsNone(error.message_id)
        self.assertEqual(error.message_index, 1)


if __name__ == "__main__":
    unittest.main()
