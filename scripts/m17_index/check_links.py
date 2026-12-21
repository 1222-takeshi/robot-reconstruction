#!/usr/bin/env python3
"""Check document link and asset-index consistency for the M17 records.

Two mechanical checks, no new values or judgements:

- Every relative Markdown link under ``docs/`` points at a file or
  directory that exists.
- The ``documents`` entries of the asset index match the files that the
  index generator collects from the indexed document directories
  (nothing missing, nothing extra).
"""

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import generate_index as gi

LINK_RE = re.compile(r"\]\(([^)]+)\)")
SKIP_PREFIXES = ("http://", "https://", "mailto:", "#", "/")


def link_problems(root):
    problems = []
    for md in sorted((root / "docs").rglob("*.md")):
        text = md.read_text(encoding="utf-8", errors="replace")
        for match in LINK_RE.finditer(text):
            target = match.group(1).strip()
            if target.startswith(SKIP_PREFIXES):
                continue
            target = target.split("#")[0]
            if not target:
                continue
            if not (md.parent / target).exists():
                rel = md.relative_to(root).as_posix()
                problems.append(f"{rel}: broken relative link: {target}")
    return problems


def index_problems(root, index_path):
    index = json.loads(Path(index_path).read_text(encoding="utf-8"))
    indexed = {entry["path"] for entry in index["documents"]}
    document_dirs = sorted({
        path for pattern in gi.DOCUMENT_PATTERNS
        for path in root.glob(pattern) if path.is_dir()
    })
    actual = {
        path.relative_to(root).as_posix()
        for directory in document_dirs
        for path in directory.rglob("*") if path.is_file()
    }
    problems = [
        f"index is missing document: {path}" for path in sorted(actual - indexed)
    ]
    problems += [
        f"index lists a document that does not exist: {path}"
        for path in sorted(indexed - actual)
    ]
    return problems


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=gi.ROOT,
                        help="repository root (default: this repository)")
    parser.add_argument("--index", type=Path, default=None,
                        help="asset index JSON (default: <root>/docs/m17-asset-index.json)")
    args = parser.parse_args(argv)
    root = args.root
    index_path = args.index or (root / "docs" / "m17-asset-index.json")
    problems = link_problems(root) + index_problems(root, index_path)
    for problem in problems:
        print(problem)
    if problems:
        print(f"FAILED: {len(problems)} problem(s)")
        return 1
    print("OK: all relative links resolve and the index matches the files")
    return 0


if __name__ == "__main__":
    sys.exit(main())
