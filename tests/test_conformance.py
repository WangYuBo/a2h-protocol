"""Run the machine-readable v0.1 conformance vectors."""

from __future__ import annotations

import copy
import json
import unittest
from pathlib import Path
from typing import Any

from a2h import ProtocolError, validate_intent, validate_message
from a2h.demo import EXAMPLES_DIR, build_happy_path, load_intents
from a2h.session import validate_transcript

VECTORS_PATH = (
    Path(__file__).resolve().parents[1] / "conformance" / "v01" / "vectors.json"
)


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _tokens(path: str) -> list[str]:
    if not path.startswith("/"):
        raise ValueError(f"unsupported JSON Pointer {path!r}")
    return [
        token.replace("~1", "/").replace("~0", "~")
        for token in path[1:].split("/")
    ]


def _index(container: Any, token: str) -> Any:
    if isinstance(container, list):
        if token == "-":
            return len(container)
        try:
            return int(token)
        except ValueError as exc:
            raise ValueError(f"invalid list index {token!r}") from exc
    if isinstance(container, dict):
        return token
    raise ValueError(f"cannot traverse into {type(container).__name__}")


def _parent(document: Any, tokens: list[str]) -> Any:
    node = document
    for token in tokens[:-1]:
        node = node[_index(node, token)]
    return node


def apply_patch(document: Any, operations: list[dict[str, Any]]) -> Any:
    """Apply the RFC 6902 subset used by the conformance vectors."""
    patched = copy.deepcopy(document)
    for operation in operations:
        op = operation["op"]
        tokens = _tokens(operation["path"])
        if not tokens:
            raise ValueError("root replacement is not supported")
        parent = _parent(patched, tokens)
        key = _index(parent, tokens[-1])
        if op == "add":
            if isinstance(parent, list):
                parent.insert(key, copy.deepcopy(operation["value"]))
            elif key in parent:
                raise ValueError(f"add target already exists: {operation['path']}")
            else:
                parent[key] = copy.deepcopy(operation["value"])
        elif op == "replace":
            if isinstance(parent, list):
                parent[key] = copy.deepcopy(operation["value"])
            elif key not in parent:
                raise ValueError(f"replace target missing: {operation['path']}")
            else:
                parent[key] = copy.deepcopy(operation["value"])
        elif op == "remove":
            if isinstance(parent, list):
                parent.pop(key)
            else:
                del parent[key]
        else:
            raise ValueError(f"unsupported patch op {op!r}")
    return patched


def _bases() -> dict[tuple[str, str], Any]:
    job, candidate = load_intents()
    messages = {message["id"]: message for message in build_happy_path()}
    happy = _read_jsonl(EXAMPLES_DIR / "happy-path.jsonl")
    minimal = _read_jsonl(EXAMPLES_DIR / "minimal-path.jsonl")
    bases: dict[tuple[str, str], Any] = {}
    for name, document in (("job", job), ("candidate", candidate)):
        bases[("intent", name)] = document
    for name, document in messages.items():
        bases[("message", name)] = document
    bases[("transcript", "happy")] = happy
    bases[("transcript", "minimal")] = minimal
    return bases


class ConformanceVectorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))
        self.bases = _bases()

    def _validate(self, kind: str, document: Any) -> None:
        if kind == "intent":
            validate_intent(document)
        elif kind == "message":
            validate_message(document)
        elif kind == "transcript":
            validate_transcript(document)
        else:
            raise AssertionError(f"unknown vector kind {kind!r}")

    def test_vector_file_is_well_formed(self) -> None:
        self.assertEqual(self.vectors["format"], "a2h/conformance-v01")
        cases = self.vectors["cases"]
        self.assertGreater(len(cases), 0)
        ids = [case["id"] for case in cases]
        self.assertEqual(len(ids), len(set(ids)))
        for case in cases:
            with self.subTest(case=case["id"]):
                self.assertIsInstance(case["valid"], bool)
                if case["valid"]:
                    self.assertNotIn("error", case)
                else:
                    self.assertIsInstance(case["error"], str)
                self.assertTrue(
                    (case["kind"], case["base"]) in self.bases,
                    f"unknown base {case['kind']}:{case['base']}",
                )

    def test_all_vectors_match_reference_validator(self) -> None:
        for case in self.vectors["cases"]:
            with self.subTest(case=case["id"]):
                document = copy.deepcopy(
                    self.bases[(case["kind"], case["base"])]
                )
                if case.get("patch"):
                    document = apply_patch(document, case["patch"])
                if case["valid"]:
                    self._validate(case["kind"], document)
                else:
                    with self.assertRaises(ProtocolError) as caught:
                        self._validate(case["kind"], document)
                    self.assertEqual(
                        caught.exception.code,
                        case["error"],
                        case.get("why", ""),
                    )


if __name__ == "__main__":
    unittest.main()
