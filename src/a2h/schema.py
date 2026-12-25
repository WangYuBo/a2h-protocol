"""Schema loading and structural validation for A2H documents."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from .constants import MESSAGE_TYPES
from .errors import ProtocolError


def schema_root() -> Path:
    """Locate the canonical schemas/ directory."""
    override = os.environ.get("A2H_SCHEMA_DIR")
    if override:
        return Path(override).expanduser().resolve()
    root = Path(__file__).resolve().parents[2] / "schemas"
    if not (root / "envelope.schema.json").is_file():
        raise RuntimeError(
            "Cannot locate A2H schemas; run from the repository or set A2H_SCHEMA_DIR"
        )
    return root


@lru_cache(maxsize=None)
def _validator(relative_path: str) -> Draft202012Validator:
    path = schema_root() / relative_path
    with path.open(encoding="utf-8") as handle:
        schema = json.load(handle)
    return Draft202012Validator(schema)


def _location(path: Any) -> str:
    location = "$"
    for part in path:
        if isinstance(part, int):
            location += f"[{part}]"
        else:
            location += f".{part}"
    return location


def _check_schema(relative_path: str, instance: Any, label: str) -> None:
    errors = sorted(
        _validator(relative_path).iter_errors(instance),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    if not errors:
        return
    error = errors[0]
    raise ProtocolError(
        "schema_invalid",
        f"{label} at {_location(error.absolute_path)}: {error.message}",
    )


def parse_time(value: Any, where: str = "timestamp") -> datetime:
    """Parse an RFC 3339 timestamp that includes a timezone, normalized to UTC."""
    if not isinstance(value, str):
        raise ProtocolError("invalid_timestamp", f"{where} must be an RFC 3339 string")
    text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ProtocolError(
            "invalid_timestamp", f"{where} is not RFC 3339: {value!r}"
        ) from exc
    if parsed.tzinfo is None:
        raise ProtocolError(
            "invalid_timestamp", f"{where} must include a timezone offset"
        )
    return parsed.astimezone(timezone.utc)


def validate_intent(intent: Any) -> None:
    """Validate an intent card against its JSON Schema and cross-field rules."""
    _check_schema("intent.schema.json", intent, "intent")
    issued_at = parse_time(intent["issued_at"], "intent.issued_at")
    expires_at = parse_time(intent["expires_at"], "intent.expires_at")
    if expires_at <= issued_at:
        raise ProtocolError(
            "invalid_time_range", "intent.expires_at must be after intent.issued_at"
        )
    compensation = intent["facets"].get("compensation")
    if compensation is not None and compensation["max"] < compensation["min"]:
        raise ProtocolError(
            "invalid_compensation_range",
            "intent.facets.compensation.max must be >= min",
        )


def validate_message(message: Any) -> None:
    """Validate an envelope and the payload schema selected by its type."""
    _check_schema("envelope.schema.json", message, "envelope")
    message_type = message["type"]
    if message_type not in MESSAGE_TYPES:
        raise ProtocolError(
            "unsupported_message_type", f"unsupported message type {message_type!r}"
        )
    _check_schema(
        f"payloads/{message_type}.schema.json",
        message["payload"],
        f"{message_type} payload",
    )
