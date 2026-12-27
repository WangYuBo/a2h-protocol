"""Schema loading and structural validation for A2H documents."""

from __future__ import annotations

import json
import os
import re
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


def _join_path(base: str, location: str) -> str:
    if location == "$":
        return base
    return f"{base}{location[1:]}"


def _check_schema(
    relative_path: str,
    instance: Any,
    label: str,
    *,
    base_path: str = "$",
) -> None:
    errors = sorted(
        _validator(relative_path).iter_errors(instance),
        key=lambda error: [str(part) for part in error.absolute_path],
    )
    if not errors:
        return
    error = errors[0]
    location = _location(error.absolute_path)
    raise ProtocolError(
        "schema_invalid",
        f"{label} at {location}: {error.message}",
        path=_join_path(base_path, location),
    )


_RFC3339 = re.compile(
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-][0-9]{2}:[0-9]{2})$"
)


def parse_time(
    value: Any, where: str = "timestamp", *, path: str | None = None
) -> datetime:
    """Parse an RFC 3339 timestamp that includes a timezone, normalized to UTC."""
    if not isinstance(value, str) or not _RFC3339.fullmatch(value):
        raise ProtocolError(
            "invalid_timestamp",
            f"{where} must be an RFC 3339 string",
            path=path,
        )
    text = value[:-1] + "+00:00" if value.endswith(("Z", "z")) else value
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            raise ValueError("missing timezone")
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise ProtocolError(
            "invalid_timestamp",
            f"{where} is not RFC 3339: {value!r}",
            path=path,
        ) from exc


def validate_intent(intent: Any) -> None:
    """Validate an intent card against its JSON Schema and cross-field rules."""
    _check_schema("intent.schema.json", intent, "intent")
    issued_at = parse_time(
        intent["issued_at"], "intent.issued_at", path="$.issued_at"
    )
    expires_at = parse_time(
        intent["expires_at"], "intent.expires_at", path="$.expires_at"
    )
    if expires_at <= issued_at:
        raise ProtocolError(
            "invalid_time_range",
            "intent.expires_at must be after intent.issued_at",
            path="$.expires_at",
        )
    compensation = intent["facets"].get("compensation")
    if compensation is not None and compensation["max"] < compensation["min"]:
        raise ProtocolError(
            "invalid_compensation_range",
            "intent.facets.compensation.max must be >= min",
            path="$.facets.compensation.max",
        )


def _validate_message(message: Any) -> None:
    _check_schema("envelope.schema.json", message, "envelope")
    message_type = message["type"]
    if message_type not in MESSAGE_TYPES:
        raise ProtocolError(
            "unsupported_message_type",
            f"unsupported message type {message_type!r}",
            path="$.type",
        )
    _check_schema(
        f"payloads/{message_type}.schema.json",
        message["payload"],
        f"{message_type} payload",
        base_path="$.payload",
    )


def validate_message(message: Any) -> None:
    """Validate an envelope and the payload schema selected by its type."""
    try:
        _validate_message(message)
    except ProtocolError as exc:
        if exc.message_id is None and isinstance(message, dict):
            message_id = message.get("id")
            if isinstance(message_id, str):
                exc.message_id = message_id
        raise
