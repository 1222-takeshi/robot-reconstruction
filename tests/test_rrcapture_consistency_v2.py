"""Synthetic validation suite S1-S10 for rrcapture-consistency-v2.

All scenes are analytic (floor + walls, optional box occluder) rendered at
ARKit-like 256x192 depth. Only the frame-pair sampling is adapted to the short
8-frame sequences; every acceptance threshold is the precommitted default.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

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
    shift_m=0.0,
    depth_scale=1.0,
    noise_m=0.0,
) -> Path:
    """shift_m: record alternate frames shifted along the camera forward axis
    (a misregistered pose); depth_scale / noise_m corrupt the recorded depth."""
    index = {json.dumps(p): i for i, p in enumerate(poses)}

    def record(i, t):
        if transposed:
            return v1_tests._transpose_rotation(t)
        if shift_m and i % 2:
            shifted = [row[:] for row in t]
            for k in range(3):
                shifted[k][3] -= shift_m * t[k][2]
            return shifted
        return t

    recorded = tuple(record(i, t) for i, t in enumerate(poses))
    true_of = {json.dumps(r): t for r, t in zip(recorded, poses)}

    def depth(recorded_pose):
        true_pose = true_of[json.dumps(recorded_pose)]
        frame_index = index[json.dumps(true_pose)]
        boxes = boxes_for(frame_index)
        key = (json.dumps(true_pose), boxes, mirror_u, flip_v)
        if key not in _CACHE:
            _CACHE[key] = scene_depth(
                true_pose, ROOM, RGB, DEPTH, K, mirror_u, flip_v, boxes=boxes
            )
        values = _CACHE[key]
        if depth_scale != 1.0 or noise_m:
            rng = random.Random(1000 + frame_index)
            values = [
                v * depth_scale + (rng.gauss(0.0, noise_m) if noise_m else 0.0)
                for v in values
            ]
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
    "b480f6eccab6d0db46ec450912b3d01b39ca6a46c34e5c889fd6c032158cc949"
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
    # Quoted in the config rationale: 0.3-0.4% edge-quantization contradictions.
    assert arkit["visible_contradiction_fraction"] < 0.006


def test_s2_foreground_occluder_is_occluded_not_contradiction(tmp_path: Path) -> None:
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,))
    report = v2.check_package(package, _config(tmp_path))
    arkit = _arkit(report)
    assert report["status"] == "pass", report["inconclusive_reasons"]
    assert 0.10 < arkit["occluded_fraction_all_valid"] < 0.20
    assert arkit["visible_contradiction_fraction"] < 0.006
    # v1 has no visibility model and penalises the same legitimate occlusion.
    v1_report = v1.check_package(package, v1_tests._config(tmp_path))
    assert v1_report["status"] == "fail"


def test_s3_free_space_contradiction_fails(tmp_path: Path) -> None:
    """An object present in only half the frames occupies observed-empty space."""
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,) if i % 2 == 0 else ())
    report = v2.check_package(package, _config(tmp_path))
    assert report["status"] == "fail"
    assert "visible_contradiction_fraction" in _failed(report)
    assert 0.10 < _arkit(report)["visible_contradiction_fraction"] < 0.30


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
        rotation: ClassVar[list[list[float]]] = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
        translation: ClassVar[list[float]] = [0.0, 0.0, 0.0]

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


# v1 must stay byte-identical to main 34276e0 (M9-02); its FAIL on M9-03 stands.
V1_SCRIPT_SHA256 = "1368d265c89f4f2b29aea9ace8bdb01d721b9f03dadaabb5cc2aa727b8705793"
V1_CONFIG_SHA256 = "2bf2ed3f3fe7f0cfd9f96fa7bebd56291998ec51557e7cddad27277d7c3c4c44"


def test_v1_script_and_config_unchanged() -> None:
    script = (ROOT / "scripts" / "rrcapture_consistency.py").read_bytes()
    config = v1.DEFAULT_CONFIG.read_bytes()
    assert hashlib.sha256(script).hexdigest() == V1_SCRIPT_SHA256
    assert hashlib.sha256(config).hexdigest() == V1_CONFIG_SHA256


def _status(tmp_path: Path, **kwargs) -> dict:
    return v2.check_package(_package(tmp_path, **kwargs), _config(tmp_path))


@pytest.mark.parametrize(
    ("case", "kwargs", "expected"),
    [
        ("noise_5mm_occluder", {"noise_m": 0.005, "occluder": True}, "pass"),
        ("noise_10mm", {"noise_m": 0.010}, "fail"),
        ("shift_1cm_occluder", {"shift_m": 0.01, "occluder": True}, "pass"),
        ("shift_2cm_occluder", {"shift_m": 0.02, "occluder": True}, "fail"),
        ("shift_5cm", {"shift_m": 0.05}, "fail"),
        ("scale_2pct", {"depth_scale": 1.02}, "pass"),
        ("scale_5pct_occluder", {"depth_scale": 1.05, "occluder": True}, "fail"),
    ],
)
def test_noise_and_bias_operating_envelope(tmp_path, case, kwargs, expected) -> None:
    """Documents the detection power and noise envelope quoted in the config:
    one-sided pose/scale biases are caught (also behind an occluder) because
    each pair is evaluated in both directions; sigma 10 mm noise exceeds the
    envelope of T = 2 cm with a 5% contradiction cap."""
    if kwargs.pop("occluder", False):
        kwargs["boxes_for"] = lambda i: (OCCLUDER,)
    report = _status(tmp_path, **kwargs)
    assert report["status"] == expected, (case, report["checks"])


def test_pairs_are_evaluated_in_both_directions(tmp_path: Path) -> None:
    report = _status(tmp_path)
    pairs = {tuple(p["pair"]) for p in _arkit(report)["per_pair"]}
    assert report["reprojection"]["candidate_pairs"] == 2 * 18
    assert all((j, i) in pairs for i, j in pairs)


def test_occlusion_majority_rule_is_inconclusive(tmp_path: Path) -> None:
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,))
    report = v2.check_package(package, _config(tmp_path, max_occluded_fraction=0.1))
    assert report["status"] == "inconclusive"
    assert any("occlusion dominates" in r for r in report["inconclusive_reasons"])


def test_min_pairs_gates_pass(tmp_path: Path) -> None:
    report = v2.check_package(_package(tmp_path), _config(tmp_path, min_pairs=100))
    assert report["status"] == "inconclusive"


@pytest.mark.parametrize("perturbation", ["transpose_pose", "translate_alternate_5cm"])
def test_in_memory_negative_controls_do_not_pass(tmp_path, perturbation) -> None:
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,))
    before = (package / "checksums.sha256").read_bytes()
    report = v2.check_package(package, _config(tmp_path), perturbation)
    assert report["negative_control"] is True
    assert report["status"] == "fail"
    assert "visible_contradiction_fraction" in _failed(report)
    assert (package / "checksums.sha256").read_bytes() == before


def test_cli_perturb_flag(tmp_path: Path) -> None:
    package = _package(tmp_path)
    run = _run(
        str(package), "--config", str(_config(tmp_path)), "--perturb", "transpose_pose"
    )
    assert run.returncode == v2.EXIT_CODES["fail"]
    assert json.loads(run.stdout)["perturbation"] == "transpose_pose"
    bad = _run(str(package), "--perturb", "unknown")
    assert bad.returncode == 2  # argparse usage error


def test_duplicate_pair_gaps_rejected(tmp_path: Path) -> None:
    with pytest.raises(CaptureError, match="unique"):
        v2.load_config(_config(tmp_path, pair_gaps=[1, 1]))


def test_shipped_sampling_config_on_long_sequence(tmp_path: Path) -> None:
    """The precommitted default config, unmodified, on a 66-frame walk."""
    walk = tuple(
        pose(
            -30 + i,
            -28 + 6 * math.sin(i / 7),
            (0.6 * math.sin(i / 20), 1.3, 0.8 + 0.2 * math.cos(i / 15)),
        )
        for i in range(66)
    )
    package = _package(tmp_path, walk, boxes_for=lambda i: (OCCLUDER,))
    report = v2.check_package(package, v2.DEFAULT_CONFIG)
    assert report["status"] == "pass", (
        report["checks"],
        report["inconclusive_reasons"],
    )
    assert set(_arkit(report)["gap_distribution"]) == {"5", "15", "30", "60"}


@pytest.mark.parametrize(
    ("case", "offset"),
    [
        ("segment_frames_30_39_lateral_5cm", lambda i: 0.05 if 30 <= i < 40 else 0.0),
        ("linear_lateral_drift_1mm_per_frame", lambda i: 0.001 * i),
    ],
)
def test_documented_limitation_lateral_segment_and_drift(
    tmp_path, case, offset
) -> None:
    """KNOWN LIMITATION (docs, Operating envelope): depth reprojection is weakly
    sensitive to lateral translation, so a 5 cm lateral shift of 10/66 frames
    or 1 mm/frame lateral drift still PASSes with the shipped config. This test
    pins that behaviour so a future change in sensitivity is noticed."""
    walk = tuple(
        pose(
            -30 + i,
            -28 + 6 * math.sin(i / 7),
            (0.6 * math.sin(i / 20) + offset(i), 1.3, 0.8 + 0.2 * math.cos(i / 15)),
        )
        for i in range(66)
    )
    true_walk = tuple(
        pose(
            -30 + i,
            -28 + 6 * math.sin(i / 7),
            (0.6 * math.sin(i / 20), 1.3, 0.8 + 0.2 * math.cos(i / 15)),
        )
        for i in range(66)
    )
    true_of = {json.dumps(r): t for r, t in zip(walk, true_walk)}
    package = build_package(
        tmp_path,
        walk,
        rgb_size=RGB,
        depth_size=DEPTH,
        k=K,
        confidence_fn=lambda i: 2,
        depth_fn=lambda r: scene_depth(
            true_of[json.dumps(r)], ROOM, RGB, DEPTH, K, boxes=(OCCLUDER,)
        ),
    )
    report = v2.check_package(package, v2.DEFAULT_CONFIG)
    assert report["status"] == "pass", case


def test_loop_closure_diagnostic_is_report_only(tmp_path: Path) -> None:
    report = _status(tmp_path)
    loop = report["reprojection"]["loop_closure_diagnostic"]
    assert loop["gates_result"] is False
    assert all(c["name"] != "loop_closure" for c in report["checks"])
    assert loop["counts"]["attempted"] >= 0


def test_occlusion_majority_does_not_hide_strong_contradiction(tmp_path: Path) -> None:
    """Dominant occlusion blocks PASS but must not turn a FAIL into INCONCLUSIVE."""
    package = _package(tmp_path, boxes_for=lambda i: (OCCLUDER,))
    report = v2.check_package(package, _config(tmp_path), "transpose_pose")
    assert _arkit(report)["occluded_fraction_all_valid"] > 0.5
    assert report["status"] == "fail"
    assert any("occlusion dominates" in r for r in report["inconclusive_reasons"])
