"""Helpers for building signed a2h/0.2 transcripts in tests and examples."""

from __future__ import annotations

import copy
import json
from typing import Any

from a2h.approval import generate_keypair
from a2h.demo import build_happy_path
from a2h.v02 import (
    canonical_line,
    issue_authorization,
    line_digest,
    sign_row,
)

RECRUITER_AGENT = "https://agents.example/recruiter/demo-01"
CANDIDATE_AGENT = "https://agents.example/candidate/demo-01"


def make_keyring() -> tuple[dict[tuple[str, str], tuple[str, str]], dict[str, Any]]:
    """Return ((agent_id, use) -> (kid, private_pem), trust_manifest)."""
    keyring: dict[tuple[str, str], tuple[str, str]] = {}
    agents: dict[str, Any] = {}
    for agent_id, short in (
        (RECRUITER_AGENT, "recruiter"),
        (CANDIDATE_AGENT, "candidate"),
    ):
        keys = []
        for use in ("message", "human", "policy"):
            private_pem, public_pem = generate_keypair()
            kid = f"{short}-{use}"
            keyring[(agent_id, use)] = (kid, private_pem)
            keys.append({"kid": kid, "use": use, "public_key": public_pem})
        agents[agent_id] = {"keys": keys}
    return keyring, {"protocol": "a2h/0.2", "agents": agents}


def make_authorization(
    body: dict[str, Any],
    keyring: dict[tuple[str, str], tuple[str, str]],
    *,
    mode: str,
    principal: str,
    issued_at: str,
    expires_at: str,
    receipt_id: str,
    nonce: str | None = None,
) -> dict[str, Any]:
    kid, private_pem = keyring[(body["from"]["agent_id"], mode)]
    return issue_authorization(
        body,
        mode=mode,
        principal=principal,
        issued_at=issued_at,
        expires_at=expires_at,
        private_key=private_pem,
        kid=kid,
        receipt_id=receipt_id,
        nonce=nonce,
    )


def build_v02_happy_path(
    keyring: dict[tuple[str, str], tuple[str, str]] | None = None,
) -> tuple[str, dict[str, Any], dict[tuple[str, str], tuple[str, str]]]:
    if keyring is None:
        keyring, trust = make_keyring()
    else:
        trust = trust_from_keyring(keyring)
    lines: list[str] = []
    previous_line: str | None = None
    for original in build_happy_path():
        body = copy.deepcopy(original)
        body["protocol"] = "a2h/0.2"
        body["prev"] = "-" if previous_line is None else line_digest(previous_line)
        message_id = body["id"]
        if message_id == "msg_004":
            grant = body["payload"]["grant"]
            grant.pop("authorization", None)
            grant["authorization"] = make_authorization(
                body,
                keyring,
                mode="policy",
                principal="principal:candidate-demo",
                issued_at="2026-12-25T09:09:00Z",
                expires_at="2026-12-26T09:00:00Z",
                receipt_id="rcpt_msg_004",
            )
        elif message_id == "msg_006":
            grant = body["payload"]["grant"]
            grant.pop("authorization", None)
            grant["authorization"] = make_authorization(
                body,
                keyring,
                mode="human",
                principal="principal:recruiter-demo",
                issued_at="2026-12-25T09:14:00Z",
                expires_at="2026-12-26T09:00:00Z",
                receipt_id="rcpt_msg_006",
            )
        elif message_id == "msg_011":
            body["payload"].pop("authorization", None)
            body["payload"]["authorization"] = make_authorization(
                body,
                keyring,
                mode="human",
                principal="principal:recruiter-demo",
                issued_at="2026-12-25T09:24:30Z",
                expires_at="2026-12-26T09:00:00Z",
                receipt_id="rcpt_msg_011",
            )
        elif message_id == "msg_012":
            body["payload"].pop("authorization", None)
            body["payload"]["authorization"] = make_authorization(
                body,
                keyring,
                mode="human",
                principal="principal:candidate-demo",
                issued_at="2026-12-25T09:29:00Z",
                expires_at="2026-12-26T09:00:00Z",
                receipt_id="rcpt_msg_012",
            )
        sender = body["from"]["agent_id"]
        kid, private_pem = keyring[(sender, "message")]
        row = sign_row(body, private_key=private_pem, kid=kid)
        line = canonical_line(row)
        lines.append(line)
        previous_line = line
    return "\n".join(lines) + "\n", trust, keyring


def trust_from_keyring(
    keyring: dict[tuple[str, str], tuple[str, str]],
) -> dict[str, Any]:
    """Rebuild a trust manifest for an existing keyring (public keys only)."""
    from a2h.approval import load_private_key
    from cryptography.hazmat.primitives import serialization

    agents: dict[str, Any] = {}
    for (agent_id, use), (kid, private_pem) in keyring.items():
        private_key = load_private_key(private_pem)
        public_pem = private_key.public_key().public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        ).decode("ascii")
        agents.setdefault(agent_id, {"keys": []})["keys"].append(
            {"kid": kid, "use": use, "public_key": public_pem}
        )
    return {"protocol": "a2h/0.2", "agents": agents}


def rebuild_log_from_bodies(
    bodies: list[dict[str, Any]],
    keyring: dict[tuple[str, str], tuple[str, str]],
) -> str:
    """Re-sign bodies and rebuild the prev hash chain after test mutations."""
    lines: list[str] = []
    previous_line: str | None = None
    for original in bodies:
        body = copy.deepcopy(original)
        body["protocol"] = "a2h/0.2"
        body["prev"] = "-" if previous_line is None else line_digest(previous_line)
        sender = body["from"]["agent_id"]
        kid, private_pem = keyring[(sender, "message")]
        row = sign_row(body, private_key=private_pem, kid=kid)
        line = canonical_line(row)
        lines.append(line)
        previous_line = line
    return "\n".join(lines) + "\n"


def parse_log_bodies(log: str) -> list[dict[str, Any]]:
    return [json.loads(line)["body"] for line in log.splitlines() if line]


__all__ = [
    "CANDIDATE_AGENT",
    "RECRUITER_AGENT",
    "build_v02_happy_path",
    "make_authorization",
    "make_keyring",
    "parse_log_bodies",
    "rebuild_log_from_bodies",
    "trust_from_keyring",
]
