"""Reference pre-send disclosure policy checker for A2H v0.1.

This module is deliberately *outside* the protocol schema. It does not change
the v0.1 wire format; it models how a sender-side agent can decide whether to
answer a ``disclosure.request`` with a policy grant, deny it, or require a
local human approval receipt.

Protocol-level guards always win over local policy configuration:

* ``contact`` never enters generic disclosure, even if a policy whitelists it.
* ``identity.*`` and ``compensation.*`` always require human authorization.
* A human authorization supplied to :meth:`PolicyChecker.evaluate` must be a
  :class:`a2h.approval.VerifiedApproval` produced by the local approval
  verifier. Strings, mappings, dialogue payloads and model suggestions are
  rejected; natural language can never create a human authorization.
"""

from __future__ import annotations

import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from enum import StrEnum
from typing import Any

from .approval import VerifiedApproval
from .constants import (
    CONTACT_NAMESPACE,
    HUMAN_ONLY_NAMESPACES,
    PURPOSES,
)
from .errors import ProtocolError
from .schema import parse_time, validate_message

_SELECTOR_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*(\.\*)?$")
_NAMESPACE_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_PREFIX_RE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$")


class Sensitivity(StrEnum):
    """Coarse sensitivity classes used by the reference policy."""

    PUBLIC = "public"
    INTERNAL = "internal"
    SENSITIVE = "sensitive"


class Decision(StrEnum):
    """Policy decision for one structured disclosure request."""

    GRANT = "grant"
    DENY = "deny"
    REQUIRES_HUMAN = "requires_human"


DEFAULT_NAMESPACE_SENSITIVITY: dict[str, Sensitivity] = {
    "skills": Sensitivity.INTERNAL,
    "experience": Sensitivity.INTERNAL,
    "education": Sensitivity.INTERNAL,
    "availability": Sensitivity.INTERNAL,
    "preferences": Sensitivity.INTERNAL,
    "work": Sensitivity.INTERNAL,
    "identity": Sensitivity.SENSITIVE,
    "compensation": Sensitivity.SENSITIVE,
    "contact": Sensitivity.SENSITIVE,
}

DEFAULT_PURPOSE_RULES: dict[str, tuple[str, ...]] = {
    "matching": (
        "skills.*",
        "experience.*",
        "education.*",
        "availability.*",
        "preferences.*",
        "work.*",
        "compensation.*",
    ),
    "interview_coordination": (
        "availability.*",
        "skills.*",
        "experience.*",
        "work.*",
        "preferences.*",
    ),
    "offer_discussion": (
        "compensation.*",
        "availability.*",
        "preferences.*",
        "work.*",
    ),
    "compliance_check": (
        "identity.*",
        "education.*",
        "work.*",
        "availability.*",
        "compensation.*",
    ),
}

DEFAULT_AUTO_APPROVE: tuple[str, ...] = (
    "skills.*",
    "experience.*",
    "education.*",
    "availability.*",
    "preferences.*",
    "work.*",
)

_DENY_REASON_CODES: dict[str, str] = {
    "contact_requires_introduction": "policy",
    "sensitive_field_requires_human": "too_sensitive",
    "sensitive_level_requires_human": "too_sensitive",
    "invalid_selector": "other",
    "empty_fields": "other",
    "duplicate_field": "other",
    "purpose_not_allowed": "other",
    "purpose_not_relevant": "not_needed",
    "outside_auto_approve": "outside_mandate",
    "invalid_time_range": "other",
    "causal_time": "other",
    "request_expired": "other",
    "ttl_exceeds_policy": "policy",
    "grant_exceeds_request": "outside_mandate",
    "human_authorization_untrusted": "policy",
    "human_authorization_required": "policy",
    "human_authorization_action_mismatch": "policy",
    "human_authorization_session_mismatch": "policy",
    "human_authorization_purpose_mismatch": "policy",
    "human_authorization_scope_mismatch": "policy",
    "human_authorization_expired": "policy",
    "human_authorization_not_yet_valid": "policy",
}


def _require_valid_selector(selector: Any, where: str) -> str:
    if not isinstance(selector, str) or not _SELECTOR_RE.fullmatch(selector):
        raise ProtocolError(
            "policy_invalid", f"{where} contains invalid selector {selector!r}"
        )
    return selector


def _require_valid_namespace(namespace: Any, where: str) -> str:
    if not isinstance(namespace, str) or not _NAMESPACE_RE.fullmatch(namespace):
        raise ProtocolError(
            "policy_invalid", f"{where} contains invalid namespace {namespace!r}"
        )
    return namespace


def _normalize_sensitivity(value: Any, where: str) -> Sensitivity:
    if isinstance(value, Sensitivity):
        return value
    if isinstance(value, str):
        try:
            return Sensitivity(value)
        except ValueError:
            pass
    raise ProtocolError(
        "policy_invalid",
        f"{where} must be one of public/internal/sensitive, got {value!r}",
    )


def _in_namespace(selector: str, namespace: str) -> bool:
    return selector == namespace or selector.startswith(namespace + ".")


def _selector_covers(broad: str, narrow: str) -> bool:
    """Whether selector ``broad`` covers selector ``narrow``.

    Matches protocol section 6: ``prefix.*`` covers concrete fields and
    narrower wildcard selectors below ``prefix.``, but not ``prefix`` itself.
    """
    if broad == narrow:
        return True
    if broad.endswith(".*"):
        return narrow.startswith(broad[:-1])
    return False


def _to_datetime(value: Any, where: str) -> datetime:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ProtocolError(
                "invalid_timestamp", f"{where} must include a timezone"
            )
        return value.astimezone(timezone.utc)
    return parse_time(value, where)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _coerce_request(value: PolicyRequest | Mapping[str, Any]) -> PolicyRequest:
    if isinstance(value, PolicyRequest):
        return value
    if isinstance(value, Mapping):
        if "payload" in value and "type" in value:
            return PolicyRequest.from_message(value)
        if "sent_at" not in value:
            raise ProtocolError(
                "policy_invalid_request",
                "request mapping must include sent_at",
            )
        return PolicyRequest.from_payload(
            value,
            sent_at=value["sent_at"],  # type: ignore[arg-type]
            session_id=value.get("session_id"),  # type: ignore[arg-type]
        )
    raise ProtocolError(
        "policy_invalid_request", "request must be a PolicyRequest or mapping"
    )


@dataclass(frozen=True)
class DisclosurePolicy:
    """Configurable sender-side disclosure policy.

    ``namespace_sensitivity`` maps top-level namespaces to sensitivity classes;
    unknown namespaces use ``default_sensitivity`` (fail-closed: sensitive).
    ``auto_approve`` is an explicit selector whitelist for ``mode=policy``
    grants. Sensitive fields, local human-only namespaces, and protocol
    human-only namespaces can never be auto-approved.
    """

    purpose_rules: Mapping[str, tuple[str, ...]] = field(
        default_factory=lambda: dict(DEFAULT_PURPOSE_RULES)
    )
    auto_approve: tuple[str, ...] = DEFAULT_AUTO_APPROVE
    namespace_sensitivity: Mapping[str, Sensitivity] = field(
        default_factory=lambda: dict(DEFAULT_NAMESPACE_SENSITIVITY)
    )
    default_sensitivity: Sensitivity = Sensitivity.SENSITIVE
    extra_human_only_namespaces: tuple[str, ...] = ()
    max_request_ttl_seconds: int = 86400
    max_grant_ttl_seconds: int = 43200
    wide_wildcard_prefixes: tuple[str, ...] = ()
    policy_ref: str = "policy:reference-v0.1"

    def __post_init__(self) -> None:
        normalized_rules: dict[str, tuple[str, ...]] = {}
        for purpose, selectors in dict(self.purpose_rules).items():
            if purpose not in PURPOSES:
                raise ProtocolError(
                    "policy_invalid", f"unknown purpose {purpose!r} in purpose_rules"
                )
            if isinstance(selectors, (str, bytes)):
                raise ProtocolError(
                    "policy_invalid",
                    f"purpose_rules[{purpose!r}] must be a sequence of selectors",
                )
            selectors_tuple = tuple(selectors)
            for selector in selectors_tuple:
                _require_valid_selector(selector, f"purpose_rules[{purpose!r}]")
            normalized_rules[purpose] = selectors_tuple

        normalized_sensitivity: dict[str, Sensitivity] = {}
        for namespace, level in dict(self.namespace_sensitivity).items():
            _require_valid_namespace(namespace, "namespace_sensitivity")
            normalized_sensitivity[namespace] = _normalize_sensitivity(
                level, f"namespace_sensitivity[{namespace!r}]"
            )

        if isinstance(self.auto_approve, (str, bytes)):
            raise ProtocolError(
                "policy_invalid", "auto_approve must be a sequence of selectors"
            )
        auto_approve = tuple(self.auto_approve)
        for selector in auto_approve:
            _require_valid_selector(selector, "auto_approve")

        extra_human_only = tuple(self.extra_human_only_namespaces)
        for namespace in extra_human_only:
            _require_valid_namespace(namespace, "extra_human_only_namespaces")

        if (
            not isinstance(self.max_request_ttl_seconds, int)
            or isinstance(self.max_request_ttl_seconds, bool)
            or self.max_request_ttl_seconds <= 0
        ):
            raise ProtocolError(
                "policy_invalid", "max_request_ttl_seconds must be a positive integer"
            )
        if (
            not isinstance(self.max_grant_ttl_seconds, int)
            or isinstance(self.max_grant_ttl_seconds, bool)
            or self.max_grant_ttl_seconds <= 0
        ):
            raise ProtocolError(
                "policy_invalid", "max_grant_ttl_seconds must be a positive integer"
            )

        wide_prefixes = tuple(self.wide_wildcard_prefixes)
        for prefix in wide_prefixes:
            if not isinstance(prefix, str) or not _PREFIX_RE.fullmatch(prefix):
                raise ProtocolError(
                    "policy_invalid",
                    f"wide_wildcard_prefixes contains invalid prefix {prefix!r}",
                )

        default_sensitivity = _normalize_sensitivity(
            self.default_sensitivity, "default_sensitivity"
        )
        if (
            not isinstance(self.policy_ref, str)
            or not self.policy_ref
            or len(self.policy_ref) > 300
        ):
            raise ProtocolError(
                "policy_invalid",
                "policy_ref must be a non-empty string of at most 300 characters",
            )

        object.__setattr__(self, "purpose_rules", normalized_rules)
        object.__setattr__(self, "auto_approve", auto_approve)
        object.__setattr__(self, "namespace_sensitivity", normalized_sensitivity)
        object.__setattr__(self, "default_sensitivity", default_sensitivity)
        object.__setattr__(self, "extra_human_only_namespaces", extra_human_only)
        object.__setattr__(self, "wide_wildcard_prefixes", wide_prefixes)

    @property
    def human_only_namespaces(self) -> tuple[str, ...]:
        """Protocol human-only namespaces plus deployment-added ones."""
        return tuple(
            dict.fromkeys((*HUMAN_ONLY_NAMESPACES, *self.extra_human_only_namespaces))
        )

    def sensitivity_for(self, selector: str) -> Sensitivity:
        """Return the configured sensitivity class for a selector."""
        _require_valid_selector(selector, "sensitivity_for")
        namespace = selector.split(".", 1)[0]
        return self.namespace_sensitivity.get(namespace, self.default_sensitivity)


@dataclass(frozen=True)
class PolicyRequest:
    """Minimal structured view of a ``disclosure.request``."""

    fields: tuple[str, ...]
    purpose: str
    expires_at: str
    sent_at: str
    request_id: str | None = None
    session_id: str | None = None
    reason: str | None = None

    @classmethod
    def from_payload(
        cls,
        payload: Mapping[str, Any],
        *,
        sent_at: str,
        session_id: str | None = None,
    ) -> "PolicyRequest":
        if not isinstance(payload, Mapping):
            raise ProtocolError(
                "policy_invalid_request", "disclosure.request payload must be an object"
            )
        try:
            raw_fields = payload["fields"]
            purpose = payload["purpose"]
            expires_at = payload["expires_at"]
        except KeyError as exc:
            raise ProtocolError(
                "policy_invalid_request",
                "payload must contain fields, purpose and expires_at",
            ) from exc
        if not isinstance(raw_fields, (list, tuple)) or not all(
            isinstance(field_name, str) for field_name in raw_fields
        ):
            raise ProtocolError(
                "policy_invalid_request", "fields must be a sequence of selectors"
            )
        if not isinstance(purpose, str):
            raise ProtocolError(
                "policy_invalid_request", "purpose must be a string"
            )
        if not isinstance(expires_at, str):
            raise ProtocolError(
                "policy_invalid_request", "expires_at must be a string"
            )
        if not isinstance(sent_at, str):
            raise ProtocolError("policy_invalid_request", "sent_at must be a string")
        request_id = payload.get("request_id")
        if request_id is not None and not isinstance(request_id, str):
            raise ProtocolError(
                "policy_invalid_request", "request_id must be a string"
            )
        reason = payload.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise ProtocolError("policy_invalid_request", "reason must be a string")
        return cls(
            fields=tuple(raw_fields),
            purpose=purpose,
            expires_at=expires_at,
            sent_at=sent_at,
            request_id=request_id,
            session_id=session_id,
            reason=reason,
        )

    @classmethod
    def from_message(cls, message: Mapping[str, Any]) -> "PolicyRequest":
        """Build a request view from a validated ``disclosure.request`` envelope.

        Dialogue messages and other message types are rejected explicitly:
        free text is never a disclosure request or an authorization source.
        """
        if not isinstance(message, Mapping) or message.get("type") != "disclosure.request":
            raise ProtocolError(
                "policy_invalid_request",
                "only disclosure.request messages can be evaluated",
            )
        validate_message(dict(message))
        return cls.from_payload(
            message["payload"],
            sent_at=message["sent_at"],
            session_id=message.get("session_id"),
        )


@dataclass(frozen=True)
class PolicyIssue:
    """A stable machine-readable reason or warning emitted by the checker."""

    code: str
    message: str
    field: str | None = None


@dataclass(frozen=True)
class PolicyDecision:
    """Result of evaluating a disclosure request.

    For ``grant`` the caller can pass the decision to
    :meth:`to_disclosure_response_payload` to build a schema-shaped
    ``disclosure.respond`` payload. For ``requires_human`` the caller must
    obtain a local signed approval receipt, verify it with
    :class:`a2h.approval.ApprovalVerifier`, and evaluate again with the
    resulting :class:`a2h.approval.VerifiedApproval`.
    """

    decision: Decision
    reasons: tuple[PolicyIssue, ...] = ()
    warnings: tuple[PolicyIssue, ...] = ()
    suggested_fields: tuple[str, ...] = ()
    suggested_expires_at: str | None = None
    authorization_mode: str | None = None
    authorization_ref: str | None = None
    human_required_fields: tuple[str, ...] = ()
    purpose: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.decision, Decision):
            object.__setattr__(self, "decision", Decision(self.decision))

    @property
    def reason_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.reasons)

    @property
    def warning_codes(self) -> tuple[str, ...]:
        return tuple(issue.code for issue in self.warnings)

    @property
    def authorization(self) -> dict[str, str] | None:
        if (
            self.decision is Decision.GRANT
            and self.authorization_mode is not None
            and self.authorization_ref is not None
        ):
            return {
                "mode": self.authorization_mode,
                "ref": self.authorization_ref,
            }
        return None

    def to_disclosure_response_payload(
        self,
        request_id: str,
        *,
        grant_id: str | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        """Build a ``disclosure.respond`` payload from this decision.

        ``requires_human`` raises ``human_authorization_required`` instead of
        inventing a grant or sending an automatic denial.
        """
        if not isinstance(request_id, str) or not request_id:
            raise ProtocolError(
                "policy_invalid_request", "request_id must be a non-empty string"
            )
        if self.decision is Decision.REQUIRES_HUMAN:
            raise ProtocolError(
                "human_authorization_required",
                "a verified local human approval receipt is required before responding",
            )
        if self.decision is Decision.DENY:
            reason_code = "other"
            for issue in self.reasons:
                if issue.code in _DENY_REASON_CODES:
                    reason_code = _DENY_REASON_CODES[issue.code]
                    break
            payload: dict[str, Any] = {
                "request_id": request_id,
                "decision": "deny",
                "reason_code": reason_code,
            }
            if message is not None:
                payload["message"] = message
            return payload

        if (
            not self.suggested_fields
            or self.suggested_expires_at is None
            or self.authorization_mode not in ("policy", "human")
            or self.authorization_ref is None
            or self.purpose is None
        ):
            raise ProtocolError(
                "policy_invalid_decision",
                "grant decision is missing suggested fields, expiry, purpose or authorization",
            )
        if grant_id is None:
            grant_id = "grant_" + secrets.token_hex(8)
        payload = {
            "request_id": request_id,
            "decision": "grant",
            "grant": {
                "grant_id": grant_id,
                "fields": list(self.suggested_fields),
                "purpose": self.purpose,
                "expires_at": self.suggested_expires_at,
                "authorization": {
                    "mode": self.authorization_mode,
                    "ref": self.authorization_ref,
                },
            },
        }
        if message is not None:
            payload["message"] = message
        return payload


class PolicyChecker:
    """Evaluate disclosure requests against a :class:`DisclosurePolicy`."""

    def __init__(self, policy: DisclosurePolicy | None = None) -> None:
        self.policy = policy if policy is not None else DisclosurePolicy()

    def sensitivity_of(self, selector: str) -> Sensitivity:
        """Convenience wrapper around :meth:`DisclosurePolicy.sensitivity_for`."""
        return self.policy.sensitivity_for(selector)

    def _warnings_for_selector(self, selector: Any) -> list[PolicyIssue]:
        if not isinstance(selector, str):
            return []
        if selector in ("*", "*.*"):
            return [
                PolicyIssue(
                    "broad_wildcard",
                    f"selector {selector!r} is a root wildcard; narrow it to concrete fields",
                    selector,
                )
            ]
        if not _SELECTOR_RE.fullmatch(selector) or not selector.endswith(".*"):
            return []
        prefix = selector[:-2]
        depth = len(prefix.split(".")) if prefix else 0
        is_wide = depth <= 1 or any(
            prefix == wide_prefix or prefix.startswith(wide_prefix + ".")
            for wide_prefix in self.policy.wide_wildcard_prefixes
        )
        if is_wide:
            return [
                PolicyIssue(
                    "broad_wildcard",
                    f"selector {selector!r} covers an entire namespace or wide prefix; prefer exact fields",
                    selector,
                )
            ]
        return [
            PolicyIssue(
                "wildcard_selector",
                f"selector {selector!r} is a wildcard; review whether exact fields suffice",
                selector,
            )
        ]

    def _collect_warnings(self, selectors: Iterable[Any]) -> list[PolicyIssue]:
        warnings: list[PolicyIssue] = []
        seen: set[tuple[str, str | None]] = set()
        for selector in selectors:
            for issue in self._warnings_for_selector(selector):
                key = (issue.code, issue.field)
                if key not in seen:
                    seen.add(key)
                    warnings.append(issue)
        return warnings

    def evaluate(
        self,
        request: PolicyRequest | Mapping[str, Any],
        *,
        now: datetime | str | None = None,
        human_authorization: Any = None,
        proposed_fields: Iterable[str] | None = None,
        proposed_expires_at: datetime | str | None = None,
    ) -> PolicyDecision:
        """Evaluate a disclosure request and optionally a proposed grant.

        ``now`` is the evaluation / planned response time. It defaults to the
        request's ``sent_at``. ``human_authorization`` must be a
        :class:`a2h.approval.VerifiedApproval`; any other non-``None`` value
        (including strings, mappings and dialogue payloads) is rejected.
        """
        req = _coerce_request(request)
        policy = self.policy

        request_fields: tuple[Any, ...]
        if isinstance(req.fields, (str, bytes)):
            request_fields = ()
            request_field_types_invalid = True
        else:
            request_fields = tuple(req.fields)
            request_field_types_invalid = False

        proposed_list: tuple[Any, ...] | None = None
        proposed_type_invalid = False
        if proposed_fields is not None:
            if isinstance(proposed_fields, (str, bytes)):
                proposed_type_invalid = True
            else:
                proposed_list = tuple(proposed_fields)

        warnings = self._collect_warnings(
            list(request_fields) + (list(proposed_list) if proposed_list is not None else [])
        )

        deny_reasons: list[PolicyIssue] = []
        if request_field_types_invalid:
            deny_reasons.append(
                PolicyIssue(
                    "invalid_selector",
                    "request.fields must be a sequence of field selectors",
                )
            )
        if proposed_type_invalid:
            deny_reasons.append(
                PolicyIssue(
                    "invalid_selector",
                    "proposed fields must be a sequence of field selectors",
                )
            )
        if not request_fields and not request_field_types_invalid:
            deny_reasons.append(
                PolicyIssue("empty_fields", "request fields must not be empty")
            )

        valid_request_fields: list[str] = []
        for field_value in request_fields:
            if not isinstance(field_value, str) or field_value in ("*", "*.*") or not _SELECTOR_RE.fullmatch(field_value):
                deny_reasons.append(
                    PolicyIssue(
                        "invalid_selector",
                        f"invalid field selector {field_value!r}",
                        field_value if isinstance(field_value, str) else None,
                    )
                )
                continue
            if _in_namespace(field_value, CONTACT_NAMESPACE):
                deny_reasons.append(
                    PolicyIssue(
                        "contact_requires_introduction",
                        f"field {field_value!r} may only be exchanged through introduce.* and contact.share",
                        field_value,
                    )
                )
                continue
            valid_request_fields.append(field_value)

        if req.purpose not in PURPOSES:
            deny_reasons.append(
                PolicyIssue(
                    "purpose_not_allowed",
                    f"purpose {req.purpose!r} is not a protocol purpose",
                )
            )
        else:
            allowed_for_purpose = policy.purpose_rules.get(req.purpose, ())
            for field_value in valid_request_fields:
                if not any(
                    _selector_covers(rule, field_value)
                    for rule in allowed_for_purpose
                ):
                    deny_reasons.append(
                        PolicyIssue(
                            "purpose_not_relevant",
                            f"field {field_value!r} is not relevant to purpose {req.purpose!r}",
                            field_value,
                        )
                    )

        sent_at = _to_datetime(req.sent_at, "request.sent_at")
        expires_at = _to_datetime(req.expires_at, "request.expires_at")
        eval_time = sent_at if now is None else _to_datetime(now, "now")
        if expires_at <= sent_at:
            deny_reasons.append(
                PolicyIssue(
                    "invalid_time_range",
                    "request.expires_at must be after request.sent_at",
                )
            )
        elif expires_at - sent_at > timedelta(
            seconds=policy.max_request_ttl_seconds
        ):
            deny_reasons.append(
                PolicyIssue(
                    "ttl_exceeds_policy",
                    "request expires_at exceeds policy max_request_ttl_seconds="
                    f"{policy.max_request_ttl_seconds}",
                )
            )
        if eval_time < sent_at:
            deny_reasons.append(
                PolicyIssue(
                    "causal_time",
                    "evaluation time must not predate request.sent_at",
                )
            )
        elif eval_time > expires_at:
            deny_reasons.append(
                PolicyIssue("request_expired", "request expired before evaluation time")
            )

        if deny_reasons:
            return PolicyDecision(
                Decision.DENY,
                reasons=tuple(deny_reasons),
                warnings=tuple(warnings),
                purpose=req.purpose if isinstance(req.purpose, str) else None,
            )

        # Candidate fields are the requested fields, or a narrowed proposed grant.
        if proposed_list is None:
            candidate_fields: tuple[str, ...] = tuple(valid_request_fields)
        else:
            candidate_reasons: list[PolicyIssue] = []
            if not proposed_list:
                candidate_reasons.append(
                    PolicyIssue("empty_fields", "grant fields must not be empty")
                )
            seen_candidates: set[str] = set()
            for field_value in proposed_list:
                if (
                    not isinstance(field_value, str)
                    or field_value in ("*", "*.*")
                    or not _SELECTOR_RE.fullmatch(field_value)
                ):
                    candidate_reasons.append(
                        PolicyIssue(
                            "invalid_selector",
                            f"invalid field selector {field_value!r}",
                            field_value if isinstance(field_value, str) else None,
                        )
                    )
                    continue
                if field_value in seen_candidates:
                    candidate_reasons.append(
                        PolicyIssue(
                            "duplicate_field",
                            f"duplicate field selector {field_value!r}",
                            field_value,
                        )
                    )
                seen_candidates.add(field_value)
                if _in_namespace(field_value, CONTACT_NAMESPACE):
                    candidate_reasons.append(
                        PolicyIssue(
                            "contact_requires_introduction",
                            f"field {field_value!r} may only be exchanged through introduce.* and contact.share",
                            field_value,
                        )
                    )
                    continue
                if not any(
                    _selector_covers(requested, field_value)
                    for requested in valid_request_fields
                ):
                    candidate_reasons.append(
                        PolicyIssue(
                            "grant_exceeds_request",
                            f"grant field {field_value!r} is not covered by the request",
                            field_value,
                        )
                    )
            if candidate_reasons:
                return PolicyDecision(
                    Decision.DENY,
                    reasons=tuple(candidate_reasons),
                    warnings=tuple(warnings),
                    purpose=req.purpose,
                )
            candidate_fields = tuple(proposed_list)  # type: ignore[arg-type]

        allowed_for_purpose = policy.purpose_rules.get(req.purpose, ())
        human_required_fields: list[str] = []
        human_reasons: list[PolicyIssue] = []
        candidate_denies: list[PolicyIssue] = []

        for field_value in candidate_fields:
            if not any(
                _selector_covers(rule, field_value) for rule in allowed_for_purpose
            ):
                candidate_denies.append(
                    PolicyIssue(
                        "purpose_not_relevant",
                        f"field {field_value!r} is not relevant to purpose {req.purpose!r}",
                        field_value,
                    )
                )
                continue
            namespace = field_value.split(".", 1)[0]
            requires_human: PolicyIssue | None = None
            if namespace in HUMAN_ONLY_NAMESPACES:
                requires_human = PolicyIssue(
                    "sensitive_field_requires_human",
                    f"field {field_value!r} requires authorization.mode='human'",
                    field_value,
                )
            elif namespace in policy.extra_human_only_namespaces:
                requires_human = PolicyIssue(
                    "sensitive_field_requires_human",
                    f"field {field_value!r} is human-only under local policy",
                    field_value,
                )
            else:
                sensitivity = policy.sensitivity_for(field_value)
                if sensitivity is Sensitivity.SENSITIVE:
                    requires_human = PolicyIssue(
                        "sensitive_level_requires_human",
                        f"field {field_value!r} is classified {sensitivity.value} and requires human authorization",
                        field_value,
                    )
            if requires_human is not None:
                human_required_fields.append(field_value)
                human_reasons.append(requires_human)
                continue
            if not any(
                _selector_covers(rule, field_value) for rule in policy.auto_approve
            ):
                candidate_denies.append(
                    PolicyIssue(
                        "outside_auto_approve",
                        f"field {field_value!r} is not in the policy auto-approval whitelist",
                        field_value,
                    )
                )

        if candidate_denies:
            return PolicyDecision(
                Decision.DENY,
                reasons=tuple(candidate_denies),
                warnings=tuple(warnings),
                purpose=req.purpose,
            )

        if human_authorization is not None and not isinstance(
            human_authorization, VerifiedApproval
        ):
            return PolicyDecision(
                Decision.DENY,
                reasons=(
                    PolicyIssue(
                        "human_authorization_untrusted",
                        "human authorization must be a VerifiedApproval produced by "
                        "a2h.approval; strings, mappings, dialogue text and model "
                        "suggestions are not accepted",
                    ),
                ),
                warnings=tuple(warnings),
                purpose=req.purpose,
            )

        approval: VerifiedApproval | None = (
            human_authorization
            if isinstance(human_authorization, VerifiedApproval)
            else None
        )
        approval_expiry_cap: datetime | None = None
        if approval is not None:
            approval_issues: list[PolicyIssue] = []
            if approval.action != "disclosure.respond":
                approval_issues.append(
                    PolicyIssue(
                        "human_authorization_action_mismatch",
                        f"approval receipt is for action {approval.action!r}, not disclosure.respond",
                    )
                )
            if req.session_id is None or approval.session_id != req.session_id:
                approval_issues.append(
                    PolicyIssue(
                        "human_authorization_session_mismatch",
                        "approval receipt is bound to a different session_id",
                    )
                )
            if approval.purpose != req.purpose:
                approval_issues.append(
                    PolicyIssue(
                        "human_authorization_purpose_mismatch",
                        "approval receipt is bound to a different purpose",
                    )
                )
            approval_fields = approval.fields
            for field_value in candidate_fields:
                if not any(
                    _selector_covers(receipt_field, field_value)
                    for receipt_field in approval_fields
                ):
                    approval_issues.append(
                        PolicyIssue(
                            "human_authorization_scope_mismatch",
                            f"approval receipt does not cover field {field_value!r}",
                            field_value,
                        )
                    )
            approval_scope = approval.scope
            if "request_id" in approval_scope:
                if (
                    req.request_id is None
                    or approval_scope["request_id"] != req.request_id
                ):
                    approval_issues.append(
                        PolicyIssue(
                            "human_authorization_scope_mismatch",
                            "approval receipt is bound to a different request_id",
                        )
                    )
            approval_issued = _to_datetime(
                approval.issued_at, "approval.issued_at"
            )
            approval_expires = _to_datetime(
                approval.expires_at, "approval.expires_at"
            )
            if approval_issued > eval_time:
                approval_issues.append(
                    PolicyIssue(
                        "human_authorization_not_yet_valid",
                        "approval receipt issued_at is after the response time",
                    )
                )
            if approval_expires <= eval_time:
                approval_issues.append(
                    PolicyIssue(
                        "human_authorization_expired",
                        "approval receipt has no remaining validity window",
                    )
                )
            else:
                approval_expiry_cap = approval_expires
            if approval_issues:
                return PolicyDecision(
                    Decision.DENY,
                    reasons=tuple(approval_issues),
                    warnings=tuple(warnings),
                    purpose=req.purpose,
                )

        max_grant_cap = eval_time + timedelta(
            seconds=policy.max_grant_ttl_seconds
        )
        natural_cap = min(expires_at, max_grant_cap)

        if human_required_fields and approval is None:
            if natural_cap <= eval_time:
                return PolicyDecision(
                    Decision.DENY,
                    reasons=(
                        PolicyIssue(
                            "invalid_time_range",
                            "no grant expiry fits within the request expiry and policy TTL",
                        ),
                    ),
                    warnings=tuple(warnings),
                    purpose=req.purpose,
                )
            if natural_cap < expires_at and not any(
                issue.code == "ttl_capped" for issue in warnings
            ):
                warnings.append(
                    PolicyIssue(
                        "ttl_capped",
                        "suggested grant expiry shortened to policy max_grant_ttl_seconds",
                    )
                )
            return PolicyDecision(
                Decision.REQUIRES_HUMAN,
                reasons=(
                    PolicyIssue(
                        "human_authorization_required",
                        "human approval is required before this disclosure can be granted",
                    ),
                    *human_reasons,
                ),
                warnings=tuple(warnings),
                suggested_fields=candidate_fields,
                suggested_expires_at=_iso(natural_cap),
                authorization_mode="human",
                authorization_ref=None,
                human_required_fields=tuple(human_required_fields),
                purpose=req.purpose,
            )

        grant_cap = (
            natural_cap
            if approval_expiry_cap is None
            else min(natural_cap, approval_expiry_cap)
        )

        if proposed_expires_at is not None:
            proposed_dt = _to_datetime(proposed_expires_at, "proposed_expires_at")
            expiry_issues: list[PolicyIssue] = []
            if proposed_dt <= eval_time:
                expiry_issues.append(
                    PolicyIssue(
                        "invalid_time_range",
                        "grant expires_at must be after the response time",
                    )
                )
            if proposed_dt > expires_at:
                expiry_issues.append(
                    PolicyIssue(
                        "grant_exceeds_request",
                        "grant expires_at must not be later than request.expires_at",
                    )
                )
            if proposed_dt > max_grant_cap:
                expiry_issues.append(
                    PolicyIssue(
                        "ttl_exceeds_policy",
                        "grant expires_at exceeds policy max_grant_ttl_seconds",
                    )
                )
            if approval_expiry_cap is not None and proposed_dt > approval_expiry_cap:
                expiry_issues.append(
                    PolicyIssue(
                        "human_authorization_scope_mismatch",
                        "grant expires_at must not be later than approval receipt expires_at",
                    )
                )
            if expiry_issues:
                return PolicyDecision(
                    Decision.DENY,
                    reasons=tuple(expiry_issues),
                    warnings=tuple(warnings),
                    purpose=req.purpose,
                )
            grant_expiry = proposed_dt
        else:
            if grant_cap <= eval_time:
                return PolicyDecision(
                    Decision.DENY,
                    reasons=(
                        PolicyIssue(
                            "invalid_time_range",
                            "no grant expiry fits within request, policy and approval limits",
                        ),
                    ),
                    warnings=tuple(warnings),
                    purpose=req.purpose,
                )
            grant_expiry = grant_cap
            if grant_expiry < natural_cap:
                warnings.append(
                    PolicyIssue(
                        "approval_ttl_capped",
                        "suggested grant expiry limited by approval receipt expires_at",
                    )
                )
            elif natural_cap < expires_at and not any(
                issue.code == "ttl_capped" for issue in warnings
            ):
                warnings.append(
                    PolicyIssue(
                        "ttl_capped",
                        "suggested grant expiry shortened to policy max_grant_ttl_seconds",
                    )
                )

        if approval is not None:
            mode = "human"
            ref = approval.authorization_ref
            reason = PolicyIssue(
                "human_approved",
                f"human approval receipt {approval.receipt_id!r} verified",
            )
        else:
            mode = "policy"
            ref = policy.policy_ref
            reason = PolicyIssue(
                "auto_approved",
                "all fields are covered by the policy auto-approval whitelist",
            )

        return PolicyDecision(
            Decision.GRANT,
            reasons=(reason,),
            warnings=tuple(warnings),
            suggested_fields=candidate_fields,
            suggested_expires_at=_iso(grant_expiry),
            authorization_mode=mode,
            authorization_ref=ref,
            human_required_fields=tuple(human_required_fields),
            purpose=req.purpose,
        )

    def evaluate_grant(
        self,
        request: PolicyRequest | Mapping[str, Any],
        *,
        fields: Iterable[str],
        expires_at: datetime | str,
        now: datetime | str | None = None,
        human_authorization: Any = None,
    ) -> PolicyDecision:
        """Validate a concrete proposed grant (narrowed fields and expiry)."""
        return self.evaluate(
            request,
            now=now,
            human_authorization=human_authorization,
            proposed_fields=fields,
            proposed_expires_at=expires_at,
        )
