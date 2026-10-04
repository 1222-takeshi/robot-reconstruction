from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest
from rrcapture_synthetic import FLOOR, build_package, pose, rewrite, scene_depth

from scripts.rrcapture_consistency import (
    DEFAULT_CONFIG,
    EXIT_CODES,
    check_package,
    fit_horizontal_plane,
    histogram_mode,
    load_config,
    percentile,
)
from scripts.verify_rrcapture import CaptureError

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rrcapture_consistency.py"

# ARKit-like 256x192 depth: nearest-pixel lookup at coarser depth resolution
# adds a quantization floor larger than the 1 cm threshold at room scale.
RGB = (1024, 768)
DEPTH = (256, 192)
K = [[800.0, 0.0, 512.0], [0.0, 720.0, 384.0], [0.0, 0.0, 1.0]]
BACK_WALL = ((0.0, 0.0, 1.0), -2.5)  # z = -2.5
SIDE_WALL = ((1.0, 0.0, 0.0), -1.5)  # x = -1.5
ROOM = (FLOOR, BACK_WALL, SIDE_WALL)
POSES = (
    pose(0, -25, (0.0, 1.3, 0.8)),
    pose(15, -30, (0.2, 1.25, 0.9), roll_deg=5),
    pose(30, -20, (0.5, 1.35, 1.0)),
    pose(-20, -35, (-0.3, 1.2, 0.7), roll_deg=-8),
    pose(-35, -25, (-0.5, 1.4, 1.1)),
    pose(10, -40, (0.3, 1.3, 0.5), roll_deg=10),
    pose(-10, -22, (0.0, 1.45, 1.2)),
    pose(25, -32, (0.6, 1.2, 0.6)),
)


def _poses(pitch: float, specs) -> tuple:
    return tuple(pose(yaw, pitch, position) for yaw, position in specs)


def _config(tmp_path: Path, **overrides) -> Path:
    config = json.loads(DEFAULT_CONFIG.read_text())
    config.update(
        pixel_stride=4,
        pair_gaps=[1, 2, 3],
        pair_start_step=1,
        level_frame_step=1,
        min_level_points=10,
    )
    config["thresholds"]["min_pairs"] = 3
    for key, value in overrides.items():
        if key in config["thresholds"]:
            config["thresholds"][key] = value
        else:
            config[key] = value
    path = tmp_path / "consistency.json"
    path.write_text(json.dumps(config))
    return path


def _package(tmp_path: Path, poses=POSES, planes=ROOM, mirror_u=False) -> Path:
    return build_package(
        tmp_path,
        poses,
        rgb_size=RGB,
        depth_size=DEPTH,
        k=K,
        confidence_fn=lambda i: 2,
        depth_fn=lambda t: scene_depth(t, planes, RGB, DEPTH, K, mirror_u=mirror_u),
    )


def _check(report: dict, name: str) -> dict:
    return next(c for c in report["checks"] if c["name"] == name)


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def test_default_config_is_valid_and_precommitted() -> None:
    config = load_config(DEFAULT_CONFIG)
    assert config["schema_version"] == "rrcapture-consistency-v1"
    assert config["thresholds"]["reprojection_median_m_max"] == 0.01


def test_consistent_room_capture_passes(tmp_path: Path) -> None:
    report = check_package(_package(tmp_path), _config(tmp_path))
    assert report["status"] == "pass", report["inconclusive_reasons"]
    assert _check(report, "reprojection_median_m")["value"] < 0.005
    assert _check(report, "plane_tilt_deg")["value"] < 0.1
    assert report["horizontal_level"]["level_y_m"] == pytest.approx(0.0, abs=0.002)
    reproj = report["reprojection"]
    arkit = max(reproj["arkit"]["median_of_pair_medians_m"], 0.001)
    assert reproj["control_mirror_u"]["median_of_pair_medians_m"] > 3 * arkit
    assert reproj["control_flip_v"]["median_of_pair_medians_m"] > 3 * arkit


def test_floor_only_scene_cannot_discriminate_mirror(tmp_path: Path) -> None:
    """Regression: a single plane is mirror-symmetric, so it must not pass."""
    no_roll = _poses(
        -40,
        [
            (0, (0.0, 1.3, 0.0)),
            (30, (0.4, 1.2, 0.3)),
            (-30, (-0.4, 1.4, 0.5)),
            (15, (0.2, 1.3, -0.2)),
            (-15, (-0.2, 1.25, 0.2)),
        ],
    )
    report = check_package(_package(tmp_path, no_roll, (FLOOR,)), _config(tmp_path))
    assert report["status"] == "inconclusive"
    assert any("control_mirror_u" in r for r in report["inconclusive_reasons"])


def test_mirrored_convention_data_fails(tmp_path: Path) -> None:
    report = check_package(_package(tmp_path, mirror_u=True), _config(tmp_path))
    assert report["status"] == "fail"
    assert not _check(report, "reprojection_median_m")["ok"]
    mirror = report["reprojection"]["control_mirror_u"]["median_of_pair_medians_m"]
    assert mirror < 0.005  # the data fits the mirrored convention instead


def test_identical_poses_are_inconclusive(tmp_path: Path) -> None:
    same = tuple(POSES[0] for _ in range(6))
    report = check_package(_package(tmp_path, same), _config(tmp_path))
    assert report["status"] == "inconclusive"
    assert any("not discriminated" in r for r in report["inconclusive_reasons"])


WALL_VIEWS = [
    (0, (0.0, 1.3, 0.8)),
    (20, (0.3, 1.3, 0.9)),
    (-20, (-0.3, 1.3, 1.0)),
    (10, (0.1, 1.3, 0.6)),
    (-10, (-0.1, 1.3, 1.1)),
]


def test_no_horizontal_plane_is_inconclusive(tmp_path: Path) -> None:
    walls = _poses(0, WALL_VIEWS)
    report = check_package(
        _package(tmp_path, walls, (BACK_WALL, SIDE_WALL)), _config(tmp_path)
    )
    assert report["status"] == "inconclusive"
    assert any("horizontal plane" in r for r in report["inconclusive_reasons"])


def test_tilted_floor_fails_gravity_check(tmp_path: Path) -> None:
    tilt = math.radians(5)
    tilted_floor = ((math.sin(tilt), math.cos(tilt), 0.0), 0.0)
    package = _package(tmp_path, planes=(tilted_floor, BACK_WALL, SIDE_WALL))
    report = check_package(package, _config(tmp_path, plane_band_m=0.2))
    assert report["status"] == "fail"
    tilt_check = _check(report, "plane_tilt_deg")
    assert not tilt_check["ok"]
    # The wide test band also catches wall points near the floor, so only the
    # threshold breach (2 deg) is asserted, not the exact 5 deg.
    assert 2.0 < tilt_check["value"] < 6.0


def test_level_above_cameras_fails(tmp_path: Path) -> None:
    ceiling = ((0.0, 1.0, 0.0), 2.5)
    up = _poses(35, WALL_VIEWS)
    report = check_package(
        _package(tmp_path, up, (ceiling, BACK_WALL, SIDE_WALL)), _config(tmp_path)
    )
    assert report["status"] == "fail"
    assert not _check(report, "level_below_all_cameras")["ok"]


def test_limited_tracking_frames_are_excluded(tmp_path: Path) -> None:
    package = _package(tmp_path)

    def edit(records):
        records[0]["tracking"] = {"state": "limited", "reason": "initializing"}

    rewrite(package, edit_frames=edit)
    report = check_package(package, _config(tmp_path))
    assert report["frames_used"] == len(POSES) - 1
    assert report["status"] == "pass"


def test_invalid_package_and_config_are_errors(tmp_path: Path) -> None:
    package = _package(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"schema_version": "rrcapture-consistency-v0"}))
    with pytest.raises(CaptureError, match="config"):
        check_package(package, bad)
    with pytest.raises(CaptureError, match="schema"):
        load_config(_config(tmp_path, schema_version="rrcapture-consistency-v0"))
    with pytest.raises(CaptureError, match="pixel_stride"):
        load_config(_config(tmp_path, pixel_stride=0))
    (package / "frames.jsonl").write_text("{}\n")
    with pytest.raises(CaptureError):
        check_package(package, _config(tmp_path))


def test_cli_exit_codes_and_output(tmp_path: Path) -> None:
    good = _package(tmp_path / "good")
    config = str(_config(tmp_path))
    out = tmp_path / "report" / "consistency.json"
    run = _run(str(good), "--config", config, "--output", str(out))
    assert run.returncode == EXIT_CODES["pass"], run.stdout + run.stderr
    assert json.loads(out.read_text())["status"] == "pass"

    mirrored = _package(tmp_path / "mirrored", mirror_u=True)
    assert _run(str(mirrored), "--config", config).returncode == EXIT_CODES["fail"]

    inside = _run(str(good), "--output", str(good / "r.json"))
    assert inside.returncode == EXIT_CODES["error"]
    assert json.loads(inside.stdout)["status"] == "error"


def test_report_is_deterministic(tmp_path: Path) -> None:
    package = _package(tmp_path)
    config = _config(tmp_path)
    assert check_package(package, config) == check_package(package, config)


def test_helpers() -> None:
    values = [0.0011, 0.0012, 0.0051, 0.0052, 0.0053]
    assert histogram_mode(values, 0.002) == pytest.approx(0.005)
    # Ties resolve to the lowest bin.
    assert histogram_mode([0.0001, 0.0041], 0.002) == pytest.approx(0.001)
    assert percentile([5.0, 1.0, 3.0], 0.0) == 1.0
    assert percentile([5.0, 1.0, 3.0], 1.0) == 5.0
    slope = math.tan(math.radians(3))
    points = [(x * 0.1, slope * x * 0.1, z * 0.1) for x in range(10) for z in range(10)]
    tilt, rms = fit_horizontal_plane(points)
    assert tilt == pytest.approx(3.0, abs=1e-6)
    assert rms == pytest.approx(0.0, abs=1e-9)
    assert fit_horizontal_plane([(0, 0, 0), (1, 0, 0)]) is None
    assert fit_horizontal_plane([(0, 0, 0), (1, 0, 0), (2, 0, 0)]) is None
