from __future__ import annotations

import argparse
import json

import numpy as np
import pytest
from m10_fixtures import make_world

from scripts import m10_baseline as baseline
from scripts import m10_common as common
from scripts import m10_evaluate as ev
from scripts import m10_intake


def run(args):
    return baseline.run(args, ["test"])


def off_box(points):
    """Points away from the synthetic robot box (floor only, y = 0)."""
    far = (np.abs(points[:, 0]) > 0.08) | (np.abs(points[:, 2]) > 0.08)
    return far & (np.abs(points[:, 1]) < 0.02)


@pytest.fixture
def world(tmp_path, monkeypatch):
    world = make_world(tmp_path, monkeypatch)
    world["frozen_record"] = m10_intake.run(
        world["capture_dir"], world["out_root"], world["frozen"], True
    )
    return world


def _args(world, tmp_path, method="l0", capture="capture-a", tier="medium", **extra):
    return argparse.Namespace(
        method=method,
        capture=capture,
        tier=tier,
        variant=extra.get(
            "variant", "high-confidence-raw" if method == "l0" else "primary"
        ),
        datasets=world["out_root"],
        out=tmp_path / extra.get("name", f"{method}-{capture}-{tier}"),
        allow_dirty=True,
    )


def test_precommitted_config_is_valid_and_tsdf_values_are_checked(tmp_path):
    config = baseline.load_baseline_config()
    assert config["l1_tsdf"]["depth_stream"] == "depth_smoothed"
    assert config["l0_raw"]["min_confidence"] == 2
    for key, value in (
        ("voxel_length_m", 0),
        ("sdf_trunc_m", 0.001),
        ("max_depth_m", -1),
    ):
        bad = json.loads(json.dumps(config))
        bad["l1_tsdf"][key] = value
        path = tmp_path / f"{key}.json"
        path.write_text(json.dumps(bad))
        with pytest.raises(common.ContractError):
            baseline.load_baseline_config(path)


def test_l0_unprojects_metric_floor_with_confidence_filter(world):
    dataset = world["out_root"] / "capture-a"
    capture, frames = baseline.load_capture(dataset, "capture-a")
    records = baseline.tier_frames(capture, frames, "small")
    params = {
        "depth_stream": "depth_raw",
        "confidence_stream": "confidence_raw",
        "min_confidence": 2,
    }
    cloud, stats = baseline.l0_points(dataset, records, params)
    loose, _ = baseline.l0_points(dataset, records, {**params, "min_confidence": 0})
    assert stats["confidence_counts"]["low"] == 0
    assert 0 < stats["kept_points"] < len(loose["xyz"])
    assert set(cloud["confidence"].tolist()) == {2}
    floor = cloud["xyz"][off_box(cloud["xyz"])]
    assert len(floor) and np.allclose(floor[:, 1], 0.0, atol=1e-5)  # meters, y up
    assert sorted(set(cloud["frame_index"].tolist())) == [
        r["frame_index"] for r in records
    ]


def test_open3d_camera_matches_m9_projection():
    pytest.importorskip("open3d")
    from rrcapture_synthetic import pose

    record = {
        "camera_intrinsics": [[1358.0, 0, 962.0], [0, 1358.0, 719.0], [0, 0, 1]],
        "camera_transform": pose(30, -40, (0.3, 0.25, 0.2)),
        "rgb": {"width": 1920, "height": 1440},
    }
    intrinsic, extrinsic = baseline.open3d_camera(record, (192, 256))
    depth = np.full((192, 256), 0.4)
    world_points = common.backproject(
        depth,
        np.asarray(record["camera_intrinsics"]),
        (1920, 1440),
        np.asarray(record["camera_transform"]),
    )
    camera = (np.c_[world_points, np.ones(len(world_points))] @ extrinsic.T)[:, :3]
    k = intrinsic.intrinsic_matrix
    u = k[0, 0] * camera[:, 0] / camera[:, 2] + k[0, 2]
    v = k[1, 1] * camera[:, 1] / camera[:, 2] + k[1, 2]
    rows, cols = np.mgrid[0:192, 0:256]
    np.testing.assert_allclose(camera[:, 2], 0.4, atol=1e-9)  # +Z forward
    np.testing.assert_allclose(u, cols.ravel(), atol=1e-6)  # integer pixel centres
    np.testing.assert_allclose(v, rows.ravel(), atol=1e-6)


def test_malformed_depth_fails(world):
    dataset = world["out_root"] / "capture-a"
    _, frames = baseline.load_capture(dataset, "capture-a")
    path = dataset / "depth/raw/000000.f32"
    path.chmod(0o644)
    path.write_bytes(path.read_bytes()[:-4])
    with pytest.raises(common.ContractError, match="malformed depth"):
        baseline.read_depth(dataset, frames[0], "depth_raw", "confidence_raw")
    with pytest.raises(common.ContractError, match="hash mismatch"):
        baseline.load_capture(dataset, "capture-a")


def test_captures_cannot_be_swapped(world):
    with pytest.raises(common.ContractError, match="does not match frozen capture-a"):
        baseline.load_capture(world["out_root"] / "capture-b", "capture-a")


def test_l0_candidate_is_deterministic_metric_native_and_evaluates(world, tmp_path):
    first = run(_args(world, tmp_path, name="r1"))
    second = run(_args(world, tmp_path, name="r2"))
    cloud1, cloud2 = first.parent / "cloud.ply", second.parent / "cloud.ply"
    assert cloud1.read_bytes() == cloud2.read_bytes()
    manifest = json.loads(first.read_text())
    assert manifest["scale_class"] == "METRIC_NATIVE"
    assert manifest["coordinate_frame"] == "ARKIT_WORLD"
    assert (
        manifest["candidate_id"]
        == "A-candidate/arkit-lidar-raw/medium/high-confidence-raw"
    )
    assert manifest["artifacts"]["dense_points"]["sha256"] == common.sha256_file(cloud1)
    tier = world["frozen_record"]["captures"]["capture-a"]["view_selection"]["tiers"]
    assert manifest["input"]["frame_indices"] == tier["medium"]["frame_indices"]
    result = ev.evaluate(first, world["out_root"], tmp_path / "eval", render=False)
    assert result["evaluation_frame"]["pose_alignment_rms_m"] == 0.0
    assert result["evaluation_frame"]["fitted_scale"] == 1.0
    assert result["metrics"]["geometry_source"] == "dense_points"


def test_run_refuses_existing_output(world, tmp_path):
    args = _args(world, tmp_path)
    run(args)
    with pytest.raises(common.ContractError, match="already exists"):
        run(args)


def test_tsdf_fuses_floor_in_meters_and_is_deterministic(tmp_path, monkeypatch):
    pytest.importorskip("open3d")
    world = make_world(tmp_path, monkeypatch, depth_size=(64, 48))
    world["frozen_record"] = m10_intake.run(
        world["capture_dir"], world["out_root"], world["frozen"], True
    )
    first = run(_args(world, tmp_path, method="l1", tier="full", name="t1"))
    second = run(_args(world, tmp_path, method="l1", tier="full", name="t2"))
    mesh1, mesh2 = first.parent / "mesh.ply", second.parent / "mesh.ply"
    assert mesh1.read_bytes() == mesh2.read_bytes()
    mesh = ev.read_ply(mesh1)
    assert len(mesh["faces"]) > 0
    floor = mesh["vertices"][off_box(mesh["vertices"])]
    assert len(floor) and np.median(np.abs(floor[:, 1])) < 0.004  # one voxel
    manifest = json.loads(first.read_text())
    assert manifest["environment"]["parameters"]["voxel_length_m"] == 0.004
    assert manifest["artifacts"]["dense_points"] == {
        "unavailable": "TSDF product is the mesh"
    }
    result = ev.evaluate(first, world["out_root"], tmp_path / "eval", render=False)
    assert result["metrics"]["geometry_source"] == "mesh"


@pytest.mark.parametrize("tier", ["small", "medium", "large", "full"])
def test_every_frozen_tier_is_consumed_exactly(world, tmp_path, tier):
    path = run(_args(world, tmp_path, tier=tier))
    manifest = json.loads(path.read_text())
    frozen = world["frozen_record"]["captures"]["capture-a"]["view_selection"]
    expected = frozen["tiers"][tier]["frame_indices"]
    assert manifest["input"]["frame_indices"] == expected
    cloud = ev.read_ply(path.parent / "cloud.ply")["vertices"]
    assert len(cloud) > 0


def test_dirty_tree_and_unknown_variant_are_refused_without_output(
    world, tmp_path, monkeypatch
):
    args = _args(world, tmp_path, name="dirty")
    args.allow_dirty = False
    monkeypatch.setattr(baseline, "git_state", lambda: ("abc", True))
    with pytest.raises(common.ContractError, match="commit before"):
        run(args)
    assert not args.out.exists()
    args = _args(world, tmp_path, method="l1", variant="tuned", name="unknown")
    with pytest.raises(common.ContractError, match="unknown variant"):
        run(args)
    assert not args.out.exists()


def test_confidence_above_two_is_rejected(world):
    dataset = world["out_root"] / "capture-a"
    _, frames = baseline.load_capture(dataset, "capture-a")
    path = dataset / "confidence/raw/000000.u8"
    path.chmod(0o644)
    data = bytearray(path.read_bytes())
    data[0] = 3
    path.write_bytes(bytes(data))
    with pytest.raises(common.ContractError, match="confidence > 2"):
        baseline.read_depth(dataset, frames[0], "depth_raw", "confidence_raw")


def test_raw_depth_diagnostic_uses_raw_streams(world, tmp_path):
    pytest.importorskip("open3d")
    path = run(_args(world, tmp_path, method="l1", tier="small", variant="raw-depth"))
    manifest = json.loads(path.read_text())
    assert manifest["candidate_id"].endswith("/raw-depth")
    parameters = manifest["environment"]["parameters"]
    assert parameters["depth_stream"] == "depth_raw"
    assert parameters["confidence_stream"] == "confidence_raw"


def _slanted_plane_mesh(cx_shift_px: float):
    """Single-view TSDF of a plane whose depth varies with image x."""
    import open3d as o3d  # noqa: F401

    width, height, f = 64, 48, 20.0
    record = {
        "frame_index": 0,
        "camera_intrinsics": [[f, 0, 32.0], [0, f, 24.0], [0, 0, 1]],
        "camera_transform": np.eye(4).tolist(),
        "rgb": {"width": width, "height": height},
    }
    _, cols = np.mgrid[0:height, 0:width]
    x = (cols + 0.5 - 32.0) / f  # M9 pixel centres
    depth = (1.0 / (1.0 - 0.5 * x)).astype(np.float32)  # plane z_cam = 1 + 0.5 X
    confidence = np.full(depth.shape, 2, np.uint8)
    params = {
        "voxel_length_m": 0.004,
        "sdf_trunc_m": 0.016,
        "max_depth_m": 3.0,
        "min_confidence": 2,
    }
    shifted = dict(
        record, camera_intrinsics=[[f, 0, 32.0 + cx_shift_px], [0, f, 24.0], [0, 0, 1]]
    )
    volume = baseline.new_volume(params)
    baseline.integrate_frame(volume, depth, confidence, shifted, params)
    mesh = baseline.extract_mesh(volume)
    v = mesh["vertices"]
    depth_m = -v[:, 2]  # ARKit camera looks along -Z
    residual = np.abs(depth_m - (1.0 + 0.5 * v[:, 0]))
    return mesh, float(np.median(residual))


def test_open3d_half_pixel_convention_on_slanted_plane():
    """The -0.5 px shift is the residual minimum; +-0.5 px errors are worse.

    Measured single-view floor about 5 mm (TSDF bias); +-0.5 px about 10-11 mm.
    """
    pytest.importorskip("open3d")
    _, correct = _slanted_plane_mesh(0.0)
    assert correct < 0.006
    for shift in (0.5, -0.5):
        _, wrong = _slanted_plane_mesh(shift)
        assert wrong > 1.5 * correct


def test_tsdf_support_normals_face_the_cameras(tmp_path, monkeypatch):
    pytest.importorskip("open3d")
    world = make_world(tmp_path, monkeypatch, depth_size=(64, 48))
    m10_intake.run(world["capture_dir"], world["out_root"], world["frozen"], True)
    dataset = world["out_root"] / "capture-a"
    _, frames = baseline.load_capture(dataset, "capture-a")
    params = baseline.load_baseline_config()["l1_tsdf"]
    mesh = baseline.tsdf_mesh(dataset, frames, params)
    tri = mesh["vertices"][mesh["faces"]]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    floor = off_box(tri.mean(axis=1))
    assert normal[floor].sum(axis=0)[1] > 0  # floor seen from above -> +Y
