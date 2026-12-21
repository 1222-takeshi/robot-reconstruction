#!/usr/bin/env python3
"""Generate a measurement checklist from M17 model parameter tables.

Reads model scripts as text/AST only (never imports bpy or executes them) and
extracts top-level numeric parameter assignments tagged [provisional] or
[estimated]. Entries are ordered by source file, then parameter name.
"""

from __future__ import annotations

import argparse
import ast
import io
import json
import re
import sys
import tokenize
from pathlib import Path

SCHEMA = "m17-checklist/1"
CHECKLIST_PROVENANCES = ("provisional", "estimated")
PROVENANCE_TAGS = ("measured", "derived", "provisional", "estimated")
TAG_RE = re.compile(r"\[(measured|derived|provisional|estimated)\]")

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MODEL_SCRIPTS = (
    "scripts/m17_model/build_mount_example.py",
    "scripts/m17_model/build_robot_base.py",
    "scripts/m17_model/build_robot_base_v2.py",
    "scripts/m17_model/build_robot_top.py",
)


def _numeric_literal(node):
    """Return the numeric value for a numeric literal AST node, else None."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        if not isinstance(node.value, bool):
            return node.value
        return None
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        if (
            isinstance(node.operand, ast.Constant)
            and isinstance(node.operand.value, (int, float))
            and not isinstance(node.operand.value, bool)
        ):
            value = node.operand.value
            return -value if isinstance(node.op, ast.USub) else value
    return None


def _comment_texts(source):
    """Map 1-based line numbers to comment text without the leading '#'."""
    comments = {}
    try:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                comments[tok.start[0]] = tok.string[1:].strip()
    except (tokenize.TokenError, IndentationError):
        # Fall back to a simple split for malformed-but-readable fixtures.
        for lineno, line in enumerate(source.splitlines(), 1):
            if "#" in line:
                comments[lineno] = line.split("#", 1)[1].strip()
    return comments


def _clean_note(parts):
    return " ".join(part.strip() for part in parts if part.strip())


def _find_tag(text):
    match = TAG_RE.search(text)
    if not match:
        return None, ""
    return match.group(1), text[match.end():].strip()


def _starts_tagged_comment_block(start_line, lines, comment_texts):
    """True if a comment block at start_line directly precedes code and has a tag."""
    lineno = start_line
    has_tag = False
    while lineno <= len(lines):
        stripped = lines[lineno - 1].strip()
        if not stripped.startswith("#"):
            break
        text = comment_texts.get(lineno, "")
        if TAG_RE.search(text):
            has_tag = True
        lineno += 1
    if lineno > len(lines):
        return has_tag
    next_stripped = lines[lineno - 1].strip()
    return has_tag and bool(next_stripped) and not next_stripped.startswith("#")


def _indent_width(line):
    return len(line) - len(line.lstrip())


def _note_from_trailing(lineno, lines, comment_texts):
    """Return (provenance, note) from an assignment's trailing comment block."""
    text = comment_texts.get(lineno, "")
    provenance, first_note = _find_tag(text)
    if provenance is None:
        return None, ""

    parts = [first_note] if first_note else []
    assignment_indent = _indent_width(lines[lineno - 1])
    next_line = lineno + 1
    while next_line <= len(lines):
        raw_line = lines[next_line - 1]
        stripped = raw_line.strip()
        if not stripped.startswith("#"):
            break
        # A comment block at the assignment's own indentation starts a new
        # top-level paragraph (possibly for a later assignment), not a
        # continuation of this assignment's trailing comment.
        if _indent_width(raw_line) <= assignment_indent:
            break
        if _starts_tagged_comment_block(next_line, lines, comment_texts):
            break
        parts.append(stripped[1:].strip())
        next_line += 1
    return provenance, _clean_note(parts)


def _note_from_preceding(lineno, lines, comment_texts):
    """Return (provenance, note) from a contiguous comment block above."""
    block = []
    prev_line = lineno - 1
    while prev_line >= 1:
        stripped = lines[prev_line - 1].strip()
        if not stripped.startswith("#"):
            break
        block.append(prev_line)
        prev_line -= 1
    block.reverse()
    if not block:
        return None, ""

    for index in range(len(block) - 1, -1, -1):
        block_lineno = block[index]
        text = comment_texts.get(block_lineno)
        if text is None:
            text = lines[block_lineno - 1].strip()[1:].strip()
        provenance, first_note = _find_tag(text)
        if provenance is not None:
            parts = [first_note] if first_note else []
            for later_lineno in block[index + 1:]:
                later_text = comment_texts.get(later_lineno)
                if later_text is None:
                    later_text = lines[later_lineno - 1].strip()[1:].strip()
                parts.append(later_text)
            return provenance, _clean_note(parts)
    return None, ""


def extract_entries_from_source(source, source_file):
    """Extract checklist entries from one model script's source text."""
    tree = ast.parse(source)
    lines = source.splitlines()
    comment_texts = _comment_texts(source)
    entries = []

    for statement in tree.body:
        if isinstance(statement, ast.Assign):
            if len(statement.targets) != 1 or not isinstance(statement.targets[0], ast.Name):
                continue
            name = statement.targets[0].id
            value_node = statement.value
        elif isinstance(statement, ast.AnnAssign):
            if not isinstance(statement.target, ast.Name) or statement.value is None:
                continue
            name = statement.target.id
            value_node = statement.value
        else:
            continue

        value = _numeric_literal(value_node)
        if value is None:
            continue

        lineno = statement.end_lineno or statement.lineno
        provenance, note = _note_from_trailing(lineno, lines, comment_texts)
        if provenance is None:
            provenance, note = _note_from_preceding(statement.lineno, lines, comment_texts)
        if provenance not in CHECKLIST_PROVENANCES:
            continue

        entries.append(
            {
                "name": name,
                "value": value,
                "provenance": provenance,
                "source_file": source_file,
                "note": note,
            }
        )
    return entries


def default_script_paths():
    """Return default model scripts as repo-relative (display, path) pairs."""
    return [(rel, REPO_ROOT / rel) for rel in DEFAULT_MODEL_SCRIPTS]


def collect_entries(model_scripts):
    """Collect checklist entries from explicit or default model scripts.

    model_scripts may be None for defaults, or an iterable of path strings.
    Results are sorted by (source_file, name) for deterministic output.
    """
    if model_scripts is None:
        inputs = default_script_paths()
    else:
        inputs = []
        for raw_path in model_scripts:
            path = Path(raw_path)
            inputs.append((path.as_posix(), path))

    entries = []
    seen = set()
    for display_path, path in inputs:
        if display_path in seen:
            continue
        seen.add(display_path)
        source = path.read_text(encoding="utf-8")
        entries.extend(extract_entries_from_source(source, display_path))
    entries.sort(key=lambda entry: (entry["source_file"], entry["name"]))
    return entries


def _markdown_cell(text):
    return str(text).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def render_markdown(entries):
    lines = [
        "# M17 Measurement Checklist",
        "",
        "Not-yet-measured parameters tagged as provisional or estimated.",
        "Order: source file, then parameter name.",
        "",
        "| Done | Parameter | Value | Provenance | Source | Note |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for entry in entries:
        lines.append(
            "| [ ] | `{name}` | {value} | {provenance} | `{source}` | {note} |".format(
                name=_markdown_cell(entry["name"]),
                value=_markdown_cell(entry["value"]),
                provenance=_markdown_cell(entry["provenance"]),
                source=_markdown_cell(entry["source_file"]),
                note=_markdown_cell(entry["note"]),
            )
        )
    return "\n".join(lines) + "\n"


def render_json(entries):
    payload = {"schema": SCHEMA, "entries": entries}
    return json.dumps(payload, indent=2, sort_keys=True) + "\n"


def build_parser():
    parser = argparse.ArgumentParser(
        description="Generate a measurement checklist from M17 model scripts."
    )
    parser.add_argument(
        "--model-script",
        action="append",
        dest="model_scripts",
        metavar="PATH",
        help="model script to scan (repeatable; defaults to the four M17 model scripts)",
    )
    parser.add_argument(
        "--format",
        choices=("markdown", "json"),
        default="markdown",
        help="output format (default: markdown)",
    )
    parser.add_argument(
        "--out",
        metavar="PATH",
        default=None,
        help="output file path (default: stdout)",
    )
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    entries = collect_entries(args.model_scripts)
    if args.format == "json":
        output = render_json(entries)
    else:
        output = render_markdown(entries)

    if args.out:
        Path(args.out).write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
