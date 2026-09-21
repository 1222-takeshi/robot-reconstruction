#!/usr/bin/env python3
"""Run the single isolated main-front sequential matching diagnostic."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import statistics
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

from scripts.analyze_colmap_view_graph import MAX_IMAGE_ID, _image_pair, _read_model_images
from scripts.frame_selection_manifest import validate
from scripts.run_colmap_sparse import materialize_selected_frames, verify_staged_frames


OFFSETS = (1, 2, 3, 5)
PRESERVED_FEATURE_TABLES = ("cameras", "images", "keypoints", "descriptors")
CLEARED_MATCH_TABLES = ("matches", "two_view_geometries")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): (
            _sha256(path) if not path.is_symlink() else hashlib.sha256(
                ("symlink:" + str(path.readlink())).encode("utf-8")
            ).hexdigest()
        )
        for path in sorted(root.rglob("*"))
        if (path.is_file() and not path.is_symlink()) or path.is_symlink()
    }


def _table_counts(connection: sqlite3.Connection, tables: tuple[str, ...]) -> dict[str, int]:
    return {table: connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] for table in tables}


def _table_fingerprints(connection: sqlite3.Connection) -> dict[str, str]:
    """Hash complete rows, including feature blobs, in a stable primary-key order."""
    result = {}
    for table in PRESERVED_FEATURE_TABLES:
        digest = hashlib.sha256()
        for row in connection.execute(f"SELECT * FROM {table} ORDER BY 1"):
            for value in row:
                if isinstance(value, bytes):
                    digest.update(b"B" + value)
                else:
                    digest.update(f"T{value!r}".encode("utf-8"))
                digest.update(b"\0")
        result[table] = digest.hexdigest()
    return result


def _components(nodes: set[str], edges: list[tuple[str, str, int, int]]) -> list[list[str]]:
    adjacency = {node: set() for node in nodes}
    for left, right, _, _ in edges:
        adjacency[left].add(right)
        adjacency[right].add(left)
    unseen, result = set(nodes), []
    while unseen:
        queue = deque([min(unseen)])
        unseen.remove(queue[0])
        component = []
        while queue:
            node = queue.popleft()
            component.append(node)
            for neighbor in adjacency[node]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        result.append(sorted(component))
    return sorted(result, key=lambda component: (-len(component), component))


def temporal_continuity(database: Path, selection: Path) -> dict[str, object]:
    """Read verified temporal pairs only; absent rows and zero rows are unverified."""
    manifest = json.loads(selection.read_text(encoding="utf-8"))
    keep = [frame for frame in manifest["frames"] if frame["decision"] == "keep"]
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        ids = {Path(name).name: image_id for image_id, name in connection.execute("SELECT image_id, name FROM images")}
        geometry = {
            pair_id: (rows, config)
            for pair_id, rows, config in connection.execute("SELECT pair_id, rows, config FROM two_view_geometries")
        }
    if set(ids) != {Path(frame["frame"]).name for frame in keep}:
        raise ValueError("database images do not exactly match manifest keep frames")
    records_by_offset: dict[str, list[dict[str, object]]] = {}
    for offset in OFFSETS:
        records = []
        for index in range(len(keep) - offset):
            first, second = keep[index], keep[index + offset]
            first_name, second_name = Path(first["frame"]).name, Path(second["frame"]).name
            first_id, second_id = sorted((ids[first_name], ids[second_name]))
            rows, config = geometry.get(MAX_IMAGE_ID * first_id + second_id, (0, None))
            records.append({
                "first_image": first_name, "second_image": second_name,
                "first_timestamp_seconds": first["timestamp_seconds"],
                "second_timestamp_seconds": second["timestamp_seconds"],
                "chronological_offset": offset,
                "frame_distance": int(Path(second_name).stem.split("_")[1]) - int(Path(first_name).stem.split("_")[1]),
                "verified_inliers": rows if rows > 0 else None,
                "geometric_configuration": config if rows > 0 else None,
            })
        verified = [record["verified_inliers"] for record in records if record["verified_inliers"] is not None]
        records_by_offset[str(offset)] = records
    summaries = {}
    for offset, records in records_by_offset.items():
        inliers = [record["verified_inliers"] for record in records if record["verified_inliers"] is not None]
        summaries[offset] = {
            "pair_count": len(records), "verified_pair_count": len(inliers),
            "minimum": min(inliers) if inliers else None,
            "median": statistics.median(inliers) if inliers else None,
            "mean": statistics.mean(inliers) if inliers else None,
            "maximum": max(inliers) if inliers else None,
            "zero_or_unverified_gaps": len(records) - len(inliers),
        }
    consecutive = records_by_offset["1"]
    longer_by_start = {
        record["first_image"]: record
        for offset in ("2", "3", "5") for record in records_by_offset[offset]
        if record["verified_inliers"] is not None
    }
    return {
        "offsets": records_by_offset, "summary": summaries,
        "absent_consecutive_with_verified_longer_range": [
            record for record in consecutive
            if record["verified_inliers"] is None and record["first_image"] in longer_by_start
        ],
        "lowest_verified_consecutive_pairs": sorted(
            (record for record in consecutive if record["verified_inliers"] is not None),
            key=lambda record: (record["verified_inliers"], record["first_image"]),
        )[:10],
    }


def copy_features_and_clear_matches(source: Path, destination: Path) -> dict[str, dict[str, int]]:
    if destination.exists():
        raise ValueError(f"database destination already exists: {destination}")
    with sqlite3.connect(f"file:{source}?mode=ro", uri=True) as read_connection, sqlite3.connect(destination) as write_connection:
        source_fingerprints = _table_fingerprints(read_connection)
        read_connection.backup(write_connection)
        before = _table_counts(write_connection, PRESERVED_FEATURE_TABLES + CLEARED_MATCH_TABLES)
        copied_fingerprints = _table_fingerprints(write_connection)
        write_connection.execute("DELETE FROM matches")
        write_connection.execute("DELETE FROM two_view_geometries")
        after = _table_counts(write_connection, PRESERVED_FEATURE_TABLES + CLEARED_MATCH_TABLES)
    if any(before[table] != after[table] for table in PRESERVED_FEATURE_TABLES):
        raise ValueError("feature-copy validation failed")
    if source_fingerprints != copied_fingerprints:
        raise ValueError("feature-copy content validation failed")
    if any(after[table] != 0 for table in CLEARED_MATCH_TABLES):
        raise ValueError("match reset validation failed")
    return {"before_reset": before, "after_reset": after, "feature_fingerprints": copied_fingerprints}


def _run(command: list[str], log: Path) -> float:
    started = time.perf_counter()
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(command, check=True, stdout=output, stderr=subprocess.STDOUT)
    return time.perf_counter() - started


def _models(sparse: Path) -> list[Path]:
    return sorted(path for path in sparse.iterdir() if path.is_dir() and (path / "cameras.bin").is_file())


def run(args: argparse.Namespace) -> dict[str, object]:
    source, result = args.baseline_database.resolve(), args.result_dir.resolve()
    session, selection = args.session_dir.resolve(), args.selection.resolve()
    preserve_roots = [source.parent, args.global_result_dir.resolve()]
    if result.exists():
        raise ValueError(f"result directory already exists: {result}")
    manifest = validate(session, selection)
    started = time.perf_counter()
    source_hashes = {str(root): _tree_hashes(root) for root in preserve_roots}
    result.mkdir(parents=True)
    (result / "preserved-inputs.sha256.json").write_text(json.dumps(source_hashes, indent=2) + "\n")
    temporal = temporal_continuity(source, selection)
    (result / "temporal-continuity.json").write_text(json.dumps(temporal, indent=2) + "\n")
    staged = materialize_selected_frames(session, selection, result / "selected-images")
    reset = copy_features_and_clear_matches(source, result / "database.db")
    colmap = str(args.colmap.resolve())
    matcher = [colmap, "sequential_matcher", "--database_path", str(result / "database.db"),
               "--FeatureMatching.use_gpu", "1", "--SequentialMatching.overlap", "10",
               "--SequentialMatching.quadratic_overlap", "1", "--SequentialMatching.loop_detection", "0"]
    mapper = [colmap, "mapper", "--database_path", str(result / "database.db"),
              "--image_path", str(result / "selected-images"), "--output_path", str(result / "sparse"),
              "--Mapper.multiple_models", "1", "--Mapper.ba_refine_focal_length", "1",
              "--Mapper.ba_refine_principal_point", "0", "--Mapper.ba_refine_extra_params", "1"]
    (result / "sparse").mkdir()
    matching_seconds = _run(matcher, result / "sequential-matcher.log")
    graph = temporal_continuity(result / "database.db", selection)  # temporal shape also documents sequential pairs
    with sqlite3.connect(f"file:{result / 'database.db'}?mode=ro", uri=True) as connection:
        ids = {image_id: Path(name).name for image_id, name in connection.execute("SELECT image_id, name FROM images")}
        edges = [(ids[a], ids[b], rows, config) for pair_id, rows, config in connection.execute("SELECT pair_id, rows, config FROM two_view_geometries WHERE rows > 0") for a, b in [_image_pair(pair_id)]]
    components = _components(set(ids.values()), edges)
    (result / "sequential-view-graph.json").write_text(json.dumps({"edge_count": len(edges), "components": [{"image_count": len(c), "image_names": c} for c in components], "temporal_pairs": graph}, indent=2) + "\n")
    mapper_seconds = _run(mapper, result / "mapper.log")
    models = _models(result / "sparse")
    model_outputs = {}
    for model in models:
        analyzer, ply = model / "model-analyzer.txt", model / "sparse.ply"
        _run([colmap, "model_analyzer", "--path", str(model)], analyzer)
        _run([colmap, "model_converter", "--input_path", str(model), "--output_path", str(ply), "--output_type", "PLY"], model / "model-converter.log")
        model_outputs[model.name] = {"registered_images": len(_read_model_images(model / "images.bin")), "analyzer": str(analyzer), "ply": str(ply)}
    verify_staged_frames(session, selection, result / "selected-images", staged)
    final_hashes = {str(root): _tree_hashes(root) for root in preserve_roots}
    if final_hashes != source_hashes:
        raise ValueError("a preserved baseline/global input changed")
    summary = {"selected_images": len(staged), "camera_policy": {"model": "SIMPLE_RADIAL", "shared_within_session": True, "refine_focal_length": True, "refine_principal_point": False, "refine_extra_params": True}, "commands": {"sequential_matcher": matcher, "mapper": mapper}, "database_copy_reset": reset, "sequential_verified_edge_count": len(edges), "sequential_component_sizes": [len(c) for c in components], "models": model_outputs, "runtime_seconds": {"matching": matching_seconds, "mapper": mapper_seconds, "total": time.perf_counter() - started}}
    (result / "run-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-database", required=True, type=Path)
    parser.add_argument("--global-result-dir", required=True, type=Path)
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
