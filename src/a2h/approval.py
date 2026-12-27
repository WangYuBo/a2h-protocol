"""Local human-approval receipts for A2H v0.1 reference deployments.

This module is a reference helper for the *sender side* of v0.1. It does not
change the v0.1 wire format or turn ``authorization.ref`` into a transferable
token: the receiving agent still cannot verify v0.1 ``authorization`` fields.
A verified receipt is a local, signed audit record that a Principal (or an
explicitly delegated approver) approved one bounded action for one session.

Receipts are signed with Ed25519 over a small canonical JSON structure with a
domain separator. Private keys are supplied by the caller; this module never
persists them. Tests use ephemeral keys generated in memory.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
import secrets
import threading
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    NoEncryption,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
    load_pem_public_key,
)

from .constants import CHANNELS, CONTACT_NAMESPACE, PURPOSES
from .errors import ProtocolError
from .schema import parse_time

RECEIPT_VERSION = "0.1"
RECEIPT_TYPE = "a2h-approval-receipt"
ALGORITHM = "EdDSA"
SIGNING_DOMAIN = b"a2h-approval-receipt/0.1\n"

APPROVAL_ACTIONS = (
    "disclosure.respond",
    "introduce.propose",
    "introduce.respond",
    "disclosure.revoke",
)

_REQUIRED_PAYLOAD_KEYS = frozenset(
    {
        "receipt_id",
        "session_id",
        "action",
        "purpose",
        "fields",
        "scope",
        "issued_at",
        "expires_at",
        "approver",
        "principal",
    }
)
_OPTIONAL_PAYLOAD_KEYS = frozenset({"nonce"})

_SELECTOR_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*(\.\*)?$")
_RECEIPT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,199}$")
_KEY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,99}$")
_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")

_VERIFIED_TOKEN = object()


# ---------------------------------------------------------------------------
# Key helpers


def generate_keypair() -> tuple[str, str]:
    """Generate an ephemeral Ed25519 keypair and return ``(private_pem, public_pem)``.

    The private key is PKCS#8 PEM; the public key is SubjectPublicKeyInfo PEM.
    Callers are responsible for keeping private key material out of logs and
    repositories and restricting file permissions (for example ``0600``).
    """
    private_key = Ed25519PrivateKey.generate()
    private_pem = private_key.private_bytes(
        Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
    ).decode("ascii")
    public_pem = private_key.public_key().public_bytes(
        Encoding.PEM, PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")
    return private_pem, public_pem


def load_private_key(pem: bytes | str, password: bytes | None = None) -> Ed25519PrivateKey:
    """Load an Ed25519 PKCS#8 private key from PEM."""
    data = pem.encode("utf-8") if isinstance(pem, str) else pem
    if not isinstance(data, bytes):
        raise ProtocolError(
            "approval_invalid_key", "private key must be PEM bytes or a PEM string"
        )
    try:
        key = load_pem_private_key(data, password=password)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise ProtocolError(
            "approval_invalid_key", "unable to load an Ed25519 private key PEM"
        ) from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise ProtocolError("approval_invalid_key", "private key must be Ed25519")
    return key


def load_public_key(pem: bytes | str) -> Ed25519PublicKey:
    """Load an Ed25519 public key from SubjectPublicKeyInfo PEM."""
    data = pem.encode("utf-8") if isinstance(pem, str) else pem
    if not isinstance(data, bytes):
        raise ProtocolError(
            "approval_invalid_key", "public key must be PEM bytes or a PEM string"
        )
    try:
        key = load_pem_public_key(data)
    except (ValueError, TypeError, UnsupportedAlgorithm) as exc:
        raise ProtocolError(
            "approval_invalid_key", "unable to load an Ed25519 public key PEM"
        ) from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ProtocolError("approval_invalid_key", "public key must be Ed25519")
    return key


def _coerce_private_key(value: Any) -> Ed25519PrivateKey:
    if isinstance(value, Ed25519PrivateKey):
        return value
    return load_private_key(value)


def _coerce_public_key(value: Any) -> Ed25519PublicKey:
    if isinstance(value, Ed25519PublicKey):
        return value
    return load_public_key(value)


# ---------------------------------------------------------------------------
# Canonical serialization and small validation helpers


def canonical_json(value: Any) -> bytes:
    """Deterministic compact JSON used as the signing input."""
    try:
        return json.dumps(
            value,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ProtocolError(
            "approval_invalid_format", "receipt contains non-JSON data"
        ) from exc


def _json_copy(value: Any) -> Any:
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ProtocolError(
                "approval_invalid_format", "receipt numbers must be finite"
            )
        return value
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProtocolError(
                    "approval_invalid_format", "receipt object keys must be strings"
                )
            result[key] = _json_copy(item)
        return result
    if isinstance(value, (list, tuple)):
        return [_json_copy(item) for item in value]
    raise ProtocolError(
        "approval_invalid_format",
        f"receipt contains unsupported value type {type(value).__name__}",
    )


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(text: Any) -> bytes:
    if not isinstance(text, str) or not _B64URL_RE.fullmatch(text):
        raise ProtocolError(
            "approval_invalid_format", "receipt signature is not base64url"
        )
    padded = text + "=" * (-len(text) % 4)
    try:
        raw = base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, binascii.Error) as exc:
        raise ProtocolError(
            "approval_invalid_format", "receipt signature is not valid base64url"
        ) from exc
    if _b64url_encode(raw) != text:
        raise ProtocolError(
            "approval_invalid_format", "receipt signature is not canonical base64url"
        )
    return raw


def _to_datetime(value: Any, where: str) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ProtocolError(
                "invalid_timestamp", f"{where} must include a timezone"
            )
        return value.astimezone(timezone.utc)
    return parse_time(value, where)


def _require_text(value: Any, where: str, max_len: int = 200) -> str:
    if (
        not isinstance(value, str)
        or not value
        or len(value) > max_len
        or any(ord(char) < 0x20 or ord(char) == 0x7F for char in value)
    ):
        raise ProtocolError(
            "approval_invalid_format",
            f"{where} must be a non-empty printable string of at most {max_len} characters",
        )
    return value


def _in_namespace(selector: str, namespace: str) -> bool:
    return selector == namespace or selector.startswith(namespace + ".")


def _selector_covers(broad: str, narrow: str) -> bool:
    if broad == narrow:
        return True
    if broad.endswith(".*"):
        return narrow.startswith(broad[:-1])
    return False


def _scope_covers(broad: Any, narrow: Any) -> bool:
    """Whether a receipt scope approves everything in ``narrow``.

    Arrays are treated as sets for subset comparison (e.g. approved channels
    ``["email", "im"]`` cover expected ``["email"]``); objects are matched
    recursively, allowing extra keys in the approved scope.
    """
    if isinstance(narrow, Mapping):
        if not isinstance(broad, Mapping):
            return False
        return all(
            key in broad and _scope_covers(broad[key], item)
            for key, item in narrow.items()
        )
    if isinstance(narrow, list):
        if not isinstance(broad, list):
            return False
        return all(
            any(_scope_covers(candidate, item) for candidate in broad)
            for item in narrow
        )
    if isinstance(broad, bool) or isinstance(narrow, bool):
        return isinstance(broad, bool) and isinstance(narrow, bool) and broad == narrow
    return broad == narrow


def _validate_header(header: Any) -> dict[str, Any]:
    if not isinstance(header, Mapping):
        raise ProtocolError(
            "approval_invalid_format", "receipt header must be an object"
        )
    if set(header.keys()) != {"alg", "kid", "typ", "v"}:
        raise ProtocolError(
            "approval_invalid_format", "receipt header has unexpected keys"
        )
    if header["alg"] != ALGORITHM:
        raise ProtocolError(
            "approval_invalid_format", "receipt header alg must be EdDSA"
        )
    if header["typ"] != RECEIPT_TYPE:
        raise ProtocolError(
            "approval_invalid_format", "receipt header typ is not a2h-approval-receipt"
        )
    if header["v"] != RECEIPT_VERSION:
        raise ProtocolError(
            "approval_invalid_format", "receipt header version is not 0.1"
        )
    kid = header["kid"]
    if not isinstance(kid, str) or not _KEY_ID_RE.fullmatch(kid):
        raise ProtocolError("approval_invalid_format", "receipt header kid is invalid")
    return {
        "alg": ALGORITHM,
        "kid": kid,
        "typ": RECEIPT_TYPE,
        "v": RECEIPT_VERSION,
    }


def _validate_payload(payload: Any) -> None:
    if not isinstance(payload, Mapping):
        raise ProtocolError(
            "approval_invalid_format", "receipt payload must be an object"
        )
    keys = set(payload.keys())
    if not _REQUIRED_PAYLOAD_KEYS <= keys or not keys <= (
        _REQUIRED_PAYLOAD_KEYS | _OPTIONAL_PAYLOAD_KEYS
    ):
        raise ProtocolError(
            "approval_invalid_format", "receipt payload has missing or unexpected keys"
        )

    receipt_id = payload["receipt_id"]
    if not isinstance(receipt_id, str) or not _RECEIPT_ID_RE.fullmatch(receipt_id):
        raise ProtocolError(
            "approval_invalid_format",
            "receipt_id must match [A-Za-z0-9][A-Za-z0-9._:-]{0,199}",
        )
    _require_text(payload["session_id"], "session_id")
    _require_text(payload["approver"], "approver")
    _require_text(payload["principal"], "principal")
    if "nonce" in payload:
        _require_text(payload["nonce"], "nonce")

    action = payload["action"]
    if not isinstance(action, str) or action not in APPROVAL_ACTIONS:
        raise ProtocolError(
            "approval_invalid_action", f"unsupported approval action {action!r}"
        )

    purpose = payload["purpose"]
    if purpose is not None:
        if not isinstance(purpose, str) or purpose not in PURPOSES:
            raise ProtocolError(
                "approval_invalid_purpose",
                f"purpose must be null or one of {', '.join(PURPOSES)}",
            )
    if action == "disclosure.respond" and purpose is None:
        raise ProtocolError(
            "approval_invalid_purpose",
            "disclosure.respond approval requires a protocol purpose",
        )

    fields = payload["fields"]
    if not isinstance(fields, list):
        raise ProtocolError(
            "approval_invalid_fields", "receipt fields must be a JSON array"
        )
    seen_fields: set[str] = set()
    for field in fields:
        if not isinstance(field, str) or not _SELECTOR_RE.fullmatch(field):
            raise ProtocolError(
                "approval_invalid_fields", f"invalid field selector {field!r}"
            )
        if field in seen_fields:
            raise ProtocolError(
                "approval_invalid_fields", f"duplicate field selector {field!r}"
            )
        seen_fields.add(field)
        if _in_namespace(field, CONTACT_NAMESPACE):
            raise ProtocolError(
                "contact_requires_introduction",
                f"field {field!r} may only be exchanged through introduce.* and contact.share",
            )
    if action == "disclosure.respond" and not fields:
        raise ProtocolError(
            "approval_invalid_fields",
            "disclosure.respond approval requires at least one field",
        )
    if action in ("introduce.propose", "introduce.respond", "disclosure.revoke") and fields:
        raise ProtocolError(
            "approval_invalid_fields",
            f"{action} approval must not bind disclosure fields",
        )

    scope = payload["scope"]
    if not isinstance(scope, Mapping):
        raise ProtocolError(
            "approval_invalid_scope", "receipt scope must be a JSON object"
        )
    if action in ("introduce.propose", "introduce.respond"):
        channels = scope.get("channels")
        if not isinstance(channels, list) or not channels:
            raise ProtocolError(
                "approval_invalid_scope",
                "introduce approval scope must include non-empty channels",
            )
        if any(
            not isinstance(channel, str) or channel not in CHANNELS
            for channel in channels
        ):
            raise ProtocolError(
                "approval_invalid_scope",
                "introduce approval channels must be a subset of email/phone/im",
            )
        if len(set(channels)) != len(channels):
            raise ProtocolError(
                "approval_invalid_scope",
                "introduce approval channels must not contain duplicates",
            )
    elif action == "disclosure.revoke":
        grant_id = scope.get("grant_id")
        if (
            not isinstance(grant_id, str)
            or not grant_id
            or len(grant_id) > 200
            or any(ord(char) < 0x20 or ord(char) == 0x7F for char in grant_id)
        ):
            raise ProtocolError(
                "approval_invalid_scope",
                "disclosure.revoke approval scope must include a valid grant_id",
            )
    elif action == "disclosure.respond":
        if "request_id" in scope:
            request_id = scope["request_id"]
            if (
                not isinstance(request_id, str)
                or not request_id
                or len(request_id) > 200
                or any(ord(char) < 0x20 or ord(char) == 0x7F for char in request_id)
            ):
                raise ProtocolError(
                    "approval_invalid_scope",
                    "disclosure.respond approval request_id must be a non-empty string",
                )

    issued_at = parse_time(payload["issued_at"], "receipt.issued_at")
    expires_at = parse_time(payload["expires_at"], "receipt.expires_at")
    if expires_at <= issued_at:
        raise ProtocolError(
            "invalid_time_range",
            "receipt expires_at must be after receipt issued_at",
        )


def _signing_input(header: Mapping[str, Any], payload: Mapping[str, Any]) -> bytes:
    return (
        SIGNING_DOMAIN
        + canonical_json(header)
        + b"."
        + canonical_json(payload)
    )


# ---------------------------------------------------------------------------
# Receipt signing and verification


class ApprovalSigner:
    """Sign local human-approval receipts with an Ed25519 private key."""

    def __init__(
        self,
        private_key: bytes | str | Ed25519PrivateKey,
        *,
        key_id: str = "approval-default",
    ) -> None:
        self._private_key = _coerce_private_key(private_key)
        if not isinstance(key_id, str) or not _KEY_ID_RE.fullmatch(key_id):
            raise ProtocolError(
                "approval_invalid_key",
                "key_id must match [A-Za-z0-9][A-Za-z0-9._:-]{0,99}",
            )
        self.key_id = key_id

    def sign_receipt(
        self,
        *,
        session_id: str,
        action: str,
        expires_at: str,
        approver: str,
        principal: str,
        issued_at: str,
        receipt_id: str | None = None,
        purpose: str | None = None,
        fields: Iterable[str] = (),
        scope: Mapping[str, Any] | None = None,
        nonce: str | None = None,
    ) -> dict[str, Any]:
        """Create a serializable signed receipt: ``{header, payload, signature}``."""
        if receipt_id is None:
            receipt_id = "rcpt_" + secrets.token_hex(12)
        if isinstance(fields, (str, bytes)):
            raise ProtocolError(
                "approval_invalid_fields", "fields must be a sequence of selectors"
            )
        if scope is None:
            scope_value: dict[str, Any] = {}
        elif isinstance(scope, Mapping):
            scope_value = _json_copy(dict(scope))
        else:
            raise ProtocolError(
                "approval_invalid_scope", "scope must be a JSON object"
            )

        payload: dict[str, Any] = {
            "receipt_id": receipt_id,
            "session_id": session_id,
            "action": action,
            "purpose": purpose,
            "fields": [field for field in fields],
            "scope": scope_value,
            "issued_at": issued_at,
            "expires_at": expires_at,
            "approver": approver,
            "principal": principal,
        }
        if nonce is not None:
            payload["nonce"] = nonce
        payload = _json_copy(payload)
        _validate_payload(payload)

        header = {
            "alg": ALGORITHM,
            "kid": self.key_id,
            "typ": RECEIPT_TYPE,
            "v": RECEIPT_VERSION,
        }
        signature = self._private_key.sign(_signing_input(header, payload))
        return {
            "header": header,
            "payload": payload,
            "signature": _b64url_encode(signature),
        }


class ReceiptReplayGuard:
    """In-memory seen-receipt / seen-nonce set for replay detection.

    Production deployments must persist and atomically commit consumed receipt
    IDs (for example with a database unique constraint) together with the
    authorization decision; this class is a reference/simulation helper.
    """

    def __init__(
        self,
        *,
        seen_receipts: Iterable[str] = (),
        seen_nonces: Iterable[str] = (),
    ) -> None:
        self._receipts: set[str] = set(seen_receipts)
        self._nonces: set[str] = set(seen_nonces)
        self._lock = threading.Lock()

    def consume(self, receipt_id: str, nonce: str | None = None) -> None:
        if not isinstance(receipt_id, str) or not receipt_id:
            raise ProtocolError(
                "approval_invalid_format", "receipt_id must be a non-empty string"
            )
        if nonce is not None and (not isinstance(nonce, str) or not nonce):
            raise ProtocolError(
                "approval_invalid_format", "nonce must be a non-empty string"
            )
        with self._lock:
            if receipt_id in self._receipts:
                raise ProtocolError(
                    "approval_replayed",
                    f"approval receipt {receipt_id!r} was already consumed",
                )
            if nonce is not None and nonce in self._nonces:
                raise ProtocolError(
                    "approval_replayed",
                    f"approval nonce {nonce!r} was already consumed",
                )
            self._receipts.add(receipt_id)
            if nonce is not None:
                self._nonces.add(nonce)

    def snapshot(self) -> dict[str, list[str]]:
        """Return a deterministic snapshot suitable for persistence/tests."""
        with self._lock:
            return {
                "seen_receipts": sorted(self._receipts),
                "seen_nonces": sorted(self._nonces),
            }


class VerifiedApproval:
    """Proof object returned only after successful local receipt verification.

    This object intentionally has no public constructor. Policy code can rely
    on it being produced by :class:`ApprovalVerifier`, not by dialogue text or
    model-generated mappings.
    """

    __slots__ = ("_payload", "_receipt", "_key_id")

    def __init__(
        self,
        payload: Mapping[str, Any],
        receipt: Mapping[str, Any],
        *,
        _token: object,
    ) -> None:
        if _token is not _VERIFIED_TOKEN:
            raise TypeError(
                "VerifiedApproval can only be created by ApprovalVerifier"
            )
        self._payload = _json_copy(dict(payload))
        self._receipt = _json_copy(dict(receipt))
        self._key_id = str(self._receipt["header"]["kid"])

    @property
    def receipt_id(self) -> str:
        return self._payload["receipt_id"]

    @property
    def session_id(self) -> str:
        return self._payload["session_id"]

    @property
    def action(self) -> str:
        return self._payload["action"]

    @property
    def purpose(self) -> str | None:
        return self._payload["purpose"]

    @property
    def fields(self) -> tuple[str, ...]:
        return tuple(self._payload["fields"])

    @property
    def scope(self) -> dict[str, Any]:
        return _json_copy(self._payload["scope"])

    @property
    def approver(self) -> str:
        return self._payload["approver"]

    @property
    def principal(self) -> str:
        return self._payload["principal"]

    @property
    def issued_at(self) -> str:
        return self._payload["issued_at"]

    @property
    def expires_at(self) -> str:
        return self._payload["expires_at"]

    @property
    def nonce(self) -> str | None:
        return self._payload.get("nonce")

    @property
    def key_id(self) -> str:
        return self._key_id

    @property
    def authorization_ref(self) -> str:
        """Local audit reference for v0.1 ``authorization.ref``.

        In v0.1 this is a local reference only; it is not a transferable token
        and the remote party cannot cryptographically verify it.
        """
        return f"approval:{self.receipt_id}"

    def authorization(self) -> dict[str, str]:
        """Return the v0.1 ``authorization`` object for ``human`` mode."""
        return {"mode": "human", "ref": self.authorization_ref}

    def to_receipt(self) -> dict[str, Any]:
        """Return a JSON-serializable copy of the signed receipt."""
        return _json_copy(self._receipt)

    def __repr__(self) -> str:
        return (
            f"VerifiedApproval(receipt_id={self.receipt_id!r}, "
            f"session_id={self.session_id!r}, action={self.action!r})"
        )


class ApprovalVerifier:
    """Verify signed local approval receipts against an expected action scope."""

    def __init__(
        self,
        public_key: bytes | str | Ed25519PublicKey,
        *,
        key_id: str | None = None,
        clock_skew_seconds: int = 0,
    ) -> None:
        self._public_key = _coerce_public_key(public_key)
        if key_id is not None and (
            not isinstance(key_id, str) or not _KEY_ID_RE.fullmatch(key_id)
        ):
            raise ProtocolError(
                "approval_invalid_key",
                "key_id must match [A-Za-z0-9][A-Za-z0-9._:-]{0,99}",
            )
        if (
            not isinstance(clock_skew_seconds, int)
            or isinstance(clock_skew_seconds, bool)
            or clock_skew_seconds < 0
        ):
            raise ProtocolError(
                "approval_invalid_config",
                "clock_skew_seconds must be a non-negative integer",
            )
        self.key_id = key_id
        self.clock_skew_seconds = clock_skew_seconds

    def verify_receipt(
        self,
        receipt: Mapping[str, Any],
        *,
        now: str | datetime,
        session_id: str,
        action: str,
        purpose: str | None,
        fields: Iterable[str] = (),
        scope: Mapping[str, Any] | None = None,
        replay_guard: ReceiptReplayGuard | None = None,
    ) -> VerifiedApproval:
        """Verify signature, time, session/action/purpose/fields/scope bindings.

        ``now`` is supplied by the caller (for a ``disclosure.respond`` message
        this is normally the response's ``sent_at``). ``purpose`` is the
        expected binding (pass ``None`` for actions whose receipt purpose must
        be null). Pass the expected ``fields`` for ``disclosure.respond`` and
        the expected ``scope`` for introduce/revoke actions. Pass a
        :class:`ReceiptReplayGuard` to reject duplicate consumption of a
        receipt or nonce.
        """
        if not isinstance(receipt, Mapping) or set(receipt.keys()) != {
            "header",
            "payload",
            "signature",
        }:
            raise ProtocolError(
                "approval_invalid_format",
                "receipt must contain exactly header, payload and signature",
            )
        header = _validate_header(receipt["header"])
        if self.key_id is not None and header["kid"] != self.key_id:
            raise ProtocolError(
                "approval_key_mismatch",
                "receipt was signed with an unexpected key id",
            )
        payload_raw = receipt["payload"]
        if not isinstance(payload_raw, Mapping):
            raise ProtocolError(
                "approval_invalid_format", "receipt payload must be an object"
            )
        payload = _json_copy(dict(payload_raw))
        signature = _b64url_decode(receipt["signature"])
        try:
            self._public_key.verify(signature, _signing_input(header, payload))
        except InvalidSignature as exc:
            raise ProtocolError(
                "approval_invalid_signature", "receipt signature is invalid"
            ) from exc
        _validate_payload(payload)

        issued_at = parse_time(payload["issued_at"], "receipt.issued_at")
        expires_at = parse_time(payload["expires_at"], "receipt.expires_at")
        if expires_at <= issued_at:
            raise ProtocolError(
                "invalid_time_range",
                "receipt expires_at must be after receipt issued_at",
            )
        now_dt = _to_datetime(now, "now")
        skew = timedelta(seconds=self.clock_skew_seconds)
        if now_dt < issued_at - skew:
            raise ProtocolError("approval_not_yet_valid", "receipt is not valid yet")
        if now_dt > expires_at + skew:
            raise ProtocolError("approval_expired", "receipt has expired")

        if not isinstance(action, str) or action not in APPROVAL_ACTIONS:
            raise ProtocolError(
                "approval_invalid_action", f"unsupported expected action {action!r}"
            )
        if not isinstance(session_id, str) or not session_id:
            raise ProtocolError(
                "approval_invalid_context", "session_id must be a non-empty string"
            )
        if payload["session_id"] != session_id:
            raise ProtocolError(
                "approval_session_mismatch",
                "receipt is bound to a different session_id",
            )
        if payload["action"] != action:
            raise ProtocolError(
                "approval_action_mismatch", "receipt is bound to a different action"
            )
        if payload["purpose"] != purpose:
            raise ProtocolError(
                "approval_purpose_mismatch", "receipt is bound to a different purpose"
            )

        if fields is None:
            expected_fields: tuple[str, ...] = ()
        elif isinstance(fields, (str, bytes)):
            raise ProtocolError(
                "approval_invalid_context", "fields must be a sequence of selectors"
            )
        else:
            expected_fields = tuple(fields)
        if action == "disclosure.respond" and not expected_fields:
            raise ProtocolError(
                "approval_scope_mismatch",
                "verifying disclosure.respond requires the fields being granted",
            )
        receipt_fields = payload["fields"]
        for expected in expected_fields:
            if not isinstance(expected, str) or not _SELECTOR_RE.fullmatch(expected):
                raise ProtocolError(
                    "approval_invalid_context",
                    f"invalid expected field selector {expected!r}",
                )
            if not any(
                _selector_covers(receipt_field, expected)
                for receipt_field in receipt_fields
            ):
                raise ProtocolError(
                    "approval_scope_mismatch",
                    f"approval receipt does not cover field {expected!r}",
                )

        if scope is None:
            if action in ("introduce.propose", "introduce.respond", "disclosure.revoke"):
                raise ProtocolError(
                    "approval_scope_mismatch",
                    f"verifying {action} requires the expected scope",
                )
        else:
            if not isinstance(scope, Mapping):
                raise ProtocolError(
                    "approval_invalid_context", "expected scope must be an object"
                )
            expected_scope = _json_copy(dict(scope))
            if not _scope_covers(payload["scope"], expected_scope):
                raise ProtocolError(
                    "approval_scope_mismatch",
                    "approval receipt scope does not cover the expected scope",
                )

        if replay_guard is not None:
            if not isinstance(replay_guard, ReceiptReplayGuard):
                raise ProtocolError(
                    "approval_invalid_context",
                    "replay_guard must be a ReceiptReplayGuard",
                )
            replay_guard.consume(payload["receipt_id"], payload.get("nonce"))

        return VerifiedApproval(payload, receipt, _token=_VERIFIED_TOKEN)
