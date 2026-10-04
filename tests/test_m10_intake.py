from __future__ import annotations

import json
import stat

import numpy as np
import pytest
from m10_fixtures import UUIDS, make_world

from scripts import m10_common as common
from scripts import m10_intake


@pytest.fixture
def world(tmp_path, monkeypatch):
    return make_world(tmp_path, monkeypatch)


def _run(world, write=True):
    return m10_intake.run(
        world["capture_dir"], world["out_root"], world["frozen"], write
    )


def test_identity_and_digest_must_match_frozen(world):
    config = common.load_config()
    config["captures"]["capture-a"]["package_digest_sha256"] = "0" * 64
    with pytest.raises(common.ContractError, match="digest"):
        common.capture_by_identity(
            config,
            UUIDS["capture-a"],
            world["config"]["captures"]["capture-a"]["package_digest_sha256"],
        )
    with pytest.raises(common.ContractError, match="not a frozen"):
        common.capture_by_identity(config, "unknown", "0" * 64)


def test_missing_capture_stops_without_substitutes(world):
    package = world["capture_dir"] / f"{UUIDS['capture-b']}.rrcapture"
    package.rename(package.with_name("moved"))
    with pytest.raises(common.ContractError, match="capture-b missing"):
        _run(world)


def test_canonical_copy_is_byte_identical_readonly_and_source_untouched(world):
    source = world["capture_dir"] / f"{UUIDS['capture-a']}.rrcapture"
    before = {p: common.sha256_file(p) for p in source.rglob("*") if p.is_file()}
    _run(world)
    after = {p: common.sha256_file(p) for p in source.rglob("*") if p.is_file()}
    assert before == after
    dataset = world["out_root"] / "capture-a"
    manifest = json.loads((dataset / "manifest.json").read_text())
    checksums = (source / "checksums.sha256").read_text().splitlines()
    listed = {line.split("  ")[1]: line.split("  ")[0] for line in checksums}
    assert manifest["files"]
    for relative, info in manifest["files"].items():
        copied = dataset / relative
        if not relative.startswith(("rgb/", "depth/", "confidence/")):
            assert common.sha256_file(copied) == info["sha256"]
            continue
        assert (
            common.sha256_file(copied) == info["sha256"] == listed[info["source_path"]]
        )
        assert not copied.stat().st_mode & stat.S_IWUSR
    assert (dataset / "rgb/000000.jpg").read_bytes() == (
        source / "rgb/000000.jpg"
    ).read_bytes()
    assert manifest["identity"]["session_uuid"] == UUIDS["capture-a"]
    assert manifest["candidate_label"] == "A-candidate"


def test_rerun_detects_tampering_and_is_idempotent(world):
    first = _run(world)
    assert _run(world, write=False) == first
    target = world["out_root"] / "capture-b" / "depth/raw/000003.f32"
    target.chmod(0o644)
    target.write_bytes(b"\0" * target.stat().st_size)
    with pytest.raises(common.ContractError, match="hash mismatch"):
        _run(world, write=False)


def test_frozen_record_cannot_be_overwritten_or_drift(world):
    _run(world)
    with pytest.raises(common.ContractError, match="already frozen"):
        _run(world)
    frozen = json.loads(world["frozen"].read_text())
    frozen["captures"]["capture-a"]["roi"]["radius_m"] = 0.5
    world["frozen"].write_text(common.dump_json(frozen))
    with pytest.raises(common.ContractError, match="differs"):
        _run(world, write=False)


def test_frame_index_mapping_and_native_poses_preserved(world):
    _run(world)
    for key, uuid in UUIDS.items():
        source = world["capture_dir"] / f"{uuid}.rrcapture" / "frames.jsonl"
        records = [json.loads(line) for line in source.read_text().splitlines()]
        dataset = world["out_root"] / key
        poses = [
            json.loads(line)
            for line in (dataset / "poses/poses.jsonl").read_text().splitlines()
        ]
        assert [p["frame_index"] for p in poses] == list(range(len(records)))
        for record, pose in zip(records, poses, strict=True):
            assert pose["camera_transform"] == record["camera_transform"]
            assert pose["camera_intrinsics"] == record["camera_intrinsics"]
            assert pose["ar_timestamp"] == record["ar_timestamp"]
            assert pose["sample_index"] == record["sample_index"]
        assert (dataset / "source/frames.jsonl").read_bytes() == source.read_bytes()


def test_view_tiers_are_deterministic_nested_and_pose_only(world):
    frozen = _run(world)
    for capture in frozen["captures"].values():
        selection = capture["view_selection"]
        tiers = selection["tiers"]
        assert [
            len(tiers[t]["frame_indices"]) for t in ("small", "medium", "large")
        ] == [
            4,
            8,
            16,
        ]
        assert set(tiers["small"]["frame_indices"]) <= set(
            tiers["medium"]["frame_indices"]
        )
        assert set(tiers["medium"]["frame_indices"]) <= set(
            tiers["large"]["frame_indices"]
        )
        assert tiers["full"]["frame_indices"] == list(range(40))
        np.testing.assert_allclose(
            selection["convergence_point_m"], [0, 0.04, 0], atol=0.01
        )


def test_selection_depends_on_poses_only(world):
    package = world["capture_dir"] / f"{UUIDS['capture-a']}.rrcapture"
    frames = m10_intake.load_frames(package)
    tiers = {"small": 4, "medium": 8, "full": None}
    first = common.select_view_tiers(frames, tiers)
    for frame in frames:  # image content and depth are not inputs to the rule
        frame["rgb"]["sha256"] = "0" * 64
        frame["depth_raw"]["path"] = "missing.f32"
    assert common.select_view_tiers(frames, tiers) == first


def test_farthest_view_order_ties_resolve_to_lowest_index():
    directions = np.array([[1.0, 0, 0], [-1.0, 0, 0], [0, 1.0, 0], [0, -1.0, 0]])
    assert common.farthest_view_order(directions, 4) == [0, 1, 2, 3]


def test_support_and_units_are_metric(world):
    frozen = _run(world)
    for capture in frozen["captures"].values():
        # floor at y = 0 m; 5 mm bins centred at 2.5 mm
        assert capture["roi"]["support_y_m"] == pytest.approx(0.0025)
        assert capture["rgb_resolution"] == [64, 48]
        assert capture["depth_resolution"] == [16, 12]


def test_backprojection_lands_on_floor_in_meters(world):
    record = json.loads(
        (world["capture_dir"] / f"{UUIDS['capture-a']}.rrcapture" / "frames.jsonl")
        .read_text()
        .splitlines()[0]
    )
    camera = np.asarray(record["camera_transform"])
    depth = np.full((12, 16), 0.2, dtype=np.float32)
    points = common.backproject(
        depth, np.asarray(record["camera_intrinsics"]), (64, 48), camera
    )
    distance = np.linalg.norm(points - camera[:3, 3], axis=1)
    assert distance.min() >= 0.2 - 1e-6  # z-depth <= range, meters


def test_pose_conversion_roundtrip_and_axes():
    c2w = np.eye(4)
    c2w[:3, 3] = [1, 2, 3]
    cv = common.arkit_c2w_to_opencv_c2w(c2w)
    np.testing.assert_allclose(cv[:3, 2], [0, 0, -1])  # OpenCV +Z = ARKit -Z
    np.testing.assert_allclose(cv[:3, 1], [0, -1, 0])
    np.testing.assert_allclose(common.opencv_c2w_to_arkit_c2w(cv), c2w)
    np.testing.assert_allclose(common.invert_rigid(c2w) @ c2w, np.eye(4), atol=1e-12)


def test_roi_masks_cylinder_and_support_band():
    roi = {
        "axis_xz_m": [0.0, 0.0],
        "radius_m": 0.2,
        "support_y_m": 0.0,
        "below_support_m": 0.03,
        "above_support_m": 0.3,
        "support_exclusion_m": 0.01,
    }
    points = np.array([[0, 0.005, 0], [0, 0.05, 0], [0.3, 0.05, 0], [0, -0.05, 0]])
    inside, robot = common.roi_masks(points, roi)
    assert inside.tolist() == [True, True, False, False]
    assert robot.tolist() == [False, True, False, False]


def test_tier_check_rejects_custom_and_cross_capture_subsets(world):
    frozen = _run(world)
    small_a = frozen["captures"]["capture-a"]["view_selection"]["tiers"]["small"]
    common.check_tier_indices(frozen, "capture-a", "small", small_a["frame_indices"])
    with pytest.raises(common.ContractError):
        common.check_tier_indices(frozen, "capture-a", "small", [0, 1, 2, 3])
    with pytest.raises(common.ContractError):
        common.check_tier_indices(frozen, "capture-a+capture-b", "small", [])


def test_derived_poses_and_unlisted_files_are_verified(world):
    _run(world)
    poses = world["out_root"] / "capture-a" / "poses/poses.jsonl"
    assert not poses.stat().st_mode & stat.S_IWUSR
    poses.chmod(0o644)
    poses.write_text(poses.read_text().replace("0.", "1.", 1))
    with pytest.raises(common.ContractError, match="hash mismatch"):
        _run(world, write=False)


def test_unlisted_file_and_stale_partial_are_rejected(world):
    _run(world)
    extra = world["out_root"] / "capture-b" / "rgb" / "extra.jpg"
    extra.parent.chmod(0o755)
    extra.write_bytes(b"x")
    with pytest.raises(common.ContractError, match="unlisted"):
        _run(world, write=False)
    (world["out_root"] / "capture-a.partial").mkdir()
    for name in ("capture-a", "capture-b"):
        target = world["out_root"] / name
        for path in sorted(target.rglob("*"), reverse=True):
            path.chmod(0o755)
        import shutil

        shutil.rmtree(target)
    with pytest.raises(common.ContractError, match="stale"):
        _run(world, write=False)
