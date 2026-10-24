import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from scripts import m14_icp as icp_mod
from scripts import m14_register as reg1

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "t14", ROOT / "tests" / "test_m14_register.py"
)
t14 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t14)
CFG = json.loads((ROOT / "configs/m14-02-icp-v1.json").read_text())
IC = CFG["icp"]


def test_kabsch_recovers_rigid_motion():
    rng = np.random.default_rng(0)
    pts = rng.normal(size=(200, 3))
    rot = t14.rot_y(25.0) @ t14.rot_z(40.0)
    t = np.array([0.1, -0.2, 0.3])
    r, tr = icp_mod.kabsch(pts, pts @ rot.T + t)
    assert np.allclose(r, rot, atol=1e-9) and np.allclose(tr, t, atol=1e-9)
    assert np.linalg.det(r) == pytest.approx(1.0)


def test_nearest_returns_matching_indices():
    rng = np.random.default_rng(1)
    s, d = rng.normal(size=(40, 3)), rng.normal(size=(60, 3))
    dist, idx = icp_mod.nearest(s, d, chunk=9)
    ref = np.sqrt(((s[:, None] - d[None]) ** 2).sum(-1))
    assert np.allclose(dist, ref.min(1), atol=1e-9) and (idx == ref.argmin(1)).all()


def test_icp_recovers_from_a_perturbed_start():
    p, _ = t14.syn.synthetic(seed=0)
    a = reg1.voxel_downsample(p, 0.003)
    rot_true = t14.rot_y(20.0) @ t14.rot_z(180.0)
    t_true = np.array([0.2, 0.1, -0.3])
    b = reg1.voxel_downsample(a @ rot_true.T + t_true, 0.003)
    start = (t14.rot_z(1.5) @ rot_true, t_true + np.array([0.004, -0.003, 0.002]))
    out = icp_mod.icp(a, b, start, IC)
    assert (
        icp_mod.mean_displacement(a, (out["R"], out["t"]), (rot_true, t_true)) < 0.001
    )


def test_icp_converges_only_at_the_final_gate():
    p, _ = t14.syn.synthetic(seed=0)
    a = reg1.voxel_downsample(p, 0.003)
    out = icp_mod.icp(a, a, (np.eye(3), np.zeros(3)), IC)
    assert out["converged"] and out["iterations"] >= IC["max_iterations"] * (
        len(IC["gate_schedule_m"]) - 1
    ) // len(IC["gate_schedule_m"])


def test_icp_requires_correspondences():
    a = np.zeros((300, 3))
    b = np.ones((300, 3))
    with pytest.raises(icp_mod.Unavailable):
        icp_mod.icp(a, b, (np.eye(3), np.zeros(3)), IC)


def test_block_split_is_deterministic_and_blocky():
    rng = np.random.default_rng(2)
    pts = rng.uniform(0, 0.2, (4000, 3))
    m1, m2 = icp_mod.block_split(pts, 0.012), icp_mod.block_split(pts, 0.012)
    assert (m1 == m2).all() and 0.3 < m1.mean() < 0.7
    same_block = np.floor(pts / 0.012).astype(int)
    key = same_block[:, 0] * 10_000 + same_block[:, 1] * 100 + same_block[:, 2]
    for k in np.unique(key)[:20]:
        assert len(set(m1[key == k])) == 1  # one decision per block


def test_perturbations_are_defined():
    perts = icp_mod.perturbations(CFG["stability"], np.array([0.0, 0.0, 1.0]))
    assert len(perts) == 4 and all(r.shape == (3, 3) for r, _ in perts)


def good_result():
    held = {
        "median_m": 0.002,
        "p90_m": 0.005,
        "overlap_fraction": 0.5,
        "inlier_rate_gate_free": 0.9,
    }
    return {
        "held_out": held,
        "alternatives": {k: {"inlier_rate_gate_free": 0.3} for k in reg1.FLIPS},
        "stability": {"max_mean_displacement_m": 0.0005},
        "icp": {"fit": {"converged": True}, "all": {"converged": True}},
        "init_to_final_mean_displacement_m": 0.006,
        "fused_minus_b_only_mm": {k: 0.5 for k in ("E02", "E03", "E04", "E05", "E08")},
        "fit_vs_all_mean_displacement_m": 0.0003,
        "fused_validation": {
            "n_valid": 5,
            "pass_fraction": 1.0,
            "scale_ok": True,
            "post_fit_ok": True,
            "l1_main_ok": True,
        },
    }


def test_classify_precedence():
    r = good_result()
    assert icp_mod.classify(r, CFG) == "A"
    assert icp_mod.classify({**r, "error": "x"}, CFG) == "D"
    assert (
        icp_mod.classify(
            {**r, "fused_validation": {**r["fused_validation"], "n_valid": 3}}, CFG
        )
        == "D"
    )
    assert (
        icp_mod.classify({**r, "held_out": {**r["held_out"], "median_m": 0.01}}, CFG)
        == "C"
    )
    assert (
        icp_mod.classify(
            {**r, "fused_validation": {**r["fused_validation"], "pass_fraction": 0.4}},
            CFG,
        )
        == "C"
    )
    assert (
        icp_mod.classify(
            {**r, "fused_validation": {**r["fused_validation"], "l1_main_ok": False}},
            CFG,
        )
        == "B"
    )
    assert (
        icp_mod.classify({**r, "stability": {"max_mean_displacement_m": 0.01}}, CFG)
        == "B"
    )
    assert (
        icp_mod.classify(
            {
                **r,
                "alternatives": {
                    "flip_x": {"inlier_rate_gate_free": 0.89},
                    **{k: {"inlier_rate_gate_free": 0.3} for k in ("flip_y", "flip_z")},
                },
            },
            CFG,
        )
        == "B"
    )
    assert (
        icp_mod.classify({k: v for k, v in r.items() if k != "alternatives"}, CFG)
        == "B"
    )  # fail closed


def test_run_integration_and_cli(tmp_path, monkeypatch):
    p, c = t14.syn.synthetic(seed=0)
    q = t14.second_capture(
        p, t14.rot_y(20.0) @ t14.rot_z(180.0), np.array([0.2, 0.1, -0.3])
    )
    clouds = {"A": (p, c), "B": (q, c)}
    monkeypatch.setattr(
        icp_mod.base,
        "load_geometry",
        lambda label, cfg: (*clouds[label], {"support_y_m": -9.0}),
    )
    monkeypatch.setattr(
        icp_mod.base.common,
        "roi_masks",
        lambda pts, roi: (np.ones(len(pts), bool), np.ones(len(pts), bool)),
    )
    out, ply = tmp_path / "o.json", tmp_path / "f.ply"
    argv = [
        "--protocol-sha256",
        icp_mod.PROTOCOL_SHA256,
        "--out",
        str(out),
        "--fused-ply",
        str(ply),
    ]
    assert icp_mod.main(argv) == 0
    result = json.loads(out.read_text())
    assert result["outcome"] in set("ABCD")
    assert (
        result["held_out"]["median_m"] < 0.003
        and len(result["stability"]["mean_displacements_m"]) == 4
    )
    assert result["provenance"]["fused_ply_sha256"] == icp_mod.common.sha256_file(ply)
    assert icp_mod.main(argv) == 1
    assert (
        icp_mod.main(["--protocol-sha256", "0" * 64, "--out", str(tmp_path / "x.json")])
        == 1
    )
    assert not (tmp_path / "x.json").exists()
