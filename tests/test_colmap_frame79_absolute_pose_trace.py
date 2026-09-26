"""Behavior checks for the frame79 attempt trace and offline support analysis."""

import json

import numpy as np
import pytest

from scripts.analyze_colmap_frame79_absolute_pose_trace import (
    PROVENANCE,
    classify_correspondences,
    compare_attempt_support,
    inlier_correspondences,
    observation_counts_from_mapper_log,
    pose_residuals,
    reference_stage_for_attempt,
    support_regions,
)
from scripts.run_colmap_frame79_absolute_pose_trace import (
    TARGET_NAME,
    parse_attempts,
    registration_attempt_sequence,
    validate_observation_counts,
    validate_target,
)
from scripts.run_colmap_mapper_stage_trace import final_hash_gate
from scripts.validate_colmap_r116_geometry import assert_safe_sqlite_path


def attempt(reason="success"):
    correspondences = [
        {
            "point2d_idx": 5,
            "point3d_id": 11,
            "xy": [1080, 1920],
            "xyz": [0, 0, 2],
            "track_length": 2,
            "support_image_ids": [1, 2],
        },
        {
            "point2d_idx": 8,
            "point3d_id": 12,
            "xy": [1180, 1920],
            "xyz": [0.2, 0, 2],
            "track_length": 1,
            "support_image_ids": [2],
        },
    ]
    pose = {
        "pose": {"qvec_wxyz": [1, 0, 0, 0], "tvec": [0, 0, 0], "center": [0, 0, 0]},
        "camera_params": [1000, 1080, 1920, 0],
    }
    row = {
        "attempt_ordinal": 1,
        "image_id": 77,
        "filename": TARGET_NAME,
        "num_registered": 3,
        "registered_image_ids": [1, 2, 3],
        "num_visible_points3d": 2,
        "num_observations": 3,
        "num_points2d": 20,
        "exit_reason": reason,
        "correspondences": correspondences,
        "post_absolute_pose_estimation": {
            **pose,
            "num_inliers": 1,
            "inlier_mask": [1, 0],
        },
    }
    if reason == "success":
        row["post_absolute_pose_refinement"] = pose
    return row


def test_frame79_identity_rejects_wrong_frozen_database(tmp_path):
    import sqlite3

    database = tmp_path / "database.db"
    with sqlite3.connect(database) as connection:
        connection.execute("CREATE TABLE images (image_id INTEGER, name TEXT)")
        connection.execute("INSERT INTO images VALUES (77, ?)", ("frame_000078.jpg",))
    with pytest.raises(ValueError, match="not canonical frame79"):
        validate_target(database)
    with sqlite3.connect(database) as connection:
        connection.execute("UPDATE images SET name=?", (TARGET_NAME,))
    assert validate_target(database) == TARGET_NAME


def test_attempt_order_reason_and_exact_inlier_mapping(tmp_path):
    first = attempt("estimate_absolute_pose_failed")
    first.pop("post_absolute_pose_estimation")
    second = attempt()
    second["attempt_ordinal"] = 2
    path = tmp_path / "trace.jsonl"
    path.write_text("\n".join(json.dumps(a) for a in (first, second)) + "\n")
    parsed = parse_attempts(path, TARGET_NAME)
    assert [a["exit_reason"] for a in parsed] == [
        "estimate_absolute_pose_failed",
        "success",
    ]
    assert [
        (c["point2d_idx"], c["point3d_id"]) for c in inlier_correspondences(parsed[1])
    ] == [(5, 11)]
    second["post_absolute_pose_estimation"]["inlier_mask"] = [1]
    path.write_text("\n".join(json.dumps(a) for a in (first, second)) + "\n")
    with pytest.raises(ValueError, match="mask"):
        parse_attempts(path, TARGET_NAME)


def test_overlapping_support_regions_and_candidate_identity():
    names = {
        1: "frame_000070_t000036_500000.jpg",
        2: "frame_000076_t000039_500000.jpg",
        3: "frame_000080_t000041_500000.jpg",
        4: "frame_000020_t000011_500000.jpg",
    }
    assert support_regions([1, 2, 3, 4], names) == {
        "pre",
        "collapse",
        "post_nearby",
        "other",
    }
    rows = [
        {"point3d_id": 11, "support_image_ids": [1, 2]},
        {"point3d_id": 11, "support_image_ids": [2, 3]},
    ]
    summary = classify_correspondences(rows, names)
    assert summary["count"] == 2
    assert summary["unique_point3d_count"] == 1
    assert summary["category_counts_overlapping"]["collapse"] == 2
    assert summary["cross_region_counts"]["pre_and_collapse"] == 1


def test_runtime_camera_reprojection_and_refinement_difference():
    rows = attempt()["correspondences"]
    estimate = attempt()["post_absolute_pose_estimation"]
    residual = pose_residuals(rows, estimate)
    assert residual["p50"] == pytest.approx(0)
    refined = {**estimate, "pose": {"qvec_wxyz": [1, 0, 0, 0], "tvec": [0.1, 0, 0]}}
    assert pose_residuals(rows, refined)["p50"] == pytest.approx(50)


def test_fixed_provenance_hash_gate_and_raw_symlink_protection(tmp_path):
    assert PROVENANCE == "intrinsics_conditioned_8point_E_from_verified_matches"
    with pytest.raises((ValueError, FileNotFoundError)):
        final_hash_gate(tmp_path / "no-model")
    raw = tmp_path / "capture-B" / "raw"
    raw.mkdir(parents=True)
    database = raw / "database.db"
    database.touch()
    link = tmp_path / "linked.db"
    link.symlink_to(database)
    with pytest.raises(ValueError, match="protected"):
        assert_safe_sqlite_path(link, (raw,))


def test_reprojection_uses_runtime_radial_distortion():
    checkpoint = {
        "pose": {"qvec_wxyz": [1, 0, 0, 0], "tvec": [0, 0, 0]},
        "camera_params": [1000, 1080, 1920, 0.1],
    }
    x = 0.2
    expected = 1080 + 1000 * x * (1 + 0.1 * x * x)
    row = [{"xyz": [x, 0, 1], "xy": [expected, 1920]}]
    assert np.isclose(pose_residuals(row, checkpoint)["p50"], 0)


def test_colmap_observation_count_is_not_total_keypoint_count(tmp_path):
    log = tmp_path / "mapper.log"
    log.write_text(
        "Registering image #77 (num_reg_frames=76)\n"
        "=> Image sees 42 / 538 points\n"
        "Registering image #77 (num_reg_frames=106)\n"
        "=> Image sees 182 / 538 points\n"
    )
    rows = [attempt("estimate_absolute_pose_failed"), attempt()]
    rows[0]["num_registered"] = 76
    rows[0]["num_visible_points3d"] = 42
    rows[1]["num_registered"] = 106
    rows[1]["num_visible_points3d"] = 182
    assert observation_counts_from_mapper_log(log, rows) == [538, 538]
    assert rows[0]["num_observations"] == 3
    assert rows[0]["num_points2d"] == 20


def test_observation_field_rejects_keypoint_count_semantics(tmp_path):
    record = {"num_observations": 538, "num_points2d": 4578}
    validate_observation_counts([record], [538])
    record["num_observations"] = 4578
    with pytest.raises(ValueError, match="differs from ObservationManager"):
        validate_observation_counts([record], [538])


def test_registration_attempt_sequence_is_read_in_mapper_order(tmp_path):
    log = tmp_path / "mapper.log"
    log.write_text(
        "Registering image #77 (num_reg_frames=76)\n"
        "=> Could not register\n"
        "Registering image #80 (num_reg_frames=90)\n"
        "=> Registered\n"
        "Registering image #77 (num_reg_frames=106)\n"
    )
    assert registration_attempt_sequence(log) == [77, 80, 77]


def test_failed_to_successful_support_transition_is_identity_based():
    failed = attempt("estimate_absolute_pose_failed")
    failed["registered_image_ids"] = [1, 2]
    successful = attempt()
    successful["registered_image_ids"] = [1, 2, 3]
    successful["correspondences"] = [
        successful["correspondences"][0],
        {**successful["correspondences"][1], "point3d_id": 99},
    ]
    comparison = compare_attempt_support(failed, successful)
    assert comparison == {
        "new_registered_ids_between_attempts": [3],
        "new_candidate_point_ids": [99],
        "shared_candidate_point3d_count": 1,
        "lost_candidate_point3d_count": 1,
    }


def test_attempt_stage_association_uses_registered_id_state():
    failed = attempt("insufficient_ransac_inliers")
    success = attempt()
    stages = [
        {
            "event_index": 10,
            "stage": "post_local_refinement",
            "trigger_image_id": 9,
            "registered_image_ids": [1, 2, 3],
        },
        {
            "event_index": 11,
            "stage": "post_register",
            "trigger_image_id": 77,
            "registered_image_ids": [1, 2, 3, 77],
        },
    ]
    assert reference_stage_for_attempt(failed, stages)["event_index"] == 10
    assert reference_stage_for_attempt(success, stages)["event_index"] == 11
    stages[1]["registered_image_ids"] = [1, 2, 77]
    with pytest.raises(ValueError, match="pre-attempt"):
        reference_stage_for_attempt(success, stages)
