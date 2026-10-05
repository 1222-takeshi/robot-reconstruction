from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pytest

from scripts import m10_colmap as c
from scripts import m10_common as common
from scripts import m10_evaluate as evaluator


def test_qvec_scalar_first_and_m10_axis_conversion():
    pose = c.colmap_pose_to_m10([1, 0, 0, 0], [1, 2, 3])
    np.testing.assert_allclose(pose[:3, 3], [-1, -2, -3])
    np.testing.assert_allclose(pose[:3, 1], [0, -1, 0])


def test_images_text_parser_and_registered_mapping(tmp_path):
    text = "1 1 0 0 0 0 0 0 1 000007.jpg\n0 0 -1\n"
    path = tmp_path / "images.txt"
    path.write_text(text)
    parsed = c.parse_images_text(path)
    assert parsed[1]["qvec"] == [1.0, 0.0, 0.0, 0.0]
    assert c.registered_mapping(parsed, [7, 8]) == {7: parsed[1]}


def test_parser_rejects_duplicate_ids(tmp_path):
    path = tmp_path / "images.txt"
    path.write_text("1 1 0 0 0 0 0 0 1 a.jpg\n\n1 1 0 0 0 0 0 0 1 b.jpg\n\n")
    with pytest.raises(ValueError, match="duplicate"):
        c.parse_images_text(path)


def test_model_selection_is_registered_then_lowest_index():
    chosen = c.select_model(
        [
            {"index": 3, "registered_count": 4},
            {"index": 2, "registered_count": 4},
            {"index": 1, "registered_count": 3},
        ]
    )
    assert chosen["index"] == 2


def test_sparse_prerequisite_requires_normal_exit_count_and_noncollinear():
    ok, reason = c.sparse_prerequisite(
        mapper_exit=0,
        registered_count=58,
        tier_count=64,
        centres=np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0.1]]),
    )
    assert ok and reason == "OK"
    ok, reason = c.sparse_prerequisite(
        mapper_exit=0, registered_count=1, tier_count=2, centres=np.eye(3)
    )
    assert not ok and reason == "SPARSE_PREREQUISITE"


def test_database_schema_requires_fresh_pinned_version(tmp_path):
    db = tmp_path / "database.db"
    with sqlite3.connect(db) as con:
        con.execute("PRAGMA user_version=4000100")
        for name in (
            "cameras",
            "images",
            "keypoints",
            "descriptors",
            "matches",
            "two_view_geometries",
            "rigs",
            "frames",
        ):
            columns = {
                "cameras": "camera_id INTEGER,model INTEGER,width INTEGER,height INTEGER,params BLOB",
                "images": "image_id INTEGER,name TEXT,camera_id INTEGER",
                "frames": "frame_id INTEGER,rig_id INTEGER",
                "two_view_geometries": "pair_id INTEGER,rows INTEGER,cols INTEGER,data BLOB,F BLOB,E BLOB,H BLOB,qvec BLOB,tvec BLOB",
            }.get(name, "id INTEGER")
            con.execute(f"CREATE TABLE {name}({columns})")
    assert c.database_schema(db)["user_version"] == 4000100


def test_failure_is_durable(tmp_path):
    path = c.write_failure(
        tmp_path / "run",
        status="FAILED",
        category="SPARSE_PREREQUISITE",
        error="few views",
    )
    assert json.loads(path.read_text())["terminal"] is True


def test_ledger_refuses_duplicate(tmp_path):
    ledger = tmp_path / "ledger.json"
    c.reserve_ledger(ledger, "capture-a/large")
    with pytest.raises(RuntimeError, match="duplicate"):
        c.reserve_ledger(ledger, "capture-a/large")


def test_exact_tiers_both_captures_and_camera_config():
    frozen = common.load_json(common.FROZEN_PATH)
    for capture in ("capture-a", "capture-b"):
        for tier, size in c.TIER_FRAMES.items():
            indices = c.tier_indices(frozen, capture, tier)
            assert len(indices) == size and indices == sorted(set(indices))
            common.check_tier_indices(frozen, capture, tier, indices)
    cfg = c.protocol_config()
    assert cfg["camera"]["model"] == "SIMPLE_RADIAL"
    assert cfg["camera"]["single_camera"] is True
    assert cfg["seed"] == 0
    assert set(cfg["settings"]) == {
        "feature_extractor",
        "exhaustive_matcher",
        "mapper",
        "image_undistorter",
        "patch_match_stereo",
        "stereo_fusion",
    }
    for path, digest in cfg["frozen_hashes"].items():
        assert common.sha256_file(common.ROOT / path) == digest


def test_wrong_protocol_hash_fails_closed(tmp_path):
    path = tmp_path / "changed.json"
    path.write_text("{}")
    with pytest.raises(ValueError, match="changed"):
        c.protocol_config(path)


def test_pose_conversion_nontrivial_rotation():
    q = [2**-0.5, 0, 0, 2**-0.5]
    pose = c.colmap_pose_to_m10(q, [1, 2, 3])
    r = c.qvec_to_rotation(q)
    np.testing.assert_allclose(r @ pose[:3, 3] + [1, 2, 3], 0, atol=1e-12)
    np.testing.assert_allclose(pose[:3, :3] @ c.AXIS[:3, :3], r.T, atol=1e-12)
    with pytest.raises(ValueError):
        c.qvec_to_rotation([2, 0, 0, 0])


def test_foreign_registered_frames_and_empty_observation_lines(tmp_path):
    path = tmp_path / "images.txt"
    path.write_text("1 1 0 0 0 0 0 0 1 000007.jpg\n\n2 1 0 0 0 1 0 0 1 000008.jpg\n\n")
    rows = c.parse_images_text(path)
    assert len(rows) == 2
    with pytest.raises(ValueError, match="outside"):
        c.registered_mapping(rows, [7])


def test_failed_candidate_contract_and_ab_separation(tmp_path):
    frozen = common.load_json(common.FROZEN_PATH)
    candidate = c.build_candidate(
        capture=frozen["captures"]["capture-a"],
        capture_key="capture-a",
        tier="large",
        variant="primary",
        run_dir=tmp_path,
        registered=[],
        status="FAILED",
    )
    evaluator.validate_candidate(candidate, frozen)
    assert candidate["scale_class"] == "ARBITRARY_SCALE"
    assert candidate["coordinate_frame"] == "CANDIDATE_LOCAL"
    candidate["capture"]["key"] = "capture-b"
    with pytest.raises(common.ContractError):
        evaluator.validate_candidate(candidate, frozen)


def test_resource_stop_is_saved_and_cannot_be_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "BASE", tmp_path)
    monkeypatch.setattr(c, "gpu_used_mib", lambda: 11777.0)
    log = tmp_path / "stage.log"
    with pytest.raises(c.StageFailure) as exc:
        c.run_stage(
            [sys.executable, "-c", "import time;time.sleep(10)"],
            cwd=tmp_path,
            timeout_s=60,
            log=log,
        )
    assert exc.value.status == "SAFETY_LIMIT"
    evidence = json.loads(log.with_suffix(".json").read_text())
    assert evidence["peak_gpu_total_mib"] == 11777
    digest = common.sha256_file(log)
    with pytest.raises(FileExistsError):
        c.run_stage([sys.executable, "-c", "pass"], cwd=tmp_path, timeout_s=60, log=log)
    assert common.sha256_file(log) == digest


def test_oom_preserves_error_and_failure_file_is_immutable(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "BASE", tmp_path)
    monkeypatch.setattr(c, "gpu_used_mib", lambda: 100.0)
    with pytest.raises(c.StageFailure) as exc:
        c.run_stage(
            [sys.executable, "-c", 'import sys;print("out of memory");sys.exit(1)'],
            cwd=tmp_path,
            timeout_s=60,
            log=tmp_path / "oom.log",
        )
    assert exc.value.status == "OOM"
    c.write_failure(tmp_path, status="OOM", category="OOM", error="preserved")
    with pytest.raises(RuntimeError, match="immutable"):
        c.write_failure(tmp_path, status="FAILED", category="ERROR", error="overwrite")


def _comparison_fixture(
    path: Path, centres: np.ndarray, points: np.ndarray, *, shift_error=0.0
):
    path.mkdir()
    run = {
        "status": "COMPLETED",
        "category": "OK",
        "registered_frame_indices": [0, 1, 2, 3],
        "provenance": {"protocol_sha256": c.PROTOCOL_SHA256},
        "statistics": {
            "sparse_point_count": 100,
            "mean_reprojection_error_px": 0.2 + shift_error,
        },
    }
    (path / "run.json").write_text(json.dumps(run))
    poses = []
    for i, centre in enumerate(centres):
        pose = np.eye(4)
        pose[:3, 3] = centre
        poses.append(json.dumps({"frame_index": i, "camera_to_world": pose.tolist()}))
    (path / "poses.jsonl").write_text("\n".join(poses) + "\n")
    header = f"ply\nformat ascii 1.0\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n"
    (path / "fused.ply").write_text(
        header + "\n".join(" ".join(map(str, row)) for row in points) + "\n"
    )
    (path / "sparse_points.ply").write_bytes((path / "fused.ply").read_bytes())


def test_numeric_repro_similarity_is_diagnostic_and_all_tolerances_applied(tmp_path):
    centres = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1.0]])
    points = np.array([[0.12, 0.14, 0.2], [0.3, 0.5, 0.9], [0.7, 0.3, 0.2]])
    a = tmp_path / "a"
    b = tmp_path / "b"
    _comparison_fixture(a, centres, points)
    _comparison_fixture(b, 2 * centres + 3, 2 * points + 3)
    before = common.sha256_file(b / "poses.jsonl")
    result = c.compare_runs(a, b)
    assert result["equivalent"] and not result["byte_identical"]
    assert result["measurements"]["dense_occupancy_jaccard"] == 1.0
    assert common.sha256_file(b / "poses.jsonl") == before
    run = json.loads((b / "run.json").read_text())
    run["statistics"]["sparse_point_count"] = 103
    (b / "run.json").write_text(json.dumps(run))
    assert not c.compare_runs(a, b)["equivalent"]


def test_missing_native_artifact_repro_fails(tmp_path):
    centres = np.eye(4, 3)
    points = np.array([[0.12, 0.14, 0.2]])
    a = tmp_path / "a"
    b = tmp_path / "b"
    _comparison_fixture(a, centres, points)
    _comparison_fixture(b, centres, points)
    (b / "fused.ply").unlink()
    with pytest.raises((FileNotFoundError, ValueError)):
        c.compare_runs(a, b)


def test_empty_registered_failure_compares_available_statistics(tmp_path):
    a = tmp_path / "a"
    b = tmp_path / "b"
    a.mkdir()
    b.mkdir()
    record = {
        "status": "FAILED",
        "category": "SPARSE_PREREQUISITE",
        "registered_frame_indices": [],
        "provenance": {"protocol_sha256": c.PROTOCOL_SHA256},
        "statistics": {
            "sparse_point_count": 0,
            "mean_reprojection_error_px": {"unavailable": "no model"},
        },
    }
    for directory in (a, b):
        (directory / "run.json").write_text(json.dumps(record))
    assert c.compare_runs(a, b)["equivalent"]
    record["statistics"]["sparse_point_count"] = 7
    (b / "run.json").write_text(json.dumps(record))
    assert not c.compare_runs(a, b)["equivalent"]


def test_sparse_collinearity_and_90_percent_boundary():
    assert not c.sparse_prerequisite(
        mapper_exit=0, registered_count=57, tier_count=64, centres=np.eye(3)
    )[0]


def test_monitor_error_still_has_terminal_receipt(tmp_path, monkeypatch):
    monkeypatch.setattr(c, "BASE", tmp_path)

    def fail_gpu():
        raise OSError("GPU monitoring unavailable")

    monkeypatch.setattr(c, "gpu_used_mib", fail_gpu)
    with pytest.raises(c.StageFailure) as exc:
        c.run_stage(
            [sys.executable, "-c", "import time;time.sleep(5)"],
            cwd=tmp_path,
            timeout_s=60,
            log=tmp_path / "monitor.log",
        )
    assert exc.value.category == "MONITOR_ERROR"
    rec = json.loads((tmp_path / "monitor.json").read_text())
    assert rec["status"] == "ERROR" and "unavailable" in rec["monitor_error"]


def test_mechanical_tier_requires_both_and_refuses_safety(tmp_path):
    for cap in ("capture-a", "capture-b"):
        directory = tmp_path / f"large-{cap}"
        directory.mkdir()
        c.immutable_json(
            directory / "terminal.json",
            {"status": "SUCCESS", "capture": cap, "tier": "large"},
        )
    assert c.selected_tier_from_saved_records(tmp_path) == "large"
    (tmp_path / "large-capture-b/terminal.json").write_text(
        json.dumps({"status": "SAFETY_LIMIT", "capture": "capture-b", "tier": "large"})
    )
    with pytest.raises(ValueError, match="stop condition"):
        c.selected_tier_from_saved_records(tmp_path)


def test_existing_attempt_refusal_does_not_add_failure(tmp_path):
    assert c.main(["preflight", "--out", str(tmp_path)]) == 1
    assert not (tmp_path / "failure.json").exists()


def test_authorized_attempt_routing_preserves_attempt_zero():
    assert c.PREFLIGHT == c.BASE / "attempt-1/preflight"
    assert c.PREFLIGHT != c.BASE / "preflight"
    assert c.protocol_config()["resources"]["fallback"].endswith(
        "No fallback after canonical starts."
    )


def test_subprocess_paths_are_absolute_independent_of_child_cwd():
    relative = Path("results/m10/colmap-m10-07/preflight/synthetic/database.db")
    command = c.stage_command(
        c.protocol_config(), "database_creator", database_path=relative
    )
    assert command[command.index("--database_path") + 1] == str(relative.resolve())
    assert Path(command[-1]).is_absolute()


def test_help_provenance_includes_stderr_without_timestamp_instability():
    a = b"I20261005 timestamped version\n  --database_path arg\n"
    b = b"I20261006 changed timestamp\n  --database_path arg\n"
    assert c.help_signature(b"", a) == c.help_signature(b"", b)
    assert c.help_signature(b"", a) != common.sha256_bytes(b"")
    with pytest.raises(ValueError, match="missing"):
        c.help_signature(b"", b"")
    assert not c.sparse_prerequisite(
        mapper_exit=0,
        registered_count=64,
        tier_count=64,
        centres=np.array([[0, 0, 0], [1, 0, 0], [2, 0, 0]]),
    )[0]
