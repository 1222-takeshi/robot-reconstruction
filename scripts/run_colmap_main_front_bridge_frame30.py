#!/usr/bin/env python3
"""Run one isolated exhaustive SfM ablation that adds only main-front frame 30."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from scripts.analyze_colmap_view_graph import (
    MAX_IMAGE_ID,
    _image_pair,
    _read_model_images,
)
from scripts.run_colmap_main_front_sequential import _table_fingerprints, _tree_hashes

BRIDGE_NAME = "frame_000030_t000016_500000.jpg"
PRESERVED_FEATURE_TABLES = ("cameras", "images", "keypoints", "descriptors")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _keep_and_bridge(selection: Path) -> list[str]:
    manifest = json.loads(selection.read_text(encoding="utf-8"))
    names = [
        Path(frame["frame"]).name
        for frame in manifest["frames"]
        if frame["decision"] == "keep"
    ]
    if len(names) != 120 or BRIDGE_NAME in names:
        raise ValueError("canonical selection is not the expected 120 keep frames")
    return sorted(names + [BRIDGE_NAME])


def stage_bridge_input(
    session: Path, selection: Path, stage: Path
) -> list[dict[str, str]]:
    """Create exactly the 120 canonical keep images plus rejected frame 30."""
    if stage.exists():
        raise ValueError(f"staging directory already exists: {stage}")
    records = []
    stage.mkdir(parents=True)
    for name in _keep_and_bridge(selection):
        source = session / "frames" / name
        if not source.is_file():
            raise ValueError(f"bridge input is missing: {source}")
        target = stage / name
        target.symlink_to(source.resolve())
        records.append({"filename": name, "sha256": _sha256(source)})
    verify_bridge_input(session, selection, stage, records)
    return records


def verify_bridge_input(
    session: Path,
    selection: Path,
    stage: Path,
    records: list[dict[str, str]] | None = None,
) -> None:
    expected = set(_keep_and_bridge(selection))
    actual = {path.name for path in stage.iterdir()}
    if actual != expected or len(actual) != 121:
        raise ValueError(
            "staging does not contain exactly 120 keep frames plus frame 30"
        )
    for name in expected:
        link, source = stage / name, (session / "frames" / name).resolve()
        if not link.is_symlink() or link.resolve() != source:
            raise ValueError(f"unexpected staged image: {name}")
    if any("frame_000028_" in name for name in actual):
        raise ValueError("rejected frame 28 is staged")
    if records is not None:
        for record in records:
            if _sha256(session / "frames" / record["filename"]) != record["sha256"]:
                raise ValueError(f"prepared image changed: {record['filename']}")


def copy_and_reset(source: Path, destination: Path) -> dict[str, object]:
    if destination.exists():
        raise ValueError(f"database destination already exists: {destination}")
    with (
        sqlite3.connect(f"file:{source}?mode=ro", uri=True) as read,
        sqlite3.connect(destination) as write,
    ):
        source_features = _table_fingerprints(read)
        read.backup(write)
        copied_features = _table_fingerprints(write)
        before = {
            table: write.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in PRESERVED_FEATURE_TABLES + ("matches", "two_view_geometries")
        }
        write.execute("DELETE FROM matches")
        write.execute("DELETE FROM two_view_geometries")
        after = {
            table: write.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in PRESERVED_FEATURE_TABLES + ("matches", "two_view_geometries")
        }
    if source_features != copied_features or before["images"] != 120:
        raise ValueError("baseline feature copy validation failed")
    if (
        any(before[name] != after[name] for name in PRESERVED_FEATURE_TABLES)
        or after["matches"]
        or after["two_view_geometries"]
    ):
        raise ValueError("database reset validation failed")
    return {
        "before_reset": before,
        "after_reset": after,
        "feature_fingerprints": copied_features,
    }


def _run(command: list[str], log: Path) -> float:
    started = time.perf_counter()
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(command, check=True, stdout=output, stderr=subprocess.STDOUT)
    return time.perf_counter() - started


def _pair_id(first: int, second: int) -> int:
    first, second = sorted((first, second))
    return MAX_IMAGE_ID * first + second


def bridge_diagnostics(database: Path) -> dict[str, object]:
    pairs = [
        ("29-30", "frame_000029_t000016_000000.jpg", BRIDGE_NAME),
        ("30-31", BRIDGE_NAME, "frame_000031_t000017_000000.jpg"),
    ]
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        ids = {
            Path(name).name: image_id
            for image_id, name in connection.execute(
                "SELECT image_id, name FROM images"
            )
        }
        result = {}
        for label, first, second in pairs:
            pair_id = _pair_id(ids[first], ids[second])
            raw = connection.execute(
                "SELECT rows FROM matches WHERE pair_id = ?", (pair_id,)
            ).fetchone()
            geometry = connection.execute(
                "SELECT rows, config FROM two_view_geometries WHERE pair_id = ?",
                (pair_id,),
            ).fetchone()
            result[label] = {
                "images": [first, second],
                "raw_match_count": raw[0] if raw else None,
                "verified_inliers": geometry[0]
                if geometry and geometry[0] > 0
                else None,
                "geometric_configuration": geometry[1]
                if geometry and geometry[0] > 0
                else None,
            }
    result["valid_local_path"] = all(
        result[key]["verified_inliers"] is not None for key, _, _ in pairs
    )
    return result


def baseline_pair(database: Path) -> dict[str, object]:
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        ids = {
            Path(name).name: image_id
            for image_id, name in connection.execute(
                "SELECT image_id, name FROM images"
            )
        }
        pair_id = _pair_id(
            ids["frame_000029_t000016_000000.jpg"],
            ids["frame_000031_t000017_000000.jpg"],
        )
        raw = connection.execute(
            "SELECT rows FROM matches WHERE pair_id = ?", (pair_id,)
        ).fetchone()
        geometry = connection.execute(
            "SELECT rows, config FROM two_view_geometries WHERE pair_id = ?", (pair_id,)
        ).fetchone()
    return {
        "images": [
            "frame_000029_t000016_000000.jpg",
            "frame_000031_t000017_000000.jpg",
        ],
        "raw_match_count": raw[0] if raw else None,
        "verified_inliers": geometry[0] if geometry and geometry[0] > 0 else None,
        "geometric_configuration": geometry[1]
        if geometry and geometry[0] > 0
        else None,
    }


def graph(database: Path) -> dict[str, object]:
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        names = {
            image_id: Path(name).name
            for image_id, name in connection.execute(
                "SELECT image_id, name FROM images"
            )
        }
        edges = [
            (names[first], names[second])
            for pair_id, rows in connection.execute(
                "SELECT pair_id, rows FROM two_view_geometries WHERE rows > 0"
            )
            for first, second in [_image_pair(pair_id)]
        ]
    adjacency = {name: set() for name in names.values()}
    for first, second in edges:
        adjacency[first].add(second)
        adjacency[second].add(first)
    unseen, components = set(adjacency), []
    while unseen:
        queue, component = deque([min(unseen)]), []
        unseen.remove(queue[0])
        while queue:
            name = queue.popleft()
            component.append(name)
            for neighbor in adjacency[name]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        components.append(sorted(component))
    return {
        "verified_edge_count": len(edges),
        "components": sorted(components, key=lambda item: (-len(item), item)),
    }


def _models(sparse: Path) -> list[Path]:
    return sorted(
        path
        for path in sparse.iterdir()
        if path.is_dir() and (path / "cameras.bin").is_file()
    )


def run(args: argparse.Namespace) -> dict[str, object]:
    result, baseline = args.result_dir.resolve(), args.baseline_database.resolve()
    session, selection = args.session_dir.resolve(), args.selection.resolve()
    preserved = [
        baseline.parent,
        args.global_result_dir.resolve(),
        args.sequential_result_dir.resolve(),
        selection,
    ]
    if result.exists():
        raise ValueError(f"result directory already exists: {result}")
    before_hashes = {
        str(path): _tree_hashes(path) if path.is_dir() else {path.name: _sha256(path)}
        for path in preserved
    }
    result.mkdir(parents=True)
    (result / "preserved-inputs.sha256.json").write_text(
        json.dumps(before_hashes, indent=2) + "\n"
    )
    staged = stage_bridge_input(session, selection, result / "selected-images")
    reset = copy_and_reset(baseline, result / "database.db")
    image_list = result / "frame30-image-list.txt"
    image_list.write_text(BRIDGE_NAME + "\n", encoding="utf-8")
    colmap = str(args.colmap.resolve())
    feature = [
        colmap,
        "feature_extractor",
        "--database_path",
        str(result / "database.db"),
        "--image_path",
        str(result / "selected-images"),
        "--image_list_path",
        str(image_list),
        "--ImageReader.camera_model",
        "SIMPLE_RADIAL",
        "--ImageReader.existing_camera_id",
        "1",
        "--FeatureExtraction.use_gpu",
        "1",
    ]
    extraction_seconds = _run(feature, result / "frame30-feature-extractor.log")
    with sqlite3.connect(
        f"file:{result / 'database.db'}?mode=ro", uri=True
    ) as connection:
        image_row = connection.execute(
            "SELECT image_id, camera_id FROM images WHERE name = ?", (BRIDGE_NAME,)
        ).fetchone()
        keypoint_row = (
            connection.execute(
                "SELECT rows FROM keypoints WHERE image_id = ?", (image_row[0],)
            ).fetchone()
            if image_row
            else None
        )
        descriptor_row = (
            connection.execute(
                "SELECT rows FROM descriptors WHERE image_id = ?", (image_row[0],)
            ).fetchone()
            if image_row
            else None
        )
        count = connection.execute("SELECT COUNT(*) FROM images").fetchone()[0]
    if (
        not image_row
        or image_row[1] != 1
        or not keypoint_row
        or not descriptor_row
        or count != 121
    ):
        raise ValueError("frame 30 feature extraction validation failed")
    matcher = [
        colmap,
        "exhaustive_matcher",
        "--database_path",
        str(result / "database.db"),
        "--FeatureMatching.use_gpu",
        "1",
    ]
    matching_seconds = _run(matcher, result / "exhaustive-matcher.log")
    bridge = bridge_diagnostics(result / "database.db")
    baseline_29_31 = baseline_pair(baseline)
    view_graph = graph(result / "database.db")
    (result / "bridge-diagnostics.json").write_text(
        json.dumps(
            {
                "29-30": bridge["29-30"],
                "30-31": bridge["30-31"],
                "29-31_baseline": baseline_29_31,
                "valid_local_path": bridge["valid_local_path"],
            },
            indent=2,
        )
        + "\n"
    )
    (result / "view-graph.json").write_text(json.dumps(view_graph, indent=2) + "\n")
    (result / "sparse").mkdir()
    mapper = [
        colmap,
        "mapper",
        "--database_path",
        str(result / "database.db"),
        "--image_path",
        str(result / "selected-images"),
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
    ]
    mapper_seconds = _run(mapper, result / "mapper.log")
    models, model_outputs = _models(result / "sparse"), {}
    for model in models:
        analyzer, ply = model / "model-analyzer.txt", model / "sparse.ply"
        _run([colmap, "model_analyzer", "--path", str(model)], analyzer)
        _run(
            [
                colmap,
                "model_converter",
                "--input_path",
                str(model),
                "--output_path",
                str(ply),
                "--output_type",
                "PLY",
            ],
            model / "model-converter.log",
        )
        names = _read_model_images(model / "images.bin")
        model_outputs[model.name] = {
            "registered_images": len(names),
            "frame30_registered": BRIDGE_NAME in names,
            "image_names": sorted(names),
            "analyzer": str(analyzer),
            "ply": str(ply),
        }
    verify_bridge_input(session, selection, result / "selected-images", staged)
    after_hashes = {
        str(path): _tree_hashes(path) if path.is_dir() else {path.name: _sha256(path)}
        for path in preserved
    }
    if before_hashes != after_hashes:
        raise ValueError("a preserved input changed")
    summary = {
        "selected_images": len(staged),
        "added_image": BRIDGE_NAME,
        "camera_policy": {
            "model": "SIMPLE_RADIAL",
            "shared_within_session": True,
            "refine_focal_length": True,
            "refine_principal_point": False,
            "refine_extra_params": True,
        },
        "commands": {
            "feature_extractor_frame30": feature,
            "exhaustive_matcher": matcher,
            "mapper": mapper,
        },
        "database_copy_reset": reset,
        "frame30_feature_rows": {
            "keypoints": keypoint_row[0],
            "descriptors": descriptor_row[0],
        },
        "bridge": bridge,
        "view_graph": {
            "verified_edge_count": view_graph["verified_edge_count"],
            "component_sizes": [
                len(component) for component in view_graph["components"]
            ],
        },
        "models": model_outputs,
        "runtime_seconds": {
            "feature_extraction_frame30": extraction_seconds,
            "matching": matching_seconds,
            "mapper": mapper_seconds,
        },
    }
    (result / "run-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-database", required=True, type=Path)
    parser.add_argument("--global-result-dir", required=True, type=Path)
    parser.add_argument("--sequential-result-dir", required=True, type=Path)
    parser.add_argument("--session-dir", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--result-dir", required=True, type=Path)
    parser.add_argument("--colmap", required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        run(args)
    except (OSError, ValueError, sqlite3.Error, subprocess.CalledProcessError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
