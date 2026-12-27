"""Architecture guardrails: module boundaries, API snapshots and schema SSOT."""

from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "a2h"
SCHEMAS = ROOT / "schemas"

CORE_MODULES = (
    "approval.py",
    "constants.py",
    "demo.py",
    "errors.py",
    "m1_verify.py",
    "policy.py",
    "schema.py",
    "session.py",
    "v02.py",
)
FORBIDDEN_CORE_IMPORTS = {
    "argparse",
    "cli",
    "http",
    "socket",
    "ssl",
    "transport",
    "urllib",
}
DEFAULT_MODULE_LINE_LIMIT = 500
DEBT_MODULE_LIMITS = {
    "approval.py": 900,
    "demo.py": 950,
    "policy.py": 1200,
    "session.py": 950,
    "transport.py": 920,
    "v02.py": 1000,
}
PUBLIC_API_SNAPSHOT = {
    "a2h": [
        "ProtocolError",
        "__version__",
        "validate_intent",
        "validate_message",
        "validate_transcript",
    ],
    "a2h.v02": [
        "PROTOCOL",
        "TrustStore",
        "append_signed_row",
        "authorization_subject",
        "authorization_subject_hash",
        "canonical_json",
        "canonical_line",
        "issue_authorization",
        "line_digest",
        "load_trust",
        "sign_row",
        "trust_fingerprint",
        "validate_v02_intent",
        "verify_v02",
    ],
}


def _imported_modules(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            prefix = "." * node.level
            if node.module:
                names.append(prefix + node.module)
            else:
                names.extend(prefix + alias.name for alias in node.names)
    return names


def _internal_import_edges(path: Path) -> set[str]:
    edges: set[str] = set()
    for name in _imported_modules(path):
        stripped = name.lstrip(".")
        if name.startswith(".") or stripped.startswith("a2h."):
            parts = stripped.split(".")
            if parts[0] == "a2h":
                parts = parts[1:]
            if parts and parts[0] in {
                p.stem for p in SRC.glob("*.py")
            }:
                edges.add(parts[0])
    return edges


class ImportBoundaryTests(unittest.TestCase):
    def test_core_does_not_import_adapters_or_network_libraries(self) -> None:
        for filename in CORE_MODULES:
            path = SRC / filename
            with self.subTest(module=filename):
                imported = _imported_modules(path)
                for name in imported:
                    stripped = name.lstrip(".")
                    root = stripped.split(".")[0]
                    if root in FORBIDDEN_CORE_IMPORTS:
                        self.fail(
                            f"[architecture] {filename} imports {name!r}; "
                            "protocol core must not depend on CLI/HTTP/transport adapters"
                        )

    def test_core_import_graph_has_no_cycles(self) -> None:
        graph = {
            path.stem: _internal_import_edges(path)
            for path in sorted(SRC.glob("*.py"))
        }
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(node: str, trail: list[str]) -> None:
            if node in visiting:
                cycle = " -> ".join(trail + [node])
                self.fail(f"[architecture] internal import cycle detected: {cycle}")
            if node in visited:
                return
            visiting.add(node)
            for target in sorted(graph.get(node, set())):
                visit(target, trail + [node])
            visiting.remove(node)
            visited.add(node)

        for node in sorted(graph):
            visit(node, [])

    def test_foundation_modules_have_no_internal_dependencies(self) -> None:
        for filename in ("constants.py", "errors.py"):
            with self.subTest(module=filename):
                self.assertEqual(
                    _internal_import_edges(SRC / filename),
                    set(),
                    f"[architecture] {filename} must stay a dependency-free foundation module",
                )


class PublicApiTests(unittest.TestCase):
    def test_public_exports_match_snapshot(self) -> None:
        import a2h
        import a2h.v02

        actual = {"a2h": list(a2h.__all__), "a2h.v02": list(a2h.v02.__all__)}
        self.assertEqual(
            actual,
            PUBLIC_API_SNAPSHOT,
            "[architecture] public API changed; if intentional, update the snapshot "
            "and keep the interface minimal",
        )


class ModuleSizeTests(unittest.TestCase):
    def test_module_line_limits(self) -> None:
        for path in sorted(SRC.glob("*.py")):
            with self.subTest(module=path.name):
                lines = len(path.read_text(encoding="utf-8").splitlines())
                limit = DEBT_MODULE_LIMITS.get(path.name, DEFAULT_MODULE_LINE_LIMIT)
                self.assertLessEqual(
                    lines,
                    limit,
                    f"[architecture] {path.name} has {lines} lines (limit {limit}); "
                    "split responsibilities or explicitly register the debt in "
                    "tests/test_architecture.py and docs/engineering-principles.md",
                )

    def test_debt_registry_has_no_stale_entries(self) -> None:
        existing = {path.name for path in SRC.glob("*.py")}
        stale = sorted(set(DEBT_MODULE_LIMITS) - existing)
        self.assertEqual(stale, [], f"[architecture] stale debt entries: {stale}")


class SchemaConsistencyTests(unittest.TestCase):
    def test_v02_receipt_definitions_are_identical_across_copies(self) -> None:
        defs = ("field_ref", "purpose", "receipt_header", "receipt_payload", "receipt")
        standalone = json.loads(
            (SCHEMAS / "v0.2" / "receipt.schema.json").read_text(encoding="utf-8")
        )["$defs"]
        for relative in (
            "payloads/disclosure.respond.schema.json",
            "payloads/introduce.propose.schema.json",
            "payloads/introduce.respond.schema.json",
        ):
            with self.subTest(schema=relative):
                payload = json.loads(
                    (SCHEMAS / "v0.2" / relative).read_text(encoding="utf-8")
                )
                for name in defs:
                    self.assertEqual(
                        payload["$defs"].get(name),
                        standalone[name],
                        f"[architecture] schema drift in {relative}: $defs.{name}",
                    )

    def test_unchanged_v02_payload_schemas_match_v01(self) -> None:
        unchanged = {
            "contact.share.schema.json",
            "dialogue.message.schema.json",
            "disclosure.request.schema.json",
            "disclosure.revoke.schema.json",
            "evidence.share.schema.json",
            "match.propose.schema.json",
            "match.respond.schema.json",
            "session.close.schema.json",
        }
        for name in sorted(unchanged):
            with self.subTest(schema=name):
                v01 = json.loads(
                    (SCHEMAS / "payloads" / name).read_text(encoding="utf-8")
                )
                v02 = json.loads(
                    (SCHEMAS / "v0.2" / "payloads" / name).read_text(encoding="utf-8")
                )
                self.assertEqual(
                    v02,
                    v01,
                    f"[architecture] {name} is declared unchanged in v0.2 but differs from v0.1",
                )


if __name__ == "__main__":
    unittest.main()
