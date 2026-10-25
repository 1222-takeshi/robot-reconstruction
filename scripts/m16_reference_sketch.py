#!/usr/bin/env python3
"""M16-02: measurement-based parametric reference sketch (DXF, mm) for the plate-top mount.

Dimensions come from the caliper / ruler readings recorded in M12-01 and M12-02 (means of the raw
readings); the plate-top height above the axle comes from the floor-to-plate-top readings minus the tire radius.
Frame: origin at the axle midpoint, +X toward the longer plate end, Y along the axle, Z up.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
GT1 = ROOT / "docs" / "m12-01-results" / "ground-truth.json"
GT2 = ROOT / "docs" / "m12-02-results" / "ground-truth.json"
HEIGHT = ROOT / "docs" / "m16-02-results" / "plate-height-measurement.json"
SIDE_VIEW_OFFSET_Y_MM = -250.0  # the side view is drawn below the top view


def mean_readings(raw: dict, *keys: str) -> float:
    vals = [v for k in keys for v in raw[k]]
    return float(np.mean(vals))


def parameters(gt1: dict, gt2: dict, height: dict) -> dict:
    r1, r2 = gt1["raw_readings_mm"], gt2["raw_readings_mm"]
    tire_d = mean_readings(r1, "D01_left", "D01_right")
    tire_w = mean_readings(r1, "D02_left", "D02_right")
    overall = mean_readings(r1, "D03")
    spacing_direct = mean_readings(r1, "D08")
    hub_d = mean_readings(r2, "E05")
    hub_faces = mean_readings(r2, "E08")
    plate_len = mean_readings(r2, "E02")
    plate_w = mean_readings(r1, "D05")
    end_short = mean_readings(r2, "E03")
    end_long = mean_readings(r2, "E04")
    spacing = overall - tire_w  # centre-plane spacing from two caliper readings
    radius = tire_d / 2.0
    rear, front = -(radius + end_short), radius + end_long
    return {
        "tire_diameter_mm": tire_d, "tire_width_mm": tire_w, "overall_width_mm": overall,
        "tire_centre_spacing_mm": spacing, "tire_centre_spacing_direct_mm": spacing_direct,
        "hub_diameter_mm": hub_d, "hub_face_spacing_mm": hub_faces,
        "plate_length_measured_mm": plate_len, "plate_width_mm": plate_w,
        "plate_rear_x_mm": rear, "plate_front_x_mm": front, "plate_length_from_ends_mm": front - rear,
        "plate_top_above_axle_mm": float(np.mean(height["floor_to_plate_top_readings_mm"])) - radius,
    }  # fmt: skip


def consistency(p: dict) -> list[dict]:
    """Differences between redundant measurements; recorded, never hidden."""
    return [
        {"name": "tire centre spacing: overall width - tire width vs direct reading", "a_mm": p["tire_centre_spacing_mm"], "b_mm": p["tire_centre_spacing_direct_mm"], "diff_mm": p["tire_centre_spacing_mm"] - p["tire_centre_spacing_direct_mm"]},
        {"name": "plate length: from the tire-tangent distances vs direct reading", "a_mm": p["plate_length_from_ends_mm"], "b_mm": p["plate_length_measured_mm"], "diff_mm": p["plate_length_from_ends_mm"] - p["plate_length_measured_mm"]},
        {"name": "hub face spacing vs overall width over tires", "a_mm": p["hub_face_spacing_mm"], "b_mm": p["overall_width_mm"], "diff_mm": p["hub_face_spacing_mm"] - p["overall_width_mm"]},
    ]  # fmt: skip


class Dxf:
    """Minimal R12 ASCII DXF writer (LINE, CIRCLE, TEXT) with layers."""

    def __init__(self, layers: dict[str, int]):
        self.layers = layers
        self.items: list[list[tuple[int, object]]] = []

    def line(self, layer, a, b):
        self.items.append(
            [
                (0, "LINE"),
                (8, layer),
                (10, a[0]),
                (20, a[1]),
                (30, 0.0),
                (11, b[0]),
                (21, b[1]),
                (31, 0.0),
            ]
        )

    def circle(self, layer, c, r):
        self.items.append(
            [(0, "CIRCLE"), (8, layer), (10, c[0]), (20, c[1]), (30, 0.0), (40, r)]
        )

    def text(self, layer, at, height, s):
        self.items.append(
            [
                (0, "TEXT"),
                (8, layer),
                (10, at[0]),
                (20, at[1]),
                (30, 0.0),
                (40, height),
                (1, s),
            ]
        )

    def rect(self, layer, x0, y0, x1, y1):
        for a, b in (
            ((x0, y0), (x1, y0)),
            ((x1, y0), (x1, y1)),
            ((x1, y1), (x0, y1)),
            ((x0, y1), (x0, y0)),
        ):
            self.line(layer, a, b)

    def dumps(self) -> str:
        out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009"]
        out += [
            "9",
            "$INSUNITS",
            "70",
            "4",
            "9",
            "$MEASUREMENT",
            "70",
            "1",
            "0",
            "ENDSEC",
        ]
        out += ["0", "SECTION", "2", "TABLES"]
        out += ["0", "TABLE", "2", "LTYPE", "70", "1"]
        out += [
            "0",
            "LTYPE",
            "2",
            "CONTINUOUS",
            "70",
            "0",
            "3",
            "Solid line",
            "72",
            "65",
            "73",
            "0",
            "40",
            "0.0",
        ]
        out += ["0", "ENDTAB"]
        out += ["0", "TABLE", "2", "LAYER", "70", str(len(self.layers))]
        for name, color in self.layers.items():
            out += [
                "0",
                "LAYER",
                "2",
                name,
                "70",
                "0",
                "62",
                str(color),
                "6",
                "CONTINUOUS",
            ]
        out += ["0", "ENDTAB", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
        for item in self.items:
            for code, value in item:
                out += [
                    str(code),
                    f"{value:.4f}" if isinstance(value, float) else str(value),
                ]
        out += ["0", "ENDSEC", "0", "EOF"]
        return "\n".join(out) + "\n"


def build(p: dict) -> Dxf:
    d = Dxf({"PLATE": 5, "TIRES": 3, "HUBS": 2, "AXLE": 1, "TEXT": 7, "PLATE_TOP": 6})
    r, w, half = (
        p["tire_diameter_mm"] / 2.0,
        p["tire_width_mm"],
        p["tire_centre_spacing_mm"] / 2.0,
    )
    # top view (X long, Y axle)
    d.rect(
        "PLATE",
        p["plate_rear_x_mm"],
        -p["plate_width_mm"] / 2,
        p["plate_front_x_mm"],
        p["plate_width_mm"] / 2,
    )
    for sign in (1, -1):
        yc = sign * half
        d.rect("TIRES", -r, yc - w / 2, r, yc + w / 2)
    d.line("AXLE", (p["plate_rear_x_mm"] - 20, 0.0), (p["plate_front_x_mm"] + 20, 0.0))
    d.line(
        "AXLE",
        (0.0, -p["overall_width_mm"] / 2 - 20),
        (0.0, p["overall_width_mm"] / 2 + 20),
    )
    d.text(
        "TEXT",
        (p["plate_rear_x_mm"], p["overall_width_mm"] / 2 + 30),
        5.0,
        "TOP VIEW (mm): +X long plate end, Y axle. Plate corner radii, holes and the wider front/rear parts of the plate are NOT modelled (99.3 mm is the narrow part at the wheels).",
    )
    # side view (X long, Z up) drawn below
    oy = SIDE_VIEW_OFFSET_Y_MM
    d.circle("TIRES", (0.0, oy), r)
    d.circle("HUBS", (0.0, oy), p["hub_diameter_mm"] / 2.0)
    z = p["plate_top_above_axle_mm"]
    d.line("PLATE_TOP", (p["plate_rear_x_mm"], oy + z), (p["plate_front_x_mm"], oy + z))
    d.line("AXLE", (p["plate_rear_x_mm"] - 20, oy), (p["plate_front_x_mm"] + 20, oy))
    d.text(
        "TEXT",
        (p["plate_rear_x_mm"], oy - r - 15),
        5.0,
        f"SIDE VIEW (mm): plate top {z:.1f} mm above the axle (measured: floor to plate top minus tire radius, +-1 mm).",
    )
    return d


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dxf", type=Path, required=True)
    parser.add_argument("--out-json", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.out_dxf.exists() or args.out_json.exists():
            raise ValueError("output exists")
        p = parameters(
            json.loads(GT1.read_text()),
            json.loads(GT2.read_text()),
            json.loads(HEIGHT.read_text()),
        )
        args.out_dxf.write_text(build(p).dumps(), encoding="ascii")
        args.out_json.write_text(
            json.dumps(
                {"parameters_mm": p, "consistency": consistency(p)},
                indent=1,
                sort_keys=True,
            )
            + "\n"
        )
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m16_reference_sketch: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
