"""Deterministic, fictional happy-path scenario used by `a2h demo`."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .schema import validate_intent

REPO_ROOT = Path(__file__).resolve().parents[2]
EXAMPLES_DIR = REPO_ROOT / "examples"

SESSION_ID = "ses_demo_20261225_001"
RECRUITER = {
    "agent_id": "https://agents.example/recruiter/demo-01",
    "role": "recruiter",
}
CANDIDATE = {
    "agent_id": "https://agents.example/candidate/demo-01",
    "role": "candidate",
}
EXPIRES_AT = "2026-12-26T09:00:00Z"


def _at(minute: int, second: int = 0) -> str:
    return f"2026-12-25T09:{minute:02d}:{second:02d}Z"


def load_intents() -> tuple[dict[str, Any], dict[str, Any]]:
    """Load and validate the fictional intent cards shipped in examples/intents."""
    intent_dir = EXAMPLES_DIR / "intents"
    with (intent_dir / "recruiter-job.json").open(encoding="utf-8") as handle:
        job = json.load(handle)
    with (intent_dir / "candidate-intent.json").open(encoding="utf-8") as handle:
        candidate = json.load(handle)
    validate_intent(job)
    validate_intent(candidate)
    return job, candidate


def _message(
    *,
    message_id: str,
    message_type: str,
    sent_at: str,
    sender: dict[str, str],
    recipient: dict[str, str],
    payload: dict[str, Any],
    reply_to: str | None = None,
) -> dict[str, Any]:
    message: dict[str, Any] = {
        "protocol": "a2h/0.1",
        "id": message_id,
        "type": message_type,
        "session_id": SESSION_ID,
        "from": dict(sender),
        "to": dict(recipient),
        "sent_at": sent_at,
        "idempotency_key": f"idem_{message_id}",
        "payload": payload,
    }
    if reply_to is not None:
        message["reply_to"] = reply_to
    return message


def build_happy_path() -> list[dict[str, Any]]:
    """Build the 15-message fictional happy-path transcript."""
    job, candidate_intent = load_intents()

    return [
        _message(
            message_id="msg_001",
            message_type="match.propose",
            sent_at=_at(0),
            sender=RECRUITER,
            recipient=CANDIDATE,
            payload={
                "proposer_intent": {
                    "intent_id": job["intent_id"],
                    "version": job["version"],
                    "kind": job["kind"],
                },
                "counterparty_intent": {
                    "intent_id": candidate_intent["intent_id"],
                    "version": candidate_intent["version"],
                    "kind": candidate_intent["kind"],
                },
                "basis": [
                    {
                        "dimension": "domain",
                        "assessment": "strong",
                        "note": "双方公开意图均聚焦支付/清算后端。",
                    },
                    {
                        "dimension": "seniority",
                        "assessment": "strong",
                        "note": "岗位要求高级，候选人公开意图为高级。",
                    },
                    {
                        "dimension": "location_and_work_mode",
                        "assessment": "strong",
                        "note": "上海，混合办公，双方一致。",
                    },
                    {
                        "dimension": "availability",
                        "assessment": "partial",
                        "note": "岗位希望 2027-02 到岗，候选人可在 2027-02 后入职。",
                    },
                    {
                        "dimension": "compensation",
                        "assessment": "uncertain",
                        "note": "公开区间相交，仍需确认正式预算与候选人期望。",
                    },
                ],
                "message": "基于双方公开意图卡，建议进一步核实技能、经验和预算。",
                "expires_at": EXPIRES_AT,
            },
        ),
        _message(
            message_id="msg_002",
            message_type="match.respond",
            sent_at=_at(5),
            sender=CANDIDATE,
            recipient=RECRUITER,
            reply_to="msg_001",
            payload={
                "decision": "accept",
                "message": "同意进入协商，先核对技能、经验和预算范围。",
            },
        ),
        _message(
            message_id="msg_003",
            message_type="disclosure.request",
            sent_at=_at(6),
            sender=RECRUITER,
            recipient=CANDIDATE,
            payload={
                "request_id": "req_candidate_skills_001",
                "fields": [
                    "skills.*",
                    "experience.*",
                    "availability.start_date",
                ],
                "purpose": "matching",
                "reason": "判断后端与支付清算经验、到岗时间是否匹配岗位要求。",
                "expires_at": EXPIRES_AT,
            },
        ),
        _message(
            message_id="msg_004",
            message_type="disclosure.respond",
            sent_at=_at(10),
            sender=CANDIDATE,
            recipient=RECRUITER,
            reply_to="msg_003",
            payload={
                "request_id": "req_candidate_skills_001",
                "decision": "grant",
                "grant": {
                    "grant_id": "grant_candidate_skills_001",
                    "fields": [
                        "skills.*",
                        "experience.payments",
                        "availability.start_date",
                    ],
                    "purpose": "matching",
                    "expires_at": EXPIRES_AT,
                    "authorization": {
                        "mode": "policy",
                        "ref": "policy:professional-info-v1",
                    },
                },
            },
        ),
        _message(
            message_id="msg_005",
            message_type="disclosure.request",
            sent_at=_at(11),
            sender=CANDIDATE,
            recipient=RECRUITER,
            payload={
                "request_id": "req_job_budget_001",
                "fields": ["compensation.budget"],
                "purpose": "matching",
                "reason": "确认岗位预算区间是否与候选人的期望相交。",
                "expires_at": EXPIRES_AT,
            },
        ),
        _message(
            message_id="msg_006",
            message_type="disclosure.respond",
            sent_at=_at(15),
            sender=RECRUITER,
            recipient=CANDIDATE,
            reply_to="msg_005",
            payload={
                "request_id": "req_job_budget_001",
                "decision": "grant",
                "grant": {
                    "grant_id": "grant_job_budget_001",
                    "fields": ["compensation.budget"],
                    "purpose": "matching",
                    "expires_at": EXPIRES_AT,
                    "authorization": {
                        "mode": "human",
                        "ref": "approval:recruiter-20261225-01",
                    },
                },
            },
        ),
        _message(
            message_id="msg_007",
            message_type="evidence.share",
            sent_at=_at(16),
            sender=CANDIDATE,
            recipient=RECRUITER,
            payload={
                "claims": [
                    {
                        "claim_id": "claim_candidate_go_001",
                        "grant_ref": "grant_candidate_skills_001",
                        "field": "skills.go",
                        "value": "6 年 Go 后端开发经验，近 4 年专注支付清结算。",
                        "statement": "使用 Go 开发支付清结算与对账服务。",
                        "provenance": {
                            "source": "resume",
                            "source_ref": "local:resume#experience-payments-2023",
                            "attestation": "self_attested",
                        },
                    },
                    {
                        "claim_id": "claim_candidate_payments_001",
                        "grant_ref": "grant_candidate_skills_001",
                        "field": "experience.payments",
                        "value": {
                            "years": 4,
                            "scope": ["支付清结算", "对账", "退款链路"],
                        },
                        "provenance": {
                            "source": "work_sample",
                            "source_ref": "local:work-sample#reconciliation-design",
                            "attestation": "third_party_attested",
                            "attestor": "前主管（可在获得授权后提供背调联系方式）",
                        },
                    },
                    {
                        "claim_id": "claim_candidate_availability_001",
                        "grant_ref": "grant_candidate_skills_001",
                        "field": "availability.start_date",
                        "value": "2027-02-01",
                        "provenance": {
                            "source": "self_declaration",
                            "source_ref": "local:preferences#availability",
                            "attestation": "self_attested",
                        },
                    },
                ]
            },
        ),
        _message(
            message_id="msg_008",
            message_type="evidence.share",
            sent_at=_at(17),
            sender=RECRUITER,
            recipient=CANDIDATE,
            payload={
                "claims": [
                    {
                        "claim_id": "claim_job_budget_001",
                        "grant_ref": "grant_job_budget_001",
                        "field": "compensation.budget",
                        "value": {
                            "currency": "CNY",
                            "min": 550000,
                            "max": 750000,
                            "period": "year",
                        },
                        "statement": "岗位年度现金预算区间。",
                        "provenance": {
                            "source": "role_brief",
                            "source_ref": "local:job-brief#comp-budget",
                            "attestation": "self_attested",
                        },
                    }
                ]
            },
        ),
        _message(
            message_id="msg_009",
            message_type="dialogue.message",
            sent_at=_at(20),
            sender=RECRUITER,
            recipient=CANDIDATE,
            payload={
                "message_id": "dlg_001",
                "text": "你的支付清结算经历和岗位方向很吻合，预算区间也一致。是否方便交换邮箱，安排一次 30 分钟沟通？",
                "language": "zh-CN",
            },
        ),
        _message(
            message_id="msg_010",
            message_type="dialogue.message",
            sent_at=_at(24),
            sender=CANDIDATE,
            recipient=RECRUITER,
            payload={
                "message_id": "dlg_002",
                "text": "可以。我的期望区间在预算内，愿意进一步沟通。",
                "language": "zh-CN",
            },
        ),
        _message(
            message_id="msg_011",
            message_type="introduce.propose",
            sent_at=_at(25),
            sender=RECRUITER,
            recipient=CANDIDATE,
            payload={
                "channels": ["email", "im"],
                "message": "建议先交换邮箱，即时通讯方式可按需再开放。",
                "expires_at": EXPIRES_AT,
                "authorization": {
                    "mode": "human",
                    "ref": "approval:recruiter-20261225-02",
                },
            },
        ),
        _message(
            message_id="msg_012",
            message_type="introduce.respond",
            sent_at=_at(30),
            sender=CANDIDATE,
            recipient=RECRUITER,
            reply_to="msg_011",
            payload={
                "decision": "accept",
                "channels": ["email"],
                "authorization": {
                    "mode": "human",
                    "ref": "approval:candidate-20261225-01",
                },
                "message": "同意先交换邮箱。",
            },
        ),
        _message(
            message_id="msg_013",
            message_type="contact.share",
            sent_at=_at(31),
            sender=RECRUITER,
            recipient=CANDIDATE,
            reply_to="msg_012",
            payload={"channels": {"email": "recruiter@example.com"}},
        ),
        _message(
            message_id="msg_014",
            message_type="contact.share",
            sent_at=_at(32),
            sender=CANDIDATE,
            recipient=RECRUITER,
            reply_to="msg_012",
            payload={"channels": {"email": "linzhou@example.org"}},
        ),
        _message(
            message_id="msg_015",
            message_type="session.close",
            sent_at=_at(35),
            sender=RECRUITER,
            recipient=CANDIDATE,
            payload={
                "reason_code": "other",
                "message": "双方已建立直接联系，转入线下沟通；本次协议会话关闭。",
            },
        ),
    ]


def write_jsonl(messages: list[dict[str, Any]]) -> str:
    """Serialize messages as deterministic JSON Lines."""
    return "".join(
        json.dumps(message, ensure_ascii=False) + "\n" for message in messages
    )
