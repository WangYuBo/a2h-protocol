"""Shared fixtures for A2H tests."""

from __future__ import annotations

from typing import Any

from a2h.demo import (
    CANDIDATE,
    RECRUITER,
    _message,
    build_happy_path,
)
from a2h.errors import ProtocolError
from a2h.session import validate_transcript


def happy() -> list[dict[str, Any]]:
    return build_happy_path()


def prefix_through(message_id: str) -> list[dict[str, Any]]:
    messages = happy()
    for index, message in enumerate(messages):
        if message["id"] == message_id:
            return messages[: index + 1]
    raise KeyError(message_id)


def message(
    message_id: str,
    message_type: str,
    sent_at: str,
    sender: dict[str, str],
    recipient: dict[str, str],
    payload: dict[str, Any],
    *,
    reply_to: str | None = None,
) -> dict[str, Any]:
    return _message(
        message_id=message_id,
        message_type=message_type,
        sent_at=sent_at,
        sender=sender,
        recipient=recipient,
        payload=payload,
        reply_to=reply_to,
    )


def expect_error(
    test_case: Any, messages: list[dict[str, Any]], code: str
) -> ProtocolError:
    with test_case.assertRaises(ProtocolError) as caught:
        validate_transcript(messages)
    test_case.assertEqual(caught.exception.code, code, str(caught.exception))
    return caught.exception


__all__ = [
    "CANDIDATE",
    "RECRUITER",
    "expect_error",
    "happy",
    "message",
    "prefix_through",
]
