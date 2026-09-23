from __future__ import annotations

import copy
import struct

import pytest

import scripts.run_colmap_main_front_pre_mapper_handoff as handoff
from scripts.run_colmap_main_front_mapper_branch_frequency import (
    REPLAY_COUNT,
    _analyze,
    _first_difference,
    _planned_ids,
    _secondary_metrics,
    _structural_signature,
    _unique_replay_ids,
    _verify_source,
    _verify_v4_config,
)
from scripts.run_colmap_main_front_pre_mapper_handoff import _artifact_manifest


def _sample(replay_id: str, models: list[list[str]], pairs: list[list[int]]) -> dict:
    registered = set().union(*(set(model) for model in models))
    summary = {
        "replay_id": replay_id,
        "model_memberships": models,
        "overlap_sets": [sorted(set(models[0]) & set(models[1]))]
        if len(models) == 2
        else [],
        "unregistered_images": sorted({"a", "b", "c", "d"} - registered),
        "model_sizes": sorted(map(len, models)),
        "largest_model": max(map(len, models)),
        "unique_registered": len(registered),
        "initial_pair_sequence": pairs,
        "mapper_events": [
            f"Registering initial image pair #{pair[0]} and #{pair[1]}"
            for pair in pairs
        ],
    }
    summary["structural_signature"] = _structural_signature(summary)
    return summary


def test_family_signature_uses_exact_membership_and_ignores_directory_order() -> None:
    first = _sample("one", [["a", "b"], ["b", "c"]], [[1, 2]])
    reordered = copy.deepcopy(first)
    reordered["model_memberships"] = [["c", "b"], ["b", "a"]]
    reordered["overlap_sets"] = [["b"]]
    changed = copy.deepcopy(first)
    changed["model_memberships"] = [["a", "b"], ["b", "d"]]

    assert _structural_signature(first) == _structural_signature(reordered)
    assert _structural_signature(first) != _structural_signature(changed)
    partition_changed = _sample("two", [["a", "b", "c"]], [[1, 2]])
    assert _structural_signature(first) != _structural_signature(partition_changed)
    overlap_changed = copy.deepcopy(first)
    overlap_changed["overlap_sets"] = []
    assert _structural_signature(first) != _structural_signature(overlap_changed)


def test_fixed_replay_contract_and_duplicate_ids() -> None:
    assert len(_planned_ids()) == REPLAY_COUNT == 20
    with pytest.raises(ValueError, match="fixed replay count"):
        _planned_ids(12)
    with pytest.raises(ValueError, match="duplicate replay IDs"):
        _unique_replay_ids(["replay-001", "replay-001"])


def test_v4_manifest_change_fails_closed(tmp_path) -> None:
    config = tmp_path / "v4.json"
    config.write_text('{"supplementary_frames": []}', encoding="utf-8")
    with pytest.raises(ValueError, match="v4 manifest differs"):
        _verify_v4_config(config)


def test_frozen_source_hash_and_sidecars_fail_closed(tmp_path) -> None:
    for name in ("database.db", "database.db-wal", "database.db-shm"):
        (tmp_path / name).write_bytes(name.encode())
    manifest = _artifact_manifest(tmp_path)
    with pytest.raises(ValueError, match="frozen Capture B"):
        _verify_source(tmp_path, manifest)


def test_working_copy_mismatch_fails_closed(tmp_path, monkeypatch) -> None:
    source = tmp_path / "source"
    source.mkdir()
    (source / "database.db").write_bytes(b"source")
    expected = _artifact_manifest(source)
    original_copy = handoff.shutil.copy2

    def corrupt_copy(src, dst):
        original_copy(src, dst)
        dst.write_bytes(b"corrupted")

    monkeypatch.setattr(handoff.shutil, "copy2", corrupt_copy)
    with pytest.raises(ValueError, match="not byte-identical"):
        handoff._copy_verified(source, tmp_path / "working", expected)


def test_frequency_aggregation_and_sequence_association() -> None:
    replay_ids = _planned_ids()
    replays = [
        _sample(name, [["a", "b"], ["b", "c"]], [[1, 2]]) for name in replay_ids[:12]
    ] + [_sample(name, [["a", "b", "c"]], [[3, 4]]) for name in replay_ids[12:]]
    analysis = _analyze(replays)

    assert sorted(family["count"] for family in analysis["families"]) == [8, 12]
    assert sorted(family["fraction"] for family in analysis["families"]) == [0.4, 0.6]
    assert len(analysis["initial_pair_sequences"]) == 2
    assert analysis["identical_sequence_different_family"] is None
    assert len(analysis["first_n_pairs"]["2"]) == 2


def test_same_complete_sequence_can_span_families() -> None:
    ids = _planned_ids()
    replays = [_sample(name, [["a", "b"]], [[1, 2], [3, 4]]) for name in ids[:10]]
    replays += [_sample(name, [["a", "b", "c"]], [[1, 2], [3, 4]]) for name in ids[10:]]

    analysis = _analyze(replays)

    assert analysis["identical_sequence_different_family"] is not None
    assert len(analysis["first_n_pairs"]["1"]) == 1


def test_same_first_pair_different_second_pair_can_share_family() -> None:
    ids = _planned_ids()
    replays = [_sample(name, [["a", "b"]], [[1, 2], [3, 4]]) for name in ids[:10]]
    replays += [_sample(name, [["a", "b"]], [[1, 2], [5, 6]]) for name in ids[10:]]

    analysis = _analyze(replays)

    assert len(analysis["families"]) == 1
    assert len(analysis["initial_pair_sequences"]) == 2
    assert len(analysis["first_n_pairs"]["1"]) == 1
    assert len(analysis["first_n_pairs"]["2"]) == 2


def test_initial_pair_first_difference() -> None:
    assert _first_difference([[1, 2], [3, 4]], [[1, 2], [5, 6]]) == {
        "index": 1,
        "left": [3, 4],
        "right": [5, 6],
    }


def test_secondary_metrics_reads_single_simple_radial_camera(tmp_path) -> None:
    model = tmp_path / "0"
    model.mkdir()
    (model / "images.bin").write_bytes(struct.pack("<Q", 0))
    (model / "cameras.bin").write_bytes(
        struct.pack("<QiiQQ4d", 1, 1, 2, 2160, 3840, 3300.0, 1080.0, 1920.0, 0.01)
    )
    (model / "model-analyzer.txt").write_text(
        "Points: 10\nObservations: 35\nMean track length: 3.5\n"
        "Mean reprojection error: 1.2px\n",
        encoding="utf-8",
    )

    metric = _secondary_metrics(tmp_path)[0]

    assert metric["points"] == 10
    assert metric["observations"] == 35
    assert metric["camera_intrinsics"]["focal"] == 3300.0
