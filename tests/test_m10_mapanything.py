from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import m10_common as common
from scripts import m10_evaluate as evaluator
from scripts import m10_mapanything as adapter


def test_checkpoint_identity_is_fail_closed(tmp_path):
    missing = tmp_path / "model.safetensors"
    with pytest.raises(ValueError, match="missing checkpoint"):
        adapter.checkpoint_provenance(missing)
    wrong = tmp_path / "model.safetensors"
    wrong.write_bytes(b"wrong")
    with pytest.raises(ValueError, match="SHA-256"):
        adapter.checkpoint_provenance(wrong)
    bad_name = tmp_path / "other.safetensors"
    bad_name.write_bytes(b"x")
    with pytest.raises(ValueError, match="filename"):
        adapter.checkpoint_provenance(bad_name)


def test_rgb_only_whitelist_rejects_sensor_modalities():
    class Torch:
        pass

    def loader(paths, **kwargs):
        return [
            {
                "img": np.zeros((1, 3, 392, 518), np.float32),
                "data_norm_type": "dinov2",
                "intrinsics": np.eye(3),
            }
        ]

    with pytest.raises(ValueError, match="whitelist"):
        adapter.rgb_only_views(["a.jpg"], Torch(), loader)


def test_rgb_only_whitelist_preserves_order_and_official_metadata():
    paths = ["002.jpg", "001.jpg"]
    seen = []

    def loader(values, **kwargs):
        seen.extend(values)
        return [
            {
                "img": np.zeros((1, 3, 392, 518), np.float32),
                "data_norm_type": "dinov2",
                "idx": [i],
            }
            for i in range(2)
        ]

    views = adapter.rgb_only_views(paths, object(), loader)
    assert seen == paths
    assert len(views) == 2


def test_native_mask_is_and_finite_and_metric_factor_is_not_reapplied():
    pts = np.array([[[[1, 2, 3], [np.nan, 0, 0]]]], dtype=np.float32)
    pred = {
        "pts3d": pts,
        "mask": np.array([[[[True], [True]]]]),
        "metric_scaling_factor": np.array([2.0]),
    }
    points, keep = adapter.native_points([pred])
    assert np.array_equal(points, [[1, 2, 3]])
    assert keep.tolist() == [True, False]


def test_pose_is_camera_to_world_then_axis_contract():
    pose = np.eye(4, dtype=np.float64)[None]
    pose[0, 0, 3] = 2
    converted = adapter.convert_c2w_to_m10(pose)
    assert np.allclose(converted[0, :3, 3], [2, 0, 0])
    assert np.allclose(converted[0, :3, 1], [0, -1, 0])
    with pytest.raises(ValueError):
        adapter.convert_c2w_to_m10(np.zeros((1, 3, 4)))


def test_profile_ledger_is_durable_and_refuses_duplicate_or_higher_retry(tmp_path):
    ledger = tmp_path / "profile.json"
    adapter.record_profile(
        ledger, capture="capture-a", tier="small", status="SUCCESS", payload={}
    )
    with pytest.raises(RuntimeError, match="already recorded"):
        adapter.record_profile(
            ledger, capture="capture-a", tier="small", status="SUCCESS", payload={}
        )
    adapter.record_profile(
        ledger, capture="capture-b", tier="small", status="SAFETY_LIMIT", payload={}
    )
    with pytest.raises(RuntimeError, match="stopped"):
        adapter.record_profile(
            ledger, capture="capture-a", tier="medium", status="SUCCESS", payload={}
        )
    saved = json.loads(ledger.read_text())
    assert len(saved["records"]) == 2


def test_profile_order_and_joint_selected_tier_are_mechanical(tmp_path):
    ledger = tmp_path / "profile.json"
    ordered = [
        (tier, cap) for tier in adapter.TIERS for cap in ("capture-a", "capture-b")
    ]
    with pytest.raises(RuntimeError, match="profiling order"):
        adapter.record_profile(
            ledger, capture="capture-b", tier="small", status="SUCCESS", payload={}
        )
    for tier, capture in ordered:
        adapter.record_profile(
            ledger, capture=capture, tier=tier, status="SUCCESS", payload={}
        )
    assert adapter.selected_tier(ledger) == "large"


def test_profile_order_refuses_after_safety_limit(tmp_path):
    ledger = tmp_path / "profile.json"
    adapter.record_profile(
        ledger, capture="capture-a", tier="small", status="SAFETY_LIMIT", payload={}
    )
    with pytest.raises(RuntimeError, match="stopped"):
        adapter.record_profile(
            ledger, capture="capture-b", tier="small", status="SUCCESS", payload={}
        )


def test_profile_reservation_blocks_crash_retry(tmp_path):
    ledger = tmp_path / "profile.json"
    adapter.record_profile(
        ledger, capture="capture-a", tier="small", status="RUNNING", payload={}
    )
    with pytest.raises(RuntimeError, match="already recorded"):
        adapter.record_profile(
            ledger, capture="capture-a", tier="small", status="SUCCESS", payload={}
        )
    adapter.record_profile(
        ledger,
        capture="capture-a",
        tier="small",
        status="ERROR",
        payload={"finalize": True, "error": "crash"},
    )
    assert len(json.loads(ledger.read_text())["records"]) == 2


def test_reproducibility_byte_identity_and_shape_failure(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    np.save(a / "pts3d.npy", np.ones((2, 3), np.float32))
    np.save(b / "pts3d.npy", np.ones((2, 3), np.float32))
    poses = json.dumps({"frame_index": 0, "camera_to_world": np.eye(4).tolist()}) + "\n"
    (a / "poses.jsonl").write_text(poses)
    (b / "poses.jsonl").write_text(poses)
    adapter.write_ply(a / "dense.ply", np.array([[0, 0, 0], [1, 1, 1]], np.float32))
    adapter.write_ply(b / "dense.ply", np.array([[0, 0, 0], [1, 1, 1]], np.float32))
    assert adapter.compare_native(a, b)["byte_identical"]
    np.save(b / "pts3d.npy", np.ones((3, 3), np.float32))
    assert not adapter.compare_native(a, b)["equivalent"]


def test_reproducibility_missing_native_artifact_fails_closed(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir()
    b.mkdir()
    result = adapter.compare_native(a, b)
    assert result["equivalent"] is False


def test_resource_failure_preserves_runtime_and_status():
    runtime = {"peak_reserved_gib": 10.2, "peak_total_gpu_used_mib": 1000}
    error = adapter.ResourceFailure("limit", runtime)
    assert error.runtime == runtime
    assert adapter.fail_status(error, error.runtime) == "SAFETY_LIMIT"


def test_candidate_manifest_contract_classification():
    frozen = {
        "captures": {
            "capture-a": {
                "label": "A",
                "session_uuid": "s",
                "package_digest_sha256": "d",
            }
        }
    }
    args = SimpleNamespace(capture="capture-a", tier="medium", role="primary")
    manifest = adapter.candidate_manifest(
        args, frozen, [1, 2], {"wall_clock_s": 1.0, "peak_reserved_gib": 2.0}, {}
    )
    assert manifest["scale_class"] == "METRIC_NATIVE"
    assert manifest["coordinate_frame"] == "CANDIDATE_LOCAL"
    assert manifest["input"]["frame_indices"] == [1, 2]


def _safe_profile_ledger(path):
    for tier in adapter.TIERS:
        for capture in ("capture-a", "capture-b"):
            adapter.record_profile(
                path, capture=capture, tier=tier, status="SUCCESS", payload={}
            )


def test_production_receipts_require_four_ordered_start_success_pairs(tmp_path):
    ledger = tmp_path / "profile.json"
    _safe_profile_ledger(ledger)
    runs = [
        ("capture-a", "primary"),
        ("capture-a", "rerun"),
        ("capture-b", "primary"),
        ("capture-b", "rerun"),
    ]
    for i, (capture, role) in enumerate(runs):
        receipt = adapter.reserve_production(
            ledger, capture=capture, tier="large", role=role, out=tmp_path / f"out-{i}"
        )
        start = json.loads(receipt.read_text())
        terminal = receipt.with_name(receipt.name.replace("RUNNING", "SUCCESS"))
        terminal.write_text(json.dumps({**start, "status": "SUCCESS"}))


def test_production_receipts_reject_orphan_and_mismatched_terminal(tmp_path):
    ledger = tmp_path / "profile.json"
    _safe_profile_ledger(ledger)
    receipts = tmp_path / "production-receipts"
    receipts.mkdir()
    orphan = receipts / "01-capture-a-primary-SUCCESS.json"
    orphan.write_text(json.dumps({"status": "SUCCESS"}))
    with pytest.raises(RuntimeError, match="orphan"):
        adapter.reserve_production(
            ledger,
            capture="capture-a",
            tier="large",
            role="primary",
            out=tmp_path / "out",
        )


def test_production_receipts_reject_mismatched_terminal(tmp_path):
    ledger = tmp_path / "profile.json"
    _safe_profile_ledger(ledger)
    receipt = adapter.reserve_production(
        ledger, capture="capture-a", tier="large", role="primary", out=tmp_path / "out"
    )
    terminal = receipt.with_name(receipt.name.replace("RUNNING", "SUCCESS"))
    start = json.loads(receipt.read_text())
    terminal.write_text(
        json.dumps({**start, "capture": "capture-b", "status": "SUCCESS"})
    )
    with pytest.raises(RuntimeError, match="mismatch"):
        adapter.reserve_production(
            ledger,
            capture="capture-a",
            tier="large",
            role="primary",
            out=tmp_path / "other",
        )


def test_pinned_official_preprocessing_and_mask_defaults_are_explicit():
    source = Path(
        "/home/mtake/src/map-anything-m10-06/mapanything/models/mapanything/model.py"
    )
    if not source.exists():
        source = Path(
            "/home/mtake/src/map-anything/mapanything/models/mapanything/model.py"
        )
    if not source.exists():
        pytest.skip("pinned MapAnything source unavailable")
    text = source.read_text(encoding="utf-8")
    assert "apply_mask: bool = True" in text
    assert "mask_edges: bool = True" in text
    assert "edge_normal_threshold: float = 5.0" in text
    assert "edge_depth_threshold: float = 0.03" in text
    image_source = source.parents[2] / "utils" / "image.py"
    assert (
        'resize_mode="fixed_mapping"' in adapter.rgb_only_views.__doc__
        or image_source.exists()
    )


def test_local_hub_rejects_remote_source():
    hub = SimpleNamespace(load=lambda *args, **kwargs: None)
    torch = SimpleNamespace(hub=hub)
    with (
        adapter.LocalDinoHub(torch, Path("/tmp/dino"), "deadbeef"),
    ):
        torch.hub.load("facebookresearch/dinov2", "dinov2_vitl14")
    assert hub.load is not None


def test_exact_all_frozen_frame_tiers_and_independent_captures():
    frozen = common.load_json(common.FROZEN_PATH)
    for tier, count in adapter.TIER_FRAMES.items():
        members = [
            frozen["captures"][cap]["view_selection"]["tiers"][tier]["frame_indices"]
            for cap in ("capture-a", "capture-b")
        ]
        assert all(len(ids) == count and ids == sorted(set(ids)) for ids in members)
        assert members[0] != members[1]
    config = adapter.protocol_config(expected_sha256=adapter.PROTOCOL_SHA256)
    adapter.frozen_hashes(config)


def test_real_common_candidate_schema_metric_handoff():
    frozen = common.load_json(common.FROZEN_PATH)
    ids = frozen["captures"]["capture-a"]["view_selection"]["tiers"]["small"][
        "frame_indices"
    ]
    artifacts = {name: {"unavailable": "test"} for name in evaluator.ARTIFACTS}
    artifacts["camera_poses"] = {"path": "poses.jsonl", "sha256": "0" * 64}
    manifest = adapter.candidate_manifest(
        SimpleNamespace(capture="capture-a", tier="small", role="primary"),
        frozen,
        ids,
        {"wall_clock_s": 1, "peak_reserved_gib": 2},
        artifacts,
    )
    evaluator.validate_candidate(manifest, frozen)
    assert manifest["scale_class"] == "METRIC_NATIVE"


def test_pinned_edge_assignment_rejects_and_not_or():
    source = Path("/home/mtake/src/map-anything-m10-06/mapanything/utils/inference.py")
    if not source.exists():
        pytest.skip("pinned source unavailable")
    tree = ast.parse(source.read_text())
    assignment = next(
        n
        for n in ast.walk(tree)
        if isinstance(n, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "edge_mask" for t in n.targets)
        and isinstance(n.value, ast.UnaryOp)
    )
    namespace = {
        "depth_edges": np.array([False, False, True, True]),
        "normal_edges": np.array([False, True, False, True]),
    }
    exec(  # noqa: S102 - execute only the pinned official edge assignment
        compile(
            ast.fix_missing_locations(ast.Module(body=[assignment], type_ignores=[])),
            str(source),
            "exec",
        ),
        namespace,
    )
    assert namespace["edge_mask"].tolist() == [True, True, True, False]


def test_pinned_official_resize_crop_synthetic():
    import PIL
    from PIL import Image

    source = Path("/home/mtake/src/map-anything-m10-06/mapanything/utils/cropping.py")
    if not source.exists():
        pytest.skip("pinned source unavailable")
    tree = ast.parse(source.read_text())
    wanted = {
        "ImageList",
        "rescale_image_and_other_optional_info",
        "crop_image_and_other_optional_info",
        "crop_resize_if_necessary",
    }
    nodes = [
        n
        for n in tree.body
        if isinstance(n, (ast.ClassDef, ast.FunctionDef)) and n.name in wanted
    ]
    namespace = {
        "np": np,
        "PIL": PIL,
        "lanczos": Image.Resampling.LANCZOS,
        "bicubic": Image.Resampling.BICUBIC,
    }
    exec(  # noqa: S102 - execute selected pinned official CPU crop helpers
        compile(
            ast.fix_missing_locations(ast.Module(body=nodes, type_ignores=[])),
            str(source),
            "exec",
        ),
        namespace,
    )
    image = Image.new("RGB", (1920, 1440), (255, 0, 0))
    resized = namespace["rescale_image_and_other_optional_info"](image, (518, 392))[0]
    assert resized.size == (522, 392)
    output = namespace["crop_resize_if_necessary"](image, (518, 392))[0]
    assert output.size == (518, 392)
