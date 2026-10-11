#!/usr/bin/env python3
"""M12-02: second-generation dimension extraction (v2) built on the frozen M12-01 frame.

Changes from M12-01: tire width is the dense contiguous tread block (not a percentile range),
the plate is restricted to the region between the tire inner faces and to its largest in-plane
component, and the plate-end distances are referenced to the tire tangents (measurable with a ruler)
instead of the axle centre line. A hub diameter is added. Physical values are never an input.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m12_dimensions as base

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m12-02-dimensional-validation-v2.json"
PROTOCOL_SHA256 = "32925cdf562e258687f18bb69c0742cfbd6905e8022f4d33b99abdf3551d6ca3"

Unavailable = base.Unavailable
DIMENSIONS_V2 = ("E01", "E02", "E03", "E04", "E05", "E06", "E07", "E08")
# E01 tire width, E02 plate length, E03 near plate end to near tire tangent,
# E04 far plate end to far tire tangent, E05 hub diameter, E06 tire outer diameter,
# E07 overall width over tires, E08 spacing between the two hub faces


def dense_block(
    values: np.ndarray, bin_m: float, fraction: float
) -> tuple[float, float]:
    """Edges of the contiguous histogram block around the peak with counts >= fraction*peak."""
    lo, hi = float(values.min()), float(values.max())
    edges = np.arange(lo, hi + 2 * bin_m, bin_m)
    hist, edges = np.histogram(values, bins=edges)
    peak = int(hist.argmax())
    floor = fraction * hist[peak]
    left = right = peak
    while left > 0 and hist[left - 1] >= floor:
        left -= 1
    while right < len(hist) - 1 and hist[right + 1] >= floor:
        right += 1
    return float(edges[left]), float(edges[right + 1])


def tread_blocks(
    points: np.ndarray, black: np.ndarray, frame: dict, cfg: dict
) -> list[dict]:
    t = cfg["tread"]
    axis = frame["axis"]
    out = []
    for fit in frame["fits"]:
        d = points - fit["centre"]
        along = d @ axis
        rad = np.linalg.norm(d - np.outer(along, axis), axis=1)
        ring = (
            black
            & (np.abs(rad - fit["radius_m"]) <= t["band_m"])
            & (np.abs(along) <= t["window_m"])
        )
        if ring.sum() < t["min_points"]:
            raise Unavailable("too few tread-ring points")
        lo, hi = dense_block(along[ring], t["bin_m"], t["fraction"])
        shift = float((fit["centre"] - frame["origin"]) @ axis)
        out.append(
            {
                "lo": shift + lo,
                "hi": shift + hi,
                "width": hi - lo,
                "radius": fit["radius_m"],
            }
        )
    return out


def hub_faces(
    points: np.ndarray, yellow: np.ndarray, frame: dict, cfg: dict
) -> tuple[list[float], list[float]]:
    h = cfg["hub_fit"]
    axis = frame["axis"]
    u, v = base.plane_basis(axis)
    diameters, positions = [], []
    for fit in frame["fits"]:
        d = points - fit["centre"]
        along = d @ axis
        rad = np.linalg.norm(d - np.outer(along, axis), axis=1)
        sel = yellow & (rad <= h["search_radius_m"]) & (np.abs(along) <= h["window_m"])
        if sel.sum() < h["min_points"]:
            raise Unavailable("too few hub points")
        a = along[sel]
        edges = np.arange(a.min(), a.max() + 2 * h["bin_m"], h["bin_m"])
        hist, edges = np.histogram(a, bins=edges)
        k = int(hist.argmax())
        centre_a = 0.5 * (edges[k] + edges[k + 1])
        face = sel.copy()
        face[sel] = np.abs(a - centre_a) <= h["slab_m"]
        xy = np.c_[d[face] @ u, d[face] @ v]
        if len(xy) < h["min_points"]:
            raise Unavailable("hub face has too few points")
        c = xy.mean(axis=0)
        ang = np.arctan2(xy[:, 1] - c[1], xy[:, 0] - c[0])
        r = np.linalg.norm(xy - c, axis=1)
        sector = (
            np.floor((ang + np.pi) / (2 * np.pi) * h["sectors"]).astype(int)
            % h["sectors"]
        )
        edge = []
        for s in range(h["sectors"]):
            m = sector == s
            if m.sum() >= h["min_sector_points"]:
                i = np.flatnonzero(m)[np.argmax(r[m])]
                edge.append(xy[i])
        if len(edge) < h["min_sectors"]:
            raise Unavailable("hub disc is not fully visible")
        e = np.array(edge)
        mat = np.c_[2 * e, np.ones(len(e))]
        sol = np.linalg.lstsq(mat, (e**2).sum(axis=1), rcond=None)[0]
        radius = float(np.sqrt(sol[2] + sol[0] ** 2 + sol[1] ** 2))
        diameters.append(2.0 * radius)
        positions.append(float((fit["centre"] - frame["origin"]) @ axis) + centre_a)
    return diameters, positions


def plate_v2(
    points: np.ndarray, tan: np.ndarray, frame: dict, blocks: list[dict], cfg: dict
) -> dict:
    p = cfg["plate_v2"]
    plate = base.plate_plane(points, tan, frame, cfg["v1"])
    axis, origin = frame["axis"], frame["origin"]
    inner_lo = min(b["hi"] for b in blocks)  # inner face of the tire at the low side
    inner_hi = max(b["lo"] for b in blocks)
    if inner_hi <= inner_lo:
        raise Unavailable("tire inner faces are not ordered")
    near = tan & (
        np.linalg.norm(points - origin, axis=1) <= cfg["v1"]["plate"]["roi_radius_m"]
    )
    q = points - origin
    dist = q @ plate["normal"] - plate["offset_m"]
    alpha = q @ axis
    lam = q @ plate["long_axis"]
    inside = (
        near
        & (np.abs(dist) <= cfg["v1"]["plate"]["inlier_m"])
        & (alpha >= inner_lo)
        & (alpha <= inner_hi)
    )
    if inside.sum() < p["min_points"]:
        raise Unavailable("too few plate points between the tire inner faces")
    cells = np.floor(np.c_[alpha[inside], lam[inside]] / p["voxel_m"]).astype(np.int64)
    labels = base.components(np.c_[cells, np.zeros(len(cells))] * 1.0, 1.0)
    big = np.bincount(labels).argmax()
    keep = labels == big
    lam_k = lam[inside][keep]
    if keep.sum() < p["min_points"]:
        raise Unavailable("largest plate component is too small")
    lo, hi = base.trimmed_range(lam_k, p["extent_percentile"])
    return {"lo": lo, "hi": hi, "length_m": hi - lo, "points": int(keep.sum())}


def extract(points: np.ndarray, colors: np.ndarray, cfg: dict) -> dict:
    masks = base.colour_masks(colors, cfg["v1"])
    out = {k: {"available": False} for k in DIMENSIONS_V2}

    def put(key, value, **extra):
        out[key] = {"available": True, "value_m": float(value), **extra}

    def fail(keys, error):
        for k in keys:
            out[k] = {"available": False, "reason": str(error)}

    try:
        frame = base.tires(points, masks, cfg["v1"])
        blocks = tread_blocks(points, masks["black"], frame, cfg)
    except Unavailable as error:
        fail(DIMENSIONS_V2, error)
        return {"dimensions": out}
    put("E06", frame["diameter_mean_m"])
    put("E07", frame["overall_width_m"])
    put("E01", float(np.mean([b["width"] for b in blocks])))
    try:
        diameters, positions = hub_faces(points, masks["yellow"], frame, cfg)
        put("E05", float(np.mean(diameters)))
        put("E08", abs(positions[1] - positions[0]))
    except Unavailable as error:
        fail(("E05", "E08"), error)
    try:
        plate = plate_v2(points, masks["tan"], frame, blocks, cfg)
        radius = float(np.mean([b["radius"] for b in blocks]))
        near_end, far_end = -plate["lo"], plate["hi"]
        if near_end <= 0.0 or far_end <= 0.0:
            raise Unavailable("the axle line does not cross the plate")
        near_end, far_end = sorted((near_end, far_end))
        if near_end <= radius:
            raise Unavailable(
                "the near plate end does not extend beyond the tire tangent"
            )
        put("E02", plate["length_m"])
        put("E03", near_end - radius)
        put("E04", far_end - radius)
    except Unavailable as error:
        fail(("E02", "E03", "E04"), error)
    return {"dimensions": out}


def repeatability(points: np.ndarray, colors: np.ndarray, cfg: dict) -> dict:
    """Deterministic half-sample repeatability of every v2 dimension."""
    r = cfg["repeatability"]
    base_result = extract(points, colors, cfg)["dimensions"]
    samples = []
    for k in range(r["resamples"]):
        rng = np.random.default_rng(r["seed"] + k)
        keep = rng.random(len(points)) < r["fraction"]
        samples.append(extract(points[keep], colors[keep], cfg)["dimensions"])
    summary = {}
    for key in DIMENSIONS_V2:
        values = [x[key]["value_m"] for x in samples if x[key]["available"]]
        summary[key] = {
            "base_available": base_result[key]["available"],
            "resamples_available": len(values),
            "sd_m": float(np.std(values, ddof=1)) if len(values) > 1 else None,
            "range_m": float(max(values) - min(values)) if values else None,
        }
    return summary


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M12-02 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


def run(label: str, config: dict) -> dict:
    xyz, colors, roi = base.load_geometry(label, config)
    points, c = base.robot_points(xyz, colors, roi, config["v1"])
    result = extract(points, c, config)
    return {
        "label": label,
        "robot_points": len(points),
        "dimensions_mm": {
            k: ({**v, "value_mm": v["value_m"] * 1000.0} if v["available"] else v)
            for k, v in result["dimensions"].items()
        },
        "repeatability": repeatability(points, c, config),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", choices=sorted(base.CAPTURES), required=True)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        config = protocol_config(args.protocol_sha256)
        if args.out.exists():
            raise ValueError("output exists: extraction is a one-shot sealed step")
        result = run(args.label, config)
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(
            common.sha256_file(args.out)
        )  # values stay blinded; only the hash is shown
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m12_02_dimensions: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
