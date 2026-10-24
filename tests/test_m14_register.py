import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from scripts import m14_register as m14

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("syn", ROOT / "tests" / "test_m12_02.py")
syn = importlib.util.module_from_spec(spec)
spec.loader.exec_module(syn)
CFG = json.loads((ROOT / "configs/m14-01-registration-v1.json").read_text())
EXT = syn.CFG["v1"]
REG = CFG["registration"]


def rot_z(deg):
    a = np.deg2rad(deg)
    return np.array([[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]])


def rot_y(deg):
    a = np.deg2rad(deg)
    return np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])


def second_capture(p, rot, t, seed=5):
    rng = np.random.default_rng(seed)
    return p @ rot.T + t + rng.normal(0, 0.0005, p.shape)


def test_frame_is_orientation_independent_and_recovers_motion():
    p, c = syn.synthetic(seed=0)
    flip = rot_z(
        180.0
    )  # upside down about the long axis: the plate normal and the axle reverse
    rot_true = rot_y(37.0) @ flip
    t_true = np.array([0.4, -0.1, 0.25])
    q = second_capture(p, rot_true, t_true)
    fa = m14.robot_frame(p, c, EXT, REG)
    fb = m14.robot_frame(q, c, EXT, REG)
    rot, t = m14.register(fa, fb)
    assert m14.rotation_angle_deg(rot, rot_true) < 0.5
    probe = p[::997]
    assert np.abs(probe @ rot.T + t - (probe @ rot_true.T + t_true)).max() < 0.006


def test_frames_are_right_handed_and_orthonormal():
    p, c = syn.synthetic(seed=1)
    f = m14.robot_frame(p, c, EXT, REG)
    assert np.allclose(f["R"].T @ f["R"], np.eye(3), atol=1e-9)
    assert np.linalg.det(f["R"]) == pytest.approx(1.0)


def test_symmetric_plate_is_unavailable():
    p, c = syn.synthetic(seed=2)
    plate = np.all(c == [190, 150, 110], axis=1)
    lam = p[:, 2] + 0.4
    keep = ~plate | (np.abs(lam) <= 0.083)  # symmetric about the axle
    with pytest.raises(m14.Unavailable):
        m14.robot_frame(p[keep], c[keep], EXT, REG)


def test_other_unavailable_paths():
    p, c = syn.synthetic(seed=3)
    with pytest.raises(m14.Unavailable):
        m14.robot_frame(p, c, EXT, {**REG, "min_plate_axle_offset_m": 1.0})


def test_frame_repeatability_runs():
    p, c = syn.synthetic(seed=4)
    ref = m14.robot_frame(p, c, EXT, REG)
    out = m14.frame_repeatability(p, c, EXT, {**REG, "resamples": 3}, ref)
    assert out["resamples_available"] == 3 and out["rotation_deg_max"] < 1.0


def test_alternative_flips_are_worse_than_the_adopted_registration():
    p, c = syn.synthetic(seed=0)
    q = second_capture(p, rot_y(20.0) @ rot_z(180.0), np.array([0.2, 0.1, -0.3]))
    fa = m14.robot_frame(p, c, EXT, REG)
    fb = m14.robot_frame(q, c, EXT, REG)
    rot, t = m14.register(fa, fb)
    adopted = m14.overlap_stats(p @ rot.T + t, q, REG)
    alts = m14.alternative_overlaps(p, fa, fb, q, REG)
    assert set(alts) == {"flip_x", "flip_y", "flip_z"}
    for alt in alts.values():
        assert (
            alt["inlier_rate_gate_free"]
            + CFG["thresholds"]["discrimination_inlier_margin"]
            <= adopted["inlier_rate_gate_free"]
        )
    assert adopted["inlier_rate_gate_free"] > 0.5


def test_overlap_stats_and_fuse():
    rng = np.random.default_rng(0)
    b = rng.uniform(0, 0.1, (5000, 3))
    a = np.vstack(
        [b[:2000] + rng.normal(0, 0.0005, (2000, 3)), rng.uniform(0.3, 0.4, (500, 3))]
    )
    stats = m14.overlap_stats(a, b, REG)
    assert 0.5 < stats["overlap_fraction"] < 1.0
    assert stats["median_m"] < 0.003
    cb = np.zeros((len(b), 3), np.uint8)
    ca = np.ones((len(a), 3), np.uint8)
    fp, fc = m14.fuse(b, cb, a, ca, REG)
    assert len(fp) == len(fc)
    assert len(b) <= len(fp) <= len(b) + len(a)
    assert (
        fc[: len(b)].max() == 0 and fc[len(b) :].min() == 1
    )  # B first, only A extras after


def test_nearest_distance_matches_bruteforce():
    rng = np.random.default_rng(3)
    s, d = rng.normal(size=(50, 3)), rng.normal(size=(80, 3))
    ref = np.sqrt(((s[:, None] - d[None]) ** 2).sum(-1)).min(1)
    assert np.allclose(m14.nearest_distance(s, d, chunk=7), ref, atol=1e-9)


def test_classify_precedence():
    t = CFG["thresholds"]
    good_fused = {
        "n_valid": 5,
        "pass_fraction": 1.0,
        "scale_ok": True,
        "post_fit_ok": True,
        "l1_main_ok": True,
    }
    rep = {"resamples_available": 10, "rotation_deg_max": 0.5, "origin_m_max": 0.001}
    base = {
        "registration": {"ok": 1},
        "frame_repeatability": {"A": rep, "B": rep},
        "overlap": {
            "median_m": 0.002,
            "p90_m": 0.005,
            "overlap_fraction": 0.2,
            "inlier_rate_gate_free": 0.8,
        },
        "fused_validation": good_fused,
        "alternatives": {k: {"inlier_rate_gate_free": 0.3} for k in m14.FLIPS},
    }
    assert m14.classify(base, CFG) == "A"
    assert (
        m14.classify({k: v for k, v in base.items() if k != "alternatives"}, CFG) == "B"
    )  # fail closed
    assert (
        m14.classify(
            {**base, "alternatives": {"flip_x": {"inlier_rate_gate_free": 0.3}}}, CFG
        )
        == "B"
    )
    assert m14.classify({**base, "registration": {"error": "x"}}, CFG) == "D"
    assert (
        m14.classify({**base, "fused_validation": {**good_fused, "n_valid": 3}}, CFG)
        == "D"
    )
    assert (
        m14.classify({**base, "overlap": {**base["overlap"], "median_m": 0.01}}, CFG)
        == "C"
    )
    assert (
        m14.classify(
            {**base, "fused_validation": {**good_fused, "pass_fraction": 0.4}}, CFG
        )
        == "C"
    )
    assert (
        m14.classify(
            {**base, "fused_validation": {**good_fused, "l1_main_ok": False}}, CFG
        )
        == "B"
    )
    bad_rep = {**rep, "rotation_deg_max": t["rotation_deg_max"] + 1}
    assert (
        m14.classify({**base, "frame_repeatability": {"A": bad_rep, "B": rep}}, CFG)
        == "B"
    )


def test_protocol_pinned(tmp_path, capsys):
    assert m14.protocol_config()["issue"] == 162
    assert (
        m14.main(["--protocol-sha256", "0" * 64, "--out", str(tmp_path / "x.json")])
        == 1
    )
    assert not (tmp_path / "x.json").exists()


def test_run_integration_with_synthetic_captures(tmp_path, monkeypatch):
    p, c = syn.synthetic(seed=0)
    q = second_capture(p, rot_y(20.0) @ rot_z(180.0), np.array([0.2, 0.1, -0.3]))
    clouds = {"A": (p, c), "B": (q, c)}
    monkeypatch.setattr(
        m14.base,
        "load_geometry",
        lambda label, cfg: (*clouds[label], {"support_y_m": -9.0}),
    )
    monkeypatch.setattr(
        m14.base.common,
        "roi_masks",
        lambda pts, roi: (np.ones(len(pts), bool), np.ones(len(pts), bool)),
    )
    out = tmp_path / "o.json"
    ply = tmp_path / "f.ply"
    assert (
        m14.main(
            [
                "--protocol-sha256",
                m14.PROTOCOL_SHA256,
                "--out",
                str(out),
                "--fused-ply",
                str(ply),
            ]
        )
        == 0
    )
    result = json.loads(out.read_text())
    assert result["outcome"] in set("ABCD")
    assert result["provenance"]["fused_ply_sha256"] == m14.common.sha256_file(ply)
    assert set(result["alternatives"]) == {"flip_x", "flip_y", "flip_z"}
    assert 0.0 <= result["a_contribution_fraction"] <= 1.0
    assert (
        m14.main(
            [
                "--protocol-sha256",
                m14.PROTOCOL_SHA256,
                "--out",
                str(tmp_path / "o2.json"),
                "--fused-ply",
                str(ply),
            ]
        )
        == 1
    )
