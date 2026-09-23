#!/usr/bin/env python3
"""Compare interleaved auto/single mapper threads from #67 frozen Capture B."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path

from scripts.analyze_colmap_view_graph import _read_model_images
from scripts.run_colmap_main_front_forced_first_pair import (
    COLMAP_SHA256,
    PAIR_NAMES,
    _environment,
    _first_model,
    _forced_command,
    _inspect_pair_names,
    _registration_orders,
)
from scripts.run_colmap_main_front_mapper_branch_frequency import (
    SOURCE_SHA256,
    _events,
    _secondary_metrics,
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
THREADS = {"auto": -1, "single": 1}
FORCED_PAIR = (59, 54)


def _planned_replays(count: int = ARM_COUNT) -> list[tuple[str, str]]:
    if count != ARM_COUNT:
        raise ValueError("thread experiment requires exactly 10 paired replays")
    return [
        (arm, f"replay-{index:03d}") for index in range(1, count + 1) for arm in THREADS
    ]


def _thread_command(base: list[str], num_threads: int) -> list[str]:
    if num_threads not in THREADS.values():
        raise ValueError("thread arm must be -1 or 1")
    command = _forced_command(base, FORCED_PAIR)
    command.extend(["--Mapper.num_threads", str(num_threads)])
    return command


def _historical(root: Path) -> dict[str, list[str]]:
    previous = json.loads(
        (root / "forced-first-pair-v1/analysis/arm-comparison.json").read_text()
    )
    if previous["replay_count"] != 20 or len(previous["arms"]["P59"]) != 5:
        raise ValueError("#71 P59 historical family evidence differs")
    frequency = json.loads(
        (
            root / "mapper-branch-frequency-v1/analysis/structural-families.json"
        ).read_text()
    )
    f2 = [family for family in frequency["families"] if family["family"] == "F2"]
    if len(f2) != 1 or len(f2[0]["model_memberships"]) != 1:
        raise ValueError("#69 F2 exact historical family is missing or ambiguous")
    f2_id = f2[0]["replay_ids"][0]
    b2_names = _single_sparse_membership(
        root / "pre-mapper-handoff-v1/mapper-replays/B2/sparse"
    )
    f2_names = _single_sparse_membership(
        root / "mapper-branch-frequency-v1/replays" / f2_id / "sparse"
    )
    saved = previous["historical_memberships"]
    if (
        b2_names != saved["#67_B2_115"]
        or f2_names != saved["#69_F2_116"]
        or f2_names != f2[0]["model_memberships"][0]
        or len(b2_names) != 115
        or len(f2_names) != 116
    ):
        raise ValueError("historical sparse and exact membership records differ")
    result = {"#67_B2_115": b2_names, "#69_F2_116": f2_names}
    result.update(
        {
            f"#71_{family['family']}": family["registered_images"]
            for family in previous["arms"]["P59"]
        }
    )
    if result["#71_P59-F5"] != result["#69_F2_116"]:
        raise ValueError("historical #71/#69 116 memberships differ")
    return result


def _single_sparse_membership(sparse: Path) -> list[str]:
    models = sorted(sparse.glob("*/images.bin"))
    if len(models) != 1:
        raise ValueError(f"expected exactly one historical sparse model: {sparse}")
    return sorted(_read_model_images(models[0]))


def _common_prefix(sequences: list[list[int]]) -> int:
    if not sequences:
        raise ValueError("no registration sequences")
    minimum = min(map(len, sequences))
    return next(
        (index for index in range(minimum) if len({s[index] for s in sequences}) > 1),
        minimum,
    )


def _sequence_analysis(summaries: list[dict]) -> dict:
    result = {}
    for arm in THREADS:
        members = [item for item in summaries if item["arm"] == arm]
        result[arm] = {}
        for field in ("registration_attempt_order", "successful_registration_order"):
            sequences = [item[field] for item in members]
            prefix = _common_prefix(sequences)
            result[arm][field] = {
                "common_prefix_length": prefix,
                "distinct_full_sequences": len(
                    {tuple(sequence) for sequence in sequences}
                ),
                "first_differing_values": {
                    item["replay_id"]: item[field][prefix]
                    if prefix < len(item[field])
                    else None
                    for item in members
                },
            }
    return result


def _analyze(summaries: list[dict], historical: dict[str, list[str]]) -> dict:
    if [(item["arm"], item["replay_id"]) for item in summaries] != _planned_replays():
        raise ValueError("incomplete or non-interleaved fixed 10+10 replay set")
    result = {"replay_count": len(summaries), "arms": {}}
    for arm in THREADS:
        groups: dict[str, list[dict]] = defaultdict(list)
        for item in summaries:
            if item["arm"] == arm:
                groups[item["first_model_signature"]].append(item)
        families = []
        for index, signature in enumerate(sorted(groups), start=1):
            members = groups[signature]
            example = members[0]
            registered = example["registered_images"]
            if any(
                member["registered_images"] != registered
                or member["unregistered_images"] != example["unregistered_images"]
                for member in members
            ):
                raise ValueError("signature collision or inconsistent membership")
            numeric = [member["secondary_metrics"][0] for member in members]
            metrics = {
                key: sorted({value[key] for value in numeric})
                for key in (
                    "points",
                    "observations",
                    "mean_track_length",
                    "mean_reprojection_error_px",
                )
            }
            metrics["focal"] = sorted(
                {value["camera_intrinsics"]["focal"] for value in numeric}
            )
            metrics["radial"] = sorted(
                {value["camera_intrinsics"]["radial"] for value in numeric}
            )
            families.append(
                {
                    "family": f"{'AUTO' if arm == 'auto' else 'ST'}-F{index}",
                    "signature": signature,
                    "count": len(members),
                    "fraction": len(members) / ARM_COUNT,
                    "replay_ids": [item["replay_id"] for item in members],
                    "registered_count": len(registered),
                    "registered_images": registered,
                    "unregistered_images": example["unregistered_images"],
                    "historical_equal": {
                        label: registered == names
                        for label, names in historical.items()
                    },
                    "numeric_distinct_values": metrics,
                }
            )
        result["arms"][arm] = families
    result["registration_order"] = _sequence_analysis(summaries)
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
    common_environment = _environment(args.colmap, metadata["environment"])
    if common_environment["colmap_sha256"] != COLMAP_SHA256:
        raise ValueError("COLMAP binary differs from fixed build")
    historical = _historical(args.results_root)
    schedule = _planned_replays()  # committed before observing mapper outcomes
    output.mkdir(parents=True)
    names = _inspect_pair_names(source, output / "source/id-inspect", expected)
    if {key: Path(names[key]).name for key in FORCED_PAIR} != {
        key: PAIR_NAMES[key] for key in FORCED_PAIR
    }:
        raise ValueError("forced #59/#54 filename identity differs")
    _write_json(
        output / "source/capture-B-reference.json",
        {
            "fixed_replays_per_arm": ARM_COUNT,
            "execution_schedule": schedule,
            "source": str(source),
            "source_artifacts": expected,
            "expected_hashes": SOURCE_SHA256,
            "input_content_hashes": inputs,
            "forced_pair_ids": FORCED_PAIR,
            "forced_pair_names": {str(key): names[key] for key in FORCED_PAIR},
            "colmap_sha256": COLMAP_SHA256,
            "environment": common_environment,
            "seed": 20260921,
            "created_at": _utc_now(),
        },
    )
    summaries = []
    for arm, replay_id in schedule:
        _verify_source(source, expected)
        _verify_v4_config(args.chain_config)
        _verify_input_hashes(args.image_path, inputs)
        if _environment(args.colmap, metadata["environment"]) != common_environment:
            raise ValueError("environment changed during interleaved experiment")
        replay = output / arm / replay_id
        pre = _copy_verified(source, replay / "working", expected)
        sparse = replay / "sparse"
        sparse.mkdir()
        command = _thread_command(
            _mapper_command(
                args.colmap,
                replay / "working/database.db",
                args.image_path,
                sparse,
                20260921,
            ),
            THREADS[arm],
        )
        environment = {**common_environment, "mapper_num_threads": THREADS[arm]}
        started_at = _utc_now()
        start = time.perf_counter()
        with (replay / "mapper.log").open("w", encoding="utf-8") as log:
            subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT)
        elapsed = time.perf_counter() - start
        pairs = _initial_pairs(replay / "mapper.log")
        if pairs != [list(FORCED_PAIR)]:
            raise ValueError("expected exactly one #59/#54 initial pair")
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
        attempted, successful = _registration_orders(
            (replay / "mapper.log").read_text(encoding="utf-8")
        )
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
    for arm in THREADS:
        _write_json(output / f"analysis/{arm}-families.json", analysis["arms"][arm])
    _write_json(
        output / "analysis/registration-order-comparison.json",
        analysis["registration_order"],
    )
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
