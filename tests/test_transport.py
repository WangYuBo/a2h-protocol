"""Transport simulator tests: memory queues, HTTP loopback, and replay equivalence."""

from __future__ import annotations

import copy
import http.client
import json
import socket
import threading
import urllib.parse
import unittest
from typing import Any

from a2h.demo import EXAMPLES_DIR, build_happy_path
from a2h.errors import ProtocolError
from a2h.session import validate_transcript
from a2h.transport import (
    HttpTransportClient,
    HttpTransportServer,
    InMemoryTransport,
    LocalHttpTransport,
    TransportError,
    deliver_and_validate,
    make_retry,
)
from helpers import CANDIDATE, RECRUITER


def _minimal_path_lines() -> list[str]:
    path = EXAMPLES_DIR / "minimal-path.jsonl"
    return [
        line
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _raw_request(
    base_url: str,
    method: str,
    path: str,
    *,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    parsed = urllib.parse.urlsplit(base_url)
    connection = http.client.HTTPConnection(
        parsed.hostname, parsed.port, timeout=timeout
    )
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        raw = response.read()
        payload = json.loads(raw.decode("utf-8")) if raw else {}
        return response.status, payload
    finally:
        connection.close()


def _live_transport_threads() -> list[threading.Thread]:
    return [
        thread
        for thread in threading.enumerate()
        if thread.name == "a2h-transport-http" and thread.is_alive()
    ]


class MemoryReplayEquivalenceTests(unittest.TestCase):
    def test_happy_path_via_memory_matches_direct_replay(self) -> None:
        messages = build_happy_path()
        expected = validate_transcript(messages)

        transport = InMemoryTransport()
        result = deliver_and_validate(transport, messages)

        self.assertEqual(result.duplicates, 0)
        self.assertEqual(len(result.delivered), 15)
        self.assertEqual(result.delivered, messages)
        self.assertEqual(result.summary(), expected.summary())
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.accepted_channels, ["email"])
        self.assertEqual(transport.pending(RECRUITER["agent_id"]), 0)
        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 0)

    def test_minimal_path_jsonl_via_memory_matches_direct_replay(self) -> None:
        raw_lines = _minimal_path_lines()
        messages = [json.loads(line) for line in raw_lines]
        expected = validate_transcript(messages)

        transport = InMemoryTransport()
        # Passing JSON text exercises the wire-text send path.
        result = deliver_and_validate(transport, raw_lines)

        self.assertEqual(result.summary(), expected.summary())
        self.assertEqual(len(result.delivered), 5)
        self.assertEqual(result.delivered, messages)
        session = next(iter(result.sessions.values()))
        self.assertEqual(session.state, "closed")
        self.assertEqual(session.close_reason, "mismatch")
        self.assertEqual(transport.pending(RECRUITER["agent_id"]), 0)
        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 0)

    def test_transport_preserves_schema_valid_messages_for_replay_to_judge(self) -> None:
        messages = build_happy_path()
        response_only = messages[1]  # schema-valid, but no match.propose yet
        transport = InMemoryTransport()

        receipt = transport.send(response_only)
        fetched = transport.fetch(receipt.recipient)

        self.assertEqual(fetched, [response_only])
        with self.assertRaises(ProtocolError) as caught:
            validate_transcript(fetched)
        self.assertEqual(caught.exception.code, "unknown_session")


class MemoryQueueTests(unittest.TestCase):
    def test_multi_agent_offline_queues_keep_fifo_order_and_drain(self) -> None:
        messages = build_happy_path()
        transport = InMemoryTransport()
        for message in messages:
            transport.send(message)

        other_agent = "https://agents.example/candidate/other-02"
        third = copy.deepcopy(messages[0])
        third["id"] = "msg_other_001"
        third["session_id"] = "ses_other_001"
        third["idempotency_key"] = "idem_other_001"
        third["to"] = {"agent_id": other_agent, "role": "candidate"}
        transport.send(third)

        expected_candidate = [
            message
            for message in messages
            if message["to"]["agent_id"] == CANDIDATE["agent_id"]
        ]
        expected_recruiter = [
            message
            for message in messages
            if message["to"]["agent_id"] == RECRUITER["agent_id"]
        ]

        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), len(expected_candidate))
        self.assertEqual(transport.pending(RECRUITER["agent_id"]), len(expected_recruiter))
        self.assertEqual(transport.pending(other_agent), 1)
        self.assertEqual(transport.pending("https://agents.example/unknown"), 0)

        self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), expected_candidate)
        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 0)
        self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])

        self.assertEqual(transport.fetch(RECRUITER["agent_id"]), expected_recruiter)
        self.assertEqual(transport.fetch(other_agent), [third])
        self.assertEqual(transport.fetch("https://agents.example/unknown"), [])

    def test_queued_messages_are_isolated_from_caller_mutation(self) -> None:
        original = build_happy_path()[0]
        message = copy.deepcopy(original)
        transport = InMemoryTransport()
        transport.send(message)

        message["payload"]["message"] = "mutated after send"
        fetched = transport.fetch(CANDIDATE["agent_id"])

        self.assertEqual(fetched, [original])

    def test_invalid_message_is_rejected_before_queueing(self) -> None:
        valid = build_happy_path()[0]
        bad = copy.deepcopy(valid)
        del bad["payload"]
        transport = InMemoryTransport()

        with self.assertRaises(ProtocolError) as caught:
            transport.send(bad)
        self.assertEqual(caught.exception.code, "schema_invalid")
        with self.assertRaises(ProtocolError) as caught_text:
            transport.send(json.dumps(bad))
        self.assertEqual(caught_text.exception.code, "schema_invalid")
        with self.assertRaises(ProtocolError) as caught_list:
            transport.send("[]")
        self.assertEqual(caught_list.exception.code, "invalid_message")
        with self.assertRaises(TransportError) as caught_json:
            transport.send("{broken json")
        self.assertEqual(caught_json.exception.code, "invalid_json")
        with self.assertRaises(TransportError) as caught_copies:
            transport.send(valid, copies=0)
        self.assertEqual(caught_copies.exception.code, "invalid_copies")

        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 0)
        self.assertEqual(transport.pending(RECRUITER["agent_id"]), 0)
        self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])

    def test_duplicate_delivery_is_deduplicated_only_by_replay(self) -> None:
        messages = build_happy_path()
        expected = validate_transcript(messages)
        transport = InMemoryTransport()

        receipt = transport.send(messages[0], copies=2)
        self.assertEqual(receipt.copies, 2)
        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 2)
        duplicates = transport.fetch(CANDIDATE["agent_id"])
        self.assertEqual(duplicates, [messages[0], messages[0]])

        result = deliver_and_validate(InMemoryTransport(), messages, copies=2)
        self.assertEqual(result.duplicates, len(messages))
        self.assertEqual(len(result.delivered), len(messages))
        self.assertEqual(result.summary()["sessions"], expected.summary()["sessions"])

    def test_idempotent_retry_with_same_key_replays_as_duplicate(self) -> None:
        messages = build_happy_path()
        source = next(message for message in messages if message["id"] == "msg_010")
        insert_at = messages.index(source)
        retry = make_retry(
            source,
            new_id="msg_010_retry",
            sent_at="2026-12-25T09:24:02Z",
        )
        self.assertEqual(retry["id"], "msg_010_retry")
        self.assertEqual(retry["sent_at"], "2026-12-25T09:24:02Z")
        self.assertEqual(retry["idempotency_key"], source["idempotency_key"])
        self.assertEqual(retry["payload"], source["payload"])
        self.assertEqual(retry["from"], source["from"])
        self.assertEqual(retry["to"], source["to"])

        transcript = messages[: insert_at + 1] + [retry] + messages[insert_at + 1 :]
        transport = InMemoryTransport()
        result = deliver_and_validate(transport, transcript)
        expected = validate_transcript(messages)

        self.assertEqual(result.duplicates, 1)
        self.assertEqual(len(result.delivered), 15)
        self.assertEqual(result.summary()["sessions"], expected.summary()["sessions"])
        self.assertEqual(transport.pending(RECRUITER["agent_id"]), 0)
        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 0)

    def test_idempotency_conflict_surfaces_at_replay(self) -> None:
        messages = build_happy_path()
        source = next(message for message in messages if message["id"] == "msg_010")
        insert_at = messages.index(source)
        conflict = make_retry(
            source,
            new_id="msg_010_conflict",
            sent_at="2026-12-25T09:24:02Z",
        )
        conflict["payload"]["text"] = "conflicting retry payload"
        transcript = messages[: insert_at + 1] + [conflict] + messages[insert_at + 1 :]

        transport = InMemoryTransport()
        with self.assertRaises(ProtocolError) as caught:
            deliver_and_validate(transport, transcript)
        self.assertEqual(caught.exception.code, "idempotency_conflict")
        self.assertEqual(transport.pending(RECRUITER["agent_id"]), 0)
        self.assertEqual(transport.pending(CANDIDATE["agent_id"]), 0)

    def test_make_retry_contract(self) -> None:
        source = build_happy_path()[0]

        default = make_retry(source)
        self.assertEqual(default["id"], f"{source['id']}_retry")
        self.assertEqual(default["idempotency_key"], source["idempotency_key"])
        self.assertEqual(default["sent_at"], source["sent_at"])
        self.assertEqual(default, {**source, "id": f"{source['id']}_retry"})

        exact = make_retry(source, new_id=source["id"])
        self.assertEqual(exact, source)

        with self.assertRaises(TransportError) as caught:
            make_retry(
                source,
                new_id=source["id"],
                sent_at="2026-12-25T09:00:01Z",
            )
        self.assertEqual(caught.exception.code, "invalid_retry")


class HttpLoopbackTests(unittest.TestCase):
    def test_http_happy_path_matches_direct_replay(self) -> None:
        messages = build_happy_path()
        expected = validate_transcript(messages)

        with LocalHttpTransport(timeout=5.0) as transport:
            base_url = transport.base_url
            self.assertTrue(base_url.startswith("http://127.0.0.1:"))
            self.assertGreater(int(base_url.rsplit(":", 1)[1]), 0)
            result = deliver_and_validate(transport, messages)

        self.assertFalse(transport.is_running)
        self.assertEqual(result.duplicates, 0)
        self.assertEqual(len(result.delivered), 15)
        self.assertEqual(result.delivered, messages)
        self.assertEqual(result.summary(), expected.summary())

    def test_http_inbox_retains_until_fetch_and_drains_per_agent(self) -> None:
        messages = build_happy_path()
        with LocalHttpTransport(timeout=5.0) as transport:
            transport.send(messages[0])  # -> candidate
            transport.send(messages[1])  # -> recruiter
            transport.send(messages[2])  # -> candidate

            candidate_inbox = transport.fetch(CANDIDATE["agent_id"])
            self.assertEqual(candidate_inbox, [messages[0], messages[2]])
            self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])

            recruiter_inbox = transport.fetch(RECRUITER["agent_id"])
            self.assertEqual(recruiter_inbox, [messages[1]])
            self.assertEqual(transport.fetch(RECRUITER["agent_id"]), [])

            self.assertEqual(
                transport.fetch("https://agents.example/candidate/unknown"),
                [],
            )

    def test_http_duplicate_delivery_and_idempotent_retry(self) -> None:
        messages = build_happy_path()
        expected = validate_transcript(messages)
        source = next(message for message in messages if message["id"] == "msg_010")
        insert_at = messages.index(source)
        retry = make_retry(
            source,
            new_id="msg_010_http_retry",
            sent_at="2026-12-25T09:24:02Z",
        )
        transcript = messages[: insert_at + 1] + [retry] + messages[insert_at + 1 :]

        with LocalHttpTransport(timeout=5.0) as transport:
            receipt = transport.send(messages[0], copies=2)
            self.assertEqual(receipt.copies, 2)
            copies = transport.fetch(CANDIDATE["agent_id"])
            self.assertEqual(copies, [messages[0], messages[0]])

        with LocalHttpTransport(timeout=5.0) as transport:
            result = deliver_and_validate(transport, transcript)

        self.assertEqual(result.duplicates, 1)
        self.assertEqual(len(result.delivered), 15)
        self.assertEqual(result.summary()["sessions"], expected.summary()["sessions"])

    def test_http_invalid_messages_rejected_before_send_and_by_server(self) -> None:
        messages = build_happy_path()
        bad = copy.deepcopy(messages[0])
        del bad["payload"]

        with LocalHttpTransport(timeout=5.0) as transport:
            base_url = transport.base_url

            with self.assertRaises(ProtocolError) as caught:
                transport.send(bad)
            self.assertEqual(caught.exception.code, "schema_invalid")
            self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])

            status, payload = _raw_request(
                base_url,
                "POST",
                "/messages",
                body=json.dumps(bad).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400)
            self.assertIs(payload["ok"], False)
            self.assertEqual(payload["error"]["code"], "schema_invalid")

            status, payload = _raw_request(
                base_url,
                "POST",
                "/messages",
                body=b"{not valid json",
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400)
            self.assertEqual(payload["error"]["code"], "invalid_json")

            status, payload = _raw_request(
                base_url,
                "POST",
                "/messages",
                body=b"[]",
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400)
            self.assertEqual(payload["error"]["code"], "invalid_message")

            self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])
            self.assertEqual(transport.fetch(RECRUITER["agent_id"]), [])

    def test_http_request_body_limit_client_and_server(self) -> None:
        messages = build_happy_path()
        with LocalHttpTransport(max_body_bytes=64, timeout=5.0) as transport:
            base_url = transport.base_url
            with self.assertRaises(TransportError) as caught:
                transport.send(messages[0])
            self.assertEqual(caught.exception.code, "payload_too_large")
            self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])

            parsed = urllib.parse.urlsplit(base_url)
            connection = http.client.HTTPConnection(
                parsed.hostname, parsed.port, timeout=5.0
            )
            try:
                connection.putrequest("POST", "/messages")
                connection.putheader("Content-Type", "application/json")
                connection.putheader("Content-Length", "65")
                connection.endheaders()
                response = connection.getresponse()
                raw = response.read()
                self.assertEqual(response.status, 413)
                error = json.loads(raw.decode("utf-8"))
                self.assertIs(error["ok"], False)
                self.assertEqual(error["error"]["code"], "payload_too_large")
            finally:
                connection.close()

            self.assertEqual(transport.fetch(CANDIDATE["agent_id"]), [])
            self.assertTrue(transport.is_running)

    def test_http_error_responses_are_json_with_stable_codes(self) -> None:
        with LocalHttpTransport(timeout=5.0) as transport:
            base_url = transport.base_url

            status, payload = _raw_request(base_url, "GET", "/inbox")
            self.assertEqual(status, 400)
            self.assertEqual(payload["error"]["code"], "invalid_request")

            status, payload = _raw_request(base_url, "GET", "/unknown")
            self.assertEqual(status, 404)
            self.assertEqual(payload["error"]["code"], "not_found")

            status, payload = _raw_request(
                base_url,
                "POST",
                "/messages",
                body=b"{}",
                headers={"Content-Type": "text/plain"},
            )
            self.assertEqual(status, 415)
            self.assertEqual(payload["error"]["code"], "unsupported_media_type")

            status, payload = _raw_request(base_url, "PUT", "/messages")
            self.assertEqual(status, 405)
            self.assertEqual(payload["error"]["code"], "method_not_allowed")

    def test_http_client_timeout_is_reported(self) -> None:
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(1)
            port = listener.getsockname()[1]
            client = HttpTransportClient(
                f"http://127.0.0.1:{port}", timeout=0.25
            )
            with self.assertRaises(TransportError) as caught:
                client.send(build_happy_path()[0])
            self.assertEqual(caught.exception.code, "timeout")
        finally:
            listener.close()

    def test_http_context_managers_release_sockets_and_threads(self) -> None:
        server = HttpTransportServer(timeout=2.0)
        with server as running:
            self.assertTrue(running.is_running)
            client = HttpTransportClient(running.base_url, timeout=2.0)
            client.send(build_happy_path()[0])
            self.assertEqual(len(client.fetch(CANDIDATE["agent_id"])), 1)

        self.assertFalse(server.is_running)
        with self.assertRaises(TransportError) as caught:
            client.fetch(CANDIDATE["agent_id"])
        self.assertEqual(caught.exception.code, "connection_failed")
        with self.assertRaises(TransportError) as caught_url:
            _ = server.base_url
        self.assertEqual(caught_url.exception.code, "server_not_running")
        self.assertEqual(_live_transport_threads(), [])

        local = LocalHttpTransport(timeout=2.0)
        with local as running:
            self.assertTrue(running.is_running)
            running.send(build_happy_path()[0])
        self.assertFalse(local.is_running)
        with self.assertRaises(TransportError) as caught_local:
            local.send(build_happy_path()[0])
        self.assertEqual(caught_local.exception.code, "transport_not_started")
        self.assertEqual(_live_transport_threads(), [])

    def test_http_client_rejects_non_loopback_base_url(self) -> None:
        for url in (
            "https://127.0.0.1:1234",
            "http://example.com:1234",
            "http://127.0.0.1:1234/path",
            "not-a-url",
        ):
            with self.subTest(url=url):
                with self.assertRaises(TransportError) as caught:
                    HttpTransportClient(url)
                self.assertEqual(caught.exception.code, "invalid_base_url")


if __name__ == "__main__":
    unittest.main()
