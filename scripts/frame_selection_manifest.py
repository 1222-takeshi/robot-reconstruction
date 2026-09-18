#!/usr/bin/env python3
"""Create and validate human-authored frame-selection manifests."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from scripts.analyze_frame_quality import _load_frames

DECISIONS = {"keep", "reject", "review"}
MANIFEST_KEYS = {"schema_version", "session", "source_filename", "frames"}
FRAME_KEYS = {"frame", "timestamp_seconds", "decision", "reason"}


def _object_without_duplicate_keys(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate manifest key: {key}")
        result[key] = value
    return result


def template(session_dir: Path) -> dict[str, object]:
    metadata, frames = _load_frames(session_dir.resolve())
    return {
        "schema_version": 1,
        "session": session_dir.resolve().parent.name,
        "source_filename": metadata["source"]["filename"],
        "frames": [
            {
                "frame": frame["filename"],
                "timestamp_seconds": frame["timestamp_seconds"],
                "decision": "review",
                "reason": None,
            }
            for frame in frames
        ],
    }


def validate(session_dir: Path, manifest_path: Path) -> dict[str, object]:
    expected = template(session_dir)
    try:
        manifest = json.loads(
            manifest_path.read_text(encoding="utf-8"),
            object_pairs_hook=_object_without_duplicate_keys,
        )
    except (FileNotFoundError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"invalid manifest: {manifest_path}") from exc
    if not isinstance(manifest, dict) or set(manifest) != MANIFEST_KEYS:
        raise ValueError("manifest contains unsupported fields")
    if type(manifest.get("schema_version")) is not int or any(
        manifest.get(key) != expected[key]
        for key in ("schema_version", "session", "source_filename")
    ):
        raise ValueError("manifest session or source does not match input")
    frames = manifest.get("frames")
    if not isinstance(frames, list) or len(frames) != len(expected["frames"]):
        raise ValueError("manifest frames do not match input")
    for found, wanted in zip(frames, expected["frames"], strict=True):
        timestamp = found.get("timestamp_seconds") if isinstance(found, dict) else None
        if (
            not isinstance(found, dict)
            or set(found) != FRAME_KEYS
            or found.get("frame") != wanted["frame"]
            or type(timestamp) not in (int, float)
            or not math.isfinite(timestamp)
            or timestamp != wanted["timestamp_seconds"]
        ):
            raise ValueError("manifest frame or timestamp does not match input")
        if (
            not isinstance(found.get("decision"), str)
            or found.get("decision") not in DECISIONS
            or not (found.get("reason") is None or isinstance(found.get("reason"), str))
        ):
            raise ValueError("manifest decision or reason is invalid")
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--template", type=Path)
    parser.add_argument("--validate", type=Path)
    args = parser.parse_args(argv)
    try:
        if bool(args.template) == bool(args.validate):
            raise ValueError("provide exactly one of --template or --validate")
        if args.template:
            if args.template.exists():
                raise ValueError("template output already exists")
            args.template.write_text(
                json.dumps(template(args.session), indent=2) + "\n", encoding="utf-8"
            )
        else:
            validate(args.session, args.validate)
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
