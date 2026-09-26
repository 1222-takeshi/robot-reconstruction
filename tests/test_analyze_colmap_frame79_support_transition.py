"""Behavior tests for read-only frame79 support-event localization."""

from __future__ import annotations

from scripts.analyze_colmap_frame79_support_transition import (
    summarize_transition,
)


def correspondence(point3d_id: int, support: list[int]) -> dict:
    return {"point3d_id": point3d_id, "support_image_ids": support}


def attempt(exit_reason: str, ids: list[int]) -> dict:
    return {
        "image_id": 77,
        "exit_reason": exit_reason,
        "num_registered": 76 if exit_reason != "success" else 80,
        "correspondences": [correspondence(point, support) for point, support in ids],
        "post_absolute_pose_estimation": {
            "num_inliers": 17 if exit_reason != "success" else 20
        },
    }


def stage(event_index: int, image_id: int, filename: str) -> dict:
    return {
        "event_index": event_index,
        "stage": "post_local_refinement",
        "trigger_image_id": image_id,
        "trigger_filename": filename,
    }


def register_stage(event_index: int, image_id: int, filename: str) -> dict:
    event = stage(event_index, image_id, filename)
    event["stage"] = "post_register"
    return event


def test_new_candidates_are_grouped_by_latest_registered_support_event():
    result = summarize_transition(
        [
            attempt("insufficient_ransac_inliers", [(1, [10]), (2, [10])]),
            attempt("success", [(1, [10]), (3, [11]), (4, [12])]),
        ],
        [
            register_stage(8, 10, "frame_000010.jpg"),
            stage(10, 10, "frame_000010.jpg"),
            register_stage(18, 11, "frame_000011.jpg"),
            stage(20, 11, "frame_000011.jpg"),
            register_stage(28, 12, "frame_000012.jpg"),
            stage(30, 12, "frame_000012.jpg"),
            register_stage(38, 13, "frame_000013.jpg"),
            stage(39, 13, "frame_000013.jpg"),
            register_stage(40, 77, "frame_000077.jpg"),
        ],
    )
    assert result["candidate_id_counts"] == {"new": 2, "lost": 1, "shared": 1}
    assert [
        row["candidate_count"]
        for row in result["new_candidate_last_support_observation_event_distribution"]
    ] == [1, 1]
    context = result["preceding_registration_context"]
    assert context["first_preceding_triplet_post_register_event"] == 28
    assert context["second_preceding_triplet_post_local_refinement_event"] == 39
    assert context["target_post_register_event"] == 40
    assert "not an availability" in context["interpretation"]


def test_support_event_can_overlap_and_uses_latest_support_image():
    result = summarize_transition(
        [
            attempt("failed", [(1, [10])]),
            attempt("success", [(1, [10]), (2, [10, 12])]),
        ],
        [
            register_stage(8, 10, "frame_000010.jpg"),
            stage(10, 10, "frame_000010.jpg"),
            register_stage(28, 12, "frame_000012.jpg"),
            stage(30, 12, "frame_000012.jpg"),
            register_stage(40, 77, "frame_000077.jpg"),
        ],
    )
    row = result["new_candidate_last_support_observation_event_distribution"][0]
    assert row["event_index"] == 30
    assert row["trigger_image_id"] == 12
