#!/usr/bin/env python3
"""Build a read-only-derived local COLMAP graph for the main-front frontier."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import struct
import subprocess
import sys
import time
from pathlib import Path

from scripts.analyze_colmap_partition_support import _read_images
from scripts.analyze_colmap_view_graph import _image_pair

ANCHORS = tuple(range(36, 48))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _names(selection: Path) -> tuple[dict[str, float], set[str]]:
    payload = json.loads(selection.read_text(encoding="utf-8"))
    timestamps = {
        Path(frame["frame"]).name: frame["timestamp_seconds"]
        for frame in payload["frames"]
        if frame["decision"] == "keep"
    }
    anchor_names = {name for name in timestamps if int(name.split("_")[1]) in ANCHORS}
    if len(anchor_names) != len(ANCHORS):
        raise ValueError("canonical selection does not contain frontier anchors 36--47")
    return timestamps, anchor_names


def _candidate_records(
    candidates: Path, canonical_timestamps: set[float]
) -> list[dict[str, object]]:
    metadata = json.loads((candidates / "metadata.json").read_text(encoding="utf-8"))
    records = []
    for frame in metadata["frames"]:
        timestamp = float(frame["timestamp_seconds"])
        if any(abs(timestamp - value) < 1e-6 for value in canonical_timestamps):
            continue
        name = Path(frame["filename"]).name
        path = candidates / frame["filename"]
        if not path.is_file():
            raise ValueError(f"candidate image is missing: {path}")
        records.append({"name": name, "timestamp_seconds": timestamp, "path": path})
    if not records:
        raise ValueError("no non-canonical candidates remain")
    return records


def _copy_local_features(
    source: Path, destination: Path, names: set[str]
) -> dict[str, int]:
    if destination.exists():
        raise ValueError(f"destination already exists: {destination}")
    with (
        sqlite3.connect(f"file:{source}?mode=ro", uri=True) as read,
        sqlite3.connect(destination) as write,
    ):
        read.backup(write)
        ids = {
            image_id
            for image_id, name in write.execute("SELECT image_id, name FROM images")
            if Path(name).name in names
        }
        if len(ids) != len(names):
            raise ValueError("anchor images are missing from controlled database")
        placeholders = ",".join("?" for _ in ids)
        for table in ("keypoints", "descriptors"):
            write.execute(
                f"DELETE FROM {table} WHERE image_id NOT IN ({placeholders})",
                tuple(ids),
            )
        write.execute(
            f"DELETE FROM images WHERE image_id NOT IN ({placeholders})", tuple(ids)
        )
        write.execute("DELETE FROM matches")
        write.execute("DELETE FROM two_view_geometries")
        counts = {
            table: write.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in (
                "cameras",
                "images",
                "keypoints",
                "descriptors",
                "matches",
                "two_view_geometries",
            )
        }
    if (
        counts["images"] != len(names)
        or counts["matches"]
        or counts["two_view_geometries"]
    ):
        raise ValueError("local database reset validation failed")
    return counts


def _stage(
    stage: Path, session: Path, anchors: set[str], candidates: list[dict[str, object]]
) -> list[dict[str, str]]:
    if stage.exists():
        raise ValueError(f"staging already exists: {stage}")
    stage.mkdir(parents=True)
    records = []
    for name in sorted(anchors):
        source = session / "frames" / name
        target = stage / name
        target.symlink_to(source.resolve())
        records.append({"name": name, "sha256": _sha256(source), "kind": "canonical"})
    for candidate in candidates:
        source = Path(candidate["path"])
        target = stage / str(candidate["name"])
        target.symlink_to(source.resolve())
        records.append(
            {"name": target.name, "sha256": _sha256(source), "kind": "candidate"}
        )
    return records


def _run(command: list[str], log: Path) -> float:
    started = time.perf_counter()
    with log.open("w", encoding="utf-8") as output:
        subprocess.run(command, check=True, stdout=output, stderr=subprocess.STDOUT)
    return time.perf_counter() - started


def _support(
    database: Path,
    candidates: set[str],
    early_model: Path,
    later_model: Path,
    timestamps: dict[str, float],
) -> dict[str, object]:
    models = [
        _read_images(early_model / "images.bin"),
        _read_images(later_model / "images.bin"),
    ]
    memberships = [set(model) for model in models]
    if max(timestamps[name] for name in memberships[0]) < min(
        timestamps[name] for name in memberships[1]
    ):
        pass
    elif max(timestamps[name] for name in memberships[1]) < min(
        timestamps[name] for name in memberships[0]
    ):
        models.reverse()
        memberships.reverse()
    else:
        raise ValueError(
            "controlled models are not a chronologically disjoint partition"
        )
    result = {name: {"early": [], "later": []} for name in candidates}
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        ids = {
            image_id: Path(name).name
            for image_id, name in connection.execute(
                "SELECT image_id, name FROM images"
            )
        }
        rows = connection.execute(
            "SELECT pair_id, rows, cols, config, data FROM two_view_geometries WHERE rows > 0"
        ).fetchall()
    for pair_id, inliers, cols, config, blob in rows:
        first_id, second_id = _image_pair(pair_id)
        first, second = ids[first_id], ids[second_id]
        if cols != 2 or blob is None:
            raise ValueError("unexpected verified correspondence storage")
        for side, membership in enumerate(memberships):
            candidate, registered = (
                (first, second) if first in candidates else (second, first)
            )
            if candidate not in candidates or registered not in membership:
                continue
            candidate_column = 0 if candidate == first else 1
            registered_column = 1 - candidate_column
            point_ids = models[side][registered]["point3d_ids"]
            matched = list(struct.iter_unpack("<II", blob))
            supported_keypoints = {
                pair[registered_column]
                for pair in matched
                if point_ids[pair[registered_column]] >= 0
            }
            supported = {point_ids[index] for index in supported_keypoints}
            result[candidate][("early", "later")[side]].append(
                {
                    "registered_image": registered,
                    "verified_inliers": inliers,
                    "configuration": config,
                    "matched_keypoints_with_points3d": len(supported_keypoints),
                    "unique_points3d": len(supported),
                }
            )
    for record in result.values():
        for side in ("early", "later"):
            record[side].sort(
                key=lambda edge: (-edge["verified_inliers"], edge["registered_image"])
            )
    return result


def run(args: argparse.Namespace) -> dict[str, object]:
    output = args.output.resolve()
    if output.exists():
        raise ValueError(f"output already exists: {output}")
    timestamps, anchors = _names(args.selection)
    candidates = _candidate_records(args.candidates, set(timestamps.values()))
    output.mkdir(parents=True)
    database = output / "local.db"
    counts = _copy_local_features(args.baseline_database, database, anchors)
    staged = _stage(output / "images", args.session_dir, anchors, candidates)
    candidate_list = output / "candidate-images.txt"
    candidate_list.write_text(
        "\n".join(str(item["name"]) for item in candidates) + "\n", encoding="utf-8"
    )
    colmap = str(args.colmap)
    feature = [
        colmap,
        "feature_extractor",
        "--default_random_seed",
        str(args.seed),
        "--database_path",
        str(database),
        "--image_path",
        str(output / "images"),
        "--image_list_path",
        str(candidate_list),
        "--ImageReader.existing_camera_id",
        "1",
        "--FeatureExtraction.use_gpu",
        "1",
    ]
    matcher = [
        colmap,
        "exhaustive_matcher",
        "--default_random_seed",
        str(args.seed),
        "--database_path",
        str(database),
        "--FeatureMatching.use_gpu",
        "1",
        "--TwoViewGeometry.random_seed",
        str(args.seed),
    ]
    feature_seconds = _run(feature, output / "feature.log")
    matching_seconds = _run(matcher, output / "matching.log")
    support = _support(
        database,
        {str(item["name"]) for item in candidates},
        args.early_model,
        args.later_model,
        timestamps,
    )
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        raw = {
            row[0]: row[1]
            for row in connection.execute("SELECT pair_id, rows FROM matches")
        }
        geometries = connection.execute(
            "SELECT pair_id, rows, config FROM two_view_geometries WHERE rows > 0"
        ).fetchall()
        ids = {
            image_id: Path(name).name
            for image_id, name in connection.execute(
                "SELECT image_id, name FROM images"
            )
        }
    edges = []
    for pair_id, inliers, config in geometries:
        first, second = _image_pair(pair_id)
        edges.append(
            {
                "image_a": ids[first],
                "image_b": ids[second],
                "raw_matches": raw.get(pair_id),
                "verified_inliers": inliers,
                "configuration": config,
            }
        )
    candidate_summary = []
    for item in candidates:
        record = support[str(item["name"])]
        early = sum(edge["matched_keypoints_with_points3d"] for edge in record["early"])
        later = sum(edge["matched_keypoints_with_points3d"] for edge in record["later"])
        candidate_summary.append(
            {
                "filename": item["name"],
                "timestamp_seconds": item["timestamp_seconds"],
                "early_support_keypoints": early,
                "later_support_keypoints": later,
                "has_both_sides": bool(early and later),
            }
        )
    summary = {
        "anchors": sorted(anchors),
        "candidates": [
            {"filename": item["name"], "timestamp_seconds": item["timestamp_seconds"]}
            for item in candidates
        ],
        "database_counts_after_reset": counts,
        "staged": staged,
        "commands": {"feature_extractor": feature, "exhaustive_matcher": matcher},
        "runtime_seconds": {
            "feature_extraction": feature_seconds,
            "matching": matching_seconds,
        },
        "verified_edge_count": len(edges),
        "edges": edges,
        "candidate_existing_points3d_support": support,
        "candidate_support_summary": candidate_summary,
    }
    (output / "local-graph.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline-database", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--session-dir", required=True, type=Path)
    parser.add_argument("--candidates", required=True, type=Path)
    parser.add_argument("--early-model", required=True, type=Path)
    parser.add_argument("--later-model", required=True, type=Path)
    parser.add_argument("--colmap", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=20260921)
    args = parser.parse_args(argv)
    try:
        run(args)
    except (
        OSError,
        ValueError,
        sqlite3.Error,
        struct.error,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
