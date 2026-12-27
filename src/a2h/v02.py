"""A2H v0.2 signed transcripts and verifiable authorization receipts.

Public reference implementation for the experimental ``a2h/0.2`` format:

* canonical JSON lines wrapped as ``{body, sig}`` with Ed25519 detached JWS
  signatures and a SHA-256 ``prev`` hash chain;
* a pinned trust manifest mapping ``agent_id`` values to keys whose ``use`` is
  ``message``, ``human``, or ``policy``;
* signed authorization receipts embedded in ``authorization.receipt`` that
  bind ``mode``, session, action, purpose, fields, scope, expiry, and a
  canonical subject hash;
* replay detection for receipt IDs and optional nonces.

The session semantics (11 message types, four-state machine, field guards)
are inherited from the v0.1 replay validator. This module does not change the
v0.1 or M1 wire formats.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
import re
import secrets
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    load_pem_private_key,
    load_pem_public_key,
)
from jsonschema import Draft202012Validator

from .constants import MESSAGE_TYPES
from .errors import ProtocolError
from .schema import parse_time, schema_root
from .session import validate_transcript

PROTOCOL = "a2h/0.2"
MESSAGE_HEADER_TYP = "a2h-v02-msg"
AUTHORIZATION_HEADER_TYP = "a2h-v02-auth"
AUTHORIZATION_DOMAIN = b"a2h-v02-authorization\n"

_KID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")
_RECEIPT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_MAX_SAFE_INTEGER = 2**53 - 1


# ---------------------------------------------------------------------------
# Canonical JSON and encoding helpers


def _check_canonical_value(value: Any, where: str = "$") -> None:
    if value is None or isinstance(value, (bool, str)):
        return
    if isinstance(value, int):
        if abs(value) > _MAX_SAFE_INTEGER:
            raise ProtocolError(
                "v02_invalid_format",
                f"{where}: v0.2 canonical JSON only allows safe integers",
            )
        return
    if isinstance(value, float):
        raise ProtocolError(
            "v02_invalid_format",
            f"{where}: v0.2 canonical JSON does not allow floating-point numbers",
        )
    if isinstance(value, list):
        for index, item in enumerate(value):
            _check_canonical_value(item, f"{where}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProtocolError(
                    "v02_invalid_format",
                    f"{where}: object keys must be strings",
                )
            _check_canonical_value(item, f"{where}.{key}")
        return
    raise ProtocolError(
        "v02_invalid_format",
        f"{where}: unsupported JSON value type {type(value).__name__}",
    )


def canonical_json(value: Any) -> bytes:
    """Return deterministic UTF-8 compact JSON for a v0.2 value.

    The subset allows objects, arrays, strings, booleans, null, and safe
    integers. Floating-point numbers and non-string object keys are rejected.
    """
    _check_canonical_value(value)
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ProtocolError(
            "v02_invalid_format", "value cannot be encoded as canonical JSON"
        ) from exc


def canonical_line(row: Mapping[str, Any]) -> str:
    """Return the canonical JSON line for a signed row (without LF)."""
    return canonical_json(row).decode("utf-8")


def line_digest(line: str) -> str:
    """Return the SHA-256 lowercase hex digest of a canonical line."""
    return hashlib.sha256(line.encode("utf-8")).hexdigest()


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value: Any, where: str) -> bytes:
    if not isinstance(value, str) or not _B64URL_RE.fullmatch(value):
        raise ProtocolError(
            "v02_invalid_format", f"{where} must be unpadded base64url"
        )
    padded = value + "=" * (-len(value) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ProtocolError(
            "v02_invalid_format", f"{where} is not valid base64url"
        ) from exc
    if _b64url_encode(raw) != value:
        raise ProtocolError(
            "v02_invalid_format", f"{where} is not canonical base64url"
        )
    return raw


def _load_private_key(value: Any) -> Ed25519PrivateKey:
    """Load an Ed25519 private key from an object, PEM string, or PEM bytes."""
    if isinstance(value, Ed25519PrivateKey):
        return value
    data = value.encode("utf-8") if isinstance(value, str) else value
    try:
        key = load_pem_private_key(data, password=None)
    except (ValueError, TypeError) as exc:
        raise ProtocolError("v02_invalid_key", "unable to load Ed25519 private key") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise ProtocolError("v02_invalid_key", "private key must be Ed25519")
    return key


def _load_public_key(pem: str) -> Ed25519PublicKey:
    try:
        key = load_pem_public_key(pem.encode("utf-8"))
    except (ValueError, TypeError) as exc:
        raise ProtocolError("v02_invalid_manifest", "invalid public key PEM") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ProtocolError("v02_invalid_manifest", "public key must be Ed25519")
    return key


# ---------------------------------------------------------------------------
# Schema loading and validation


def v02_schema_root() -> Path:
    return schema_root() / "v0.2"


@lru_cache(maxsize=None)
def _validator(relative_path: str) -> Draft202012Validator:
    path = v02_schema_root() / relative_path
    with path.open(encoding="utf-8") as handle:
        schema = json.load(handle)
    return Draft202012Validator(schema)


@lru_cache(maxsize=None)
def _body_validator() -> Draft202012Validator:
    path = v02_schema_root() / "row.schema.json"
    with path.open(encoding="utf-8") as handle:
        row_schema = json.load(handle)
    body_schema = {
        "$schema": row_schema.get(
            "$schema", "https://json-schema.org/draft/2020-12/schema"
        ),
        "$defs": row_schema["$defs"],
        "$ref": "#/$defs/body",
    }
    return Draft202012Validator(body_schema)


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
    validator: Draft202012Validator,
    instance: Any,
    label: str,
    base_path: str,
) -> None:
    errors = sorted(
        validator.iter_errors(instance),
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


def _validate_v02_body(body: Any) -> None:
    _check_schema(_body_validator(), body, "v0.2 body", "$.body")
    message_type = body["type"]
    if message_type not in MESSAGE_TYPES:
        raise ProtocolError(
            "unsupported_message_type",
            f"unsupported message type {message_type!r}",
            path="$.body.type",
        )
    _check_schema(
        _validator(f"payloads/{message_type}.schema.json"),
        body["payload"],
        f"{message_type} payload",
        "$.body.payload",
    )


def validate_v02_intent(intent: Any) -> None:
    """Validate a v0.2 Intent card and its cross-field time/range rules."""
    _check_schema(_validator("intent.schema.json"), intent, "intent", "$")
    issued_at = parse_time(intent["issued_at"], "intent.issued_at", path="$.issued_at")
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


# ---------------------------------------------------------------------------
# Trust manifest


def _strict_json_loads(text: str, where: str) -> Any:
    def reject_constant(token: str) -> Any:
        raise ProtocolError(
            "v02_invalid_format", f"{where}: non-finite number {token!r}"
        )

    def reject_float(token: str) -> Any:
        raise ProtocolError(
            "v02_invalid_format",
            f"{where}: floating-point numbers are not allowed",
        )

    try:
        return json.loads(
            text, parse_constant=reject_constant, parse_float=reject_float
        )
    except ProtocolError:
        raise
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise ProtocolError(
            "v02_invalid_format", f"{where}: invalid JSON"
        ) from exc


def _normalize_json_value(value: Any, where: str) -> Any:
    canonical = canonical_json(value)
    return _strict_json_loads(canonical.decode("utf-8"), where)


class TrustStore:
    """Validated, pinned trust manifest for an offline v0.2 verifier."""

    def __init__(self, manifest: Any) -> None:
        raw = _normalize_json_value(manifest, "trust manifest")
        _check_schema(_validator("trust.schema.json"), raw, "trust manifest", "$")
        self.manifest = raw
        self.fingerprint = hashlib.sha256(canonical_json(raw)).hexdigest()
        keys: dict[str, tuple[str, str, Ed25519PublicKey]] = {}
        fingerprints: set[bytes] = set()
        for agent_id, record in raw["agents"].items():
            for entry in record["keys"]:
                kid = entry["kid"]
                if kid in keys:
                    raise ProtocolError(
                        "v02_invalid_manifest", f"duplicate key id {kid!r}"
                    )
                public_key = _load_public_key(entry["public_key"])
                raw_public = public_key.public_bytes_raw()
                if raw_public in fingerprints:
                    raise ProtocolError(
                        "v02_invalid_manifest",
                        "public keys must be distinct across agents and uses",
                    )
                fingerprints.add(raw_public)
                keys[kid] = (agent_id, entry["use"], public_key)
        self._keys = keys

    def get_key(
        self,
        agent_id: str,
        kid: str,
        use: str,
        *,
        unknown_code: str = "v02_unknown_key",
        mismatch_code: str = "v02_key_use_mismatch",
        path: str | None = None,
    ) -> Ed25519PublicKey:
        entry = self._keys.get(kid)
        if entry is None:
            raise ProtocolError(
                unknown_code, f"unknown key id {kid!r}", path=path
            )
        key_agent, key_use, public_key = entry
        if key_agent != agent_id or key_use != use:
            raise ProtocolError(
                mismatch_code,
                f"key {kid!r} is not authorized for {agent_id!r} use {use!r}",
                path=path,
            )
        return public_key


def load_trust(trust: Mapping[str, Any] | str | bytes) -> TrustStore:
    try:
        if isinstance(trust, bytes):
            text = trust.decode("utf-8")
        elif isinstance(trust, str):
            text = trust
        else:
            text = canonical_json(trust).decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ProtocolError(
            "v02_invalid_format", "trust manifest is not valid UTF-8"
        ) from exc
    parsed = _strict_json_loads(text, "trust manifest")
    return TrustStore(parsed)


def trust_fingerprint(trust: Mapping[str, Any] | str | bytes) -> str:
    """Return the canonical SHA-256 fingerprint of a trust manifest."""
    return load_trust(trust).fingerprint


# ---------------------------------------------------------------------------
# Authorization subject bindings


def authorization_subject(body: Mapping[str, Any]) -> dict[str, Any] | None:
    """Return the canonical subject bound by an authorization receipt.

    Returns ``None`` for messages that do not carry a verifiable authorization.
    The authorization object itself is intentionally excluded to avoid
    circularity.
    """
    if not isinstance(body, Mapping):
        return None
    message_type = body.get("type")
    payload = body.get("payload")
    if not isinstance(payload, Mapping):
        return None
    if message_type == "disclosure.respond":
        if payload.get("decision") != "grant":
            return None
        grant = payload.get("grant")
        if not isinstance(grant, Mapping):
            return None
        fields = grant.get("fields")
        if not isinstance(fields, list) or not all(
            isinstance(field, str) for field in fields
        ):
            return None
        return {
            "action": "disclosure.respond",
            "session_id": body.get("session_id"),
            "reply_to": body.get("reply_to"),
            "request_id": payload.get("request_id"),
            "grant": {
                "grant_id": grant.get("grant_id"),
                "fields": sorted(fields),
                "purpose": grant.get("purpose"),
                "expires_at": grant.get("expires_at"),
            },
        }
    if message_type == "introduce.propose":
        channels = payload.get("channels")
        if not isinstance(channels, list) or not all(
            isinstance(channel, str) for channel in channels
        ):
            return None
        return {
            "action": "introduce.propose",
            "session_id": body.get("session_id"),
            "channels": sorted(channels),
            "expires_at": payload.get("expires_at"),
        }
    if message_type == "introduce.respond":
        if payload.get("decision") != "accept":
            return None
        channels = payload.get("channels")
        if not isinstance(channels, list) or not all(
            isinstance(channel, str) for channel in channels
        ):
            return None
        return {
            "action": "introduce.respond",
            "session_id": body.get("session_id"),
            "reply_to": body.get("reply_to"),
            "decision": "accept",
            "channels": sorted(channels),
        }
    return None


def _subject_hash(subject: Mapping[str, Any]) -> str:
    return hashlib.sha256(canonical_json(subject)).hexdigest()


def _expected_receipt_bindings(body: Mapping[str, Any]) -> dict[str, Any]:
    subject = authorization_subject(body)
    if subject is None:
        raise ProtocolError(
            "authorization_not_applicable",
            "this message does not carry a verifiable authorization receipt",
        )
    message_type = body["type"]
    payload = body["payload"]
    if message_type == "disclosure.respond":
        grant = payload["grant"]
        return {
            "purpose": grant["purpose"],
            "fields": sorted(grant["fields"]),
            "scope": {
                "request_id": payload["request_id"],
                "grant_id": grant["grant_id"],
            },
            "subject_hash": _subject_hash(subject),
        }
    channels = sorted(payload["channels"])
    return {
        "purpose": None,
        "fields": [],
        "scope": {"channels": channels},
        "subject_hash": _subject_hash(subject),
    }


def authorization_subject_hash(body: Mapping[str, Any]) -> str:
    subject = authorization_subject(body)
    if subject is None:
        raise ProtocolError(
            "authorization_not_applicable",
            "this message does not carry a verifiable authorization receipt",
        )
    return _subject_hash(subject)


# ---------------------------------------------------------------------------
# Signing helpers


def issue_authorization(
    body: Mapping[str, Any],
    *,
    mode: str,
    principal: str,
    issued_at: str,
    expires_at: str,
    private_key: Any,
    kid: str,
    receipt_id: str | None = None,
    nonce: str | None = None,
) -> dict[str, Any]:
    """Create a signed v0.2 ``authorization`` object for a message body.

    The message body may already include an authorization placeholder or not;
    the authorization object is excluded from the signed subject hash.
    """
    if mode not in ("policy", "human"):
        raise ProtocolError("authorization_mode_mismatch", "invalid authorization mode")
    if not isinstance(body, Mapping):
        raise ProtocolError("v02_invalid_format", "body must be an object")
    subject = authorization_subject(body)
    if subject is None:
        raise ProtocolError(
            "authorization_not_applicable",
            "this message does not carry a verifiable authorization receipt",
        )
    message_type = body.get("type")
    if message_type in ("introduce.propose", "introduce.respond") and mode != "human":
        raise ProtocolError(
            "authorization_mode_mismatch",
            f"{message_type} authorization must use mode='human'",
        )
    if not isinstance(kid, str) or not _KID_RE.fullmatch(kid):
        raise ProtocolError("v02_invalid_format", "invalid authorization key id")
    if receipt_id is None:
        receipt_id = "rcpt_" + secrets.token_hex(12)
    if not isinstance(receipt_id, str) or not _RECEIPT_ID_RE.fullmatch(receipt_id):
        raise ProtocolError("v02_invalid_format", "invalid receipt_id")
    issued_dt = parse_time(issued_at, "authorization.issued_at")
    expires_dt = parse_time(expires_at, "authorization.expires_at")
    if expires_dt <= issued_dt:
        raise ProtocolError(
            "invalid_time_range",
            "authorization.expires_at must be after authorization.issued_at",
        )
    expected = _expected_receipt_bindings(_body_for_receipt_subject(body))
    payload: dict[str, Any] = {
        "protocol": PROTOCOL,
        "receipt_id": receipt_id,
        "mode": mode,
        "session_id": body["session_id"],
        "action": message_type,
        "purpose": expected["purpose"],
        "fields": expected["fields"],
        "scope": expected["scope"],
        "subject_hash": expected["subject_hash"],
        "issued_at": issued_at,
        "expires_at": expires_at,
        "principal": principal,
        "agent_id": body["from"]["agent_id"],
    }
    if nonce is not None:
        payload["nonce"] = nonce
    header = {"alg": "EdDSA", "kid": kid, "typ": AUTHORIZATION_HEADER_TYP}
    _check_schema(
        _validator("receipt.schema.json"),
        {
            "header": header,
            "payload": payload,
            "signature": "A" * 86,
        },
        "authorization receipt",
        "$",
    )
    key = _load_private_key(private_key)
    signed = AUTHORIZATION_DOMAIN + canonical_json(header) + b"." + canonical_json(
        payload
    )
    signature = _b64url_encode(key.sign(signed))
    receipt = {"header": header, "payload": payload, "signature": signature}
    return {"mode": mode, "ref": receipt_id, "receipt": receipt}


def _body_for_receipt_subject(body: Mapping[str, Any]) -> dict[str, Any]:
    """Return a shallow body copy without authorization for binding checks."""
    copied = copy.deepcopy(dict(body))
    payload = copied.get("payload")
    if isinstance(payload, dict):
        payload.pop("authorization", None)
        grant = payload.get("grant")
        if isinstance(grant, dict):
            grant.pop("authorization", None)
    return copied


def sign_row(
    body: Mapping[str, Any],
    *,
    private_key: Any,
    kid: str,
) -> dict[str, Any]:
    """Sign a complete v0.2 body and return the ``{body, sig}`` row."""
    if not isinstance(body, Mapping):
        raise ProtocolError("v02_invalid_format", "body must be an object")
    if not isinstance(kid, str) or not _KID_RE.fullmatch(kid):
        raise ProtocolError("v02_invalid_format", "invalid message key id")
    body_copy = copy.deepcopy(dict(body))
    header = {"alg": "EdDSA", "kid": kid, "typ": MESSAGE_HEADER_TYP}
    header_b64 = _b64url_encode(canonical_json(header))
    signing_input = (
        header_b64.encode("ascii")
        + b"."
        + _b64url_encode(canonical_json(body_copy)).encode("ascii")
    )
    key = _load_private_key(private_key)
    signature = _b64url_encode(key.sign(signing_input))
    return {"body": body_copy, "sig": f"{header_b64}..{signature}"}


def append_signed_row(
    body: Mapping[str, Any],
    *,
    previous_line: str | None,
    private_key: Any,
    kid: str,
) -> tuple[dict[str, Any], str]:
    """Set ``prev`` from the previous canonical line, sign, and return row/line."""
    with_prev = copy.deepcopy(dict(body))
    with_prev["prev"] = "-" if previous_line is None else line_digest(previous_line)
    row = sign_row(with_prev, private_key=private_key, kid=kid)
    return row, canonical_line(row)


# ---------------------------------------------------------------------------
# Verification


def _parse_message_signature(sig: Any, path: str) -> tuple[str, dict[str, Any], bytes]:
    if not isinstance(sig, str) or ".." not in sig:
        raise ProtocolError("v02_invalid_signature", "malformed message signature", path=path)
    parts = sig.split("..")
    if len(parts) != 2:
        raise ProtocolError("v02_invalid_signature", "malformed message signature", path=path)
    header_b64, sig_b64 = parts
    header_bytes = _b64url_decode(header_b64, f"{path}.header")
    try:
        header = _strict_json_loads(header_bytes.decode("utf-8"), "message header")
    except UnicodeDecodeError as exc:
        raise ProtocolError(
            "v02_invalid_format", "message header is not valid UTF-8", path=path
        ) from exc
    if canonical_json(header) != header_bytes:
        raise ProtocolError(
            "v02_invalid_format", "message header is not canonical JSON", path=path
        )
    if not isinstance(header, dict) or set(header.keys()) != {"alg", "kid", "typ"}:
        raise ProtocolError("v02_invalid_signature", "invalid message header", path=path)
    if header["alg"] != "EdDSA" or header["typ"] != MESSAGE_HEADER_TYP:
        raise ProtocolError("v02_invalid_signature", "invalid message header", path=path)
    kid = header["kid"]
    if not isinstance(kid, str) or not _KID_RE.fullmatch(kid):
        raise ProtocolError("v02_invalid_signature", "invalid message key id", path=path)
    signature = _b64url_decode(sig_b64, f"{path}.signature")
    if len(signature) != 64:
        raise ProtocolError("v02_invalid_signature", "invalid signature length", path=path)
    return header_b64, header, signature


def _verify_message_signature(
    row: Mapping[str, Any], trust: TrustStore
) -> None:
    body = row["body"]
    path = "$.body.sig"
    header_b64, header, signature = _parse_message_signature(row["sig"], path)
    public_key = trust.get_key(
        body["from"]["agent_id"],
        header["kid"],
        "message",
        path=path,
    )
    signing_input = (
        header_b64.encode("ascii")
        + b"."
        + _b64url_encode(canonical_json(body)).encode("ascii")
    )
    try:
        public_key.verify(signature, signing_input)
    except InvalidSignature as exc:
        raise ProtocolError(
            "v02_invalid_signature", "message signature verification failed", path=path
        ) from exc


def _authorization_path(body: Mapping[str, Any]) -> str:
    if body["type"] == "disclosure.respond":
        return "$.body.payload.grant.authorization"
    return "$.body.payload.authorization"


def _find_authorization(body: Mapping[str, Any]) -> Mapping[str, Any] | None:
    message_type = body["type"]
    payload = body["payload"]
    if message_type == "disclosure.respond":
        if payload["decision"] != "grant":
            return None
        return payload["grant"]["authorization"]
    if message_type == "introduce.propose":
        return payload["authorization"]
    if message_type == "introduce.respond":
        if payload["decision"] != "accept":
            return None
        return payload["authorization"]
    return None


def _verify_authorization(
    body: Mapping[str, Any],
    trust: TrustStore,
    seen_receipts: set[str],
    seen_nonces: set[str],
) -> dict[str, Any] | None:
    authorization = _find_authorization(body)
    if authorization is None:
        return None
    auth_path = _authorization_path(body)
    receipt = authorization["receipt"]
    receipt_path = f"{auth_path}.receipt"
    _check_schema(
        _validator("receipt.schema.json"),
        receipt,
        "authorization receipt",
        receipt_path,
    )
    header = receipt["header"]
    payload = receipt["payload"]
    if authorization["mode"] != payload["mode"]:
        raise ProtocolError(
            "authorization_mismatch",
            "authorization.mode must equal receipt.payload.mode",
            path=auth_path,
        )
    if body["type"] in ("introduce.propose", "introduce.respond") and payload["mode"] != "human":
        raise ProtocolError(
            "authorization_mismatch",
            "introduce authorization must use human mode",
            path=auth_path,
        )
    public_key = trust.get_key(
        body["from"]["agent_id"],
        header["kid"],
        payload["mode"],
        unknown_code="authorization_unknown_key",
        mismatch_code="authorization_key_use_mismatch",
        path=receipt_path,
    )
    signature = _b64url_decode(receipt["signature"], f"{receipt_path}.signature")
    signing_input = (
        AUTHORIZATION_DOMAIN
        + canonical_json(header)
        + b"."
        + canonical_json(payload)
    )
    try:
        public_key.verify(signature, signing_input)
    except InvalidSignature as exc:
        raise ProtocolError(
            "authorization_invalid_signature",
            "authorization receipt signature verification failed",
            path=receipt_path,
        ) from exc

    if payload["protocol"] != PROTOCOL:
        raise ProtocolError("authorization_mismatch", "receipt protocol mismatch", path=receipt_path)
    if payload["session_id"] != body["session_id"]:
        raise ProtocolError("authorization_mismatch", "receipt session_id mismatch", path=receipt_path)
    if payload["action"] != body["type"]:
        raise ProtocolError("authorization_mismatch", "receipt action mismatch", path=receipt_path)
    if payload["agent_id"] != body["from"]["agent_id"]:
        raise ProtocolError("authorization_mismatch", "receipt agent_id mismatch", path=receipt_path)
    if authorization["ref"] != payload["receipt_id"]:
        raise ProtocolError("authorization_mismatch", "authorization.ref must equal receipt_id", path=auth_path)

    issued_at = parse_time(
        payload["issued_at"], "authorization.issued_at", path=f"{receipt_path}.payload.issued_at"
    )
    expires_at = parse_time(
        payload["expires_at"], "authorization.expires_at", path=f"{receipt_path}.payload.expires_at"
    )
    if expires_at <= issued_at:
        raise ProtocolError(
            "invalid_time_range",
            "authorization.expires_at must be after authorization.issued_at",
            path=f"{receipt_path}.payload.expires_at",
        )
    sent_at = parse_time(body["sent_at"], "envelope.sent_at", path="$.body.sent_at")
    if not (issued_at <= sent_at <= expires_at):
        raise ProtocolError(
            "authorization_expired",
            "authorization receipt is not valid at message sent_at",
            path=receipt_path,
        )

    expected = _expected_receipt_bindings(_body_for_receipt_subject(body))
    if payload["purpose"] != expected["purpose"]:
        raise ProtocolError("authorization_mismatch", "receipt purpose mismatch", path=receipt_path)
    if sorted(payload["fields"]) != expected["fields"]:
        raise ProtocolError("authorization_mismatch", "receipt fields mismatch", path=receipt_path)
    if payload["scope"] != expected["scope"]:
        raise ProtocolError("authorization_mismatch", "receipt scope mismatch", path=receipt_path)
    if payload["subject_hash"] != expected["subject_hash"]:
        raise ProtocolError("authorization_mismatch", "receipt subject_hash mismatch", path=receipt_path)

    receipt_id = payload["receipt_id"]
    nonce = payload.get("nonce")
    if receipt_id in seen_receipts:
        raise ProtocolError(
            "authorization_replayed",
            f"authorization receipt {receipt_id!r} was already used",
            path=receipt_path,
        )
    if nonce is not None and nonce in seen_nonces:
        raise ProtocolError(
            "authorization_replayed",
            f"authorization nonce {nonce!r} was already used",
            path=receipt_path,
        )
    seen_receipts.add(receipt_id)
    if nonce is not None:
        seen_nonces.add(nonce)
    return {
        "receipt_id": receipt_id,
        "mode": payload["mode"],
        "action": payload["action"],
        "session_id": payload["session_id"],
        "message_id": body["id"],
        "key_id": header["kid"],
    }


def verify_v02(
    log: str | bytes,
    trust: Mapping[str, Any] | str | bytes,
    *,
    trust_sha256: str | None = None,
) -> dict[str, Any]:
    """Verify a canonical ``a2h/0.2`` signed transcript offline.

    Returns a JSON-serializable summary with the v0.1 session state, the
    verified authorization receipts, and the pinned trust fingerprint.
    """
    store = load_trust(trust)
    if trust_sha256 is not None and store.fingerprint != trust_sha256:
        raise ProtocolError(
            "trust_fingerprint_mismatch",
            "trust manifest fingerprint does not match the pinned SHA-256",
        )
    if isinstance(log, str):
        raw = log.encode("utf-8")
    elif isinstance(log, bytes):
        raw = log
    else:
        raise ProtocolError("v02_invalid_format", "log must be text or bytes")
    if not raw or not raw.endswith(b"\n"):
        raise ProtocolError(
            "v02_invalid_format", "v0.2 transcript must be non-empty and end with LF"
        )
    if b"\r" in raw:
        raise ProtocolError(
            "v02_invalid_format", "v0.2 transcript lines must use LF only"
        )
    lines = raw[:-1].split(b"\n")
    if any(not line for line in lines):
        raise ProtocolError("v02_invalid_format", "blank lines are not allowed")

    bodies: list[dict[str, Any]] = []
    authorizations: list[dict[str, Any]] = []
    seen_receipts: set[str] = set()
    seen_nonces: set[str] = set()
    previous_line: bytes | None = None
    for index, line in enumerate(lines, 1):
        body: Any = None
        try:
            try:
                text = line.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ProtocolError(
                    "v02_invalid_format", "transcript is not valid UTF-8"
                ) from exc
            row = _strict_json_loads(text, "signed row")
            if canonical_json(row) != line:
                raise ProtocolError(
                    "v02_invalid_format", "v0.2 line is not canonical JSON"
                )
            _check_schema(_validator("row.schema.json"), row, "v0.2 row", "$")
            body = row["body"]
            _validate_v02_body(body)
            _verify_message_signature(row, store)
            expected_prev = (
                "-" if previous_line is None else hashlib.sha256(previous_line).hexdigest()
            )
            if body["prev"] != expected_prev:
                raise ProtocolError(
                    "v02_prev_mismatch",
                    "body.prev does not match the previous canonical line",
                    path="$.body.prev",
                )
            verified = _verify_authorization(
                body, store, seen_receipts, seen_nonces
            )
            if verified is not None:
                authorizations.append(verified)
            bodies.append(body)
            previous_line = line
        except ProtocolError as exc:
            if exc.message_index is None:
                exc.message_index = index
            if exc.message_id is None and isinstance(body, dict):
                message_id = body.get("id")
                if isinstance(message_id, str):
                    exc.message_id = message_id
            raise

    result = validate_transcript(bodies, message_validator=_validate_v02_body)
    summary = result.summary()
    summary["protocol"] = PROTOCOL
    summary["trust_sha256"] = store.fingerprint
    summary["authorizations"] = authorizations
    return summary


__all__ = [
    "PROTOCOL",
    "TrustStore",
    "append_signed_row",
    "authorization_subject",
    "authorization_subject_hash",
    "canonical_json",
    "canonical_line",
    "issue_authorization",
    "line_digest",
    "load_trust",
    "sign_row",
    "trust_fingerprint",
    "validate_v02_intent",
    "verify_v02",
]
