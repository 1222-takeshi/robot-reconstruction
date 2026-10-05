from __future__ import annotations

import ast
import json
from argparse import Namespace
from pathlib import Path

import numpy as np
import pytest

from scripts import m10_common as common
from scripts import m10_da3_base as adapter
from scripts import m10_evaluate as evaluator


def test_precommit_identity_and_exact_separate_frame_membership():
    p = common.load_json(adapter.PROTOCOL)
    assert common.sha256_file(adapter.PROTOCOL) == adapter.PROTOCOL_SHA256
    frozen = common.load_json(common.FROZEN_PATH)
    for capture in ("capture-a", "capture-b"):
        ids = p["fixed_frame_indices"][capture]
        assert len(ids) == 32 and ids == sorted(set(ids))
        assert (
            ids
            == frozen["captures"][capture]["view_selection"]["tiers"]["medium"][
                "frame_indices"
            ]
        )
    assert (
        p["fixed_frame_indices"]["capture-a"] != p["fixed_frame_indices"]["capture-b"]
    )
    assert p["export"]["scale_class"].startswith("ARBITRARY_SCALE")
    assert p["preprocessing"]["expected_network_input_hw"] == [378, 504]
    for name, digest in p["frozen_hashes"].items():
        assert common.sha256_file(adapter.ROOT / name) == digest


def test_wrong_tier_and_checkpoint_fail_closed(tmp_path):
    with pytest.raises(ValueError, match="medium"):
        adapter.image_paths("capture-a", "large", tmp_path)
    with pytest.raises(ValueError, match="missing checkpoint"):
        adapter.checkpoint_provenance(tmp_path / "model.safetensors")
    wrong = tmp_path / "model.safetensors"
    wrong.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="SHA-256"):
        adapter.checkpoint_provenance(wrong)


def test_integer_pixel_unprojection_and_cv_pose_conversion():
    depth = np.ones((1, 1, 2), np.float32)
    ext = np.eye(4)[None]
    ext[0, 0, 3] = -2
    points, _ = adapter.official_world_points(
        depth, np.eye(3)[None], ext, np.full_like(depth, 2)
    )
    assert np.allclose(points, [[2, 0, 1], [3, 0, 1]])
    pose = np.linalg.inv(adapter.homogeneous(ext)) @ adapter.AXIS
    assert np.allclose(pose[0, :3, 3], [2, 0, 0])
    assert np.allclose(pose[0, :3, 2], [0, 0, -1])
    with pytest.raises(ValueError, match="extrinsics"):
        adapter.homogeneous(np.zeros((1, 3, 3)))


def test_local_geometry_filter_equivalent_to_pinned_official_source():
    source = Path(
        "/home/mtake/.local/src/depth-anything-3/src/depth_anything_3/utils/export/glb.py"
    )
    if not source.exists():
        pytest.skip("optional pinned upstream clone unavailable")
    tree = ast.parse(source.read_text())
    names = {
        "_as_homogeneous44",
        "get_conf_thresh",
        "set_sky_depth",
        "_depths_to_world_points_with_colors",
    }
    namespace = {"np": np}
    module = ast.Module(
        body=[
            ast.ImportFrom(
                module="__future__", names=[ast.alias(name="annotations")], level=0
            )
        ]
        + [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names],
        type_ignores=[],
    )
    exec(compile(ast.fix_missing_locations(module), str(source), "exec"), namespace)  # noqa: S102 - execute pinned helper AST only
    rng = np.random.default_rng(0)
    depth = rng.uniform(1, 4, (2, 3, 4)).astype(np.float32)
    confidence = rng.uniform(1, 3, depth.shape).astype(np.float32)
    prediction = Namespace(depth=depth.copy(), conf=confidence)
    threshold = namespace["get_conf_thresh"](prediction, None, 1.05, 40, 90)
    ext = np.tile(np.eye(4), (2, 1, 1))
    ext[1, 0, 3] = 1
    intrinsic = np.tile(np.eye(3), (2, 1, 1))
    expected, _ = namespace["_depths_to_world_points_with_colors"](
        depth,
        intrinsic,
        ext,
        np.zeros((*depth.shape, 3), np.uint8),
        confidence,
        threshold,
    )
    actual, actual_threshold = adapter.official_world_points(
        depth, intrinsic, ext, confidence
    )
    assert actual_threshold == threshold and np.array_equal(actual, expected)
    sky = np.zeros_like(depth, dtype=bool)
    sky[0, 0, 0] = True
    namespace["set_sky_depth"](prediction, sky, 98)
    threshold = namespace["get_conf_thresh"](prediction, sky, 1.05, 40, 90)
    expected, _ = namespace["_depths_to_world_points_with_colors"](
        prediction.depth,
        intrinsic,
        ext,
        np.zeros((*depth.shape, 3), np.uint8),
        confidence,
        threshold,
    )
    actual, _ = adapter.official_world_points(depth, intrinsic, ext, confidence, sky)
    assert np.array_equal(actual, expected)


def test_failure_evidence_preserved_without_overwrite(tmp_path):
    args = Namespace(capture="capture-a", tier="medium", role="primary", checkpoint="x")
    adapter.write_failure(tmp_path, args, RuntimeError("CUDA out of memory"))
    adapter.write_failure(tmp_path, args, ImportError("missing runtime"))
    files = list(tmp_path.glob("failure-*.json"))
    assert len(files) == 2
    assert {json.loads(p.read_text())["error_type"] for p in files} == {
        "RuntimeError",
        "ImportError",
    }


def test_gpu_monitor_error_fails_closed(monkeypatch):
    m = adapter.GpuMonitor()
    monkeypatch.setattr(
        adapter.subprocess,
        "check_output",
        lambda *a, **kw: (_ for _ in ()).throw(OSError("nvidia-smi unavailable")),
    )
    m._sample()
    with pytest.raises(RuntimeError, match="monitoring failed"):
        m.require_sample()


def test_candidate_handoff_remains_arbitrary_and_requires_contract_model_hash(tmp_path):
    frozen = common.load_json(common.FROZEN_PATH)
    cap = frozen["captures"]["capture-a"]
    manifest = {
        "contract_version": "m10-candidate-v1",
        "candidate_id": "A-candidate/da3-base/m10-05/medium/primary",
        "capture": {
            "key": "capture-a",
            **{k: cap[k] for k in ("label", "session_uuid", "package_digest_sha256")},
        },
        "input": {
            "tier": "medium",
            "frame_indices": cap["view_selection"]["tiers"]["medium"]["frame_indices"],
        },
        "method": {
            "name": "da3-base",
            "version": "0.12b",
            "commit": adapter.UPSTREAM_COMMIT,
        },
        "model": {
            "checkpoint": "model.safetensors",
            "revision_sha256": adapter.CHECKPOINT_SHA256,
            "license": "Apache-2.0",
        },
        "command": "synthetic",
        "seed": 0,
        "environment": {},
        "status": "COMPLETED",
        "scale_class": "ARBITRARY_SCALE",
        "coordinate_frame": "CANDIDATE_LOCAL",
        "runtime": {k: {"unavailable": "synthetic"} for k in evaluator.RUNTIME},
        "artifacts": {k: {"unavailable": "synthetic"} for k in evaluator.ARTIFACTS},
        "registered_frame_indices": cap["view_selection"]["tiers"]["medium"][
            "frame_indices"
        ],
        "notes": "synthetic",
    }
    manifest["artifacts"]["camera_poses"] = {"path": "poses.jsonl", "sha256": "0" * 64}
    evaluator.validate_candidate(manifest, frozen)
    manifest["capture"]["key"] = "capture-b"
    with pytest.raises(ValueError, match="capture"):
        evaluator.validate_candidate(manifest, frozen)


def test_reproducibility_byte_identity_and_shape_failure(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    for root in (a, b):
        for name in ("depth.npy", "confidence.npy"):
            np.save(root / name, np.ones((1, 1, 2), np.float32))
        np.save(root / "extrinsics_w2c.npy", np.eye(4)[None])
        np.save(root / "intrinsics.npy", np.eye(3)[None])
        (root / "dense.ply").write_bytes(b"test")
        (root / "poses.jsonl").write_text("test")
    assert adapter.compare_native(a, b)["byte_identical"]
    np.save(b / "depth.npy", np.ones((1, 2, 2), np.float32))
    assert not adapter.compare_native(a, b)["equivalent"]
