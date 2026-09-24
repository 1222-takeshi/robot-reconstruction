"""Behavior tests for the observational mapper trace contract."""

from __future__ import annotations

import json

import pytest

from scripts import run_colmap_mapper_stage_trace as trace
from scripts.validate_colmap_r116_geometry import assert_safe_sqlite_path


def event(index, stage, trigger=70, reason="successful_registration"):
    return {
        "event_index": index,
        "stage": stage,
        "trigger_image_id": trigger,
        "reason": reason,
    }


def test_stock_and_trace_mapper_options_are_identical():
    stock = trace.mapper_command(trace.STOCK, trace.OUTPUT / "a.db", trace.OUTPUT / "a")
    traced = trace.mapper_command(
        trace.TRACED, trace.OUTPUT / "a.db", trace.OUTPUT / "a"
    )
    trace.assert_contract_equal(stock, traced)
    assert traced[traced.index("--Mapper.num_threads") + 1] == "1"
    with pytest.raises(ValueError, match="options differ"):
        trace.assert_contract_equal(
            stock, [*traced, "--Mapper.ba_global_frames_freq", "2"]
        )


def test_trace_checkpoint_sequence_and_global_boundary(tmp_path):
    events = [
        event(0, "post_initialization", 0),
        event(1, "post_register"),
        event(2, "post_triangulate"),
        event(3, "post_local_refinement"),
        event(4, "pre_global_refinement", reason="conditional"),
        event(5, "post_global_refinement", reason="conditional"),
        event(6, "final", 0),
    ]
    path = tmp_path / "trace.jsonl"
    path.write_text("\n".join(json.dumps(item) for item in events) + "\n")
    assert trace.parse_trace(path) == events
    broken = [dict(item) for item in events]
    broken[5]["reason"] = "final_conditional"
    path.write_text("\n".join(json.dumps(item) for item in broken) + "\n")
    with pytest.raises(ValueError, match="before/after"):
        trace.parse_trace(path)


def test_trace_rejects_missing_stage_or_nonmonotonic_index(tmp_path):
    events = [event(0, "post_register"), event(1, "final")]
    path = tmp_path / "trace.jsonl"
    path.write_text("\n".join(json.dumps(item) for item in events))
    with pytest.raises(ValueError, match="registration stage sequence"):
        trace.parse_trace(path)
    events[1]["event_index"] = 3
    path.write_text("\n".join(json.dumps(item) for item in events))
    with pytest.raises(ValueError, match="index"):
        trace.parse_trace(path)


def test_exact_final_sparse_hash_gate(tmp_path, monkeypatch):
    binary = tmp_path / "cameras.bin"
    binary.write_bytes(b"known sparse fixture")
    expected = {binary.name: trace.sha256(binary)}
    monkeypatch.setattr(trace, "EXPECTED_SPARSE_SHA256", expected)
    assert trace.final_hash_gate(tmp_path) == expected
    binary.write_bytes(b"different fixture")
    with pytest.raises(ValueError, match="perturbed final sparse"):
        trace.final_hash_gate(tmp_path)


def test_raw_sqlite_path_and_symlink_still_fail_closed(tmp_path):
    raw = tmp_path / "capture-B" / "raw"
    raw.mkdir(parents=True)
    database = raw / "database.db"
    database.write_bytes(b"fixture")
    link = tmp_path / "link.db"
    link.symlink_to(database)
    for path in (database, link):
        with pytest.raises(ValueError, match="protected raw evidence"):
            assert_safe_sqlite_path(path, (raw,))
    assert (
        assert_safe_sqlite_path(tmp_path / "working.db", (raw,))
        == tmp_path / "working.db"
    )
