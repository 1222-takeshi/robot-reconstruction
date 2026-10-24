import json
from pathlib import Path

import numpy as np
import pytest

from scripts import m12_02_dimensions as v2
from scripts import m12_02_evaluate as ev

CFG = json.loads(
    Path(__file__)
    .resolve()
    .parents[1]
    .joinpath("configs/m12-02-dimensional-validation-v2.json")
    .read_text()
)
R, W, SP = 0.038, 0.044, 0.108
PLATE = (0.121, -0.083, 0.131, -0.016)  # x width, z0, z1, y


def synthetic(seed=0, tail=True, noise=0.0005):
    rng = np.random.default_rng(seed)
    pts, cols = [], []
    for sx in (-1, 1):
        n = 12000
        th = rng.uniform(0, 2 * np.pi, n)
        x = sx * SP / 2 + rng.uniform(-W / 2, W / 2, n)
        pts.append(np.c_[x, R * np.cos(th), R * np.sin(th)])
        cols.append(np.tile([30, 30, 30], (n, 1)))
        if (
            tail
        ):  # sparse black structure on the same radius extending outward (motor-like)
            m = 400
            th = rng.uniform(0, 2 * np.pi, m)
            x = sx * (SP / 2 + W / 2) + sx * rng.uniform(0.0, 0.05, m)
            pts.append(np.c_[x, R * np.cos(th), R * np.sin(th)])
            cols.append(np.tile([30, 30, 30], (m, 1)))
        hub = 3000
        th = rng.uniform(0, 2 * np.pi, hub)
        r = 0.025 * np.sqrt(rng.uniform(0, 1, hub))
        face = sx * (SP / 2 + W / 2 + 0.002)
        pts.append(np.c_[np.full(hub, face), r * np.cos(th), r * np.sin(th)])
        cols.append(np.tile([200, 170, 40], (hub, 1)))
    n = 30000
    pts.append(
        np.c_[
            rng.uniform(-PLATE[0] / 2, PLATE[0] / 2, n),
            np.full(n, PLATE[3]),
            rng.uniform(PLATE[1], PLATE[2], n),
        ]
    )
    cols.append(np.tile([190, 150, 110], (n, 1)))
    p = np.vstack(pts)
    return p + rng.normal(0, noise, p.shape) + np.array([0.3, -0.4, -0.4]), np.vstack(
        cols
    )


def test_recovers_known_v2_dimensions_despite_tail():
    p, c = synthetic()
    d = v2.extract(p, c, CFG)["dimensions"]
    mm = {k: v["value_m"] * 1000 for k, v in d.items() if v["available"]}
    assert set(mm) == set(v2.DIMENSIONS_V2)
    assert mm["E01"] == pytest.approx(44, abs=3)
    assert mm["E02"] == pytest.approx(214, abs=4)
    assert mm["E03"] == pytest.approx(83 - 38, abs=4)
    assert mm["E04"] == pytest.approx(131 - 38, abs=4)
    assert mm["E05"] == pytest.approx(50, abs=3)
    assert mm["E06"] == pytest.approx(76, abs=2)
    # E07 is the unchanged M12-01 definition (percentile axial range), so the tail inflates it here
    assert mm["E07"] > 160
    assert mm["E08"] == pytest.approx((SP + W + 0.004) * 1000, abs=3)


def test_v1_percentile_width_would_include_tail_but_v2_does_not():
    p, c = synthetic()
    v1 = v2.base.extract(p, c, CFG["v1"])["dimensions"]
    assert v1["D02"]["value_m"] * 1000 > 55
    assert v2.extract(p, c, CFG)["dimensions"]["E01"]["value_m"] * 1000 < 50


def test_missing_hubs_make_hub_dimensions_unavailable_only():
    p, c = synthetic()
    c = np.where(np.all(c == [200, 170, 40], axis=1)[:, None], [30, 30, 30], c)
    d = v2.extract(p, c, CFG)["dimensions"]
    assert all(not v["available"] for v in d.values())  # without hubs there is no frame


def test_deterministic():
    p, c = synthetic()
    assert v2.extract(p, c, CFG) == v2.extract(p, c, CFG)


def test_run_and_cli(tmp_path, capsys, monkeypatch):
    p, c = synthetic()
    monkeypatch.setattr(
        v2.base, "load_geometry", lambda label, config: (p, c, {"support_y_m": -9.0})
    )
    monkeypatch.setattr(
        v2.common,
        "roi_masks",
        lambda pts, roi: (np.ones(len(pts), bool), np.ones(len(pts), bool)),
    )
    cfg = {**CFG, "repeatability": {"resamples": 2, "seed": 1, "fraction": 0.7}}
    out = v2.run("A", cfg)
    assert out["dimensions_mm"]["E02"]["available"]
    assert out["repeatability"]["E02"]["resamples_available"] == 2
    target = tmp_path / "o.json"
    assert v2.main(
        ["--label", "A", "--protocol-sha256", v2.PROTOCOL_SHA256, "--out", str(target)]
    ) in (0, 1)
    assert (
        v2.main(
            [
                "--label",
                "A",
                "--protocol-sha256",
                "0" * 64,
                "--out",
                str(tmp_path / "x.json"),
            ]
        )
        == 1
    )
    assert not (tmp_path / "x.json").exists()


def extraction(values, sd=0.0005):
    return {
        "dimensions_mm": {
            k: {"available": True, "value_mm": v} for k, v in values.items()
        },
        "repeatability": {k: {"sd_m": sd} for k in values},
    }


GOOD = {
    "E01": 25.0,
    "E02": 200.0,
    "E03": 45.0,
    "E04": 93.0,
    "E05": 52.0,
    "E06": 67.0,
    "E07": 150.0,
    "E08": 148.0,
}


def truth(scale=1.0, only=None):
    return {
        k: {
            "readings_mm": [v * scale - 0.1, v * scale, v * scale + 0.1],
            "resolution_mm": 0.01,
        }
        for k, v in GOOD.items()
        if only is None or k in only
    }


def test_outcome_a_and_confirm_not_scored():
    r = ev.evaluate({"A": extraction(GOOD), "B": extraction(GOOD)}, truth(), CFG)
    assert r["outcome"] == "A" and r["A"]["l1_main_ok"]
    assert set(r["A"]["dims"]) == set(CFG["outcome_dimension_ids"])
    assert set(r["confirmatory_not_scored"]["A"]) == set(CFG["confirm_dimension_ids"])


def test_l1_main_downgrades_a_to_b():
    off = {**GOOD, "E02": 208.0}  # +4% on the main dimension, others within tolerance
    r = ev.evaluate({"A": extraction(off), "B": extraction(GOOD)}, truth(), CFG)
    assert r["outcome"] == "B"


def test_d_when_too_few_blind_truths():
    r = ev.evaluate(
        {"A": extraction(GOOD), "B": extraction(GOOD)}, truth(only=("E02", "E03")), CFG
    )
    assert r["outcome"] == "D"


def test_build_truth_merges_left_right_and_maps_confirm():
    raw = {
        "E02": {"readings_mm": [200, 200.5, 199.5], "resolution_mm": 0.5},
        "E05_left": {"readings_mm": [52.0, 52.1, 52.0], "resolution_mm": 0.01},
        "E05_right": {"readings_mm": [51.9, 52.0, 52.0], "resolution_mm": 0.05},
        "E03": {"readings_mm": [1, 2], "resolution_mm": 0.1},
    }
    old = {
        "D02": {"readings_mm": [24.6] * 3, "resolution_mm": 0.01},
        "D01": {"readings_mm": [67.2] * 3, "resolution_mm": 0.01},
    }
    t = ev.build_truth(raw, old, CFG)
    assert len(t["E05"]["readings_mm"]) == 6 and t["E05"]["resolution_mm"] == 0.05
    assert t["E01"] == old["D02"] and t["E06"] == old["D01"] and "E07" not in t
    assert (
        ev.v1.reference(t["E03"]) is None
    )  # only two readings: not valid, never an error
    assert "E04" not in t


def test_cli_end_to_end(tmp_path, capsys):
    a, b, t, o, s = (
        tmp_path / n for n in ("a.json", "b.json", "t.json", "o.json", "s.json")
    )
    a.write_text(json.dumps(extraction(GOOD)))
    b.write_text(json.dumps(extraction(GOOD)))
    full = truth()
    t.write_text(
        json.dumps({k: v for k, v in full.items() if k in CFG["outcome_dimension_ids"]})
    )
    o.write_text(
        json.dumps({old: full[new] for new, old in CFG["truth_mapping"].items()})
    )
    s.write_text(
        json.dumps(
            {
                "extraction_sha256": {
                    "A": ev.common.sha256_file(a),
                    "B": ev.common.sha256_file(b),
                }
            }
        )
    )
    argv = [
        "--extraction-a", str(a), "--extraction-b", str(b), "--raw-truth", str(t), "--m12-01-truth", str(o),
        "--sealed", str(s), "--protocol-sha256", v2.PROTOCOL_SHA256, "--out", str(tmp_path / "o2.json"),
    ]  # fmt: skip
    assert ev.main(argv) == 0
    assert capsys.readouterr().out.strip() == "A"
    assert "inputs_sha256" in json.loads((tmp_path / "o2.json").read_text())
    assert ev.main(argv) == 1
    s.write_text(json.dumps({"extraction_sha256": {"A": "0" * 64, "B": "0" * 64}}))
    argv[-1] = str(tmp_path / "p.json")
    assert ev.main(argv) == 1
    assert not (tmp_path / "p.json").exists()
