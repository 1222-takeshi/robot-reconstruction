#!/usr/bin/env python3
"""Read-only diagnosis of verified geometry and 3D support across two models."""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import struct
from collections import defaultdict
from pathlib import Path

from scripts.analyze_colmap_view_graph import _image_pair


def _read_images(path: Path) -> dict[str, dict[str, object]]:
    """Return registered COLMAP images and their point2D-to-point3D associations."""
    images: dict[str, dict[str, object]] = {}
    with path.open("rb") as source:
        (count,) = struct.unpack("<Q", source.read(8))
        for _ in range(count):
            image_id, *pose_and_camera = struct.unpack("<I7dI", source.read(64))
            name = bytearray()
            while (byte := source.read(1)) != b"\0":
                if not byte:
                    raise ValueError(f"truncated image name in {path}")
                name.extend(byte)
            (point_count,) = struct.unpack("<Q", source.read(8))
            point3d_ids = [
                struct.unpack("<ddq", source.read(24))[2] for _ in range(point_count)
            ]
            image_name = Path(name.decode("utf-8")).name
            if image_name in images:
                raise ValueError(f"duplicate image name in {path}: {image_name}")
            images[image_name] = {
                "image_id": image_id,
                "camera_id": pose_and_camera[-1],
                "point3d_ids": point3d_ids,
            }
    return images


def _stat(values: list[int]) -> dict[str, float | int | None]:
    if not values:
        return {"minimum": None, "median": None, "maximum": None}
    return {
        "minimum": min(values),
        "median": statistics.median(values),
        "maximum": max(values),
    }


def _timestamp_map(selection: Path) -> dict[str, float]:
    manifest = json.loads(selection.read_text(encoding="utf-8"))
    return {
        Path(frame["frame"]).name: frame["timestamp_seconds"]
        for frame in manifest["frames"]
        if frame["decision"] == "keep"
    }


def _registered_unregistered_support(
    first: str,
    second: str,
    matches: list[tuple[int, int]],
    labels: dict[str, str],
    models: list[dict[str, dict[str, object]]],
) -> dict[str, object] | None:
    """Measure one model's existing tracks against an unregistered endpoint."""
    if {labels[first], labels[second]} not in (
        {"early", "unregistered"},
        {"later", "unregistered"},
    ):
        return None
    model_index = 0 if labels[first] == "early" or labels[second] == "early" else 1
    registered_name, registered_index = (
        (first, 0) if labels[first] != "unregistered" else (second, 1)
    )
    point3d_ids = models[model_index][registered_name]["point3d_ids"]
    supported = {
        match[registered_index]
        for match in matches
        if point3d_ids[match[registered_index]] >= 0
    }
    points = {point3d_ids[index] for index in supported}
    return {
        "registered_model_side": labels[registered_name],
        "registered_image": registered_name,
        "matched_keypoints_with_points3d_on_registered_side": len(supported),
        "unique_registered_points3d": len(points),
    }


def analyze(
    database: Path, selection: Path, model_one: Path, model_two: Path
) -> dict[str, object]:
    """Analyze cross-model verified pairs without writing to any input artifact."""
    timestamps = _timestamp_map(selection)
    unordered_models = [
        _read_images(model_one / "images.bin"),
        _read_images(model_two / "images.bin"),
    ]
    first_names, second_names = (set(model) for model in unordered_models)
    if first_names & second_names:
        raise ValueError(
            "models overlap; this diagnostic requires a disjoint partition"
        )
    if not (first_names | second_names) <= set(timestamps):
        raise ValueError("model images are outside the canonical keep set")
    first_start, first_end = (
        min(timestamps[name] for name in first_names),
        max(timestamps[name] for name in first_names),
    )
    second_start, second_end = (
        min(timestamps[name] for name in second_names),
        max(timestamps[name] for name in second_names),
    )
    if first_end < second_start:
        model_images = unordered_models
    elif second_end < first_start:
        model_images = list(reversed(unordered_models))
    else:
        raise ValueError(
            "models are not chronologically disjoint; cannot identify an early/later partition"
        )
    early_names, later_names = (set(model) for model in model_images)
    labels = {name: "early" for name in early_names}
    labels.update({name: "later" for name in later_names})
    for name in timestamps:
        labels.setdefault(name, "unregistered")

    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        db_images = dict(connection.execute("SELECT image_id, name FROM images"))
        id_to_name = {image_id: Path(name).name for image_id, name in db_images.items()}
        if set(id_to_name.values()) != set(timestamps):
            raise ValueError(
                "database images do not exactly match canonical keep frames"
            )
        rows = connection.execute(
            "SELECT pair_id, rows, cols, config, data FROM two_view_geometries WHERE rows > 0"
        ).fetchall()

    relation_counts: dict[str, int] = defaultdict(int)
    cross_edges = []
    unregistered_incident_edges = []
    for pair_id, inliers, columns, config, blob in rows:
        first_id, second_id = _image_pair(pair_id)
        first, second = id_to_name[first_id], id_to_name[second_id]
        relation = "-".join(sorted((labels[first], labels[second])))
        relation_counts[relation] += 1
        matches_list: list[tuple[int, int]] | None = None
        if "unregistered" in (labels[first], labels[second]) or {
            labels[first],
            labels[second],
        } == {"early", "later"}:
            if columns != 2 or blob is None or len(blob) != inliers * columns * 4:
                raise ValueError(
                    f"unexpected correspondence storage for pair {pair_id}"
                )
            matches_list = list(struct.iter_unpack("<II", blob))
        if "unregistered" in (labels[first], labels[second]):
            edge = {
                "relation": relation,
                "image_a": first,
                "timestamp_a_seconds": timestamps[first],
                "image_b": second,
                "timestamp_b_seconds": timestamps[second],
                "verified_inliers": inliers,
                "configuration": config,
            }
            support = _registered_unregistered_support(
                first, second, matches_list or [], labels, model_images
            )
            if support is not None:
                edge["registered_side_3d_support"] = support
            unregistered_incident_edges.append(edge)
        if {labels[first], labels[second]} != {"early", "later"}:
            continue
        matches = matches_list or []
        early_name, later_name = (
            (first, second) if labels[first] == "early" else (second, first)
        )
        early_index, later_index = (0, 1) if labels[first] == "early" else (1, 0)
        early_ids = model_images[0][early_name]["point3d_ids"]
        later_ids = model_images[1][later_name]["point3d_ids"]
        early_supported: set[int] = set()
        later_supported: set[int] = set()
        both = 0
        for match in matches:
            early_keypoint, later_keypoint = match[early_index], match[later_index]
            early_point = early_ids[early_keypoint]
            later_point = later_ids[later_keypoint]
            has_early, has_later = early_point >= 0, later_point >= 0
            if has_early:
                early_supported.add(early_point)
            if has_later:
                later_supported.add(later_point)
            if has_early and has_later:
                both += 1
        cross_edges.append(
            {
                "early_image": early_name,
                "early_timestamp_seconds": timestamps[early_name],
                "later_image": later_name,
                "later_timestamp_seconds": timestamps[later_name],
                "temporal_span_seconds": abs(
                    timestamps[early_name] - timestamps[later_name]
                ),
                "verified_inliers": inliers,
                "configuration": config,
                "early_matched_keypoints_with_points3d": len(early_supported),
                "later_matched_keypoints_with_points3d": len(later_supported),
                "matched_correspondences_with_points3d_on_both_sides": both,
                "unique_early_points3d": len(early_supported),
                "unique_later_points3d": len(later_supported),
            }
        )
    cross_edges.sort(
        key=lambda edge: (
            -edge["verified_inliers"],
            edge["early_image"],
            edge["later_image"],
        )
    )
    unregistered_incident_edges.sort(
        key=lambda edge: (
            edge["relation"],
            edge["timestamp_a_seconds"],
            edge["timestamp_b_seconds"],
        )
    )
    unregistered = sorted(
        name for name, label in labels.items() if label == "unregistered"
    )
    return {
        "models": {
            "early": sorted(early_names),
            "later": sorted(later_names),
            "unregistered": [
                {"name": name, "timestamp_seconds": timestamps[name]}
                for name in unregistered
            ],
        },
        "verified_edge_relation_counts": dict(sorted(relation_counts.items())),
        "cross_partition_edges": cross_edges,
        "verified_edges_incident_to_unregistered_images": unregistered_incident_edges,
        "cross_partition_inlier_statistics": _stat(
            [edge["verified_inliers"] for edge in cross_edges]
        ),
        "cross_partition_temporal_span_statistics_seconds": _stat(
            [edge["temporal_span_seconds"] for edge in cross_edges]
        ),
        "cross_model_3d_correspondence_limitation": (
            "Point3D IDs and coordinate frames are independent per sparse model; a cross-model "
            "Point3D identity cannot be inferred from a two-view match. Reported support counts are "
            "per-model point2D-to-Point3D associations for the verified correspondences."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--models", required=True, nargs=2, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    try:
        result = analyze(args.database, args.selection, args.models[0], args.models[1])
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, sqlite3.Error, struct.error) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
