"""Behavior tests for the read-only frame70–79 diagnostic."""

from __future__ import annotations

import math
import sqlite3
import struct
from pathlib import Path

import numpy as np
import pytest

from scripts.diagnose_colmap_r116_local_pose import (
    fit_essential_undistorted,
    mapper_events,
    pose_eligibility,
    pose_from_essential,
    read_pair,
    relative_pose,
    rotation_angle,
    sampson_px,
    shared_track_connectivity,
    skew,
    track_spans,
    undistort_normalized,
    vector_angle,
)
from scripts.validate_colmap_r116_geometry import (
    camera_center,
    chronological,
    protected_raw_roots,
    rotation,
    safe_sqlite_connect,
)


def test_colmap_qvec_world_to_camera_center_and_relative_pose():
    half = math.sqrt(0.5)
    first = (1, 0, 0, 0, 0, 0, 0)
    second = (half, 0, 0, half, 1, 2, 3)
    expected_rotation = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    assert np.allclose(rotation(second[:4]), expected_rotation, atol=1e-14)
    assert np.allclose(camera_center(second), [-2, 1, -3], atol=1e-14)
    r21, t21 = relative_pose(first, second)
    assert np.allclose(r21, expected_rotation, atol=1e-14)
    assert np.allclose(t21, [1, 2, 3], atol=1e-14)
    assert rotation_angle(r21) == pytest.approx(90)


def test_relative_translation_direction_not_scale():
    assert vector_angle(np.array([1, 0, 0]), np.array([9, 0, 0])) == pytest.approx(0)
    assert vector_angle(np.array([1, 0, 0]), np.array([0, 1, 0])) == pytest.approx(90)
    with pytest.raises(ValueError, match="undefined"):
        vector_angle(np.zeros(3), np.ones(3))


@pytest.mark.parametrize(
    ("config", "stored", "expected"),
    [
        (2, True, "stored_metric_relative_pose"),
        (3, False, "intrinsics_conditioned_8point_E_from_verified_matches"),
        (4, False, "planar_ambiguous_baseline"),
        (5, False, "ambiguous_or_nontranslation"),
        (6, False, "ambiguous_or_nontranslation"),
        (8, False, "ambiguous_or_nontranslation"),
        (9, True, "stored_metric_relative_pose"),
    ],
)
def test_config_dependent_pose_eligibility(config, stored, expected):
    assert pose_eligibility(config, stored) == expected


def test_uncalibrated_pairwise_pose_provenance_is_not_stored_f():
    label = pose_eligibility(3, False)
    assert label == "intrinsics_conditioned_8point_E_from_verified_matches"
    assert "from_F" not in label


def test_normalized_sampson_and_simple_radial_inverse():
    params = (1000.0, 1080.0, 1920.0, 0.02)
    ideal = np.array([[0.1, 0.2], [-0.2, 0.1], [0.15, -0.1]])
    distorted = ideal * (1 + params[3] * np.sum(ideal**2, axis=1, keepdims=True))
    pixels = distorted * params[0] + params[1:3]
    assert np.allclose(undistort_normalized(pixels, params), ideal, atol=1e-12)
    x2 = ideal.copy()
    x2[:, 0] -= 0.1
    essential = skew(np.array([1, 0, 0]))  # horizontal baseline: equal y
    assert np.max(sampson_px(ideal, x2, essential, params[0])) < 1e-10
    x2[0, 1] += 0.01
    assert sampson_px(ideal, x2, essential, params[0])[0] > 1


def test_cheirality_selects_pairwise_pose():
    r = np.eye(3)
    t = np.array([-1.0, 0, 0])
    xyz = np.array([[0, 0, 5], [1, 0.2, 6], [-1, -0.3, 4], [0.4, 0.5, 8]])
    x1 = xyz[:, :2] / xyz[:, 2:]
    xyz2 = xyz + t
    x2 = xyz2[:, :2] / xyz2[:, 2:]
    result = pose_from_essential(skew(t) @ r, x1, x2)
    assert rotation_angle(result["rotation"] @ r.T) == pytest.approx(0, abs=1e-5)
    assert vector_angle(result["translation_direction"], t) == pytest.approx(
        0, abs=1e-5
    )
    assert result["cheirality_positive"] == 4


def test_essential_fit_after_radial_undistortion_recovers_synthetic_pose():
    params = (1200.0, 1080.0, 1920.0, 0.04)
    angle = np.deg2rad(7)
    r = np.array(
        [
            [np.cos(angle), 0, np.sin(angle)],
            [0, 1, 0],
            [-np.sin(angle), 0, np.cos(angle)],
        ]
    )
    t = np.array([-0.6, 0.08, 0.03])
    xyz = np.array(
        [
            [x, y, 4 + 0.2 * index]
            for index, (x, y) in enumerate(
                [
                    (-1, -1),
                    (-0.5, 0.2),
                    (0.4, -0.3),
                    (1, 1),
                    (-0.8, 0.7),
                    (0.9, -0.7),
                    (0.2, 0.9),
                    (-0.2, -0.8),
                    (0.7, 0.3),
                    (-0.9, -0.2),
                    (0.1, -0.6),
                    (0.6, 0.8),
                ]
            )
        ]
    )
    second = (r @ xyz.T).T + t
    x1 = xyz[:, :2] / xyz[:, 2:]
    x2 = second[:, :2] / second[:, 2:]

    def pixels(normalized):
        radial = 1 + params[3] * np.sum(normalized**2, axis=1, keepdims=True)
        return normalized * radial * params[0] + params[1:3]

    restored_1 = undistort_normalized(pixels(x1), params)
    restored_2 = undistort_normalized(pixels(x2), params)
    estimate = fit_essential_undistorted(restored_1, restored_2)
    candidate = pose_from_essential(estimate, restored_1, restored_2)
    assert rotation_angle(candidate["rotation"] @ r.T) < 0.01
    assert vector_angle(candidate["translation_direction"], t) < 0.1
    exactly_eight = fit_essential_undistorted(restored_1[:8], restored_2[:8])
    candidate_eight = pose_from_essential(exactly_eight, restored_1[:8], restored_2[:8])
    assert rotation_angle(candidate_eight["rotation"] @ r.T) < 0.01


def test_timestamp_sorting_is_not_image_id_or_lexical_order():
    names = {"frame_000070_a.jpg", "frame_000071_b.jpg", "frame_000075_c.jpg"}
    times = {
        "frame_000070_a.jpg": 12,
        "frame_000071_b.jpg": 10,
        "frame_000075_c.jpg": 11,
    }
    assert chronological(names, times) == [
        "frame_000071_b.jpg",
        "frame_000075_c.jpg",
        "frame_000070_a.jpg",
    ]


def test_track_spans_and_shared_connectivity():
    images = {
        1: {
            "name": "frame_000068_t000001.jpg",
            "pose": (1, 0, 0, 0, 0, 0, 0),
            "observations": [(1080, 1920, 10), (1080, 1920, 20)],
        },
        2: {
            "name": "frame_000075_t000002.jpg",
            "pose": (1, 0, 0, 0, -1, 0, 0),
            "observations": [(1070, 1920, 10), (1070, 1920, 30)],
        },
        3: {
            "name": "frame_000079_t000003.jpg",
            "pose": (1, 0, 0, 0, -2, 0, 0),
            "observations": [(1060, 1920, 10)],
        },
    }
    points = {
        10: {"xyz": (0, 0, 10), "track": [(1, 0), (2, 0), (3, 0)]},
        20: {"xyz": (0, 0, 10), "track": [(1, 1)]},
        30: {"xyz": (0, 0, 10), "track": [(2, 1)]},
    }
    centers = {
        image_id: camera_center(image["pose"]) for image_id, image in images.items()
    }
    spans = track_spans(points, images, centers, (100, 1080, 1920, 0))
    assert spans["counts"]["pre+collapse+post"] == 1
    assert spans["counts"]["pre"] == 1
    assert spans["counts"]["collapse"] == 1
    assert spans["counts"]["collapse+post"] == 0
    matrix = shared_track_connectivity(
        {68: {10, 20}, 75: {10, 30}, 79: {10}}, (68, 75, 79)
    )
    assert matrix.tolist() == [[2, 1, 1], [1, 2, 1], [1, 1, 1]]


def test_raw_capture_guard_remains_active_for_direct_and_symlink(tmp_path):
    raw_b = protected_raw_roots()[1]
    with pytest.raises(ValueError, match="protected raw evidence"):
        safe_sqlite_connect(raw_b / "database.db")
    link = tmp_path / "raw-link"
    link.symlink_to(raw_b, target_is_directory=True)
    with pytest.raises(ValueError, match="protected raw evidence"):
        safe_sqlite_connect(Path(link / "database.db"))


def test_mapper_log_attempt_and_success_are_not_conflated(tmp_path):
    log = tmp_path / "mapper.log"
    log.write_text(
        "Registering image #68 (num_reg_frames=4)\n"
        "=> Image sees 20 / 100 points\n"
        "=> Could not register, trying another image.\n"
        "Registering image #69 (num_reg_frames=4)\n"
        "=> Image sees 40 / 100 points\n"
        "Retriangulation and Global bundle adjustment\n"
        "Registering image #68 (num_reg_frames=5)\n"
        "=> Image sees 80 / 100 points\n"
    )
    result = mapper_events(log, {number: number for number in range(68, 82)})
    assert result[68]["first_attempt_line"] == 1
    assert result[68]["failure_lines"] == [3]
    assert result[68]["success_line"] == 7
    assert result[68]["attempts_logged"] == 2
    assert result[69]["success_line"] == 4


def test_stored_pair_pose_is_inverted_with_reversed_db_image_order(tmp_path):
    database = tmp_path / "pair.db"
    with sqlite3.connect(database) as connection:
        connection.executescript(
            "CREATE TABLE matches(pair_id INTEGER, rows INTEGER);"
            "CREATE TABLE two_view_geometries("
            "pair_id INTEGER, rows INTEGER, cols INTEGER, data BLOB, "
            "config INTEGER, F BLOB, E BLOB, H BLOB, qvec BLOB, tvec BLOB);"
            "CREATE TABLE keypoints(image_id INTEGER, rows INTEGER, cols INTEGER, data BLOB);"
        )
        pair = 1 * 2147483647 + 2
        connection.execute("INSERT INTO matches VALUES (?, ?)", (pair, 1))
        connection.execute(
            "INSERT INTO two_view_geometries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                pair,
                1,
                2,
                struct.pack("<II", 0, 0),
                2,
                None,
                None,
                None,
                struct.pack("<4d", 1, 0, 0, 0),
                struct.pack("<3d", 1, 0, 0),
            ),
        )
        connection.executemany(
            "INSERT INTO keypoints VALUES (?, ?, ?, ?)",
            [
                (1, 1, 2, struct.pack("<2f", 1080, 1920)),
                (2, 1, 2, struct.pack("<2f", 1080, 1920)),
            ],
        )
        result = read_pair(
            connection,
            2,
            1,
            (1000, 1080, 1920, 0),
            (1, 0, 0, 0, 0, 0, 0),
            (1, 0, 0, 0, -1, 0, 0),
            10,
        )
    assert result["pairwise_pose_label"] == "stored COLMAP cam2_from_cam1"
    assert result["rotation_disagreement_deg"] == pytest.approx(0)
    assert result["translation_direction_disagreement_deg"] == pytest.approx(0)
