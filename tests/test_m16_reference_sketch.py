import json
from pathlib import Path

import pytest

from scripts import m16_reference_sketch as sk

ROOT = Path(__file__).resolve().parents[1]


def params():
    return sk.parameters(
        json.loads(sk.GT1.read_text()),
        json.loads(sk.GT2.read_text()),
        json.loads(sk.HEIGHT.read_text()),
    )


def parse_dxf(text: str) -> list[dict]:
    lines = text.splitlines()
    pairs = [(int(lines[i]), lines[i + 1]) for i in range(0, len(lines) - 1, 2)]
    ents, cur, in_entities = [], None, False
    for code, val in pairs:
        if code == 2 and val == "ENTITIES":
            in_entities = True
        if code == 0 and val == "ENDSEC":
            in_entities = False
        if code == 0 and in_entities:
            cur = {"type": val}
            ents.append(cur)
        elif cur is not None and in_entities:
            cur.setdefault(code, []).append(val) if code not in (
                8,
                1,
            ) else cur.__setitem__(code, val)
    return ents


def test_parameters_use_the_recorded_readings():
    p = params()
    assert p["tire_diameter_mm"] == pytest.approx(67.2, abs=0.05)
    assert p["tire_width_mm"] == pytest.approx(24.6, abs=0.05)
    assert p["overall_width_mm"] == pytest.approx(151.8, abs=0.05)
    assert p["plate_width_mm"] == pytest.approx(99.3, abs=0.05)
    assert p["plate_length_measured_mm"] == pytest.approx(206.3, abs=0.05)
    assert p["plate_rear_x_mm"] < 0 < p["plate_front_x_mm"]
    assert p["tire_centre_spacing_mm"] == pytest.approx(
        p["overall_width_mm"] - p["tire_width_mm"]
    )


def test_consistency_records_redundant_measurement_differences():
    rows = sk.consistency(params())
    assert len(rows) == 3 and all(
        {"name", "a_mm", "b_mm", "diff_mm"} <= set(r) for r in rows
    )
    assert (
        abs(rows[0]["diff_mm"]) < 3
        and abs(rows[1]["diff_mm"]) < 3
        and abs(rows[2]["diff_mm"]) < 3
    )


def test_dxf_is_wellformed_in_mm_with_expected_entities(tmp_path):
    d, j = tmp_path / "s.dxf", tmp_path / "s.json"
    assert sk.main(["--out-dxf", str(d), "--out-json", str(j)]) == 0
    text = d.read_text()
    assert "$INSUNITS" in text and "$ACADVER" in text and text.rstrip().endswith("EOF")
    assert text.count("LTYPE") >= 2 and "CONTINUOUS" in text
    ents = parse_dxf(text)
    kinds = [e["type"] for e in ents]
    assert kinds.count("CIRCLE") == 2 and kinds.count("TEXT") == 2
    assert (
        kinds.count("LINE") == 4 + 8 + 2 + 2
    )  # plate rect, two tire rects, two top axle lines, one side axle line + plate-top estimate
    p = params()
    xs = [
        float(v)
        for e in ents
        if e["type"] == "LINE"
        for v in e.get(10, []) + e.get(11, [])
    ]
    assert min(xs) < p["plate_rear_x_mm"] and max(xs) > p["plate_front_x_mm"]
    layers = {e[8] for e in ents}
    assert {"PLATE", "TIRES", "HUBS", "AXLE", "TEXT", "PLATE_TOP"} == layers
    data = json.loads(j.read_text())
    assert "consistency" in data and "parameters_mm" in data


def test_no_overwrite_and_hole_notice(tmp_path):
    d, j = tmp_path / "s.dxf", tmp_path / "s.json"
    d.write_text("x")
    assert (
        sk.main(["--out-dxf", str(d), "--out-json", str(j)]) == 1
        and d.read_text() == "x"
    )
    assert not j.exists()
    d.unlink()
    assert sk.main(["--out-dxf", str(d), "--out-json", str(j)]) == 0
    assert (
        "NOT modelled" in d.read_text()
        and "measured: floor to plate top" in d.read_text()
    )


def test_plate_top_height_from_the_floor_readings():
    p = params()
    assert p["plate_top_above_axle_mm"] == pytest.approx(
        46.833 - p["tire_diameter_mm"] / 2, abs=0.01
    )
    assert 12.5 < p["plate_top_above_axle_mm"] < 14.0
