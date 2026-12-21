#!/usr/bin/env python3
"""Link m17-checklist/1 entries to fit-check steps (Issue #232), stdlib only.

Usage:
    python3 scripts/m17_fitcheck/checklist_link.py CHECKLIST.json [--steps]

An entry is "linked" when a fit-check step records a parameter whose name
(ignoring any trailing "[...]" suffix) equals the entry name. Exit codes:
0 = every entry linked, 1 = at least one unlinked entry, 2 = load error.
"""

from __future__ import annotations

import argparse
import json
import sys

from fitcheck_steps import STEPS

CHECKLIST_SCHEMA = "m17-checklist/1"
REQUIRED_ENTRY_KEYS = ("name", "value", "provenance", "source_file", "note")


def load_checklist(path):
    """Read and validate a checklist JSON file; return its entries list."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: checklist must be a JSON object")
    if data.get("schema") != CHECKLIST_SCHEMA:
        raise ValueError(
            f"{path}: unsupported schema {data.get('schema')!r} (expected {CHECKLIST_SCHEMA!r})"
        )
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise ValueError(f"{path}: 'entries' must be a list")
    for i, entry in enumerate(entries):
        if not isinstance(entry, dict):
            raise ValueError(f"{path}: entry {i} is not an object")
        missing = [k for k in REQUIRED_ENTRY_KEYS if k not in entry]
        if missing:
            raise ValueError(f"{path}: entry {i} is missing keys: {', '.join(missing)}")
        if not isinstance(entry["name"], str):
            raise ValueError(f"{path}: entry {i} 'name' must be a string")
    return entries


def base_name(name):
    """Strip a trailing bracket suffix: everything from the first '[' onward."""
    return name.split("[", 1)[0]


def link_entries(entries, steps=STEPS):
    """Return new entry dicts with 'matched_step_ids' and 'linked' added (pure)."""
    linked = []
    for entry in entries:
        target = base_name(entry["name"])
        ids = []
        for step in steps:
            if step.id not in ids and any(base_name(key) == target for key, _ref in step.params):
                ids.append(step.id)
        result = dict(entry)
        result["matched_step_ids"] = ids
        result["linked"] = bool(ids)
        linked.append(result)
    return linked


def build_link_report(entries, steps=STEPS):
    items = link_entries(entries, steps)
    linked = [e for e in items if e["linked"]]
    unlinked = [e for e in items if not e["linked"]]
    return {
        "total": len(items),
        "linked_count": len(linked),
        "unlinked_count": len(unlinked),
        "linked": linked,
        "unlinked": unlinked,
    }


def format_link_report(report):
    lines = [
        f"Checklist link: total {report['total']}, linked {report['linked_count']}, "
        f"unlinked {report['unlinked_count']}",
        "",
        "Linked:",
    ]
    if report["linked"]:
        for e in report["linked"]:
            lines.append(f"  {e['name']} -> {', '.join(e['matched_step_ids'])}")
    else:
        lines.append("  none")
    lines += ["", "Unlinked:"]
    if report["unlinked"]:
        lines += [f"  {e['name']}" for e in report["unlinked"]]
    else:
        lines.append("  none")
    return "\n".join(lines)


def format_step_summary(report, steps=STEPS):
    """Per-step view: step id -> linked entry names (steps in order)."""
    by_step = {}
    for e in report["linked"]:
        for sid in e["matched_step_ids"]:
            by_step.setdefault(sid, []).append(e["name"])
    lines = ["", "By step:"]
    if not by_step:
        lines.append("  none")
    for step in steps:
        if step.id in by_step:
            lines.append(f"  {step.id}: {', '.join(by_step[step.id])}")
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Link checklist entries to fit-check steps")
    ap.add_argument("checklist", metavar="CHECKLIST", help="m17-checklist/1 JSON file")
    ap.add_argument("--steps", action="store_true", help="also print a per-step summary")
    args = ap.parse_args(argv)
    try:
        report = build_link_report(load_checklist(args.checklist))
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(format_link_report(report))
    if args.steps:
        print(format_step_summary(report))
    return 1 if report["unlinked_count"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
