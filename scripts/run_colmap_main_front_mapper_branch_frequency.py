#!/usr/bin/env python3
"""Run a fixed set of mapper-only replays from #67 frozen Capture B."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import struct
import subprocess
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

from scripts.analyze_colmap_v4_nondeterminism import _model_summary
from scripts.analyze_colmap_view_graph import _read_model_images
from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _artifact_manifest,
    _copy_verified,
    _initial_pairs,
    _mapper_command,
    _normalized_models,
    _utc_now,
    _verify_input_hashes,
)

REPLAY_COUNT = 20
V4_CONFIG_SHA256 = "47857fd01f22d70deebb12456cb5332d34c6b6889cf6ffe0518c01f493242d28"
THREAD_ENV_KEYS = (
    "OMP_NUM_THREADS",
    "OPENBLAS_NUM_THREADS",
    "MKL_NUM_THREADS",
    "NUMEXPR_NUM_THREADS",
)
SOURCE_SHA256 = {
    "database.db": "89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d",
    "database.db-wal": "ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20",
    "database.db-shm": "84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3",
}
EVENT = re.compile(
    r"(Registering initial image pair #\d+ and #\d+|"
    r"Registering image #\d+|Discarding reconstruction|"
    r"Finding good initial image pair)"
)
ANALYZER_METRICS = {
    "points": r"Points: (\d+)",
    "observations": r"Observations: (\d+)",
    "mean_track_length": r"Mean track length: ([\d.]+)",
    "mean_reprojection_error_px": r"Mean reprojection error: ([\d.]+)px",
}


def _write_json(path: Path, payload: object) -> None:
    if path.exists():
        raise ValueError(f"evidence already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _planned_ids(count: int = REPLAY_COUNT) -> list[str]:
    if count != REPLAY_COUNT:
        raise ValueError(f"fixed replay count must be {REPLAY_COUNT}")
    return [f"replay-{index:03d}" for index in range(1, count + 1)]


def _unique_replay_ids(ids: list[str]) -> None:
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate replay IDs")


def _verify_source(source: Path, expected: dict[str, object]) -> dict[str, object]:
    observed = _artifact_manifest(source)
    hashes = {item["filename"]: item["sha256"] for item in observed["files"]}
    if hashes != SOURCE_SHA256 or observed != expected:
        raise ValueError("#67 frozen Capture B hash or sidecar state changed")
    return observed


def _verify_environment(
    colmap: Path, historical: dict[str, object]
) -> dict[str, object]:
    help_text = subprocess.run(
        [str(colmap), "help"], check=True, capture_output=True, text=True
    )
    observed = {
        "colmap_path": str(colmap.resolve()),
        "colmap_help": help_text.stdout + help_text.stderr,
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
        "python": sys.version,
        "platform": platform.platform(),
        "thread_environment": {key: os.environ.get(key) for key in THREAD_ENV_KEYS},
        "cpu_affinity": sorted(os.sched_getaffinity(0)),
    }
    if any(
        observed[key] != historical[key]
        for key in (
            "colmap_path",
            "colmap_help",
            "cuda_visible_devices",
            "python",
            "platform",
        )
    ):
        raise ValueError("COLMAP build/path or CUDA environment differs from #67")
    return observed


def _verify_v4_config(config: Path) -> list[dict[str, object]]:
    if hashlib.sha256(config.read_bytes()).hexdigest() != V4_CONFIG_SHA256:
        raise ValueError("v4 manifest differs from #67 fixed configuration")
    return json.loads(config.read_text(encoding="utf-8"))["supplementary_frames"]


def _structural_signature(summary: dict[str, object]) -> str:
    normalized = {
        "models": sorted(sorted(model) for model in summary["model_memberships"]),
        "overlaps": sorted(sorted(overlap) for overlap in summary["overlap_sets"]),
        "unregistered": sorted(summary["unregistered_images"]),
    }
    return hashlib.sha256(
        json.dumps(normalized, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _summarize_models(
    sparse: Path, inputs: set[str], supplementary: set[str]
) -> dict[str, object]:
    models = _normalized_models(
        [
            set(_read_model_images(path / "images.bin"))
            for path in sparse.iterdir()
            if path.is_dir() and (path / "images.bin").is_file()
        ]
    )
    summary = _model_summary(models, supplementary)
    registered = set().union(*models)
    summary["registered_images"] = sorted(registered)
    summary["unregistered_images"] = sorted(inputs - registered)
    summary["model_count"] = len(models)
    summary["largest_model"] = max((len(model) for model in models), default=0)
    summary["structural_signature"] = _structural_signature(summary)
    return summary


def _events(log: Path) -> list[str]:
    return EVENT.findall(log.read_text(encoding="utf-8"))


def _secondary_metrics(sparse: Path) -> list[dict[str, object]]:
    metrics = []
    for model in sorted(sparse.iterdir()):
        if not model.is_dir() or not (model / "images.bin").is_file():
            continue
        analyzer = (model / "model-analyzer.txt").read_text(encoding="utf-8")
        numeric = {}
        for name, pattern in ANALYZER_METRICS.items():
            match = re.search(pattern, analyzer)
            if match is None:
                raise ValueError(f"missing {name} in model analyzer: {model}")
            numeric[name] = (
                int(match[1]) if name in {"points", "observations"} else float(match[1])
            )
        camera_blob = (model / "cameras.bin").read_bytes()
        if len(camera_blob) != struct.calcsize("<QiiQQ4d"):
            raise ValueError(f"unexpected single-camera binary size: {model}")
        count, camera_id, camera_model, width, height, focal, cx, cy, radial = (
            struct.unpack("<QiiQQ4d", camera_blob)
        )
        if count != 1 or camera_model != 2:
            raise ValueError(f"unexpected camera model in {model}")
        membership = sorted(_read_model_images(model / "images.bin"))
        metrics.append(
            {
                "model_membership": membership,
                "source_directory": model.name,
                **numeric,
                "camera_intrinsics": {
                    "camera_id": camera_id,
                    "model": "SIMPLE_RADIAL",
                    "width": width,
                    "height": height,
                    "focal": focal,
                    "cx": cx,
                    "cy": cy,
                    "radial": radial,
                },
            }
        )
    return sorted(metrics, key=lambda item: item["model_membership"])


def enrich_saved_replays(output: Path) -> None:
    """Derive numeric evidence from saved models without rerunning mapper."""
    result = {}
    for replay_id in _planned_ids():
        replay = output / "replays" / replay_id
        summary_path = replay / "summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        secondary = _secondary_metrics(replay / "sparse")
        summary["secondary_metrics"] = secondary
        summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        result[replay_id] = secondary
    _write_json(output / "analysis/secondary-metrics.json", result)


def _first_difference(
    left: list[object], right: list[object]
) -> dict[str, object] | None:
    for index in range(max(len(left), len(right))):
        a = left[index] if index < len(left) else None
        b = right[index] if index < len(right) else None
        if a != b:
            return {"index": index, "left": a, "right": b}
    return None


def _analyze(replays: list[dict[str, object]]) -> dict[str, object]:
    _unique_replay_ids([str(item["replay_id"]) for item in replays])
    if len(replays) != REPLAY_COUNT:
        raise ValueError("frequency analysis requires all 20 fresh replays")
    by_signature: dict[str, list[dict[str, object]]] = defaultdict(list)
    for replay in replays:
        by_signature[str(replay["structural_signature"])].append(replay)
    families = []
    for index, signature in enumerate(sorted(by_signature), start=1):
        members = by_signature[signature]
        example = members[0]
        families.append(
            {
                "family": f"F{index}",
                "signature": signature,
                "count": len(members),
                "fraction": len(members) / REPLAY_COUNT,
                "replay_ids": [member["replay_id"] for member in members],
                "model_sizes": example["model_sizes"],
                "largest_model": example["largest_model"],
                "unique_registered": example["unique_registered"],
                "model_memberships": example["model_memberships"],
                "overlap_sets": example["overlap_sets"],
                "unregistered_images": example["unregistered_images"],
            }
        )
    labels = {family["signature"]: family["family"] for family in families}
    sequences: dict[str, dict[str, object]] = {}
    first_pairs: dict[str, Counter[str]] = defaultdict(Counter)
    prefixes: dict[int, dict[str, dict[str, object]]] = {size: {} for size in (1, 2, 3)}
    for replay in replays:
        label = labels[str(replay["structural_signature"])]
        pairs = replay["initial_pair_sequence"]
        sequence_key = json.dumps(pairs, separators=(",", ":"))
        record = sequences.setdefault(
            sequence_key, {"sequence": pairs, "families": Counter(), "replay_ids": []}
        )
        record["families"][label] += 1
        record["replay_ids"].append(replay["replay_id"])
        first_pairs[label][str(pairs[0] if pairs else None)] += 1
        for size, groups in prefixes.items():
            key = json.dumps(pairs[:size], separators=(",", ":"))
            prefix = groups.setdefault(
                key, {"pairs": pairs[:size], "families": Counter(), "replay_ids": []}
            )
            prefix["families"][label] += 1
            prefix["replay_ids"].append(replay["replay_id"])
    cross_family = next(
        (record for record in sequences.values() if len(record["families"]) > 1), None
    )
    representatives = {
        label: next(
            item
            for item in replays
            if labels[str(item["structural_signature"])] == label
        )
        for label in set(labels.values())
    }
    divergences = []
    for first in sorted(representatives):
        for second in sorted(representatives):
            if first < second:
                a, b = representatives[first], representatives[second]
                divergences.append(
                    {
                        "families": [first, second],
                        "first_pair_difference": _first_difference(
                            a["initial_pair_sequence"], b["initial_pair_sequence"]
                        ),
                        "first_log_event_difference": _first_difference(
                            a["mapper_events"], b["mapper_events"]
                        ),
                    }
                )
    return {
        "fresh_replay_count": REPLAY_COUNT,
        "families": families,
        "first_pairs_by_family": {
            name: dict(counts) for name, counts in first_pairs.items()
        },
        "initial_pair_sequences": list(sequences.values()),
        "first_n_pairs": {
            str(size): list(groups.values()) for size, groups in prefixes.items()
        },
        "identical_sequence_different_family": cross_family,
        "representative_first_divergences": divergences,
    }


def run(args: argparse.Namespace) -> dict[str, object]:
    output = args.output.resolve()
    if output.exists():
        raise ValueError(f"result already exists: {output}")
    metadata = json.loads(args.capture_metadata.read_text(encoding="utf-8"))
    supplementary_records = _verify_v4_config(args.chain_config)
    source = args.capture_metadata.parent / "raw"
    expected = metadata["raw_artifacts"]
    _verify_source(source, expected)
    environment = _verify_environment(args.colmap, metadata["environment"])
    inputs = metadata["input_content_hashes"]
    _verify_input_hashes(args.image_path, inputs)
    if metadata["seed"] != 20260921:
        raise ValueError("#67 seed differs from fixed contract")
    ids = _planned_ids()
    _unique_replay_ids(ids)
    output.mkdir(parents=True)
    plan = {
        "fixed_replay_count": REPLAY_COUNT,
        "replay_ids": ids,
        "source": str(source),
        "source_artifacts": expected,
        "input_content_hashes": inputs,
        "environment": environment,
        "seed": 20260921,
        "v4_config_sha256": V4_CONFIG_SHA256,
        "created_at": _utc_now(),
    }
    _write_json(output / "source/capture-B-reference.json", plan)
    replay_summaries = []
    supplementary = {item["filename"] for item in supplementary_records}
    for replay_id in ids:
        _verify_source(source, expected)
        _verify_v4_config(args.chain_config)
        _verify_input_hashes(args.image_path, inputs)
        if _verify_environment(args.colmap, metadata["environment"]) != environment:
            raise ValueError("replay environment changed within fixed experiment")
        replay = output / "replays" / replay_id
        pre = _copy_verified(source, replay / "working", expected)
        sparse = replay / "sparse"
        sparse.mkdir()
        command = _mapper_command(
            args.colmap,
            replay / "working/database.db",
            args.image_path,
            sparse,
            20260921,
        )
        started_at = _utc_now()
        started = time.perf_counter()
        with (replay / "mapper.log").open("w", encoding="utf-8") as log:
            subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
        elapsed = time.perf_counter() - started
        ended_at = _utc_now()
        post = _artifact_manifest(replay / "working")
        _verify_source(source, expected)
        model_summary = _summarize_models(sparse, set(inputs), supplementary)
        for path in sorted(sparse.iterdir()):
            if path.is_dir() and (path / "images.bin").is_file():
                with (path / "model-analyzer.txt").open("w", encoding="utf-8") as log:
                    subprocess.run(
                        [str(args.colmap), "model_analyzer", "--path", str(path)],
                        check=True,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
        summary = {
            "replay_id": replay_id,
            "started_at": started_at,
            "ended_at": ended_at,
            "wall_seconds": elapsed,
            "mapper_command": command,
            "seed": 20260921,
            "environment": environment,
            "pre_mapper_artifacts": pre,
            "post_mapper_artifacts": post,
            "initial_pair_sequence": _initial_pairs(replay / "mapper.log"),
            "mapper_events": _events(replay / "mapper.log"),
            **model_summary,
        }
        _write_json(replay / "summary.json", summary)
        replay_summaries.append(summary)
        print(
            f"{replay_id}: {model_summary['model_sizes']} ({elapsed:.1f}s)", flush=True
        )
    analysis = _analyze(replay_summaries)
    _write_json(output / "analysis/structural-families.json", analysis)
    enrich_saved_replays(output)
    return analysis


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-metadata", required=True, type=Path)
    parser.add_argument("--image-path", required=True, type=Path)
    parser.add_argument("--chain-config", required=True, type=Path)
    parser.add_argument("--colmap", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        run(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
