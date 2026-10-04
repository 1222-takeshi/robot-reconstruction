"""Synthetic validation suite S1-S10 for rrcapture-consistency-v2.

All scenes are analytic (floor + walls, optional box occluder) rendered at
ARKit-like 256x192 depth. Only the frame-pair sampling is adapted to the short
8-frame sequences; every acceptance threshold is the precommitted default.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import pytest
import test_rrcapture_consistency as v1_tests
from rrcapture_synthetic import build_package, pose, rewrite, scene_depth

from scripts import rrcapture_consistency as v1
from scripts import rrcapture_consistency_v2 as v2
from scripts.verify_rrcapture import CaptureError

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rrcapture_consistency_v2.py"
POSES = v1_tests.POSES
ROOM = v1_tests.ROOM
RGB, DEPTH, K = v1_tests.RGB, v1_tests.DEPTH, v1_tests.K
# Foreground occluder between the cameras and the back wall.
OCCLUDER = ((-0.45, 0.0, -0.6), (0.35, 1.0, -0.15))
_CACHE: dict = {}


def _package(
    tmp_path: Path,
    poses=POSES,
    boxes_for=lambda i: (),
    confidence_fn=lambda i: 2,
    invalid_fn=None,
    mirror_u=False,
    flip_v=False,
    transposed=False,
) -> Path:
    index = {json.dumps(p): i for i, p in enumerate(poses)}
    recorded = (
        tuple(v1_tests._transpose_rotation(t) for t in poses) if transposed else poses
    )

    def depth(t):
        true_pose = v1_tests._transpose_rotation(t) if transposed else t
        boxes = boxes_for(index[json.dumps(true_pose)])
        key = (json.dumps(true_pose), boxes, mirror_u, flip_v)
        if key not in _CACHE:
            _CACHE[key] = scene_depth(
                true_pose, ROOM, RGB, DEPTH, K, mirror_u, flip_v, boxes=boxes
            )
        values = _CACHE[key]
        if invalid_fn is None:
            return values
        return [math.nan if invalid_fn(k) else v for k, v in enumerate(values)]

    return build_package(
        tmp_path,
        recorded,
        rgb_size=RGB,
        depth_size=DEPTH,
        k=K,
        confidence_fn=confidence_fn,
        depth_fn=depth,
    )


def _config(tmp_path: Path, **overrides) -> Path:
    """Default v2 config with sampling adapted to 8-frame synthetic sequences."""
    config = json.loads(v2.DEFAULT_CONFIG.read_text())
    config.update(pair_gaps=[1, 2, 3], pair_start_step=1, level_frame_step=1)
    for key, value in overrides.items():
        if key in config["thresholds"]:
            config["thresholds"][key] = value
        elif key in config["visibility"]:
            config["visibility"][key] = value
        else:
            config[key] = value
    path = tmp_path / "v2.json"
    path.write_text(json.dumps(config))
    return path


def _arkit(report: dict) -> dict:
    return report["reprojection"]["arkit"]


def _failed(report: dict) -> set[str]:
    return {c["name"] for c in report["checks"] if not c["ok"]}


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


# Precommitted config digest: any threshold edit must be deliberate.
DEFAULT_CONFIG_SHA256 = (
    "587e38337de8b822f05e53d8fa29f57a66d502e378f1122490814582bf08e718"
)


def test_default_config_is_valid_and_pinned() -> None:
    config = v2.load_config(v2.DEFAULT_CONFIG)
    assert config["visibility"]["tolerance_m"] == 0.02
    digest = hashlib.sha256(v2.DEFAULT_CONFIG.read_bytes()).hexdigest()
    assert digest == DEFAULT_CONFIG_SHA256


def test_s1_fully_visible_scene_passes(tmp_path: Path) -> None:
    report = v2.check_package(_package(tmp_path), _config(tmp_path))
    arkit = _arkit(report)
    assert report["status"] == "pass", report["inconclusive_reasons"]
    assert arkit["visible_consistency_fraction"] > 0.99
    assert arkit["occluded_fraction_all_valid"] < 0.01
    assert arkit["visible_contradiction_fraction"] < 0.01


def test_s2_foreground_occluder_is_occluded_not_contradiction(tmp_path: Path) -> None:
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,))
    report = v2.check_package(package, _config(tmp_path))
    arkit = _arkit(report)
    assert report["status"] == "pass", report["inconclusive_reasons"]
    assert arkit["occluded_fraction_all_valid"] > 0.10
    assert arkit["visible_contradiction_fraction"] < 0.01
    # v1 has no visibility model and penalises the same legitimate occlusion.
    v1_report = v1.check_package(package, v1_tests._config(tmp_path))
    assert v1_report["status"] == "fail"


def test_s3_free_space_contradiction_fails(tmp_path: Path) -> None:
    """An object present in only half the frames occupies observed-empty space."""
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,) if i % 2 == 0 else ())
    report = v2.check_package(package, _config(tmp_path))
    assert report["status"] == "fail"
    assert "visible_contradiction_fraction" in _failed(report)
    assert _arkit(report)["visible_contradiction_fraction"] > 0.10


@pytest.mark.parametrize(
    ("case", "kwargs"),
    [
        ("s4_mirror_u", {"mirror_u": True}),
        ("s5_flip_v", {"flip_v": True}),
        ("s6_transposed_pose", {"transposed": True}),
    ],
)
def test_s4_s6_wrong_conventions_fail(tmp_path: Path, case, kwargs) -> None:
    report = v2.check_package(_package(tmp_path, **kwargs), _config(tmp_path))
    assert report["status"] == "fail", case
    assert "visible_consistency_fraction" in _failed(report)


def test_s4_mirrored_data_prefers_the_mirror_control(tmp_path: Path) -> None:
    report = v2.check_package(_package(tmp_path, mirror_u=True), _config(tmp_path))
    assert "arkit_best_fitting_convention" in _failed(report)


def test_s7_no_useful_overlap_is_inconclusive(tmp_path: Path) -> None:
    ring = tuple(pose(72 * i, 0, (0.0, 1.3, 0.3)) for i in range(6))
    report = v2.check_package(_package(tmp_path, ring), _config(tmp_path))
    assert report["status"] == "inconclusive"
    assert report["reprojection"]["eligible_pairs"] == 0
    assert any("insufficient visible" in r for r in report["inconclusive_reasons"])


def test_s8_too_few_visible_comparisons_is_inconclusive(tmp_path: Path) -> None:
    def sparse(k: int) -> int:  # high confidence only in a tiny 4x4 patch
        return 2 if k % 256 < 4 and (k // 256) < 4 else 0

    report = v2.check_package(
        _package(tmp_path, confidence_fn=sparse), _config(tmp_path)
    )
    assert report["status"] == "inconclusive"
    assert _arkit(report)["visible_count"] < 2000
    assert any("insufficient visible" in r for r in report["inconclusive_reasons"])


def test_s8_visible_support_threshold_gates_pass(tmp_path: Path) -> None:
    package = _package(tmp_path)
    visible = _arkit(v2.check_package(package, _config(tmp_path)))["visible_count"]
    report = v2.check_package(package, _config(tmp_path, min_visible_count=visible + 1))
    assert report["status"] == "inconclusive"


def test_s9_invalid_depth_is_tracked_separately(tmp_path: Path) -> None:
    package = _package(tmp_path, invalid_fn=lambda k: k % 256 < 64)
    first = v2.check_package(package, _config(tmp_path))
    second = v2.check_package(package, _config(tmp_path))
    counts = _arkit(first)["counts"]
    assert counts["invalid"]["invalid_target_depth"] > 0
    assert counts["attempted"] == (
        counts["consistent"]
        + counts["occluded"]
        + counts["contradiction"]
        + sum(counts["invalid"].values())
    )
    assert first == second
    assert first["status"] == "pass"
    assert first["reprojection"]["source_filtering_arkit"]["invalid_depth"] > 0


def test_s10_byte_identical_across_processes(tmp_path: Path) -> None:
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,))
    config = _config(tmp_path)
    first, second = (_run(str(package), "--config", str(config)) for _ in range(2))
    assert first.returncode == second.returncode == v2.EXIT_CODES["pass"]
    assert first.stdout == second.stdout
    report = json.loads(first.stdout)
    assert report["schema_version"] == "rrcapture-consistency-v2"
    assert report["config_sha256"] == hashlib.sha256(config.read_bytes()).hexdigest()


def test_counts_partition_and_fractions(tmp_path: Path) -> None:
    report = v2.check_package(
        _package(tmp_path, boxes_for=lambda i: (OCCLUDER,)), _config(tmp_path)
    )
    arkit = _arkit(report)
    c = arkit["counts"]
    visible = c["consistent"] + c["contradiction"]
    assert arkit["visible_count"] == visible
    assert arkit["visible_consistency_fraction"] == c["consistent"] / visible
    assert arkit["valid"] == c["consistent"] + c["occluded"] + c["contradiction"]
    assert set(arkit["gap_distribution"]) == {"1", "2", "3"}
    assert arkit["view_angle_deg"]["max"] > 0


def test_classification_boundaries() -> None:
    class StubFrame:
        width = height = 4
        fx = fy = 2.0
        cx = cy = 2.0
        rotation = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        translation = [0.0, 0.0, 0.0]

        def __init__(self, depth: float, confidence: int = 2) -> None:
            self.depth = [depth] * 16
            self.confidence = bytes([confidence] * 16)

    config = {"min_confidence": 2, "visibility": {"tolerance_m": 0.02}}
    ahead = (0.0, 0.0, -1.0)  # z_pred = 1 m
    sign = (1.0, 1.0)

    def label(frame, point=ahead):
        return v2.classify(frame, point, sign, config)[0]

    assert label(StubFrame(1.015)) == "consistent"
    assert label(StubFrame(0.985)) == "consistent"
    assert label(StubFrame(1.03)) == "contradiction"
    assert label(StubFrame(0.97)) == "occluded"
    assert label(StubFrame(math.nan)) == "invalid_target_depth"
    assert label(StubFrame(1.0, confidence=1)) == "low_target_confidence"
    assert label(StubFrame(1.0), (0.0, 0.0, 1.0)) == "behind_camera"
    assert label(StubFrame(1.0), (5.0, 0.0, -1.0)) == "outside_image"


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("tolerance_m", 0, "tolerance_m"),
        ("tolerance_m", float("nan"), "tolerance_m"),
        ("visible_consistency_fraction_min", 1.5, "visible_consistency"),
        ("visible_contradiction_fraction_max", -0.1, "visible_contradiction"),
        ("min_visible_count", 0, "min_visible_count"),
        ("min_pair_visible_count", 2.5, "min_pair_visible_count"),
        ("min_pairs", 0, "min_pairs"),
        ("min_confidence", 3, "min_confidence"),
        ("depth_stream", "depth_fused", "depth_stream"),
        ("pixel_stride", 0, "pixel_stride"),
        ("unexpected_key", 1, "unknown"),
    ],
)
def test_invalid_config_rejected(tmp_path: Path, key, value, match) -> None:
    with pytest.raises(CaptureError, match=match):
        v2.load_config(_config(tmp_path, **{key: value}))


def test_v1_config_is_rejected_by_v2() -> None:
    with pytest.raises(CaptureError, match="schema"):
        v2.load_config(v1.DEFAULT_CONFIG)


def test_malformed_capture_and_config_are_errors(tmp_path: Path) -> None:
    package = _package(tmp_path)
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    with pytest.raises(CaptureError, match="invalid config JSON"):
        v2.load_config(broken)
    (package / "frames.jsonl").write_text("{}\n")
    with pytest.raises(CaptureError):
        v2.check_package(package, _config(tmp_path))


def test_no_normal_tracking_is_error(tmp_path: Path) -> None:
    package = _package(tmp_path, POSES[:3])

    def edit(records):
        for record in records:
            record["tracking"] = {"state": "limited", "reason": "relocalizing"}

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="normal tracking"):
        v2.check_package(package, _config(tmp_path))


def test_error_exit_code_is_distinct_from_fail(tmp_path: Path, monkeypatch) -> None:
    missing = _run(str(tmp_path / "missing.rrcapture"))
    assert missing.returncode == v2.EXIT_CODES["error"] != v2.EXIT_CODES["fail"]
    assert json.loads(missing.stdout)["status"] == "error"

    def crash(*_args, **_kwargs):
        raise RuntimeError("simulated implementation bug")

    monkeypatch.setattr(v2, "check_package", crash)
    assert v2.main([str(tmp_path / "x.rrcapture")]) == v2.EXIT_CODES["error"]


def test_output_inside_package_refused(tmp_path: Path) -> None:
    package = _package(tmp_path)
    run = _run(str(package), "--output", str(package / "report.json"))
    assert run.returncode == v2.EXIT_CODES["error"]


def _canonical(value):
    """Round floats to 12 significant digits: Python 3.12 changed float sum()
    to compensated summation, so last-ulp differences between interpreter
    versions must not mask (or fake) a semantic change in v1."""
    if isinstance(value, float):
        return float(f"{value:.12g}")
    if isinstance(value, str):  # reasons embed full-precision floats
        return re.sub(
            r"\d+\.\d+(?:e-?\d+)?", lambda m: f"{float(m.group()):.12g}", value
        )
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_canonical(v) for v in value]
    return value


# v1 reports (canonicalised) from the unchanged v1 code of main 34276e0.
V1_GOLDEN = {
    "room": (
        "pass",
        "2d3e5861852189a176e006a8e5e26e6a9f241a61ea9df12c73b7d28f75425bdb",
    ),
    "mirror": (
        "fail",
        "2cf0024a19ea9ebe1a4a3da87c9a4991052af6e54d90002346cd9286f87b0d9b",
    ),
}


def _v1_digest(tmp_path: Path, name: str) -> tuple[str, str]:
    kwargs = {"mirror_u": True} if name == "mirror" else {}
    report = v1.check_package(
        v1_tests._package(tmp_path, **kwargs), v1_tests._config(tmp_path)
    )
    canonical = json.dumps(_canonical(report), sort_keys=True).encode()
    return report["status"], hashlib.sha256(canonical).hexdigest()


@pytest.mark.parametrize("name", sorted(V1_GOLDEN))
def test_v1_reports_unchanged(tmp_path: Path, name: str) -> None:
    assert _v1_digest(tmp_path, name) == V1_GOLDEN[name]
