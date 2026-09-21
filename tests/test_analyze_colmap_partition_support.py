from __future__ import annotations

import json
import sqlite3
import struct
from pathlib import Path

from scripts.analyze_colmap_partition_support import analyze
from scripts.analyze_colmap_view_graph import MAX_IMAGE_ID


def _pair(first: int, second: int) -> int:
    return MAX_IMAGE_ID * first + second


def _model(path: Path, image_name: str, point_ids: list[int]) -> None:
    path.mkdir()
    with (path / "images.bin").open("wb") as output:
        output.write(struct.pack("<Q", 1))
        output.write(struct.pack("<I7dI", 1, *(0.0,) * 7, 1))
        output.write(image_name.encode() + b"\0")
        output.write(struct.pack("<Q", len(point_ids)))
        for point_id in point_ids:
            output.write(struct.pack("<ddq", 0.0, 0.0, point_id))


def test_analyze_reports_no_direct_edge_and_registered_side_track_support(
    tmp_path: Path,
) -> None:
    selection = tmp_path / "selection.json"
    names = ["early.jpg", "middle.jpg", "later.jpg"]
    selection.write_text(
        json.dumps(
            {
                "frames": [
                    {
                        "frame": f"frames/{name}",
                        "timestamp_seconds": index,
                        "decision": "keep",
                    }
                    for index, name in enumerate(names)
                ]
            }
        )
    )
    database = tmp_path / "database.db"
    with sqlite3.connect(database) as connection:
        connection.execute(
            "CREATE TABLE images(image_id INTEGER PRIMARY KEY, name TEXT)"
        )
        connection.execute(
            "CREATE TABLE two_view_geometries(pair_id INTEGER PRIMARY KEY, rows INTEGER, cols INTEGER, config INTEGER, data BLOB)"
        )
        connection.executemany(
            "INSERT INTO images VALUES(?, ?)", enumerate(names, start=1)
        )
        connection.executemany(
            "INSERT INTO two_view_geometries VALUES(?, ?, ?, ?, ?)",
            [
                (_pair(1, 2), 2, 2, 3, struct.pack("<4I", 0, 0, 1, 1)),
                (_pair(2, 3), 1, 2, 3, struct.pack("<2I", 0, 0)),
            ],
        )
    early, later = tmp_path / "early", tmp_path / "later"
    _model(early, "early.jpg", [7, -1])
    _model(later, "later.jpg", [9])

    result = analyze(database, selection, early, later)

    assert result["cross_partition_edges"] == []
    assert result["verified_edge_relation_counts"] == {
        "early-unregistered": 1,
        "later-unregistered": 1,
    }
    first, second = result["verified_edges_incident_to_unregistered_images"]
    assert first["registered_side_3d_support"] == {
        "registered_model_side": "early",
        "registered_image": "early.jpg",
        "matched_keypoints_with_points3d_on_registered_side": 1,
        "unique_registered_points3d": 1,
    }
    assert second["registered_side_3d_support"]["registered_model_side"] == "later"

    reversed_result = analyze(database, selection, later, early)
    assert reversed_result["models"] == result["models"]
    assert (
        reversed_result["verified_edge_relation_counts"]
        == result["verified_edge_relation_counts"]
    )
