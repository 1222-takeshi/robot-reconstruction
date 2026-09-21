#!/usr/bin/env python3
"""Run one fixed-seed exhaustive/incremental ablation for a tracked frontier chain."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

from scripts.analyze_colmap_view_graph import _read_model_images
from scripts.frame_selection_manifest import validate
from scripts.run_colmap_main_front_bridge_frame30 import _run, copy_and_reset
from scripts.run_colmap_sparse import materialize_selected_frames


def _validate_unique_supplementary_content(
    records: list[dict[str, str]],
    supplementary: list[dict[str, object]],
    candidates: Path,
) -> dict[str, str]:
    canonical_hashes = {record["sha256"] for record in records}
    if len(canonical_hashes) != len(records):
        raise ValueError("canonical input contains duplicate content")
    seen: set[str] = set()
    content_hashes = {record["filename"]: record["sha256"] for record in records}
    for item in supplementary:
        source = candidates / str(item["filename"])
        digest = hashlib.sha256(source.read_bytes()).hexdigest()
        expected = item.get("sha256")
        if expected is not None and digest != expected:
            raise ValueError("supplementary candidate hash does not match manifest")
        if digest in canonical_hashes or digest in seen:
            raise ValueError(
                "supplementary candidate duplicates existing input content"
            )
        seen.add(digest)
        content_hashes[str(item["filename"])] = digest
    if len(content_hashes) != len(records) + len(supplementary):
        raise ValueError("input content hashes are not unique")
    return content_hashes


def run(args: argparse.Namespace) -> dict[str, object]:
    result = args.result_dir.resolve()
    if result.exists():
        raise ValueError(f"result already exists: {result}")
    config = json.loads(args.chain_config.read_text(encoding="utf-8"))
    configured_selection = Path(config["canonical_selection"]).resolve()
    if configured_selection != args.selection.resolve():
        raise ValueError("chain manifest and requested canonical selection differ")
    manifest = validate(args.session_dir, args.selection)
    canonical_names = {
        Path(frame["frame"]).name
        for frame in manifest["frames"]
        if frame["decision"] == "keep"
    }
    with sqlite3.connect(f"file:{args.baseline_database}?mode=ro", uri=True) as source:
        database_names = {
            Path(name).name for (name,) in source.execute("SELECT name FROM images")
        }
    if database_names != canonical_names:
        raise ValueError("baseline database does not exactly match canonical selection")
    supplementary = config["supplementary_frames"]
    if not supplementary:
        raise ValueError("the controlled ablation requires supplementary candidates")
    result.mkdir(parents=True)
    stage = result / "selected-images"
    staged = materialize_selected_frames(args.session_dir, args.selection, stage)
    candidates = Path(config["candidate_extraction"]["directory"]) / "frames"
    content_hashes = _validate_unique_supplementary_content(
        staged, supplementary, candidates
    )
    for item in supplementary:
        source = candidates / item["filename"]
        if not source.is_file():
            raise ValueError(f"supplementary candidate is missing: {source}")
        (stage / item["filename"]).symlink_to(source.resolve())
    selected_images = 120 + len(supplementary)
    if len(list(stage.iterdir())) != selected_images:
        raise ValueError("staging does not match canonical plus supplementary count")
    reset = copy_and_reset(args.baseline_database, result / "database.db")
    names = [item["filename"] for item in supplementary]
    image_list = result / "supplementary-images.txt"
    image_list.write_text("\n".join(names) + "\n", encoding="utf-8")
    colmap, seed = str(args.colmap), str(args.seed)
    feature = [
        colmap,
        "feature_extractor",
        "--default_random_seed",
        seed,
        "--database_path",
        str(result / "database.db"),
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
    ]
    matching = [
        colmap,
        "exhaustive_matcher",
        "--default_random_seed",
        seed,
        "--database_path",
        str(result / "database.db"),
        "--FeatureMatching.use_gpu",
        "1",
        "--TwoViewGeometry.random_seed",
        seed,
    ]
    mapper = [
        colmap,
        "mapper",
        "--default_random_seed",
        seed,
        "--database_path",
        str(result / "database.db"),
        "--image_path",
        str(stage),
        "--output_path",
        str(result / "sparse"),
        "--Mapper.multiple_models",
        "1",
        "--Mapper.ba_refine_focal_length",
        "1",
        "--Mapper.ba_refine_principal_point",
        "0",
        "--Mapper.ba_refine_extra_params",
        "1",
        "--Mapper.random_seed",
        seed,
    ]
    feature_seconds = _run(feature, result / "feature.log")
    matching_seconds = _run(matching, result / "matching.log")
    (result / "sparse").mkdir()
    mapper_seconds = _run(mapper, result / "mapper.log")
    models = {}
    for path in sorted((result / "sparse").iterdir()):
        if not path.is_dir() or not (path / "cameras.bin").is_file():
            continue
        names_in_model = sorted(_read_model_images(path / "images.bin"))
        analyzer = path / "model-analyzer.txt"
        _run([colmap, "model_analyzer", "--path", str(path)], analyzer)
        models[path.name] = {
            "image_names": names_in_model,
            "registered_images": len(names_in_model),
            "supplementary_registered": sorted(set(names) & set(names_in_model)),
        }
    summary = {
        "selected_images": selected_images,
        "supplementary": supplementary,
        "input_content_hashes": content_hashes,
        "random_seed": args.seed,
        "database_copy_reset": reset,
        "commands": {
            "feature_extractor": feature,
            "exhaustive_matcher": matching,
            "mapper": mapper,
        },
        "models": models,
        "runtime_seconds": {
            "feature_extraction": feature_seconds,
            "matching": matching_seconds,
            "mapper": mapper_seconds,
        },
    }
    (result / "run-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    return summary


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
