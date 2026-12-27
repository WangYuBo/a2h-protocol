"""A2H command line interface: demo, validate, and schema-backed checks."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .demo import build_happy_path, write_jsonl
from .errors import ProtocolError
from .session import validate_transcript


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    messages: list[dict[str, Any]] = []
    for line_number, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line:
            continue
        try:
            messages.append(json.loads(line))
        except json.JSONDecodeError as exc:
            raise ProtocolError(
                "invalid_json", f"{path}:{line_number}: {exc.msg}"
            ) from exc
    return messages


def _run_validate(args: argparse.Namespace) -> int:
    path = Path(args.path)
    try:
        messages = _read_jsonl(path)
    except OSError as exc:
        print(f"error: cannot read {path}: {exc}", file=sys.stderr)
        return 2
    except UnicodeDecodeError as exc:
        print(f"error: {path} is not valid UTF-8: {exc}", file=sys.stderr)
        return 2

    result = validate_transcript(messages)
    summary = result.summary()
    if args.as_json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    print(
        f"OK: {summary['session_count']} session(s), "
        f"{summary['message_count']} message(s), "
        f"{summary['duplicates']} duplicate(s)"
    )
    for session_id, session in summary["sessions"].items():
        suffix = (
            f" ({session['close_reason']})" if session["close_reason"] else ""
        )
        print(
            f"- {session_id}: {session['state']}{suffix}; "
            f"grants={len(session['grants'])}; "
            f"contacts_shared={len(session['contacts_shared'])}"
        )
    return 0


def _run_demo(args: argparse.Namespace) -> int:
    messages = build_happy_path()
    result = validate_transcript(messages)
    if args.jsonl:
        sys.stdout.write(write_jsonl(messages))
        return 0

    print("A2H v0.1 演示会话（虚构示例，非真实招聘）")
    for index, message in enumerate(messages, 1):
        print(
            f"{index:>2}. {message['type']:<18} "
            f"{message['from']['role']:<9} -> {message['to']['role']:<9} "
            f"{message['id']}"
        )

    session = next(iter(result.sessions.values()))
    print()
    print(
        f"会话 {session.session_id} 最终状态: {session.state}"
        f"（{session.close_reason}）"
    )
    print(
        f"消息 {len(result.delivered)} 条，重复投递 {result.duplicates} 条"
    )
    for grant in session.grants.values():
        revoked = "已撤销" if grant.revoked_at is not None else "未撤销"
        print(
            f"授权 {grant.grant_id}: {', '.join(grant.fields)} "
            f"[{grant.authorization_mode}; {revoked}]"
        )
    print(
        "介绍渠道: "
        + (", ".join(session.accepted_channels) or "-")
        + "；已共享联系方式: "
        + (", ".join(sorted(session.contacts_shared)) or "-")
    )
    return 0


def _run_m1(args: argparse.Namespace) -> int:
    from .m1_verify import verify_m1

    try:
        with open(args.path, "rb") as log, open(args.trust, "rb") as pins:
            result = verify_m1(log.read(16385), pins.read(16385), args.job)
    except OSError:
        print("cannot read log or trust file", file=sys.stderr)
        return 2
    print(json.dumps(result))
    return 0


def _run_verify_v02(args: argparse.Namespace) -> int:
    from .v02 import verify_v02

    try:
        with open(args.path, "rb") as log, open(args.trust, "rb") as trust:
            result = verify_v02(
                log.read(),
                trust.read(),
                trust_sha256=args.trust_sha256,
            )
    except OSError:
        print("cannot read log or trust file", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="a2h",
        description="A2H (Agent-to-Hiring) protocol reference tools",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    demo_parser = subparsers.add_parser(
        "demo", help="run the built-in fictional happy-path scenario"
    )
    demo_parser.add_argument(
        "--jsonl",
        action="store_true",
        help="print the transcript as JSON Lines instead of a summary",
    )
    demo_parser.set_defaults(func=_run_demo)

    validate_parser = subparsers.add_parser(
        "validate", help="validate a JSON Lines transcript in causal order"
    )
    validate_parser.add_argument("path", help="path to a .jsonl transcript")
    validate_parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        help="print a machine-readable result summary",
    )
    validate_parser.set_defaults(func=_run_validate)
    m1 = subparsers.add_parser("verify-m1", help="verify a signed M1 transcript offline")
    m1.add_argument("path")
    m1.add_argument("--trust", required=True)
    m1.add_argument("--job", required=True)
    m1.set_defaults(func=_run_m1)
    v02 = subparsers.add_parser(
        "verify-v02", help="verify a signed a2h/0.2 transcript offline"
    )
    v02.add_argument("path")
    v02.add_argument("--trust", required=True)
    v02.add_argument(
        "--trust-sha256",
        default=None,
        help="optional pinned SHA-256 fingerprint of the canonical trust manifest",
    )
    v02.set_defaults(func=_run_verify_v02)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except ProtocolError as exc:
        if getattr(args, "as_json", False):
            print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(f"INVALID [{exc.code}]: {exc.detail}", file=sys.stderr)
        return 1
