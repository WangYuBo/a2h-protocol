"""CLI smoke and exit-code tests."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from a2h.cli import main
from a2h.demo import EXAMPLES_DIR, build_happy_path, write_jsonl


def run_cli(*args: str) -> tuple[int, str, str]:
    stdout = io.StringIO()
    stderr = io.StringIO()
    with contextlib.redirect_stdout(stdout), contextlib.redirect_stderr(stderr):
        code = main(list(args))
    return code, stdout.getvalue(), stderr.getvalue()


class CliTests(unittest.TestCase):
    def test_demo_prints_timeline_and_summary(self) -> None:
        code, stdout, stderr = run_cli("demo")
        self.assertEqual(code, 0, stderr)
        self.assertIn("match.propose", stdout)
        self.assertIn("最终状态: closed", stdout)
        self.assertIn("grant_job_budget_001", stdout)

    def test_demo_jsonl_matches_example_file(self) -> None:
        code, stdout, stderr = run_cli("demo", "--jsonl")
        self.assertEqual(code, 0, stderr)
        self.assertEqual(stdout, write_jsonl(build_happy_path()))
        self.assertEqual(
            stdout,
            (EXAMPLES_DIR / "happy-path.jsonl").read_text(encoding="utf-8"),
        )

    def test_validate_example_transcript(self) -> None:
        path = str(EXAMPLES_DIR / "happy-path.jsonl")
        code, stdout, stderr = run_cli("validate", path, "--json")
        self.assertEqual(code, 0, stderr)
        summary = json.loads(stdout)
        self.assertTrue(summary["ok"])
        self.assertEqual(summary["message_count"], 15)
        session = next(iter(summary["sessions"].values()))
        self.assertEqual(session["state"], "closed")
        self.assertEqual(session["contacts_shared"], sorted([
            "https://agents.example/candidate/demo-01",
            "https://agents.example/recruiter/demo-01",
        ]))

    def test_validate_reports_protocol_error_with_exit_code_1(self) -> None:
        messages = build_happy_path()
        messages[1]["sent_at"] = "2026-12-26T09:00:01Z"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "expired.jsonl"
            path.write_text(write_jsonl(messages), encoding="utf-8")
            code, stdout, stderr = run_cli("validate", str(path))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("proposal_expired", stderr)

    def test_validate_non_json_error_keeps_stderr_format(self) -> None:
        messages = build_happy_path()
        messages[1]["sent_at"] = "2026-12-26T09:00:01Z"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "expired.jsonl"
            path.write_text(write_jsonl(messages), encoding="utf-8")
            code, stdout, stderr = run_cli("validate", str(path))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertEqual(
            stderr.strip(),
            "INVALID [proposal_expired]: "
            "match.propose expired before this response",
        )

    def test_validate_json_reports_protocol_error_object(self) -> None:
        messages = build_happy_path()
        messages[1]["sent_at"] = "2026-12-26T09:00:01Z"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "expired.jsonl"
            path.write_text(write_jsonl(messages), encoding="utf-8")
            code, stdout, stderr = run_cli("validate", str(path), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        self.assertEqual(
            json.loads(stdout),
            {
                "ok": False,
                "error": {
                    "code": "proposal_expired",
                    "message": "match.propose expired before this response",
                    "path": "$.sent_at",
                    "message_id": "msg_002",
                    "message_index": 2,
                },
            },
        )

    def test_validate_json_reports_schema_error_object(self) -> None:
        messages = build_happy_path()
        target_index, target = next(
            (index, message)
            for index, message in enumerate(messages)
            if message["id"] == "msg_009"
        )
        target["payload"]["priority"] = "urgent"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "invalid-payload.jsonl"
            path.write_text(write_jsonl(messages), encoding="utf-8")
            code, stdout, stderr = run_cli("validate", str(path), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        result = json.loads(stdout)
        self.assertFalse(result["ok"])
        error = result["error"]
        self.assertEqual(error["code"], "schema_invalid")
        self.assertEqual(error["path"], "$.payload")
        self.assertEqual(error["message_id"], "msg_009")
        self.assertEqual(error["message_index"], target_index + 1)
        self.assertIn("dialogue.message payload", error["message"])

    def test_validate_json_reports_malformed_json_object(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.jsonl"
            path.write_text("{not json}\n", encoding="utf-8")
            code, stdout, stderr = run_cli("validate", str(path), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(stderr, "")
        result = json.loads(stdout)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"]["code"], "invalid_json")
        self.assertIn(":1:", result["error"]["message"])

    def test_validate_reports_malformed_json_with_exit_code_1(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "broken.jsonl"
            path.write_text("{not json}\n", encoding="utf-8")
            code, stdout, stderr = run_cli("validate", str(path))
        self.assertEqual(code, 1)
        self.assertEqual(stdout, "")
        self.assertIn("invalid_json", stderr)

    def test_missing_file_returns_exit_code_2(self) -> None:
        code, stdout, stderr = run_cli("validate", "/nonexistent/a2h-transcript.jsonl")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("cannot read", stderr)

    def test_missing_file_with_json_flag_keeps_exit_code_2(self) -> None:
        code, stdout, stderr = run_cli(
            "validate", "/nonexistent/a2h-transcript.jsonl", "--json"
        )
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("cannot read", stderr)

    def test_invalid_utf8_with_json_flag_keeps_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "binary.jsonl"
            path.write_bytes(b"\xff\xfe")
            code, stdout, stderr = run_cli("validate", str(path), "--json")
        self.assertEqual(code, 2)
        self.assertEqual(stdout, "")
        self.assertIn("not valid UTF-8", stderr)


if __name__ == "__main__":
    unittest.main()
