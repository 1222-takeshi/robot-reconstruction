#!/usr/bin/env python3
"""M12-02: frozen validation of the v2 dimensions against physical references.

Only the blind dimensions (outcome_dimension_ids) decide the Outcome; the confirmatory
dimensions (confirm_dimension_ids) are reported. Physical values never correct geometry.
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
from scripts import m12_02_dimensions as v2
from scripts import m12_evaluate as v1

protocol_config = v2.protocol_config


def per_capture(extraction: dict, truth: dict, cfg: dict, ids: list[str]) -> dict:
    tol_cfg = cfg["per_dimension_tolerance"]
    rows = {}
    for key in ids:
        item = extraction["dimensions_mm"][key]
        rep = extraction["repeatability"][key]
        if not item["available"] or key not in truth or rep["sd_m"] is None:
            continue
        ref = v1.reference(truth[key])
        if ref is None:
            continue
        p, u_phys = ref
        g = item["value_mm"]
        tol = tol_cfg["k"] * math.sqrt(
            tol_cfg["u_res_mm"] ** 2 + (rep["sd_m"] * 1000.0) ** 2 + u_phys**2
        )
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
        out.update(
            s_diag=s,
            s_diag_minus_1=s - 1.0,
            median_ratio=float(np.median(p / g)),
            residuals_after_mm=resid,
            scale_ok=abs(s - 1.0) <= 0.02,
            post_fit_ok=all(abs(resid[k]) <= rows[k]["tol"] for k in rows),
        )
    main = cfg["l1_main_dimension"]
    out["l1_main_ok"] = (
        main in rows and abs(rows[main]["rel"]) <= cfg["l1_relative_limit"]
    )
    abs_e = np.array([abs(r["e"]) for r in rows.values()])
    if len(abs_e):
        out["abs_error_mm"] = {
            "median": float(np.median(abs_e)),
            "p90": float(np.percentile(abs_e, 90)),
            "max": float(abs_e.max()),
        }
    return out


def outcome(a: dict, b: dict) -> dict:
    result = v1.outcome(a, b)
    if result["outcome"] == "A" and not (a["l1_main_ok"] and b["l1_main_ok"]):
        result["outcome"] = "B"
        result["downgraded_by"] = "l1_main"
    return result


def evaluate(extractions: dict, truth: dict, cfg: dict) -> dict:
    ids, confirm = cfg["outcome_dimension_ids"], cfg["confirm_dimension_ids"]
    a = per_capture(extractions["A"], truth, cfg, ids)
    b = per_capture(extractions["B"], truth, cfg, ids)
    result = outcome(a, b)
    result["offset_interpretation"] = v1.offset_case(a, b, cfg)
    result["confirmatory_not_scored"] = {
        "A": per_capture(extractions["A"], truth, cfg, confirm)["dims"],
        "B": per_capture(extractions["B"], truth, cfg, confirm)["dims"],
    }
    return {"A": a, "B": b, **result}


def build_truth(raw: dict, m12_01_truth: dict, cfg: dict) -> dict:
    """Evaluator-format truth: blind readings from the new request, confirm readings from M12-01."""
    truth = {}
    for key in cfg["outcome_dimension_ids"]:
        parts = [raw[k] for k in (key, f"{key}_left", f"{key}_right") if k in raw]
        if not parts:
            continue
        readings: list = []
        resolutions = []
        for part in parts:
            try:
                readings += list(part["readings_mm"])
                resolutions.append(float(part["resolution_mm"]))
            except (KeyError, TypeError, ValueError):
                readings = []
                resolutions = []
                break
        if readings and resolutions:
            truth[key] = {"readings_mm": readings, "resolution_mm": max(resolutions)}
    for new, old in cfg["truth_mapping"].items():
        if old in m12_01_truth:
            truth[new] = m12_01_truth[old]
    return truth


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extraction-a", type=Path, required=True)
    parser.add_argument("--extraction-b", type=Path, required=True)
    parser.add_argument("--raw-truth", type=Path, required=True)
    parser.add_argument("--m12-01-truth", type=Path, required=True)
    parser.add_argument("--sealed", type=Path, required=True)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        cfg = protocol_config(args.protocol_sha256)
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
            build_truth(
                common.load_json(args.raw_truth),
                common.load_json(args.m12_01_truth),
                cfg,
            ),
            cfg,
        )
        result["inputs_sha256"] = {
            "raw_truth": common.sha256_file(args.raw_truth),
            "m12_01_truth": common.sha256_file(args.m12_01_truth),
            "extraction_A": common.sha256_file(args.extraction_a),
            "extraction_B": common.sha256_file(args.extraction_b),
        }
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(result["outcome"])
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m12_02_evaluate: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
