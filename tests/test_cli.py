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


if __name__ == "__main__":
    unittest.main()
