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
from scripts import m10_mapanything_intrinsics as adapter
from scripts import m10_mapanything_pose as m08

DATASETS = Path("results/m10/datasets")
HAS_MAPANYTHING = importlib.util.find_spec("mapanything") is not None
K_A0 = [[1358.4253, 0, 962.35864], [0, 1358.4253, 719.2078], [0, 0, 1]]
K_SYN = [[1500.0, 0, 900.25], [0, 1500.0, 700.75], [0, 0, 1]]
# Pinned official crop_resize_if_necessary(intrinsics=K - 0.5) outputs (3d10cf7a).
GOLDEN = {
    0: [
        [369.7935674731419, 0, 259.1420742458086],
        [0, 369.7935674731419, 195.28434554763356],
        [0, 0, 1],
    ],
    1: [
        [408.3333483333333, 0, 242.23472162472223],
        [0, 408.3333483333333, 190.25972202972224],
        [0, 0, 1],
    ],
}
PIXELS = np.array(
    [
        [962.35864 - 0.5, 719.2078 - 0.5],  # principal point
        [959.5, 719.5],  # image centre
        [0.0, 0.0],
        [1919.0, 0.0],
        [0.0, 1439.0],
        [1919.0, 1439.0],
        [10.0, 1400.0],
        [1700.25, 133.75],
        [433.0, 1022.0],
    ]
)


def _ray_error(k_orig, k_proc, uv, uv_proc):
    return np.abs(
        adapter.unproject(k_orig, uv) - adapter.unproject(k_proc, uv_proc)
    ).max()


def test_only_calibration_flag_differs_from_m10_08():
    changed = {
        k
        for k in adapter.INFER_KWARGS
        if adapter.INFER_KWARGS[k] != m08.INFER_KWARGS[k]
    }
    assert changed == {"ignore_calibration_inputs"}
    assert adapter.INFER_KWARGS["ignore_calibration_inputs"] is False
    assert adapter.INFER_KWARGS["ignore_depth_inputs"] is True
    assert adapter.INFER_KWARGS["ignore_depth_scale_inputs"] is True
    assert adapter.INFER_KWARGS["ignore_pose_inputs"] is False
    assert adapter.INFER_KWARGS["ignore_pose_scale_inputs"] is False
    config = adapter.protocol_config()
    for key, value in adapter.INFER_KWARGS.items():
        if key.startswith("ignore_"):
            assert config["inference"][key] is value
    assert config["inference"]["is_metric_scale"] is True


def test_protocol_freezes_scale_class_frames_pose_and_hashes():
    config = adapter.protocol_config()
    ref = common.load_json(Path(config["paired_reference"]["protocol"]))
    assert common.sha256_file(adapter.PROTOCOL) == adapter.PROTOCOL_SHA256
    assert config["export"]["scale_class"] == "METRIC_PRIOR_ASSISTED"
    assert config["tier"] == ref["tier"]
    assert config["pose_input"] == ref["pose_input"]
    assert config["filter"] == ref["filter"]
    assert config["preprocessing"] == ref["preprocessing"]
    for name in ("scripts/m10_evaluate.py", "configs/m10-gate3-baselines-v1.json"):
        assert config["frozen_hashes"][name] == common.sha256_file(Path(name))


def test_paired_invariants_change_only_calibration():
    result = adapter.paired_invariants(adapter.protocol_config())
    assert result["changed"] == [
        "infer_kwargs.ignore_calibration_inputs",
        "inference.ignore_calibration_inputs",
        "intrinsics",
        "view_keys",
    ]


@pytest.mark.parametrize(
    "mutate, message",
    [
        (lambda k: k.__setitem__((0, 0), np.nan), "finite"),
        (lambda k: k.__setitem__((0, 1), 1.0), "skew"),
        (lambda k: k.__setitem__((2, 2), 2.0), "skew"),
        (lambda k: k.__setitem__((0, 0), 100.0), "focal"),
        (lambda k: k.__setitem__((1, 1), 1400.0), "focal"),
        (lambda k: k.__setitem__((0, 2), 100.0), "principal"),
        (lambda k: k.__setitem__((1, 2), 1300.0), "principal"),
    ],
)
def test_arkit_k_validation_is_fail_closed(mutate, message):
    k = np.array(K_A0, float)
    mutate(k)
    with pytest.raises(ValueError, match=message):
        adapter.validate_arkit_k(k)


def test_transposed_portrait_k_is_rejected():
    k = np.array(K_A0, float)
    k[0, 2], k[1, 2] = k[1, 2], k[0, 2]
    with pytest.raises(ValueError, match="principal"):
        adapter.validate_arkit_k(k)


def test_m9_pixel_centre_to_opencv_shifts_principal_point_only():
    k = np.array(K_A0, float)
    cv = adapter.arkit_k_to_opencv(k)
    assert np.array_equal(cv[:2, :2], k[:2, :2])
    assert np.allclose(cv[:2, 2], k[:2, 2] - 0.5)


@pytest.mark.parametrize("which, k", [(0, K_A0), (1, K_SYN)])
def test_numpy_k_transform_matches_pinned_official_golden(which, k):
    processed, meta = adapter.official_k_transform(
        adapter.arkit_k_to_opencv(np.array(k, float))
    )
    assert np.allclose(processed, GOLDEN[which], rtol=0, atol=adapter.OFFICIAL_K_ATOL)
    assert meta["resized_wh"] == [522, 392]
    assert meta["crop_left_top"] == [2, 0]
    assert meta["processed_wh"] == [518, 392]
    assert meta["scale_final"] == pytest.approx(392 / 1440 + 1e-8, abs=1e-15)
    # The official K scale is scale_final, not the integer resize ratio 522/1920.
    assert processed[0, 0] != pytest.approx(k[0][0] * 522 / 1920, rel=1e-6)


@pytest.mark.skipif(not HAS_MAPANYTHING, reason="pinned MapAnything not importable")
def test_numpy_k_transform_equals_official_function_on_random_k():
    import PIL.Image
    from mapanything.utils.cropping import crop_resize_if_necessary

    rng = np.random.default_rng(0)
    image = PIL.Image.new("RGB", (1920, 1440))
    for _ in range(20):
        f = rng.uniform(900, 2000)
        k = np.array(
            [[f, 0, rng.uniform(800, 1100)], [0, f, rng.uniform(600, 840)], [0, 0, 1]]
        )
        _, official = crop_resize_if_necessary(
            image, resolution=(518, 392), intrinsics=k
        )
        mine, _ = adapter.official_k_transform(k)
        assert np.allclose(mine, official, rtol=0, atol=adapter.OFFICIAL_K_ATOL)


@pytest.mark.parametrize("k", [K_A0, K_SYN])
def test_transformed_k_projects_the_same_physical_ray(k):
    k_cv = adapter.arkit_k_to_opencv(np.array(k, float))
    k_proc, meta = adapter.official_k_transform(k_cv)
    uv_proc = adapter.implied_pixel_map(PIXELS)
    assert _ray_error(k_cv, k_proc, PIXELS, uv_proc) < 1e-12
    # Mutations that the test must detect.
    scale = meta["scale_final"]
    wrong_focal = k_proc.copy()
    wrong_focal[0, 0] = k_cv[0, 0] * 522 / 1920
    wrong_crop = k_proc.copy()
    wrong_crop[0, 2] += 2.0
    transposed = k_proc.T.copy()
    swapped, _ = adapter.official_k_transform(k_cv, (1440, 1920), (392, 518))
    half_pixel = k_proc.copy()
    half_pixel[:2, 2] += 0.5 * scale
    for bad in (wrong_focal, wrong_crop, swapped, half_pixel):
        assert _ray_error(k_cv, bad, PIXELS, uv_proc) > 1e-4
    with pytest.raises(ValueError):
        adapter.validate_arkit_k(transposed)


def test_official_k_differs_from_actual_pil_resampling_by_at_most_a_third_pixel():
    uv = np.stack(
        np.meshgrid(np.arange(0, 1920, 7.0), np.arange(0, 1440, 7.0)), -1
    ).reshape(-1, 2)
    implied = adapter.implied_pixel_map(uv)
    pil = (uv + 0.5) * np.array([522 / 1920, 392 / 1440]) - 0.5 - np.array([2, 0])
    diff = np.abs(implied - pil)
    assert diff[:, 0].max() == pytest.approx(1 / 3, abs=0.01)
    assert diff[:, 1].max() < 1e-4


def _dataset(tmp_path, monkeypatch, ks):
    root = tmp_path / "datasets"
    (root / "capture-a" / "poses").mkdir(parents=True)
    lines = []
    for i, k in enumerate(ks):
        record = {
            "frame_index": i,
            "camera_transform": np.eye(4).tolist(),
            "sample_index": i,
        }
        if k is not None:
            record["camera_intrinsics"] = k
        lines.append(json.dumps(record))
    path = root / "capture-a" / "poses" / "poses.jsonl"
    path.write_text("\n".join(lines) + "\n")
    digest = common.sha256_file(path)
    frozen = tmp_path / "frozen.json"
    frozen.write_text(json.dumps({"captures": {"capture-a": {"poses_sha256": digest}}}))
    monkeypatch.setattr(common, "FROZEN_PATH", frozen)
    indices = list(range(len(ks)))
    config = {
        "tier": {"frame_indices": {"capture-a": indices}},
        "pose_input": {"poses_sha256": {"capture-a": digest}},
    }
    return root, config, indices


def test_intrinsics_come_from_the_same_pose_record_and_fail_closed(
    tmp_path, monkeypatch
):
    root, config, indices = _dataset(tmp_path, monkeypatch, [K_A0, K_SYN])
    ks, provenance = adapter.load_arkit_intrinsics(root, "capture-a", indices, config)
    assert np.array_equal(ks, np.array([K_A0, K_SYN], float))
    assert [p["frame_index"] for p in provenance] == indices
    assert all(len(p["record_sha256"]) == 64 for p in provenance)
    with pytest.raises(ValueError, match="membership/order"):
        adapter.load_arkit_intrinsics(root, "capture-a", [1, 0], config)
    root, config, indices = _dataset(tmp_path / "missing", monkeypatch, [K_A0, None])
    with pytest.raises(ValueError, match="lacks ARKit intrinsics"):
        adapter.load_arkit_intrinsics(root, "capture-a", indices, config)


@pytest.mark.skipif(not DATASETS.is_dir(), reason="canonical M10 datasets absent")
def test_real_frozen_intrinsics_are_valid_per_capture_and_not_mixed():
    config = adapter.protocol_config()
    loaded = {}
    for capture in adapter.CAPTURES:
        indices = config["tier"]["frame_indices"][capture]
        ks, provenance = adapter.load_arkit_intrinsics(
            DATASETS, capture, indices, config
        )
        assert ks.shape == (32, 3, 3)
        assert [p["frame_index"] for p in provenance] == indices
        loaded[capture] = ks
    assert not np.array_equal(loaded["capture-a"], loaded["capture-b"])
    with pytest.raises(ValueError, match="membership/order"):
        adapter.load_arkit_intrinsics(
            DATASETS, "capture-b", config["tier"]["frame_indices"]["capture-a"], config
        )


class FakeTorch:
    bool = np.bool_

    @staticmethod
    def from_numpy(value):
        return value

    @staticmethod
    def ones(n, dtype=None):
        return np.ones(n, dtype=dtype)


def _pose_views(n=32):
    rgb = [
        {
            "img": np.zeros((1, 3, 392, 518), np.float32),
            "data_norm_type": ["dinov2"],
            "idx": [i],
        }
        for i in range(n)
    ]
    poses = np.repeat(np.eye(4)[None], n, axis=0)
    return m08.pose_conditioned_views(rgb, poses, FakeTorch)


def test_calibrated_views_add_only_intrinsics_and_reject_rays_or_depth():
    k = np.repeat(np.array(GOLDEN[0], float)[None], 32, axis=0)
    views = adapter.calibrated_views(_pose_views(), k, FakeTorch)
    for view in views:
        assert set(view) == {
            "img",
            "data_norm_type",
            "idx",
            "camera_poses",
            "is_metric_scale",
            "intrinsics",
        }
        assert view["intrinsics"].shape == (1, 3, 3)
        assert view["intrinsics"].dtype == np.float32
    for key in ("ray_directions", "depth_z"):
        bad = _pose_views()
        bad[5][key] = np.zeros(3)
        with pytest.raises(ValueError, match="M10-08"):
            adapter.calibrated_views(bad, k, FakeTorch)
    no_pose = _pose_views()
    del no_pose[0]["camera_poses"]
    with pytest.raises(ValueError, match="M10-08"):
        adapter.calibrated_views(no_pose, k, FakeTorch)
    with pytest.raises(ValueError, match="count"):
        adapter.calibrated_views(_pose_views(31), k[:31], FakeTorch)


def test_export_keeps_native_points_and_records_calibration(tmp_path):
    pose = np.eye(4)
    predictions = [
        {
            "pts3d": np.array([[[[1.0, 2.0, 3.0]]]], np.float32),
            "mask": np.array([[[[True]]]]),
            "metric_scaling_factor": np.array([3.0], np.float32),
            "camera_poses": np.eye(4, dtype=np.float32)[None],
        }
    ]
    out = tmp_path / "out"
    out.mkdir()
    k = np.array(K_A0, float)[None]
    retained, hashes = adapter.save_outputs(
        out,
        predictions,
        [7],
        pose[None],
        pose[None],
        k,
        k - 0.5,
        np.array(GOLDEN[0])[None],
    )
    assert retained == 1
    assert np.array_equal(
        evaluator.read_ply(out / "dense.ply")["vertices"], [[1, 2, 3]]
    )
    assert np.array_equal(
        np.load(out / "view-000007" / "input_arkit_intrinsics.npy"), k[0]
    )
    assert "view-000007/input_processed_intrinsics.npy" in hashes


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
    assert manifest["candidate_id"] == (
        "B-candidate/mapanything-apache-arkit-pose-intrinsics/medium/rerun"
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
        assert common.load_json(start)["protocol_sha256"] == adapter.PROTOCOL_SHA256
        adapter._write_exclusive(
            start.with_name(start.name.replace("RUNNING", "SUCCESS")),
            {**common.load_json(start), "status": "SUCCESS"},
        )
    with pytest.raises(RuntimeError, match="run count"):
        adapter.reserve_canonical(
            state, capture="capture-a", role="primary", out=tmp_path / "x5"
        )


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


@pytest.mark.skipif(
    not (HAS_MAPANYTHING and DATASETS.is_dir()),
    reason="needs pinned MapAnything + datasets",
)
def test_real_official_preprocessing_keeps_rgb_identical_to_m10_08_path():
    import torch
    from mapanything.utils.image import load_images

    config = adapter.protocol_config()
    indices = config["tier"]["frame_indices"]["capture-a"][:2]
    paths = [str(DATASETS / "capture-a" / "rgb" / f"{i:06d}.jpg") for i in indices]
    ks, _ = adapter.load_arkit_intrinsics(
        DATASETS, "capture-a", config["tier"]["frame_indices"]["capture-a"], config
    )
    rgb = m06.rgb_only_views(paths, torch, load_images)
    cv = np.stack([adapter.arkit_k_to_opencv(k) for k in ks[:2]])
    processed, meta, digest = adapter.official_preprocess(paths, cv, rgb)
    assert processed.shape == (2, 3, 3)
    assert meta[0]["crop_left_top"] == [2, 0]
    assert len(digest) == 64
