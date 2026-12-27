#!/usr/bin/env python3
"""Check local Markdown links across the repository."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from urllib.parse import unquote

ROOT = Path(__file__).resolve().parents[1]
IGNORED_DIRS = {".git", ".venv", "node_modules", "__pycache__", "dist", "build"}
LINK_RE = re.compile(r"\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")


def markdown_files() -> list[Path]:
    files = []
    for path in ROOT.rglob("*.md"):
        if any(part in IGNORED_DIRS for part in path.relative_to(ROOT).parts):
            continue
        files.append(path)
    return sorted(files)


def main() -> int:
    missing: list[tuple[str, str]] = []
    checked = 0
    for path in markdown_files():
        text = path.read_text(encoding="utf-8")
        for target in LINK_RE.findall(text):
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            local = unquote(target.split("#", 1)[0].split("?", 1)[0])
            if not local:
                continue
            checked += 1
            destination = (path.parent / local).resolve()
            if not destination.exists():
                missing.append((str(path.relative_to(ROOT)), target))
    if missing:
        for source, target in missing:
            print(f"missing link: {source} -> {target}", file=sys.stderr)
        print(f"FAILED: {len(missing)} missing local link(s)", file=sys.stderr)
        return 1
    print(f"OK: {checked} local links in {len(markdown_files())} Markdown files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
