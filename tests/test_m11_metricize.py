from __future__ import annotations

import ast
import copy
from pathlib import Path

import numpy as np
import pytest

from scripts import m10_common as common
from scripts import m11_metricize as m11

DATASETS = Path("results/m10/datasets")
COLMAP_ROOT = Path("results/m10/colmap-m10-07/canonical")
HAS_DATA = DATASETS.is_dir() and COLMAP_ROOT.is_dir()


def _rotation(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    q, _ = np.linalg.qr(rng.normal(size=(3, 3)))
    return q * np.sign(np.linalg.det(q))


def _pose(centre: np.ndarray, rotation: np.ndarray) -> np.ndarray:
    pose = np.eye(4)
    pose[:3, :3] = rotation
    pose[:3, 3] = centre
    return pose


def _synthetic(n: int = 40, noise: float = 0.0, seed: int = 0) -> tuple[dict, dict]:
    """Orbit of ARKit poses plus 'COLMAP' poses in an arbitrary scaled frame."""
    rng = np.random.default_rng(seed)
    angles = np.linspace(0, 2 * np.pi, n, endpoint=False)
    centres = np.stack(
        [0.4 * np.cos(angles), 0.05 * np.sin(3 * angles) - 0.2, 0.4 * np.sin(angles)],
        axis=1,
    )
    arkit_rotations = [_rotation(i) for i in range(n)]
    truth = {
        "scale": 7.5,
        "rotation": _rotation(99),
        "translation": np.array([1.0, -2.0, 0.5]),
    }
    # inverse of the truth: COLMAP = (ARKIT - t) R / s
    colmap_centres = ((centres - truth["translation"]) @ truth["rotation"]) / truth[
        "scale"
    ]
    colmap_centres = colmap_centres + rng.normal(scale=noise, size=colmap_centres.shape)
    ids = list(range(100, 100 + 3 * n, 3))
    inputs = {
        "ids": ids,
        "arkit": {i: _pose(centres[k], arkit_rotations[k]) for k, i in enumerate(ids)},
        "colmap": {
            i: _pose(colmap_centres[k], truth["rotation"].T @ arkit_rotations[k])
            for k, i in enumerate(ids)
        },
    }
    return inputs, truth


CONFIG = {
    "split": {"period": 4, "held_out_offset": 2},
    "criteria": {
        "translation_m": {"median_max": 0.02, "p90_max": 0.03, "max_max": 0.05},
        "orientation_deg": {"median_max": 2.0, "p90_max": 5.0},
        "shape": {"min_pair_separation_m": 0.3, "median_max": 0.03, "p90_max": 0.08},
        "azimuth": {"sector_deg": 30, "held_out_sectors_min": 9},
        "folds": {
            "scale_relative_deviation_max": 0.015,
            "translation_median_max": 0.02,
            "translation_p90_max": 0.04,
        },
    },
    "diagnostics": {"blocks": 4},
}


def test_protocol_is_frozen_and_pins_hold():
    config = m11.protocol_config()
    assert common.sha256_file(m11.PROTOCOL) == m11.PROTOCOL_SHA256
    assert config["split"] == {**config["split"], "period": 4, "held_out_offset": 2}
    assert config["transform"]["scale_class"] == "METRIC_PRIOR_ASSISTED"
    assert config["transform"]["coordinate_frame"] == "ARKIT_WORLD"
    for name, digest in config["frozen_hashes"].items():
        assert common.sha256_file(Path(name)) == digest
    with pytest.raises(ValueError, match="mismatch"):
        m11.protocol_config("0" * 64)


def test_split_is_deterministic_periodic_and_never_holds_out_endpoints():
    for n in (64, 62):
        ids = list(range(0, n * 5, 5))
        fit, held = m11.split_frames(ids, CONFIG["split"])
        assert fit == m11.split_frames(ids, CONFIG["split"])[0]
        assert held == [ids[p] for p in range(n) if p % 4 == 2]
        assert len(held) == (16 if n == 64 else 15)
        assert set(fit) | set(held) == set(ids) and not set(fit) & set(held)
        assert ids[0] in fit and ids[-1] in fit
    with pytest.raises(ValueError, match="endpoint"):
        m11.split_frames(list(range(64)), {"period": 4, "held_out_offset": 0})
    # order of the input list must not matter (time-ordered by frame index)
    assert m11.split_frames([9, 1, 5, 3, 7, 11], {"period": 3, "held_out_offset": 1})[
        1
    ] == [3, 9]


def test_sim3_recovers_a_known_similarity_exactly_and_is_proper():
    inputs, truth = _synthetic()
    transform = m11.fit_from_frames(inputs, inputs["ids"])
    assert transform["scale"] == pytest.approx(truth["scale"], rel=1e-10)
    assert np.allclose(transform["rotation"], truth["rotation"], atol=1e-10)
    assert np.allclose(transform["translation"], truth["translation"], atol=1e-9)
    assert np.linalg.det(transform["rotation"]) == pytest.approx(1.0)
    assert transform["scale"] > 0


def test_mirrored_source_never_yields_a_reflection():
    inputs, _ = _synthetic(noise=0.0)
    mirrored = copy.deepcopy(inputs)
    for pose in mirrored["colmap"].values():
        pose[0, 3] *= -1.0
    transform = m11.fit_from_frames(mirrored, mirrored["ids"])
    assert np.linalg.det(transform["rotation"]) == pytest.approx(1.0)
    fit, held = m11.split_frames(mirrored["ids"], CONFIG["split"])
    residual = m11.camera_residuals(
        mirrored, m11.fit_from_frames(mirrored, fit), held, CONFIG
    )
    assert (
        residual["translation_m"]["median"] > 0.05
    )  # a reflected trajectory must fail


def test_transform_is_a_function_of_fit_cameras_only_no_leakage():
    inputs, _ = _synthetic(noise=0.002, seed=3)
    fit, held = m11.split_frames(inputs["ids"], CONFIG["split"])
    baseline = m11.fit_from_frames(inputs, fit)
    leaked = copy.deepcopy(inputs)
    for i in held:  # corrupt the HELD-OUT cameras of both sides
        leaked["colmap"][i][:3, 3] += 5.0
        leaked["arkit"][i][:3, 3] -= 3.0
    again = m11.fit_from_frames(leaked, fit)
    assert again["scale"] == baseline["scale"]
    assert np.array_equal(again["rotation"], baseline["rotation"])
    assert np.array_equal(again["translation"], baseline["translation"])
    touched = copy.deepcopy(inputs)
    touched["colmap"][fit[3]][:3, 3] += 0.01
    assert m11.fit_from_frames(touched, fit)["scale"] != baseline["scale"]


def test_held_out_metrics_are_computed_after_the_transform_and_detect_errors():
    inputs, _ = _synthetic(noise=0.0005, seed=4)
    fit, held = m11.split_frames(inputs["ids"], CONFIG["split"])
    transform = m11.fit_from_frames(inputs, fit)
    good = m11.camera_residuals(inputs, transform, held, CONFIG)
    assert (
        good["translation_m"]["median"] < 0.02 and good["orientation_deg"]["max"] < 1.0
    )
    bad = copy.deepcopy(inputs)
    for i in held:
        bad["colmap"][i][:3, 3] += 0.2
    worse = m11.camera_residuals(bad, transform, held, CONFIG)
    assert worse["translation_m"]["median"] > 0.1
    rotated = copy.deepcopy(inputs)
    for i in held:
        rotated["colmap"][i][:3, :3] = _rotation(500 + i) @ rotated["colmap"][i][:3, :3]
    assert (
        m11.camera_residuals(rotated, transform, held, CONFIG)["orientation_deg"][
            "median"
        ]
        > 5
    )


def test_trajectory_criteria_gate_and_azimuth_coverage():
    inputs, _ = _synthetic(noise=0.0005, seed=5)
    fit, held = m11.split_frames(inputs["ids"], CONFIG["split"])
    transform = m11.fit_from_frames(inputs, fit)
    centres = np.array([inputs["arkit"][i][:3, 3] for i in held])
    metrics = {
        "held_out": m11.camera_residuals(inputs, transform, held, CONFIG),
        "held_out_azimuth_sectors": m11.azimuth_sectors(centres, [0.0, 0.0], 30),
        "folds": m11.fold_stability(inputs, CONFIG, transform["scale"]),
    }
    assert metrics["held_out_azimuth_sectors"] >= 9
    assert m11.trajectory_criteria(metrics, CONFIG)["all"]
    metrics["held_out"]["translation_m"]["max"] = 0.06
    failed = m11.trajectory_criteria(metrics, CONFIG)
    assert not failed["all"] and not failed["held_out_translation_max"]
    metrics["held_out"]["translation_m"]["max"] = 0.01
    metrics["held_out_azimuth_sectors"] = 4
    assert not m11.trajectory_criteria(metrics, CONFIG)["held_out_azimuth_coverage"]


def test_folds_and_block_diagnostic_use_each_holdout_only_as_validation():
    inputs, _ = _synthetic(noise=0.002, seed=6)
    folds = m11.fold_stability(inputs, CONFIG, 7.5)
    assert [f["held_out_offset"] for f in folds] == [0, 1, 2, 3]
    assert all(f["scale_relative_deviation"] < 0.01 for f in folds)
    blocks = m11.block_diagnostic(inputs, CONFIG)
    assert len(blocks) == 4 and all(
        b["held_out_translation_m"]["count"] == 10 for b in blocks
    )


def test_pose_and_point_transform_preserve_structure():
    inputs, _ = _synthetic()
    transform = m11.fit_from_frames(inputs, inputs["ids"])
    for i in inputs["ids"][:5]:
        moved = m11.apply_c2w(inputs["colmap"][i], transform)
        assert np.allclose(moved[:3, :3], inputs["arkit"][i][:3, :3], atol=1e-9)
        assert np.allclose(moved[:3, 3], inputs["arkit"][i][:3, 3], atol=1e-9)
        assert np.allclose(moved[:3, :3] @ moved[:3, :3].T, np.eye(3), atol=1e-9)
    points = np.random.default_rng(0).normal(size=(50, 3))
    moved = m11.apply_points(points, transform)
    original = np.linalg.norm(points[:10] - points[10:20], axis=1)
    after = np.linalg.norm(moved[:10] - moved[10:20], axis=1)
    assert np.allclose(after, transform["scale"] * original)


def test_depth_consistency_detects_scale_and_sign_errors():
    k = np.array([[1400.0, 0, 960.0], [0, 1400.0, 720.0], [0, 0, 1]])
    pose = np.eye(4)  # ARKit camera at the origin looking along -Z
    depth = np.full((192, 256), 2.0)
    roi = {
        "axis_xz_m": [0.0, -2.0],
        "radius_m": 5.0,
        "support_y_m": -5.0,
        "below_support_m": 0.0,
        "above_support_m": 10.0,
        "support_exclusion_m": 0.01,
    }
    reference = common.backproject(depth, k, m11.RGB_WH, pose).reshape(192, 256, 3)
    points = reference.reshape(-1, 3)
    exact = m11.depth_consistency(points, pose, k, depth, roi, 0.05)
    assert exact["compared_cells"] > 40000
    assert np.abs(exact["differences"]).max() < 1e-9
    scaled = m11.depth_consistency(points * 1.1, pose, k, depth, roi, 0.05)
    assert np.median(scaled["differences"]) == pytest.approx(0.2, abs=0.02)
    shifted = m11.depth_consistency(
        points + np.array([0, 0, -0.1]), pose, k, depth, roi, 0.05
    )
    assert np.median(shifted["differences"]) == pytest.approx(0.1, abs=1e-6)


def test_outcome_mapping_and_capture_pass_requires_every_part():
    assert m11.overall_outcome({"A": True, "B": True}) == "A"
    assert m11.overall_outcome({"A": True, "B": False}) == "B"
    assert m11.overall_outcome({"A": False, "B": True}) == "B"
    assert m11.overall_outcome({"A": False, "B": False}) == "C"
    assert m11.overall_outcome({"A": True, "B": True}, executed=False) == "D"
    result = {
        "metrics": {
            "trajectory_criteria": {"all": True},
            "depth_validation": {"criteria": {"all": True}},
            "placement_stability": {"passes": True},
        }
    }
    evaluation = {"checks": {"all": True}}
    assert m11.capture_pass(result, evaluation, True)["pass"]
    assert not m11.capture_pass(result, evaluation, False)["pass"]
    assert not m11.capture_pass(result, {"checks": {"all": False}}, True)["pass"]
    broken = copy.deepcopy(result)
    broken["metrics"]["depth_validation"]["criteria"]["all"] = False
    assert not m11.capture_pass(broken, evaluation, True)["pass"]


def test_failed_held_out_criteria_transform_no_geometry(tmp_path, monkeypatch):
    inputs, _ = _synthetic(noise=0.0, seed=7)
    _, held = m11.split_frames(inputs["ids"], CONFIG["split"])
    for i in held:  # held-out COLMAP cameras disagree with ARKit
        inputs["colmap"][i][:3, 3] += 0.3
    inputs.update(
        {
            "candidate": {},
            "base": tmp_path,
            "roi": {"axis_xz_m": [0.0, 0.0]},
            "mapping": [],
        }
    )
    monkeypatch.setattr(m11, "load_colmap_inputs", lambda *a, **k: inputs)
    out = tmp_path / "A-primary"
    result = m11.metricize("A", CONFIG, tmp_path, out)
    assert (
        result["status"] == "HELD_OUT_FAILED"
        and result["geometry_transformed"] is False
    )
    assert sorted(x.name for x in out.iterdir()) == ["metrics.json"]
    saved = common.load_json(out / "metrics.json")
    assert saved["status"] == "HELD_OUT_FAILED"
    assert "script_sha256" in saved["execution"]


def test_module_has_no_icp_ransac_or_sensor_geometry_imports():
    tree = ast.parse(Path(m11.__file__).read_text(encoding="utf-8"))
    imported = {
        a.name.split(".")[0]
        for n in ast.walk(tree)
        if isinstance(n, (ast.Import, ast.ImportFrom))
        for a in (
            n.names if isinstance(n, ast.Import) else [ast.alias(name=n.module or "")]
        )
    }
    assert not imported & {"open3d", "scipy", "sklearn", "trimesh", "pyransac3d"}
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {
        n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)
    }
    assert not {x for x in names if "icp" in x.lower() or "ransac" in x.lower()}
    # similarity_fit is the only estimator and is reached through fit_sim3 alone
    assert Path(m11.__file__).read_text().count("similarity_fit(") == 1


@pytest.mark.skipif(not HAS_DATA, reason="canonical datasets / M10-07 outputs absent")
def test_real_inputs_are_pinned_matched_and_fail_closed():
    config = m11.protocol_config()
    for label, registered in (("A", 64), ("B", 62)):
        inputs = m11.load_colmap_inputs(label, config, DATASETS)
        assert len(inputs["ids"]) == registered == len(inputs["mapping"])
        assert set(inputs["colmap"]) == set(inputs["arkit"]) == set(inputs["ids"])
        _, held = m11.split_frames(inputs["ids"], config["split"])
        assert len(held) == (16 if label == "A" else 15)
        centres = np.array([inputs["arkit"][i][:3, 3] for i in held])
        sectors = m11.azimuth_sectors(centres, inputs["roi"]["axis_xz_m"], 30)
        assert sectors >= config["criteria"]["azimuth"]["held_out_sectors_min"]
        tampered = copy.deepcopy(config)
        tampered["inputs"]["captures"][label]["dense"] = "0" * 64
        with pytest.raises(ValueError, match="pin"):
            m11.load_colmap_inputs(label, tampered, DATASETS)
    with pytest.raises((ValueError, FileNotFoundError)):
        m11.load_colmap_inputs("A", config, DATASETS / "missing")


def _failed_root(tmp_path, tamper_rerun=False):
    for label in ("A", "B"):
        for role in ("primary", "rerun"):
            d = tmp_path / f"{label}-{role}"
            d.mkdir()
            payload = {
                "status": "HELD_OUT_FAILED",
                "execution": {
                    "worktree_clean": True,
                    "script_sha256": common.sha256_file(Path(m11.__file__)),
                    "git_commit": m11.execution_identity()["git_commit"],
                },
                "metrics": {"trajectory_criteria": {"all": False}},
            }
            if tamper_rerun and label == "B" and role == "rerun":
                payload["tamper"] = 1
            (d / "metrics.json").write_text(common.dump_json(payload))


def test_decide_computes_the_outcome_only_from_frozen_criteria(tmp_path):
    _failed_root(tmp_path)
    decision = m11.decide(tmp_path, tmp_path / "eval", m11.protocol_config())
    assert decision["outcome"] == "C"
    assert all(
        not c["pass"] and c["rerun_byte_identical"]
        for c in decision["captures"].values()
    )
    assert decision["decider"]["script_sha256"] == common.sha256_file(
        Path(m11.__file__)
    )
    other = tmp_path / "other"
    other.mkdir()
    _failed_root(other, tamper_rerun=True)
    assert m11.decide(other, other / "eval", m11.protocol_config())["outcome"] == "D"


def _eval_result(rms=0.005, scale=1.0, largest=0.99, sector=0.8, roi=1000, p90=2.0):
    return {
        "evaluation_frame": {
            "pose_alignment_rms_m": rms,
            "scale_free_fitted_scale": scale,
        },
        "registered_views": 64,
        "input_views": 64,
        "metrics": {
            "roi_points": roi,
            "robot_band": {
                "largest_component_fraction": largest,
                "sector_coverage_fraction": sector,
                "raw_density": {"local_thickness_mm_p50_p90": [1.0, p90]},
            },
        },
    }


def test_evaluator_requirements_are_gross_contradiction_checks():
    config = m11.protocol_config()
    old = _eval_result()
    assert m11.evaluation_requirements(_eval_result(), old, config)["checks"]["all"]
    for kwargs, key in (
        ({"rms": 0.06}, "gate2_pose_rms"),
        ({"scale": 1.08}, "gate2_scale_free"),
        ({"largest": 0.4}, "gate2_largest_component"),
        ({"sector": 0.7}, "sector_coverage_consistent"),
        ({"roi": 700}, "roi_points_ratio"),
        ({"p90": 3.5}, "thickness_p90_ratio"),
    ):
        checks = m11.evaluation_requirements(_eval_result(**kwargs), old, config)[
            "checks"
        ]
        assert not checks[key] and not checks["all"], key


def _end_to_end_inputs(tmp_path):
    """Synthetic capture: identity-rotation cameras on an arc looking at a plane."""
    n = 40
    centres = np.stack(
        [np.linspace(-0.3, 0.3, n), 0.02 * np.sin(np.linspace(0, 6, n)), np.zeros(n)],
        axis=1,
    )
    truth = {
        "scale": 7.5,
        "rotation": _rotation(11),
        "translation": np.array([0.2, 0.1, -0.1]),
    }
    ids = list(range(10, 10 + 2 * n, 2))
    arkit = {i: _pose(centres[k], np.eye(3)) for k, i in enumerate(ids)}
    inverse = lambda p: (
        ((p - truth["translation"]) @ truth["rotation"]) / truth["scale"]
    )
    colmap = {
        i: _pose(inverse(centres[k]), truth["rotation"].T) for k, i in enumerate(ids)
    }
    plane = np.stack(
        np.meshgrid(np.linspace(-0.2, 0.2, 40), np.linspace(-0.3, 0.3, 40)), -1
    ).reshape(-1, 2)
    world = np.column_stack([plane[:, 0], plane[:, 1], np.full(len(plane), -2.0)])
    base = tmp_path / "colmap"
    base.mkdir()
    for name, points in (("fused.ply", world), ("sparse_points.ply", world[::7])):
        m11.m06.write_ply(base / name, inverse(points).astype(np.float32))
    key = tmp_path / "datasets" / "capture-a" / "depth" / "raw"
    key.mkdir(parents=True)
    for i in ids:
        np.full((192, 256), 2.0, "<f4").tofile(key / f"{i:06d}.f32")
    k = np.array([[1400.0, 0, 960.0], [0, 1400.0, 720.0], [0, 0, 1]])
    return {
        "ids": ids,
        "arkit": arkit,
        "colmap": colmap,
        "arkit_k": {i: k for i in ids},
        "roi": {
            "axis_xz_m": [0.0, -2.0],
            "radius_m": 1.0,
            "support_y_m": -1.0,
            "below_support_m": 0.1,
            "above_support_m": 2.0,
            "support_exclusion_m": 0.01,
        },
        "key": "capture-a",
        "datasets": tmp_path / "datasets",
        "base": base,
        "candidate": {"method": {"name": "colmap-sift-mvs"}, "artifacts": {}},
        "mapping": [{"frame_index": i} for i in ids],
    }


def test_full_pipeline_writes_every_artifact_and_every_criterion_key(
    tmp_path, monkeypatch
):
    inputs = _end_to_end_inputs(tmp_path)
    config = copy.deepcopy(m11.protocol_config())
    # the synthetic arc spans a narrow azimuth range: relax only the coverage criterion
    config["criteria"]["azimuth"]["held_out_sectors_min"] = 1
    monkeypatch.setattr(m11, "load_colmap_inputs", lambda *a, **k: inputs)
    out = tmp_path / "out" / "A-primary"
    result = m11.metricize("A", config, tmp_path, out)
    assert result["status"] == "COMPLETED" and result["geometry_transformed"]
    assert sorted(p.name for p in out.iterdir()) == sorted(m11.ARTIFACTS)
    saved = common.load_json(out / "metrics.json")["metrics"]
    for key in (
        "trajectory_criteria",
        "depth_validation",
        "placement_stability",
        "folds",
        "block_diagnostic",
        "held_out",
        "transform",
    ):
        assert key in saved, key
    assert saved["depth_validation"]["criteria"]["all"]
    assert saved["placement_stability"]["passes"]
    # capture_pass reads exactly these keys: nothing may silently default to False
    parts = m11.capture_pass(
        common.load_json(out / "metrics.json"), {"checks": {"all": True}}, True
    )["parts"]
    assert parts["trajectory"] and parts["depth"] and parts["placement_stability"]
    # transformed geometry lies on the ARKit plane z = -2 (metric world)
    vertices = m11.evaluator.read_ply(out / "dense.ply")["vertices"]
    assert np.allclose(vertices[:, 2], -2.0, atol=1e-4)
    candidate = common.load_json(out / "candidate.json")
    assert candidate["scale_class"] == "METRIC_PRIOR_ASSISTED"
    assert candidate["coordinate_frame"] == "ARKIT_WORLD"
    assert candidate["artifacts"]["dense_points"]["sha256"] == common.sha256_file(
        out / "dense.ply"
    )
    rerun = m11.metricize("A", config, tmp_path, tmp_path / "out" / "A-rerun")
    assert all(
        common.sha256_file(out / n)
        == common.sha256_file(tmp_path / "out" / "A-rerun" / n)
        for n in m11.ARTIFACTS
    )
    assert rerun["status"] == "COMPLETED"
