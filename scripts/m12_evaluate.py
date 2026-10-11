#!/usr/bin/env python3
"""M12-01: frozen validation of extracted dimensions against physical references.

Physical values are used for validation only; nothing here modifies geometry.
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m12_dimensions as dims


def reference(entry: dict) -> tuple[float, float] | None:
    """(p_i mm, u_phys_i mm) from raw readings and nominal resolution; None when invalid."""
    try:
        readings = np.asarray(entry["readings_mm"], dtype=float)
        resolution = float(entry["resolution_mm"])
    except (KeyError, TypeError, ValueError):
        return None
    if readings.ndim != 1 or len(readings) < 3 or not np.isfinite(readings).all():
        return None
    if not math.isfinite(resolution) or resolution <= 0 or readings.mean() <= 0:
        return None
    sd = float(np.std(readings, ddof=1))
    u = math.sqrt(sd**2 / len(readings) + (resolution**2) / 12.0)
    return float(readings.mean()), u


def per_capture(extraction: dict, truth: dict, cfg: dict) -> dict:
    tol_cfg = cfg["per_dimension_tolerance"]
    rows = {}
    for key in dims.DIMENSIONS:
        item = extraction["dimensions_mm"][key]
        rep = extraction["repeatability"][key]
        if not item["available"] or key not in truth or rep["sd_m"] is None:
            continue
        ref = reference(truth[key])
        if ref is None:
            continue
        p, u_phys = ref
        g = item["value_mm"]
        u_rep = rep["sd_m"] * 1000.0
        tol = tol_cfg["k"] * math.sqrt(tol_cfg["u_res_mm"] ** 2 + u_rep**2 + u_phys**2)
        rows[key] = {
            "g": g,
            "p": p,
            "e": g - p,
            "rel": (g - p) / p,
            "tol": tol,
            "pass": abs(g - p) <= tol,
        }
    out = {"dims": rows, "n_valid": len(rows)}
    if rows:
        out["pass_fraction"] = sum(r["pass"] for r in rows.values()) / len(rows)
    if len(rows) >= 4:
        g = np.array([r["g"] for r in rows.values()])
        p = np.array([r["p"] for r in rows.values()])
        s = float((g * p).sum() / (g * g).sum())
        resid = {k: r["p"] - s * r["g"] for k, r in rows.items()}
        out["s_diag"] = s
        out["s_diag_minus_1"] = s - 1.0
        out["median_ratio"] = float(np.median(p / g))
        out["residuals_after_mm"] = resid
        out["scale_ok"] = abs(s - 1.0) <= 0.02
        out["post_fit_ok"] = all(abs(resid[k]) <= rows[k]["tol"] for k in rows)
    abs_e = np.array([abs(r["e"]) for r in rows.values()])
    if len(abs_e):
        out["abs_error_mm"] = {
            "median": float(np.median(abs_e)),
            "p90": float(np.percentile(abs_e, 90)),
            "max": float(abs_e.max()),
        }
    return out


def outcome(a: dict, b: dict) -> dict:
    shared = sorted(set(a["dims"]) & set(b["dims"]))
    close = sum(
        abs(a["dims"][k]["g"] - b["dims"][k]["g"])
        <= math.sqrt(a["dims"][k]["tol"] ** 2 + b["dims"][k]["tol"] ** 2)
        for k in shared
    )
    ab = bool(shared) and close >= math.ceil(0.75 * len(shared))
    if a["n_valid"] < 4 or b["n_valid"] < 4:
        letter = "D"
    elif (
        all(
            c["pass_fraction"] >= 0.75 and c["scale_ok"] and c["post_fit_ok"]
            for c in (a, b)
        )
        and ab
    ):
        letter = "A"
    elif all(c["pass_fraction"] < 0.5 for c in (a, b)):
        letter = "C"
    else:
        letter = "B"
    return {
        "outcome": letter,
        "ab_consistent": ab,
        "shared": shared,
        "shared_close": close,
    }


def offset_case(a: dict, b: dict, cfg: dict) -> str:
    long_ids = set(cfg["offset_long_dimensions"])
    stats = []
    for c in (a, b):
        rows = [r for k, r in c["dims"].items() if k in long_ids]
        if len(rows) < 2 or "s_diag" not in c:
            return "not_discriminating"
        stats.append(
            (
                float(np.mean([r["e"] for r in rows])),
                float(np.mean([r["tol"] for r in rows])),
            )
        )
    if all(c["scale_ok"] for c in (a, b)) and all(abs(e) <= t for e, t in stats):
        return "lidar_or_alignment_bias"
    if all(abs(c["s_diag_minus_1"]) > 0.02 for c in (a, b)) and (stats[0][0] > 0) == (
        stats[1][0] > 0
    ):
        return "colmap_metric_scale_error"
    return "mixed_local_geometry"


def evaluate(extractions: dict, truth: dict, cfg: dict) -> dict:
    a = per_capture(extractions["A"], truth, cfg)
    b = per_capture(extractions["B"], truth, cfg)
    result = outcome(a, b)
    result["offset_interpretation"] = offset_case(a, b, cfg)
    return {"A": a, "B": b, **result}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extraction-a", type=Path, required=True)
    parser.add_argument("--extraction-b", type=Path, required=True)
    parser.add_argument("--truth", type=Path, required=True)
    parser.add_argument("--sealed", type=Path, required=True)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        cfg = dims.protocol_config(args.protocol_sha256)
        if args.out.exists():
            raise ValueError("output exists")
        sealed = common.load_json(args.sealed)["extraction_sha256"]
        for label, path in (("A", args.extraction_a), ("B", args.extraction_b)):
            if common.sha256_file(path) != sealed[label]:
                raise ValueError(f"extraction {label} differs from the sealed hash")
        result = evaluate(
            {
                "A": common.load_json(args.extraction_a),
                "B": common.load_json(args.extraction_b),
            },
            common.load_json(args.truth),
            cfg,
        )
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(result["outcome"])
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m12_evaluate: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
