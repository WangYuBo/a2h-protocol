"""Replay a causally ordered A2H transcript and enforce session semantics."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

from .constants import (
    ACTIVE_STATES,
    CONTACT_NAMESPACE,
    HUMAN_ONLY_NAMESPACES,
    ROLE_INTENT_KIND,
)
from .errors import ProtocolError
from .schema import parse_time, validate_message


@dataclass(frozen=True)
class Party:
    agent_id: str
    role: str


@dataclass
class DisclosureRequest:
    request_id: str
    message_id: str
    requester: Party
    responder: Party
    fields: list[str]
    purpose: str
    expires_at: datetime
    sent_at: datetime
    answered: bool = False


@dataclass
class Grant:
    grant_id: str
    request_id: str
    grantor: Party
    grantee: Party
    fields: list[str]
    purpose: str
    expires_at: datetime
    granted_at: datetime
    authorization_mode: str
    authorization_ref: str
    revoked_at: datetime | None = None
    revoke_message_id: str | None = None


@dataclass
class Introduction:
    proposal_message_id: str
    proposer: Party
    proposed_channels: list[str]
    expires_at: datetime
    status: str = "pending"
    accepted_channels: list[str] | None = None
    accept_message_id: str | None = None


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass
class Session:
    session_id: str
    proposer: Party
    responder: Party
    proposal_message_id: str
    proposal_expires_at: datetime
    state: str = "proposed"
    accept_message_id: str | None = None
    message_ids: set[str] = field(default_factory=set)
    requests: dict[str, DisclosureRequest] = field(default_factory=dict)
    grants: dict[str, Grant] = field(default_factory=dict)
    claim_ids: set[str] = field(default_factory=set)
    dialogue_ids: set[str] = field(default_factory=set)
    introduction: Introduction | None = None
    accepted_channels: list[str] = field(default_factory=list)
    contacts_shared: set[str] = field(default_factory=set)
    close_reason: str | None = None
    closed_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "state": self.state,
            "proposer": {"agent_id": self.proposer.agent_id, "role": self.proposer.role},
            "responder": {
                "agent_id": self.responder.agent_id,
                "role": self.responder.role,
            },
            "message_count": len(self.message_ids),
            "requests": [
                {
                    "request_id": request.request_id,
                    "requester": request.requester.agent_id,
                    "fields": list(request.fields),
                    "purpose": request.purpose,
                    "answered": request.answered,
                }
                for request in self.requests.values()
            ],
            "grants": [
                {
                    "grant_id": grant.grant_id,
                    "grantor": grant.grantor.agent_id,
                    "grantee": grant.grantee.agent_id,
                    "fields": list(grant.fields),
                    "purpose": grant.purpose,
                    "expires_at": _iso(grant.expires_at),
                    "authorization": {
                        "mode": grant.authorization_mode,
                        "ref": grant.authorization_ref,
                    },
                    "revoked_at": _iso(grant.revoked_at)
                    if grant.revoked_at is not None
                    else None,
                }
                for grant in self.grants.values()
            ],
            "introduced_channels": list(self.accepted_channels),
            "contacts_shared": sorted(self.contacts_shared),
            "close_reason": self.close_reason,
            "closed_by": self.closed_by,
        }


@dataclass
class TranscriptResult:
    sessions: dict[str, Session]
    delivered: list[dict[str, Any]]
    duplicates: int = 0

    def summary(self) -> dict[str, Any]:
        return {
            "ok": True,
            "session_count": len(self.sessions),
            "message_count": len(self.delivered),
            "duplicates": self.duplicates,
            "sessions": {
                session_id: session.to_dict()
                for session_id, session in self.sessions.items()
            },
        }


def _field_covers(grant_ref: str, field_path: str) -> bool:
    """Whether a granted selector covers a concrete claim field."""
    if grant_ref.endswith(".*"):
        return field_path.startswith(grant_ref[:-1])
    return field_path == grant_ref


def _request_covers(request_ref: str, grant_ref: str) -> bool:
    """Whether a requested selector covers a selector offered in a grant."""
    if request_ref == grant_ref:
        return True
    if request_ref.endswith(".*"):
        return grant_ref.startswith(request_ref[:-1])
    return False


def _in_namespace(selector: str, namespace: str) -> bool:
    """Whether a concrete field or selector lies inside a namespace."""
    return selector == namespace or selector.startswith(namespace + ".")


def _fingerprint(message: dict[str, Any]) -> str:
    """Identity of a logical message for idempotent retries."""
    body = {
        key: value
        for key, value in message.items()
        if key not in ("id", "sent_at", "idempotency_key")
    }
    return json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


class _Replay:
    def __init__(
        self, message_validator: Callable[[Any], None] = validate_message
    ) -> None:
        self._message_validator = message_validator
        self.sessions: dict[str, Session] = {}
        self.message_by_id: dict[str, dict[str, Any]] = {}
        self.retry_ids: dict[str, str] = {}
        self.idempotency: dict[tuple[str, str], tuple[str, str]] = {}
        self.delivered: list[dict[str, Any]] = []
        self.duplicates = 0

    def feed(self, message: dict[str, Any]) -> None:
        self._message_validator(message)
        sent_at = parse_time(
            message["sent_at"], "envelope.sent_at", path="$.sent_at"
        )
        frm = Party(message["from"]["agent_id"], message["from"]["role"])
        to = Party(message["to"]["agent_id"], message["to"]["role"])
        if frm.agent_id == to.agent_id:
            raise ProtocolError(
                "invalid_parties",
                "from.agent_id and to.agent_id must differ",
                path="$.to.agent_id",
            )
        if frm.role == to.role:
            raise ProtocolError(
                "invalid_parties",
                "from.role and to.role must differ",
                path="$.to.role",
            )

        message_id = message["id"]
        message_type = message["type"]

        if message_id in self.retry_ids:
            if self.retry_ids[message_id] != json.dumps(message, sort_keys=True):
                raise ProtocolError(
                    "duplicate_message_id", "retry id reused", path="$.id"
                )
            self.duplicates += 1
            return
        if message_id in self.message_by_id:
            if json.dumps(self.message_by_id[message_id], sort_keys=True) == json.dumps(message, sort_keys=True):
                self.duplicates += 1
                return
            raise ProtocolError(
                "duplicate_message_id",
                f"message id {message_id!r} was reused with different content",
                path="$.id",
            )

        idempotency_scope = (frm.agent_id, message["idempotency_key"])
        fingerprint = _fingerprint(message)
        if idempotency_scope in self.idempotency:
            previous_fingerprint, previous_id = self.idempotency[idempotency_scope]
            if previous_fingerprint == fingerprint:
                self.retry_ids[message_id] = json.dumps(message, sort_keys=True)
                self.duplicates += 1
                return
            raise ProtocolError(
                "idempotency_conflict",
                f"idempotency key {message['idempotency_key']!r} was already used "
                f"for message {previous_id!r} with different content",
                path="$.idempotency_key",
            )

        if message_type == "match.propose":
            self._on_match_propose(message, frm, to, sent_at)
        else:
            session = self.sessions.get(message["session_id"])
            if session is None:
                raise ProtocolError(
                    "unknown_session",
                    f"session {message['session_id']!r} has not been opened",
                    path="$.session_id",
                )
            if session.state == "closed":
                raise ProtocolError(
                    "session_closed",
                    f"session {session.session_id!r} is closed",
                    path="$.session_id",
                )
            if {frm, to} != {session.proposer, session.responder}:
                raise ProtocolError(
                    "session_party_mismatch",
                    "from/to parties do not match the session's two agents and roles",
                    path="$.from",
                )
            reply_to = message.get("reply_to")
            if reply_to is not None:
                target = self.message_by_id.get(reply_to)
                if target is None or target["session_id"] != session.session_id:
                    raise ProtocolError(
                        "invalid_reply_to",
                        f"reply_to {reply_to!r} does not reference an earlier message "
                        "in this session",
                        path="$.reply_to",
                    )
            # Check dependencies, not the timestamps of unrelated messages.
            dependencies = [session.proposal_message_id]
            if reply_to is not None:
                dependencies.append(reply_to)
            if session.accept_message_id:
                dependencies.append(session.accept_message_id)
            if any(sent_at < parse_time(self.message_by_id[k]["sent_at"]) for k in dependencies):
                raise ProtocolError(
                    "causal_time",
                    "timestamp predates its cause",
                    path="$.sent_at",
                )
            handler = getattr(self, "_on_" + message_type.replace(".", "_"))
            handler(message, session, frm, to, sent_at)

        self.message_by_id[message_id] = message
        self.idempotency[idempotency_scope] = (fingerprint, message_id)
        self.sessions[message["session_id"]].message_ids.add(message_id)
        self.delivered.append(message)

    def result(self) -> TranscriptResult:
        return TranscriptResult(
            sessions=self.sessions,
            delivered=self.delivered,
            duplicates=self.duplicates,
        )

    # --- helpers ---------------------------------------------------------

    @staticmethod
    def _require_state(session: Session, allowed: tuple[str, ...], message_type: str) -> None:
        if session.state not in allowed:
            raise ProtocolError(
                "invalid_state",
                f"{message_type} is not allowed while session is {session.state}",
            )

    @classmethod
    def _require_active(cls, session: Session, message_type: str) -> None:
        cls._require_state(session, ACTIVE_STATES, message_type)

    def _require_reply_to(
        self,
        message: dict[str, Any],
        session: Session,
        expected_type: str,
        expected_id: str | None = None,
    ) -> dict[str, Any]:
        reply_to = message.get("reply_to")
        if reply_to is None:
            raise ProtocolError(
                "missing_reply_to",
                f"{message['type']} requires reply_to",
                path="$.reply_to",
            )
        target = self.message_by_id.get(reply_to)
        if target is None or target["session_id"] != session.session_id:
            raise ProtocolError(
                "invalid_reply_to",
                f"reply_to {reply_to!r} is not part of this session",
                path="$.reply_to",
            )
        if target["type"] != expected_type:
            raise ProtocolError(
                "invalid_reply_to",
                f"{message['type']} must reply to a {expected_type} message",
                path="$.reply_to",
            )
        if expected_id is not None and reply_to != expected_id:
            raise ProtocolError(
                "invalid_reply_to",
                f"{message['type']} must reply to message {expected_id!r}",
                path="$.reply_to",
            )
        return target

    # --- handlers --------------------------------------------------------

    def _on_match_propose(
        self,
        message: dict[str, Any],
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        session_id = message["session_id"]
        if session_id in self.sessions:
            raise ProtocolError(
                "duplicate_session",
                f"session {session_id!r} already exists",
                path="$.session_id",
            )
        if message.get("reply_to") is not None:
            raise ProtocolError(
                "unexpected_reply_to",
                "match.propose must not set reply_to",
                path="$.reply_to",
            )
        payload = message["payload"]

        expected_proposer_kind = ROLE_INTENT_KIND[frm.role]
        if payload["proposer_intent"]["kind"] != expected_proposer_kind:
            raise ProtocolError(
                "intent_kind_mismatch",
                f"proposer intent must be of kind {expected_proposer_kind!r}",
                path="$.payload.proposer_intent.kind",
            )
        expected_counterparty_kind = ROLE_INTENT_KIND[to.role]
        if payload["counterparty_intent"]["kind"] != expected_counterparty_kind:
            raise ProtocolError(
                "intent_kind_mismatch",
                f"counterparty intent must be of kind {expected_counterparty_kind!r}",
                path="$.payload.counterparty_intent.kind",
            )

        expires_at = parse_time(
            payload["expires_at"],
            "match.propose.expires_at",
            path="$.payload.expires_at",
        )
        if expires_at <= sent_at:
            raise ProtocolError(
                "invalid_time_range",
                "match.propose expires_at must be after the envelope sent_at",
                path="$.payload.expires_at",
            )

        self.sessions[session_id] = Session(
            session_id=session_id,
            proposer=frm,
            responder=to,
            proposal_message_id=message["id"],
            proposal_expires_at=expires_at,
        )

    def _on_match_respond(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_state(session, ("proposed",), "match.respond")
        self._require_reply_to(
            message, session, "match.propose", session.proposal_message_id
        )
        if frm != session.responder:
            raise ProtocolError(
                "not_responder",
                "only the counterparty of match.propose may send match.respond",
                path="$.from",
            )
        if sent_at > session.proposal_expires_at:
            raise ProtocolError(
                "proposal_expired",
                "match.propose expired before this response",
                path="$.sent_at",
            )

        if message["payload"]["decision"] == "accept":
            session.accept_message_id = message["id"]
            session.state = "negotiating"
        else:
            session.state = "closed"
            session.close_reason = "declined"
            session.closed_by = frm.agent_id

    def _on_disclosure_request(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_active(session, "disclosure.request")
        payload = message["payload"]
        request_id = payload["request_id"]
        if request_id in session.requests:
            raise ProtocolError(
                "duplicate_request_id",
                f"request id {request_id!r} already exists",
                path="$.payload.request_id",
            )
        for field_index, requested_field in enumerate(payload["fields"]):
            if _in_namespace(requested_field, CONTACT_NAMESPACE):
                raise ProtocolError(
                    "contact_requires_introduction",
                    f"field {requested_field!r} may only be exchanged through "
                    "introduce.* followed by contact.share",
                    path=f"$.payload.fields[{field_index}]",
                )
        expires_at = parse_time(
            payload["expires_at"],
            "disclosure.request.expires_at",
            path="$.payload.expires_at",
        )
        if expires_at <= sent_at:
            raise ProtocolError(
                "invalid_time_range",
                "disclosure.request expires_at must be after the envelope sent_at",
                path="$.payload.expires_at",
            )
        session.requests[request_id] = DisclosureRequest(
            request_id=request_id,
            message_id=message["id"],
            requester=frm,
            responder=to,
            fields=list(payload["fields"]),
            purpose=payload["purpose"],
            expires_at=expires_at,
            sent_at=sent_at,
        )

    def _on_disclosure_respond(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_active(session, "disclosure.respond")
        payload = message["payload"]
        request_id = payload["request_id"]
        request = session.requests.get(request_id)
        if request is None:
            raise ProtocolError(
                "unknown_request",
                f"disclosure request {request_id!r} does not exist",
                path="$.payload.request_id",
            )
        if request.answered:
            raise ProtocolError(
                "request_already_answered",
                f"disclosure request {request_id!r} was already answered",
                path="$.payload.request_id",
            )
        if frm.agent_id != request.responder.agent_id:
            raise ProtocolError(
                "not_request_recipient",
                "only the recipient of a disclosure request may answer it",
                path="$.from",
            )
        target = self._require_reply_to(
            message, session, "disclosure.request", request.message_id
        )
        if target["payload"]["request_id"] != request_id:
            raise ProtocolError(
                "request_reply_mismatch",
                "reply_to points to a different disclosure request",
                path="$.payload.request_id",
            )
        if sent_at > request.expires_at:
            raise ProtocolError(
                "disclosure_request_expired",
                f"disclosure request {request_id!r} expired before this response",
                path="$.sent_at",
            )

        if payload["decision"] == "grant":
            grant_payload = payload["grant"]
            if grant_payload["purpose"] != request.purpose:
                raise ProtocolError(
                    "grant_purpose_mismatch",
                    "grant purpose must equal the request purpose",
                    path="$.payload.grant.purpose",
                )
            for field_index, granted_field in enumerate(grant_payload["fields"]):
                if not any(
                    _request_covers(requested_field, granted_field)
                    for requested_field in request.fields
                ):
                    raise ProtocolError(
                        "grant_exceeds_request",
                        f"granted field {granted_field!r} is not covered by request "
                        f"{request_id!r}",
                        path=f"$.payload.grant.fields[{field_index}]",
                    )
            authorization = grant_payload["authorization"]
            for field_index, granted_field in enumerate(grant_payload["fields"]):
                if _in_namespace(granted_field, CONTACT_NAMESPACE):
                    raise ProtocolError(
                        "contact_requires_introduction",
                        f"field {granted_field!r} may only be exchanged through "
                        "introduce.* followed by contact.share",
                        path=f"$.payload.grant.fields[{field_index}]",
                    )
                if authorization["mode"] != "human" and any(
                    _in_namespace(granted_field, namespace)
                    for namespace in HUMAN_ONLY_NAMESPACES
                ):
                    raise ProtocolError(
                        "sensitive_field_requires_human",
                        f"granted field {granted_field!r} requires "
                        "authorization.mode='human'",
                        path=f"$.payload.grant.fields[{field_index}]",
                    )
            grant_expires_at = parse_time(
                grant_payload["expires_at"],
                "disclosure.respond.grant.expires_at",
                path="$.payload.grant.expires_at",
            )
            if grant_expires_at <= sent_at:
                raise ProtocolError(
                    "invalid_time_range",
                    "grant expires_at must be after the envelope sent_at",
                    path="$.payload.grant.expires_at",
                )
            if grant_expires_at > request.expires_at:
                raise ProtocolError(
                    "grant_exceeds_request",
                    "grant expires_at must not be later than the request expires_at",
                    path="$.payload.grant.expires_at",
                )
            grant_id = grant_payload["grant_id"]
            if grant_id in session.grants:
                raise ProtocolError(
                    "duplicate_grant_id",
                    f"grant id {grant_id!r} already exists",
                    path="$.payload.grant.grant_id",
                )
            session.grants[grant_id] = Grant(
                grant_id=grant_id,
                request_id=request_id,
                grantor=frm,
                grantee=to,
                fields=list(grant_payload["fields"]),
                purpose=grant_payload["purpose"],
                expires_at=grant_expires_at,
                granted_at=sent_at,
                authorization_mode=authorization["mode"],
                authorization_ref=authorization["ref"],
            )
        request.answered = True

    def _on_disclosure_revoke(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_active(session, "disclosure.revoke")
        payload = message["payload"]
        grant_id = payload["grant_id"]
        grant = session.grants.get(grant_id)
        if grant is None:
            raise ProtocolError(
                "unknown_grant",
                f"disclosure grant {grant_id!r} does not exist",
                path="$.payload.grant_id",
            )
        if grant.grantor.agent_id != frm.agent_id:
            raise ProtocolError(
                "not_grantor",
                "only the grantor may revoke a disclosure grant",
                path="$.from",
            )
        if grant.revoked_at is not None:
            raise ProtocolError(
                "grant_already_revoked",
                f"disclosure grant {grant_id!r} was already revoked",
                path="$.payload.grant_id",
            )
        if sent_at < grant.granted_at:
            raise ProtocolError(
                "causal_time",
                "revocation predates grant",
                path="$.sent_at",
            )
        grant.revoked_at = sent_at
        grant.revoke_message_id = message["id"]

    def _on_evidence_share(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_active(session, "evidence.share")
        new_claim_ids: list[str] = []
        for claim_index, claim in enumerate(message["payload"]["claims"]):
            claim_path = f"$.payload.claims[{claim_index}]"
            claim_id = claim["claim_id"]
            if claim_id in session.claim_ids or claim_id in new_claim_ids:
                raise ProtocolError(
                    "duplicate_claim_id",
                    f"claim id {claim_id!r} already exists",
                    path=f"{claim_path}.claim_id",
                )
            if _in_namespace(claim["field"], CONTACT_NAMESPACE):
                raise ProtocolError(
                    "contact_requires_introduction",
                    f"claim field {claim['field']!r} may only be exchanged through "
                    "introduce.* followed by contact.share",
                    path=f"{claim_path}.field",
                )
            grant = session.grants.get(claim["grant_ref"])
            if grant is None:
                raise ProtocolError(
                    "unknown_grant",
                    f"disclosure grant {claim['grant_ref']!r} does not exist",
                    path=f"{claim_path}.grant_ref",
                )
            if (
                grant.grantor.agent_id != frm.agent_id
                or grant.grantee.agent_id != to.agent_id
            ):
                raise ProtocolError(
                    "grant_party_mismatch",
                    "evidence may only be shared by a grant's grantor with its grantee",
                    path=f"{claim_path}.grant_ref",
                )
            if grant.revoked_at is not None:
                raise ProtocolError(
                    "grant_revoked",
                    f"disclosure grant {grant.grant_id!r} has been revoked",
                    path=f"{claim_path}.grant_ref",
                )
            if sent_at < grant.granted_at:
                raise ProtocolError(
                    "causal_time",
                    "claim predates grant",
                    path="$.sent_at",
                )
            if sent_at > grant.expires_at:
                raise ProtocolError(
                    "grant_expired",
                    f"disclosure grant {grant.grant_id!r} has expired",
                    path=f"{claim_path}.grant_ref",
                )
            if not any(
                _field_covers(granted_field, claim["field"])
                for granted_field in grant.fields
            ):
                raise ProtocolError(
                    "disclosure_outside_grant",
                    f"claim field {claim['field']!r} is not covered by grant "
                    f"{grant.grant_id!r}",
                    path=f"{claim_path}.field",
                )
            new_claim_ids.append(claim_id)
        session.claim_ids.update(new_claim_ids)

    def _on_dialogue_message(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_active(session, "dialogue.message")
        dialogue_id = message["payload"]["message_id"]
        if dialogue_id in session.dialogue_ids:
            raise ProtocolError(
                "duplicate_dialogue_id",
                f"dialogue message id {dialogue_id!r} already exists",
                path="$.payload.message_id",
            )
        session.dialogue_ids.add(dialogue_id)

    def _on_introduce_propose(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_state(session, ("negotiating",), "introduce.propose")
        current = session.introduction
        if current is not None and current.status == "pending":
            if sent_at <= current.expires_at:
                raise ProtocolError(
                    "introduction_pending",
                    "an introduction proposal is already awaiting a response",
                    path="$.payload",
                )
        payload = message["payload"]
        expires_at = parse_time(
            payload["expires_at"],
            "introduce.propose.expires_at",
            path="$.payload.expires_at",
        )
        if expires_at <= sent_at:
            raise ProtocolError(
                "invalid_time_range",
                "introduce.propose expires_at must be after the envelope sent_at",
                path="$.payload.expires_at",
            )
        session.introduction = Introduction(
            proposal_message_id=message["id"],
            proposer=frm,
            proposed_channels=list(payload["channels"]),
            expires_at=expires_at,
        )

    def _on_introduce_respond(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_state(session, ("negotiating",), "introduce.respond")
        introduction = session.introduction
        if introduction is None or introduction.status != "pending":
            raise ProtocolError(
                "no_pending_introduction",
                "there is no pending introduction proposal to answer",
                path="$.reply_to",
            )
        self._require_reply_to(
            message,
            session,
            "introduce.propose",
            introduction.proposal_message_id,
        )
        if frm.agent_id == introduction.proposer.agent_id:
            raise ProtocolError(
                "not_introduction_responder",
                "the proposer of an introduction cannot answer it",
                path="$.from",
            )
        if sent_at > introduction.expires_at:
            raise ProtocolError(
                "introduction_expired",
                "the introduction proposal expired before this response",
                path="$.sent_at",
            )

        payload = message["payload"]
        if payload["decision"] == "accept":
            channels = list(payload["channels"])
            if not set(channels) <= set(introduction.proposed_channels):
                raise ProtocolError(
                    "channel_not_proposed",
                    "accepted channels must be a subset of the proposed channels",
                    path="$.payload.channels",
                )
            introduction.status = "accepted"
            introduction.accepted_channels = channels
            introduction.accept_message_id = message["id"]
            session.accepted_channels = channels
            session.state = "introduced"
        else:
            introduction.status = "declined"

    def _on_contact_share(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        self._require_state(session, ("introduced",), "contact.share")
        introduction = session.introduction
        if introduction is None or introduction.accept_message_id is None:
            raise ProtocolError(
                "missing_introduction",
                "contact.share requires an accepted introduction",
                path="$.reply_to",
            )
        self._require_reply_to(
            message, session, "introduce.respond", introduction.accept_message_id
        )
        if frm.agent_id in session.contacts_shared:
            raise ProtocolError(
                "contact_already_shared",
                "each party may share contact details only once per session",
                path="$.from",
            )
        channels = message["payload"]["channels"]
        if set(channels) != set(session.accepted_channels):
            raise ProtocolError(
                "contact_channel_mismatch",
                "contact.share must provide exactly the accepted channels: "
                + ", ".join(session.accepted_channels),
                path="$.payload.channels",
            )
        session.contacts_shared.add(frm.agent_id)

    def _on_session_close(
        self,
        message: dict[str, Any],
        session: Session,
        frm: Party,
        to: Party,
        sent_at: datetime,
    ) -> None:
        session.state = "closed"
        session.close_reason = message["payload"]["reason_code"]
        session.closed_by = frm.agent_id


def validate_transcript(
    messages: Iterable[dict[str, Any]],
    *,
    message_validator: Callable[[Any], None] = validate_message,
) -> TranscriptResult:
    """Validate an ordered transcript and return its resulting session state.

    Messages must be supplied in causal order. Exact duplicate deliveries and
    retries carrying the same sender-scoped idempotency key are ignored.
    """
    replay = _Replay(message_validator)
    for message_index, message in enumerate(messages, 1):
        try:
            if not isinstance(message, dict):
                raise ProtocolError(
                    "invalid_message",
                    f"message #{message_index} must be a JSON object",
                    path="$",
                )
            replay.feed(message)
        except ProtocolError as exc:
            if exc.message_index is None:
                exc.message_index = message_index
            if exc.message_id is None and isinstance(message, dict):
                message_id = message.get("id")
                if isinstance(message_id, str):
                    exc.message_id = message_id
            raise
    return replay.result()
