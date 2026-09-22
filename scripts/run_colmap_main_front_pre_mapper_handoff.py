#!/usr/bin/env python3
"""Capture immutable v4 pre-mapper databases and replay their mapper handoff."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from scripts.analyze_colmap_v4_nondeterminism import _model_summary, compare_databases
from scripts.analyze_colmap_view_graph import _read_model_images
from scripts.frame_selection_manifest import validate
from scripts.run_colmap_main_front_bridge_frame30 import _run, copy_and_reset
from scripts.run_colmap_main_front_frontier_ablation import (
    _validate_unique_supplementary_content,
)
from scripts.run_colmap_sparse import materialize_selected_frames

KNOWN_SIDECARS = ("-wal", "-shm", "-journal")
INITIAL_PAIR = re.compile(r"Registering initial image pair #(\d+) and #(\d+)")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _utc_now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _database_artifacts(database: Path) -> list[Path]:
    """Return every filesystem artifact belonging to a stopped SQLite database."""
    candidates = [database]
    candidates.extend(
        database.with_name(database.name + suffix) for suffix in KNOWN_SIDECARS
    )
    candidates.extend(
        path
        for path in database.parent.glob(database.name + "-*")
        if path not in candidates
    )
    missing = [path for path in candidates if not path.exists()]
    if database in missing:
        raise ValueError(f"database is missing: {database}")
    unknown = [
        path.name
        for path in candidates
        if path.exists()
        and path.name
        not in {database.name, *(database.name + suffix for suffix in KNOWN_SIDECARS)}
    ]
    if unknown:
        raise ValueError(f"unexpected SQLite sidecar(s): {', '.join(sorted(unknown))}")
    return [path for path in candidates if path.exists()]


def _artifact_manifest(
    directory: Path, database_name: str = "database.db"
) -> dict[str, object]:
    files = []
    for path in _database_artifacts(directory / database_name):
        stat = path.stat()
        files.append(
            {
                "filename": path.name,
                "size_bytes": stat.st_size,
                "sha256": _sha256(path),
                "mtime_ns": stat.st_mtime_ns,
            }
        )
    return {
        "files": files,
        "sidecars": [
            item["filename"] for item in files if item["filename"] != database_name
        ],
    }


def _copy_artifacts(source_database: Path, destination: Path) -> dict[str, object]:
    """Copy a stopped DB before opening it; destination must be absent and immutable."""
    if destination.exists():
        raise ValueError(f"raw capture already exists: {destination}")
    artifacts = _database_artifacts(source_database)
    destination.mkdir(parents=True)
    for source in artifacts:
        shutil.copy2(source, destination / source.name)
    return _artifact_manifest(destination, source_database.name)


def _copy_verified(
    source: Path, destination: Path, expected: dict[str, object]
) -> dict[str, object]:
    if destination.exists():
        raise ValueError(f"replay copy already exists: {destination}")
    observed = _artifact_manifest(source)
    if observed != expected:
        raise ValueError("frozen replay source was modified")
    destination.mkdir(parents=True)
    for item in expected["files"]:
        shutil.copy2(
            source / str(item["filename"]), destination / str(item["filename"])
        )
    copied = _artifact_manifest(destination)
    if [(x["filename"], x["size_bytes"], x["sha256"]) for x in copied["files"]] != [
        (x["filename"], x["size_bytes"], x["sha256"]) for x in expected["files"]
    ]:
        raise ValueError("replay working copy is not byte-identical")
    return copied


def _sqlite_metadata(database: Path) -> dict[str, object]:
    """Inspect an expendable copy only.  Never call checkpoint/vacuum here."""
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        values = {
            name: connection.execute(f"PRAGMA {name}").fetchone()[0]
            for name in (
                "journal_mode",
                "page_size",
                "page_count",
                "freelist_count",
                "schema_version",
                "user_version",
            )
        }
        values["tables"] = {
            str(name): int(
                connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            )
            for (name,) in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        }
    values["checkpoint_operations_not_run"] = True
    values["wal_present"] = database.with_name(database.name + "-wal").exists()
    return values


def _environment(colmap: Path) -> dict[str, object]:
    completed = subprocess.run(
        [str(colmap), "help"], check=True, text=True, capture_output=True
    )
    return {
        "captured_at": _utc_now(),
        "colmap_path": str(colmap.resolve()),
        "colmap_help": completed.stdout + completed.stderr,
        "python": sys.version,
        "platform": platform.platform(),
        "cuda_visible_devices": os.environ.get("CUDA_VISIBLE_DEVICES"),
    }


def _stage_v4(
    args: argparse.Namespace, result: Path
) -> tuple[Path, dict[str, str], list[dict[str, object]]]:
    config = json.loads(args.chain_config.read_text(encoding="utf-8"))
    if Path(config["canonical_selection"]).resolve() != args.selection.resolve():
        raise ValueError("v4 manifest and requested canonical selection differ")
    validate(args.session_dir, args.selection)
    stage = result / "selected-images"
    staged = materialize_selected_frames(args.session_dir, args.selection, stage)
    supplementary = config["supplementary_frames"]
    candidates = Path(config["candidate_extraction"]["directory"]) / "frames"
    hashes = _validate_unique_supplementary_content(staged, supplementary, candidates)
    for item in supplementary:
        source = candidates / str(item["filename"])
        if not source.is_file():
            raise ValueError(f"supplementary candidate is missing: {source}")
        (stage / str(item["filename"])).symlink_to(source.resolve())
    if len(list(stage.iterdir())) != 125 or len(hashes) != 125:
        raise ValueError("v4 staging does not contain exactly 125 unique inputs")
    return stage, hashes, supplementary


def _verify_input_hashes(stage: Path, expected: dict[str, str]) -> None:
    actual_names = {path.name for path in stage.iterdir()}
    if actual_names != set(expected):
        raise ValueError("staged input filenames differ from the frozen v4 manifest")
    observed = {name: _sha256(stage / name) for name in sorted(expected)}
    if observed != expected:
        raise ValueError("staged input hashes differ from the frozen v4 manifest")


def _upstream_commands(
    colmap: Path, database: Path, stage: Path, names: list[str], seed: int
) -> tuple[list[str], list[str]]:
    image_list = database.parent / "supplementary-images.txt"
    image_list.write_text("\n".join(names) + "\n", encoding="utf-8")
    common = [
        str(colmap),
        "--default_random_seed",
        str(seed),
        "--database_path",
        str(database),
    ]
    return (
        [
            common[0],
            "feature_extractor",
            *common[1:],
            "--image_path",
            str(stage),
            "--image_list_path",
            str(image_list),
            "--ImageReader.camera_model",
            "SIMPLE_RADIAL",
            "--ImageReader.existing_camera_id",
            "1",
            "--FeatureExtraction.use_gpu",
            "1",
        ],
        [
            common[0],
            "exhaustive_matcher",
            *common[1:],
            "--FeatureMatching.use_gpu",
            "1",
            "--TwoViewGeometry.random_seed",
            str(seed),
        ],
    )


def _mapper_command(
    colmap: Path, database: Path, stage: Path, sparse: Path, seed: int
) -> list[str]:
    return [
        str(colmap),
        "mapper",
        "--default_random_seed",
        str(seed),
        "--database_path",
        str(database),
        "--image_path",
        str(stage),
        "--output_path",
        str(sparse),
        "--Mapper.multiple_models",
        "1",
        "--Mapper.ba_refine_focal_length",
        "1",
        "--Mapper.ba_refine_principal_point",
        "0",
        "--Mapper.ba_refine_extra_params",
        "1",
        "--Mapper.random_seed",
        str(seed),
    ]


def _initial_pairs(log: Path) -> list[list[int]]:
    return [
        [int(first), int(second)]
        for first, second in INITIAL_PAIR.findall(log.read_text(encoding="utf-8"))
    ]


def _normalized_models(models: list[set[str]]) -> list[set[str]]:
    """Normalize model identity by membership, never sparse directory name."""
    return sorted(models, key=lambda model: tuple(sorted(model)))


def _structural_comparison(
    left: dict[str, object], right: dict[str, object]
) -> dict[str, bool]:
    fields = (
        "unique_registered",
        "model_memberships",
        "overlap_sets",
        "frontier_membership",
        "supplementary_membership",
        "unregistered_images",
        "initial_pair_sequence",
    )
    return {field: left[field] == right[field] for field in fields}


def _replay(
    source: Path,
    expected: dict[str, object],
    replay: Path,
    colmap: Path,
    stage: Path,
    seed: int,
    supplementary: set[str],
    input_hashes: dict[str, str],
) -> dict[str, object]:
    _verify_input_hashes(stage, input_hashes)
    working = replay / "working"
    pre = _copy_verified(source, working, expected)
    sparse = replay / "sparse"
    sparse.mkdir(parents=True)
    command = _mapper_command(colmap, working / "database.db", stage, sparse, seed)
    elapsed = _run(command, replay / "mapper.log")
    models = _normalized_models(
        [
            set(_read_model_images(path / "images.bin"))
            for path in sorted(sparse.iterdir())
            if (path / "images.bin").is_file()
        ]
    )
    for path in sorted(sparse.iterdir()):
        if (path / "images.bin").is_file():
            _run(
                [str(colmap), "model_analyzer", "--path", str(path)],
                path / "model-analyzer.txt",
            )
    post = _artifact_manifest(working)
    if _artifact_manifest(source) != expected:
        raise ValueError("frozen replay source changed during mapper execution")
    summary = {
        "source_pre_mapper_artifacts": expected,
        "working_pre_mapper_artifacts": pre,
        "working_post_mapper_artifacts": post,
        "command": command,
        "seed": seed,
        "environment": _environment(colmap),
        "runtime_seconds": elapsed,
        "initial_pair_sequence": _initial_pairs(replay / "mapper.log"),
        **_model_summary(models, supplementary),
    }
    summary["unregistered_images"] = sorted(set(input_hashes) - set().union(*models))
    return summary


def run(args: argparse.Namespace) -> dict[str, object]:
    result = args.result_dir.resolve()
    if result.exists():
        raise ValueError(f"result directory already exists: {result}")
    result.mkdir(parents=True)
    stage, input_hashes, supplementary = _stage_v4(args, result)
    environment = _environment(args.colmap)
    captures: dict[str, dict[str, object]] = {}
    for label in ("A", "B"):
        capture = result / "pre-mapper" / f"capture-{label}"
        work = capture / "upstream-work"
        work.mkdir(parents=True)
        _verify_input_hashes(stage, input_hashes)
        database = work / "database.db"
        reset = copy_and_reset(args.baseline_database, database)
        feature, matching = _upstream_commands(
            args.colmap,
            database,
            stage,
            [str(item["filename"]) for item in supplementary],
            args.seed,
        )
        feature_seconds = _run(feature, work / "feature.log")
        matching_seconds = _run(matching, work / "matching.log")
        completed = _utc_now()
        raw = _copy_artifacts(database, capture / "raw")
        inspect = capture / "inspect-copy"
        _copy_verified(capture / "raw", inspect, raw)
        metadata = {
            "capture_timestamp": _utc_now(),
            "upstream_completion_timestamp": completed,
            "input_content_hashes": input_hashes,
            "seed": args.seed,
            "environment": environment,
            "commands": {"feature_extractor": feature, "exhaustive_matcher": matching},
            "runtime_seconds": {
                "feature_extraction": feature_seconds,
                "matching": matching_seconds,
            },
            "database_copy_reset": reset,
            "raw_artifacts": raw,
            "sqlite_inspection": _sqlite_metadata(inspect / "database.db"),
        }
        (capture / "metadata.json").write_text(
            json.dumps(metadata, indent=2) + "\n", encoding="utf-8"
        )
        captures[label] = metadata
    comparison = {
        "byte_level": {
            "A": captures["A"]["raw_artifacts"],
            "B": captures["B"]["raw_artifacts"],
        },
        "semantic_level": compare_databases(
            result / "pre-mapper/capture-A/inspect-copy/database.db",
            result / "pre-mapper/capture-B/inspect-copy/database.db",
        ),
        "sqlite_metadata": {
            key: captures[key]["sqlite_inspection"] for key in captures
        },
    }
    comparisons = result / "comparisons"
    comparisons.mkdir()
    (comparisons / "pre-mapper-comparison.json").write_text(
        json.dumps(comparison, indent=2) + "\n", encoding="utf-8"
    )
    replay_results = {}
    for source_label in ("A", "B"):
        for number in (1, 2):
            name = f"{source_label}{number}"
            replay_results[name] = _replay(
                result / f"pre-mapper/capture-{source_label}/raw",
                captures[source_label]["raw_artifacts"],
                result / f"mapper-replays/{name}",
                args.colmap,
                stage,
                args.seed,
                {str(item["filename"]) for item in supplementary},
                input_hashes,
            )
    replay_comparisons = {
        "A1_vs_A2": _structural_comparison(replay_results["A1"], replay_results["A2"]),
        "B1_vs_B2": _structural_comparison(replay_results["B1"], replay_results["B2"]),
        "A1_vs_B1": _structural_comparison(replay_results["A1"], replay_results["B1"]),
    }
    (comparisons / "replays.json").write_text(
        json.dumps(
            {"replays": replay_results, "comparisons": replay_comparisons},
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    return {
        "captures": captures,
        "comparison": comparison,
        "replays": replay_results,
        "replay_comparisons": replay_comparisons,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-database", required=True, type=Path)
    parser.add_argument("--session-dir", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--chain-config", required=True, type=Path)
    parser.add_argument("--result-dir", required=True, type=Path)
    parser.add_argument("--colmap", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=20260921)
    args = parser.parse_args(argv)
    try:
        run(args)
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
