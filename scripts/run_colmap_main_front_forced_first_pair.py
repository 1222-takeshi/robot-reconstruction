#!/usr/bin/env python3
"""Run the fixed 10+10 first-pair intervention from #67 Capture B."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

from scripts.analyze_colmap_view_graph import _read_model_images
from scripts.run_colmap_main_front_mapper_branch_frequency import (
    SOURCE_SHA256,
    THREAD_ENV_KEYS,
    _events,
    _secondary_metrics,
    _summarize_models,
    _verify_environment,
    _verify_source,
    _verify_v4_config,
    _write_json,
)
from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _artifact_manifest,
    _copy_verified,
    _initial_pairs,
    _mapper_command,
    _utc_now,
    _verify_input_hashes,
)

ARM_COUNT = 10
PAIRS = {"P23": (23, 27), "P59": (59, 54)}
PAIR_NAMES = {
    23: "frame_000023_t000013_000000.jpg",
    27: "frame_000027_t000015_000000.jpg",
    59: "frame_000059_t000031_000000.jpg",
    54: "frame_000057_t000030_000000.jpg",
}
COLMAP_SHA256 = "28ae03c391f83a1043c830f05cbff7c9421f43d90621be502b5e389cca1975dd"
REGISTRATION = re.compile(r"Registering image #(\d+) \(num_reg_frames=")


def _planned_replays(count: int = ARM_COUNT) -> list[tuple[str, str]]:
    if count != ARM_COUNT:
        raise ValueError("experiment requires exactly 10 replays per arm")
    return [
        (arm, f"replay-{index:03d}") for arm in PAIRS for index in range(1, count + 1)
    ]


def _validate_pair_names(mapping: dict[int, str]) -> None:
    if set(mapping) != set(PAIR_NAMES):
        raise ValueError("both IDs of both forced pairs are required")
    for image_id, expected in PAIR_NAMES.items():
        if Path(mapping[image_id]).name != expected:
            raise ValueError(f"image ID #{image_id} does not resolve to {expected}")


def _inspect_pair_names(
    source: Path, destination: Path, expected: dict
) -> dict[int, str]:
    _copy_verified(source, destination, expected)
    database = destination / "database.db"
    connection = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = connection.execute(
            "SELECT image_id, name FROM images WHERE image_id IN (23, 27, 59, 54)"
        ).fetchall()
    finally:
        connection.close()
    mapping = {int(image_id): name for image_id, name in rows}
    _validate_pair_names(mapping)
    return mapping


def _forced_command(base: list[str], pair: tuple[int, int]) -> list[str]:
    if len(pair) != 2 or pair[0] < 1 or pair[1] < 1:
        raise ValueError("both positive initial-pair IDs must be supplied")
    command = base.copy()
    position = command.index("--Mapper.multiple_models")
    command[position + 1] = "0"
    command.extend(
        [
            "--Mapper.init_image_id1",
            str(pair[0]),
            "--Mapper.init_image_id2",
            str(pair[1]),
        ]
    )
    return command


def _environment(colmap: Path, historical: dict) -> dict:
    observed = _verify_environment(colmap, historical)
    binary_hash = hashlib.sha256(colmap.read_bytes()).hexdigest()
    if binary_hash != COLMAP_SHA256:
        raise ValueError("COLMAP binary hash differs from the fixed build")
    gpu_binary = Path("/usr/lib/wsl/lib/nvidia-smi")
    gpu = subprocess.run(
        [
            str(gpu_binary),
            "--query-gpu=name,uuid,driver_version",
            "--format=csv,noheader",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    observed.update(
        {
            "colmap_sha256": binary_hash,
            "mapper_num_threads": -1,  # unchanged stock mapper default
            "hostname": platform.node(),
            "cpu_identity": next(
                line.split(":", 1)[1].strip()
                for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")
            ),
            "gpu_identity": gpu.stdout.strip().splitlines(),
            "gpu_query_binary": str(gpu_binary),
            "thread_environment": {key: os.environ.get(key) for key in THREAD_ENV_KEYS},
            "cuda_environment": {
                key: value
                for key, value in os.environ.items()
                if key.startswith("CUDA_")
            },
        }
    )
    return observed


def _membership_signature(registered: list[str], unregistered: list[str]) -> str:
    if set(registered) & set(unregistered) or len(registered) != len(set(registered)):
        raise ValueError("invalid first-model membership")
    payload = [sorted(registered), sorted(unregistered)]
    return hashlib.sha256(
        json.dumps(payload, separators=(",", ":")).encode()
    ).hexdigest()


def _first_model(sparse: Path, inputs: set[str], supplementary: set[str]) -> dict:
    summary = _summarize_models(sparse, inputs, supplementary)
    if summary["model_count"] != 1:
        raise ValueError("first-model isolation failed: expected exactly one model")
    summary["first_model_signature"] = _membership_signature(
        summary["registered_images"], summary["unregistered_images"]
    )
    return summary


def _registration_orders(log_text: str) -> tuple[list[int], list[int]]:
    """Return attempted and successful next-image orders from stock mapper logs."""
    attempted: list[int] = []
    successful: list[int] = []
    pending: int | None = None
    for line in log_text.splitlines():
        match = REGISTRATION.search(line)
        if match:
            if pending is not None:
                successful.append(pending)
            pending = int(match[1])
            attempted.append(pending)
        elif "Could not register, trying another image." in line:
            pending = None
    if pending is not None:
        successful.append(pending)
    return attempted, successful


def _historical_memberships(root: Path) -> dict[str, list[str]]:
    b2 = root / "pre-mapper-handoff-v1/mapper-replays/B2/sparse/0/images.bin"
    # Use the measured F2 replay ID from the saved #69 analysis, not a directory guess.
    analysis = json.loads(
        (
            root / "mapper-branch-frequency-v1/analysis/structural-families.json"
        ).read_text()
    )
    f2_id = next(
        family["replay_ids"][0]
        for family in analysis["families"]
        if family["model_sizes"] == [116]
    )
    f2 = root / "mapper-branch-frequency-v1/replays" / f2_id / "sparse/0/images.bin"
    return {
        "#67_B2_115": sorted(_read_model_images(b2)),
        "#69_F2_116": sorted(_read_model_images(f2)),
    }


def enrich_saved_registration_orders(output: Path) -> None:
    """Derive successful-registration evidence from completed immutable logs."""
    for arm, replay_id in _planned_replays():
        replay = output / arm / replay_id
        summary_path = replay / "summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        attempted, successful = _registration_orders(
            (replay / "mapper.log").read_text(encoding="utf-8")
        )
        if summary.pop("registration_order", attempted) != attempted:
            raise ValueError(f"saved registration attempts differ: {arm}/{replay_id}")
        summary["registration_attempt_order"] = attempted
        summary["successful_registration_order"] = successful
        summary_path.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")


def _analyze(summaries: list[dict], historical: dict[str, list[str]]) -> dict:
    expected_ids = _planned_replays()
    observed_ids = [(item["arm"], item["replay_id"]) for item in summaries]
    if observed_ids != expected_ids:
        raise ValueError("incomplete or reordered fixed 10+10 replay set")
    result = {
        "replay_count": len(summaries),
        "arms": {},
        "historical_memberships": historical,
    }
    for arm in PAIRS:
        groups: dict[str, list[dict]] = defaultdict(list)
        for item in summaries:
            if item["arm"] == arm:
                groups[item["first_model_signature"]].append(item)
        families = []
        for index, signature in enumerate(sorted(groups), start=1):
            members = groups[signature]
            example = members[0]
            registered = example["registered_images"]
            families.append(
                {
                    "family": f"{arm}-F{index}",
                    "signature": signature,
                    "count": len(members),
                    "fraction": len(members) / ARM_COUNT,
                    "replay_ids": [member["replay_id"] for member in members],
                    "registered_count": len(registered),
                    "registered_images": registered,
                    "unregistered_images": example["unregistered_images"],
                    "historical_equal": {
                        name: registered == names for name, names in historical.items()
                    },
                }
            )
        result["arms"][arm] = families
    return result


def run(args: argparse.Namespace) -> dict:
    output = args.output.resolve()
    if output.exists():
        raise ValueError(f"result already exists: {output}")
    metadata = json.loads(args.capture_metadata.read_text(encoding="utf-8"))
    source = args.capture_metadata.parent / "raw"
    expected = metadata["raw_artifacts"]
    _verify_source(source, expected)
    supplementary = {item["filename"] for item in _verify_v4_config(args.chain_config)}
    inputs = metadata["input_content_hashes"]
    if len(inputs) != 125 or metadata["seed"] != 20260921:
        raise ValueError("Capture B input count or seed differs from fixed contract")
    _verify_input_hashes(args.image_path, inputs)
    environment = _environment(args.colmap, metadata["environment"])
    historical = _historical_memberships(args.results_root)
    ids = _planned_replays()  # fixed before any mapper outcome is observed
    output.mkdir(parents=True)
    mapping = _inspect_pair_names(source, output / "source/id-inspect", expected)
    plan = {
        "fixed_replays_per_arm": ARM_COUNT,
        "planned_replays": ids,
        "source_artifacts": expected,
        "expected_hashes": SOURCE_SHA256,
        "source": str(source),
        "input_content_hashes": inputs,
        "image_ids": mapping,
        "seed": 20260921,
        "environment": environment,
        "mapper_num_threads": -1,
        "created_at": _utc_now(),
    }
    _write_json(output / "source/capture-B-reference.json", plan)
    summaries = []
    for arm, replay_id in ids:
        if _verify_source(source, expected) != expected:
            raise ValueError("Capture B changed")
        _verify_v4_config(args.chain_config)
        _verify_input_hashes(args.image_path, inputs)
        if _environment(args.colmap, metadata["environment"]) != environment:
            raise ValueError("environment changed during experiment")
        replay = output / arm / replay_id
        pre = _copy_verified(source, replay / "working", expected)
        sparse = replay / "sparse"
        sparse.mkdir()
        command = _forced_command(
            _mapper_command(
                args.colmap,
                replay / "working/database.db",
                args.image_path,
                sparse,
                20260921,
            ),
            PAIRS[arm],
        )
        started_at = _utc_now()
        start = time.perf_counter()
        with (replay / "mapper.log").open("w", encoding="utf-8") as log:
            subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
        elapsed = time.perf_counter() - start
        pairs = _initial_pairs(replay / "mapper.log")
        if pairs != [list(PAIRS[arm])]:
            raise ValueError("expected exactly one registered forced initial pair")
        model = _first_model(sparse, set(inputs), supplementary)
        for path in sparse.iterdir():
            if path.is_dir() and (path / "images.bin").is_file():
                with (path / "model-analyzer.txt").open("w", encoding="utf-8") as log:
                    subprocess.run(
                        [str(args.colmap), "model_analyzer", "--path", str(path)],
                        check=True,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                    )
        log_text = (replay / "mapper.log").read_text(encoding="utf-8")
        attempted, successful = _registration_orders(log_text)
        summary = {
            "arm": arm,
            "replay_id": replay_id,
            "started_at": started_at,
            "ended_at": _utc_now(),
            "wall_seconds": elapsed,
            "mapper_command": command,
            "seed": 20260921,
            "environment": environment,
            "pre_mapper_artifacts": pre,
            "post_mapper_artifacts": _artifact_manifest(replay / "working"),
            "initial_pair_sequence": pairs,
            "registration_attempt_order": attempted,
            "successful_registration_order": successful,
            "mapper_events": _events(replay / "mapper.log"),
            "secondary_metrics": _secondary_metrics(sparse),
            **model,
        }
        _write_json(replay / "summary.json", summary)
        _verify_source(source, expected)
        summaries.append(summary)
        print(f"{arm}/{replay_id}: {model['model_sizes']} ({elapsed:.1f}s)", flush=True)
    analysis = _analyze(summaries, historical)
    _write_json(output / "analysis/arm-comparison.json", analysis)
    return analysis


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in (
        "capture-metadata",
        "image-path",
        "chain-config",
        "colmap",
        "results-root",
        "output",
    ):
        parser.add_argument(f"--{name}", required=True, type=Path)
    try:
        run(parser.parse_args(argv))
    except (OSError, ValueError, StopIteration, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
