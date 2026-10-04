#!/usr/bin/env python3
"""Coordinate-consistency check for robot-reconstruction-capture-v1 packages.

Checks, with precommitted thresholds (configs/rrcapture-consistency-v1.json),
that recorded depth + intrinsics + native ARKit poses form one coherent metric
world frame under the documented convention (docs/iphone-capture.md):

- cross-frame depth reprojection: points back-projected from frame j are
  projected into frame i and compared with frame i's depth. The same is done
  under control conventions (u mirrored, v flipped); a valid capture must fit
  the documented convention and clearly reject the controls.
- the dominant horizontal level lies below every camera, is stable across
  frames, and is level (gravity-aligned world +Y up).

Outcome: pass / fail / inconclusive (e.g. too little parallax for the
controls to be discriminated, or no dominant horizontal plane).
Standard library only; no ICP, pose optimisation, or rescaling.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from array import array
from pathlib import Path

try:
    from scripts.verify_rrcapture import (
        CaptureError,
        load_frames,
        safe_relative_path,
        verify_package,
    )
except ModuleNotFoundError as exc:  # Direct execution puts scripts/ on sys.path.
    if exc.name not in ("scripts", "scripts.verify_rrcapture"):
        raise
    from verify_rrcapture import (  # type: ignore[no-redef]
        CaptureError,
        load_frames,
        safe_relative_path,
        verify_package,
    )

SCHEMA_VERSION = "rrcapture-consistency-v1"
DEFAULT_CONFIG = (
    Path(__file__).resolve().parents[1] / "configs" / "rrcapture-consistency-v1.json"
)
# Sign applied to the OpenCV-style (x, y) ray components before the ARKit flip.
CONVENTIONS = {
    "arkit": (1.0, 1.0),
    "control_mirror_u": (-1.0, 1.0),
    "control_flip_v": (1.0, -1.0),
}
CONFIG_KEYS = {
    "schema_version",
    "depth_stream",
    "min_confidence",
    "pixel_stride",
    "pair_gaps",
    "pair_start_step",
    "level_frame_step",
    "level_bin_m",
    "level_search_m",
    "min_level_points",
    "plane_band_m",
    "thresholds",
}
OPTIONAL_CONFIG_KEYS = {"description"}
FRACTION_THRESHOLDS = {
    "reprojection_within_fraction_min",
    "min_pair_overlap",
    "min_plane_fraction",
}
THRESHOLD_KEYS = {
    "within_tolerance_m",
    "reprojection_median_m_max",
    "reprojection_within_fraction_min",
    "min_pairs",
    "min_pair_overlap",
    "control_median_ratio_min",
    "discrimination_floor_m",
    "level_spread_m_max",
    "plane_tilt_deg_max",
    "plane_rms_m_max",
    "min_plane_fraction",
}
EXIT_CODES = {"pass": 0, "fail": 1, "inconclusive": 3, "error": 4}
MIN_CAMERA_DEPTH_M = 0.05


class Frame:
    """Depth/confidence plus depth-resolution intrinsics and rigid pose."""

    def __init__(self, package: Path, record: dict, depth_stream: str) -> None:
        entry = record[depth_stream]
        confidence = record[depth_stream.replace("depth", "confidence")]
        if confidence is None:
            raise CaptureError(
                f"frame {record['frame_index']}: confidence for {depth_stream} missing"
            )
        self.width, self.height = entry["width"], entry["height"]
        self.depth = array("f")
        self.depth.frombytes(
            safe_relative_path(package, entry["path"], "depth").read_bytes()
        )
        if sys.byteorder == "big":
            self.depth.byteswap()
        self.confidence = safe_relative_path(
            package, confidence["path"], "confidence"
        ).read_bytes()
        k = record["camera_intrinsics"]
        sx = self.width / record["rgb"]["width"]
        sy = self.height / record["rgb"]["height"]
        self.fx, self.fy = k[0][0] * sx, k[1][1] * sy
        self.cx, self.cy = k[0][2] * sx, k[1][2] * sy
        t = record["camera_transform"]
        self.rotation = [row[:3] for row in t[:3]]
        self.translation = [t[r][3] for r in range(3)]

    def backproject(
        self, sign: tuple[float, float], stride: int, min_confidence: int
    ) -> list[tuple[float, float, float]]:
        su, sv = sign
        r, t = self.rotation, self.translation
        points = []
        for row in range(0, self.height, stride):
            for col in range(0, self.width, stride):
                offset = row * self.width + col
                d = self.depth[offset]
                if self.confidence[offset] < min_confidence:
                    continue
                if not (math.isfinite(d) and d > 0):
                    continue
                x = su * (col + 0.5 - self.cx) / self.fx * d
                y = sv * (row + 0.5 - self.cy) / self.fy * d
                cam = (x, -y, -d)  # OpenCV-style ray -> ARKit camera axes
                points.append(
                    tuple(
                        r[k][0] * cam[0] + r[k][1] * cam[1] + r[k][2] * cam[2] + t[k]
                        for k in range(3)
                    )
                )
        return points

    def depth_residual(
        self,
        point: tuple[float, float, float],
        sign: tuple[float, float],
        min_confidence: int,
    ) -> float | None:
        """|recorded depth - predicted depth| where the point lands, else None."""
        r, t = self.rotation, self.translation
        rel = [point[k] - t[k] for k in range(3)]
        ax, ay, az = (sum(r[k][c] * rel[k] for k in range(3)) for c in range(3))
        z = -az
        if z <= MIN_CAMERA_DEPTH_M:
            return None
        su, sv = sign
        u = self.fx * (su * ax) / z + self.cx
        v = self.fy * (sv * -ay) / z + self.cy
        col, row = math.floor(u), math.floor(v)
        if not (0 <= col < self.width and 0 <= row < self.height):
            return None
        offset = row * self.width + col
        d = self.depth[offset]
        if self.confidence[offset] < min_confidence or not (math.isfinite(d) and d > 0):
            return None
        return abs(d - z)


def percentile(values: list[float], q: float) -> float:
    """Nearest-rank percentile on a non-empty list (deterministic)."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))]


def median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return ordered[mid]
    return 0.5 * (ordered[mid - 1] + ordered[mid])


def histogram_mode(values: list[float], bin_m: float) -> float:
    counts: dict[int, int] = {}
    for value in values:
        key = math.floor(value / bin_m)
        counts[key] = counts.get(key, 0) + 1
    key = max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    return (key + 0.5) * bin_m


def fit_horizontal_plane(
    points: list[tuple[float, float, float]],
) -> tuple[float, float] | None:
    """Least-squares y = a x + b z + c. Returns (tilt_deg, rms_m) or None."""
    n = len(points)
    if n < 3:
        return None
    # Centre on the centroid to avoid cancellation with large world offsets.
    mx = sum(p[0] for p in points) / n
    my = sum(p[1] for p in points) / n
    mz = sum(p[2] for p in points) / n
    centred = [(p[0] - mx, p[1] - my, p[2] - mz) for p in points]
    sxx = sum(p[0] * p[0] for p in centred)
    szz = sum(p[2] * p[2] for p in centred)
    sxz = sum(p[0] * p[2] for p in centred)
    sxy = sum(p[0] * p[1] for p in centred)
    szy = sum(p[2] * p[1] for p in centred)
    det = sxx * szz - sxz * sxz
    # Near-collinear footprint: the plane orientation is not determined.
    if det <= 1e-9 * max(sxx * szz, 1e-30):
        return None
    a = (sxy * szz - szy * sxz) / det
    b = (szy * sxx - sxy * sxz) / det
    norm = math.sqrt(1 + a * a + b * b)
    rms = math.sqrt(sum((p[1] - (a * p[0] + b * p[2])) ** 2 for p in centred) / n)
    return math.degrees(math.atan(math.hypot(a, b))), rms / norm


def _require_positive(value: object, name: str) -> None:
    if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
        raise CaptureError(f"config {name} must be a positive finite number")


def load_config(path: Path) -> dict:
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise CaptureError(f"invalid config JSON: {path}") from exc
    if not isinstance(config, dict) or CONFIG_KEYS - set(config):
        raise CaptureError(f"config must contain {sorted(CONFIG_KEYS)}")
    unknown = set(config) - CONFIG_KEYS - OPTIONAL_CONFIG_KEYS
    if unknown:
        raise CaptureError(f"config has unknown keys {sorted(unknown)}")
    if config["schema_version"] != SCHEMA_VERSION:
        raise CaptureError(f"unsupported config schema {config['schema_version']!r}")
    if not isinstance(config["thresholds"], dict) or THRESHOLD_KEYS - set(
        config["thresholds"]
    ):
        raise CaptureError(f"config thresholds must contain {sorted(THRESHOLD_KEYS)}")
    unknown = set(config["thresholds"]) - THRESHOLD_KEYS
    if unknown:
        raise CaptureError(f"config thresholds has unknown keys {sorted(unknown)}")
    if config["depth_stream"] not in ("depth_raw", "depth_smoothed"):
        raise CaptureError("config depth_stream must be depth_raw or depth_smoothed")
    for key in (
        "pixel_stride",
        "pair_start_step",
        "level_frame_step",
        "min_level_points",
    ):
        if type(config[key]) is not int or config[key] <= 0:
            raise CaptureError(f"config {key} must be a positive integer")
    if (
        type(config["min_confidence"]) is not int
        or not 0 <= config["min_confidence"] <= 2
    ):
        raise CaptureError("config min_confidence must be an ARConfidenceLevel 0-2")
    for key in ("level_bin_m", "level_search_m", "plane_band_m"):
        _require_positive(config[key], key)
    thresholds = config["thresholds"]
    if type(thresholds["min_pairs"]) is not int or thresholds["min_pairs"] < 1:
        raise CaptureError("config thresholds.min_pairs must be an integer >= 1")
    for key in THRESHOLD_KEYS - {"min_pairs"}:
        _require_positive(thresholds[key], f"thresholds.{key}")
        if key in FRACTION_THRESHOLDS and thresholds[key] > 1:
            raise CaptureError(f"config thresholds.{key} must be <= 1")
    if not config["pair_gaps"] or any(
        type(g) is not int or g <= 0 for g in config["pair_gaps"]
    ):
        raise CaptureError("config pair_gaps must be positive integers")
    return config


def _pair_stats(
    frames: list[Frame], pair: tuple[int, int], sign: tuple[float, float], config: dict
) -> dict:
    i, j = pair
    min_conf = config["min_confidence"]
    tolerance = config["thresholds"]["within_tolerance_m"]
    points = frames[j].backproject(sign, config["pixel_stride"], min_conf)
    residuals = []
    for point in points:
        residual = frames[i].depth_residual(point, sign, min_conf)
        if residual is not None:
            residuals.append(residual)
    return {
        "pair": [i, j],
        "overlap": len(residuals) / len(points) if points else 0.0,
        "median_m": median(residuals) if residuals else None,
        "within_fraction": (
            sum(r <= tolerance for r in residuals) / len(residuals)
            if residuals
            else None
        ),
    }


def reprojection(frames: list[Frame], config: dict) -> dict:
    """Pairs are chosen once from the documented convention, then reused."""
    min_overlap = config["thresholds"]["min_pair_overlap"]
    candidates = [
        (i, i + gap)
        for gap in config["pair_gaps"]
        for i in range(0, len(frames) - gap, config["pair_start_step"])
    ]
    arkit_pairs = [
        stats
        for stats in (
            _pair_stats(frames, pair, CONVENTIONS["arkit"], config)
            for pair in candidates
        )
        if stats["median_m"] is not None and stats["overlap"] >= min_overlap
    ]
    valid = [tuple(p["pair"]) for p in arkit_pairs]
    result: dict[str, object] = {"candidate_pairs": len(candidates)}
    for name, sign in CONVENTIONS.items():
        per_pair = (
            arkit_pairs
            if name == "arkit"
            else [_pair_stats(frames, pair, sign, config) for pair in valid]
        )
        medians = [p["median_m"] for p in per_pair if p["median_m"] is not None]
        within = [
            p["within_fraction"] for p in per_pair if p["within_fraction"] is not None
        ]
        result[name] = {
            "pairs": len(medians),
            "median_of_pair_medians_m": median(medians) if medians else None,
            "median_within_fraction": median(within) if within else None,
        }
    result["arkit"]["per_pair"] = arkit_pairs
    return result


def levels(frames: list[Frame], cameras_y: list[float], config: dict) -> dict:
    stride, min_conf = config["pixel_stride"], config["min_confidence"]
    sampled = list(range(0, len(frames), config["level_frame_step"]))
    per_frame = [
        frames[i].backproject(CONVENTIONS["arkit"], stride, min_conf) for i in sampled
    ]
    all_points = [p for points in per_frame for p in points]
    if not all_points:
        return {"available": False, "reason": "no valid depth points"}
    level = histogram_mode([p[1] for p in all_points], config["level_bin_m"])
    band = [p for p in all_points if abs(p[1] - level) <= config["plane_band_m"]]
    frame_levels = []
    for points in per_frame:
        near = [p[1] for p in points if abs(p[1] - level) <= config["level_search_m"]]
        if len(near) >= config["min_level_points"]:
            frame_levels.append(histogram_mode(near, config["level_bin_m"]))
    plane = fit_horizontal_plane(band)
    return {
        "available": True,
        "level_y_m": level,
        "camera_y_min_m": min(cameras_y),
        "camera_y_max_m": max(cameras_y),
        "below_all_cameras": level < min(cameras_y),
        "plane_fraction": len(band) / len(all_points),
        "frames_sampled": len(sampled),
        "frames_with_level": len(frame_levels),
        "level_spread_m": (
            percentile(frame_levels, 0.95) - percentile(frame_levels, 0.05)
            if len(frame_levels) >= 2
            else None
        ),
        "plane_points": len(band),
        "plane_tilt_deg": plane[0] if plane else None,
        "plane_rms_m": plane[1] if plane else None,
    }


def evaluate(reproj: dict, level: dict, thresholds: dict) -> tuple[str, list, list]:
    checks: list[dict] = []
    inconclusive: list[str] = []

    def check(name: str, value: float, limit: float, ok: bool) -> None:
        checks.append({"name": name, "value": value, "threshold": limit, "ok": ok})

    arkit = reproj["arkit"]
    if arkit["pairs"] < thresholds["min_pairs"]:
        inconclusive.append(
            f"only {arkit['pairs']} frame pairs with overlap >= "
            f"{thresholds['min_pair_overlap']} (need {thresholds['min_pairs']})"
        )
    else:
        med = arkit["median_of_pair_medians_m"]
        frac = arkit["median_within_fraction"]
        check(
            "reprojection_median_m",
            med,
            thresholds["reprojection_median_m_max"],
            med <= thresholds["reprojection_median_m_max"],
        )
        check(
            "reprojection_within_fraction",
            frac,
            thresholds["reprojection_within_fraction_min"],
            frac >= thresholds["reprojection_within_fraction_min"],
        )
        floor = max(med, thresholds["discrimination_floor_m"])
        for name in ("control_mirror_u", "control_flip_v"):
            control = reproj[name]["median_of_pair_medians_m"]
            if (
                control is None
                or control < thresholds["control_median_ratio_min"] * floor
            ):
                inconclusive.append(
                    f"{name} not discriminated (median {control} m, needs >= "
                    f"{thresholds['control_median_ratio_min']} x {floor:.4f} m); "
                    "capture lacks parallax or 3D structure"
                )
    if not level.get("available"):
        inconclusive.append(f"horizontal level unavailable: {level.get('reason')}")
    elif level["plane_fraction"] < thresholds["min_plane_fraction"]:
        inconclusive.append(
            f"no dominant horizontal plane (fraction {level['plane_fraction']:.3f})"
        )
    else:
        check(
            "level_below_all_cameras",
            level["level_y_m"],
            level["camera_y_min_m"],
            level["below_all_cameras"],
        )
        if level["level_spread_m"] is None:
            inconclusive.append("fewer than 2 frames observe the horizontal level")
        else:
            check(
                "level_spread_m",
                level["level_spread_m"],
                thresholds["level_spread_m_max"],
                level["level_spread_m"] <= thresholds["level_spread_m_max"],
            )
        if level["plane_tilt_deg"] is None:
            inconclusive.append("horizontal plane fit is degenerate")
        else:
            check(
                "plane_tilt_deg",
                level["plane_tilt_deg"],
                thresholds["plane_tilt_deg_max"],
                level["plane_tilt_deg"] <= thresholds["plane_tilt_deg_max"],
            )
            check(
                "plane_rms_m",
                level["plane_rms_m"],
                thresholds["plane_rms_m_max"],
                level["plane_rms_m"] <= thresholds["plane_rms_m_max"],
            )
    if any(not c["ok"] for c in checks):
        return "fail", checks, inconclusive
    if inconclusive:
        return "inconclusive", checks, inconclusive
    return "pass", checks, inconclusive


def _best_convention(reproj: dict) -> str | None:
    """Convention with the lowest median residual (diagnoses a wrong-convention fail)."""
    medians = {
        name: reproj[name]["median_of_pair_medians_m"]
        for name in CONVENTIONS
        if reproj[name]["median_of_pair_medians_m"] is not None
    }
    return min(medians, key=medians.get) if medians else None


def check_package(package: Path, config_path: Path) -> dict:
    config = load_config(config_path)
    verification = verify_package(package)
    records = load_frames(package)
    tracked = [r for r in records if r["tracking"]["state"] == "normal"]
    if not tracked:
        raise CaptureError("no frames with normal tracking")
    frames = [Frame(package, r, config["depth_stream"]) for r in tracked]
    cameras_y = [r["camera_transform"][1][3] for r in tracked]
    reproj = reprojection(frames, config)
    level = levels(frames, cameras_y, config)
    outcome, checks, reasons = evaluate(reproj, level, config["thresholds"])
    return {
        "status": outcome,
        "schema_version": SCHEMA_VERSION,
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "package_digest_sha256": verification["package_digest_sha256"],
        "session_id": verification["session_id"],
        "frames_total": len(records),
        "frames_used": len(frames),
        "pair_indices": "positions among frames with normal tracking",
        "depth_stream": config["depth_stream"],
        "checks": checks,
        "inconclusive_reasons": reasons,
        "reprojection": reproj,
        "horizontal_level": level,
        "best_fitting_convention": _best_convention(reproj),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path, help="path to <session>.rrcapture")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, help="also write the JSON report here")
    args = parser.parse_args(argv)
    try:
        if args.output is not None and args.output.resolve().is_relative_to(
            args.package.resolve()
        ):
            raise CaptureError("--output must not be inside the capture package")
        report = check_package(args.package, args.config)
        text = json.dumps(report, indent=2, sort_keys=True)
        if args.output is not None:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text + "\n", encoding="utf-8")
    except (CaptureError, OSError) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}))
        return EXIT_CODES["error"]
    except Exception as exc:  # noqa: BLE001 - a crash must never look like "fail"
        print(json.dumps({"status": "error", "error": f"{type(exc).__name__}: {exc}"}))
        return EXIT_CODES["error"]
    print(text)
    return EXIT_CODES[report["status"]]


if __name__ == "__main__":
    raise SystemExit(main())
