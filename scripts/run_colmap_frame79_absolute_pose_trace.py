#!/usr/bin/env python3
"""Run two exact-contract frame79 traces; reject traces before sparse hash gates."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _initial_pairs,
    _verify_input_hashes,
)
from scripts.run_colmap_mapper_stage_trace import (
    IMAGE_PATH,
    INCIDENT_SHM,
    REFERENCE,
    STOCK,
    assert_contract_equal,
    final_hash_gate,
    mapper_command,
    parse_trace,
)
from scripts.validate_colmap_r116_geometry import (
    ROOT,
    copy_handoff_db_wal,
    raw_file_hashes,
    safe_sqlite_connect,
    sha256,
    verify_sparse_hashes,
)

OUTPUT = Path("results/colmap/main-front/frame79-absolute-pose-trace-v1")
TRACED = Path("/home/mtake/.local/opt/colmap-4.0.1-frame79-trace/install/bin/colmap")
REMEDIATION_OUTPUT = Path(
    "results/colmap/main-front/frame79-absolute-pose-support-v1/remediation"
)
REMEDIATION_BINARY = Path(
    "/home/mtake/.local/opt/colmap-4.0.1-frame79-remediation/install/bin/colmap"
)
TARGET_NAME = "frame_000079_t000041_000000.jpg"
RUN_NAMES = ("trace-run-001", "trace-run-002")
REMEDIATION_RUN_NAMES = ("run-001", "run-002")
KNOWN_STAGE_TRACE = Path(
    "results/colmap/main-front/mapper-stage-trace-v1/trace-run-001/stage-trace.jsonl"
)
KNOWN_MAPPER_LOG = Path(
    "results/colmap/main-front/mapper-stage-trace-v1/trace-run-001/mapper.log"
)
KNOWN_STAGE_TRACE_SHA256 = (
    "59d4c25fe7c350270cc87eb4073a481ab2eec2717393e42c3c73f0e817f1dc61"
)
EXIT_REASONS = {
    "insufficient_visible_points",
    "insufficient_correspondences",
    "estimate_absolute_pose_failed",
    "insufficient_ransac_inliers",
    "refine_absolute_pose_failed",
    "success",
}


def validate_target(database: Path) -> str:
    with safe_sqlite_connect(database) as connection:
        row = connection.execute("SELECT name FROM images WHERE image_id=77").fetchone()
    if row is None or Path(row[0]).name != TARGET_NAME:
        raise ValueError(f"frozen image #77 is not canonical frame79: {row}")
    return row[0]


def parse_attempts(path: Path, expected_name: str) -> list[dict]:
    attempts = [json.loads(line) for line in path.read_text().splitlines()]
    if not attempts or [a["attempt_ordinal"] for a in attempts] != list(
        range(1, len(attempts) + 1)
    ):
        raise ValueError("frame79 attempt ordinals are invalid")
    for attempt in attempts:
        if attempt["image_id"] != 77 or attempt["filename"] != expected_name:
            raise ValueError("frame79 trace image identity differs from frozen DB")
        if attempt["exit_reason"] not in EXIT_REASONS:
            raise ValueError("unrecognized RegisterNextImage exit reason")
        if attempt["num_registered"] != len(attempt["registered_image_ids"]):
            raise ValueError("registered image count differs from exact IDs")
        correspondences = attempt.get("correspondences", [])
        num_points2d = attempt["num_points2d"]
        if attempt["num_observations"] > num_points2d:
            raise ValueError("ObservationManager count exceeds total Point2D count")
        if any(
            c["point2d_idx"] < 0
            or c["point2d_idx"] >= num_points2d
            or c["point3d_id"] <= 0
            or c["track_length"] != len(c["support_image_ids"])
            or not set(c["support_image_ids"]) <= set(attempt["registered_image_ids"])
            for c in correspondences
        ):
            raise ValueError("correspondence identity invalid")
        if len({(c["point2d_idx"], c["point3d_id"]) for c in correspondences}) != len(
            correspondences
        ):
            raise ValueError("duplicate exact 2D–3D correspondence identity")
        estimate = attempt.get("post_absolute_pose_estimation")
        if estimate is not None:
            mask = estimate["inlier_mask"]
            if (
                len(mask) != len(correspondences)
                or sum(mask) != estimate["num_inliers"]
            ):
                raise ValueError("RANSAC mask cannot map to exact correspondences")
        if attempt["exit_reason"] == "success" and (
            estimate is None or "post_absolute_pose_refinement" not in attempt
        ):
            raise ValueError("successful attempt lacks pose checkpoints")
    if attempts[-1]["exit_reason"] != "success":
        raise ValueError("frame79 never registered")
    return attempts


def validate_observation_counts(
    attempts: list[dict], mapper_log_counts: list[int]
) -> None:
    """Require runtime ObservationManager counts to match the mapper's own log."""
    trace_counts = [attempt["num_observations"] for attempt in attempts]
    if trace_counts != mapper_log_counts:
        raise ValueError(
            "trace num_observations differs from ObservationManager mapper-log values"
        )


def observation_counts_from_mapper_log(
    log_path: Path, attempts: list[dict]
) -> list[int]:
    """Read ObservationManager::NumObservations from each frame79 log attempt."""
    lines = log_path.read_text().splitlines()
    matches = []
    for index, line in enumerate(lines[:-1]):
        header = re.search(r"Registering image #77 \(num_reg_frames=(\d+)\)", line)
        if header is None:
            continue
        detail = re.search(r"Image sees (\d+) / (\d+) points", lines[index + 1])
        if detail is None:
            raise ValueError("frame79 NumObservations log line is absent")
        matches.append((int(header[1]), int(detail[1]), int(detail[2])))
    if len(matches) != len(attempts) or any(
        registered != attempt["num_registered"]
        or visible != attempt["num_visible_points3d"]
        for (registered, visible, _), attempt in zip(matches, attempts)
    ):
        raise ValueError("frame79 log/attempt context differs")
    return [observations for _, _, observations in matches]


def registration_attempt_sequence(log_path: Path) -> list[int]:
    return [
        int(match[1])
        for line in log_path.read_text().splitlines()
        if (match := re.search(r"Registering image #(\d+)", line)) is not None
    ]


def verify_primary_evidence_equivalence(remediation: list[dict]) -> None:
    """Compare all scientific trace fields to the preserved primary run."""
    primary_path = OUTPUT / RUN_NAMES[0] / "frame79-attempts.jsonl"
    primary = [json.loads(line) for line in primary_path.read_text().splitlines()]
    if len(primary) != 2 or len(remediation) != 2:
        raise ValueError("primary/remediation frame79 attempt count differs")
    for old, new in zip(primary, remediation):
        if old.get("num_observations") != new.get("num_points2d"):
            raise ValueError(
                "primary Point2D/keypoint field was not preserved separately"
            )
        old_science = {k: v for k, v in old.items() if k != "num_observations"}
        new_science = {
            k: v
            for k, v in new.items()
            if k not in ("num_observations", "num_points2d")
        }
        if old_science != new_science:
            raise ValueError(
                "substantive frame79 evidence differs from primary experiment"
            )


def run(
    output: Path = REMEDIATION_OUTPUT,
    binary: Path = REMEDIATION_BINARY,
    run_names: tuple[str, str] = REMEDIATION_RUN_NAMES,
) -> dict:
    if output != REMEDIATION_OUTPUT or binary != REMEDIATION_BINARY:
        raise ValueError("remediation must use its dedicated output and binary")
    if run_names != REMEDIATION_RUN_NAMES:
        raise ValueError(
            "remediation replay count/order is precommitted to exactly two"
        )
    if output.exists():
        raise ValueError(f"new trace output already exists: {output}")
    reference = json.loads(REFERENCE.read_text())
    if reference["forced_pair_ids"] != [59, 54] or reference["seed"] != 20260921:
        raise ValueError("#73 frozen mapper contract differs")
    raw = Path(reference["source"])
    before = raw_file_hashes(raw)
    if (
        any(
            before[name] != reference["expected_hashes"][name]
            for name in ("database.db", "database.db-wal")
        )
        or before["database.db-shm"] != INCIDENT_SHM
    ):
        raise ValueError("raw Capture B differs from preserved incident state")
    verify_sparse_hashes(ROOT / "single/replay-001/sparse/0")
    _verify_input_hashes(IMAGE_PATH, reference["input_content_hashes"])
    if sha256(STOCK) != reference["colmap_sha256"]:
        raise ValueError("stock COLMAP changed")
    assert_contract_equal(
        mapper_command(STOCK, Path("working/database.db"), Path("sparse")),
        mapper_command(binary, Path("working/database.db"), Path("sparse")),
    )
    binary_sha256 = sha256(binary)
    known_stages = parse_trace(KNOWN_STAGE_TRACE)
    known_success_sequence = [
        event["trigger_image_id"]
        for event in known_stages
        if event["stage"] == "post_register"
    ]
    known_attempt_sequence = registration_attempt_sequence(KNOWN_MAPPER_LOG)
    output.mkdir(parents=True)
    summaries = []
    first_attempts = None
    first_stages = None
    for run_name in run_names:
        replay = output / run_name
        database = copy_handoff_db_wal(
            raw, replay / "working", reference["expected_hashes"]
        )
        exact_name = validate_target(database)
        sparse = replay / "sparse"
        sparse.mkdir()
        stage_path = replay / "stage-trace.jsonl"
        attempt_path = replay / "frame79-attempts.jsonl"
        environment = os.environ.copy()
        environment["COLMAP_STAGE_TRACE_PATH"] = str(stage_path.resolve())
        environment["COLMAP_FRAME79_TRACE_PATH"] = str(attempt_path.resolve())
        command = mapper_command(binary, database, sparse)
        with (replay / "mapper.log").open("w") as log:
            subprocess.run(
                command,
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
            )
        if _initial_pairs(replay / "mapper.log") != [[59, 54]]:
            raise ValueError("traced first pair differs from #73")
        hashes = final_hash_gate(sparse / "0")  # Never interpret a failing run.
        if sha256(stage_path) != KNOWN_STAGE_TRACE_SHA256:
            raise ValueError("#81 stage trace sequence or numerical state changed")
        stages = parse_trace(stage_path)
        success_sequence = [
            event["trigger_image_id"]
            for event in stages
            if event["stage"] == "post_register"
        ]
        if success_sequence != known_success_sequence:
            raise ValueError("successful registration sequence differs from #81")
        attempt_sequence = registration_attempt_sequence(replay / "mapper.log")
        if attempt_sequence != known_attempt_sequence:
            raise ValueError("registration attempt sequence differs from #81")
        attempts = parse_attempts(attempt_path, exact_name)
        counts_from_mapper_log = observation_counts_from_mapper_log(
            replay / "mapper.log", attempts
        )
        validate_observation_counts(attempts, counts_from_mapper_log)
        if counts_from_mapper_log != [538, 538] or [
            a["num_points2d"] for a in attempts
        ] != [4578, 4578]:
            raise ValueError(
                "frame79 observation/keypoint values differ from verified inputs"
            )
        verify_primary_evidence_equivalence(attempts)
        if (
            len(attempts) != 2
            or [a["num_registered"] for a in attempts] != [76, 106]
            or attempts[0]["exit_reason"] == "success"
            or attempts[1]["exit_reason"] != "success"
        ):
            raise ValueError("frame79 attempt sequence differs from #81")
        if [
            (e["event_index"], e["stage"])
            for e in stages
            if e["trigger_image_id"] == 77 and e["stage"] == "post_register"
        ] != [(375, "post_register")]:
            raise ValueError("#81 frame79 successful registration sequence differs")
        if first_attempts is None:
            first_attempts, first_stages = attempts, stages
        elif attempts != first_attempts or stages != first_stages:
            raise ValueError(
                "two traces differ in correspondence, inliers, pose, or stage state"
            )
        if raw_file_hashes(raw) != before:
            raise ValueError("raw Capture B changed during traced mapper")
        summaries.append(
            {
                "run": run_name,
                "target_filename": exact_name,
                "command": command,
                "binary_sha256": binary_sha256,
                "final_sparse_sha256": hashes,
                "attempts": len(attempts),
                "registration_attempt_count": len(attempt_sequence),
                "successful_registration_count": len(success_sequence),
                "attempt_trace_sha256": sha256(attempt_path),
                "stage_trace_sha256": sha256(stage_path),
                "raw_sha256": before,
            }
        )
        (replay / "summary.json").write_text(json.dumps(summaries[-1], indent=2) + "\n")
        print(
            f"{run_name}: exact #73 sparse; {len(attempts)} frame79 attempts",
            flush=True,
        )
    result = {"runs": summaries, "attempt_and_stage_traces_identical": True}
    (output / "trace-reproducibility.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
