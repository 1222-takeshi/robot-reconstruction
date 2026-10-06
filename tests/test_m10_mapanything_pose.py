from __future__ import annotations

import ast
import json
import random
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import m10_common as common
from scripts import m10_evaluate as evaluator
from scripts import m10_mapanything as m06
from scripts import m10_mapanything_pose as adapter

DATASETS = Path("results/m10/datasets")


def _rot(axis: str, degrees: float) -> np.ndarray:
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    return {
        "x": np.array([[1, 0, 0], [0, c, -s], [0, s, c]]),
        "y": np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]),
        "z": np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]),
    }[axis]


def _trajectory(n: int = 32) -> np.ndarray:
    """Synthetic ARKit orbit: cameras on a 0.6 m circle looking at the origin."""
    poses = []
    for i in range(n):
        yaw = 360.0 * i / n
        pose = np.eye(4)
        pose[:3, :3] = _rot("y", yaw) @ _rot("x", -20.0)
        # ARKit looks along -Z: camera centre = +Z axis * radius from target.
        pose[:3, 3] = pose[:3, :3] @ np.array([0.0, 0.0, 0.6]) + [0.1, -0.4, -0.3]
        poses.append(pose)
    return np.stack(poses)


class FakeTorch:
    bool = np.bool_

    @staticmethod
    def from_numpy(value):
        return value

    @staticmethod
    def ones(n, dtype=None):
        return np.ones(n, dtype=dtype)


def _rgb_views(n: int = 32) -> list[dict]:
    return [
        {
            "img": np.zeros((1, 3, 392, 518), np.float32),
            "data_norm_type": ["dinov2"],
            "idx": [i],
        }
        for i in range(n)
    ]


def _m06_infer_kwargs() -> dict:
    tree = ast.parse(Path(m06.__file__).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "infer"
        ):
            return {k.arg: ast.literal_eval(k.value) for k in node.keywords}
    raise AssertionError("M10-06 infer call not found")


def test_only_pose_flags_differ_from_m10_06_infer_call():
    assert adapter.M06_INFER_KWARGS == _m06_infer_kwargs()
    changed = {
        k
        for k in adapter.INFER_KWARGS
        if adapter.INFER_KWARGS[k] != adapter.M06_INFER_KWARGS[k]
    }
    assert changed == {"ignore_pose_inputs", "ignore_pose_scale_inputs"}
    assert adapter.INFER_KWARGS["ignore_pose_inputs"] is False
    assert adapter.INFER_KWARGS["ignore_pose_scale_inputs"] is False
    assert adapter.INFER_KWARGS["ignore_calibration_inputs"] is True
    assert adapter.INFER_KWARGS["ignore_depth_inputs"] is True
    assert adapter.INFER_KWARGS["ignore_depth_scale_inputs"] is True
    assert set(adapter.INFER_KWARGS) == set(adapter.M06_INFER_KWARGS)


def test_protocol_freezes_flags_tier_scale_class_and_hash():
    config = adapter.protocol_config()
    assert common.sha256_file(adapter.PROTOCOL) == adapter.PROTOCOL_SHA256
    for key in (
        "ignore_calibration_inputs",
        "ignore_depth_inputs",
        "ignore_pose_inputs",
        "ignore_depth_scale_inputs",
        "ignore_pose_scale_inputs",
    ):
        assert config["inference"][key] is adapter.INFER_KWARGS[key]
    assert config["inference"]["is_metric_scale"] is True
    assert config["export"]["scale_class"] == "METRIC_PRIOR_ASSISTED"
    assert config["tier"]["frames"] == adapter.FRAMES == 32
    frozen = common.load_json(common.FROZEN_PATH)
    for capture in adapter.CAPTURES:
        tier = frozen["captures"][capture]["view_selection"]["tiers"]["medium"]
        assert config["tier"]["frame_indices"][capture] == sorted(tier["frame_indices"])
        assert (
            config["pose_input"]["poses_sha256"][capture]
            == frozen["captures"][capture]["poses_sha256"]
        )
    m10_06 = common.load_json(Path(config["paired_reference"]["protocol"]))
    assert (
        m10_06["filter"]["edge_normal_threshold"]
        == config["filter"]["edge_normal_threshold"]
    )
    assert (
        m10_06["filter"]["edge_depth_threshold"]
        == config["filter"]["edge_depth_threshold"]
    )
    for key in ("memory_efficient_inference", "minibatch_size", "amp_dtype", "seed"):
        assert m10_06["inference"][key] == config["inference"][key]
    assert m10_06["upstream"]["commit"] == config["upstream"]["commit"]
    assert m10_06["checkpoint"]["sha256"] == config["checkpoint"]["sha256"]
    assert m10_06["dino"]["commit"] == config["dino"]["commit"]
    assert m10_06["environment"]["path"] == config["environment"]["path"]


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda p: p.__setitem__((0, 0, 0), np.nan), "finite"),
        (lambda p: p.__setitem__((0, 3, 0), 0.5), "homogeneous"),
        (lambda p: p.__setitem__((0, 0, 0), 1.01), "orthonormal"),
        (lambda p: p.__setitem__((0, slice(0, 3), 0), -p[0, :3, 0]), "determinant"),
    ],
)
def test_pose_validation_is_fail_closed(mutate, message):
    poses = _trajectory(2)
    mutate(poses)
    with pytest.raises(ValueError, match=message):
        adapter.validate_c2w(poses)
    with pytest.raises(ValueError, match="shape"):
        adapter.validate_c2w(np.zeros((2, 3, 4)))


def test_conversion_keeps_centre_and_metric_scale_and_flips_camera_axes():
    arkit = _trajectory()
    opencv = adapter.arkit_to_mapanything(arkit)
    assert np.array_equal(opencv[:, :3, 3], arkit[:, :3, 3])
    assert np.array_equal(opencv[:, :3, 0], arkit[:, :3, 0])
    assert np.array_equal(opencv[:, :3, 1], -arkit[:, :3, 1])
    assert np.array_equal(opencv[:, :3, 2], -arkit[:, :3, 2])
    assert np.allclose(np.linalg.det(opencv[:, :3, :3]), 1.0)


def test_synthetic_trajectory_detects_w2c_double_flip_and_normalisation():
    arkit = _trajectory()
    target = np.array([0.1, -0.4, -0.3])
    opencv = adapter.arkit_to_mapanything(arkit)
    # OpenCV +Z must look at the orbit target from the true camera centre.
    to_target = target - opencv[:, :3, 3]
    to_target /= np.linalg.norm(to_target, axis=1, keepdims=True)
    assert np.allclose(np.einsum("ij,ij->i", opencv[:, :3, 2], to_target), 1.0)
    radius = np.linalg.norm(opencv[:, :3, 3] - target, axis=1)
    assert np.allclose(radius, 0.6)
    w2c = np.stack([common.invert_rigid(p) for p in opencv])
    assert not np.allclose(w2c[:, :3, 3], arkit[:, :3, 3])
    double = np.stack([p @ common.ARKIT_TO_OPENCV_CAMERA for p in opencv])
    assert np.array_equal(double, arkit)
    assert not np.allclose(np.einsum("ij,ij->i", double[:, :3, 2], to_target), 1.0)
    norm = np.linalg.norm(arkit[:, :3, 3], axis=1).mean()
    assert not np.allclose(arkit[:, :3, 3] / norm, opencv[:, :3, 3])


def _pose_dataset(tmp_path, monkeypatch, frames, indices, *, duplicate=False):
    root = tmp_path / "datasets"
    (root / "capture-a" / "poses").mkdir(parents=True)
    lines = [
        json.dumps({"frame_index": i, "camera_transform": frames[i].tolist()})
        for i in sorted(frames)
    ]
    if duplicate:
        lines.append(lines[0])
    path = root / "capture-a" / "poses" / "poses.jsonl"
    path.write_text("\n".join(lines) + "\n")
    digest = common.sha256_file(path)
    frozen = tmp_path / "frozen.json"
    frozen.write_text(json.dumps({"captures": {"capture-a": {"poses_sha256": digest}}}))
    monkeypatch.setattr(common, "FROZEN_PATH", frozen)
    config = {
        "tier": {"frame_indices": {"capture-a": indices}},
        "pose_input": {"poses_sha256": {"capture-a": digest}},
    }
    return root, config


def test_arkit_loader_requires_exact_membership_order_and_hash(tmp_path, monkeypatch):
    poses = _trajectory(4)
    frames = {i * 10: poses[i] for i in range(4)}
    root, config = _pose_dataset(tmp_path, monkeypatch, frames, [0, 10, 30])
    loaded = adapter.load_arkit_poses(root, "capture-a", [0, 10, 30], config)
    assert np.array_equal(loaded, poses[[0, 1, 3]])
    with pytest.raises(ValueError, match="membership/order"):
        adapter.load_arkit_poses(root, "capture-a", [10, 0, 30], config)
    config["tier"]["frame_indices"]["capture-a"] = [0, 10, 40]
    with pytest.raises(ValueError, match="lack ARKit pose"):
        adapter.load_arkit_poses(root, "capture-a", [0, 10, 40], config)
    config["pose_input"]["poses_sha256"]["capture-a"] = "0" * 64
    with pytest.raises(ValueError, match="differ from frozen"):
        adapter.load_arkit_poses(root, "capture-a", [0, 10, 40], config)
    with pytest.raises(ValueError, match="unknown capture"):
        adapter.load_arkit_poses(root, "capture-c", [0], config)


def test_arkit_loader_rejects_duplicate_pose(tmp_path, monkeypatch):
    poses = _trajectory(2)
    root, config = _pose_dataset(
        tmp_path, monkeypatch, {0: poses[0], 1: poses[1]}, [0, 1], duplicate=True
    )
    with pytest.raises(ValueError, match="duplicate"):
        adapter.load_arkit_poses(root, "capture-a", [0, 1], config)


@pytest.mark.skipif(not DATASETS.is_dir(), reason="canonical M10 datasets absent")
def test_real_frozen_poses_are_separate_per_capture_and_unchanged_centres():
    config = adapter.protocol_config()
    loaded = {}
    for capture in adapter.CAPTURES:
        indices = config["tier"]["frame_indices"][capture]
        arkit = adapter.load_arkit_poses(DATASETS, capture, indices, config)
        opencv = adapter.arkit_to_mapanything(arkit)
        assert arkit.shape == (32, 4, 4)
        assert np.array_equal(opencv[:, :3, 3], arkit[:, :3, 3])
        loaded[capture] = arkit
    assert not np.array_equal(loaded["capture-a"], loaded["capture-b"])
    with pytest.raises(ValueError, match="membership/order"):
        adapter.load_arkit_poses(
            DATASETS,
            "capture-b",
            config["tier"]["frame_indices"]["capture-a"],
            config,
        )


def test_pose_views_add_only_metric_pose_and_keep_translation_scale():
    opencv = adapter.arkit_to_mapanything(_trajectory())
    views = adapter.pose_conditioned_views(_rgb_views(), opencv, FakeTorch)
    for i, view in enumerate(views):
        assert set(view) == {
            "img",
            "data_norm_type",
            "idx",
            "camera_poses",
            "is_metric_scale",
        }
        assert view["camera_poses"].shape == (1, 4, 4)
        assert view["camera_poses"].dtype == np.float32
        assert np.array_equal(
            view["camera_poses"][0, :3, 3], opencv[i, :3, 3].astype(np.float32)
        )
        assert view["is_metric_scale"].tolist() == [True]
    for key in ("intrinsics", "ray_directions", "depth_z"):
        bad = _rgb_views()
        bad[3][key] = np.eye(3)
        with pytest.raises(ValueError, match="non-RGB"):
            adapter.pose_conditioned_views(bad, opencv, FakeTorch)
    with pytest.raises(ValueError, match="count"):
        adapter.pose_conditioned_views(_rgb_views(31), opencv[:31], FakeTorch)


def test_export_never_reapplies_metric_scale_or_copies_input_pose(tmp_path):
    arkit = _trajectory(2)
    opencv = adapter.arkit_to_mapanything(arkit)
    native_pose = np.eye(4, dtype=np.float32)
    native_pose[:3, 3] = [0.2, 0.0, 0.0]
    pts = np.array([[[[1.0, 2.0, 3.0]]]], np.float32)
    predictions = [
        {
            "pts3d": pts,
            "mask": np.array([[[[True]]]]),
            "metric_scaling_factor": np.array([2.0], np.float32),
            "camera_poses": native_pose[None],
        }
        for _ in range(2)
    ]
    out = tmp_path / "out"
    out.mkdir()
    retained, hashes = adapter.save_outputs(out, predictions, [5, 9], arkit, opencv)
    assert retained == 2
    from scripts.m10_evaluate import read_ply, read_poses

    assert np.array_equal(read_ply(out / "dense.ply")["vertices"], [[1, 2, 3]] * 2)
    poses = read_poses(out / "poses.jsonl")
    assert np.allclose(poses[5], native_pose @ m06.AXIS)
    assert not np.allclose(poses[5], arkit[0])
    assert np.array_equal(
        np.load(out / "view-000009" / "input_arkit_camera_to_world.npy"), arkit[1]
    )
    assert np.array_equal(
        np.load(out / "view-000009" / "input_opencv_camera_to_world.npy"), opencv[1]
    )
    assert "view-000005/input_opencv_camera_to_world.npy" in hashes


def test_candidate_manifest_is_metric_prior_assisted_and_schema_valid():
    frozen = common.load_json(common.FROZEN_PATH)
    ids = frozen["captures"]["capture-a"]["view_selection"]["tiers"]["medium"][
        "frame_indices"
    ]
    artifacts = {name: {"unavailable": "test"} for name in evaluator.ARTIFACTS}
    artifacts["camera_poses"] = {"path": "poses.jsonl", "sha256": "0" * 64}
    manifest = adapter.candidate_manifest(
        SimpleNamespace(capture="capture-a", tier="medium", role="primary"),
        frozen,
        ids,
        {"wall_clock_s": 1, "peak_reserved_gib": 2},
        artifacts,
    )
    evaluator.validate_candidate(manifest, frozen)
    assert manifest["scale_class"] == "METRIC_PRIOR_ASSISTED"
    assert manifest["coordinate_frame"] == "CANDIDATE_LOCAL"
    assert manifest["candidate_id"] == (
        "A-candidate/mapanything-apache-arkit-pose/medium/primary"
    )


def test_single_smoke_then_four_ordered_canonical_runs(tmp_path):
    state = tmp_path / "state"
    with pytest.raises(RuntimeError, match="smoke"):
        adapter.reserve_canonical(
            state, capture="capture-a", role="primary", out=tmp_path / "x"
        )
    receipt = adapter.reserve_smoke(state)
    with pytest.raises(RuntimeError, match="already attempted"):
        adapter.reserve_smoke(state)
    adapter._write_exclusive(
        receipt.with_name("capture-a-medium-TERMINAL.json"), {"status": "SUCCESS"}
    )
    assert adapter.smoke_status(state) == "SUCCESS"
    with pytest.raises(RuntimeError, match="order"):
        adapter.reserve_canonical(
            state, capture="capture-b", role="primary", out=tmp_path / "b"
        )
    for i, (capture, role) in enumerate(adapter.ORDER):
        out = tmp_path / f"run{i}"
        start = adapter.reserve_canonical(state, capture=capture, role=role, out=out)
        if i == 1:
            with pytest.raises(RuntimeError, match="failed or unfinished"):
                adapter.reserve_canonical(
                    state, capture="capture-b", role="primary", out=tmp_path / "z"
                )
        adapter._write_exclusive(
            start.with_name(start.name.replace("RUNNING", "SUCCESS")),
            {**common.load_json(start), "status": "SUCCESS"},
        )
    with pytest.raises(RuntimeError, match="run count"):
        adapter.reserve_canonical(
            state, capture="capture-a", role="primary", out=tmp_path / "fifth"
        )


def test_failed_smoke_blocks_canonical(tmp_path):
    state = tmp_path / "state"
    receipt = adapter.reserve_smoke(state)
    adapter._write_exclusive(
        receipt.with_name("capture-a-medium-TERMINAL.json"),
        {"status": "SAFETY_LIMIT"},
    )
    with pytest.raises(RuntimeError, match="smoke"):
        adapter.reserve_canonical(
            state, capture="capture-a", role="primary", out=tmp_path / "x"
        )


def test_blind_preparation_hides_identity_and_hashes_mapping(tmp_path):
    from PIL import Image

    spec = {}
    for label in ("A", "B"):
        spec[label] = {}
        for identity in ("M10-08", "M10-06", "L0", "L1"):
            renders = tmp_path / "renders" / label / identity
            renders.mkdir(parents=True)
            for name in adapter.VIEW_RENDERS + adapter.SLICE_RENDERS:
                Image.new("RGBA", (600, 600), (1, 2, 3, 255)).save(renders / name)
            spec[label][identity] = str(renders)
    out = tmp_path / "anon"
    out.mkdir()
    with pytest.raises(ValueError, match="already exists"):
        adapter.prepare_blind(spec, out)
    out.rmdir()
    prep = adapter.prepare_blind(spec, out, random.Random(0))
    mapping_text = (out / "blind-private-mapping.json").read_text()
    assert prep["mapping_sha256"] == common.sha256_bytes(mapping_text.encode())
    private = json.loads(mapping_text)
    assert len(private["nonce"]) == 32
    mapping = private["mapping"]
    assert sorted(mapping) == [f"{c}{n:02d}" for c in "AB" for n in range(1, 5)]
    assert all(mapping[c].startswith(("M10", "L")) for c in mapping)
    assert len(prep["anonymous_sheets"]) == 16
    assert all("M10" not in p and "L0" not in p for p in prep["anonymous_sheets"])
    assert len(prep["source_render_hashes"]) == 80


def test_paired_diagnostics_stay_within_capture():
    result = {
        "capture": "capture-a",
        "candidate_id": "x",
        "scale_class": "METRIC_NATIVE",
        "evaluation_frame": {
            "pose_alignment_rms_m": 1.0,
            "rotation_residual_deg_median": 1.0,
            "scale_free_fitted_scale": 0.5,
        },
        "registered_views": 32,
        "input_views": 32,
        "metrics": {
            "roi_points": 3,
            "robot_band": {
                "sector_coverage_fraction": 0.9,
                "largest_component_fraction": 0.8,
                "isolated_voxel_fraction": 0.1,
            },
        },
    }
    log = {
        "metric_scaling_factor": [2.0, 2.0],
        "runtime": {
            "wall_clock_s": 1,
            "inference_s": 1,
            "peak_reserved_gib": 1,
            "peak_total_gpu_used_mib": 1,
        },
    }
    out = adapter.paired_diagnostics(result, result, log, log)
    assert out["m10_08"]["metric_scaling_factor"] == {
        "min": 2.0,
        "max": 2.0,
        "unique": 1,
    }
    with pytest.raises(ValueError, match="one capture"):
        adapter.paired_diagnostics(result, {**result, "capture": "capture-b"}, log, log)


def test_paired_invariants_change_only_pose_inputs_and_scale_class():
    result = adapter.paired_invariants(adapter.protocol_config())
    assert result["changed"] == [
        "camera_poses",
        "infer_kwargs.ignore_pose_inputs",
        "infer_kwargs.ignore_pose_scale_inputs",
        "scale_class",
    ]
    assert all(
        row["status"] == "UNCHANGED"
        for name, row in result["rows"].items()
        if name.startswith(("frames.", "checkpoint.", "filter.", "frozen_hash."))
    )


@pytest.mark.parametrize(
    "wrong",
    [
        lambda p: common.invert_rigid(p @ common.ARKIT_TO_OPENCV_CAMERA),
        lambda p: np.vstack(
            [
                np.hstack([p[:3, :3], p[:3, 3:] / 2.0]),
                [[0.0, 0.0, 0.0, 1.0]],
            ]
        ),
    ],
)
def test_injected_w2c_or_normalised_conversion_is_rejected(monkeypatch, wrong):
    monkeypatch.setattr(common, "arkit_c2w_to_opencv_c2w", wrong)
    with pytest.raises(ValueError, match="camera centres"):
        adapter.arkit_to_mapanything(_trajectory())
