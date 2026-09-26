#!/usr/bin/env python3
"""Localize frame79 support changes using existing #81/#83 artifacts only."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


def load_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def registration_events(stage_events: list[dict]) -> dict[int, dict]:
    """Map image IDs to their post-local-refinement registration checkpoint."""
    by_image: dict[int, dict] = {}
    for event in stage_events:
        if event["stage"] == "post_local_refinement":
            by_image[event["trigger_image_id"]] = event
    return by_image


def candidate_sets(
    failed: dict, successful: dict
) -> tuple[set[int], set[int], set[int]]:
    failed_ids = {row["point3d_id"] for row in failed["correspondences"]}
    successful_ids = {row["point3d_id"] for row in successful["correspondences"]}
    return (
        successful_ids - failed_ids,
        failed_ids - successful_ids,
        successful_ids & failed_ids,
    )


def latest_support_observation_context(
    correspondence: dict, events_by_image: dict[int, dict]
) -> dict:
    """Return the latest checkpoint among current track-support images.

    This describes the latest supporting observation's registration context;
    it does not establish when the Point3D or frame79 candidate became
    available.
    """
    supported = [
        events_by_image[image_id]
        for image_id in correspondence["support_image_ids"]
        if image_id in events_by_image
    ]
    if not supported:
        raise ValueError("support image has no registration checkpoint")
    return max(supported, key=lambda event: event["event_index"])


def support_observation_event_distribution(
    correspondences: list[dict], events_by_image: dict[int, dict]
) -> Counter[tuple[int, int, str]]:
    distribution: Counter[tuple[int, int, str]] = Counter()
    for correspondence in correspondences:
        event = latest_support_observation_context(correspondence, events_by_image)
        distribution[
            (
                event["event_index"],
                event["trigger_image_id"],
                event["trigger_filename"],
            )
        ] += 1
    return distribution


def summarize_transition(attempts: list[dict], stage_events: list[dict]) -> dict:
    if len(attempts) != 2:
        raise ValueError("expected exactly failed and successful frame79 attempts")
    failed, successful = attempts
    if failed["exit_reason"] == "success" or successful["exit_reason"] != "success":
        raise ValueError("attempts are not ordered failed then successful")
    by_image = registration_events(stage_events)
    target_id = successful["image_id"]
    target_events = [
        event
        for event in stage_events
        if event["stage"] == "post_register" and event["trigger_image_id"] == target_id
    ]
    if len(target_events) != 1:
        raise ValueError("expected one target post_register checkpoint")
    target_event = target_events[0]["event_index"]
    prior_local = sorted(
        [
            event
            for event in stage_events
            if event["stage"] == "post_local_refinement"
            and event["event_index"] < target_event
        ],
        key=lambda event: event["event_index"],
    )[-2:]
    if len(prior_local) != 2:
        raise ValueError("expected two registration triplets before target")
    triplet_register = []
    for local_event in prior_local:
        candidates = [
            event
            for event in stage_events
            if event["stage"] == "post_register"
            and event["trigger_image_id"] == local_event["trigger_image_id"]
            and event["event_index"] < local_event["event_index"]
        ]
        if not candidates:
            raise ValueError("missing post_register boundary for triplet")
        triplet_register.append(max(candidates, key=lambda event: event["event_index"]))
    new_ids, lost_ids, shared_ids = candidate_sets(failed, successful)
    new_rows = [
        row for row in successful["correspondences"] if row["point3d_id"] in new_ids
    ]
    shared_rows = [
        row for row in successful["correspondences"] if row["point3d_id"] in shared_ids
    ]
    distribution = support_observation_event_distribution(new_rows, by_image)
    ordered = sorted(
        (
            {
                "event_index": event_index,
                "trigger_image_id": image_id,
                "trigger_filename": filename,
                "candidate_count": count,
            }
            for (event_index, image_id, filename), count in distribution.items()
        ),
        key=lambda row: (-row["candidate_count"], row["event_index"]),
    )
    return {
        "failed_attempt": {
            "num_registered": failed["num_registered"],
            "candidate_count": len(failed["correspondences"]),
            "inlier_count": failed["post_absolute_pose_estimation"]["num_inliers"],
            "exit_reason": failed["exit_reason"],
        },
        "successful_attempt": {
            "num_registered": successful["num_registered"],
            "candidate_count": len(successful["correspondences"]),
            "inlier_count": successful["post_absolute_pose_estimation"]["num_inliers"],
            "exit_reason": successful["exit_reason"],
        },
        "candidate_id_counts": {
            "new": len(new_ids),
            "lost": len(lost_ids),
            "shared": len(shared_ids),
        },
        "new_candidate_last_support_observation_event_distribution": ordered,
        "new_candidate_count_with_support_observation_event": len(new_rows),
        "shared_candidate_last_support_observation_event_distribution": [
            {
                "event_index": event["event_index"],
                "trigger_image_id": event["trigger_image_id"],
                "trigger_filename": event["trigger_filename"],
                "candidate_count": count,
            }
            for (event_index, image_id, filename), count in sorted(
                support_observation_event_distribution(shared_rows, by_image).items()
            )
            for event in [
                {
                    "event_index": event_index,
                    "trigger_image_id": image_id,
                    "trigger_filename": filename,
                }
            ]
        ],
        "preceding_registration_context": {
            "first_preceding_triplet_post_register_event": triplet_register[0][
                "event_index"
            ],
            "first_preceding_triplet_post_local_refinement_event": prior_local[0][
                "event_index"
            ],
            "second_preceding_triplet_post_register_event": triplet_register[1][
                "event_index"
            ],
            "second_preceding_triplet_post_local_refinement_event": prior_local[1][
                "event_index"
            ],
            "target_post_register_event": target_event,
            "interpretation": (
                "descriptive context only: latest support observation is not "
                "an availability, creation, reachability, or causal boundary"
            ),
        },
    }


def analyze(attempts_path: Path, stage_path: Path, output: Path | None = None) -> dict:
    result = summarize_transition(load_jsonl(attempts_path), load_jsonl(stage_path))
    if output is not None:
        output.write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("attempts", type=Path)
    parser.add_argument("stage_trace", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze(args.attempts, args.stage_trace, args.output), indent=2))
