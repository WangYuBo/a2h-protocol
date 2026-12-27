"""Read-only M1 interop witness. Does not import a TS implementation or sign."""
import base64
import hashlib
import json
import re
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from jsonschema import Draft202012Validator

from .errors import ProtocolError

SCHEMA = Path(__file__).parent / "m1" / "row.schema.json"
ROW = Draft202012Validator(json.loads(SCHEMA.read_bytes()))
R, C = "recruiter", "candidate"
ORDER = [(R, "match.propose"), (C, "match.respond"), (C, "disclosure.request"),
         (R, "disclosure.respond"), (R, "evidence.share"), (R, "disclosure.request"),
         (C, "disclosure.respond"), (C, "evidence.share"), (R, "session.close")]


def require(condition):
    if not condition:
        raise ValueError("invalid")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=")


def parse_wire(raw):
    # This subset has no non-integer numbers or non-ASCII strings.
    def reject(_):
        raise ValueError("number")
    data = json.loads(raw, parse_float=reject, parse_constant=reject)
    require(encode(data) == raw and ROW.is_valid(data))
    return data


def verify_m1(log: bytes, trust: bytes, job: str, now: int | None = None):
    try:
        return _check(log, trust, job, int(time.time()) if now is None else now)
    except (ValueError, TypeError, AttributeError, KeyError, RecursionError,
            InvalidSignature, IndexError, OverflowError) as exc:
        raise ProtocolError("m1_invalid", "M1 verification failed") from exc


def _check(log, trust, job, now):
    require(len(log) <= 16384 and log.endswith(b"\n") and len(trust) <= 16384)
    pins = json.loads(trust)
    keys = {}
    for role in (R, C):
        for kid in (role, role + ".approval"):
            key = load_pem_public_key(pins[kid].encode())
            require(isinstance(key, Ed25519PublicKey))
            keys[kid] = key
    require(len({k.public_bytes_raw() for k in keys.values()}) == 4)

    rows, ids = [], set()
    prev, terminal, approvals = "-", False, 0
    for i, line in enumerate(log[:-1].split(b"\n")):
        require(not terminal and i < len(ORDER))
        row = parse_wire(line)
        b = row["body"]
        d, sender, kind = b["data"], b["from"], b["type"]
        require(b["job"] == job and re.fullmatch("[A-Za-z0-9_-]{1,40}", job))
        require(b["id"] not in ids and b["prev"] == prev and b["to"] != sender)
        ids.add(b["id"])
        require(b["at"] <= now <= b["exp"])
        if rows:
            require(b["at"] >= rows[-1]["at"] and b["exp"] == rows[0]["exp"]
                    and b["session"] == rows[0]["session"])
        else:
            require(0 < b["exp"] - b["at"] <= 86400)
        if kind == "session.close":
            require(i not in (0, 1, 4, 7))
        else:
            require((sender, kind) == ORDER[i])
        if "field" in d:
            require(d["field"] == ("compensation.budget" if i < 5 else "compensation.expected"))
        if "min" in d:
            require(d["min"] <= d["max"])
        if kind == "evidence.share":
            grant = rows[-1]
            require(grant["id"] == d["grant"] and all(
                d[x] == grant["data"][x] for x in ("field", "min", "max")))
        human = d.get("decision") == "grant"
        kid = sender + (".approval" if human else "")
        h = b64(encode({"alg": "EdDSA", "kid": kid, "typ": "a2h-m1"}))
        sig = base64.urlsafe_b64decode(row["sig"].split("..")[1] + "==")
        require(h + b".." + b64(sig) == row["sig"].encode())
        keys[kid].verify(sig, h + b"." + b64(encode(b)))
        prev = hashlib.sha256(line).hexdigest()
        terminal = kind == "session.close" or d.get("decision") in ("deny", "decline")
        approvals += human
        rows.append(b)
    require(rows and rows[-1]["data"].get("decision") != "grant")
    return {"ok": True, "lines": len(rows), "approvals": approvals, "closed": terminal}
