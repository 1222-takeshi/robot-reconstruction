#!/usr/bin/env python3
"""Materialize a selected frame manifest and run one isolated COLMAP SfM baseline."""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import time
from pathlib import Path

from scripts.frame_selection_manifest import validate


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def materialize_selected_frames(
    session_dir: Path, selection: Path, stage_dir: Path
) -> list[dict[str, str]]:
    """Create a flat symlink directory containing exactly the manifest's keep frames."""
    manifest = validate(session_dir, selection)
    keep = [
        frame["frame"] for frame in manifest["frames"] if frame["decision"] == "keep"
    ]
    if stage_dir.exists():
        raise ValueError(f"staging directory already exists: {stage_dir}")
    if len({Path(name).name for name in keep}) != len(keep):
        raise ValueError("selected frame filenames are not unique")
    stage_dir.mkdir(parents=True)
    records = []
    for name in keep:
        source = session_dir / name
        if not source.is_file():
            raise ValueError(f"selected frame does not exist: {source}")
        destination = stage_dir / Path(name).name
        destination.symlink_to(source.resolve())
        records.append({"filename": destination.name, "sha256": _sha256(source)})
    verify_staged_frames(session_dir, selection, stage_dir, records)
    return records


def verify_source_hashes(session_dir: Path, records: list[dict[str, str]]) -> None:
    """Fail if a prepared input differs from the hash recorded at staging time."""
    for record in records:
        source = session_dir / "frames" / record["filename"]
        if _sha256(source) != record["sha256"]:
            raise ValueError(f"prepared image changed during run: {source.name}")


def verify_staged_frames(
    session_dir: Path,
    selection: Path,
    stage_dir: Path,
    records: list[dict[str, str]] | None = None,
) -> None:
    """Fail unless staging is exactly the keep set and every link targets its source."""
    manifest = validate(session_dir, selection)
    expected = {
        Path(frame["frame"]).name
        for frame in manifest["frames"]
        if frame["decision"] == "keep"
    }
    found = {path.name for path in stage_dir.iterdir()}
    if found != expected or len(found) != len(expected):
        raise ValueError("staged files do not exactly match manifest keep frames")
    for frame in manifest["frames"]:
        staged = stage_dir / Path(frame["frame"]).name
        if frame["decision"] == "reject" and staged.exists():
            raise ValueError(f"rejected frame is staged: {staged.name}")
    for name in expected:
        staged = stage_dir / name
        source = (session_dir / "frames" / name).resolve()
        if not staged.is_symlink() or staged.resolve() != source:
            raise ValueError(f"staged frame is not the expected symlink: {name}")
    if records is not None:
        verify_source_hashes(session_dir, records)


def _run(command: list[str]) -> float:
    started = time.perf_counter()
    subprocess.run(
        command,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )
    return time.perf_counter() - started


def _models(sparse_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in sparse_dir.iterdir()
        if path.is_dir() and (path / "cameras.bin").is_file()
    )


def run_baseline(args: argparse.Namespace) -> dict[str, object]:
    started = time.perf_counter()
    session_dir = args.session_dir.resolve()
    selection = args.selection.resolve()
    result_dir = args.result_dir.resolve()
    stage_dir = result_dir / "selected-images"
    database = result_dir / "database.db"
    sparse_dir = result_dir / "sparse"
    if result_dir.exists():
        raise ValueError(f"result directory already exists: {result_dir}")
    manifest = validate(session_dir, selection)
    result_dir.mkdir(parents=True)
    sparse_dir.mkdir()
    staged_hashes = materialize_selected_frames(session_dir, selection, stage_dir)
    commands = {
        "feature_extractor": [
            str(args.colmap),
            "feature_extractor",
            "--default_random_seed",
            str(args.random_seed),
            "--database_path",
            str(database),
            "--image_path",
            str(stage_dir),
            "--ImageReader.camera_model",
            "SIMPLE_RADIAL",
            "--ImageReader.single_camera",
            "1",
            "--FeatureExtraction.use_gpu",
            "1",
        ],
        "exhaustive_matcher": [
            str(args.colmap),
            "exhaustive_matcher",
            "--default_random_seed",
            str(args.random_seed),
            "--database_path",
            str(database),
            "--FeatureMatching.use_gpu",
            "1",
            "--TwoViewGeometry.random_seed",
            str(args.random_seed),
        ],
        "mapper": [
            str(args.colmap),
            "mapper",
            "--default_random_seed",
            str(args.random_seed),
            "--database_path",
            str(database),
            "--image_path",
            str(stage_dir),
            "--output_path",
            str(sparse_dir),
            "--Mapper.multiple_models",
            "1",
            "--Mapper.ba_refine_focal_length",
            "1",
            "--Mapper.ba_refine_principal_point",
            "0",
            "--Mapper.ba_refine_extra_params",
            "1",
            "--Mapper.random_seed",
            str(args.random_seed),
        ],
    }
    elapsed = {name: _run(command) for name, command in commands.items()}
    models = _models(sparse_dir)
    analyses = {}
    analysis_seconds = 0.0
    ply_export_seconds = 0.0
    for model in models:
        analysis_path = model / "model-analyzer.txt"
        analysis_started = time.perf_counter()
        with analysis_path.open("w", encoding="utf-8") as output:
            subprocess.run(
                [str(args.colmap), "model_analyzer", "--path", str(model)],
                check=True,
                stdout=output,
                stderr=subprocess.STDOUT,
            )
        analysis_seconds += time.perf_counter() - analysis_started
        ply_path = model / "sparse.ply"
        ply_export_seconds += _run(
            [
                str(args.colmap),
                "model_converter",
                "--input_path",
                str(model),
                "--output_path",
                str(ply_path),
                "--output_type",
                "PLY",
            ]
        )
        analyses[model.name] = {
            "analysis_path": str(analysis_path),
            "ply_path": str(ply_path),
        }
    verify_staged_frames(session_dir, selection, stage_dir, staged_hashes)
    summary = {
        "selection": str(selection),
        "session": manifest["session"],
        "source_filename": manifest["source_filename"],
        "selected_images": len(staged_hashes),
        "camera_policy": {
            "model": "SIMPLE_RADIAL",
            "shared_within_session": True,
            "refine_focal_length": True,
            "refine_principal_point": False,
            "refine_extra_params": True,
        },
        "matching_strategy": "exhaustive_matcher with GPU SIFT matching",
        "random_seed": args.random_seed,
        "commands": commands,
        "runtime_seconds": {
            **elapsed,
            "model_analysis": analysis_seconds,
            "ply_export": ply_export_seconds,
            "core_sparse_pipeline": sum(elapsed.values()),
            "total": time.perf_counter() - started,
        },
        "staged_sha256": staged_hashes,
        "models": analyses,
    }
    (result_dir / "run-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-dir", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--result-dir", required=True, type=Path)
    parser.add_argument("--colmap", required=True, type=Path)
    parser.add_argument("--random-seed", type=int, default=20260921)
    parser.add_argument("--stage-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.stage_only:
            materialize_selected_frames(
                args.session_dir.resolve(),
                args.selection.resolve(),
                args.result_dir.resolve(),
            )
        else:
            run_baseline(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
