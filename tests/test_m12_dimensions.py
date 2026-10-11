import json
from pathlib import Path

import numpy as np
import pytest

from scripts import m12_dimensions as m

CFG = json.loads(
    Path(__file__)
    .resolve()
    .parents[1]
    .joinpath("configs/m12-01-dimensional-validation-v1.json")
    .read_text()
)["extraction"]

TIRE_R, TIRE_W, SPACING = 0.038, 0.044, 0.108
PLATE = {"x": 0.121, "z0": -0.083, "z1": 0.131, "y": -0.016}


def synthetic(seed=0, flip=False, noise=0.0005, rotate=None):
    rng = np.random.default_rng(seed)
    pts, cols = [], []
    for sx in (-1, 1):
        n = 12000
        th = rng.uniform(0, 2 * np.pi, n)
        r = TIRE_R * np.sqrt(rng.uniform(0.7, 1.0, n))
        r[: n // 2] = TIRE_R  # tread
        x = sx * SPACING / 2 + rng.uniform(-TIRE_W / 2, TIRE_W / 2, n)
        pts.append(np.c_[x, r * np.cos(th), r * np.sin(th)])
        cols.append(np.tile([30, 30, 30], (n, 1)))
        hub = 3000
        th = rng.uniform(0, 2 * np.pi, hub)
        r = 0.025 * np.sqrt(rng.uniform(0, 1, hub))
        pts.append(
            np.c_[
                np.full(hub, sx * (SPACING / 2 + TIRE_W / 2 + 0.002)),
                r * np.cos(th),
                r * np.sin(th),
            ]
        )
        cols.append(np.tile([200, 170, 40], (hub, 1)))
    n = 30000
    pts.append(
        np.c_[
            rng.uniform(-PLATE["x"] / 2, PLATE["x"] / 2, n),
            np.full(n, PLATE["y"]),
            rng.uniform(PLATE["z0"], PLATE["z1"], n),
        ]
    )
    cols.append(np.tile([190, 150, 110], (n, 1)))
    p = np.vstack(pts) + rng.normal(0, noise, (sum(len(a) for a in pts), 3))
    c = np.vstack(cols)
    if flip:
        p = p * np.array([1, -1, -1])
    if rotate is not None:
        p = p @ rotate.T
    return p + np.array([0.3, -0.4, -0.4]), c


def test_recovers_known_dimensions_upright_and_flipped():
    for flip in (False, True):
        p, c = synthetic(flip=flip)
        d = m.extract(p, c, CFG)["dimensions"]
        mm = {k: v["value_m"] * 1000 for k, v in d.items() if v["available"]}
        assert set(mm) == set(m.DIMENSIONS)
        assert mm["D01"] == pytest.approx(76, abs=2)
        assert mm["D02"] == pytest.approx(44, abs=2)
        assert mm["D03"] == pytest.approx(152, abs=3)
        assert mm["D04"] == pytest.approx(214, abs=3)
        assert mm["D05"] == pytest.approx(121, abs=3)
        assert mm["D06"] == pytest.approx(83, abs=3)
        assert mm["D07"] == pytest.approx(131, abs=3)
        assert mm["D08"] == pytest.approx(108, abs=2)


def test_rotation_invariant():
    a = np.deg2rad(37)
    rot = np.array([[np.cos(a), 0, np.sin(a)], [0, 1, 0], [-np.sin(a), 0, np.cos(a)]])
    p, c = synthetic(rotate=rot)
    d = m.extract(p, c, CFG)["dimensions"]
    assert d["D04"]["value_m"] * 1000 == pytest.approx(214, abs=3)
    assert d["D01"]["value_m"] * 1000 == pytest.approx(76, abs=2)


def test_scale_equivariant():
    p, c = synthetic()
    base = m.extract(p, c, CFG)["dimensions"]
    shrunk = m.extract(p * 0.9, c, CFG)["dimensions"]
    # a pure-scale change must scale every dimension equally only if parameters were scale-free;
    # here it must at least not change availability, which the interpretation rule relies on
    assert {k: v["available"] for k, v in base.items()} == {
        k: v["available"] for k, v in shrunk.items()
    }


def test_missing_hubs_make_everything_unavailable():
    p, c = synthetic()
    c = np.where(np.all(c == [200, 170, 40], axis=1)[:, None], [30, 30, 30], c)
    d = m.extract(p, c, CFG)["dimensions"]
    assert all(not v["available"] for v in d.values())
    assert all("reason" in v for v in d.values())


def test_missing_plate_keeps_tire_dimensions():
    p, c = synthetic()
    c = np.where(np.all(c == [190, 150, 110], axis=1)[:, None], [30, 30, 30], c)
    d = m.extract(p, c, CFG)["dimensions"]
    for k in ("D01", "D02", "D03", "D08"):
        assert d[k]["available"]
    for k in ("D04", "D05", "D06", "D07"):
        assert not d[k]["available"]


def test_deterministic():
    p, c = synthetic()
    a = m.extract(p, c, CFG)
    b = m.extract(p, c, CFG)
    assert a["dimensions"] == b["dimensions"]


def test_protocol_pinned_and_cli_rejects_wrong_hash(tmp_path, capsys):
    config = m.protocol_config()
    assert {d["id"] for d in config["dimensions"]} == set(m.DIMENSIONS)
    assert (
        m.main(
            [
                "--label",
                "A",
                "--protocol-sha256",
                "0" * 64,
                "--out",
                str(tmp_path / "o.json"),
            ]
        )
        == 1
    )
    assert "mismatch" in capsys.readouterr().err
    assert not (tmp_path / "o.json").exists()


def test_cli_refuses_existing_output(tmp_path):
    out = tmp_path / "o.json"
    out.write_text("{}")
    assert (
        m.main(
            ["--label", "A", "--protocol-sha256", m.PROTOCOL_SHA256, "--out", str(out)]
        )
        == 1
    )
    assert out.read_text() == "{}"


def test_robot_points_crops_below_min_height():
    roi = {"support_y_m": 0.0}
    xyz = np.array([[0.0, 0.01, 0.0], [0.0, 0.05, 0.0]])
    colors = np.zeros((2, 3), dtype=np.uint8)
    original = m.common.roi_masks
    m.common.roi_masks = lambda p, r: (np.ones(len(p), bool), np.ones(len(p), bool))
    try:
        pts, _ = m.robot_points(xyz, colors, roi, {"robot": {"min_height_m": 0.03}})
    finally:
        m.common.roi_masks = original
    assert len(pts) == 1 and pts[0][1] == 0.05


def test_half_tire_visible_as_after_support_crop():
    p, c = synthetic()
    keep = p[:, 1] >= -0.4 + 0.001  # tire centres sit at y = -0.4; lower half removed
    d = m.extract(p[keep], c[keep], CFG)["dimensions"]
    assert d["D01"]["available"]
    assert d["D01"]["value_m"] * 1000 == pytest.approx(76, abs=3)
    assert d["D03"]["value_m"] * 1000 == pytest.approx(152, abs=3)


def test_cli_prints_only_hash(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(
        m, "run", lambda label, config: {"dimensions_mm": {"D01": {"value_mm": 1.0}}}
    )
    out = tmp_path / "o.json"
    assert (
        m.main(
            ["--label", "A", "--protocol-sha256", m.PROTOCOL_SHA256, "--out", str(out)]
        )
        == 0
    )
    assert capsys.readouterr().out.strip() == m.common.sha256_file(out)


def test_run_uses_extraction_section(monkeypatch):
    p, c = synthetic()
    cfg = m.protocol_config()
    monkeypatch.setattr(
        m, "load_geometry", lambda label, config: (p, c, {"support_y_m": -9.0})
    )
    monkeypatch.setattr(
        m.common,
        "roi_masks",
        lambda pts, roi: (np.ones(len(pts), bool), np.ones(len(pts), bool)),
    )
    cfg = {
        **cfg,
        "extraction": {
            **cfg["extraction"],
            "repeatability": {"resamples": 2, "seed": 1, "fraction": 0.7},
        },
    }
    out = m.run("A", cfg)
    assert out["dimensions_mm"]["D01"]["available"]
    assert out["repeatability"]["D01"]["resamples_available"] == 2
