"""POSIX end-to-end smoke test. Simulate both human prompts with synthetic data."""
import json
import os
from pathlib import Path
import pty
import re
import select
import subprocess
import tempfile
import time

from a2h.m1_verify import verify_m1


def answer(role, directory, log, signer, output, confirm, change=False):
    master, slave = pty.openpty()
    try:
        with subprocess.Popen(
            ["node", "implementations/approve.ts", role, directory, log, signer, output],
            stdin=slave, stderr=slave, stdout=subprocess.PIPE,
        ) as child:
            try:
                prompt = b""
                while not (code := re.search(rb"APPROVE [a-f0-9]{8}", prompt)):
                    if not select.select([master], [], [], 5)[0]:
                        raise RuntimeError("approval prompt missing")
                    prompt += os.read(master, 8192)
                assert b"payments-01" in prompt and b"CNY" in prompt
                if change:
                    profile = directory / "profile.json"
                    original = profile.read_text()
                    values = json.loads(original)
                    values["max"] += 1
                    profile.write_text(json.dumps(values))
                time.sleep(0.15)  # Real users do not reply in the same event-loop tick.
                os.write(master, (code.group() if confirm else b"CANCEL") + b"\n")
                child.wait(timeout=5)
                if change:
                    profile.write_text(original)
                expected = confirm and not change
                if child.returncode != (0 if expected else 1):
                    error = os.read(master, 8192) if select.select([master], [], [], 1)[0] else b""
                    raise AssertionError((role, confirm, child.returncode, error))
                assert output.exists() == expected
            finally:
                if child.poll() is None:
                    child.kill()
    finally:
        os.close(master)
        os.close(slave)


def run(root):
    r, c = "recruiter", "candidate"

    def cli(role, cmd, *args):
        result = subprocess.check_output(
            ["node", f"implementations/{role}/cli.ts", cmd, root / role, *args],
            timeout=10,
        )
        return json.loads(result)

    pins = {s: cli(s, "init", f"examples/m1/{s}.json", root / (s + "-signer"))["fingerprint"]
            for s in (r, c)}
    for s, other in ((r, c), (c, r)):
        cli(s, "trust", root / other / "public.json", pins[other])
    a, b, d, e, final = [root / str(x) for x in (1, 3, 6, 8, 9)]
    cli(r, "start", a)
    cli(c, "respond", a, b)
    for s, request, reply in ((r, b, d), (c, d, e)):
        receipt = root / (s + ".receipt")
        master, slave = pty.openpty()
        try:
            wrong = subprocess.run(
                ["node", "implementations/approve.ts", s, root / s, request, root / s, receipt],
                stdin=slave, stderr=slave, timeout=5,
            )
            assert wrong.returncode == 1 and not receipt.exists()
            assert b"wrong_approval_key" in os.read(master, 1024)
        finally:
            os.close(master)
            os.close(slave)
        answer(s, root / s, request, root / (s + "-signer"), receipt, True, change=True)
        for confirm in (False, True):
            answer(s, root / s, request, root / (s + "-signer"), receipt, confirm)
        cli(s, "release", request, receipt, reply)
    assert cli(r, "review", e)["salaryOverlap"]
    cli(r, "close", e, final)
    assert cli(c, "review", final)["status"] == "closed"
    result = verify_m1(final.read_bytes(), (root / r / "trust.json").read_bytes(), "payments-01")
    assert result == {"ok": True, "lines": 9, "approvals": 2, "closed": True}
    print("Terminal cancel and confirm on both sides, Python verification", result)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp))
