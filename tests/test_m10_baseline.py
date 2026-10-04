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
    params = {"depth_stream": "depth_raw", "min_confidence": 2}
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
        baseline.read_depth(dataset, frames[0], "depth_raw")
    with pytest.raises(common.ContractError, match="hash mismatch"):
        baseline.load_capture(dataset, "capture-a")


def test_captures_cannot_be_swapped(world):
    with pytest.raises(common.ContractError, match="does not match frozen capture-a"):
        baseline.load_capture(world["out_root"] / "capture-b", "capture-a")


def test_l0_candidate_is_deterministic_metric_native_and_evaluates(world, tmp_path):
    first = baseline.run(_args(world, tmp_path, name="r1"))
    second = baseline.run(_args(world, tmp_path, name="r2"))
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
    baseline.run(args)
    with pytest.raises(common.ContractError, match="already exists"):
        baseline.run(args)


def test_tsdf_fuses_floor_in_meters_and_is_deterministic(tmp_path, monkeypatch):
    pytest.importorskip("open3d")
    world = make_world(tmp_path, monkeypatch, depth_size=(64, 48))
    world["frozen_record"] = m10_intake.run(
        world["capture_dir"], world["out_root"], world["frozen"], True
    )
    first = baseline.run(_args(world, tmp_path, method="l1", tier="full", name="t1"))
    second = baseline.run(_args(world, tmp_path, method="l1", tier="full", name="t2"))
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
