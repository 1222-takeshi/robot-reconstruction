#!/usr/bin/env python3
"""M14-02: constrained rigid ICP refinement of the M14-01 primitive registration.

Scale is fixed (metric), correspondences are distance-gated, the initial transform is the
deterministic M14-01 primitive registration, and the quality is judged on A points that the ICP
did not use (spatial block hold-out). Physical values never enter the registration or fusion.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m12_02_dimensions as v2
from scripts import m12_02_evaluate as ev2
from scripts import m12_dimensions as base
from scripts import m14_register as reg1

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m14-02-icp-v1.json"
PROTOCOL_SHA256 = "2e3424307ff132eda24db729e590a7a33c43bc9763a5faf48aa5582dae300358"
Unavailable = base.Unavailable


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M14-02 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


def nearest(
    src: np.ndarray, dst: np.ndarray, chunk: int = 400
) -> tuple[np.ndarray, np.ndarray]:
    dist = np.empty(len(src))
    idx = np.empty(len(src), dtype=np.int64)
    d2 = (dst**2).sum(axis=1)
    for i in range(0, len(src), chunk):
        s = src[i : i + chunk]
        m = (s**2).sum(axis=1)[:, None] + d2[None, :] - 2.0 * s @ dst.T
        k = m.argmin(axis=1)
        idx[i : i + chunk] = k
        dist[i : i + chunk] = np.sqrt(np.maximum(m[np.arange(len(s)), k], 0.0))
    return dist, idx


def kabsch(src: np.ndarray, dst: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    cs, cd = src.mean(axis=0), dst.mean(axis=0)
    u, _, vt = np.linalg.svd((src - cs).T @ (dst - cd))
    sign = np.sign(np.linalg.det(vt.T @ u.T))
    rot = vt.T @ np.diag([1.0, 1.0, sign]) @ u.T
    return rot, cd - rot @ cs


def icp(
    src: np.ndarray, dst: np.ndarray, init: tuple[np.ndarray, np.ndarray], icp_cfg: dict
) -> dict:
    rot, trans = init
    gates = icp_cfg["gate_schedule_m"]
    last = None
    for it in range(icp_cfg["max_iterations"]):
        gate = gates[min(it * len(gates) // icp_cfg["max_iterations"], len(gates) - 1)]
        cur = src @ rot.T + trans
        d, idx = nearest(cur, dst)
        keep = d <= gate
        if keep.sum() < icp_cfg["min_correspondences"]:
            raise Unavailable("too few correspondences for ICP")
        r_i, t_i = kabsch(cur[keep], dst[idx[keep]])
        rot, trans = r_i @ rot, r_i @ trans + t_i
        moved = cur[keep][:: max(1, int(keep.sum()) // 200)]
        step = float(np.linalg.norm(moved @ (r_i - np.eye(3)).T + t_i, axis=1).mean())
        last = {
            "iterations": it + 1,
            "correspondences": int(keep.sum()),
            "last_step_m": step,
            "converged": False,
        }
        if gate == gates[-1] and step < icp_cfg["converged_step_m"]:
            last["converged"] = True
            break
    return {"R": rot, "t": trans, **last}


def mean_displacement(points: np.ndarray, t1: tuple, t2: tuple) -> float:
    a = points @ t1[0].T + t1[1]
    b = points @ t2[0].T + t2[1]
    return float(np.linalg.norm(a - b, axis=1).mean())


def block_split(points: np.ndarray, block_m: float) -> np.ndarray:
    """True = fit, False = held out; deterministic spatial blocks (hash parity)."""
    k = np.floor(points / block_m).astype(np.int64)
    h = (k[:, 0] * 73856093) ^ (k[:, 1] * 19349663) ^ (k[:, 2] * 83492791)
    return (h % 2) == 0


def perturbations(cfg: dict, centre: np.ndarray) -> list[tuple[np.ndarray, np.ndarray]]:
    """(rotation, translation) perturbations; rotations act about `centre`."""
    out = []
    for d in cfg["perturb_translations_m"]:
        out.append((np.eye(3), np.array(d, dtype=float)))
    for deg in cfg["perturb_rotations_z_deg"]:
        a = np.deg2rad(deg)
        rot = np.array(
            [[np.cos(a), -np.sin(a), 0], [np.sin(a), np.cos(a), 0], [0, 0, 1]]
        )
        out.append((rot, centre - rot @ centre))
    return out


def classify(result: dict, cfg: dict) -> str:
    t = cfg["thresholds"]
    fused = result.get("fused_validation")
    if "error" in result or fused is None or fused.get("n_valid", 0) < 4:
        return "D"
    held = result["held_out"]
    alternatives = result.get("alternatives", {})
    discriminates = (
        "inlier_rate_gate_free" in held
        and set(alternatives) == set(reg1.FLIPS)
        and all(
            "inlier_rate_gate_free" in alt
            and held["inlier_rate_gate_free"]
            >= alt["inlier_rate_gate_free"] + t["discrimination_inlier_margin"]
            for alt in alternatives.values()
        )
    )
    icp_info = result.get("icp", {})
    converged = bool(icp_info.get("fit", {}).get("converged")) and bool(
        icp_info.get("all", {}).get("converged")
    )
    diffs = result.get("fused_minus_b_only_mm", {})
    fused_vs_b_ok = set(fused.get("dims", {})) <= set(diffs) and all(
        abs(diffs[k]) / 1000.0 <= t["fused_vs_b_max_m"] for k in fused.get("dims", {})
    )
    reg_ok = (
        discriminates
        and converged
        and result.get("init_to_final_mean_displacement_m", float("inf"))
        <= t["init_to_final_max_m"]
        and held.get("median_m") is not None
        and held["median_m"] <= t["nn_median_m"]
        and held["p90_m"] <= t["nn_p90_m"]
        and held["overlap_fraction"] >= t["overlap_fraction_min"]
        and result["stability"]["max_mean_displacement_m"]
        <= t["stability_mean_displacement_m"]
        and result["fit_vs_all_mean_displacement_m"]
        <= t["fit_vs_all_mean_displacement_m"]
    )
    fused_ok = (
        fused_vs_b_ok
        and fused["pass_fraction"] >= t["pass_fraction_a"]
        and fused.get("scale_ok") is True
        and fused.get("post_fit_ok") is True
        and fused["l1_main_ok"]
    )
    if reg_ok and fused_ok:
        return "A"
    if (
        held.get("median_m") is None
        or held["median_m"] > t["nn_median_c_m"]
        or fused["pass_fraction"] < t["pass_fraction_c"]
    ):
        return "C"
    return "B"


def run(config: dict, out_ply: Path | None = None) -> dict:
    cfg2 = ev2.protocol_config()
    ext = cfg2["v1"]
    reg = config["registration"]
    ic = config["icp"]
    data = {}
    for label in ("A", "B"):
        xyz, col, roi = base.load_geometry(label, cfg2)
        data[label] = base.robot_points(xyz, col, roi, ext)
    result: dict = {"capture_points": {k: len(v[0]) for k, v in data.items()}}
    try:
        frames = {k: reg1.robot_frame(*data[k], ext, reg) for k in data}
    except Unavailable as error:
        result["error"] = str(error)
        result["outcome"] = classify(result, config)
        return result
    init = reg1.register(frames["A"], frames["B"])
    a_ds = reg1.voxel_downsample(data["A"][0], reg["downsample_m"])
    b_ds = reg1.voxel_downsample(data["B"][0], reg["downsample_m"])
    fit_mask = block_split(a_ds, ic["holdout_block_m"])
    a_fit, a_held = a_ds[fit_mask], a_ds[~fit_mask]
    result["split_points"] = {"fit": len(a_fit), "held_out": len(a_held)}
    try:
        fit = icp(a_fit, b_ds, init, ic)
        full = icp(a_ds, b_ds, init, ic)
    except Unavailable as error:
        result["error"] = str(error)
        result["outcome"] = classify(result, config)
        return result
    result["icp"] = {
        "fit": {k: v for k, v in fit.items() if k not in ("R", "t")},
        "all": {k: v for k, v in full.items() if k not in ("R", "t")},
    }
    result["init_to_final_mean_displacement_m"] = mean_displacement(
        a_ds, init, (full["R"], full["t"])
    )
    result["fit_vs_all_mean_displacement_m"] = mean_displacement(
        a_ds, (fit["R"], fit["t"]), (full["R"], full["t"])
    )
    held_in_b = a_held @ fit["R"].T + fit["t"]
    result["held_out"] = reg1.overlap_stats(held_in_b, data["B"][0], reg)
    result["alternatives"] = {}
    for name, flip in reg1.FLIPS.items():
        alt_init = reg1.register(
            {**frames["A"], "R": frames["A"]["R"] @ flip}, frames["B"]
        )
        try:
            alt = icp(a_fit, b_ds, alt_init, ic)
            result["alternatives"][name] = reg1.overlap_stats(
                a_held @ alt["R"].T + alt["t"], data["B"][0], reg
            )
        except Unavailable:
            result["alternatives"][name] = {"inlier_rate_gate_free": 0.0}
    disp = []
    for d_rot, d_t in perturbations(config["stability"], b_ds.mean(axis=0)):
        start = (d_rot @ init[0], d_rot @ init[1] + d_t)
        try:
            pert = icp(a_ds, b_ds, start, ic)
            disp.append(
                mean_displacement(a_ds, (full["R"], full["t"]), (pert["R"], pert["t"]))
            )
        except Unavailable:
            disp.append(float("inf"))
    result["stability"] = {
        "mean_displacements_m": disp,
        "max_mean_displacement_m": max(disp),
    }
    a_in_b = data["A"][0] @ full["R"].T + full["t"]
    fp, fc = reg1.fuse(data["B"][0], data["B"][1], a_in_b, data["A"][1], reg)
    result["fused_points"] = len(fp)
    result["a_contribution_fraction"] = (len(fp) - len(data["B"][0])) / len(fp)
    if out_ply is not None:
        reg1.write_ply(out_ply, fp, fc)
    rr = {k: frames[k]["tire_radius_m"] for k in frames}
    result["scale_diagnostic"] = {
        "tire_radius_ratio_a_over_b": rr["A"] / rr["B"],
        "plate_length_ratio_a_over_b": frames["A"]["plate_length_m"]
        / frames["B"]["plate_length_m"],
    }
    truth = ev2.build_truth(
        common.load_json(ROOT / config["truth_files"]["raw_truth"]),
        common.load_json(ROOT / config["truth_files"]["m12_01_truth"]),
        cfg2,
    )
    ex = v2.extract(fp, fc, cfg2)["dimensions"]
    extraction = {
        "dimensions_mm": {
            k: ({**v, "value_mm": v["value_m"] * 1000.0} if v["available"] else v)
            for k, v in ex.items()
        },
        "repeatability": v2.repeatability(fp, fc, cfg2),
    }
    validation = ev2.per_capture(extraction, truth, cfg2, cfg2["outcome_dimension_ids"])
    validation["confirmatory_not_scored"] = ev2.per_capture(
        extraction, truth, cfg2, cfg2["confirm_dimension_ids"]
    )["dims"]
    validation["unavailable_reasons"] = {
        k: v.get("reason") for k, v in ex.items() if not v["available"]
    }
    result["fused_validation"] = validation
    result["input_capture_hashes"] = cfg2["inputs"]["captures"]
    b_only = v2.extract(data["B"][0], data["B"][1], cfg2)["dimensions"]
    result["b_only_unavailable_reasons"] = {
        k: v.get("reason") for k, v in b_only.items() if not v["available"]
    }
    result["fused_minus_b_only_mm"] = {
        k: (ex[k]["value_m"] - b_only[k]["value_m"]) * 1000.0
        for k in ex
        if ex[k]["available"] and b_only[k]["available"]
    }
    result["outcome"] = classify(result, config)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--fused-ply", type=Path)
    args = parser.parse_args(argv)
    try:
        config = protocol_config(args.protocol_sha256)
        if args.out.exists() or (args.fused_ply and args.fused_ply.exists()):
            raise ValueError("output exists")
        result = run(config, args.fused_ply)
        result["provenance"] = {
            "protocol_sha256": common.sha256_file(PROTOCOL),
            "m14_icp_sha256": common.sha256_file(Path(__file__).resolve()),
            "fused_ply_sha256": common.sha256_file(args.fused_ply)
            if args.fused_ply
            else None,
        }
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(result["outcome"])
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m14_icp: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
