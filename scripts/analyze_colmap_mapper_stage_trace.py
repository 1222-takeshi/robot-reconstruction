#!/usr/bin/env python3
"""Compare verified #73 mapper stages with the fixed #77/#79 pairwise reference."""

from __future__ import annotations

import json
from contextlib import closing
from itertools import combinations, pairwise
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from scripts.diagnose_colmap_r116_local_pose import (
    PAIR_NUMBERS,
    fit_essential_undistorted,
    frame_number,
    pair_id,
    pose_from_essential,
    relative_pose,
    rotation_angle,
    sampson_px,
    skew,
    undistort_normalized,
)
from scripts.run_colmap_mapper_stage_trace import OUTPUT, RUN_NAMES, parse_trace
from scripts.validate_colmap_r116_geometry import (
    ROOT,
    copy_handoff_db_wal,
    percentile,
    raw_file_hashes,
    read_model,
    safe_sqlite_connect,
    verify_sparse_hashes,
)

LOCAL_ANALYSIS = Path(
    "results/colmap/main-front/r116-local-pose-diagnostic-v1/analysis.json"
)
REFERENCE = ROOT / "source/capture-B-reference.json"


def verified_coordinates(
    connection, first_id: int, second_id: int
) -> tuple[np.ndarray, np.ndarray, int]:
    row = connection.execute(
        "SELECT rows,cols,data,config FROM two_view_geometries WHERE pair_id=?",
        (pair_id(first_id, second_id),),
    ).fetchone()
    if row is None or row[3] != 3 or row[0] < 8 or row[1] != 2:
        raise ValueError("fixed #77 pair is not UNCALIBRATED with 8+ verified matches")
    count, _, data, _ = row
    indices = np.frombuffer(data, dtype="<u4").reshape(count, 2)
    if first_id > second_id:
        indices = indices[:, ::-1]
    coordinates = []
    for image_id, column in ((first_id, 0), (second_id, 1)):
        rows, cols, blob = connection.execute(
            "SELECT rows,cols,data FROM keypoints WHERE image_id=?", (image_id,)
        ).fetchone()
        if (
            cols < 2
            or len(blob) != rows * cols * 4
            or np.any(indices[:, column] >= rows)
        ):
            raise ValueError("invalid frozen verified-match keypoint reference")
        coordinates.append(
            np.frombuffer(blob, dtype="<f4")
            .reshape(rows, cols)[indices[:, column], :2]
            .astype(float)
        )
    return coordinates[0], coordinates[1], count


def fixed_pairwise_reference(
    connection, by_frame: dict, params: tuple, prior: dict
) -> dict:
    """Repeat #77's fit once; assert its numeric reference has not drifted."""
    result = {}
    for first, second in PAIR_NUMBERS:
        old = prior[(first, second)]
        if (
            old["pose_eligibility"]
            != "intrinsics_conditioned_8point_E_from_verified_matches"
        ):
            raise ValueError("#79 corrected provenance label is missing")
        xy1, xy2, count = verified_coordinates(
            connection, by_frame[first], by_frame[second]
        )
        if count != old["verified_inliers"]:
            raise ValueError("fixed verified correspondences changed")
        u1, u2 = undistort_normalized(xy1, params), undistort_normalized(xy2, params)
        essential = fit_essential_undistorted(u1, u2)
        candidate = pose_from_essential(essential, u1, u2)
        angle = rotation_angle(candidate["rotation"])
        residual = percentile(sampson_px(u1, u2, essential, params[0]), (50, 90, 95))
        if abs(angle - old["pairwise_relative_rotation_deg"]) > 1e-8 or any(
            abs(residual[key] - old["pairwise_epipolar_sampson_px"][key]) > 1e-8
            for key in residual
        ):
            raise ValueError("recomputed pairwise diagnostic differs from #77")
        result[(first, second)] = {
            "rotation": candidate["rotation"],
            "u1": u1,
            "u2": u2,
            "verified_inliers": count,
            "pairwise_rotation_deg": angle,
            "pairwise_sampson_px": residual,
        }
    return result


def collapse_geometry(local: dict[int, dict]) -> dict | None:
    if not set(range(75, 79)) <= local.keys():
        return None
    return group_geometry(local, range(75, 79))


def group_geometry(local: dict[int, dict], group: range) -> dict:
    """Compare a local group against the same checkpoint's context extent."""
    if not set(group) <= local.keys():
        raise ValueError("group is not fully registered at this checkpoint")
    distances = {
        f"{first}-{second}": float(
            np.linalg.norm(np.asarray(local[first]["center"]) - local[second]["center"])
        )
        for first, second in combinations(group, 2)
    }
    context_extent = max(
        float(np.linalg.norm(np.asarray(local[a]["center"]) - local[b]["center"]))
        for a, b in combinations(sorted(local), 2)
    )
    if context_extent <= 0:
        raise ValueError("local context has no camera-center extent")
    diameter = max(distances.values())
    return {
        "diameter": diameter,
        "distances": distances,
        "local_context_extent": context_extent,
        "diameter_over_local_context_extent": diameter / context_extent,
        "control_68_69_distance": float(
            np.linalg.norm(np.asarray(local[68]["center"]) - local[69]["center"])
        )
        if 68 in local and 69 in local
        else None,
    }


def pair_stage_metric(
    local: dict[int, dict], pair: tuple, fixed: dict, focal: float, extent: float
) -> dict | None:
    first, second = pair
    if first not in local or second not in local:
        return None
    a, b = local[first], local[second]
    pose1 = tuple(a["qvec_wxyz"] + a["tvec"])
    pose2 = tuple(b["qvec_wxyz"] + b["tvec"])
    rotation, translation = relative_pose(pose1, pose2)
    separation = float(np.linalg.norm(np.asarray(a["center"]) - b["center"]))
    metric = {
        "relative_rotation_deg": rotation_angle(rotation),
        "rotation_disagreement_deg": rotation_angle(fixed["rotation"] @ rotation.T),
        "center_separation": separation,
        "first_camera_params": a["camera_params"],
        "second_camera_params": b["camera_params"],
    }
    if separation > 1e-7 * extent:
        residual = sampson_px(
            fixed["u1"], fixed["u2"], skew(translation) @ rotation, focal
        )
        metric["fixed_reference_sampson_px"] = percentile(residual, (50, 90, 95))
    else:
        metric["fixed_reference_sampson_px"] = None
    return metric


def largest_increase(rows: list[dict]) -> dict | None:
    """Report the strongest observed jump, not a universal pass/fail threshold."""
    if len(rows) < 2:
        return None
    first, second = max(
        pairwise(rows),
        key=lambda pair: (
            pair[1]["rotation_disagreement_deg"] - pair[0]["rotation_disagreement_deg"]
        ),
    )
    return {
        "from_event": first["event_index"],
        "to_event": second["event_index"],
        "increase_deg": second["rotation_disagreement_deg"]
        - first["rotation_disagreement_deg"],
    }


def analyze_events(
    events: list[dict], fixed: dict, focal: float, extent: float
) -> dict:
    pairs = {f"{a}-{b}": [] for a, b in PAIR_NUMBERS}
    collapse = []
    first_collapse_global = None
    chronology = []
    for event in events:
        local = {row["frame"]: row for row in event["local_frames"]}
        chronology.append(
            {
                "event_index": event["event_index"],
                "stage": event["stage"],
                "reason": event["reason"],
                "trigger_image_id": event["trigger_image_id"],
                "trigger_filename": event["trigger_filename"],
                "num_registered": event["num_registered"],
                "local_frames": sorted(local),
            }
        )
        geometry = collapse_geometry(local)
        if geometry is not None:
            collapse.append(
                {
                    "event_index": event["event_index"],
                    "stage": event["stage"],
                    **geometry,
                }
            )
        if (
            first_collapse_global is None
            and event["stage"] == "pre_global_refinement"
            and {75, 76, 77} <= local.keys()
            and 78 not in local
        ):
            next_event = events[event["event_index"] + 1]
            next_local = {row["frame"]: row for row in next_event["local_frames"]}
            first_collapse_global = {
                "before_event": event["event_index"],
                "after_event": next_event["event_index"],
                "before": group_geometry(local, range(75, 78)),
                "after": group_geometry(next_local, range(75, 78)),
            }
        for pair in PAIR_NUMBERS:
            metric = pair_stage_metric(local, pair, fixed[pair], focal, extent)
            if metric is not None:
                pairs[f"{pair[0]}-{pair[1]}"].append(
                    {
                        "event_index": event["event_index"],
                        "stage": event["stage"],
                        "reason": event["reason"],
                        "trigger_image_id": event["trigger_image_id"],
                        **metric,
                    }
                )
    summary = {}
    for key, rows in pairs.items():
        summary[key] = {
            "first_joint_checkpoint": rows[0] if rows else None,
            "largest_positive_disagreement_jump": largest_increase(rows),
            "final": rows[-1] if rows else None,
        }
    return {
        "chronology": chronology,
        "pairs": pairs,
        "pair_summary": summary,
        "collapse": collapse,
        "first_collapse_global": first_collapse_global,
    }


def plot_diagnostics(result: dict, output: Path) -> None:
    for name, ylabel, getter in (
        (
            "pair-rotation-disagreement.png",
            "rotation disagreement (deg)",
            lambda row: row["rotation_disagreement_deg"],
        ),
        (
            "pair-sampson-median.png",
            "fixed-reference median Sampson (approx px)",
            lambda row: (
                None
                if row["fixed_reference_sampson_px"] is None
                else row["fixed_reference_sampson_px"]["p50"]
            ),
        ),
    ):
        fig, ax = plt.subplots(figsize=(10, 4))
        for pair in ("68-69", "70-71", "73-74", "78-79", "80-81"):
            rows = result["pairs"][pair]
            ax.plot(
                [row["event_index"] for row in rows],
                [getter(row) for row in rows],
                label=pair,
            )
        ax.set(xlabel="trace event index", ylabel=ylabel)
        ax.legend()
        fig.tight_layout()
        fig.savefig(output / name)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(
        [row["event_index"] for row in result["collapse"]],
        [row["diameter"] for row in result["collapse"]],
    )
    ax.set(xlabel="trace event index", ylabel="frame75–78 center diameter (SfM units)")
    fig.tight_layout()
    fig.savefig(output / "collapse-diameter.png")
    plt.close(fig)


def run(output: Path = OUTPUT) -> dict:
    gate = json.loads((output / "trace-reproducibility.json").read_text())
    if not gate["trace_identical"] or len(gate["runs"]) != 2:
        raise ValueError("trace reproducibility gate has not passed")
    verify_sparse_hashes(ROOT / "single/replay-001/sparse/0")
    events = parse_trace(output / RUN_NAMES[0] / "stage-trace.jsonl")
    prior_json = json.loads(LOCAL_ANALYSIS.read_text())
    prior = {(row["first"], row["second"]): row for row in prior_json["pairs"]}
    cameras, images, _ = read_model(ROOT / "single/replay-001/sparse/0")
    params = next(iter(cameras.values()))[3]
    by_frame = {
        frame_number(image["name"]): image_id
        for image_id, image in images.items()
        if "frame_" in image["name"]
    }
    reference = json.loads(REFERENCE.read_text())
    raw = Path(reference["source"])
    before = raw_file_hashes(raw)
    if before != gate["raw_sha256_before_after"]:
        raise ValueError("raw Capture B changed after traced replay")
    analysis_dir = output / "analysis"
    analysis_dir.mkdir(exist_ok=False)
    db = copy_handoff_db_wal(
        raw, analysis_dir / "working", reference["expected_hashes"]
    )
    with closing(safe_sqlite_connect(db)) as connection:
        fixed = fixed_pairwise_reference(connection, by_frame, params, prior)
    result = analyze_events(events, fixed, params[0], prior_json["trajectory_extent"])
    if raw_file_hashes(raw) != before:
        raise ValueError("raw Capture B changed during offline analysis")
    result["fixed_reference"] = {
        f"{a}-{b}": {
            key: value
            for key, value in item.items()
            if key
            in ("verified_inliers", "pairwise_rotation_deg", "pairwise_sampson_px")
        }
        for (a, b), item in fixed.items()
    }
    result["provenance_label"] = "intrinsics_conditioned_8point_E_from_verified_matches"
    result["sampson_coordinate_policy"] = (
        "#77 final-intrinsics undistorted normalized coordinates, fixed across stages"
    )
    result["raw_sha256_before_after"] = before
    (analysis_dir / "stage-analysis.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    plot_diagnostics(result, analysis_dir)
    return result


if __name__ == "__main__":
    result = run()
    print(
        json.dumps(
            {
                "events": len(result["chronology"]),
                "pairs": {
                    key: value["first_joint_checkpoint"]["event_index"]
                    for key, value in result["pair_summary"].items()
                },
            },
            indent=2,
        )
    )
