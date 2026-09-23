"""Behavior checks for read-only R116 geometry diagnostics."""

import json
import math
import sqlite3
import struct
import tempfile
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from scripts.analyze_colmap_view_graph import MAX_IMAGE_ID
from scripts.validate_colmap_r116_geometry import (
    align_sim3,
    assert_safe_sqlite_path,
    camera_center,
    chronological,
    copy_handoff_db_wal,
    cross_run,
    missing_support,
    protected_raw_roots,
    raw_file_hashes,
    read_model,
    reprojection_error,
    robust_flags,
    safe_compare_databases,
    safe_sqlite_connect,
    sha256,
    timestamps,
    track_summary,
    trajectory,
    triangulation_angle,
    validate_membership,
    validate_model,
    verify_sparse_hashes,
)


def test_timestamps_merge_canonical_and_supplementary_chronologically(tmp_path):
    selection = tmp_path / "selection.json"
    v4 = tmp_path / "v4.json"
    selection.write_text(
        json.dumps(
            {
                "frames": [
                    {
                        "frame": "frames/frame_000001.jpg",
                        "timestamp_seconds": 1.0,
                        "decision": "keep",
                    },
                    {
                        "frame": "frames/frame_000002.jpg",
                        "timestamp_seconds": 2.0,
                        "decision": "keep",
                    },
                ]
                + [
                    {
                        "frame": f"frames/frame_{index:06d}.jpg",
                        "timestamp_seconds": float(index),
                        "decision": "keep",
                    }
                    for index in range(3, 121)
                ]
            }
        )
    )
    v4.write_text(
        json.dumps(
            {
                "supplementary_frames": [
                    {
                        "filename": f"supp_{index}.jpg",
                        "timestamp_seconds": 1.1 + index / 10,
                    }
                    for index in range(5)
                ]
            }
        )
    )
    times, supplementary = timestamps(selection, v4)
    assert len(supplementary) == 5
    assert chronological(
        {"frame_000001.jpg", "supp_0.jpg", "frame_000002.jpg"}, times
    ) == ["frame_000001.jpg", "supp_0.jpg", "frame_000002.jpg"]


def test_reprojection_and_triangulation_known_geometry():
    camera = (100.0, 50.0, 40.0, 0.0)
    pose = (1.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)
    assert reprojection_error(camera, pose, (1, 0, 10), (60, 40)) == pytest.approx(0)
    assert reprojection_error(camera, pose, (1, 0, 10), (63, 44)) == pytest.approx(5)
    assert reprojection_error(
        (100, 50, 40, 2), pose, (1, 0, 10), (60.2, 40)
    ) == pytest.approx(0)
    centers = np.array([[0, 0, 0], [1, 0, 0]])
    assert triangulation_angle(centers, (0, 0, 1)) == pytest.approx(45)
    assert triangulation_angle(
        np.array([[0, 0, 0], [1, 0, 0], [-1, 0, 0]]), (0, 0, 1)
    ) == pytest.approx(90)


def valid_model():
    camera = {1: (2, 2160, 3840, (100.0, 1080.0, 1920.0, 0.0))}
    images = {
        1: {
            "name": "a",
            "camera_id": 1,
            "pose": (1, 0, 0, 0, 0, 0, 0),
            "observations": [(1080, 1920, 5)],
        },
        2: {
            "name": "b",
            "camera_id": 1,
            "pose": (1, 0, 0, 0, -1, 0, 0),
            "observations": [(1070, 1920, 5)],
        },
    }
    images.update(
        {
            index: {
                "name": str(index),
                "camera_id": 1,
                "pose": (1, 0, 0, 0, 0, 0, 0),
                "observations": [],
            }
            for index in range(3, 117)
        }
    )
    points = {
        5: {
            "xyz": (0, 0, 10),
            "rgb": (1, 2, 3),
            "error": 0.1,
            "track": [(1, 0), (2, 0)],
        }
    }
    return camera, images, points


def test_track_length_aggregation_and_nonfinite_detection():
    summary = track_summary(
        {
            index: {"track": list(range(length))}
            for index, length in enumerate((2, 3, 4, 6, 10))
        }
    )
    assert summary["counts"] == {"2": 1, "ge3": 4, "ge4": 3, "ge6": 2, "ge10": 1}
    assert summary["two_view_observations"] == 2
    assert summary["fractions"]["ge4"] == pytest.approx(0.6)
    camera, images, points = valid_model()
    validate_model(camera, images, points)
    points[5]["xyz"] = (math.nan, 0, 10)
    with pytest.raises(ValueError, match="nonfinite Point3D"):
        validate_model(camera, images, points)


def test_model_integrity_rejects_other_nonfinite_values_and_bad_track():
    for field, expected_message in (
        ("camera", "invalid camera parameters"),
        ("pose", "invalid image pose"),
        ("observation", "nonfinite image observation"),
        ("point_error", "nonfinite Point3D"),
        ("track", "track references missing image/observation"),
    ):
        cameras, images, points = deepcopy(valid_model())
        if field == "camera":
            cameras[1] = (2, 2160, 3840, (math.inf, 1080, 1920, 0))
        elif field == "pose":
            images[1]["pose"] = (1, 0, 0, 0, math.nan, 0, 0)
        elif field == "observation":
            images[1]["observations"][0] = (math.inf, 1920, 5)
        elif field == "point_error":
            points[5]["error"] = math.inf
        else:
            points[5]["track"].append((1, 99))
        with pytest.raises(ValueError, match=expected_message):
            validate_model(cameras, images, points)


def test_membership_and_missing_set_validation():
    missing = {
        f"frame_{index:06d}.jpg" for index in (31, 32, 33, 34, 118, 119, 120, 121, 122)
    }
    supplementary = {f"supp_{index}.jpg" for index in range(5)}
    expected = {
        f"frame_{index:06d}.jpg" for index in range(1, 123) if index not in (50, 51)
    } | supplementary
    validate_membership(expected - missing, expected, missing, supplementary)
    altered = (missing - {"frame_000031.jpg"}) | {"frame_000030.jpg"}
    with pytest.raises(ValueError, match="unregistered canonical set"):
        validate_membership(
            expected - altered,
            expected,
            altered,
            supplementary,
        )
    with pytest.raises(ValueError, match="R116 membership"):
        validate_membership(
            expected - missing - {"supp_0.jpg"}, expected, missing, supplementary
        )


def test_trajectory_metrics_and_robust_outlier_flagging():
    images = {
        index: {"name": f"frame_{index}.jpg", "pose": (1, 0, 0, 0, -float(index), 0, 0)}
        for index in range(1, 6)
    }
    times = {f"frame_{index}.jpg": float(index) for index in range(1, 6)}
    result = trajectory(images, times)
    assert camera_center(images[1]["pose"]).tolist() == [1, 0, 0]
    assert [step["displacement"] for step in result["steps"]] == pytest.approx(
        [1, 1, 1, 1]
    )
    assert [step["rotation_deg"] for step in result["steps"]] == pytest.approx(
        [0, 0, 0, 0]
    )
    assert robust_flags([1, 1, 1, 1, 20]) == [4]


def test_sim3_alignment_recovers_scale_rotation_translation():
    source = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    world_rotation = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    target = 2 * (world_rotation @ source.T).T + np.array([3, -4, 5])
    scale, aligned_rotation, translation, aligned = align_sim3(source, target)
    assert scale == pytest.approx(2)
    assert aligned_rotation == pytest.approx(world_rotation)
    assert translation == pytest.approx([3, -4, 5])
    assert aligned == pytest.approx(target)


def test_cross_run_rotation_uses_aligned_world_frame():
    centers = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], dtype=float)
    rotated_centers = np.array([[0, 0, 0], [0, -1, 0], [1, 0, 0], [0, 0, 1]])
    reference = {
        index: {"name": f"image{index}", "pose": (1, 0, 0, 0, *(-center))}
        for index, center in enumerate(centers)
    }
    q = (math.sqrt(0.5), 0, 0, math.sqrt(0.5))
    r = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    other = {
        index: {"name": f"image{index}", "pose": (*q, *(r @ -center))}
        for index, center in enumerate(rotated_centers)
    }
    result = cross_run(reference, other, 1)
    assert result["position_fraction_of_reference_extent"]["p100"] == pytest.approx(
        0, abs=1e-9
    )
    assert result["rotation_deg"]["p100"] == pytest.approx(0, abs=1e-5)
    assert result["relative_rotation_deg"]["p100"] == pytest.approx(0, abs=1e-5)


def test_model_reader_is_directory_independent(tmp_path):
    for directory in (tmp_path / "first", tmp_path / "second"):
        directory.mkdir()
        (directory / "cameras.bin").write_bytes(
            struct.pack("<QIIQQ4d", 1, 1, 2, 2160, 3840, 100, 1080, 1920, 0)
        )
        (directory / "images.bin").write_bytes(struct.pack("<Q", 0))
        (directory / "points3D.bin").write_bytes(struct.pack("<Q", 0))
    assert read_model(tmp_path / "first") == read_model(tmp_path / "second")


def test_model_reader_rejects_duplicate_camera_id(tmp_path):
    camera = struct.pack("<IIQQ4d", 1, 2, 2160, 3840, 100, 1080, 1920, 0)
    (tmp_path / "cameras.bin").write_bytes(struct.pack("<Q", 2) + camera + camera)
    with pytest.raises(ValueError, match="duplicate camera ID"):
        read_model(tmp_path)


def test_protected_raw_capture_paths_and_symlinks_are_rejected(tmp_path):
    raw_b = protected_raw_roots()[1]
    with pytest.raises(ValueError, match="protected raw evidence"):
        assert_safe_sqlite_path(raw_b / "database.db")
    with pytest.raises(ValueError, match="protected raw evidence"):
        safe_sqlite_connect(raw_b / "database.db")
    with pytest.raises(ValueError, match="protected raw evidence"):
        safe_sqlite_connect(raw_b / "database.db", ())
    with pytest.raises(ValueError, match="protected raw evidence"):
        assert_safe_sqlite_path(raw_b / "database.db", (tmp_path,))
    linked = tmp_path / "linked-raw"
    linked.symlink_to(raw_b, target_is_directory=True)
    with pytest.raises(ValueError, match="protected raw evidence"):
        assert_safe_sqlite_path(linked / "database.db")
    with pytest.raises(ValueError, match="protected raw evidence"):
        safe_compare_databases(linked / "database.db", tmp_path / "other.db")
    with pytest.raises(ValueError, match="protected raw evidence"):
        copy_handoff_db_wal(tmp_path, linked, {})


def test_sparse_hashes_must_match_historical_candidate(tmp_path):
    for name in ("cameras.bin", "images.bin", "points3D.bin", "frames.bin", "rigs.bin"):
        (tmp_path / name).write_bytes(b"same-but-not-the-historical-model")
    with pytest.raises(ValueError, match="#73 sparse binary hash differs"):
        verify_sparse_hashes(tmp_path)


def test_sqlite_queries_modify_only_disposable_working_copy(tmp_path):
    raw = tmp_path / "synthetic-raw"
    raw.mkdir()
    raw_database = raw / "database.db"
    connection = sqlite3.connect(raw_database)
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE evidence(value INTEGER)")
        connection.execute("INSERT INTO evidence VALUES (73)")
        connection.commit()
        assert (raw / "database.db-wal").exists()
        before = raw_file_hashes(raw)
        expected = {name: before[name] for name in ("database.db", "database.db-wal")}
        with tempfile.TemporaryDirectory(dir=tmp_path) as temporary:
            working = Path(temporary) / "copy"
            copied_database = copy_handoff_db_wal(raw, working, expected)
            with safe_sqlite_connect(copied_database, (raw,)) as read:
                assert read.execute("SELECT value FROM evidence").fetchone() == (73,)
            assert (working / "database.db-shm").exists()
            assert sha256(raw_database) == before["database.db"]
            assert raw_file_hashes(raw) == before
        assert raw_file_hashes(raw) == before
        assert raw_database.exists()
    finally:
        connection.close()


def support_fixture(tmp_path, second_config=2, missing_index=0):
    database = tmp_path / "support.db"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TABLE images(image_id INTEGER, name TEXT);"
            "CREATE TABLE keypoints(image_id INTEGER, rows INTEGER);"
            "CREATE TABLE matches(pair_id INTEGER, rows INTEGER, cols INTEGER, data BLOB);"
            "CREATE TABLE two_view_geometries(pair_id INTEGER, rows INTEGER, cols INTEGER, data BLOB, config INTEGER);"
        )
        connection.executemany(
            "INSERT INTO images VALUES (?, ?)",
            [(1, "registered_a"), (2, "missing"), (3, "registered_b")],
        )
        connection.executemany(
            "INSERT INTO keypoints VALUES (?, ?)", [(1, 2), (2, 2), (3, 1)]
        )
        first_pair = MAX_IMAGE_ID + 2
        second_pair = 2 * MAX_IMAGE_ID + 3
        first_blob = struct.pack("<IIII", 0, 0, 1, 1)
        second_blob = struct.pack("<II", missing_index, 0)
        connection.executemany(
            "INSERT INTO matches VALUES (?, ?, ?, ?)",
            [(first_pair, 2, 2, first_blob), (second_pair, 1, 2, second_blob)],
        )
        connection.executemany(
            "INSERT INTO two_view_geometries VALUES (?, ?, ?, ?, ?)",
            [
                (first_pair, 2, 2, first_blob, 2),
                (second_pair, 1, 2, second_blob, second_config),
            ],
        )
    registered = {
        1: {
            "name": "registered_a",
            "observations": [(0, 0, 101), (0, 0, 101)],
        },
        3: {"name": "registered_b", "observations": [(0, 0, 202)]},
    }
    return database, registered


def test_missing_support_filters_invalid_geometry_and_conflicts(tmp_path):
    database, images = support_fixture(tmp_path)
    result = missing_support(database, {"missing"}, images)["missing"]
    assert (result["raw_pairs"], result["raw_matches"]) == (2, 3)
    assert (result["verified_pairs"], result["verified_matches"]) == (2, 3)
    assert result["unique_existing_points"] == 2
    assert result["usable_2d3d"] == 1  # missing keypoint 0 has conflicting 3D IDs
    assert result["excluded_geometry_pairs"] == 0


def test_missing_support_rejects_invalid_config_and_index(tmp_path):
    database, images = support_fixture(tmp_path, second_config=0)
    result = missing_support(database, {"missing"}, images)["missing"]
    assert (result["verified_pairs"], result["verified_matches"]) == (1, 2)
    assert (result["excluded_geometry_pairs"], result["excluded_geometry_matches"]) == (
        1,
        1,
    )
    assert result["usable_2d3d"] == 2
    another = tmp_path / "out-of-range"
    another.mkdir()
    bad_database, bad_images = support_fixture(another, missing_index=2)
    with pytest.raises(ValueError, match="verified correspondence outside"):
        missing_support(bad_database, {"missing"}, bad_images)


@pytest.mark.parametrize("config", [5, 6])
def test_missing_support_keeps_nontranslation_matches_out_of_2d3d(tmp_path, config):
    database, images = support_fixture(tmp_path, second_config=config)
    result = missing_support(database, {"missing"}, images)["missing"]
    assert (result["verified_pairs"], result["verified_matches"]) == (2, 3)
    assert (
        result["nontranslation_geometry_pairs"],
        result["nontranslation_geometry_matches"],
    ) == (1, 1)
    assert result["unique_existing_points"] == 1
    assert result["usable_2d3d"] == 2


def test_missing_support_excludes_ambiguous_multiple_geometry(tmp_path):
    database, images = support_fixture(tmp_path, second_config=8)
    result = missing_support(database, {"missing"}, images)["missing"]
    assert (result["verified_pairs"], result["verified_matches"]) == (1, 2)
    assert (result["excluded_geometry_pairs"], result["excluded_geometry_matches"]) == (
        1,
        1,
    )
    assert result["usable_2d3d"] == 2


def test_missing_support_checks_registered_db_keypoint_bounds(tmp_path):
    database, images = support_fixture(tmp_path)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE keypoints SET rows = 1 WHERE image_id = 1")
    with pytest.raises(ValueError, match="verified correspondence outside"):
        missing_support(database, {"missing"}, images)
