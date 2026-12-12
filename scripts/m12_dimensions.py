#!/usr/bin/env python3
"""M12-01: extract frozen physical dimensions from the metricized COLMAP geometry.

Every step is deterministic and parameterised only by the frozen protocol.  The
physical (ground-truth) values are never an input of this module: the extractor
runs on the M11 candidate, its output is sealed (hashed) before any physical
value is received, and the physical values are used afterwards for validation
only (never for scale correction).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m12-01-dimensional-validation-v1.json"
PROTOCOL_SHA256 = "e654e668dd04841601bc80efa3160cf8b8d5b9784dc37fdeaa0fef5b7858724c"
CAPTURES = {"A": "capture-a", "B": "capture-b"}
DIMENSIONS = ("D01", "D02", "D03", "D04", "D05", "D06", "D07", "D08")


class Unavailable(ValueError):
    """The geometry does not support an unambiguous measurement of a dimension."""


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M12-01 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


# --- colour classes ------------------------------------------------------------------


def colour_masks(colors: np.ndarray, cfg: dict) -> dict[str, np.ndarray]:
    c = colors.astype(float)
    r, g, b = c[:, 0], c[:, 1], c[:, 2]
    y = cfg["colour"]["yellow"]
    yellow = (
        (r > y["r_min"])
        & (g > y["g_min"])
        & (b < y["b_max"])
        & (r - b > y["rb_min"])
        & (g - b > y["gb_min"])
    )
    black = c.max(axis=1) < cfg["colour"]["black_max"]
    t = cfg["colour"]["tan"]
    tan = (
        (~yellow)
        & (~black)
        & (r >= t["r_min"])
        & (g > b)
        & (r - b >= t["rb_min"])
        & (r - b <= t["rb_max"])
    )
    return {"yellow": yellow, "black": black, "tan": tan}


def components(points: np.ndarray, voxel: float) -> np.ndarray:
    """Labels of the 26-connected components of the occupied voxels (deterministic)."""
    cells = np.floor(points / voxel).astype(np.int64)
    keys, inverse = np.unique(cells, axis=0, return_inverse=True)
    index = {tuple(k): i for i, k in enumerate(keys)}
    parent = list(range(len(keys)))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    offsets = [
        (a, b, c)
        for a in (-1, 0, 1)
        for b in (-1, 0, 1)
        for c in (-1, 0, 1)
        if (a, b, c) != (0, 0, 0)
    ]
    for key, i in index.items():
        for o in offsets:
            j = index.get((key[0] + o[0], key[1] + o[1], key[2] + o[2]))
            if j is not None:
                parent[find(i)] = find(j)
    roots = np.array([find(i) for i in inverse.reshape(-1)])
    _, labels = np.unique(roots, return_inverse=True)
    return labels


# --- tires ---------------------------------------------------------------------------


def trimmed_range(values: np.ndarray, percentile: float) -> tuple[float, float]:
    """Percentile range corrected for the trimmed tails of a uniformly filled extent."""
    lo, hi = np.percentile(values, [percentile, 100 - percentile])
    half = 0.5 * (hi - lo) / (1.0 - 2.0 * percentile / 100.0)
    mid = 0.5 * (hi + lo)
    return float(mid - half), float(mid + half)


def hub_seeds(
    points: np.ndarray, yellow: np.ndarray, cfg: dict
) -> tuple[np.ndarray, np.ndarray]:
    """Centroids of the two largest yellow components: coarse wheel centres."""
    h = cfg["hub"]
    ys = points[yellow]
    if len(ys) < 2 * h["min_points"]:
        raise Unavailable("too few yellow points for two wheel hubs")
    labels = components(ys, h["voxel_m"])
    counts = np.bincount(labels)
    order = np.argsort(-counts, kind="stable")[:2]
    if counts[order[1]] < h["min_points"]:
        raise Unavailable("second yellow component is too small to be a hub")
    c1, c2 = (ys[labels == i].mean(axis=0) for i in order)
    distance = float(np.linalg.norm(c2 - c1))
    if not h["distance_range_m"][0] <= distance <= h["distance_range_m"][1]:
        raise Unavailable(
            f"hub separation {distance:.3f} m is outside the frozen plausible range"
        )
    return c1, c2


def plane_basis(axis: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    helper = (
        np.array([1.0, 0.0, 0.0]) if abs(axis[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    )
    u = np.cross(axis, helper)
    u /= np.linalg.norm(u)
    return u, np.cross(axis, u)


def radial_peak(
    xy: np.ndarray, centre: np.ndarray, cfg: dict
) -> tuple[float, int, int]:
    """Largest-radius strong peak of the radial histogram about `centre`."""
    t = cfg["tire"]
    r = np.linalg.norm(xy - centre, axis=1)
    edges = np.arange(t["r_min_m"], t["r_max_m"] + t["bin_m"], t["bin_m"])
    hist, _ = np.histogram(r, bins=edges)
    smooth = hist + np.roll(hist, 1) + np.roll(hist, -1)
    best = int(smooth.max())
    if best == 0:
        return 0.0, 0, 0
    strong = np.flatnonzero(smooth >= t["peak_fraction"] * best)
    pick = int(strong.max())
    lo, hi = edges[pick] - t["bin_m"], edges[pick] + 2 * t["bin_m"]
    ring = r[(r >= lo) & (r < hi)]
    return float(np.median(ring)), best, int(smooth[pick])


def fit_tire(
    points: np.ndarray, black: np.ndarray, seed: np.ndarray, axis: np.ndarray, cfg: dict
) -> dict:
    t = cfg["tire"]
    d = points - seed
    along = d @ axis
    radial_vec = d - np.outer(along, axis)
    near = (
        black
        & (np.abs(along) <= t["axial_window_m"])
        & (np.linalg.norm(radial_vec, axis=1) <= t["search_radius_m"])
    )
    if near.sum() < t["min_points"]:
        raise Unavailable("too few black points around the wheel")
    u, v = plane_basis(axis)
    xy = np.c_[d[near] @ u, d[near] @ v]
    grid = np.arange(
        -t["centre_search_m"], t["centre_search_m"] + 1e-9, t["centre_step_m"]
    )
    best = (-1, np.zeros(2))
    for cx in grid:
        for cy in grid:
            score = radial_peak(xy, np.array([cx, cy]), cfg)[1]
            if score > best[0]:
                best = (score, np.array([cx, cy]))
    fine = np.arange(-t["refine_m"], t["refine_m"] + 1e-9, t["refine_step_m"])
    centre = best[1]
    for _ in range(2):
        candidates = [
            (
                radial_peak(xy, centre + np.array([dx, dy]), cfg)[1],
                centre + np.array([dx, dy]),
            )
            for dx in fine
            for dy in fine
        ]
        score, centre = max(
            candidates, key=lambda item: (item[0], -np.abs(item[1] - best[1]).sum())
        )
    radius, _, chosen = radial_peak(xy, centre, cfg)
    if chosen < t["min_peak_points"]:
        raise Unavailable("no strong circular tread ring was found")
    radii = np.linalg.norm(xy - centre, axis=1)
    tread = np.abs(radii - radius) <= t["tread_band_m"]
    axial = along[near][tread]
    if len(axial) < t["min_tread_points"]:
        raise Unavailable("too few tread points")
    lo, hi = trimmed_range(axial, t["axial_percentile"])
    centre3 = seed + centre[0] * u + centre[1] * v + 0.5 * (lo + hi) * axis
    return {
        "centre": centre3,
        "radius_m": radius,
        "diameter_m": 2.0 * radius,
        "axial_range_m": (float(lo), float(hi)),
        "width_m": float(hi - lo),
        "peak_points": chosen,
        "tread_points": int(tread.sum()),
        "seed_offset_m": float(np.linalg.norm(centre3 - seed)),
    }


def tires(points: np.ndarray, masks: dict, cfg: dict) -> dict:
    c1, c2 = hub_seeds(points, masks["yellow"], cfg)
    axis = (c2 - c1) / np.linalg.norm(c2 - c1)
    fits = []
    for _ in range(2):  # second pass with the axis refined from the fitted tire centres
        fits = [fit_tire(points, masks["black"], c, axis, cfg) for c in (c1, c2)]
        refined = fits[1]["centre"] - fits[0]["centre"]
        refined /= np.linalg.norm(refined)
        if (
            np.degrees(np.arccos(np.clip(abs(refined @ axis), -1, 1)))
            < cfg["tire"]["axis_converged_deg"]
        ):
            break
        axis = refined
        c1, c2 = fits[0]["centre"], fits[1]["centre"]
    origin = 0.5 * (fits[0]["centre"] + fits[1]["centre"])
    # axial ranges are relative to each fit's own seed; re-express relative to the common origin
    ranges = []
    for f, seed in zip(fits, (c1, c2)):
        offset = float((seed - origin) @ axis)
        ranges.append((offset + f["axial_range_m"][0], offset + f["axial_range_m"][1]))
    outer_width = max(r[1] for r in ranges) - min(r[0] for r in ranges)
    return {
        "axis": axis,
        "origin": origin,
        "fits": fits,
        "diameter_mean_m": float(np.mean([f["diameter_m"] for f in fits])),
        "diameter_spread_m": float(abs(fits[0]["diameter_m"] - fits[1]["diameter_m"])),
        "width_mean_m": float(np.mean([f["width_m"] for f in fits])),
        "overall_width_m": float(outer_width),
        "centre_distance_m": float(
            np.linalg.norm(fits[1]["centre"] - fits[0]["centre"])
        ),
    }


# --- plate ---------------------------------------------------------------------------


def plate_plane(points: np.ndarray, tan: np.ndarray, frame: dict, cfg: dict) -> dict:
    p = cfg["plate"]
    axis, origin = frame["axis"], frame["origin"]
    near = tan & (np.linalg.norm(points - origin, axis=1) <= p["roi_radius_m"])
    pts = points[near]
    if len(pts) < p["min_points"]:
        raise Unavailable("too few plate-coloured points")
    u, v = plane_basis(axis)
    best = (-1, 0.0, 0.0)
    for theta in np.deg2rad(np.arange(0.0, 180.0, p["angle_step_deg"])):
        normal = np.cos(theta) * u + np.sin(theta) * v
        offset = (pts - origin) @ normal
        lo, hi = -p["offset_window_m"], p["offset_window_m"]
        window = (offset >= lo) & (offset <= hi)
        if not window.any():
            continue
        bins = np.floor((offset[window] - lo) / p["bin_m"]).astype(int)
        hist = np.bincount(bins)
        smooth = hist + np.pad(hist[1:], (0, 1)) + np.pad(hist[:-1], (1, 0))
        k = int(smooth.argmax())
        if smooth[k] > best[0]:
            best = (int(smooth[k]), float(theta), float(lo + (k + 0.5) * p["bin_m"]))
    if best[0] < p["min_inliers"]:
        raise Unavailable("no plate plane with enough support")
    theta, offset = best[1], best[2]
    normal = np.cos(theta) * u + np.sin(theta) * v
    distance = (pts - origin) @ normal - offset
    inlier = np.abs(distance) <= p["inlier_m"]
    plane_offset = offset + float(np.median(distance[inlier]))
    long_axis = np.cross(normal, axis)
    long_axis /= np.linalg.norm(long_axis)
    q = pts[inlier] - origin
    alpha, lam = q @ axis, q @ long_axis
    pct = p["extent_percentile"]
    a_lo, a_hi = trimmed_range(alpha, pct)
    l_lo, l_hi = trimmed_range(lam, pct)
    return {
        "normal": normal,
        "offset_m": plane_offset,
        "long_axis": long_axis,
        "inliers": int(inlier.sum()),
        "width_m": float(a_hi - a_lo),
        "length_m": float(l_hi - l_lo),
        "lambda_range_m": (float(l_lo), float(l_hi)),
        "alpha_range_m": (float(a_lo), float(a_hi)),
    }


# --- assembly ------------------------------------------------------------------------


def extract(points: np.ndarray, colors: np.ndarray, cfg: dict) -> dict:
    """All frozen dimensions (metres) with per-dimension availability."""
    masks = colour_masks(colors, cfg)
    out: dict[str, dict] = {k: {"available": False} for k in DIMENSIONS}
    diagnostics: dict = {}

    def put(key: str, value: float, **extra) -> None:
        out[key] = {"available": True, "value_m": float(value), **extra}

    def fail(keys, error: Unavailable) -> None:
        for key in keys:
            out[key] = {"available": False, "reason": str(error)}

    try:
        frame = tires(points, masks, cfg)
    except Unavailable as error:
        fail(DIMENSIONS, error)
        return {"dimensions": out, "diagnostics": diagnostics}
    diagnostics["tires"] = {
        "diameters_m": [f["diameter_m"] for f in frame["fits"]],
        "widths_m": [f["width_m"] for f in frame["fits"]],
        "diameter_spread_m": frame["diameter_spread_m"],
        "centre_distance_m": frame["centre_distance_m"],
        "peak_points": [f["peak_points"] for f in frame["fits"]],
        "tread_points": [f["tread_points"] for f in frame["fits"]],
    }
    put("D01", frame["diameter_mean_m"], spread_m=frame["diameter_spread_m"])
    put("D02", frame["width_mean_m"])
    put("D03", frame["overall_width_m"])
    put("D08", frame["centre_distance_m"])
    try:
        plate = plate_plane(points, masks["tan"], frame, cfg)
    except Unavailable as error:
        fail(("D04", "D05", "D06", "D07"), error)
        return {"dimensions": out, "diagnostics": diagnostics}
    diagnostics["plate"] = {
        "inliers": plate["inliers"],
        "offset_from_axle_m": plate["offset_m"],
    }
    put("D04", plate["length_m"])
    put("D05", plate["width_m"])
    lo, hi = plate["lambda_range_m"]
    if lo >= 0.0 or hi <= 0.0:
        fail(("D06", "D07"), Unavailable("the axle line does not cross the plate"))
        return {"dimensions": out, "diagnostics": diagnostics}
    near, far = sorted(
        (abs(lo), abs(hi))
    )  # axle line is at lambda = 0 (origin on the axle)
    put("D06", near)
    put("D07", far)
    return {"dimensions": out, "diagnostics": diagnostics}


def repeatability(points: np.ndarray, colors: np.ndarray, cfg: dict) -> dict:
    """Deterministic half-sample repeatability of every available dimension."""
    r = cfg["repeatability"]
    base = extract(points, colors, cfg)["dimensions"]
    samples = []
    for k in range(r["resamples"]):
        rng = np.random.default_rng(r["seed"] + k)
        keep = rng.random(len(points)) < r["fraction"]
        samples.append(extract(points[keep], colors[keep], cfg)["dimensions"])
    summary = {}
    for key in DIMENSIONS:
        values = [s[key]["value_m"] for s in samples if s[key]["available"]]
        summary[key] = {
            "base_available": base[key]["available"],
            "resamples_available": len(values),
            "sd_m": float(np.std(values, ddof=1)) if len(values) > 1 else None,
            "range_m": float(max(values) - min(values)) if values else None,
        }
    return summary


def load_geometry(label: str, config: dict) -> tuple[np.ndarray, np.ndarray, dict]:
    """Metricized dense points, M10-07 colours (same vertex order) and the frozen ROI."""
    pinned = config["inputs"]["captures"][label]
    base11 = ROOT / config["inputs"]["m11_01_root"] / f"{label}-primary"
    base10 = ROOT / config["inputs"]["m10_07_root"] / f"{label}-primary"
    for path, key in (
        (base11 / "dense.ply", "metricized_dense"),
        (base10 / "fused.ply", "m10_07_fused"),
        (base11 / "candidate.json", "m11_candidate_json"),
    ):
        if common.sha256_file(path) != pinned[key]:
            raise ValueError(f"{path.name} differs from the pin")
    from scripts import m10_evaluate as evaluator

    xyz = evaluator.read_ply(base11 / "dense.ply")["vertices"]
    data = (base10 / "fused.ply").read_bytes()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    header = data[:end].decode("ascii").splitlines()
    n = int(next(h for h in header if h.startswith("element vertex")).split()[2])
    layout = [tuple(h.split()[1:]) for h in header if h.startswith("property")]
    expected = [("float", n) for n in ("x", "y", "z", "nx", "ny", "nz")] + [
        ("uchar", n) for n in ("red", "green", "blue")
    ]
    if layout != expected:
        raise ValueError("unexpected M10-07 fused.ply layout")
    dtype = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("c", "u1", 3)])
    rows = np.frombuffer(data, dtype=dtype, count=n, offset=end)
    if n != len(xyz):
        raise ValueError("metricized and M10-07 vertex counts differ")
    roi = common.load_json(common.FROZEN_PATH)["captures"][CAPTURES[label]]["roi"]
    return xyz, rows["c"], roi


def robot_points(
    xyz: np.ndarray, colors: np.ndarray, roi: dict, cfg: dict
) -> tuple[np.ndarray, np.ndarray]:
    _, robot = common.roi_masks(xyz, roi)
    height = xyz[:, 1] - roi["support_y_m"]
    keep = robot & (height >= cfg["robot"]["min_height_m"])
    return xyz[keep], colors[keep]


def run(label: str, config: dict) -> dict:
    xyz, colors, roi = load_geometry(label, config)
    ext = config["extraction"]
    points, c = robot_points(xyz, colors, roi, ext)
    result = extract(points, c, ext)
    return {
        "label": label,
        "capture": CAPTURES[label],
        "robot_points": len(points),
        "dimensions_mm": {
            k: ({**v, "value_mm": v["value_m"] * 1000.0} if v["available"] else v)
            for k, v in result["dimensions"].items()
        },
        "diagnostics": result["diagnostics"],
        "repeatability": repeatability(points, c, ext),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--label", choices=sorted(CAPTURES), required=True)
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
        print(f"m12_dimensions: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
