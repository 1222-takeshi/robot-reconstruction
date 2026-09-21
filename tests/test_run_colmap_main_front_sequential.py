from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from scripts.analyze_colmap_view_graph import MAX_IMAGE_ID
from scripts.run_colmap_main_front_sequential import (
    _tree_hashes,
    copy_features_and_clear_matches,
    temporal_continuity,
)


def _pair(first: int, second: int) -> int:
    return MAX_IMAGE_ID * first + second


def _database(path: Path) -> None:
    with sqlite3.connect(path) as connection:
        connection.executescript(
            """
            CREATE TABLE cameras(camera_id INTEGER PRIMARY KEY);
            CREATE TABLE images(image_id INTEGER PRIMARY KEY, name TEXT);
            CREATE TABLE keypoints(image_id INTEGER PRIMARY KEY);
            CREATE TABLE descriptors(image_id INTEGER PRIMARY KEY);
            CREATE TABLE matches(pair_id INTEGER PRIMARY KEY);
            CREATE TABLE two_view_geometries(pair_id INTEGER PRIMARY KEY, rows INTEGER, config INTEGER);
            """
        )
        connection.executemany("INSERT INTO cameras VALUES(?)", [(1,)])
        connection.executemany(
            "INSERT INTO images VALUES(?, ?)",
            [(1, "frame_000001.jpg"), (2, "frame_000002.jpg"), (3, "frame_000004.jpg")],
        )
        connection.executemany("INSERT INTO keypoints VALUES(?)", [(1,), (2,), (3,)])
        connection.executemany("INSERT INTO descriptors VALUES(?)", [(1,), (2,), (3,)])
        connection.executemany("INSERT INTO matches VALUES(?)", [(_pair(1, 2),), (_pair(2, 3),)])
        connection.executemany(
            "INSERT INTO two_view_geometries VALUES(?, ?, ?)",
            [(_pair(1, 2), 20, 3), (_pair(2, 3), 0, 1), (_pair(1, 3), 15, 6)],
        )


def _selection(path: Path) -> None:
    path.write_text(json.dumps({"frames": [
        {"frame": "frames/frame_000001.jpg", "timestamp_seconds": 1.0, "decision": "keep"},
        {"frame": "frames/frame_000002.jpg", "timestamp_seconds": 2.0, "decision": "keep"},
        {"frame": "frames/frame_000004.jpg", "timestamp_seconds": 4.0, "decision": "keep"},
    ]}))


def test_temporal_continuity_uses_verified_geometries_and_keeps_frame_distance(tmp_path: Path) -> None:
    database, selection = tmp_path / "source.db", tmp_path / "selection.json"
    _database(database)
    _selection(selection)
    result = temporal_continuity(database, selection)
    assert result["summary"]["1"] == {
        "pair_count": 2, "verified_pair_count": 1, "minimum": 20, "median": 20,
        "mean": 20, "maximum": 20, "zero_or_unverified_gaps": 1,
    }
    assert result["offsets"]["1"][1]["frame_distance"] == 2
    assert result["offsets"]["2"][0]["geometric_configuration"] == 6
    assert result["absent_consecutive_with_verified_longer_range"] == []
    assert result["offsets"]["1"][1]["geometric_configuration"] is None


def test_copy_preserves_features_and_clears_only_match_tables(tmp_path: Path) -> None:
    source, destination = tmp_path / "source.db", tmp_path / "copy.db"
    _database(source)
    counts = copy_features_and_clear_matches(source, destination)
    assert counts["before_reset"] == {"cameras": 1, "images": 3, "keypoints": 3, "descriptors": 3, "matches": 2, "two_view_geometries": 3}
    assert counts["after_reset"] == {"cameras": 1, "images": 3, "keypoints": 3, "descriptors": 3, "matches": 0, "two_view_geometries": 0}
    assert set(counts["feature_fingerprints"]) == {"cameras", "images", "keypoints", "descriptors"}


def test_tree_hashes_distinguishes_a_symlink_target_from_its_contents(tmp_path: Path) -> None:
    (tmp_path / "first").write_text("same")
    (tmp_path / "second").write_text("same")
    link = tmp_path / "selected"
    link.symlink_to("first")
    first = _tree_hashes(tmp_path)["selected"]
    link.unlink()
    link.symlink_to("second")
    assert _tree_hashes(tmp_path)["selected"] != first
