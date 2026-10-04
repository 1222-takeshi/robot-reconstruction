#!/usr/bin/env python3
"""Visibility-aware coordinate-consistency check (rrcapture-consistency-v2).

v1 (scripts/rrcapture_consistency.py) treats every residual beyond the
tolerance as inconsistent, so legitimate occlusion in 360-degree object scans
counts against the capture. v2 classifies each reprojection of a source-frame
point into a target frame with r = z_obs - z_pred and one fixed tolerance T:

  CONSISTENT     |r| <= T   target depth agrees with the predicted surface
  OCCLUDED       r < -T     target sees a nearer surface; source may be hidden
  CONTRADICTION  r > +T     target sees farther: the predicted point occupies
                            space the target observed as empty
  INVALID        behind camera, outside image, or missing/invalid or
                 low-confidence target depth

Every frame pair is evaluated in both directions (source j -> target i and
i -> j): genuine occlusion is asymmetric (the hidden surface is visible from
the other side), whereas a one-sided pose/scale bias that hides errors as
OCCLUDED in one direction produces CONTRADICTION in the reverse direction.
Acceptance pools visible comparisons (consistent + contradiction) over pairs
with sufficient visible support, requires that occlusion does not dominate
the valid comparisons, and keeps the v1 safeguards (wrong-convention
controls, horizontal level, plane).
Thresholds are precommitted in configs/rrcapture-consistency-v2.json.
v1 semantics and outputs are unchanged. Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path

try:
    from scripts.rrcapture_consistency import (
        CONVENTIONS,
        EXIT_CODES,
        MIN_CAMERA_DEPTH_M,
        Frame,
        levels,
        median,
    )
    from scripts.verify_rrcapture import CaptureError, load_frames, verify_package
except ModuleNotFoundError as exc:  # Direct execution puts scripts/ on sys.path.
    if exc.name not in ("scripts", "scripts.rrcapture_consistency"):
        raise
    from rrcapture_consistency import (  # type: ignore[no-redef]
        CONVENTIONS,
        EXIT_CODES,
        MIN_CAMERA_DEPTH_M,
        Frame,
        levels,
        median,
    )
    from verify_rrcapture import (  # type: ignore[no-redef]
        CaptureError,
        load_frames,
        verify_package,
    )

SCHEMA_VERSION = "rrcapture-consistency-v2"
DEFAULT_CONFIG = (
    Path(__file__).resolve().parents[1] / "configs" / "rrcapture-consistency-v2.json"
)
CLASSES = ("consistent", "occluded", "contradiction")
INVALID_REASONS = (
    "behind_camera",
    "outside_image",
    "invalid_target_depth",
    "low_target_confidence",
)
SOURCE_FILTERS = ("low_confidence", "invalid_depth")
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
    "visibility",
    "thresholds",
}
OPTIONAL_CONFIG_KEYS = {"description", "rationale"}
VISIBILITY_KEYS = {"tolerance_m"}
THRESHOLD_KEYS = {
    "min_pairs",
    "min_pair_valid_fraction",
    "min_pair_visible_count",
    "min_visible_count",
    "max_occluded_fraction",
    "visible_consistency_fraction_min",
    "visible_contradiction_fraction_max",
    "control_median_ratio_min",
    "discrimination_floor_m",
    "level_spread_m_max",
    "plane_tilt_deg_max",
    "plane_rms_m_max",
    "min_plane_fraction",
}
INTEGER_THRESHOLDS = {"min_pairs", "min_pair_visible_count", "min_visible_count"}
PERTURBATIONS = ("none", "transpose_pose", "translate_alternate_5cm")
FRACTION_THRESHOLDS = {
    "min_pair_valid_fraction",
    "max_occluded_fraction",
    "visible_consistency_fraction_min",
    "visible_contradiction_fraction_max",
    "min_plane_fraction",
}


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
    if (
        not isinstance(config["pair_gaps"], list)
        or not config["pair_gaps"]
        or any(type(g) is not int or g <= 0 for g in config["pair_gaps"])
        or len(set(config["pair_gaps"])) != len(config["pair_gaps"])
    ):
        raise CaptureError("config pair_gaps must be unique positive integers")
    for key in ("level_bin_m", "level_search_m", "plane_band_m"):
        _require_positive(config[key], key)
    visibility = config["visibility"]
    if not isinstance(visibility, dict) or set(visibility) != VISIBILITY_KEYS:
        raise CaptureError(
            f"config visibility must be exactly {sorted(VISIBILITY_KEYS)}"
        )
    _require_positive(visibility["tolerance_m"], "visibility.tolerance_m")
    thresholds = config["thresholds"]
    if not isinstance(thresholds, dict) or set(thresholds) != THRESHOLD_KEYS:
        raise CaptureError(
            f"config thresholds must be exactly {sorted(THRESHOLD_KEYS)}"
        )
    for key in sorted(THRESHOLD_KEYS):
        value = thresholds[key]
        if key in INTEGER_THRESHOLDS:
            if type(value) is not int or value < 1:
                raise CaptureError(f"config thresholds.{key} must be an integer >= 1")
            continue
        _require_positive(value, f"thresholds.{key}")
        if key in FRACTION_THRESHOLDS and value > 1:
            raise CaptureError(f"config thresholds.{key} must be <= 1")
    return config


def source_samples(
    frame: Frame, sign: tuple[float, float], config: dict
) -> tuple[list[tuple[float, float, float]], dict]:
    """World points from a strided pixel grid plus source filtering statistics."""
    stride, min_conf = config["pixel_stride"], config["min_confidence"]
    su, sv = sign
    r, t = frame.rotation, frame.translation
    stats = {"grid": 0, **{name: 0 for name in SOURCE_FILTERS}}
    points = []
    for row in range(0, frame.height, stride):
        for col in range(0, frame.width, stride):
            stats["grid"] += 1
            offset = row * frame.width + col
            d = frame.depth[offset]
            if frame.confidence[offset] < min_conf:
                stats["low_confidence"] += 1
                continue
            if not (math.isfinite(d) and d > 0):
                stats["invalid_depth"] += 1
                continue
            x = su * (col + 0.5 - frame.cx) / frame.fx * d
            y = sv * (row + 0.5 - frame.cy) / frame.fy * d
            cam = (x, -y, -d)
            points.append(
                tuple(
                    r[k][0] * cam[0] + r[k][1] * cam[1] + r[k][2] * cam[2] + t[k]
                    for k in range(3)
                )
            )
    return points, stats


def classify(
    frame: Frame,
    point: tuple[float, float, float],
    sign: tuple[float, float],
    config: dict,
) -> tuple[str, float | None]:
    """Return (class or invalid reason, signed residual r = z_obs - z_pred)."""
    tolerance = config["visibility"]["tolerance_m"]
    r, t = frame.rotation, frame.translation
    rel = [point[k] - t[k] for k in range(3)]
    # Explicit expansion (not sum()) keeps results bit-stable across Python
    # versions (3.12 changed float sum() to compensated summation).
    ax = r[0][0] * rel[0] + r[1][0] * rel[1] + r[2][0] * rel[2]
    ay = r[0][1] * rel[0] + r[1][1] * rel[1] + r[2][1] * rel[2]
    az = r[0][2] * rel[0] + r[1][2] * rel[1] + r[2][2] * rel[2]
    z_pred = -az
    if z_pred <= MIN_CAMERA_DEPTH_M:
        return "behind_camera", None
    su, sv = sign
    u = frame.fx * (su * ax) / z_pred + frame.cx
    v = frame.fy * (sv * -ay) / z_pred + frame.cy
    col, row = math.floor(u), math.floor(v)
    if not (0 <= col < frame.width and 0 <= row < frame.height):
        return "outside_image", None
    offset = row * frame.width + col
    z_obs = frame.depth[offset]
    if not (math.isfinite(z_obs) and z_obs > 0):
        return "invalid_target_depth", None
    if frame.confidence[offset] < config["min_confidence"]:
        return "low_target_confidence", None
    residual = z_obs - z_pred
    if residual > tolerance:
        return "contradiction", residual
    if residual < -tolerance:
        return "occluded", residual
    return "consistent", residual


def _empty_counts() -> dict:
    return {
        "attempted": 0,
        **{name: 0 for name in CLASSES},
        "invalid": {name: 0 for name in INVALID_REASONS},
    }


def _fractions(counts: dict) -> dict:
    valid = sum(counts[name] for name in CLASSES)
    visible = counts["consistent"] + counts["contradiction"]

    def ratio(a: int, b: int) -> float | None:
        return a / b if b else None

    return {
        "valid": valid,
        "invalid_total": sum(counts["invalid"].values()),
        "visible_count": visible,
        "consistent_fraction_all_valid": ratio(counts["consistent"], valid),
        "occluded_fraction_all_valid": ratio(counts["occluded"], valid),
        "contradiction_fraction_all_valid": ratio(counts["contradiction"], valid),
        "visible_consistency_fraction": ratio(counts["consistent"], visible),
        "visible_contradiction_fraction": ratio(counts["contradiction"], visible),
        "valid_fraction_of_attempted": ratio(valid, counts["attempted"]),
    }


def _pair_geometry(frames: list[Frame], i: int, j: int) -> dict:
    fi = [-frames[i].rotation[k][2] for k in range(3)]
    fj = [-frames[j].rotation[k][2] for k in range(3)]
    dot = max(-1.0, min(1.0, fi[0] * fj[0] + fi[1] * fj[1] + fi[2] * fj[2]))
    return {
        "baseline_m": math.dist(frames[i].translation, frames[j].translation),
        "view_angle_deg": math.degrees(math.acos(dot)),
    }


def evaluate_pair(
    frames: list[Frame],
    pair: tuple[int, int],
    sign: tuple[float, float],
    config: dict,
    source_cache: dict,
) -> dict:
    i, j = pair  # target i, source j
    key = (j, sign)
    if key not in source_cache:
        source_cache[key] = source_samples(frames[j], sign, config)
    points, _ = source_cache[key]
    counts = _empty_counts()
    abs_residuals = []
    for point in points:
        label, residual = classify(frames[i], point, sign, config)
        counts["attempted"] += 1
        if residual is None:
            counts["invalid"][label] += 1
        else:
            counts[label] += 1
            abs_residuals.append(abs(residual))
    return {
        "pair": [i, j],
        "gap": abs(j - i),
        "counts": counts,
        "median_abs_residual_m": median(abs_residuals) if abs_residuals else None,
        **_fractions(counts),
        **_pair_geometry(frames, i, j),
    }


def _pool(per_pair: list[dict]) -> dict:
    counts = _empty_counts()
    for pair in per_pair:
        counts["attempted"] += pair["counts"]["attempted"]
        for name in CLASSES:
            counts[name] += pair["counts"][name]
        for name in INVALID_REASONS:
            counts["invalid"][name] += pair["counts"]["invalid"][name]
    return counts


def _summary(values: list[float]) -> dict:
    ordered = sorted(values)
    return {"min": ordered[0], "median": median(ordered), "max": ordered[-1]}


def reprojection(frames: list[Frame], config: dict) -> dict:
    """Directed pairs (target, source) in both directions; eligibility is
    decided once from the documented convention and reused for the controls.
    Pooled fractions use only pairs with sufficient visible support."""
    thresholds = config["thresholds"]
    candidates = []
    for gap in config["pair_gaps"]:
        for i in range(0, len(frames) - gap, config["pair_start_step"]):
            candidates += [(i, i + gap), (i + gap, i)]
    cache: dict = {}
    arkit_all = [
        evaluate_pair(frames, pair, CONVENTIONS["arkit"], config, cache)
        for pair in candidates
    ]
    eligible = [
        p
        for p in arkit_all
        if p["valid"] > 0
        and p["valid_fraction_of_attempted"] >= thresholds["min_pair_valid_fraction"]
    ]
    pairs = [tuple(p["pair"]) for p in eligible]
    result: dict = {
        "candidate_pairs": len(candidates),
        "eligible_pairs": len(pairs),
        "directions": "both (target, source) orders per frame pair",
    }
    minimum = thresholds["min_pair_visible_count"]
    for name, sign in CONVENTIONS.items():
        per_pair = (
            eligible
            if name == "arkit"
            else [evaluate_pair(frames, pair, sign, config, cache) for pair in pairs]
        )
        supported = [p for p in per_pair if p["visible_count"] >= minimum]
        counts = _pool(supported)
        medians = [
            p["median_abs_residual_m"]
            for p in per_pair
            if p["median_abs_residual_m"] is not None
        ]
        result[name] = {
            "pairs": len(per_pair),
            "supported_pairs": len(supported),
            "dropped_unsupported_pairs": len(per_pair) - len(supported),
            "counts": counts,
            "counts_all_eligible": _pool(per_pair),
            **_fractions(counts),
            "median_of_pair_median_abs_residual_m": median(medians)
            if medians
            else None,
        }
    arkit = result["arkit"]
    arkit["per_pair"] = eligible
    arkit["gap_distribution"] = {
        str(gap): sum(p["gap"] == gap for p in eligible) for gap in config["pair_gaps"]
    }
    if eligible:
        arkit["baseline_m"] = _summary([p["baseline_m"] for p in eligible])
        arkit["view_angle_deg"] = _summary([p["view_angle_deg"] for p in eligible])
    sources = sorted({j for _, j in pairs})
    stats = {"grid": 0, **{name: 0 for name in SOURCE_FILTERS}}
    for j in sources:
        for name, value in cache[(j, CONVENTIONS["arkit"])][1].items():
            stats[name] += value
    stats["source_frames"] = len(sources)
    result["source_filtering_arkit"] = stats
    result["loop_closure_diagnostic"] = loop_closure(frames, config, cache)
    return result


def loop_closure(frames: list[Frame], config: dict, cache: dict) -> dict:
    """Report-only (never gates): first frames vs last frames, both directions.

    Depth reprojection is weakly sensitive to lateral drift (see docs), so the
    start/end comparison of a closed loop is reported for human review.
    """
    n = len(frames)
    count = min(5, n // 4)
    pairs = []
    for i in range(count):
        a, b = i, n - 1 - i
        if b - a > max(config["pair_gaps"]):
            pairs += [(a, b), (b, a)]
    per_pair = [
        evaluate_pair(frames, pair, CONVENTIONS["arkit"], config, cache)
        for pair in pairs
    ]
    counts = _pool(per_pair)
    return {
        "gates_result": False,
        "pairs": [p["pair"] for p in per_pair],
        "counts": counts,
        **_fractions(counts),
    }


def evaluate(reproj: dict, level: dict, thresholds: dict) -> tuple[str, list, list]:
    checks: list[dict] = []
    inconclusive: list[str] = []

    def check(name: str, value, limit, ok: bool) -> None:
        checks.append({"name": name, "value": value, "threshold": limit, "ok": ok})

    arkit = reproj["arkit"]
    supported = arkit["supported_pairs"]
    visible = arkit["visible_count"]
    if supported < thresholds["min_pairs"] or visible < thresholds["min_visible_count"]:
        inconclusive.append(
            f"insufficient visible evidence: {supported} supported pairs (need "
            f"{thresholds['min_pairs']} with >= {thresholds['min_pair_visible_count']}"
            f" visible), {visible} visible comparisons (need "
            f"{thresholds['min_visible_count']})"
        )
    else:
        # Occlusion dominance only prevents PASS: strong contradiction evidence
        # among the visible comparisons still FAILs.
        if arkit["occluded_fraction_all_valid"] > thresholds["max_occluded_fraction"]:
            inconclusive.append(
                f"occlusion dominates: occluded fraction "
                f"{arkit['occluded_fraction_all_valid']:.3f} > "
                f"{thresholds['max_occluded_fraction']} of valid comparisons, so "
                "the visible minority cannot vouch for the capture"
            )
        consistency = arkit["visible_consistency_fraction"]
        contradiction = arkit["visible_contradiction_fraction"]
        check(
            "visible_consistency_fraction",
            consistency,
            thresholds["visible_consistency_fraction_min"],
            consistency >= thresholds["visible_consistency_fraction_min"],
        )
        check(
            "visible_contradiction_fraction",
            contradiction,
            thresholds["visible_contradiction_fraction_max"],
            contradiction <= thresholds["visible_contradiction_fraction_max"],
        )
        arkit_median = arkit["median_of_pair_median_abs_residual_m"]
        controls = {
            name: reproj[name]["median_of_pair_median_abs_residual_m"]
            for name in ("control_mirror_u", "control_flip_v")
        }
        known = [v for v in controls.values() if v is not None]
        best_control = min(known) if known else None
        check(
            "arkit_best_fitting_convention",
            arkit_median,
            best_control,
            best_control is None or arkit_median <= best_control,
        )
        floor = max(arkit_median, thresholds["discrimination_floor_m"])
        for name, control in controls.items():
            ratio = thresholds["control_median_ratio_min"]
            if control is None or control < ratio * floor:
                inconclusive.append(
                    f"{name} not discriminated (median {control} m, needs >= "
                    f"{ratio} x {floor:.4f} m); capture lacks parallax or 3D structure"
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


def apply_perturbation(frames: list[Frame], perturbation: str) -> None:
    """In-memory negative controls for validation runs; files are not touched."""
    if perturbation == "transpose_pose":
        for frame in frames:
            frame.rotation = [list(col) for col in zip(*frame.rotation)]
    elif perturbation == "translate_alternate_5cm":
        for index, frame in enumerate(frames):
            if index % 2:
                forward = [-frame.rotation[k][2] for k in range(3)]
                frame.translation = [
                    frame.translation[k] + 0.05 * forward[k] for k in range(3)
                ]
    elif perturbation != "none":
        raise CaptureError(f"unknown perturbation {perturbation!r}")


def check_package(package: Path, config_path: Path, perturbation: str = "none") -> dict:
    config = load_config(config_path)
    verification = verify_package(package)
    records = load_frames(package)
    tracked = [r for r in records if r["tracking"]["state"] == "normal"]
    if not tracked:
        raise CaptureError("no frames with normal tracking")
    frames = [Frame(package, r, config["depth_stream"]) for r in tracked]
    apply_perturbation(frames, perturbation)
    cameras_y = [frame.translation[1] for frame in frames]
    reproj = reprojection(frames, config)
    # Level/plane safeguards reuse the v1 implementation unchanged.
    level = levels(frames, cameras_y, config)
    outcome, checks, reasons = evaluate(reproj, level, config["thresholds"])
    return {
        "status": outcome,
        "schema_version": SCHEMA_VERSION,
        "perturbation": perturbation,
        "negative_control": perturbation != "none",
        "config_sha256": hashlib.sha256(config_path.read_bytes()).hexdigest(),
        "package_digest_sha256": verification["package_digest_sha256"],
        "session_id": verification["session_id"],
        "frames_total": len(records),
        "frames_used": len(frames),
        "pair_indices": "positions among frames with normal tracking",
        "depth_stream": config["depth_stream"],
        "visibility": config["visibility"],
        "checks": checks,
        "inconclusive_reasons": reasons,
        "reprojection": reproj,
        "horizontal_level": level,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path, help="path to <session>.rrcapture")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, help="also write the JSON report here")
    parser.add_argument(
        "--perturb",
        choices=PERTURBATIONS,
        default="none",
        help="in-memory negative control (expected not to pass); data untouched",
    )
    args = parser.parse_args(argv)
    try:
        if args.output is not None and args.output.resolve().is_relative_to(
            args.package.resolve()
        ):
            raise CaptureError("--output must not be inside the capture package")
        report = check_package(args.package, args.config, args.perturb)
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
