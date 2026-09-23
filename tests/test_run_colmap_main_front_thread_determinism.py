from __future__ import annotations

import copy
import json

import pytest

import scripts.run_colmap_main_front_thread_determinism as experiment
from scripts.run_colmap_main_front_forced_first_pair import _membership_signature
from scripts.run_colmap_main_front_pre_mapper_handoff import (
    _artifact_manifest,
    _copy_verified,
)
from scripts.run_colmap_main_front_thread_determinism import (
    ARM_COUNT,
    FORCED_PAIR,
    THREADS,
    _analyze,
    _common_prefix,
    _historical,
    _planned_replays,
    _thread_command,
)


def _sample(arm: str, replay_id: str, registered: list[str]) -> dict:
    unregistered = sorted({"a", "b", "c"} - set(registered))
    return {
        "arm": arm,
        "replay_id": replay_id,
        "first_model_signature": _membership_signature(registered, unregistered),
        "registered_images": sorted(registered),
        "unregistered_images": unregistered,
        "registration_attempt_order": [4, 5],
        "successful_registration_order": [4, 5],
        "secondary_metrics": [
            {
                "points": 1,
                "observations": 2,
                "mean_track_length": 2.0,
                "mean_reprojection_error_px": 0.5,
                "camera_intrinsics": {"focal": 100.0, "radial": 0.01},
            }
        ],
    }


def test_fixed_interleaved_schedule() -> None:
    schedule = _planned_replays()
    assert len(schedule) == 2 * ARM_COUNT == 20
    assert schedule[:4] == [
        ("auto", "replay-001"),
        ("single", "replay-001"),
        ("auto", "replay-002"),
        ("single", "replay-002"),
    ]
    assert schedule[-2:] == [("auto", "replay-010"), ("single", "replay-010")]
    assert len(set(schedule)) == len(schedule)
    with pytest.raises(ValueError, match="exactly 10"):
        _planned_replays(9)


def test_arms_differ_only_in_num_threads() -> None:
    base = [
        "colmap",
        "mapper",
        "--Mapper.multiple_models",
        "1",
        "--Mapper.random_seed",
        "20260921",
    ]
    auto = _thread_command(base, THREADS["auto"])
    single = _thread_command(base, THREADS["single"])
    assert base[3] == "1"
    assert auto[:-1] == single[:-1]
    assert auto[3] == single[3] == "0"
    assert auto[-7:-2] == single[-7:-2]
    assert auto[-6:-2] == [
        "--Mapper.init_image_id1",
        str(FORCED_PAIR[0]),
        "--Mapper.init_image_id2",
        str(FORCED_PAIR[1]),
    ]
    assert auto[-2:] == ["--Mapper.num_threads", "-1"]
    assert single[-2:] == ["--Mapper.num_threads", "1"]
    with pytest.raises(ValueError, match="-1 or 1"):
        _thread_command(base, 2)


def test_source_copy_and_sidecars_fail_closed(tmp_path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    for name in ("database.db", "database.db-wal", "database.db-shm"):
        (source / name).write_bytes(name.encode())
    expected = _artifact_manifest(source)
    working = tmp_path / "working"
    assert _copy_verified(source, working, expected) == expected
    (source / "database.db-wal").write_bytes(b"modified")
    with pytest.raises(ValueError, match="modified"):
        _copy_verified(source, tmp_path / "next", expected)
    (source / "database.db-wal").write_bytes(b"database.db-wal")
    (source / "database.db-shm").unlink()
    with pytest.raises(ValueError, match="modified"):
        _copy_verified(source, tmp_path / "next", expected)
    (source / "database.db-shm").write_bytes(b"database.db-shm")
    (source / "database.db-extra").write_bytes(b"unexpected")
    with pytest.raises(ValueError, match="unexpected SQLite sidecar"):
        _copy_verified(source, tmp_path / "next", expected)


def test_membership_not_size_defines_family_and_matches_historical_116() -> None:
    summaries = [
        _sample(arm, replay_id, ["a", "b"] if arm == "auto" else ["a", "c"])
        for arm, replay_id in _planned_replays()
    ]
    historical = {"#69_F2_116": ["a", "c"], "#67_B2_115": ["a", "b"]}
    analysis = _analyze(summaries, historical)
    assert len(analysis["arms"]["auto"]) == len(analysis["arms"]["single"]) == 1
    assert analysis["arms"]["auto"][0]["count"] == 10
    assert analysis["arms"]["single"][0]["count"] == 10
    assert (
        analysis["arms"]["auto"][0]["signature"]
        != analysis["arms"]["single"][0]["signature"]
    )
    assert analysis["arms"]["single"][0]["historical_equal"] == {
        "#69_F2_116": True,
        "#67_B2_115": False,
    }
    changed = copy.deepcopy(summaries)
    changed[1]["secondary_metrics"][0]["camera_intrinsics"]["focal"] = 101.0
    assert _analyze(changed, historical)["arms"]["single"][0][
        "numeric_distinct_values"
    ]["focal"] == [100.0, 101.0]
    with pytest.raises(ValueError, match="incomplete"):
        _analyze(summaries[:-1], historical)
    duplicated = copy.deepcopy(summaries)
    duplicated[2]["replay_id"] = duplicated[0]["replay_id"]
    with pytest.raises(ValueError, match="incomplete"):
        _analyze(duplicated, historical)


def test_registration_prefix_and_sequence_comparison() -> None:
    assert _common_prefix([[1, 2, 3], [1, 2, 4]]) == 2
    assert _common_prefix([[1, 2], [1, 2, 3]]) == 2
    assert _common_prefix([[1, 2], [1, 2]]) == 2
    with pytest.raises(ValueError, match="no registration"):
        _common_prefix([])


def test_historical_family_uses_label_and_exact_sparse_not_size_or_directory(
    tmp_path, monkeypatch
) -> None:
    b2 = [f"image-{index:03d}" for index in range(115)]
    f2 = [*b2, "image-115"]
    previous = {
        "replay_count": 20,
        "arms": {
            "P59": [
                {"family": f"P59-F{index}", "registered_images": f2}
                for index in range(1, 6)
            ]
        },
        "historical_memberships": {"#67_B2_115": b2, "#69_F2_116": f2},
    }
    frequency = {
        "families": [
            {"family": "F1", "model_sizes": [116], "replay_ids": ["wrong"]},
            {
                "family": "F2",
                "model_sizes": [116],
                "model_memberships": [f2],
                "replay_ids": ["replay-004"],
            },
        ]
    }
    for relative, payload in (
        ("forced-first-pair-v1/analysis/arm-comparison.json", previous),
        ("mapper-branch-frequency-v1/analysis/structural-families.json", frequency),
    ):
        path = tmp_path / relative
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(payload), encoding="utf-8")
    b2_path = tmp_path / "pre-mapper-handoff-v1/mapper-replays/B2/sparse/7/images.bin"
    f2_path = (
        tmp_path / "mapper-branch-frequency-v1/replays/replay-004/sparse/12/images.bin"
    )
    for path, names in ((b2_path, b2), (f2_path, f2)):
        path.parent.mkdir(parents=True)
        path.write_text("\n".join(names), encoding="utf-8")
    monkeypatch.setattr(
        experiment, "_read_model_images", lambda path: path.read_text().splitlines()
    )
    assert _historical(tmp_path)["#69_F2_116"] == f2
    assert _historical(tmp_path)["#67_B2_115"] == b2
    extra = b2_path.parent.parent / "9/images.bin"
    extra.parent.mkdir()
    extra.write_text("extra", encoding="utf-8")
    with pytest.raises(ValueError, match="exactly one historical sparse model"):
        _historical(tmp_path)
