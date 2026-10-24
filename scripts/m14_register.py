#!/usr/bin/env python3
"""M14-01: primitive-based rigid registration of Captures A and B and a validated fused cloud.

Each capture gets a robot frame from M12 primitives (axle axis, tire centres, base plate plane
and its longer end). Capture A is mapped into Capture B's frame (rigid, scale fixed); no ICP and
no physical value is used. Physical values only validate the fused cloud afterwards.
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

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m14-01-registration-v1.json"
PROTOCOL_SHA256 = "b6e2a0534ce047a2962e27b28ff4184b1fcabd035012c9896ef3480244023d4c"
Unavailable = base.Unavailable


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M14-01 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


def refine_plate(
    points: np.ndarray, tan: np.ndarray, fr: dict, plate: dict, ext: dict
) -> dict:
    """Least-squares refinement of the grid-searched plate plane (removes the 1-degree quantisation)."""
    pe = ext["plate"]
    axis, origin = fr["axis"], fr["origin"]
    q = points - origin
    near = tan & (np.linalg.norm(q, axis=1) <= pe["roi_radius_m"])
    inlier = near & (np.abs(q @ plate["normal"] - plate["offset_m"]) <= pe["inlier_m"])
    pts = q[inlier]
    mean = pts.mean(axis=0)
    cov = np.cov((pts - mean).T)
    normal = np.linalg.eigh(cov)[1][:, 0]
    normal = (
        normal - (normal @ axis) * axis
    )  # keep the plate normal perpendicular to the axle
    normal /= np.linalg.norm(normal)
    if normal @ plate["normal"] < 0:
        normal = -normal
    offset = float(np.median(pts @ normal))
    long_axis = np.cross(normal, axis)
    long_axis /= np.linalg.norm(long_axis)
    if long_axis @ plate["long_axis"] < 0:
        long_axis = -long_axis
    lo, hi = base.trimmed_range(pts @ long_axis, pe["extent_percentile"])
    return {
        "normal": normal,
        "offset_m": offset,
        "long_axis": long_axis,
        "lambda_range_m": (lo, hi),
    }


def robot_frame(points: np.ndarray, colors: np.ndarray, ext: dict, reg: dict) -> dict:
    """Right-handed robot frame: z from the plate toward the axle, x toward the longer plate end."""
    masks = base.colour_masks(colors, ext)
    fr = base.tires(points, masks, ext)
    plate = base.plate_plane(points, masks["tan"], fr, ext)
    plate = {**plate, **refine_plate(points, masks["tan"], fr, plate, ext)}
    normal, offset = plate["normal"], plate["offset_m"]
    if abs(offset) < reg["min_plate_axle_offset_m"]:
        raise Unavailable(
            "the plate plane is too close to the axle to define the normal side"
        )
    z = -np.sign(offset) * normal  # plate -> axle
    lo, hi = plate["lambda_range_m"]
    if lo >= 0.0 or hi <= 0.0:
        raise Unavailable("the axle line does not cross the plate")
    if abs(abs(lo) - abs(hi)) < reg["min_end_asymmetry_m"]:
        raise Unavailable("the plate ends are too symmetric to orient the long axis")
    x = plate["long_axis"] * (1.0 if hi > -lo else -1.0)
    x = x - (x @ z) * z
    x /= np.linalg.norm(x)
    y = np.cross(z, x)
    if abs(float(y @ fr["axis"])) < np.cos(
        np.deg2rad(reg["max_axis_misalignment_deg"])
    ):
        raise Unavailable("the derived y axis disagrees with the fitted axle")
    return {
        "plate_length_m": float(hi - lo),
        "origin": fr["origin"],
        "R": np.c_[x, y, z],
        "tire_radius_m": float(np.mean([f["radius_m"] for f in fr["fits"]])),
    }


def rotation_angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    c = (np.trace(a.T @ b) - 1.0) / 2.0
    return float(np.degrees(np.arccos(np.clip(c, -1.0, 1.0))))


def register(frame_a: dict, frame_b: dict) -> tuple[np.ndarray, np.ndarray]:
    """Rigid map A -> B: p_B = R p_A + t."""
    rot = frame_b["R"] @ frame_a["R"].T
    return rot, frame_b["origin"] - rot @ frame_a["origin"]


def voxel_downsample(points: np.ndarray, voxel: float) -> np.ndarray:
    keys, inverse = np.unique(
        np.floor(points / voxel).astype(np.int64), axis=0, return_inverse=True
    )
    inverse = inverse.reshape(-1)
    sums = np.zeros((len(keys), 3))
    np.add.at(sums, inverse, points)
    return sums / np.bincount(inverse)[:, None]


def nearest_distance(src: np.ndarray, dst: np.ndarray, chunk: int = 400) -> np.ndarray:
    out = np.empty(len(src))
    d2 = (dst**2).sum(axis=1)
    for i in range(0, len(src), chunk):
        s = src[i : i + chunk]
        m = (s**2).sum(axis=1)[:, None] + d2[None, :] - 2.0 * s @ dst.T
        out[i : i + chunk] = np.sqrt(np.maximum(m.min(axis=1), 0.0))
    return out


def overlap_stats(a_in_b: np.ndarray, b: np.ndarray, reg: dict) -> dict:
    sa = voxel_downsample(a_in_b, reg["downsample_m"])
    sb = voxel_downsample(b, reg["downsample_m"])
    d = nearest_distance(sa, sb)
    near = d <= reg["overlap_radius_m"]
    out = {
        "points_a": len(sa),
        "points_b": len(sb),
        "overlap_fraction": float(near.mean()),
        "inlier_rate_gate_free": float((d <= reg["inlier_radius_m"]).mean()),
    }
    if near.sum() >= reg["min_overlap_points"]:
        out["median_m"] = float(np.median(d[near]))
        out["p90_m"] = float(np.percentile(d[near], 90))
    return out


FLIPS = {
    "flip_x": np.diag([1.0, -1.0, -1.0]),
    "flip_y": np.diag([-1.0, 1.0, -1.0]),
    "flip_z": np.diag([-1.0, -1.0, 1.0]),
}


def alternative_overlaps(
    points_a: np.ndarray, frame_a: dict, frame_b: dict, points_b: np.ndarray, reg: dict
) -> dict:
    """Overlap statistics for the three other proper 180-degree frame flips of Capture A."""
    out = {}
    for name, flip in FLIPS.items():
        alt = {**frame_a, "R": frame_a["R"] @ flip}
        rot, trans = register(alt, frame_b)
        out[name] = overlap_stats(points_a @ rot.T + trans, points_b, reg)
    return out


def fuse(
    b: np.ndarray, cb: np.ndarray, a_in_b: np.ndarray, ca: np.ndarray, reg: dict
) -> tuple[np.ndarray, np.ndarray]:
    """B is primary; A contributes only points farther than the exclusion radius from B."""
    sb = voxel_downsample(b, reg["fuse_voxel_m"])
    d = nearest_distance(a_in_b, sb)
    keep = d > reg["fuse_exclusion_m"]
    return np.vstack([b, a_in_b[keep]]), np.vstack([cb, ca[keep]])


def frame_repeatability(
    points: np.ndarray, colors: np.ndarray, ext: dict, reg: dict, ref: dict
) -> dict:
    rot, org = [], []
    for k in range(reg["resamples"]):
        rng = np.random.default_rng(reg["seed"] + k)
        keep = rng.random(len(points)) < reg["fraction"]
        try:
            f = robot_frame(points[keep], colors[keep], ext, reg)
        except Unavailable:
            continue
        rot.append(rotation_angle_deg(f["R"], ref["R"]))
        org.append(float(np.linalg.norm(f["origin"] - ref["origin"])))
    return {
        "resamples_available": len(rot),
        "rotation_deg_max": float(max(rot)) if rot else None,
        "origin_m_max": float(max(org)) if org else None,
    }


def classify(result: dict, cfg: dict) -> str:
    t = cfg["thresholds"]
    reg, fused = result["registration"], result.get("fused_validation")
    if "error" in reg or fused is None or fused.get("n_valid", 0) < 4:
        return "D"
    ov = result["overlap"]
    alternatives = result.get("alternatives", {})
    discriminates = (
        "inlier_rate_gate_free" in ov
        and set(alternatives) == set(FLIPS)
        and all(
            "inlier_rate_gate_free" in alt
            and ov["inlier_rate_gate_free"]
            >= alt["inlier_rate_gate_free"] + t["discrimination_inlier_margin"]
            for alt in alternatives.values()
        )
    )
    reg_ok = (
        discriminates
        and all(
            r["resamples_available"] >= t["min_resamples"]
            for r in result["frame_repeatability"].values()
        )
        and all(
            r["rotation_deg_max"] <= t["rotation_deg_max"]
            and r["origin_m_max"] <= t["origin_m_max"]
            for r in result["frame_repeatability"].values()
        )
        and ov.get("median_m") is not None
        and ov["median_m"] <= t["nn_median_m"]
        and ov["p90_m"] <= t["nn_p90_m"]
        and ov["overlap_fraction"] >= t["overlap_fraction_min"]
    )
    fused_ok = (
        fused["pass_fraction"] >= t["pass_fraction_a"]
        and fused.get("scale_ok") is True
        and fused.get("post_fit_ok") is True
        and fused["l1_main_ok"]
    )
    if reg_ok and fused_ok:
        return "A"
    if (ov.get("median_m") is None or ov["median_m"] > t["nn_median_c_m"]) or fused[
        "pass_fraction"
    ] < t["pass_fraction_c"]:
        return "C"
    return "B"


def run(config: dict, out_ply: Path | None = None) -> dict:
    cfg2 = ev2.protocol_config()
    ext = cfg2["v1"]
    reg = config["registration"]
    data = {}
    for label in ("A", "B"):
        xyz, col, roi = base.load_geometry(label, cfg2)
        p, c = base.robot_points(xyz, col, roi, ext)
        data[label] = (p, c)
    result: dict = {"capture_points": {k: len(v[0]) for k, v in data.items()}}
    try:
        frames = {k: robot_frame(*data[k], ext, reg) for k in data}
    except Unavailable as error:
        result["registration"] = {"error": str(error)}
        result["outcome"] = classify(result, config)
        return result
    rot, trans = register(frames["A"], frames["B"])
    result["registration"] = {
        "rotation_deg_between_world_frames": rotation_angle_deg(rot, np.eye(3)),
        "translation_m": float(np.linalg.norm(trans)),
        "tire_radius_m": {k: frames[k]["tire_radius_m"] for k in frames},
        "tire_radius_ratio_a_over_b_diagnostic": frames["A"]["tire_radius_m"]
        / frames["B"]["tire_radius_m"],
    }
    result["frame_repeatability"] = {
        k: frame_repeatability(*data[k], ext, reg, frames[k]) for k in data
    }
    a_in_b = data["A"][0] @ rot.T + trans
    result["overlap"] = overlap_stats(a_in_b, data["B"][0], reg)
    result["alternatives"] = alternative_overlaps(
        data["A"][0], frames["A"], frames["B"], data["B"][0], reg
    )
    result["registration"]["plate_length_ratio_a_over_b_diagnostic"] = (
        frames["A"]["plate_length_m"] / frames["B"]["plate_length_m"]
    )
    ratios = (
        result["registration"]["tire_radius_ratio_a_over_b_diagnostic"],
        result["registration"]["plate_length_ratio_a_over_b_diagnostic"],
    )
    result["registration"]["possibly_scale_induced"] = any(
        abs(r - 1.0) > config["thresholds"]["scale_note_ratio"] for r in ratios
    )
    fp, fc = fuse(data["B"][0], data["B"][1], a_in_b, data["A"][1], reg)
    result["fused_points"] = len(fp)
    result["a_contribution_fraction"] = (len(fp) - len(data["B"][0])) / len(fp)
    if out_ply is not None:
        write_ply(out_ply, fp, fc)
    truth = ev2.build_truth(
        common.load_json(ROOT / config["truth_files"]["raw_truth"]),
        common.load_json(ROOT / config["truth_files"]["m12_01_truth"]),
        cfg2,
    )
    ex = v2.extract(fp, fc, cfg2)["dimensions"]
    rep = v2.repeatability(fp, fc, cfg2)
    extraction = {
        "dimensions_mm": {
            k: ({**v, "value_mm": v["value_m"] * 1000.0} if v["available"] else v)
            for k, v in ex.items()
        },
        "repeatability": rep,
    }
    validation = ev2.per_capture(extraction, truth, cfg2, cfg2["outcome_dimension_ids"])
    validation["confirmatory_not_scored"] = ev2.per_capture(
        extraction, truth, cfg2, cfg2["confirm_dimension_ids"]
    )["dims"]
    result["fused_validation"] = validation
    b_only = v2.extract(data["B"][0], data["B"][1], cfg2)["dimensions"]
    result["fused_minus_b_only_mm"] = {
        k: (ex[k]["value_m"] - b_only[k]["value_m"]) * 1000.0
        for k in ex
        if ex[k]["available"] and b_only[k]["available"]
    }
    result["outcome"] = classify(result, config)
    return result


def write_ply(path: Path, points: np.ndarray, colors: np.ndarray) -> None:
    rows = np.zeros(len(points), dtype=[("p", "<f4", 3), ("c", "u1", 3)])
    rows["p"], rows["c"] = points, colors
    header = f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
    path.write_bytes(header.encode("ascii") + rows.tobytes())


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
            "m14_register_sha256": common.sha256_file(Path(__file__).resolve()),
            "fused_ply_sha256": common.sha256_file(args.fused_ply)
            if args.fused_ply
            else None,
        }
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(result["outcome"])
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m14_register: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
