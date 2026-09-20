#!/usr/bin/env python3
"""Analyze COLMAP geometrically verified two-view connectivity without mutating a DB."""

from __future__ import annotations

import argparse
import json
import sqlite3
import statistics
import struct
from collections import deque
from itertools import combinations
from pathlib import Path

MAX_IMAGE_ID = 2**31 - 1


def _image_pair(pair_id: int) -> tuple[int, int]:
    image_id2 = pair_id % MAX_IMAGE_ID
    return (pair_id - image_id2) // MAX_IMAGE_ID, image_id2


def _read_model_images(path: Path) -> set[str]:
    """Read image basenames from COLMAP's binary images.bin format."""
    names = set()
    with path.open("rb") as source:
        (count,) = struct.unpack("<Q", source.read(8))
        for _ in range(count):
            source.read(4 + 7 * 8 + 4)
            name = bytearray()
            while (byte := source.read(1)) != b"\0":
                if not byte:
                    raise ValueError(f"truncated image name in {path}")
                name.extend(byte)
            (points,) = struct.unpack("<Q", source.read(8))
            source.seek(points * 24, 1)
            names.add(Path(name.decode("utf-8")).name)
    return names


def _components(nodes: set[str], adjacency: dict[str, set[str]]) -> list[list[str]]:
    result = []
    unseen = set(nodes)
    while unseen:
        seed = min(unseen)
        component = []
        queue = deque([seed])
        unseen.remove(seed)
        while queue:
            node = queue.popleft()
            component.append(node)
            for neighbor in adjacency[node]:
                if neighbor in unseen:
                    unseen.remove(neighbor)
                    queue.append(neighbor)
        result.append(sorted(component))
    return sorted(result, key=lambda item: (-len(item), item))


def analyze(database: Path, selection: Path, models: list[Path]) -> dict[str, object]:
    manifest = json.loads(selection.read_text(encoding="utf-8"))
    timestamps = {
        Path(frame["frame"]).name: frame["timestamp_seconds"]
        for frame in manifest["frames"]
        if frame["decision"] == "keep"
    }
    with sqlite3.connect(f"file:{database}?mode=ro", uri=True) as connection:
        image_rows = connection.execute("SELECT image_id, name FROM images").fetchall()
        id_to_name = {image_id: Path(name).name for image_id, name in image_rows}
        if set(id_to_name.values()) != set(timestamps):
            raise ValueError(
                "database images do not exactly match manifest keep frames"
            )
        edge_rows = connection.execute(
            "SELECT pair_id, rows FROM two_view_geometries WHERE rows > 0"
        ).fetchall()
    adjacency = {name: set() for name in timestamps}
    edges = []
    for pair_id, inliers in edge_rows:
        first, second = _image_pair(pair_id)
        if first not in id_to_name or second not in id_to_name:
            raise ValueError("two-view geometry references an unknown image")
        first_name, second_name = id_to_name[first], id_to_name[second]
        adjacency[first_name].add(second_name)
        adjacency[second_name].add(first_name)
        edges.append((first_name, second_name, inliers))
    memberships = {
        str(index): _read_model_images(model / "images.bin")
        for index, model in enumerate(models)
    }
    if not set().union(*memberships.values()).issubset(timestamps):
        raise ValueError("model images are outside the manifest keep set")
    components = _components(set(timestamps), adjacency)
    inliers = [edge[2] for edge in edges]
    registered_union = set().union(*memberships.values())
    pairwise_overlaps = []
    for first, second in combinations(memberships, 2):
        first_images = memberships[first]
        second_images = memberships[second]
        pairwise_overlaps.append(
            {
                "models": [int(first), int(second)],
                "common_image_names": sorted(first_images & second_images),
                "unique_first_image_names": sorted(first_images - second_images),
                "unique_second_image_names": sorted(second_images - first_images),
            }
        )
    cross_model = []
    for first, second in combinations(memberships, 2):
        shared = memberships[first] & memberships[second]
        candidates = [
            edge
            for edge in edges
            if (
                (edge[0] in memberships[first] and edge[1] in memberships[second])
                or (edge[1] in memberships[first] and edge[0] in memberships[second])
            )
            and not (edge[0] in shared and edge[1] in shared)
        ]
        shared_internal = [
            edge for edge in edges if edge[0] in shared and edge[1] in shared
        ]
        first_unique = memberships[first] - shared
        second_unique = memberships[second] - shared
        direct_unique = [
            edge
            for edge in edges
            if (edge[0] in first_unique and edge[1] in second_unique)
            or (edge[1] in first_unique and edge[0] in second_unique)
        ]
        cross_model.append(
            {
                "models": [int(first), int(second)],
                "edge_count": len(candidates),
                "shared_image_count": len(shared),
                "shared_internal_edge_count": len(shared_internal),
                "unique_to_unique_edge_count": len(direct_unique),
                "strongest_edges": [
                    {"images": [left, right], "inliers": count}
                    for left, right, count in sorted(
                        candidates, key=lambda edge: (-edge[2], edge[0], edge[1])
                    )[:10]
                ],
                "strongest_unique_to_unique_edges": [
                    {"images": [left, right], "inliers": count}
                    for left, right, count in sorted(
                        direct_unique, key=lambda edge: (-edge[2], edge[0], edge[1])
                    )[:10]
                ],
            }
        )
    return {
        "node_count": len(timestamps),
        "edge_count": len(edges),
        "components": [
            {
                "image_count": len(component),
                "temporal_range_seconds": [
                    min(timestamps[name] for name in component),
                    max(timestamps[name] for name in component),
                ],
                "image_names": component,
            }
            for component in components
        ],
        "isolated_images": sorted(
            name for name, neighbors in adjacency.items() if not neighbors
        ),
        "inlier_statistics": (
            {
                "minimum": min(inliers),
                "maximum": max(inliers),
                "mean": statistics.mean(inliers),
                "median": statistics.median(inliers),
            }
            if inliers
            else {"minimum": None, "maximum": None, "mean": None, "median": None}
        ),
        "model_image_counts": {key: len(value) for key, value in memberships.items()},
        "pairwise_model_overlaps": pairwise_overlaps,
        "registered_image_names": sorted(registered_union),
        "unregistered_images": [
            {"name": name, "timestamp_seconds": timestamps[name]}
            for name in sorted(set(timestamps) - registered_union)
        ],
        "cross_model_edges": cross_model,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, type=Path)
    parser.add_argument("--selection", required=True, type=Path)
    parser.add_argument("--models", required=True, nargs=3, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error(f"output already exists: {args.output}")
    try:
        result = analyze(args.database, args.selection, args.models)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    except (OSError, ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
