from __future__ import annotations

import copy
import hashlib
from types import SimpleNamespace

import pytest

import scripts.run_colmap_main_front_forced_first_pair as experiment
from scripts.run_colmap_main_front_forced_first_pair import (
    ARM_COUNT,
    PAIRS,
    _analyze,
    _first_model,
    _forced_command,
    _membership_signature,
    _planned_replays,
    _registration_orders,
    _validate_pair_names,
)
from scripts.run_colmap_main_front_mapper_branch_frequency import _verify_source
from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _artifact_manifest,
    _copy_verified,
)


def test_pair_names_require_both_ids_and_exact_filenames() -> None:
    names = {
        23: "frame_000023_t000013_000000.jpg",
        27: "frame_000027_t000015_000000.jpg",
        59: "frame_000059_t000031_000000.jpg",
        54: "frame_000057_t000030_000000.jpg",
    }
    _validate_pair_names(names)
    with pytest.raises(ValueError, match="both IDs"):
        _validate_pair_names({23: names[23]})
    names[54] = "wrong.jpg"
    with pytest.raises(ValueError, match="does not resolve"):
        _validate_pair_names(names)


def test_arms_differ_only_in_pair_and_disable_multiple_models() -> None:
    base = [
        "colmap",
        "mapper",
        "--Mapper.multiple_models",
        "1",
        "--Mapper.random_seed",
        "20260921",
    ]
    p23 = _forced_command(base, PAIRS["P23"])
    p59 = _forced_command(base, PAIRS["P59"])
    assert base[3] == "1"
    assert p23[: len(base)] == p59[: len(base)]
    assert p23[3] == p59[3] == "0"
    assert p23[-4:] == [
        "--Mapper.init_image_id1",
        "23",
        "--Mapper.init_image_id2",
        "27",
    ]
    assert p59[-4:] == [
        "--Mapper.init_image_id1",
        "59",
        "--Mapper.init_image_id2",
        "54",
    ]
    with pytest.raises(ValueError, match="both positive"):
        _forced_command(base, (23, -1))


def test_fixed_replay_count() -> None:
    ids = _planned_replays()
    assert len(ids) == 2 * ARM_COUNT == 20
    assert len(set(ids)) == 20
    with pytest.raises(ValueError, match="exactly 10"):
        _planned_replays(9)


def test_exact_membership_and_directory_independence(tmp_path) -> None:
    first = _membership_signature(["b", "a"], ["c"])
    assert first == _membership_signature(["a", "b"], ["c"])
    assert first != _membership_signature(["a", "c"], ["b"])
    with pytest.raises(ValueError, match="invalid"):
        _membership_signature(["a", "a"], ["b"])
    with pytest.raises(ValueError, match="one model"):
        _first_model(tmp_path, {"a"}, set())


def test_multiple_model_output_fails_contract(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(experiment, "_summarize_models", lambda *_: {"model_count": 2})
    with pytest.raises(ValueError, match="exactly one model"):
        _first_model(tmp_path, {"a"}, set())


def test_thread_environment_evidence_is_recorded(tmp_path, monkeypatch) -> None:
    colmap = tmp_path / "colmap"
    colmap.write_bytes(b"fixed binary")
    monkeypatch.setattr(
        experiment, "COLMAP_SHA256", hashlib.sha256(colmap.read_bytes()).hexdigest()
    )
    monkeypatch.setattr(
        experiment, "_verify_environment", lambda *_: {"cpu_affinity": [0, 1]}
    )
    monkeypatch.setattr(
        experiment.subprocess,
        "run",
        lambda *_args, **_kwargs: SimpleNamespace(stdout="GPU, UUID, driver\n"),
    )
    monkeypatch.setenv("OMP_NUM_THREADS", "7")
    monkeypatch.setenv("CUDA_VISIBLE_DEVICES", "0")
    evidence = experiment._environment(colmap, {})
    assert evidence["mapper_num_threads"] == -1
    assert evidence["thread_environment"]["OMP_NUM_THREADS"] == "7"
    assert evidence["cuda_environment"]["CUDA_VISIBLE_DEVICES"] == "0"
    assert evidence["cpu_affinity"] == [0, 1]
    assert evidence["gpu_identity"] == ["GPU, UUID, driver"]


def test_historical_115_116_memberships_are_distinct() -> None:
    historical = {"#67_B2_115": ["a"], "#69_F2_116": ["a", "b"]}
    summaries = []
    for arm, replay_id in _planned_replays():
        registered = ["a"] if arm == "P23" else ["a", "b"]
        unregistered = ["b"] if arm == "P23" else []
        summaries.append(
            {
                "arm": arm,
                "replay_id": replay_id,
                "first_model_signature": _membership_signature(
                    registered, unregistered
                ),
                "registered_images": registered,
                "unregistered_images": unregistered,
            }
        )
    analysis = _analyze(summaries, historical)
    assert analysis["arms"]["P23"][0]["historical_equal"] == {
        "#67_B2_115": True,
        "#69_F2_116": False,
    }
    assert analysis["arms"]["P59"][0]["historical_equal"] == {
        "#67_B2_115": False,
        "#69_F2_116": True,
    }
    with pytest.raises(ValueError, match="incomplete"):
        _analyze(summaries[:-1], historical)
    duplicated = copy.deepcopy(summaries)
    duplicated[1]["replay_id"] = duplicated[0]["replay_id"]
    with pytest.raises(ValueError, match="incomplete"):
        _analyze(duplicated, historical)


def test_registration_order_excludes_failed_attempts() -> None:
    log = (
        "Registering initial image pair #59 and #54\n"
        "Registering image #56 (num_reg_frames=2)\n"
        "=> Could not register, trying another image.\n"
        "Registering image #60 (num_reg_frames=2)\n"
        "Registering image #57 (num_reg_frames=3)\n"
        "Keeping successful reconstruction\n"
    )
    assert _registration_orders(log) == ([56, 60, 57], [60, 57])


def test_source_and_working_copy_fail_closed(tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    for name in ("database.db", "database.db-wal", "database.db-shm"):
        (source / name).write_bytes(name.encode())
    expected = _artifact_manifest(source)
    working = tmp_path / "working"
    _copy_verified(source, working, expected)
    assert _artifact_manifest(working) == expected
    (working / "database.db").write_bytes(b"changed")
    assert _artifact_manifest(working) != expected
    (source / "database.db-wal").write_bytes(b"changed")
    with pytest.raises(ValueError, match="frozen Capture B"):
        _verify_source(source, expected)
    with pytest.raises(ValueError, match="modified"):
        _copy_verified(source, tmp_path / "another", expected)
    (source / "database.db-wal").write_bytes(b"database.db-wal")
    (source / "database.db-journal").write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="frozen Capture B"):
        _verify_source(source, expected)
