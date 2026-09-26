#!/usr/bin/env python3
"""Read-only analysis of exact frame79 registration attempts after hash gates."""

from __future__ import annotations

import json
from collections import Counter
from contextlib import closing
from pathlib import Path

import numpy as np

from scripts.analyze_colmap_mapper_stage_trace import (
    LOCAL_ANALYSIS,
    fixed_pairwise_reference,
    pair_stage_metric,
)
from scripts.diagnose_colmap_r116_local_pose import frame_number
from scripts.run_colmap_frame79_absolute_pose_trace import (
    OUTPUT,
    REFERENCE,
    REMEDIATION_OUTPUT,
    REMEDIATION_RUN_NAMES,
    RUN_NAMES,
    observation_counts_from_mapper_log,
    parse_attempts,
    validate_observation_counts,
)
from scripts.run_colmap_mapper_stage_trace import parse_trace
from scripts.validate_colmap_r116_geometry import (
    ROOT,
    copy_handoff_db_wal,
    percentile,
    raw_file_hashes,
    read_model,
    reprojection_error,
    safe_sqlite_connect,
    verify_sparse_hashes,
)

PROVENANCE = "intrinsics_conditioned_8point_E_from_verified_matches"
REGIONS = {
    "pre": set(range(68, 75)),
    "collapse": set(range(75, 79)),
    "post_nearby": {80, 81},
}


def support_regions(
    support_image_ids: list[int], image_names: dict[int, str]
) -> set[str]:
    frames = set()
    noncanonical = False
    for image_id in support_image_ids:
        try:
            frames.add(frame_number(image_names[image_id]))
        except ValueError:
            noncanonical = True
    matched = {name for name, region in REGIONS.items() if frames & region}
    if noncanonical or frames - set().union(*REGIONS.values()):
        matched.add("other")
    return matched


def classify_correspondences(
    correspondences: list[dict], image_names: dict[int, str]
) -> dict:
    categories = [
        support_regions(c["support_image_ids"], image_names) for c in correspondences
    ]
    names = (*REGIONS, "other")
    return {
        "count": len(categories),
        "unique_point3d_count": len({c["point3d_id"] for c in correspondences}),
        "category_counts_overlapping": {
            name: sum(name in category for category in categories) for name in names
        },
        "cross_region_counts": {
            "pre_and_collapse": sum({"pre", "collapse"} <= x for x in categories),
            "collapse_and_post_nearby": sum(
                {"collapse", "post_nearby"} <= x for x in categories
            ),
            "pre_and_post_nearby": sum({"pre", "post_nearby"} <= x for x in categories),
            "pre_collapse_post_nearby": sum(
                {"pre", "collapse", "post_nearby"} <= x for x in categories
            ),
        },
    }


def strongest_support_images(
    correspondences: list[dict], image_names: dict[int, str], limit: int = 12
) -> list[dict]:
    counts = Counter(
        image_id
        for corr in correspondences
        for image_id in set(corr["support_image_ids"])
    )
    return [
        {
            "image_id": image_id,
            "filename": Path(image_names[image_id]).name,
            "count": count,
        }
        for image_id, count in counts.most_common(limit)
    ]


def inlier_correspondences(attempt: dict) -> list[dict]:
    mask = attempt["post_absolute_pose_estimation"]["inlier_mask"]
    if len(mask) != len(attempt["correspondences"]) or any(
        x not in (0, 1) for x in mask
    ):
        raise ValueError("RANSAC mask cannot be mapped to exact candidate identities")
    return [c for c, keep in zip(attempt["correspondences"], mask) if keep]


def pose_residuals(correspondences: list[dict], checkpoint: dict) -> dict:
    pose = checkpoint["pose"]
    pose_tuple = tuple(pose["qvec_wxyz"] + pose["tvec"])
    params = tuple(checkpoint["camera_params"])
    values = []
    behind = 0
    for corr in correspondences:
        try:
            values.append(
                reprojection_error(params, pose_tuple, corr["xyz"], corr["xy"])
            )
        except ValueError:
            behind += 1
    result = {"count": len(correspondences), "behind_camera": behind}
    if values:
        result.update(percentile(values, (50, 90, 95, 100)))
        result["mean"] = float(np.mean(values))
    return result


def grid_coverage(
    correspondences: list[dict], width: int = 2160, height: int = 3840
) -> dict:
    occupied = {
        (min(int(c["xy"][0] / width * 4), 3), min(int(c["xy"][1] / height * 4), 3))
        for c in correspondences
    }
    return {"grid": "4x4", "occupied_cells": len(occupied), "total_cells": 16}


def point_spatial_summary(correspondences: list[dict]) -> dict:
    xyz = np.asarray([c["xyz"] for c in correspondences], dtype=float)
    if len(xyz) < 2:
        return {"count": len(xyz)}
    covariance = np.cov(xyz.T)
    eigenvalues = np.sort(np.linalg.eigvalsh(covariance))[::-1]
    return {
        "count": len(xyz),
        "p05_xyz": np.percentile(xyz, 5, axis=0).tolist(),
        "p95_xyz": np.percentile(xyz, 95, axis=0).tolist(),
        "pca_eigenvalues": eigenvalues.tolist(),
        "eigenvalue_ratios_to_largest": (eigenvalues / eigenvalues[0]).tolist(),
    }


def summarize_attempt(attempt: dict, names: dict[int, str]) -> dict:
    candidates = attempt.get("correspondences", [])
    summary = {
        "attempt_ordinal": attempt["attempt_ordinal"],
        "num_registered": attempt["num_registered"],
        "num_visible_points3d": attempt["num_visible_points3d"],
        "num_observations": attempt["num_observations"],
        "num_points2d": attempt["num_points2d"],
        "exit_reason": attempt["exit_reason"],
        "candidate_support": classify_correspondences(candidates, names),
        "candidate_top_support_images": strongest_support_images(candidates, names),
        "candidate_point_ids": [c["point3d_id"] for c in candidates],
        "registered_image_ids": attempt["registered_image_ids"],
    }
    estimate = attempt.get("post_absolute_pose_estimation")
    if estimate is None:
        return summary
    inliers = inlier_correspondences(attempt)
    summary.update(
        {
            "num_inliers": len(inliers),
            "inlier_ratio": len(inliers) / len(candidates),
            "inlier_identities": [[c["point2d_idx"], c["point3d_id"]] for c in inliers],
            "inlier_support": classify_correspondences(inliers, names),
            "inlier_top_support_images": strongest_support_images(inliers, names),
            "inlier_grid_coverage": grid_coverage(inliers),
            "inlier_track_length": percentile(
                [c["track_length"] for c in inliers], (0, 50, 90, 100)
            ),
            "inlier_point_spatial": point_spatial_summary(inliers),
            "ransac_pose": estimate["pose"],
            "ransac_camera_params": estimate["camera_params"],
            "ransac_candidate_residual_px": pose_residuals(candidates, estimate),
            "ransac_inlier_residual_px": pose_residuals(inliers, estimate),
        }
    )
    refined = attempt.get("post_absolute_pose_refinement")
    if refined is not None:
        summary.update(
            {
                "refined_pose": refined["pose"],
                "refined_camera_params": refined["camera_params"],
                "refined_candidate_residual_px": pose_residuals(candidates, refined),
                "refined_inlier_residual_px": pose_residuals(inliers, refined),
            }
        )
    return summary


def compare_attempt_support(failed: dict, successful: dict) -> dict:
    failed_ids = {c["point3d_id"] for c in failed.get("correspondences", [])}
    successful_ids = {c["point3d_id"] for c in successful["correspondences"]}
    return {
        "new_registered_ids_between_attempts": sorted(
            set(successful["registered_image_ids"])
            - set(failed["registered_image_ids"])
        ),
        "new_candidate_point_ids": sorted(successful_ids - failed_ids),
        "shared_candidate_point3d_count": len(successful_ids & failed_ids),
        "lost_candidate_point3d_count": len(failed_ids - successful_ids),
    }


def reference_stage_for_attempt(attempt: dict, stages: list[dict]) -> dict:
    """Associate the unchanged registered-ID state immediately before an attempt."""
    registered = attempt["registered_image_ids"]
    if attempt["exit_reason"] == "success":
        matches = [
            e
            for e in stages
            if e["stage"] == "post_register" and e["trigger_image_id"] == 77
        ]
    else:
        matches = [
            e
            for e in stages
            if e["registered_image_ids"] == registered
            and e["stage"] in ("post_local_refinement", "post_global_refinement")
        ]
    if not matches:
        raise ValueError("no #81 stage state matches frame79 attempt")
    event = matches[-1]
    if attempt["exit_reason"] == "success":
        if sorted(set(event["registered_image_ids"]) - {77}) != registered:
            raise ValueError("post_register state differs from pre-attempt IDs")
    elif event["registered_image_ids"] != registered:
        raise ValueError("failed-attempt stage association differs")
    return event


def pair_comparison(
    attempt: dict, stages: list[dict], fixed: dict, focal: float, extent: float
) -> dict:
    event = reference_stage_for_attempt(attempt, stages)
    base = {row["frame"]: row for row in event["local_frames"]}
    checkpoints = [
        ("post_absolute_pose_estimation", attempt["post_absolute_pose_estimation"])
    ]
    if attempt["exit_reason"] == "success":
        refined = attempt["post_absolute_pose_refinement"]
        if any(
            not np.allclose(refined["pose"][key], base[79][key], rtol=0, atol=1e-12)
            for key in ("qvec_wxyz", "tvec", "center")
        ) or not np.allclose(
            refined["camera_params"], base[79]["camera_params"], rtol=0, atol=1e-12
        ):
            raise ValueError("refined absolute pose differs from #81 post_register")
        checkpoints.extend(
            (
                ("post_absolute_pose_refinement", refined),
                ("post_register", None),
            )
        )
    result = {"reference_stage_event_index": event["event_index"]}
    for stage_name, checkpoint in checkpoints:
        local = dict(base)
        if checkpoint is not None:
            local[79] = {
                **base.get(79, {}),
                **checkpoint["pose"],
                "camera_params": checkpoint["camera_params"],
            }
        result[stage_name] = {
            f"{a}-{b}": pair_stage_metric(local, (a, b), fixed[(a, b)], focal, extent)
            for a, b in ((78, 79), (79, 80))
        }
    return result


def normalized_scientific_result(result: dict) -> dict:
    normalized = json.loads(json.dumps(result))
    normalized.pop("observation_count_source", None)
    for attempt in normalized.get("attempts", []):
        if "num_keypoints2d" in attempt:
            attempt["num_points2d"] = attempt.pop("num_keypoints2d")
    return normalized


def compare_primary_analysis(remediation_result: dict) -> dict:
    primary_path = OUTPUT / "analysis" / "analysis.json"
    primary = json.loads(primary_path.read_text())
    same = normalized_scientific_result(primary) == normalized_scientific_result(
        remediation_result
    )
    if not same:
        raise ValueError("remediation changed a substantive scientific analysis field")
    return {
        "substantive_analysis_identical": True,
        "intentional_trace_metadata_change": {
            "num_observations": {"primary_raw_trace": 4578, "remediation": 538},
            "num_points2d": {"primary_derived_analysis": 4578, "remediation": 4578},
        },
    }


def run(output: Path = OUTPUT, run_names: tuple[str, str] = RUN_NAMES) -> dict:
    gate = json.loads((output / "trace-reproducibility.json").read_text())
    if not gate["attempt_and_stage_traces_identical"] or len(gate["runs"]) != 2:
        raise ValueError("two-run exact reproduction gate missing")
    verify_sparse_hashes(ROOT / "single/replay-001/sparse/0")
    attempts = parse_attempts(
        output / run_names[0] / "frame79-attempts.jsonl",
        gate["runs"][0]["target_filename"],
    )
    stages = parse_trace(output / run_names[0] / "stage-trace.jsonl")
    reference = json.loads(REFERENCE.read_text())
    raw = Path(reference["source"])
    before = raw_file_hashes(raw)
    if before != gate["runs"][0]["raw_sha256"]:
        raise ValueError("raw Capture B changed after traced runs")
    cameras, images, _ = read_model(ROOT / "single/replay-001/sparse/0")
    model_names = {image_id: image["name"] for image_id, image in images.items()}
    by_frame = {
        frame_number(name): image_id
        for image_id, name in model_names.items()
        if "frame_" in name
    }
    params = next(iter(cameras.values()))[3]
    prior_json = json.loads(LOCAL_ANALYSIS.read_text())
    prior = {(row["first"], row["second"]): row for row in prior_json["pairs"]}
    analysis_dir = output / "analysis"
    analysis_dir.mkdir(exist_ok=False)
    working_db = copy_handoff_db_wal(
        raw, analysis_dir / "working", reference["expected_hashes"]
    )
    with closing(safe_sqlite_connect(working_db)) as connection:
        names = dict(connection.execute("SELECT image_id,name FROM images"))
        if any(
            names.get(image_id) is None
            or Path(names[image_id]).name != Path(model_name).name
            for image_id, model_name in model_names.items()
        ):
            raise ValueError("working DB image identity differs from #73 model")
        fixed = fixed_pairwise_reference(connection, by_frame, params, prior)
    summaries = [summarize_attempt(a, names) for a in attempts]
    observations = observation_counts_from_mapper_log(
        output / run_names[0] / "mapper.log", attempts
    )
    validate_observation_counts(attempts, observations)
    successful = attempts[-1]
    result = {
        "provenance_label": PROVENANCE,
        "observation_count_source": (
            "ObservationManager::NumObservations runtime trace, cross-checked against mapper log"
        ),
        "attempts": summaries,
        **compare_attempt_support(attempts[0], successful),
        "pair_comparison": {
            str(attempt["attempt_ordinal"]): pair_comparison(
                attempt, stages, fixed, params[0], prior_json["trajectory_extent"]
            )
            for attempt in attempts
        },
        "raw_sha256_before_after": before,
    }
    if raw_file_hashes(raw) != before:
        raise ValueError("raw Capture B changed during offline analysis")
    (analysis_dir / "analysis.json").write_text(json.dumps(result, indent=2) + "\n")
    if output == REMEDIATION_OUTPUT:
        comparison = compare_primary_analysis(result)
        (analysis_dir / "primary-equivalence.json").write_text(
            json.dumps(comparison, indent=2) + "\n"
        )
    return result


if __name__ == "__main__":
    print(json.dumps(run(REMEDIATION_OUTPUT, REMEDIATION_RUN_NAMES), indent=2))
