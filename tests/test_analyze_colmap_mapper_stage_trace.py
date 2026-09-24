"""Behavior tests for stage-localized pose and collapse measurements."""

from __future__ import annotations

import math

import numpy as np
import pytest

from scripts.analyze_colmap_mapper_stage_trace import (
    analyze_events,
    collapse_geometry,
    fixed_pairwise_reference,
    largest_increase,
    pair_stage_metric,
)
from scripts.diagnose_colmap_r116_local_pose import PAIR_NUMBERS


def local_pose(qvec, tvec, center):
    return {
        "qvec_wxyz": list(qvec),
        "tvec": list(tvec),
        "center": list(center),
        "camera_params": [1000.0, 1080.0, 1920.0, 0.01],
    }


def test_stage_pair_uses_world_to_camera_relative_pose_and_fixed_reference():
    local = {
        70: local_pose((1, 0, 0, 0), (0, 0, 0), (0, 0, 0)),
        71: local_pose((1, 0, 0, 0), (-1, 0, 0), (1, 0, 0)),
    }
    fixed = {
        "rotation": np.eye(3),
        "u1": np.array([[0.1, 0.1], [-0.2, 0.2]]),
        "u2": np.array([[-0.1, 0.1], [-0.4, 0.2]]),
    }
    metric = pair_stage_metric(local, (70, 71), fixed, 1000.0, 5.0)
    assert metric["rotation_disagreement_deg"] == pytest.approx(0)
    assert metric["center_separation"] == pytest.approx(1)
    assert metric["fixed_reference_sampson_px"]["p50"] == pytest.approx(0)
    half = math.sqrt(0.5)
    local[71] = local_pose((half, 0, 0, half), (-1, 0, 0), (0, -1, 0))
    changed = pair_stage_metric(local, (70, 71), fixed, 1000.0, 5.0)
    assert changed["rotation_disagreement_deg"] == pytest.approx(90)


def test_near_zero_stage_baseline_does_not_claim_epipolar_direction():
    local = {
        70: local_pose((1, 0, 0, 0), (0, 0, 0), (0, 0, 0)),
        71: local_pose((1, 0, 0, 0), (0, 0, 0), (0, 0, 0)),
    }
    fixed = {"rotation": np.eye(3), "u1": np.zeros((2, 2)), "u2": np.zeros((2, 2))}
    metric = pair_stage_metric(local, (70, 71), fixed, 1000.0, 5.0)
    assert metric["fixed_reference_sampson_px"] is None


def test_collapse_diameter_and_first_large_increase_are_descriptive():
    local = {
        frame: local_pose((1, 0, 0, 0), (0, 0, 0), (float(frame - 75), 0, 0))
        for frame in range(75, 79)
    }
    assert collapse_geometry(local)["diameter"] == pytest.approx(3)
    del local[78]
    assert collapse_geometry(local) is None
    rows = [
        {"event_index": 3, "rotation_disagreement_deg": 2.0},
        {"event_index": 4, "rotation_disagreement_deg": 3.0},
        {"event_index": 5, "rotation_disagreement_deg": 53.0},
        {"event_index": 6, "rotation_disagreement_deg": 52.0},
    ]
    assert largest_increase(rows) == {
        "from_event": 4,
        "to_event": 5,
        "increase_deg": 50.0,
    }


def test_fixed_reference_requires_corrected_79_provenance_label():
    old_label = {(68, 69): {"pose_eligibility": "intrinsics_conditioned_from_F"}}
    with pytest.raises(ValueError, match="corrected provenance"):
        fixed_pairwise_reference(None, {}, (1000, 1080, 1920, 0.01), old_label)


def test_first_global_boundary_pairs_pre_and_post_group_state():
    fixed = {
        pair: {
            "rotation": np.eye(3),
            "u1": np.array([[0.1, 0.1], [-0.2, 0.2]]),
            "u2": np.array([[-0.1, 0.1], [-0.4, 0.2]]),
        }
        for pair in PAIR_NUMBERS
    }

    def checkpoint(index, stage, scale):
        rows = [
            {
                "frame": frame,
                **local_pose((1, 0, 0, 0), tuple(-x for x in center), center),
            }
            for frame, center in (
                (68, (0, 0, 0)),
                (69, (1, 0, 0)),
                (75, (2, 0, 0)),
                (76, (2 + scale, 0, 0)),
                (77, (2 + 2 * scale, 0, 0)),
            )
        ]
        return {
            "event_index": index,
            "stage": stage,
            "reason": "conditional",
            "trigger_image_id": 76,
            "trigger_filename": "frame_000076.jpg",
            "num_registered": len(rows),
            "local_frames": rows,
        }

    result = analyze_events(
        [
            checkpoint(0, "pre_global_refinement", 0.1),
            checkpoint(1, "post_global_refinement", 0.001),
        ],
        fixed,
        1000.0,
        5.0,
    )
    boundary = result["first_collapse_global"]
    assert (boundary["before_event"], boundary["after_event"]) == (0, 1)
    assert boundary["before"]["diameter"] == pytest.approx(0.2)
    assert boundary["after"]["diameter"] == pytest.approx(0.002)
    assert (
        boundary["after"]["diameter_over_local_context_extent"]
        < boundary["before"]["diameter_over_local_context_extent"]
    )
