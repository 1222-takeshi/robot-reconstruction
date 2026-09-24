#!/usr/bin/env python3
"""Run exactly two observational mapper traces against the frozen #73 handoff."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _initial_pairs,
    _verify_input_hashes,
)
from scripts.validate_colmap_r116_geometry import (
    EXPECTED_SPARSE_SHA256,
    ROOT,
    copy_handoff_db_wal,
    raw_file_hashes,
    sha256,
    verify_sparse_hashes,
)

OUTPUT = Path("results/colmap/main-front/mapper-stage-trace-v1")
REFERENCE = ROOT / "source/capture-B-reference.json"
IMAGE_PATH = Path("results/colmap/main-front/pre-mapper-handoff-v1/selected-images")
STOCK = Path("/home/mtake/.local/opt/colmap-4.0.1/install/bin/colmap")
TRACED = Path("/home/mtake/.local/opt/colmap-4.0.1-stage-trace/install/bin/colmap")
RUN_NAMES = ("trace-run-001", "trace-run-002")
INCIDENT_SHM = "1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd"


def mapper_command(binary: Path, db: Path, sparse: Path) -> list[str]:
    """The #73 single-thread command with only its executable/path replaced."""
    return [
        str(binary),
        "mapper",
        "--default_random_seed",
        "20260921",
        "--database_path",
        str(db),
        "--image_path",
        str(IMAGE_PATH),
        "--output_path",
        str(sparse),
        "--Mapper.multiple_models",
        "0",
        "--Mapper.ba_refine_focal_length",
        "1",
        "--Mapper.ba_refine_principal_point",
        "0",
        "--Mapper.ba_refine_extra_params",
        "1",
        "--Mapper.random_seed",
        "20260921",
        "--Mapper.init_image_id1",
        "59",
        "--Mapper.init_image_id2",
        "54",
        "--Mapper.num_threads",
        "1",
    ]


def assert_contract_equal(stock: list[str], traced: list[str]) -> None:
    if stock[1:] != traced[1:]:
        raise ValueError("traced mapper options differ from #73 stock contract")


def final_hash_gate(model: Path) -> dict[str, str]:
    """Fail before interpreting any trace if one final sparse byte differs."""
    observed = {name: sha256(model / name) for name in EXPECTED_SPARSE_SHA256}
    if observed != EXPECTED_SPARSE_SHA256:
        raise ValueError(f"instrumented mapper perturbed final sparse: {observed}")
    return observed


def parse_trace(path: Path) -> list[dict]:
    events = [json.loads(line) for line in path.read_text().splitlines()]
    if not events or [event["event_index"] for event in events] != list(
        range(len(events))
    ):
        raise ValueError("trace event index is missing or non-monotonic")
    if events[-1]["stage"] != "final":
        raise ValueError("trace lacks final checkpoint")
    validate_stage_sequence(events)
    return events


def validate_stage_sequence(events: list[dict]) -> None:
    """Check observable boundaries without assuming a global-refinement schedule."""
    for index, event in enumerate(events):
        stage = event["stage"]
        if stage == "post_register":
            following = events[index + 1 : index + 3]
            if [item["stage"] for item in following] != [
                "post_triangulate",
                "post_local_refinement",
            ] or any(
                item["trigger_image_id"] != event["trigger_image_id"]
                for item in following
            ):
                raise ValueError("registration stage sequence differs")
        if stage == "pre_global_refinement" and (
            index + 1 >= len(events)
            or any(
                events[index + 1][key] != event[key]
                for key in ("reason", "trigger_image_id")
            )
            or events[index + 1]["stage"] != "post_global_refinement"
        ):
            raise ValueError("global-refinement before/after pair differs")


def run(output: Path = OUTPUT, binary: Path = TRACED) -> dict:
    if output.exists():
        raise ValueError(f"stage trace output already exists: {output}")
    reference = json.loads(REFERENCE.read_text())
    if reference["seed"] != 20260921 or reference["forced_pair_ids"] != [59, 54]:
        raise ValueError("#73 mapper seed or forced pair differs")
    raw = Path(reference["source"])
    before = raw_file_hashes(raw)
    if (
        any(
            before[name] != reference["expected_hashes"][name]
            for name in ("database.db", "database.db-wal")
        )
        or before["database.db-shm"] != INCIDENT_SHM
    ):
        raise ValueError("Capture B raw evidence differs from known incident state")
    verify_sparse_hashes(ROOT / "single/replay-001/sparse/0")
    _verify_input_hashes(IMAGE_PATH, reference["input_content_hashes"])
    if sha256(STOCK) != reference["colmap_sha256"]:
        raise ValueError("stock COLMAP binary changed")
    stock = mapper_command(STOCK, Path("working/database.db"), Path("sparse"))
    traced = mapper_command(binary, Path("working/database.db"), Path("sparse"))
    assert_contract_equal(stock, traced)
    trace_binary_hash = sha256(binary)
    output.mkdir(parents=True)
    summaries = []
    for name in RUN_NAMES:
        replay = output / name
        database = copy_handoff_db_wal(
            raw, replay / "working", reference["expected_hashes"]
        )
        sparse = replay / "sparse"
        sparse.mkdir()
        trace = replay / "stage-trace.jsonl"
        command = mapper_command(binary, database, sparse)
        environment = os.environ.copy()
        environment["COLMAP_STAGE_TRACE_PATH"] = str(trace.resolve())
        with (replay / "mapper.log").open("w") as log:
            subprocess.run(
                command,
                check=True,
                stdout=log,
                stderr=subprocess.STDOUT,
                env=environment,
            )
        if _initial_pairs(replay / "mapper.log") != [[59, 54]]:
            raise ValueError("traced mapper initial pair differs from #73")
        model = sparse / "0"
        hashes = final_hash_gate(model)  # Mandatory before parsing trace.
        events = parse_trace(trace)
        if raw_file_hashes(raw) != before:
            raise ValueError("raw Capture B hash changed during traced replay")
        summaries.append(
            {
                "run": name,
                "command": command,
                "trace_binary_sha256": trace_binary_hash,
                "final_sparse_sha256": hashes,
                "trace_events": len(events),
                "raw_sha256": before,
            }
        )
        (replay / "summary.json").write_text(json.dumps(summaries[-1], indent=2) + "\n")
        print(f"{name}: exact #73 sparse, {len(events)} events", flush=True)
    first = parse_trace(output / RUN_NAMES[0] / "stage-trace.jsonl")
    second = parse_trace(output / RUN_NAMES[1] / "stage-trace.jsonl")
    if first != second:
        raise ValueError("two traced replays differ in event or numerical state")
    result = {
        "runs": summaries,
        "trace_identical": True,
        "raw_sha256_before_after": before,
        "representative_sparse_sha256": EXPECTED_SPARSE_SHA256,
    }
    (output / "trace-reproducibility.json").write_text(
        json.dumps(result, indent=2) + "\n"
    )
    return result


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
