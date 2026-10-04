from __future__ import annotations

import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

import pytest
from rrcapture_synthetic import DEFAULT_POSES, build_package, pose, rewrite

from scripts.rrcapture_to_pointcloud import (
    convert,
    scale_intrinsics,
    transform_point,
    unproject,
)
from scripts.verify_rrcapture import CaptureError

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "rrcapture_to_pointcloud.py"


def _read_ply(path: Path) -> tuple[list[str], list[tuple]]:
    data = path.read_bytes()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    header = data[:end].decode("ascii").splitlines()
    count = int(next(h for h in header if h.startswith("element vertex")).split()[2])
    record = struct.Struct("<fffBI")
    rows = [record.unpack_from(data, end + i * record.size) for i in range(count)]
    assert len(data) == end + count * record.size
    return header, rows


def _convert(package: Path, output: Path, **overrides):
    options = {
        "depth_stream": "depth_raw",
        "min_confidence": "low",
        "frame_indices": None,
        "every": 1,
        "stride": 1,
        "max_depth": None,
        "include_limited": False,
    }
    options.update(overrides)
    return convert(package, output, **options)


def test_principal_point_maps_along_negative_z() -> None:
    assert unproject(10.0, 20.0, 2.0, 100.0, 100.0, 10.0, 20.0) == (0.0, -0.0, -2.0)


def test_image_right_and_down_map_to_camera_plus_x_and_minus_y() -> None:
    x, y, z = unproject(110.0, 120.0, 2.0, 100.0, 100.0, 10.0, 20.0)
    assert (x, y, z) == pytest.approx((2.0, -2.0, -2.0))


def test_intrinsics_scale_uses_independent_axes() -> None:
    k = [[100.0, 0.0, 50.0], [0.0, 80.0, 25.0], [0.0, 0.0, 1.0]]
    assert scale_intrinsics(k, (100, 50), (10, 10)) == pytest.approx(
        (10.0, 16.0, 5.0, 5.0)
    )


def test_rolled_camera_literal_point() -> None:
    """Hand-computed, independent of the synthetic floor generator.

    Camera rolled +90 deg about its viewing axis: camera +X -> world +Y,
    camera +Y -> world -X, camera -Z stays world -Z. A pixel one focal length
    right of the principal point at depth 2 is camera (2, 0, -2).
    """
    matrix = [[0, -1, 0, 1.0], [1, 0, 0, 2.0], [0, 0, 1, 3.0], [0, 0, 0, 1]]
    camera = unproject(150.0, 40.0, 2.0, 100.0, 80.0, 50.0, 40.0)
    assert camera == pytest.approx((2.0, 0.0, -2.0))
    assert transform_point(matrix, camera) == pytest.approx((1.0, 4.0, 1.0))
    # One focal length below the principal point is camera -Y -> world +X.
    below = unproject(50.0, 120.0, 2.0, 100.0, 80.0, 50.0, 40.0)
    assert transform_point(matrix, below) == pytest.approx((3.0, 2.0, 1.0))


def test_intrinsics_scale_to_depth_resolution() -> None:
    k = [[1600.0, 0.0, 960.0], [0.0, 1600.0, 720.0], [0.0, 0.0, 1.0]]
    assert scale_intrinsics(k, (1920, 1440), (256, 192)) == pytest.approx(
        (1600 * 256 / 1920, 1600 * 192 / 1440, 128.0, 96.0)
    )


def test_transform_applies_rotation_then_translation() -> None:
    matrix = pose(90, 0, (1.0, 2.0, 3.0))
    # Camera forward (-Z) rotated +90 deg about +Y becomes world -X.
    assert transform_point(matrix, (0.0, 0.0, -1.0)) == pytest.approx((0.0, 2.0, 3.0))


def test_multi_frame_floor_is_coherent_in_world_frame(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    output = tmp_path / "cloud.ply"
    summary = _convert(package, output)
    _, rows = _read_ply(output)
    assert summary["point_count"] == len(rows) > 0
    assert summary["frames_used"] == [0, 1, 2]
    # Every frame, from different poses, must reproduce the plane y = 0.
    assert max(abs(r[1]) for r in rows) < 1e-4
    assert {r[4] for r in rows} == {0, 1, 2}
    assert summary["per_frame"][1]["camera_position_m"] == pytest.approx(
        [0.4, 1.4, 0.3]
    )


def test_transposed_rotation_would_break_coherence() -> None:
    """Regression guard: using R^T instead of R scatters the floor."""
    good = DEFAULT_POSES[1]
    rotation_t = [list(c) for c in zip(*[row[:3] for row in good[:3]])]
    wrong = [rotation_t[i] + [good[i][3]] for i in range(3)] + [[0, 0, 0, 1]]
    # A ray from this camera that hits the floor with the correct pose.
    camera = unproject(8.0, 9.0, 1.0, 12.5, 12.5, 8.0, 6.0)
    direction = [sum(good[i][k] * camera[k] for k in range(3)) for i in range(3)]
    depth = -good[1][3] / direction[1]
    point = unproject(8.0, 9.0, depth, 12.5, 12.5, 8.0, 6.0)
    assert transform_point(good, point)[1] == pytest.approx(0.0, abs=1e-9)
    assert abs(transform_point(wrong, point)[1]) > 0.1


def test_confidence_filter_and_stride(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    all_points = _convert(package, tmp_path / "a.ply")["point_count"]
    high = _convert(package, tmp_path / "h.ply", min_confidence="high")
    strided = _convert(package, tmp_path / "s.ply", stride=2)
    assert 0 < high["point_count"] < all_points
    _, rows = _read_ply(tmp_path / "h.ply")
    assert {r[3] for r in rows} == {2}
    assert strided["point_count"] < all_points


def test_max_depth_and_frame_selection(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    unlimited = _convert(package, tmp_path / "u.ply", frame_indices=[2])
    summary = _convert(package, tmp_path / "f.ply", frame_indices=[2], max_depth=2.5)
    assert summary["frames_used"] == [2]
    assert 0 < summary["point_count"] < unlimited["point_count"]
    with pytest.raises(CaptureError, match="not in capture"):
        _convert(package, tmp_path / "x.ply", frame_indices=[7])


def test_limited_tracking_frames_excluded_by_default(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["tracking"] = {"state": "limited", "reason": "excessive_motion"}

    rewrite(package, edit_frames=edit)
    assert _convert(package, tmp_path / "a.ply")["frames_used"] == [1, 2]
    included = _convert(package, tmp_path / "b.ply", include_limited=True)
    assert included["frames_used"] == [0, 1, 2]


def test_invalid_package_is_rejected_before_conversion(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    (package / "frames.jsonl").write_text("{}\n")
    with pytest.raises(CaptureError):
        _convert(package, tmp_path / "x.ply")
    assert not (tmp_path / "x.ply").exists()


def test_ply_header_declares_metric_world_frame(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _convert(package, tmp_path / "c.ply")
    header, rows = _read_ply(tmp_path / "c.ply")
    assert header[1] == "format binary_little_endian 1.0"
    assert "comment frame=ARKit world, units=meters" in header
    assert all(math.isfinite(v) for r in rows for v in r[:3])


def test_cli_requires_explicit_confidence_choice(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    base = [sys.executable, str(SCRIPT), str(package), "--output", "o.ply"]
    missing = subprocess.run(
        base, capture_output=True, text=True, check=False, cwd=tmp_path, env=env
    )
    assert missing.returncode == 2
    ok = subprocess.run(
        [*base, "--min-confidence", "medium", "--every", "2"],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
        env=env,
    )
    assert ok.returncode == 0, ok.stdout + ok.stderr
    assert json.loads(ok.stdout)["frames_used"] == [0, 2]
    assert (tmp_path / "o.ply").is_file()


def test_output_inside_package_refused(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    with pytest.raises(CaptureError, match="inside the capture package"):
        _convert(package, package / "cloud.ply")
