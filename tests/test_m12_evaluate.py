import json
from pathlib import Path

import pytest

from scripts import m12_dimensions as dims
from scripts import m12_evaluate as ev

CFG = json.loads(
    Path(__file__)
    .resolve()
    .parents[1]
    .joinpath("configs/m12-01-dimensional-validation-v1.json")
    .read_text()
)
G = dict(
    zip(
        dims.DIMENSIONS,
        [62.0, 58.0, 148.0, 196.0, 134.0, 71.0, 125.0, 90.0],
        strict=True,
    )
)


def extraction(scale=1.0, drop=(), offset=None):
    d, r = {}, {}
    for k, v in G.items():
        value = v * scale + (offset or {}).get(k, 0.0)
        d[k] = {"available": k not in drop, "value_mm": value}
        r[k] = {"sd_m": 0.0005}
    return {"dimensions_mm": d, "repeatability": r}


def truth(scale=1.0):
    return {
        k: {
            "readings_mm": [v * scale - 0.1, v * scale, v * scale + 0.1],
            "resolution_mm": 0.1,
        }
        for k, v in G.items()
    }


def test_reference_requires_three_readings():
    with pytest.raises(ValueError):
        ev.reference({"readings_mm": [1, 2], "resolution_mm": 0.1})


def test_outcome_a_when_everything_matches():
    r = ev.evaluate({"A": extraction(), "B": extraction()}, truth(), CFG)
    assert r["outcome"] == "A"
    assert r["A"]["scale_ok"] and r["A"]["post_fit_ok"] and r["ab_consistent"]
    assert r["offset_interpretation"] == "lidar_or_alignment_bias"


def test_scale_error_is_not_rescued():
    r = ev.evaluate(
        {"A": extraction(scale=0.9), "B": extraction(scale=0.9)}, truth(), CFG
    )
    assert r["outcome"] == "C"
    assert r["A"]["s_diag_minus_1"] == pytest.approx(1 / 0.9 - 1, abs=1e-3)
    assert r["offset_interpretation"] == "colmap_metric_scale_error"


def test_one_good_capture_is_b():
    r = ev.evaluate({"A": extraction(), "B": extraction(scale=0.9)}, truth(), CFG)
    assert r["outcome"] == "B"


def test_too_few_valid_dimensions_is_d():
    r = ev.evaluate(
        {"A": extraction(drop=("D01", "D02", "D03", "D04", "D05")), "B": extraction()},
        truth(),
        CFG,
    )
    assert r["outcome"] == "D"


def test_cli(tmp_path, capsys):
    paths = {}
    for name, obj in (("a", extraction()), ("b", extraction()), ("t", truth())):
        paths[name] = tmp_path / f"{name}.json"
        paths[name].write_text(json.dumps(obj))
    out = tmp_path / "o.json"
    argv = [
        "--extraction-a", str(paths["a"]), "--extraction-b", str(paths["b"]), "--truth", str(paths["t"]),
        "--protocol-sha256", dims.PROTOCOL_SHA256, "--out", str(out),
    ]  # fmt: skip
    assert ev.main(argv) == 0
    assert capsys.readouterr().out.strip() == "A"
    assert ev.main(argv) == 1  # output exists
    bad = [*argv[:6], "--protocol-sha256", "0" * 64, "--out", str(tmp_path / "x.json")]
    assert ev.main(bad) == 1
    assert not (tmp_path / "x.json").exists()
