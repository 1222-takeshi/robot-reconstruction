#!/usr/bin/env python3
"""M11-02: compare metricized COLMAP with ARKit depth / L0 / L1 and freeze a
hybrid-geometry policy BEFORE any fusion.

`derive` reads FIT-camera views only and writes the policy.  The policy is then
committed (frozen).  `validate` refuses to run unless the policy file equals the
committed one, and only then reads the HELD-OUT views.  Nothing here fuses,
meshes or rewrites geometry: every function is a measurement.
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m10_evaluate as evaluator
from scripts import m11_metricize as m11

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m11-02-hybrid-policy-protocol-v1.json"
POLICY = ROOT / "configs" / "m11-02-hybrid-policy-v1.json"
PROTOCOL_SHA256 = "6b202f22dd7a9a7de1f4f06ca24bee97e9345068659c8e5d7ae53bc0a38f1d1d"
CAPTURES = m11.CAPTURES
GRID = (192, 256)
RGB_WH = m11.RGB_WH
DEPTH_WH = m11.DEPTH_WH

# cell kinds (tau-independent geometry of the pair of depth maps)
BOTH, COLMAP_ONLY, LIDAR_ONLY = 0, 1, 2
CLASSES = (
    "AGREE",
    "COLMAP_NEARER",
    "COLMAP_FARTHER",
    "COLMAP_ONLY_LIDAR_BEHIND",
    "COLMAP_ONLY_LIDAR_NEAR",
    "COLMAP_ONLY_LIDAR_INVALID",
    "LIDAR_ONLY",
    "EXCLUDED",
)


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M11-02 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


# --- inputs ---------------------------------------------------------------------


def load_inputs(label: str, config: dict, datasets: Path) -> dict:
    """Metricized COLMAP (M11-01 attempt 2), ARKit records and the frozen split."""
    pinned = config["inputs"]["captures"][label]
    base = ROOT / config["inputs"]["m11_01_root"] / f"{label}-primary"
    for key, name in (
        ("poses", "poses.jsonl"),
        ("dense", "dense.ply"),
        ("candidate", "candidate.json"),
    ):
        if common.sha256_file(base / name) != pinned[key]:
            raise ValueError(f"M11-01 {name} differs from the pin")
    key = CAPTURES[label]
    frozen = common.load_json(common.FROZEN_PATH)["captures"][key]
    manifest = common.load_json(datasets / key / "manifest.json")
    if manifest["identity"]["session_uuid"] != frozen["session_uuid"]:
        raise ValueError("ARKit capture identity differs from frozen")
    arkit_path = datasets / key / "poses" / "poses.jsonl"
    if common.sha256_file(arkit_path) != frozen["poses_sha256"]:
        raise ValueError("ARKit poses differ from the frozen capture")
    records = {}
    for line in arkit_path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        records[int(record["frame_index"])] = record
    metricized = evaluator.read_poses(base / "poses.jsonl")
    ids = sorted(metricized)
    fit, held = m11.split_frames(ids, config["split"])
    residual = {
        i: float(
            np.linalg.norm(
                metricized[i][:3, 3] - np.array(records[i]["camera_transform"])[:3, 3]
            )
        )
        for i in ids
    }
    return {
        "label": label,
        "key": key,
        "datasets": datasets,
        "manifest": manifest,
        "dense": evaluator.read_ply(base / "dense.ply")["vertices"],
        "arkit": {i: common.as_matrix(records[i]["camera_transform"]) for i in ids},
        "arkit_k": {i: np.asarray(records[i]["camera_intrinsics"], float) for i in ids},
        "roi": frozen["roi"],
        "ids": ids,
        "fit": fit,
        "held_out": held,
        "camera_residual_m": residual,
    }


def read_arkit_maps(inputs: dict, frame: int) -> tuple[np.ndarray, np.ndarray]:
    """Raw ARKit depth and raw confidence for one frame (hash-checked)."""
    out = []
    for kind, relative, dtype in (
        ("depth", f"depth/raw/{frame:06d}.f32", "<f4"),
        ("confidence", f"confidence/raw/{frame:06d}.u8", "u1"),
    ):
        path = inputs["datasets"] / inputs["key"] / relative
        if common.sha256_file(path) != inputs["manifest"]["files"][relative]["sha256"]:
            raise ValueError(f"{kind} hash mismatch: frame {frame}")
        out.append(np.fromfile(path, dtype=dtype).reshape(GRID))
    return out[0].astype(np.float64), out[1]


# --- per-view measurement ---------------------------------------------------------


def project_zbuffer(
    points: np.ndarray, c2w_arkit: np.ndarray, k_rgb: np.ndarray, minimum_z: float
):
    """Per-cell z-buffer minimum and point count in the M9 depth-grid convention."""
    c2w = common.arkit_c2w_to_opencv_c2w(c2w_arkit)
    cam = (points - c2w[:3, 3]) @ c2w[:3, :3]
    z = cam[:, 2]
    sx, sy = DEPTH_WH[0] / RGB_WH[0], DEPTH_WH[1] / RGB_WH[1]
    fx, fy, cx, cy = (
        k_rgb[0, 0] * sx,
        k_rgb[1, 1] * sy,
        k_rgb[0, 2] * sx,
        k_rgb[1, 2] * sy,
    )
    keep = z > minimum_z
    col = np.floor(fx * cam[keep, 0] / z[keep] + cx).astype(int)
    row = np.floor(fy * cam[keep, 1] / z[keep] + cy).astype(int)
    inside = (col >= 0) & (col < GRID[1]) & (row >= 0) & (row < GRID[0])
    zbuffer = np.full(GRID, np.inf)
    count = np.zeros(GRID, dtype=np.int64)
    np.minimum.at(zbuffer, (row[inside], col[inside]), z[keep][inside])
    np.add.at(count, (row[inside], col[inside]), 1)
    return zbuffer, count


def dilate(mask: np.ndarray, steps: int) -> np.ndarray:
    """Chebyshev dilation of a boolean grid by `steps` cells."""
    out = mask.copy()
    for _ in range(steps):
        padded = np.pad(out, 1)
        out = np.zeros_like(out)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                out |= padded[1 + dr : 1 + dr + GRID[0], 1 + dc : 1 + dc + GRID[1]]
    return out


def edge_distance(depth: np.ndarray, valid: np.ndarray, config: dict) -> np.ndarray:
    """Chebyshev distance (cells, capped) to the nearest depth discontinuity."""
    cap = config["features"]["edge_distance_cap"]
    jump = np.zeros(GRID, dtype=bool)
    relative = config["features"]["edge_relative_jump"]
    for axis in (0, 1):
        a = np.moveaxis(depth, axis, 0)
        v = np.moveaxis(valid, axis, 0)
        diff = np.abs(a[1:] - a[:-1]) / np.maximum(np.minimum(a[1:], a[:-1]), 1e-6)
        bad = v[1:] & v[:-1] & (diff > relative)
        edge = np.zeros_like(a, dtype=bool)
        edge[1:] |= bad
        edge[:-1] |= bad
        jump |= np.moveaxis(edge, 0, axis)
    jump |= ~valid  # invalid cells are discontinuities too
    distance = np.full(GRID, cap, dtype=np.int16)
    front = jump.copy()
    distance[front] = 0
    for step in range(1, cap):
        grown = dilate(front, 1)
        distance[grown & ~front & (distance == cap)] = step
        front = grown
    return distance


def incidence_angle(points_cam: np.ndarray) -> np.ndarray:
    """Angle (deg) between the viewing ray and the local surface normal."""
    dx = points_cam[1:-1, 2:] - points_cam[1:-1, :-2]
    dy = points_cam[2:, 1:-1] - points_cam[:-2, 1:-1]
    normal = np.cross(dx, dy)
    norm = np.linalg.norm(normal, axis=-1)
    ray = points_cam[1:-1, 1:-1]
    ray_norm = np.linalg.norm(ray, axis=-1)
    with np.errstate(invalid="ignore", divide="ignore"):
        cosine = np.abs(np.einsum("ijk,ijk->ij", normal, ray)) / (norm * ray_norm)
    angle = np.full(GRID, np.nan)
    angle[1:-1, 1:-1] = np.degrees(np.arccos(np.clip(cosine, 0.0, 1.0)))
    return angle


def view_cells(inputs: dict, frame: int, config: dict) -> dict:
    """Tau-independent cell table of one view (union of both sources' ROI cells)."""
    depth, confidence = read_arkit_maps(inputs, frame)
    valid = np.isfinite(depth) & (depth > 0)
    k = inputs["arkit_k"][frame]
    world = common.backproject(
        np.where(valid, depth, 0.0), k, RGB_WH, inputs["arkit"][frame]
    ).reshape(GRID + (3,))
    robot_lidar = (
        common.roi_masks(world.reshape(-1, 3), inputs["roi"])[1].reshape(GRID) & valid
    )
    _, robot = common.roi_masks(inputs["dense"], inputs["roi"])
    zbuffer, count = project_zbuffer(
        inputs["dense"][robot],
        inputs["arkit"][frame],
        k,
        config["features"]["minimum_z_m"],
    )
    colmap = np.isfinite(zbuffer)
    presence = dilate(count > 0, 1)
    kind = np.full(GRID, -1, dtype=np.int8)
    kind[colmap & robot_lidar] = BOTH
    kind[colmap & ~robot_lidar] = COLMAP_ONLY
    kind[robot_lidar & ~presence] = LIDAR_ONLY
    cells = kind >= 0
    quantization = int((robot_lidar & ~colmap & presence).sum())
    sx, sy = DEPTH_WH[0] / RGB_WH[0], DEPTH_WH[1] / RGB_WH[1]
    fx, fy, cx, cy = k[0, 0] * sx, k[1, 1] * sy, k[0, 2] * sx, k[1, 2] * sy
    rows, cols = np.mgrid[0 : GRID[0], 0 : GRID[1]]
    camera = np.stack(
        [(cols + 0.5 - cx) / fx * depth, (rows + 0.5 - cy) / fy * depth, depth], axis=-1
    )
    angle = incidence_angle(np.where(valid[..., None], camera, np.nan))
    edge = edge_distance(np.where(valid, depth, 0.0), valid, config)
    return {
        "frame": frame,
        "kind": kind[cells],
        "lidar_depth": np.where(valid, depth, np.nan)[cells],
        "colmap_depth": zbuffer[cells],
        "confidence": confidence[cells],
        "incidence_deg": angle[cells],
        "edge_cells": edge[cells],
        "lidar_valid": valid[cells],
        "quantization_cells": np.array([quantization]),
    }


def classify(table: dict, tau: float) -> np.ndarray:
    """Class index per cell for a given agreement threshold (no data-dependent choice)."""
    kind, lidar, colmap, valid = (
        table["kind"],
        table["lidar_depth"],
        table["colmap_depth"],
        table["lidar_valid"],
    )
    out = np.full(len(kind), CLASSES.index("EXCLUDED"), dtype=np.int8)
    delta = colmap - lidar
    both = kind == BOTH
    out[both & (np.abs(delta) <= tau)] = CLASSES.index("AGREE")
    out[both & (delta < -tau)] = CLASSES.index("COLMAP_NEARER")
    out[both & (delta > tau)] = CLASSES.index("COLMAP_FARTHER")
    only = kind == COLMAP_ONLY
    out[only & ~valid] = CLASSES.index("COLMAP_ONLY_LIDAR_INVALID")
    out[only & valid & (lidar > colmap + tau)] = CLASSES.index(
        "COLMAP_ONLY_LIDAR_BEHIND"
    )
    out[only & valid & (lidar < colmap - tau)] = CLASSES.index("COLMAP_ONLY_LIDAR_NEAR")
    out[kind == LIDAR_ONLY] = CLASSES.index("LIDAR_ONLY")
    return out


def concat(tables: list[dict]) -> dict:
    return {
        k: np.concatenate([t[k] for t in tables]) for k in tables[0] if k != "frame"
    }


# --- derivation ---------------------------------------------------------------------


def clean_mask(table: dict, config: dict) -> np.ndarray:
    c = config["derivation"]["clean_subset"]
    return (
        (table["kind"] == BOTH)
        & (table["confidence"] == c["confidence"])
        & (table["incidence_deg"] <= c["max_incidence_deg"])
        & (table["edge_cells"] >= c["min_edge_cells"])
    )


def derive_tau(table: dict, config: dict) -> dict:
    d = config["derivation"]["tau"]
    mask = clean_mask(table, config)
    if mask.sum() < d["min_clean_cells"]:
        raise DataInsufficient("clean subset too small to derive tau")
    delta = (table["colmap_depth"] - table["lidar_depth"])[mask]
    sigma = 1.4826 * float(np.median(np.abs(delta - np.median(delta))))
    raw = d["k"] * sigma
    tau = float(np.clip(np.ceil(raw * 1000.0) / 1000.0, d["floor_m"], d["cap_m"]))
    return {
        "tau_agree_m": tau,
        "sigma_clean_m": sigma,
        "k_sigma_m": raw,
        "clean_cells": int(mask.sum()),
        "clean_median_delta_m": float(np.median(delta)),
        "at_floor": tau <= d["floor_m"],
        "at_cap": tau >= d["cap_m"],
    }


def feature_bins(table: dict, config: dict) -> dict[str, np.ndarray]:
    f = config["features"]
    depth = np.where(table["lidar_valid"], table["lidar_depth"], table["colmap_depth"])
    out = {}
    for name, values, edges in (
        ("depth_m", depth, f["depth_edges_m"]),
        ("incidence_deg", table["incidence_deg"], f["incidence_edges_deg"]),
        ("edge_cells", table["edge_cells"].astype(float), f["edge_edges_cells"]),
    ):
        idx = np.digitize(values, edges)  # NaN -> len(edges)
        idx = np.where(np.isnan(values), len(edges) + 1, idx)
        out[name] = idx
    out["confidence"] = table["confidence"].astype(int)
    return out


def bin_label(name: str, index: int, config: dict) -> str:
    f = config["features"]
    edges = {
        "depth_m": f["depth_edges_m"],
        "incidence_deg": f["incidence_edges_deg"],
        "edge_cells": f["edge_edges_cells"],
    }
    if name == "confidence":
        return f"confidence={index}"
    e = edges[name]
    if index == len(e) + 1:
        return f"{name}=undefined"
    lo = "-inf" if index == 0 else e[index - 1]
    hi = "inf" if index == len(e) else e[index]
    return f"{name}=[{lo},{hi})"


def trust_table(table: dict, tau: float, config: dict) -> dict:
    """Agreement rate of the two sources per feature bin among BOTH cells."""
    d = config["derivation"]["trust"]
    classes = classify(table, tau)
    both = table["kind"] == BOTH
    agree = classes == CLASSES.index("AGREE")
    out = {}
    for name, idx in feature_bins(table, config).items():
        rows = {}
        for index in sorted(set(idx[both].tolist())):
            if bin_label(name, index, config).endswith("=undefined"):
                continue  # undefined bins (NaN features) are never labelled
            sel = both & (idx == index)
            n = int(sel.sum())
            rate = float(agree[sel].sum() / n) if n else None
            if n < d["min_cells"]:
                label = "insufficient"
            elif rate >= d["consistent_min"]:
                label = "consistent"
            elif rate < d["unreliable_max"]:
                label = "unreliable"
            else:
                label = "uncertain"
            rows[bin_label(name, index, config)] = {
                "cells": n,
                "agree_fraction": rate,
                "label": label,
            }
        out[name] = rows
    return out


class DataInsufficient(ValueError):
    """The comparison lacks the data to derive or confirm a policy (Outcome C)."""


def cell_trust(table: dict, trust: dict, config: dict) -> np.ndarray:
    """Per-cell label from the marginal trust table: all four features consistent ->
    trusted; any unreliable -> unreliable; anything else (uncertain, insufficient or
    undefined bins) -> uncertain."""
    n = len(table["kind"])
    trusted = np.ones(n, dtype=bool)
    unreliable = np.zeros(n, dtype=bool)
    for name, idx in feature_bins(table, config).items():
        labels = np.array(
            [
                trust[name]
                .get(bin_label(name, int(i), config), {})
                .get("label", "undefined")
                for i in idx
            ]
        )
        trusted &= labels == "consistent"
        unreliable |= labels == "unreliable"
    return np.where(trusted, "trusted", np.where(unreliable, "unreliable", "uncertain"))


def class_fractions(
    table: dict, tau: float, trust: dict | None = None, config: dict | None = None
) -> dict:
    classes = classify(table, tau)
    counted = classes != CLASSES.index("EXCLUDED")
    total = int(counted.sum())
    counts = {c: int((classes == i).sum()) for i, c in enumerate(CLASSES)}
    both = table["kind"] == BOTH
    n_both = int(both.sum())
    if total == 0:
        raise DataInsufficient("no counted cells in the comparison")
    groups = {
        "both_agree": counts["AGREE"] / total,
        "both_disagree": (counts["COLMAP_NEARER"] + counts["COLMAP_FARTHER"]) / total,
        "colmap_only": (
            counts["COLMAP_ONLY_LIDAR_BEHIND"]
            + counts["COLMAP_ONLY_LIDAR_NEAR"]
            + counts["COLMAP_ONLY_LIDAR_INVALID"]
        )
        / total,
        "lidar_only": counts["LIDAR_ONLY"] / total,
    }
    result = {
        "counts": counts,
        "counted_cells": total,
        "excluded_non_counted_fraction": counts["EXCLUDED"] / max(len(classes), 1),
        "quantisation_cells_not_in_table": int(
            table.get("quantization_cells", np.zeros(1)).sum()
        ),
        "groups": groups,
        "agree_fraction_of_both": counts["AGREE"] / n_both if n_both else None,
        "both_cells": n_both,
    }
    if trust is not None:
        only = classes == CLASSES.index("LIDAR_ONLY")
        label = cell_trust(table, trust, config)
        addable = only & (label == "trusted")
        result["lidar_only_by_trust"] = {
            k: int((only & (label == k)).sum())
            for k in ("trusted", "uncertain", "unreliable")
        }
        groups["lidar_only_addable"] = float(addable.sum()) / total
    return result


def flag_cameras(inputs: dict, config: dict) -> dict:
    r = config["derivation"]["camera_flag"]
    residual = {i: inputs["camera_residual_m"][i] for i in inputs["fit"]}
    median = float(np.median(list(residual.values())))
    limit = max(r["median_multiple"] * median, r["minimum_m"])
    return {
        "fit_median_residual_m": median,
        "limit_m": limit,
        "flagged": {str(i): v for i, v in residual.items() if v > limit},
    }


# --- policy ---------------------------------------------------------------------------


def evaluate_conditions(per_capture: dict, config: dict) -> dict:
    c = config["conditions"]
    compat = {k: v["agree_fraction_of_both"] for k, v in per_capture.items()}
    if any(x is None for x in compat.values()):
        raise DataInsufficient("a capture has no cells where both sources exist")
    addable = {
        k: v["groups"].get("lidar_only_addable", 0.0) for k, v in per_capture.items()
    }
    return {
        "compatibility": {
            "values": compat,
            "threshold": c["compatibility_agree_fraction_min"],
            "pass": all(
                x is not None and x >= c["compatibility_agree_fraction_min"]
                for x in compat.values()
            ),
        },
        "added_value": {
            "values": addable,
            "threshold": c["added_value_lidar_only_fraction_min"],
            "per_capture_pass": {
                k: x >= c["added_value_lidar_only_fraction_min"]
                for k, x in addable.items()
            },
            "pass": any(
                x >= c["added_value_lidar_only_fraction_min"] for x in addable.values()
            ),
        },
    }


def derive_policy(
    config: dict, datasets: Path, record_frames: list | None = None
) -> dict:
    """FIT views only.  `record_frames` collects every frame whose pixels were read."""
    tables, per_label, cams = {}, {}, {}
    for label in sorted(CAPTURES):
        inputs = load_inputs(label, config, datasets)
        views = []
        for frame in inputs["fit"]:
            if record_frames is not None:
                record_frames.append((label, frame))
            views.append(view_cells(inputs, frame, config))
        tables[label] = concat(views)
        per_label[label] = views
        cams[label] = flag_cameras(inputs, config)
    pooled = concat([tables[label] for label in sorted(tables)])
    tau = derive_tau(pooled, config)
    trust = trust_table(pooled, tau["tau_agree_m"], config)
    per_capture = {
        label: class_fractions(tables[label], tau["tau_agree_m"], trust, config)
        for label in tables
    }
    per_camera = {}
    for label in sorted(CAPTURES):
        flagged = set(cams[label]["flagged"])
        rows = {}
        for view in per_label[label]:
            try:
                rows[str(view["frame"])] = class_fractions(
                    concat([view]), tau["tau_agree_m"]
                )["agree_fraction_of_both"]
            except DataInsufficient:
                rows[str(view["frame"])] = None
        others = [v for k, v in rows.items() if k not in flagged and v is not None]
        per_camera[label] = {
            "flagged_agree_fraction_of_both": {
                k: rows[k] for k in sorted(flagged) if k in rows
            },
            "unflagged_median_agree_fraction_of_both": float(np.median(others))
            if others
            else None,
        }
    return {
        "version": "m11-02-hybrid-policy-v1",
        "derived_from": "FIT-camera views only (M11-01 split)",
        "protocol_sha256": PROTOCOL_SHA256,
        "tau": tau,
        "trust_table_pooled": trust,
        "class_fractions_fit": per_capture,
        "conditions_on_fit": evaluate_conditions(per_capture, config),
        "flagged_cameras": cams,
        "per_camera_agreement_fit": per_camera,
        "rules": config["policy_rules"],
        "m11_03_acceptance": config["m11_03_acceptance"],
        "fusion_proceed_conditions": config["conditions"],
    }


def validate_policy(
    policy: dict, config: dict, datasets: Path, record_frames: list | None = None
) -> dict:
    """HELD-OUT views under the frozen policy: stability of classification only."""
    if policy["protocol_sha256"] != PROTOCOL_SHA256:
        raise ValueError("policy was derived under a different protocol")
    tau = policy["tau"]["tau_agree_m"]
    trust = policy["trust_table_pooled"]
    s = config["stability"]
    tables, per_capture, checks = {}, {}, {}
    for label in sorted(CAPTURES):
        inputs = load_inputs(label, config, datasets)
        views = []
        for frame in inputs["held_out"]:
            if record_frames is not None:
                record_frames.append((label, frame))
            views.append(view_cells(inputs, frame, config))
        tables[label] = concat(views)
        per_capture[label] = class_fractions(tables[label], tau, trust, config)
    pooled = concat([tables[label] for label in sorted(tables)])
    re_tau = derive_tau(pooled, config)
    for label, held in per_capture.items():
        fit = policy["class_fractions_fit"][label]
        names = (
            "both_agree",
            "both_disagree",
            "colmap_only",
            "lidar_only",
            "lidar_only_addable",
        )
        diffs = {g: abs(held["groups"][g] - fit["groups"][g]) for g in names}
        checks[label] = {
            "group_differences": diffs,
            "pass": all(v <= s["class_fraction_abs_diff_max"] for v in diffs.values()),
        }
    tau_stable = abs(re_tau["tau_agree_m"] - tau) <= s["tau_abs_diff_max_m"]
    return {
        "held_out_class_fractions": per_capture,
        "held_out_tau_rederived": re_tau,
        "tau_stable": tau_stable,
        "stability": checks,
        "conditions_on_held_out": evaluate_conditions(per_capture, config),
        "stable": tau_stable and all(c["pass"] for c in checks.values()),
    }


def outcome(policy: dict, validation: dict, executed: bool = True) -> dict:
    fit_ok = policy["conditions_on_fit"]
    held_ok = validation["conditions_on_held_out"]
    compat = fit_ok["compatibility"]["pass"] and held_ok["compatibility"]["pass"]
    fit_value = fit_ok["added_value"]["per_capture_pass"]
    held_value = held_ok["added_value"]["per_capture_pass"]
    value = any(fit_value[k] and held_value.get(k, False) for k in fit_value)
    if not executed:
        result, reason = "D", "execution did not complete"
    elif not validation["stable"]:
        result, reason = (
            "C",
            "classification is not stable between FIT and HELD-OUT views",
        )
    elif not compat:
        result, reason = "B", "sources are not compatible: fusion rejected"
    elif not value:
        result, reason = (
            "B",
            "addable LiDAR coverage is negligible: metricized COLMAP alone suffices",
        )
    else:
        result, reason = (
            "A",
            "compatible, stable and complementary: fusion may proceed under the frozen policy",
        )
    return {"outcome": result, "reason": reason, "proceed_to_fusion": result == "A"}


# --- supplementary: whole-geometry comparison (descriptive only) -----------------------


def cell_keys(cells: np.ndarray) -> np.ndarray:
    shifted = cells.astype(np.int64) + (1 << 20)
    return shifted[:, 0] * (1 << 42) + shifted[:, 1] * (1 << 21) + shifted[:, 2]


def within_radius_fraction(
    source: np.ndarray, target: np.ndarray, size: float, cells: int
) -> float:
    """Fraction of `source` points whose voxel has a `target` voxel within `cells` voxels."""
    base = np.unique(np.floor(target / size).astype(np.int64), axis=0)
    offsets = np.array(
        [
            (x, y, z)
            for x in range(-cells, cells + 1)
            for y in range(-cells, cells + 1)
            for z in range(-cells, cells + 1)
        ]
    )
    keys = np.unique(np.concatenate([cell_keys(base + offset) for offset in offsets]))
    return float(
        np.isin(cell_keys(np.floor(source / size).astype(np.int64)), keys).mean()
    )


def supplementary_comparison(label: str, config: dict, datasets: Path) -> dict:
    """Metricized COLMAP vs L0 / L1 inside the robot band; not used for derivation or outcome."""
    s = config["supplementary"]
    inputs = load_inputs(label, config, datasets)
    base = ROOT / "results/m10/m10-02/candidates" / CAPTURES[label]
    l0 = evaluator.read_ply(base / "arkit-lidar-raw/full/run1/cloud.ply")["vertices"]
    l1 = evaluator.read_ply(base / "arkit-rgbd-tsdf/full-primary/run1/mesh.ply")[
        "vertices"
    ]

    def robot(points: np.ndarray) -> np.ndarray:
        return points[common.roi_masks(points, inputs["roi"])[1]]

    colmap, l0, l1 = robot(inputs["dense"]), robot(l0), robot(l1)
    out = {
        "points": {"colmap": len(colmap), "l0": len(l0), "l1_vertices": len(l1)},
        "within": {},
    }
    for radius in s["radii_cells"]:
        out["within"][f"{radius}_voxels_of_{s['voxel_m'] * 1000:.0f}mm"] = {
            "colmap_near_l0": within_radius_fraction(colmap, l0, s["voxel_m"], radius),
            "l0_near_colmap": within_radius_fraction(l0, colmap, s["voxel_m"], radius),
            "colmap_near_l1": within_radius_fraction(colmap, l1, s["voxel_m"], radius),
            "l1_near_colmap": within_radius_fraction(l1, colmap, s["voxel_m"], radius),
        }
    return out


# --- CLI -------------------------------------------------------------------------------


def execution_identity() -> dict:
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain", "--", "configs", "scripts", "tests"],
        cwd=ROOT,
        text=True,
    ).strip()
    return {
        "worktree_clean": not dirty,
        "script_sha256": common.sha256_file(Path(__file__)),
        "git_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
    }


def frozen_policy() -> dict:
    """The policy file, accepted only if it equals the committed (frozen) version."""
    committed = subprocess.run(
        ["git", "show", f"HEAD:{POLICY.relative_to(ROOT)}"],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if committed.returncode != 0 or committed.stdout != POLICY.read_bytes():
        raise ValueError(
            "policy is not frozen: it must equal the committed configs/m11-02-hybrid-policy-v1.json"
        )
    return json.loads(committed.stdout)


def freeze_evidence() -> dict:
    """Commit and time of the policy file (derive must precede any HELD-OUT read)."""
    out = subprocess.check_output(
        ["git", "log", "-1", "--format=%H %cI", "--", str(POLICY.relative_to(ROOT))],
        cwd=ROOT,
        text=True,
    ).split()
    return {"policy_commit": out[0], "policy_commit_time": out[1]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("derive", "validate", "supplementary", "reproduce"):
        p = sub.add_parser(name)
        p.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
        p.add_argument("--protocol-sha256", required=True)
        p.add_argument("--out", type=Path, required=True)
        if name == "reproduce":
            p.add_argument("--validation", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        config = protocol_config(args.protocol_sha256)
        identity = execution_identity()
        if not identity["worktree_clean"]:
            raise ValueError("configs/scripts/tests worktree must be clean")
        if args.command == "derive":
            if POLICY.exists():
                raise ValueError("policy already exists: derivation is a one-shot step")
            policy = derive_policy(config, args.datasets)
            policy["execution"] = identity
            POLICY.write_text(common.dump_json(policy), encoding="utf-8")
            args.out.write_text(
                common.dump_json({"policy_sha256": common.sha256_file(POLICY)}),
                encoding="utf-8",
            )
            print(
                common.dump_json(
                    {
                        "tau": policy["tau"],
                        "conditions_on_fit": policy["conditions_on_fit"],
                    }
                ),
                end="",
            )
        elif args.command == "validate":
            policy = frozen_policy()
            started = datetime.datetime.now(datetime.timezone.utc).isoformat()
            validation = validate_policy(policy, config, args.datasets)
            result = {
                "policy_sha256": common.sha256_file(POLICY),
                "freeze": {**freeze_evidence(), "validate_started_utc": started},
                "validation": validation,
                "decision": outcome(policy, validation),
                "execution": identity,
            }
            args.out.write_text(common.dump_json(result), encoding="utf-8")
            print(common.dump_json(result["decision"]), end="")
        elif args.command == "reproduce":
            policy = frozen_policy()
            saved = common.load_json(args.validation)
            again = derive_policy(config, args.datasets)
            for item in (policy, again):
                item.pop("execution", None)
            if common.dump_json(again) != common.dump_json(policy):
                raise ValueError("recomputed policy differs from the frozen policy")
            validation = validate_policy(frozen_policy(), config, args.datasets)
            if common.dump_json(validation) != common.dump_json(saved["validation"]):
                raise ValueError(
                    "recomputed validation differs from the saved validation"
                )
            if saved["policy_sha256"] != common.sha256_file(POLICY):
                raise ValueError("saved result refers to a different policy file")
            if common.dump_json(outcome(policy, validation)) != common.dump_json(
                saved["decision"]
            ):
                raise ValueError(
                    "saved decision differs from the decision recomputed from the evidence"
                )
            args.out.write_text(
                common.dump_json({"reproduced": True, "execution": identity}),
                encoding="utf-8",
            )
            print(common.dump_json({"reproduced": True}), end="")
        else:
            result = {
                label: supplementary_comparison(label, config, args.datasets)
                for label in sorted(CAPTURES)
            }
            args.out.write_text(
                common.dump_json({"supplementary": result, "execution": identity}),
                encoding="utf-8",
            )
            print(common.dump_json(result), end="")
        return 0
    except DataInsufficient as error:
        args.out.write_text(
            common.dump_json(
                {"outcome": "C", "reason": str(error), "proceed_to_fusion": False}
            ),
            encoding="utf-8",
        )
        print(f"m11_policy: Outcome C (insufficient data): {error}", file=sys.stderr)
        return 2
    except Exception as error:  # noqa: BLE001
        print(f"m11_policy: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
