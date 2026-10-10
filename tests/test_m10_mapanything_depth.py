from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import m10_common as common
from scripts import m10_evaluate as evaluator
from scripts import m10_mapanything as m06
from scripts import m10_mapanything_depth as adapter
from scripts import m10_mapanything_intrinsics as m09
from scripts import m10_mapanything_pose as m08

DATASETS = Path("results/m10/datasets")
HAS_MAPANYTHING = importlib.util.find_spec("mapanything") is not None
K_A0 = np.array([[1358.4253, 0, 962.35864], [0, 1358.4253, 719.2078], [0, 0, 1]])


def _processed_k(k_arkit=K_A0):
    return m09.official_k_transform(m09.arkit_k_to_opencv(k_arkit))[0]


def test_only_depth_flags_differ_from_m10_09():
    changed = {
        k
        for k in adapter.INFER_KWARGS
        if adapter.INFER_KWARGS[k] != m09.INFER_KWARGS[k]
    }
    assert changed == {"ignore_depth_inputs", "ignore_depth_scale_inputs"}
    for key in ("ignore_depth_inputs", "ignore_depth_scale_inputs"):
        assert adapter.INFER_KWARGS[key] is False
    for key in (
        "ignore_calibration_inputs",
        "ignore_pose_inputs",
        "ignore_pose_scale_inputs",
    ):
        assert adapter.INFER_KWARGS[key] is False
    config = adapter.protocol_config()
    for key, value in adapter.INFER_KWARGS.items():
        if key.startswith("ignore_"):
            assert config["inference"][key] is value
    assert config["inference"]["is_metric_scale"] is True


def test_protocol_freezes_scale_class_and_unchanged_blocks():
    config = adapter.protocol_config()
    ref = common.load_json(Path(config["paired_reference"]["protocol"]))
    assert common.sha256_file(adapter.PROTOCOL) == adapter.PROTOCOL_SHA256
    assert config["export"]["scale_class"] == "METRIC_PRIOR_ASSISTED"
    for key in ("tier", "pose_input", "intrinsics_input", "filter", "preprocessing"):
        assert config[key] == ref[key]
    assert config["depth_input"]["interpolation"].startswith("nearest-neighbour")
    for name in ("scripts/m10_evaluate.py", "configs/m10-gate3-baselines-v1.json"):
        assert config["frozen_hashes"][name] == common.sha256_file(Path(name))


def test_paired_invariants_change_only_depth():
    result = adapter.paired_invariants(adapter.protocol_config())
    assert result["changed"] == [
        "depth_z",
        "infer_kwargs.ignore_depth_inputs",
        "infer_kwargs.ignore_depth_scale_inputs",
        "inference.ignore_depth_inputs",
        "inference.ignore_depth_scale_inputs",
        "view_keys",
    ]


def test_coordinate_map_matches_independent_ray_derivation_on_real_k():
    kp = _processed_k()
    xr, yr = adapter.depth_source_coordinates_from_rays(K_A0, kp)
    xc, yc = adapter.depth_source_coordinates()
    assert np.abs(xr - xc).max() < adapter.DEPTH_COORD_ATOL
    assert np.abs(yr - yc).max() < adapter.DEPTH_COORD_ATOL


def test_known_pixels_map_to_the_expected_depth_cells():
    rows, cols = adapter.depth_source_indices()
    assert rows.shape == (392,) and cols.shape == (518,)
    assert cols[0] == 1 and cols[-1] == 254 and rows[0] == 0 and rows[-1] == 191
    # image centre of the processed grid lands near the depth centre
    assert abs(cols[259] - 128) <= 1 and abs(rows[196] - 96) <= 1
    assert np.all(np.diff(cols) >= 0) and np.all(np.diff(rows) >= 0)


def _ramp():
    """Asymmetric depth: value encodes (row, col) so any flip/shift is visible."""
    rows, cols = np.mgrid[0:192, 0:256]
    return (1.0 + rows * 0.01 + cols * 0.0001).astype(np.float32)


def test_sampler_detects_flip_mirror_transpose_and_half_pixel_errors():
    raw = _ramp()
    sampled, _ = adapter.sample_depth(raw)
    rows, cols = adapter.depth_source_indices()
    assert np.array_equal(sampled, raw[np.ix_(rows, cols)])
    assert not np.array_equal(sampled, raw[np.ix_(191 - rows, cols)])  # vertical flip
    assert not np.array_equal(sampled, raw[np.ix_(rows, 255 - cols)])  # mirror
    wrong_wh = np.asarray(
        __import__("PIL.Image", fromlist=["Image"]).fromarray(raw).resize((518, 392))
    )
    assert not np.array_equal(sampled, wrong_wh)  # generic resize heuristic differs
    x, y = adapter.depth_source_coordinates()
    shifted = np.ix_(
        np.floor(y + 0.5).astype(int).clip(0, 191),
        np.floor(x + 0.5).astype(int).clip(0, 255),
    )
    assert not np.array_equal(sampled, raw[shifted])  # half-pixel error
    left = 2
    scale = m09.official_k_transform(np.eye(3))[1]["scale_final"]
    bad_x = (np.arange(518) + 0.5 + left + 4 + 0.333) / scale * 256 / 1920  # crop error
    assert not np.array_equal(cols, np.floor(bad_x).astype(int))
    with pytest.raises(ValueError, match="dimensions"):
        adapter.sample_depth(raw.T)


def test_invalid_depth_becomes_zero_not_nan():
    raw = _ramp()
    raw[10, 20] = np.nan
    raw[11, 21] = np.inf
    raw[12, 22] = -1.0
    raw[13, 23] = 0.0
    sampled, stats = adapter.sample_depth(raw)
    assert np.isfinite(sampled).all() and (sampled >= 0).all()
    assert stats["source_nonfinite"] == 2 and stats["source_zero_or_negative"] == 2
    assert stats["invalid_fraction"] > 0


def test_z_depth_is_passed_unconverted_and_double_conversion_is_detectable():
    raw = np.full((192, 256), 2.0, np.float32)
    sampled, _ = adapter.sample_depth(raw)
    assert np.array_equal(sampled, np.full((392, 518), 2.0, np.float32))
    kp = _processed_k()
    u, v = np.meshgrid(np.arange(518), np.arange(392))
    factor = np.sqrt(
        1 + ((u - kp[0, 2]) / kp[0, 0]) ** 2 + ((v - kp[1, 2]) / kp[1, 1]) ** 2
    )
    assert factor.max() > 1.3  # a pre-converted range would differ by >30 % at corners
    assert not np.allclose(sampled * factor, sampled)


def _fake_alignment(raw, k=K_A0, c2w=None):
    c2w = np.eye(4) if c2w is None else c2w
    kp = _processed_k(k)
    return adapter.alignment_report(raw, k, kp, c2w)


def test_alignment_report_passes_on_correct_adapter_and_catches_errors(monkeypatch):
    raw = (1.0 + _ramp() * 0.5).astype(np.float32)
    pose = np.eye(4)
    pose[:3, 3] = [0.3, -0.2, 0.5]
    report = _fake_alignment(raw, c2w=pose)
    adapter.validate_alignment(report)
    assert report["z_exact"] and report["lateral_rel_max"] < adapter.LATERAL_REL_MAX
    assert 0.9 < report["source_coverage_fraction"] <= 1.0
    # processed K used with the wrong (unprocessed) principal point -> detected
    bad_k = _processed_k().copy()
    bad_k[0, 2] += 3.0
    bad = adapter.alignment_report(raw, K_A0, bad_k, pose)
    with pytest.raises(ValueError):
        adapter.validate_alignment(bad)
    # mirrored sampler -> detected
    rows, cols = adapter.depth_source_indices()
    monkeypatch.setattr(
        adapter, "depth_source_indices", lambda *a, **k: (rows, 255 - cols)
    )
    with pytest.raises(ValueError):
        adapter.validate_alignment(_fake_alignment(raw, c2w=pose))


class FakeTorch:
    bool = np.bool_

    @staticmethod
    def from_numpy(value):
        return value

    @staticmethod
    def ones(n, dtype=None):
        return np.ones(n, dtype=dtype)


def _calibrated_views(n=32):
    rgb = [
        {
            "img": np.zeros((1, 3, 392, 518), np.float32),
            "data_norm_type": ["dinov2"],
            "idx": [i],
        }
        for i in range(n)
    ]
    posed = (
        m08.pose_conditioned_views(
            rgb, np.repeat(np.eye(4)[None], n, axis=0), FakeTorch
        )
        if n == 32
        else []
    )
    k = np.repeat(_processed_k()[None], 32, axis=0)
    return m09.calibrated_views(posed, k, FakeTorch)


def test_depth_views_add_only_depth_z_with_batch_hw_shape():
    sampled = np.stack([adapter.sample_depth(_ramp())[0]] * 32)
    views = adapter.depth_views(_calibrated_views(), sampled, FakeTorch)
    for view in views:
        assert set(view) == {
            "img",
            "data_norm_type",
            "idx",
            "camera_poses",
            "is_metric_scale",
            "intrinsics",
            "depth_z",
        }
        assert (
            view["depth_z"].shape == (1, 392, 518)
            and view["depth_z"].dtype == np.float32
        )
        assert view["is_metric_scale"].tolist() == [True]
    with pytest.raises(ValueError, match="processed pixel grid"):
        adapter.depth_views(_calibrated_views(), sampled[:, :, :-1], FakeTorch)
    with pytest.raises(ValueError, match="count"):
        adapter.depth_views(_calibrated_views(), sampled[:31], FakeTorch)
    for key in ("ray_directions", "depth_along_ray"):
        bad = _calibrated_views()
        bad[2][key] = np.zeros(3)
        with pytest.raises(ValueError, match="M10-09"):
            adapter.depth_views(bad, sampled, FakeTorch)


@pytest.mark.skipif(not HAS_MAPANYTHING, reason="pinned MapAnything not importable")
def test_pinned_preprocess_accepts_bhw_depth_and_converts_z_to_range():
    import torch
    from mapanything.utils.inference import preprocess_input_views_for_inference

    kp = torch.tensor(_processed_k(), dtype=torch.float32)[None]
    z = torch.full((1, 392, 518), 2.0)
    out = preprocess_input_views_for_inference(
        [{"img": torch.zeros(1, 3, 392, 518), "intrinsics": kp, "depth_z": z}]
    )[0]
    assert tuple(out["depth_along_ray"].shape) == (1, 392, 518, 1)
    assert float(out["depth_along_ray"][0, 196, 259, 0]) == pytest.approx(2.0, rel=1e-3)
    assert float(out["depth_along_ray"].max()) > 2.5
    with pytest.raises(RuntimeError):
        preprocess_input_views_for_inference(
            [
                {
                    "img": torch.zeros(1, 3, 392, 518),
                    "intrinsics": kp,
                    "depth_z": z[..., None],
                }
            ]
        )


def _dataset(tmp_path, monkeypatch, *, tamper=None):
    root = tmp_path / "datasets"
    (root / "capture-a" / "depth" / "raw").mkdir(parents=True)
    files, poses = {}, []
    for i in range(3):
        data = (np.full((192, 256), 1.0 + i, "<f4")).tobytes()
        (root / "capture-a" / "depth" / "raw" / f"{i:06d}.f32").write_bytes(data)
        files[f"depth/raw/{i:06d}.f32"] = {"sha256": common.sha256_bytes(data)}
        files[f"rgb/{i:06d}.jpg"] = {"sha256": "0" * 64}
        poses.append(
            {
                "frame_index": i,
                "sample_index": i if tamper != "sample" else i + 1,
                "ar_timestamp": 1.0 + i,
            }
        )
    (root / "capture-a" / "poses").mkdir()
    (root / "capture-a" / "poses" / "poses.jsonl").write_text(
        "\n".join(json.dumps(p) for p in poses) + "\n"
    )
    (root / "capture-a" / "manifest.json").write_text(
        json.dumps({"identity": {"session_uuid": "s"}, "files": files})
    )
    frozen = tmp_path / "frozen.json"
    wh = [1920, 1440] if tamper != "rgb" else [1280, 960]
    frozen.write_text(
        json.dumps(
            {
                "captures": {
                    "capture-a": {
                        "session_uuid": "s",
                        "depth_resolution": [256, 192],
                        "rgb_resolution": wh,
                    }
                }
            }
        )
    )
    monkeypatch.setattr(common, "FROZEN_PATH", frozen)
    return root


def test_raw_depth_loader_is_hash_checked_and_fail_closed(tmp_path, monkeypatch):
    root = _dataset(tmp_path, monkeypatch)
    arrays, provenance = adapter.load_raw_depth(root, "capture-a", [0, 1, 2], {})
    assert arrays.shape == (3, 192, 256) and arrays[2, 0, 0] == 3.0
    assert [p["frame_index"] for p in provenance] == [0, 1, 2]
    assert all(len(p["depth_sha256"]) == 64 for p in provenance)
    with pytest.raises(ValueError, match="missing"):
        adapter.load_raw_depth(root, "capture-a", [0, 5], {})
    (root / "capture-a" / "depth" / "raw" / "000001.f32").write_bytes(b"\0" * 8)
    with pytest.raises(ValueError, match="hash mismatch"):
        adapter.load_raw_depth(root, "capture-a", [1], {})
    root = _dataset(tmp_path / "b", monkeypatch, tamper="sample")
    with pytest.raises(ValueError, match="association"):
        adapter.load_raw_depth(root, "capture-a", [0], {})
    root = _dataset(tmp_path / "c", monkeypatch, tamper="rgb")
    with pytest.raises(ValueError, match="identity or dimensions"):
        adapter.load_raw_depth(root, "capture-a", [0], {})


@pytest.mark.skipif(not DATASETS.is_dir(), reason="canonical M10 datasets absent")
def test_real_depth_is_valid_aligned_and_not_mixed_between_captures():
    config = adapter.protocol_config()
    for capture in adapter.CAPTURES:
        indices = config["tier"]["frame_indices"][capture]
        raw, provenance = adapter.load_raw_depth(DATASETS, capture, indices, config)
        assert (
            raw.shape == (32, 192, 256) and np.isfinite(raw).all() and (raw > 0).all()
        )
        assert [p["frame_index"] for p in provenance] == indices
        arkit_k, _ = m09.load_arkit_intrinsics(DATASETS, capture, indices, config)
        poses = m08.load_arkit_poses(DATASETS, capture, indices, config)
        for j in (0, 15, 31):
            report = adapter.alignment_report(
                raw[j], arkit_k[j], _processed_k(arkit_k[j]), poses[j]
            )
            adapter.validate_alignment(report)
    with pytest.raises(ValueError, match="identity|hash|missing"):
        adapter.load_raw_depth(
            DATASETS, "capture-b", config["tier"]["frame_indices"]["capture-a"], config
        )


def test_export_records_input_depth_next_to_native_outputs(tmp_path):
    pose = np.eye(4)
    predictions = [
        {
            "pts3d": np.array([[[[1.0, 2.0, 3.0]]]], np.float32),
            "mask": np.array([[[[True]]]]),
            "metric_scaling_factor": np.array([3.0], np.float32),
            "camera_poses": np.eye(4, dtype=np.float32)[None],
        }
    ]
    k = K_A0[None]
    inputs = {
        "arkit_c2w": pose[None],
        "opencv_c2w": pose[None],
        "arkit_k": k,
        "opencv_k": k - 0.5,
        "processed_k": _processed_k()[None],
        "sampled_depth": np.full((1, 392, 518), 2.0, np.float32),
    }
    out = tmp_path / "out"
    out.mkdir()
    retained, hashes = adapter.save_outputs(out, predictions, [7], inputs)
    assert retained == 1
    assert np.array_equal(
        evaluator.read_ply(out / "dense.ply")["vertices"], [[1, 2, 3]]
    )
    assert "view-000007/input_depth_z_processed.npy" in hashes


def test_candidate_manifest_schema_and_scale_class():
    frozen = common.load_json(common.FROZEN_PATH)
    ids = frozen["captures"]["capture-b"]["view_selection"]["tiers"]["medium"][
        "frame_indices"
    ]
    artifacts = {name: {"unavailable": "test"} for name in evaluator.ARTIFACTS}
    artifacts["camera_poses"] = {"path": "poses.jsonl", "sha256": "0" * 64}
    manifest = adapter.candidate_manifest(
        SimpleNamespace(capture="capture-b", tier="medium", role="rerun"),
        frozen,
        ids,
        {"wall_clock_s": 1, "peak_reserved_gib": 2},
        artifacts,
    )
    evaluator.validate_candidate(manifest, frozen)
    assert manifest["scale_class"] == "METRIC_PRIOR_ASSISTED"
    assert manifest["candidate_id"].startswith(
        "B-candidate/mapanything-apache-arkit-pose-intrinsics-depth/"
    )


def test_single_smoke_then_exactly_four_ordered_canonical_runs(tmp_path):
    state = tmp_path / "state"
    with pytest.raises(RuntimeError, match="smoke"):
        adapter.reserve_canonical(
            state, capture="capture-a", role="primary", out=tmp_path / "x"
        )
    receipt = adapter.reserve_smoke(state)
    assert common.load_json(receipt)["protocol_sha256"] == adapter.PROTOCOL_SHA256
    with pytest.raises(RuntimeError, match="already attempted"):
        adapter.reserve_smoke(state)
    adapter._write_exclusive(
        receipt.with_name("capture-a-medium-TERMINAL.json"), {"status": "SUCCESS"}
    )
    for i, (capture, role) in enumerate(adapter.ORDER):
        start = adapter.reserve_canonical(
            state, capture=capture, role=role, out=tmp_path / f"r{i}"
        )
        adapter._write_exclusive(
            start.with_name(start.name.replace("RUNNING", "SUCCESS")),
            {**common.load_json(start), "status": "SUCCESS"},
        )
    with pytest.raises(RuntimeError, match="run count"):
        adapter.reserve_canonical(
            state, capture="capture-a", role="primary", out=tmp_path / "x5"
        )


def test_predicted_depth_behavior_reads_only_saved_arrays(tmp_path):
    view = tmp_path / "view-000001"
    view.mkdir()
    np.save(view / "input_depth_z_processed.npy", np.full((392, 518), 2.0, np.float32))
    np.save(view / "depth_z.npy", np.full((1, 392, 518, 1), 2.2, np.float32))
    out = adapter.predicted_depth_behavior(tmp_path)
    assert out["views"] == 1 and out["relative_abs_diff_median"] == pytest.approx(
        0.1, rel=1e-3
    )
    assert adapter.predicted_depth_behavior(tmp_path / "none") == {"views": 0}


def test_reproducibility_comparator_is_the_frozen_m10_06_one(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for root in (a, b):
        root.mkdir()
        np.save(root / "pts3d.npy", np.ones((2, 3), np.float32))
        (root / "poses.jsonl").write_text(
            json.dumps({"frame_index": 0, "camera_to_world": np.eye(4).tolist()}) + "\n"
        )
        m06.write_ply(root / "dense.ply", np.array([[0, 0, 0], [1, 1, 1]], np.float32))
    assert m06.compare_native(a, b)["byte_identical"]


def test_missing_pixel_centre_offset_is_caught_by_alignment_validation(monkeypatch):
    raw = (1.0 + _ramp() * 0.5).astype(np.float32)
    good = adapter.depth_source_coordinates
    monkeypatch.setattr(
        adapter,
        "depth_source_coordinates",
        lambda *a, **k: tuple(c - 0.5 * 256 / 1920 / 0.2722 for c in good(*a, **k)),
    )
    with pytest.raises(ValueError, match="disagrees|leaves the ARKit depth"):
        adapter.validate_alignment(_fake_alignment(raw))
