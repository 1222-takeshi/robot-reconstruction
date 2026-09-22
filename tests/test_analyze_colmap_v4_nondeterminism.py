from __future__ import annotations

import struct

from scripts.analyze_colmap_v4_nondeterminism import (
    _compare_by_key,
    _max_keypoint_delta,
    _model_summary,
)


def test_compare_by_key_distinguishes_changed_and_missing_records() -> None:
    comparison = _compare_by_key({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4})

    assert comparison["identical_count"] == 1
    assert comparison["changed_count"] == 1
    assert comparison["only_left_count"] == 0
    assert comparison["only_right_count"] == 1


def test_max_keypoint_delta_reads_float_coordinates() -> None:
    left = struct.pack("<4f", 1.0, 2.0, 3.0, 4.0)
    right = struct.pack("<4f", 1.0, 2.5, 2.0, 4.0)

    assert _max_keypoint_delta(left, right) == 1.0
    assert _max_keypoint_delta(left, b"bad") is None


def test_model_summary_reports_overlap_and_frontier_membership() -> None:
    frame38 = "frame_000038_t000020_500000.jpg"
    frame39 = "frame_000039_t000021_000000.jpg"
    frame40 = "frame_000040_t000021_500000.jpg"
    supplementary = "frame_000017_t000021_100000.jpg"

    summary = _model_summary(
        [{frame38, frame39, supplementary}, {frame39, frame40, supplementary}],
        {supplementary},
    )

    assert summary["unique_registered"] == 4
    assert summary["model_sizes"] == [3, 3]
    assert summary["overlap_sets"] == [[supplementary, frame39]]
    assert summary["frontier_membership"][frame38] == [0]
    assert summary["frontier_membership"][frame39] == [0, 1]
    assert summary["frontier_membership"][frame40] == [1]
