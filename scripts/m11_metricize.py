#!/usr/bin/env python3
"""M11-01: metricize the frozen M10-07 COLMAP reconstruction with ARKit cameras.

One positive-scale Sim(3) per capture is estimated from the camera centres of a
precommitted FIT subset only (deterministic Umeyama).  HELD-OUT cameras are used
solely for validation.  The geometry is transformed only after the held-out
trajectory criteria pass, with no ICP, no sensor-geometry fitting and no
post-fit selection.  ARKit depth / L0 / L1 are validation evidence only.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m10_evaluate as evaluator
from scripts import m10_mapanything as m06

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m11-01-metricize-colmap-v1.json"
PROTOCOL_SHA256 = "2131c9c4bdfc13b3fbb55ffc626ac15513e0186ea77f65eeffdaa06341ea2f96"
CAPTURES = {"A": "capture-a", "B": "capture-b"}
DEPTH_WH = (256, 192)
RGB_WH = (1920, 1440)
RGB_KEY = "{:06d}.jpg"


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M11-01 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, digest in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != digest:
            raise ValueError(f"frozen contract hash mismatch: {name}")
    return config


# --- inputs ------------------------------------------------------------------


def load_colmap_inputs(label: str, config: dict, datasets: Path) -> dict:
    """Verify the immutable M10-07 artifacts and the COLMAP<->ARKit frame mapping."""
    pinned = config["inputs"]["captures"][label]
    root = ROOT / config["inputs"]["m10_07_canonical_root"]
    base, rerun = root / f"{label}-primary", root / f"{label}-rerun"
    candidate = common.load_json(base / "candidate.json")
    if candidate["scale_class"] != "ARBITRARY_SCALE" or (
        candidate["coordinate_frame"] != "CANDIDATE_LOCAL"
    ):
        raise ValueError("M10-07 candidate is not ARBITRARY_SCALE / CANDIDATE_LOCAL")
    for name, relative in (
        ("candidate", "candidate.json"),
        ("poses", "poses.jsonl"),
        ("dense", "fused.ply"),
        ("sparse", "sparse_points.ply"),
        ("input", "input.json"),
    ):
        if common.sha256_file(base / relative) != pinned[name]:
            raise ValueError(f"M10-07 {name} hash differs from the pin")
        if name in ("poses", "dense", "sparse") and (
            common.sha256_file(rerun / relative) != pinned[name]
        ):
            raise ValueError(f"M10-07 rerun {name} differs from the primary")
    ids = sorted(candidate["registered_frame_indices"])
    poses = evaluator.read_poses(base / "poses.jsonl")
    if sorted(poses) != ids:
        raise ValueError("COLMAP poses differ from the registered frames")
    tier = candidate["input"]["frame_indices"]
    if not set(ids) <= set(tier) or len(tier) != pinned["tier_frames"]:
        raise ValueError("registered frames are not a subset of the frozen tier")
    if len(ids) != pinned["registered_frames"]:
        raise ValueError("registered frame count differs from the pin")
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
    rgb_hashes = common.load_json(base / "input.json")["rgb_sha256"]
    mapping = []
    for index in ids:
        record = records.get(index)
        if record is None or int(record["sample_index"]) != index:
            raise ValueError(f"ARKit record missing or mismatched: frame {index}")
        rgb_key = f"rgb/{index:06d}.jpg"
        if rgb_hashes[RGB_KEY.format(index)] != manifest["files"][rgb_key]["sha256"]:
            raise ValueError(
                f"COLMAP RGB differs from the ARKit capture: frame {index}"
            )
        mapping.append(
            {
                "frame_index": index,
                "rgb_sha256": manifest["files"][rgb_key]["sha256"],
                "arkit_record_sha256": common.sha256_bytes(
                    json.dumps(record, sort_keys=True).encode("utf-8")
                ),
                "colmap_pose_sha256": common.sha256_bytes(
                    np.ascontiguousarray(poses[index]).tobytes()
                ),
            }
        )
    return {
        "base": base,
        "candidate": candidate,
        "ids": ids,
        "colmap": poses,
        "arkit": {i: common.as_matrix(records[i]["camera_transform"]) for i in ids},
        "arkit_k": {i: np.asarray(records[i]["camera_intrinsics"], float) for i in ids},
        "roi": frozen["roi"],
        "key": key,
        "mapping": mapping,
        "datasets": datasets,
        "manifest": manifest,
    }


# --- split / fit / validation -------------------------------------------------


def split_frames(ids: list[int], rule: dict) -> tuple[list[int], list[int]]:
    """Deterministic periodic split over the time-ordered registered frames."""
    ordered = sorted(ids)
    held = [
        frame
        for position, frame in enumerate(ordered)
        if position % rule["period"] == rule["held_out_offset"]
    ]
    fit = [frame for frame in ordered if frame not in set(held)]
    if not held or not fit:
        raise ValueError("empty FIT or HELD-OUT set")
    if ordered[0] in held or ordered[-1] in held:
        raise ValueError("endpoint frames must not be held out")
    return fit, held


def azimuth_sectors(
    centres: np.ndarray, axis_xz: list[float], sector_deg: float
) -> int:
    azimuth = np.degrees(
        np.arctan2(centres[:, 2] - axis_xz[1], centres[:, 0] - axis_xz[0])
    )
    return len(set(np.floor((azimuth % 360) / sector_deg).astype(int)))


def fit_sim3(source: np.ndarray, target: np.ndarray) -> dict:
    """Deterministic Umeyama on the given (FIT) centres only."""
    scale, rotation, translation, rms = common.similarity_fit(
        source, target, with_scale=True
    )
    if not scale > 0 or not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-9):
        raise ValueError("Sim(3) must have positive scale and a proper rotation")
    if not np.allclose(rotation @ rotation.T, np.eye(3), atol=1e-9):
        raise ValueError("Sim(3) rotation is not orthonormal")
    return {
        "scale": scale,
        "rotation": rotation,
        "translation": translation,
        "fit_rms_m": rms,
    }


def fit_from_frames(inputs: dict, frames: list[int]) -> dict:
    """The only place a transform is estimated: camera centres of `frames`."""
    return fit_sim3(
        np.array([inputs["colmap"][i][:3, 3] for i in frames]),
        np.array([inputs["arkit"][i][:3, 3] for i in frames]),
    )


def apply_points(points: np.ndarray, transform: dict) -> np.ndarray:
    return (
        transform["scale"] * (points @ transform["rotation"].T)
        + transform["translation"]
    )


def apply_c2w(pose: np.ndarray, transform: dict) -> np.ndarray:
    out = np.eye(4)
    out[:3, :3] = transform["rotation"] @ pose[:3, :3]
    out[:3, 3] = apply_points(pose[None, :3, 3], transform)[0]
    return out


def rotation_angle_deg(a: np.ndarray, b: np.ndarray) -> float:
    cos = (np.trace(a.T @ b) - 1.0) / 2.0
    return float(np.degrees(np.arccos(np.clip(cos, -1.0, 1.0))))


def _summary(values: np.ndarray) -> dict:
    return {
        "median": float(np.median(values)),
        "p90": float(np.percentile(values, 90)),
        "max": float(values.max()),
        "count": len(values),
    }


def camera_residuals(
    inputs: dict, transform: dict, frames: list[int], config: dict
) -> dict:
    colmap = np.array([inputs["colmap"][i][:3, 3] for i in frames])
    arkit = np.array([inputs["arkit"][i][:3, 3] for i in frames])
    moved = apply_points(colmap, transform)
    translation = np.linalg.norm(moved - arkit, axis=1)
    orientation = np.array(
        [
            rotation_angle_deg(
                inputs["arkit"][i][:3, :3],
                transform["rotation"] @ inputs["colmap"][i][:3, :3],
            )
            for i in frames
        ]
    )
    pairs = []
    minimum = config["criteria"]["shape"]["min_pair_separation_m"]
    for a in range(len(frames)):
        for b in range(a + 1, len(frames)):
            reference = np.linalg.norm(arkit[a] - arkit[b])
            if reference >= minimum:
                pairs.append(
                    abs(np.linalg.norm(moved[a] - moved[b]) - reference) / reference
                )
    pairs = np.array(pairs)
    return {
        "translation_m": _summary(translation),
        "orientation_deg": _summary(orientation),
        "pairwise_distance_relative_error": _summary(pairs) if len(pairs) else None,
        "per_camera_translation_m": {
            str(i): float(v) for i, v in zip(frames, translation)
        },
    }


def fold_stability(inputs: dict, config: dict, canonical_scale: float) -> list[dict]:
    """Every periodic offset as the held-out fold (stability diagnostic, no selection)."""
    rule = config["split"]
    ordered = sorted(inputs["ids"])
    out = []
    for offset in range(rule["period"]):
        held = [f for p, f in enumerate(ordered) if p % rule["period"] == offset]
        fit = [f for f in ordered if f not in set(held)]
        transform = fit_from_frames(inputs, fit)
        residual = camera_residuals(inputs, transform, held, config)
        out.append(
            {
                "held_out_offset": offset,
                "scale": transform["scale"],
                "scale_relative_deviation": abs(transform["scale"] - canonical_scale)
                / canonical_scale,
                "held_out_translation_m": residual["translation_m"],
                "held_out_orientation_deg": residual["orientation_deg"],
            }
        )
    return out


def block_diagnostic(inputs: dict, config: dict) -> list[dict]:
    """Leave-one-contiguous-block-out extrapolation stress test (diagnostic only)."""
    ordered = sorted(inputs["ids"])
    blocks = np.array_split(np.arange(len(ordered)), config["diagnostics"]["blocks"])
    out = []
    for block in blocks:
        held = [ordered[k] for k in block]
        fit = [f for f in ordered if f not in set(held)]
        transform = fit_from_frames(inputs, fit)
        residual = camera_residuals(inputs, transform, held, config)
        out.append(
            {
                "held_out_frames": [held[0], held[-1]],
                "scale": transform["scale"],
                "held_out_translation_m": residual["translation_m"],
                "held_out_orientation_deg": residual["orientation_deg"],
            }
        )
    return out


def trajectory_criteria(metrics: dict, config: dict) -> dict:
    c = config["criteria"]
    held = metrics["held_out"]
    results = {
        "held_out_translation_median": held["translation_m"]["median"]
        <= c["translation_m"]["median_max"],
        "held_out_translation_p90": held["translation_m"]["p90"]
        <= c["translation_m"]["p90_max"],
        "held_out_translation_max": held["translation_m"]["max"]
        <= c["translation_m"]["max_max"],
        "held_out_orientation_median": held["orientation_deg"]["median"]
        <= c["orientation_deg"]["median_max"],
        "held_out_orientation_p90": held["orientation_deg"]["p90"]
        <= c["orientation_deg"]["p90_max"],
        "shape_median": held["pairwise_distance_relative_error"]["median"]
        <= c["shape"]["median_max"],
        "shape_p90": held["pairwise_distance_relative_error"]["p90"]
        <= c["shape"]["p90_max"],
        "held_out_azimuth_coverage": metrics["held_out_azimuth_sectors"]
        >= c["azimuth"]["held_out_sectors_min"],
        "fold_scale_stability": all(
            f["scale_relative_deviation"] <= c["folds"]["scale_relative_deviation_max"]
            for f in metrics["folds"]
        ),
        "fold_translation_median": all(
            f["held_out_translation_m"]["median"]
            <= c["folds"]["translation_median_max"]
            for f in metrics["folds"]
        ),
        "fold_translation_p90": all(
            f["held_out_translation_m"]["p90"] <= c["folds"]["translation_p90_max"]
            for f in metrics["folds"]
        ),
    }
    results["all"] = all(results.values())
    return results


# --- geometry -----------------------------------------------------------------


def write_pose_file(path: Path, poses: dict[int, np.ndarray]) -> None:
    path.write_text(
        "".join(
            json.dumps(
                {"frame_index": i, "camera_to_world": p.tolist()}, sort_keys=True
            )
            + "\n"
            for i, p in sorted(poses.items())
        ),
        encoding="utf-8",
    )


def depth_consistency(
    points_world: np.ndarray,
    arkit_c2w: np.ndarray,
    k_rgb: np.ndarray,
    depth: np.ndarray,
    roi: dict,
    minimum_z: float,
) -> dict:
    """Metricized COLMAP z-buffer vs raw ARKit depth in the M9 convention."""
    c2w = common.arkit_c2w_to_opencv_c2w(arkit_c2w)
    cam = (points_world - c2w[:3, 3]) @ c2w[:3, :3]
    z = cam[:, 2]
    sx, sy = DEPTH_WH[0] / RGB_WH[0], DEPTH_WH[1] / RGB_WH[1]
    fx, fy, cx, cy = (
        k_rgb[0, 0] * sx,
        k_rgb[1, 1] * sy,
        k_rgb[0, 2] * sx,
        k_rgb[1, 2] * sy,
    )
    keep = z > minimum_z
    u = fx * cam[keep, 0] / z[keep] + cx
    v = fy * cam[keep, 1] / z[keep] + cy
    col, row = np.floor(u).astype(int), np.floor(v).astype(int)
    inside = (col >= 0) & (col < DEPTH_WH[0]) & (row >= 0) & (row < DEPTH_WH[1])
    zbuffer = np.full((DEPTH_WH[1], DEPTH_WH[0]), np.inf)
    np.minimum.at(zbuffer, (row[inside], col[inside]), z[keep][inside])
    cells = np.isfinite(zbuffer)
    reference = common.backproject(depth, k_rgb, RGB_WH, arkit_c2w).reshape(
        DEPTH_WH[1], DEPTH_WH[0], 3
    )
    in_roi, _ = common.roi_masks(reference[cells], roi)
    difference = (zbuffer[cells] - depth[cells])[in_roi]
    return {
        "colmap_cells": int(cells.sum()),
        "compared_cells": int(in_roi.sum()),
        "differences": difference,
    }


def depth_validation(
    inputs: dict,
    dense_world: np.ndarray,
    frames: list[int],
    config: dict,
) -> dict:
    v = config["validation"]["depth"]
    inside, _ = common.roi_masks(dense_world, inputs["roi"])
    roi_points = dense_world[inside]
    chunks = []
    cells = compared = 0
    for frame in frames:
        raw = (
            np.fromfile(
                inputs["datasets"]
                / inputs["key"]
                / "depth"
                / "raw"
                / f"{frame:06d}.f32",
                dtype="<f4",
            )
            .reshape(DEPTH_WH[1], DEPTH_WH[0])
            .astype(np.float64)
        )
        result = depth_consistency(
            roi_points,
            inputs["arkit"][frame],
            inputs["arkit_k"][frame],
            raw,
            inputs["roi"],
            v["minimum_z_m"],
        )
        chunks.append(result["differences"])
        cells += result["colmap_cells"]
        compared += result["compared_cells"]
    if not chunks or compared == 0:
        raise ValueError("no cells available for depth validation")
    diff = np.concatenate(chunks)
    absolute = np.abs(diff)
    summary = {
        "cameras": len(frames),
        "colmap_cells": cells,
        "compared_cells": compared,
        "abs_difference_m": {
            "median": float(np.median(absolute)),
            "p90": float(np.percentile(absolute, 90)),
        },
        "signed_median_m": float(np.median(diff)),
        "fraction_within_m": {
            str(t): float((absolute <= t).mean()) for t in v["within_m"]
        },
    }
    summary["criteria"] = {
        "median_abs": summary["abs_difference_m"]["median"] <= v["median_abs_max_m"],
        "fraction_within": summary["fraction_within_m"][str(v["required_within_m"])]
        >= v["required_fraction"],
        "bias": abs(summary["signed_median_m"]) <= v["bias_max_m"],
    }
    summary["criteria"]["all"] = all(summary["criteria"].values())
    return summary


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


def placement_stability(
    inputs: dict, transform: dict, dense_colmap: np.ndarray, config: dict
) -> dict:
    """Validation only: FIT-only Sim(3) vs the M10-07 all-camera Umeyama placement."""
    everything = fit_from_frames(inputs, inputs["ids"])
    inside, _ = common.roi_masks(apply_points(dense_colmap, transform), inputs["roi"])
    points = dense_colmap[inside]
    displacement = np.linalg.norm(
        apply_points(points, transform) - apply_points(points, everything), axis=1
    )
    limit = config["validation"]["placement_stability"]["p99_max_m"]
    return {
        "roi_points": len(points),
        "p50_m": float(np.percentile(displacement, 50)),
        "p99_m": float(np.percentile(displacement, 99)),
        "max_m": float(displacement.max()),
        "all_camera_scale": everything["scale"],
        "scale_relative_difference": abs(everything["scale"] - transform["scale"])
        / transform["scale"],
        "passes": float(np.percentile(displacement, 99)) <= limit,
    }


def evaluation_requirements(new: dict, old: dict, config: dict) -> dict:
    """Frozen-evaluator numbers for the metricized candidate vs the M10-07 result."""
    req = config["validation"]["evaluator"]["require"]
    frame, band = new["evaluation_frame"], new["metrics"]["robot_band"]
    old_band = old["metrics"]["robot_band"]
    thickness = new["metrics"]["robot_band"]["raw_density"][
        "local_thickness_mm_p50_p90"
    ]
    old_thickness = old_band["raw_density"]["local_thickness_mm_p50_p90"]
    c = req["m10_07_consistency"]
    ratio = new["metrics"]["roi_points"] / old["metrics"]["roi_points"]
    thickness_ratio = thickness[1] / old_thickness[1]
    checks = {
        "gate2_pose_rms": frame["pose_alignment_rms_m"] <= 0.05,
        "gate2_scale_free": abs(frame["scale_free_fitted_scale"] - 1.0) <= 0.05,
        "gate2_largest_component": band["largest_component_fraction"] >= 0.5,
        "largest_component_consistent": abs(
            band["largest_component_fraction"] - old_band["largest_component_fraction"]
        )
        <= c["largest_component_abs_diff_max"],
        "sector_coverage_consistent": abs(
            band["sector_coverage_fraction"] - old_band["sector_coverage_fraction"]
        )
        <= c["sector_coverage_abs_diff_max"],
        "roi_points_ratio": c["roi_points_ratio_range"][0]
        <= ratio
        <= c["roi_points_ratio_range"][1],
        "thickness_p90_ratio": c["local_thickness_p90_ratio_range"][0]
        <= thickness_ratio
        <= c["local_thickness_p90_ratio_range"][1],
    }
    checks["all"] = all(checks.values())
    return {
        "checks": checks,
        "values": {
            "pose_rms_all_cameras_m": frame["pose_alignment_rms_m"],
            "scale_free_fitted_scale": frame["scale_free_fitted_scale"],
            "largest_component_fraction": [
                band["largest_component_fraction"],
                old_band["largest_component_fraction"],
            ],
            "sector_coverage_fraction": [
                band["sector_coverage_fraction"],
                old_band["sector_coverage_fraction"],
            ],
            "roi_points_ratio": ratio,
            "thickness_p90_ratio": thickness_ratio,
            "registered_over_input_views": [
                new["registered_views"],
                new["input_views"],
            ],
        },
    }


def capture_pass(result: dict, evaluation: dict, rerun_identical: bool) -> dict:
    m = result["metrics"]
    parts = {
        "trajectory": m["trajectory_criteria"]["all"],
        "depth": m.get("depth_validation", {}).get("criteria", {}).get("all", False),
        "evaluator": evaluation["checks"]["all"],
        "placement_stability": m.get("placement_stability", {}).get("passes", False),
        "rerun_byte_identical": rerun_identical,
    }
    return {"parts": parts, "pass": all(parts.values())}


def overall_outcome(passes: dict[str, bool], executed: bool = True) -> str:
    if not executed:
        return "D"
    count = sum(bool(v) for v in passes.values())
    return "A" if count == len(passes) else ("B" if count == 1 else "C")


def metricize(label: str, config: dict, datasets: Path, out: Path) -> dict:
    inputs = load_colmap_inputs(label, config, datasets)
    fit, held = split_frames(inputs["ids"], config["split"])
    transform = fit_from_frames(inputs, fit)
    held_centres = np.array([inputs["arkit"][i][:3, 3] for i in held])
    metrics = {
        "fit_frames": fit,
        "held_out_frames": held,
        "transform": {
            "scale": transform["scale"],
            "rotation": transform["rotation"].tolist(),
            "translation_m": transform["translation"].tolist(),
            "determinant": float(np.linalg.det(transform["rotation"])),
            "fit_rms_m_not_primary_evidence": transform["fit_rms_m"],
        },
        "held_out": camera_residuals(inputs, transform, held, config),
        "fit_cameras_not_primary_evidence": camera_residuals(
            inputs, transform, fit, config
        )["translation_m"],
        "held_out_azimuth_sectors": azimuth_sectors(
            held_centres,
            inputs["roi"]["axis_xz_m"],
            config["criteria"]["azimuth"]["sector_deg"],
        ),
        "folds": fold_stability(inputs, config, transform["scale"]),
        "block_diagnostic": block_diagnostic(inputs, config),
    }
    metrics["trajectory_criteria"] = trajectory_criteria(metrics, config)
    result = {
        "capture": CAPTURES[label],
        "label": label,
        "metrics": metrics,
        "execution": execution_identity(),
    }
    out.mkdir(parents=True, exist_ok=False)
    if not metrics["trajectory_criteria"]["all"]:
        result["status"] = "HELD_OUT_FAILED"
        result["geometry_transformed"] = False
        (out / "metrics.json").write_text(common.dump_json(result), encoding="utf-8")
        return result
    dense = evaluator.read_ply(inputs["base"] / "fused.ply")["vertices"]
    sparse = evaluator.read_ply(inputs["base"] / "sparse_points.ply")["vertices"]
    dense_world, sparse_world = (
        apply_points(dense, transform),
        apply_points(sparse, transform),
    )
    poses = {i: apply_c2w(inputs["colmap"][i], transform) for i in inputs["ids"]}
    write_pose_file(out / "poses.jsonl", poses)
    m06.write_ply(out / "dense.ply", dense_world.astype(np.float32))
    m06.write_ply(out / "sparse_points.ply", sparse_world.astype(np.float32))
    metrics["transformed_camera_centres_rms_all_m"] = float(
        np.sqrt(
            np.mean(
                [
                    np.sum((poses[i][:3, 3] - inputs["arkit"][i][:3, 3]) ** 2)
                    for i in inputs["ids"]
                ]
            )
        )
    )
    metrics["depth_validation"] = depth_validation(inputs, dense_world, held, config)
    metrics["placement_stability"] = placement_stability(
        inputs, transform, dense, config
    )
    candidate = json.loads(json.dumps(inputs["candidate"]))
    candidate["candidate_id"] = (
        f"{label}-candidate/colmap-sift-mvs-metricized/large/primary"
    )
    candidate["scale_class"] = "METRIC_PRIOR_ASSISTED"
    candidate["coordinate_frame"] = "ARKIT_WORLD"
    candidate["method"] = {**candidate["method"], "name": "colmap-sift-mvs-metricized"}
    candidate["command"] = "scripts/m11_metricize.py run"
    candidate["notes"] = (
        "M10-07 COLMAP geometry transformed by one Sim(3) fitted only to the FIT camera "
        "centres; no ICP or sensor-geometry fitting; ARKIT_WORLD / METRIC_PRIOR_ASSISTED."
    )
    candidate["artifacts"] = {
        "camera_poses": {
            "path": "poses.jsonl",
            "sha256": common.sha256_file(out / "poses.jsonl"),
        },
        "dense_points": {
            "path": "dense.ply",
            "sha256": common.sha256_file(out / "dense.ply"),
        },
        "logs": {"path": "metrics.json", "sha256": "0" * 64},
        "mesh": {"unavailable": "not produced"},
        "sparse_points": {
            "path": "sparse_points.ply",
            "sha256": common.sha256_file(out / "sparse_points.ply"),
        },
    }
    result["status"] = "COMPLETED"
    result["geometry_transformed"] = True
    result["frame_mapping"] = inputs["mapping"]
    (out / "metrics.json").write_text(common.dump_json(result), encoding="utf-8")
    candidate["artifacts"]["logs"]["sha256"] = common.sha256_file(out / "metrics.json")
    (out / "candidate.json").write_text(common.dump_json(candidate), encoding="utf-8")
    result["artifact_sha256"] = {
        name: common.sha256_file(out / name)
        for name in (
            "poses.jsonl",
            "dense.ply",
            "sparse_points.ply",
            "metrics.json",
            "candidate.json",
        )
    }
    return result


ARTIFACTS = (
    "poses.jsonl",
    "dense.ply",
    "sparse_points.ply",
    "metrics.json",
    "candidate.json",
)


def decide(root: Path, eval_root: Path, config: dict) -> dict:
    """The only place an outcome is computed: frozen criteria, no manual override."""
    captures, passes, identical_all = {}, {}, True
    decider = execution_identity()
    for label in sorted(CAPTURES):
        primary, rerun = root / f"{label}-primary", root / f"{label}-rerun"
        try:
            result = common.load_json(primary / "metrics.json")
            twin = common.load_json(rerun / "metrics.json")
        except (OSError, ValueError):
            identical_all = False  # missing run evidence: execution not completed -> D
            captures[label] = {"status": "MISSING", "pass": False}
            passes[label] = False
            continue
        same_code = (
            result["execution"] == twin["execution"]
            and result["execution"]["worktree_clean"]
            and result["execution"]["script_sha256"] == decider["script_sha256"]
            and result["execution"]["git_commit"] == decider["git_commit"]
        )
        identical_all &= same_code
        names = ARTIFACTS if result["status"] == "COMPLETED" else ("metrics.json",)
        identical = all(
            (primary / n).is_file()
            and (rerun / n).is_file()
            and common.sha256_file(primary / n) == common.sha256_file(rerun / n)
            for n in names
        )
        identical_all &= identical
        if result["status"] == "COMPLETED":
            old_path = (
                ROOT / "results/m10/colmap-m10-07/eval" / f"{label}-primary/result.json"
            )
            pinned = config["inputs"]["captures"][label]["m10_07_result_sha256"]
            if common.sha256_file(old_path) != pinned:
                raise ValueError("M10-07 evaluation differs from the pin")
            evaluation = evaluation_requirements(
                common.load_json(eval_root / f"{label}-primary" / "result.json"),
                common.load_json(old_path),
                config,
            )
        else:
            evaluation = {"checks": {"all": False}, "values": None}
        verdict = capture_pass(result, evaluation, identical)
        passes[label] = verdict["pass"]
        captures[label] = {
            "status": result["status"],
            **verdict,
            "evaluation": evaluation,
            "rerun_byte_identical": identical,
            "execution": result["execution"],
        }
    return {
        "outcome": overall_outcome(passes, executed=identical_all),
        "captures": captures,
        "decider": decider,
        "protocol_sha256": PROTOCOL_SHA256,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run")
    run.add_argument("--label", choices=sorted(CAPTURES), required=True)
    run.add_argument("--role", choices=("primary", "rerun"), required=True)
    run.add_argument("--out-root", type=Path, required=True)
    run.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    run.add_argument("--protocol-sha256", required=True)
    ev = sub.add_parser("evaluate")
    ev.add_argument("--label", choices=sorted(CAPTURES), required=True)
    ev.add_argument("--root", type=Path, required=True)
    ev.add_argument("--eval-root", type=Path, required=True)
    ev.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    ev.add_argument("--protocol-sha256", required=True)
    dc = sub.add_parser("decide")
    dc.add_argument("--root", type=Path, required=True)
    dc.add_argument("--eval-root", type=Path, required=True)
    dc.add_argument("--protocol-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        config = protocol_config(args.protocol_sha256)
        if args.command == "evaluate":
            return evaluator.main(
                [
                    "evaluate",
                    str(args.root / f"{args.label}-primary" / "candidate.json"),
                    "--datasets",
                    str(args.datasets),
                    "--out",
                    str(args.eval_root / f"{args.label}-primary"),
                ]
            )
        if args.command == "decide":
            decision = decide(args.root, args.eval_root, config)
            (args.root / "decision.json").write_text(
                common.dump_json(decision), encoding="utf-8"
            )
            print(common.dump_json(decision), end="")
            return 0
        out = args.out_root / f"{args.label}-{args.role}"
        result = metricize(args.label, config, args.datasets, out)
        print(
            common.dump_json({k: v for k, v in result.items() if k != "frame_mapping"}),
            end="",
        )
        return 0 if result["status"] == "COMPLETED" else 2
    except Exception as error:  # noqa: BLE001
        print(f"m11_metricize: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
