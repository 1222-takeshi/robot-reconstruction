"""Behavior tests for the read-only MapAnything candidate geometry checks."""

import hashlib
import json

import numpy as np
import pytest

from scripts import validate_mapanything_candidate_geometry as validation


class Camera:
    def __init__(self, model, params):
        self.model = model
        self.params = np.asarray(params, dtype=float)


def test_manifest_images_are_verified_and_sorted_by_timestamp(tmp_path):
    entries = []
    for index, timestamp in enumerate(
        (3.0, 1.0, 2.0) + tuple(float(i + 4) for i in range(13))
    ):
        name = f"image-{index:02}.jpg"
        content = f"fixture-{index}".encode()
        (tmp_path / name).write_bytes(content)
        entries.append(
            {
                "filename": name,
                "timestamp_seconds": timestamp,
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({"image_count": 16, "images": entries}), encoding="utf-8"
    )

    ordered = validation.validate_input_manifest(manifest, tmp_path)

    assert [entry["timestamp_seconds"] for entry in ordered] == sorted(
        entry["timestamp_seconds"] for entry in entries
    )
    assert ordered[0]["filename"] == "image-01.jpg"


def test_input_manifest_rejects_hash_mismatch(tmp_path):
    image = tmp_path / "image.jpg"
    image.write_bytes(b"not the declared input")
    entries = [{"filename": image.name, "timestamp_seconds": 0.0, "sha256": "0" * 64}]
    for index in range(15):
        name = f"fixture-{index}.jpg"
        (tmp_path / name).write_bytes(f"fixture-{index}".encode())
        entries.append(
            {
                "filename": name,
                "timestamp_seconds": float(index + 1),
                "sha256": "0" * 64,
            }
        )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"images": entries}), encoding="utf-8")

    with pytest.raises(ValueError, match="hash mismatch"):
        validation.validate_input_manifest(manifest, tmp_path)


def test_input_manifest_rejects_unlisted_image_in_candidate_directory(tmp_path):
    entries = []
    for index in range(16):
        name = f"image-{index:02}.jpg"
        content = f"fixture-{index}".encode()
        (tmp_path / name).write_bytes(content)
        entries.append(
            {
                "filename": name,
                "timestamp_seconds": float(index),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    (tmp_path / "extra.png").write_bytes(b"unlisted")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"images": entries}), encoding="utf-8")

    with pytest.raises(ValueError, match="membership differs"):
        validation.validate_input_manifest(manifest, tmp_path)


def test_camera_center_uses_world_to_camera_convention():
    rotation = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    translation = np.array([2.0, -3.0, 4.0])

    center = validation.camera_center(np.column_stack((rotation, translation)))

    np.testing.assert_allclose(center, -rotation.T @ translation)


def test_camera_center_rejects_nonfinite_pose():
    pose = np.column_stack((np.eye(3), np.zeros(3)))
    pose[0, 3] = np.inf

    with pytest.raises(ValueError, match="finite"):
        validation.camera_center(pose)


def test_relative_rotation_reports_camera_to_camera_angle():
    theta = np.deg2rad(37.0)
    rotation = np.array(
        [
            [np.cos(theta), -np.sin(theta), 0],
            [np.sin(theta), np.cos(theta), 0],
            [0, 0, 1],
        ]
    )

    assert validation.relative_rotation_degrees(np.eye(3), rotation) == pytest.approx(
        37.0
    )


def test_track_summary_counts_short_track_observations():
    result = validation.track_length_summary([0, 1, 2, 2, 3, 4, 6, 10])

    assert result["counts"] == {
        "length_0": 1,
        "length_1": 1,
        "length_2": 2,
        "length_ge_3": 4,
        "length_ge_4": 3,
        "length_ge_6": 2,
        "length_ge_10": 1,
    }
    assert result["observations_on_2_view_tracks"] == 4
    assert result["observations_on_single_view_tracks"] == 1
    assert result["unobserved_point3d_count"] == 1
    assert result["mean"] == pytest.approx(3.5)


def test_reprojection_projection_handles_pinhole_and_radial_distortion():
    xyz = np.array([[1.0, 2.0, 2.0]])
    pinhole, valid = validation._project(Camera("PINHOLE", [100, 200, 50, 60]), xyz)
    radial, _ = validation._project(Camera("SIMPLE_RADIAL", [100, 50, 60, 0.5]), xyz)

    assert valid.tolist() == [True]
    np.testing.assert_allclose(pinhole, [[100.0, 260.0]])
    np.testing.assert_allclose(radial, [[131.25, 222.5]])


def test_pairwise_pose_requires_translation_bearing_config():
    assert validation.pairwise_pose_allowed(2)  # CALIBRATED
    assert validation.pairwise_pose_allowed(3)  # UNCALIBRATED
    for ambiguous in (4, 5, 6, 8, 9):
        assert not validation.pairwise_pose_allowed(ambiguous)


def test_mapanything_preprocessing_uses_aspect_resize_then_center_crop():
    mapped, inside = validation.map_source_pixels_to_preprocessed(
        np.array([[1080.0, 1920.0], [1080.0, 3839.0]]),
        2160,
        3840,
        294,
        518,
    )

    np.testing.assert_allclose(mapped[0], [147.0, 259.3333], atol=1e-3)
    assert inside.tolist() == [True, False]


def test_model_membership_counts_only_registered_images():
    result = validation.model_membership_summary(
        [("a.jpg", True), ("b.jpg", False)], {"a.jpg", "b.jpg"}
    )

    assert result["registered_image_count"] == 1
    assert result["unregistered_expected_images"] == ["b.jpg"]
    assert result["image_names_exactly_match_manifest"]


def test_model_membership_rejects_duplicate_names():
    with pytest.raises(ValueError, match="duplicate image names"):
        validation.model_membership_summary(
            [("a.jpg", True), ("a.jpg", True)], {"a.jpg"}
        )


def test_normalized_e_fit_recovers_synthetic_relative_rotation():
    from scripts.diagnose_colmap_r116_local_pose import (
        fit_essential_undistorted,
        pose_from_essential,
        sampson_px,
        skew,
    )

    rng = np.random.default_rng(7)
    points = np.column_stack(
        (rng.uniform(-1, 1, 80), rng.uniform(-0.7, 0.7, 80), rng.uniform(3, 8, 80))
    )
    angle = np.deg2rad(6.0)
    rotation = np.array(
        [
            [np.cos(angle), 0, np.sin(angle)],
            [0, 1, 0],
            [-np.sin(angle), 0, np.cos(angle)],
        ]
    )
    translation = np.array([0.6, 0.04, 0.02])
    second = (rotation @ points.T).T + translation
    first_xy = points[:, :2] / points[:, 2, None]
    second_xy = second[:, :2] / second[:, 2, None]

    essential = fit_essential_undistorted(first_xy, second_xy)
    pose = pose_from_essential(essential, first_xy, second_xy)
    error = sampson_px(first_xy, second_xy, skew(translation) @ rotation, 500.0)

    assert validation.relative_rotation_degrees(
        np.eye(3), pose["rotation"]
    ) == pytest.approx(6.0, abs=1e-4)
    assert float(np.max(error)) < 1e-9
    assert pose["cheirality_positive"] > 75


def test_robust_trajectory_outlier_flagging_is_descriptive():
    median, mad, flagged = validation.robust_upper_outliers([1, 1, 1, 1, 40])

    assert median == 1
    assert mad == 0
    assert flagged.tolist() == [False, False, False, False, True]


def test_primary_hash_gate_accepts_expected_and_rejects_changed_artifact(
    tmp_path, monkeypatch
):
    artifact = tmp_path / "candidate.glb"
    artifact.write_bytes(b"candidate")
    digest = hashlib.sha256(b"candidate").hexdigest()
    monkeypatch.setattr(validation, "EXPECTED_HASHES", {"dense_mesh.glb": digest})

    assert (
        validation.verify_primary_hashes({"dense_mesh.glb": artifact})["dense_mesh.glb"]
        == digest
    )
    artifact.write_bytes(b"changed candidate")
    with pytest.raises(ValueError, match="provenance hash mismatch"):
        validation.verify_primary_hashes({"dense_mesh.glb": artifact})


def test_primary_hash_gate_accepts_candidate_specific_manifest(tmp_path):
    artifact = tmp_path / "backside.glb"
    artifact.write_bytes(b"backside candidate")
    digest = hashlib.sha256(b"backside candidate").hexdigest()

    assert validation.verify_primary_hashes(
        {"dense_mesh.glb": artifact}, {"dense_mesh.glb": digest}
    ) == {"dense_mesh.glb": digest}

    with pytest.raises(ValueError, match="provenance hash mismatch"):
        validation.verify_primary_hashes(
            {"dense_mesh.glb": artifact}, {"dense_mesh.glb": "0" * 64}
        )


def test_primary_hash_gate_rejects_manifest_for_unsupplied_artifact(tmp_path):
    artifact = tmp_path / "backside.glb"
    artifact.write_bytes(b"backside candidate")

    with pytest.raises(ValueError, match="must name supplied primary artifacts"):
        validation.verify_primary_hashes(
            {"dense_mesh.glb": artifact}, {"points3D.bin": "0" * 64}
        )


def test_cross_view_vertex_consistency_uses_shared_scene_coordinates():
    vertices = np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
    )
    meshes = [
        {"name": "view-a", "world_vertices": vertices},
        {"name": "view-b", "world_vertices": vertices + [0.01, 0.0, 0.0]},
    ]

    result = validation.cross_view_vertex_consistency(
        meshes, robust_extent=2.0, sample_limit=4
    )

    assert result["status"] == "measured"
    assert result["pair_count"] == 1
    assert result["diagnostic_bins_only"]
    assert result["threshold_ratios_are_not_acceptance_criteria"]
    assert result["pairs"][0]["symmetric_nearest_vertex_distance_extent_ratio"][
        "median"
    ] == pytest.approx(0.005)


def test_cross_view_vertex_consistency_rejects_invalid_geometry_scale():
    mesh = {"name": "view-a", "world_vertices": np.zeros((1, 3))}

    with pytest.raises(ValueError, match="robust_extent"):
        validation.cross_view_vertex_consistency([mesh, mesh], robust_extent=0.0)


def test_scene_transform_is_applied_to_geometry_vertices():
    vertices = np.array([[1.0, 2.0, 3.0]])
    transform = np.eye(4)
    transform[:3, :3] = np.array([[0.0, -1.0, 0.0], [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]])
    transform[:3, 3] = [4.0, 5.0, 6.0]

    result = validation.transform_scene_vertices(vertices, transform)

    np.testing.assert_allclose(result, [[2.0, 6.0, 9.0]])


def test_raw_database_and_symlink_into_raw_are_rejected_before_sqlite(tmp_path):
    raw = tmp_path / "capture-B" / "raw"
    raw.mkdir(parents=True)
    database = raw / "database.db"
    database.write_bytes(b"fixture")
    protected = (raw,)

    with pytest.raises(ValueError, match="protected raw evidence"):
        validation.assert_safe_sqlite_path(database, protected)

    alias = tmp_path / "database-link.db"
    alias.symlink_to(database)
    with pytest.raises(ValueError, match="protected raw evidence"):
        validation.assert_safe_sqlite_path(alias, protected)


def test_isolated_sqlite_working_copy_copies_only_db_and_wal(tmp_path):
    source = tmp_path / "safe-inspect-copy"
    source.mkdir()
    (source / "database.db").write_bytes(b"db")
    (source / "database.db-wal").write_bytes(b"wal")
    (source / "database.db-shm").write_bytes(b"shm-must-not-be-copied")
    destination = tmp_path / "analysis-copy"

    db_path, hashes = validation.copy_sqlite_working_set(
        source, destination, (tmp_path / "raw",)
    )

    assert db_path == destination / "database.db"
    assert hashes == {
        "database.db": hashlib.sha256(b"db").hexdigest(),
        "database.db-wal": hashlib.sha256(b"wal").hexdigest(),
    }
    assert not (destination / "database.db-shm").exists()


@pytest.mark.parametrize("linked_name", ("database.db", "database.db-wal"))
def test_sqlite_working_copy_rejects_file_symlink_into_raw(tmp_path, linked_name):
    raw = tmp_path / "capture-B" / "raw"
    raw.mkdir(parents=True)
    source = tmp_path / "safe-directory"
    source.mkdir()
    for name in ("database.db", "database.db-wal"):
        raw_file = raw / name
        raw_file.write_bytes(f"raw {name}".encode())
        source_file = source / name
        if name == linked_name:
            source_file.symlink_to(raw_file)
        else:
            source_file.write_bytes(f"working {name}".encode())

    with pytest.raises(ValueError, match="must not be a symlink"):
        validation.copy_sqlite_working_set(source, tmp_path / "copy", (raw,))

    assert not (tmp_path / "copy").exists()


def test_coordinate_summary_rejects_nan_or_infinity():
    with pytest.raises(ValueError, match="finite Nx3"):
        validation._robust_extent(np.array([[0.0, np.nan, 1.0], [1, 2, 3]]))
