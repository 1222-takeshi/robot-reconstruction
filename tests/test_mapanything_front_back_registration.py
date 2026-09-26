import hashlib
from types import SimpleNamespace

import numpy as np
import pytest

from scripts import mapanything_front_back_registration as registration
from scripts import register_mapanything_front_back as runner


def _known_transform():
    angle = np.deg2rad(31.0)
    rotation = np.array(
        [
            [np.cos(angle), -np.sin(angle), 0.0],
            [np.sin(angle), np.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    return {
        "scale": 1.7,
        "rotation": rotation,
        "translation": np.array([2.0, -4.0, 0.5]),
    }


def test_sim3_transform_uses_backside_to_front_convention():
    source = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0]])
    expected = np.array(
        [
            [2.0, -4.0, 0.5],
            [3.4571844112, -3.1244352727, 0.5],
            [1.1244352727, -2.5428155888, 0.5],
        ]
    )
    actual = registration.sim3_apply(source, _known_transform())
    np.testing.assert_allclose(actual, expected, atol=1e-6)


def test_umeyama_recovers_positive_scale_translation_and_proper_rotation():
    rng = np.random.default_rng(17)
    source = rng.normal(size=(40, 3))
    expected = _known_transform()
    target = registration.sim3_apply(source, expected)

    actual = registration.fit_sim3_umeyama(source, target)

    assert actual["scale"] == pytest.approx(expected["scale"])
    assert np.linalg.det(actual["rotation"]) == pytest.approx(1.0)
    np.testing.assert_allclose(actual["rotation"], expected["rotation"], atol=1e-12)
    np.testing.assert_allclose(
        actual["translation"], expected["translation"], atol=1e-12
    )


def test_sim3_rejects_reflection_and_nonpositive_scale():
    reflected = np.eye(3)
    reflected[0, 0] = -1
    with pytest.raises(ValueError, match="proper"):
        registration.sim3_apply(
            np.zeros((1, 3)),
            {"scale": 1.0, "rotation": reflected, "translation": np.zeros(3)},
        )


def test_camera_pose_sim3_preserves_projection_and_transforms_center():
    angle = np.deg2rad(-18.0)
    camera_pose = np.eye(4)
    camera_pose[:3, :3] = np.array(
        [
            [np.cos(angle), -np.sin(angle), 0.0],
            [np.sin(angle), np.cos(angle), 0.0],
            [0.0, 0.0, 1.0],
        ]
    )
    camera_pose[:3, 3] = np.array([-0.5, 0.25, -3.0])
    world_points = np.array([[0.5, -0.2, 1.5], [1.2, 0.8, 4.0]])
    target_pose = registration.camera_pose_sim3(camera_pose[:3], _known_transform())
    transformed_points = registration.sim3_apply(world_points, _known_transform())
    source_camera_points = world_points @ camera_pose[:3, :3].T + camera_pose[:3, 3]
    target_camera_points = (
        transformed_points @ target_pose[:3, :3].T + target_pose[:3, 3]
    )

    np.testing.assert_allclose(
        target_camera_points / target_camera_points[:, 2, None],
        source_camera_points / source_camera_points[:, 2, None],
    )
    source_center = -camera_pose[:3, :3].T @ camera_pose[:3, 3]
    target_center = -target_pose[:3, :3].T @ target_pose[:3, 3]
    np.testing.assert_allclose(
        target_center,
        registration.sim3_apply(source_center[None, :], _known_transform())[0],
    )
    with pytest.raises(ValueError, match="positive"):
        registration.sim3_apply(
            np.zeros((1, 3)),
            {"scale": -1.0, "rotation": np.eye(3), "translation": np.zeros(3)},
        )


def test_seeded_sim3_ransac_rejects_outliers_and_is_reproducible():
    rng = np.random.default_rng(23)
    source = rng.normal(size=(80, 3))
    expected = _known_transform()
    target = registration.sim3_apply(source, expected)
    target[-20:] += rng.normal(scale=5.0, size=(20, 3))
    kwargs = {
        "threshold": 1e-7,
        "iterations": 500,
        "seed": 108,
        "source_extent": 8.0,
        "target_extent": 14.0,
    }

    first_transform, first_mask = registration.ransac_sim3(source, target, **kwargs)
    second_transform, second_mask = registration.ransac_sim3(source, target, **kwargs)

    assert int(first_mask.sum()) == 60
    np.testing.assert_array_equal(first_mask, second_mask)
    assert first_transform["scale"] == pytest.approx(second_transform["scale"])
    np.testing.assert_allclose(
        first_transform["rotation"], second_transform["rotation"]
    )


def test_deterministic_pair_fold_matches_precommitted_sha256_rule():
    key = "front-04.jpg|back-11.jpg"
    expected = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 4

    assert registration.pair_group_fold(key) == expected
    assert registration.pair_group_fold(key) == registration.pair_group_fold(key)


def test_group_split_keeps_all_correspondences_from_one_image_pair_together():
    keys = [f"front-{index:02}.jpg|back-{index:02}.jpg" for index in range(20)]
    rows = [
        {"pair_group": key, "front_point3d_id": index, "back_point3d_id": index}
        for index, key in enumerate(keys)
        for _ in range(3)
    ]

    fit, held_out = registration.split_pair_groups(rows)

    assert {row["pair_group"] for row in fit}.isdisjoint(
        row["pair_group"] for row in held_out
    )
    for key in keys:
        expected_fold = int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 4
        actual = held_out if expected_fold == 0 else fit
        assert sum(row["pair_group"] == key for row in actual) == 3


def test_duplicate_point_pairs_count_once_and_keep_source_groups():
    rows = [
        {
            "front_point3d_id": 7,
            "back_point3d_id": 11,
            "pair_group": "front-b.jpg|back-c.jpg",
            "mapping_error_sum_px": 0.7,
        },
        {
            "front_point3d_id": 7,
            "back_point3d_id": 11,
            "pair_group": "front-a.jpg|back-z.jpg",
            "mapping_error_sum_px": 0.9,
        },
    ]

    result = registration.deduplicate_point_pairs(rows)

    assert len(result) == 1
    assert result[0]["pair_group"] == "front-a.jpg|back-z.jpg"
    assert result[0]["source_pair_groups"] == [
        "front-a.jpg|back-z.jpg",
        "front-b.jpg|back-c.jpg",
    ]
    assert result[0]["duplicate_occurrence_count"] == 1


def test_artifact_hash_gate_accepts_exact_and_rejects_changed_sources():
    registration.verify_hashes(
        {"candidate": "abc", "other": "def"}, {"candidate": "abc"}
    )

    with pytest.raises(ValueError, match="mismatch"):
        registration.verify_hashes({"candidate": "changed"}, {"candidate": "abc"})


def test_scene_sim3_conjugation_preserves_sparse_to_glb_coordinate_mapping():
    sparse_transform = _known_transform()
    source_frame = np.eye(4)
    source_frame[:3, :3] = np.diag([1.0, -1.0, -1.0])
    target_frame = np.eye(4)
    target_frame[:3, 3] = np.array([0.2, -0.1, 0.3])
    source_sparse = np.array([[0.4, -1.0, 2.0], [1.2, 0.5, -0.3]])

    aligned_scene = registration.scene_transform_sim3(
        sparse_transform, source_frame, target_frame
    )
    source_scene = source_sparse @ source_frame[:3, :3].T + source_frame[:3, 3]
    expected_target_scene = (
        registration.sim3_apply(source_sparse, sparse_transform)
        @ target_frame[:3, :3].T
        + target_frame[:3, 3]
    )

    np.testing.assert_allclose(
        registration.sim3_apply(source_scene, aligned_scene), expected_target_scene
    )


def test_nearest_synthetic_point2d_mapping_reports_bounded_pixel_uncertainty():
    pytest.importorskip("scipy")
    query = np.array([[10.4, 20.2]])
    observations = np.array([[10.0, 20.0], [12.0, 20.0]])
    point_ids = np.array([4, 5])
    xyz = np.array([[1.0, 2.0, 3.0], [4.0, 5.0, 6.0]])

    mapped = registration.nearest_point2d_mappings(
        query, observations, point_ids, xyz, max_distance_px=1.0
    )[0]

    assert mapped["mapped"] is True
    assert mapped["point3d_id"] == 4
    assert mapped["nearest_distance_px"] == pytest.approx(np.hypot(0.4, 0.2))
    assert mapped["second_distinct_point_distance_px"] == pytest.approx(
        np.hypot(1.6, 0.2)
    )


def test_back_to_front_manifest_transform_serializes_direction_and_values():
    value = runner._transform_json(_known_transform())

    assert value["direction"] == "backside sparse world -> main-front sparse world"
    assert value["equation"] == "p_front = scale * rotation @ p_back + translation"
    assert value["scale"] == pytest.approx(1.7)
    assert len(value["rotation"]) == 3


def test_fold_estimation_reports_fit_and_held_out_residuals_by_pair_group(monkeypatch):
    key_by_fold = {}
    candidate = 0
    while len(key_by_fold) < 4:
        key = f"front-{candidate}.jpg|back-{candidate}.jpg"
        key_by_fold.setdefault(registration.pair_group_fold(key), key)
        candidate += 1
    rng = np.random.default_rng(39)
    expected = _known_transform()
    rows = []
    for fold in range(4):
        group = key_by_fold[fold]
        source = rng.normal(size=(5, 3)) + np.array([fold * 2.0, 0.0, 0.0])
        target = registration.sim3_apply(source, expected)
        for source_point, target_point in zip(source, target, strict=True):
            rows.append(
                {
                    "pair_group": group,
                    "back_xyz": source_point.tolist(),
                    "front_xyz": target_point.tolist(),
                }
            )
    monkeypatch.setattr(runner, "SIM3_RANSAC_ITERATIONS", 100)

    report = runner._fit_folds(rows, 20.0, 12.0, 10.0)

    primary = report["folds"]["0"]
    assert primary["fit_image_pair_groups"] == 3
    assert primary["held_out_image_pair_groups"] == 1
    assert primary["fit_residuals_consensus"]["p95"] < 1e-10
    assert primary["held_out_residuals"]["p95"] < 1e-10
    assert report["primary_transform"]["direction"] == (
        "backside sparse world -> main-front sparse world"
    )


def test_surface_neighborhood_sampling_is_seeded_and_anchor_local():
    pytest.importorskip("scipy")
    mesh = {
        "image_filename": "front-01.jpg",
        "vertices": np.array(
            [
                [0.0, 0.0, 0.0],
                [1.0, 0.0, 0.0],
                [1.0, 1.0, 0.0],
                [0.0, 1.0, 0.0],
                [20.0, 20.0, 20.0],
                [21.0, 20.0, 20.0],
                [20.0, 21.0, 20.0],
            ]
        ),
        "faces": np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6]]),
    }
    kwargs = {
        "radius": 0.2,
        "max_samples": 100,
        "seed": 14,
    }

    points_a, summary_a = runner._surface_neighborhood_points(
        [mesh], {"front-01.jpg": [np.array([0.01, 0.01, 0.0])]}, **kwargs
    )
    points_b, summary_b = runner._surface_neighborhood_points(
        [mesh], {"front-01.jpg": [np.array([0.01, 0.01, 0.0])]}, **kwargs
    )

    assert summary_a["candidate_triangle_count"] == 2
    assert summary_a == summary_b
    np.testing.assert_array_equal(points_a, points_b)
    assert np.all(points_a[:, :2] >= 0)
    assert np.all(points_a[:, :2] <= 1)
    np.testing.assert_allclose(points_a[:, 2], 0.0)


def test_candidate_summary_reads_pycolmap_point3d_xyz_values():
    xyz = np.array([[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 2.0]])
    point_objects = {
        index: SimpleNamespace(xyz=value) for index, value in enumerate(xyz, start=1)
    }
    candidate = {
        "side": "front",
        "reconstruction": SimpleNamespace(points3D=point_objects),
    }
    image = SimpleNamespace(
        point3d_xyz=xyz,
        center=np.array([0.0, 0.0, -1.0]),
        point3d_ids=np.array([1, 2, 3]),
    )

    summary = runner._candidate_review_summary(candidate, {"view.jpg": image})

    assert summary["point3d_count"] == 3
    assert summary["observation_count"] == 3
    assert summary["robust_sparse_extent_arbitrary_units"] > 0


def test_camera_trajectory_uses_manifest_timestamps_not_filename_order():
    images = {
        "z-later.jpg": SimpleNamespace(filename="z-later.jpg", timestamp_seconds=3.0),
        "a-earlier.jpg": SimpleNamespace(
            filename="a-earlier.jpg", timestamp_seconds=1.0
        ),
    }
    poses = {
        "z-later.jpg": np.eye(4),
        "a-earlier.jpg": np.eye(4),
    }
    poses["z-later.jpg"][:3, 3] = np.array([-2.0, 0.0, 0.0])
    poses["a-earlier.jpg"][:3, 3] = np.array([0.0, 0.0, 0.0])

    summary = runner._camera_trajectory_summary(images, poses, extent=4.0)

    assert summary["timestamp_order"] == ["a-earlier.jpg", "z-later.jpg"]
    assert summary["consecutive_motion"][0]["timestamp_gap_seconds"] == 2.0
    assert (
        summary["consecutive_motion"][0]["center_step_normalized_by_main_front_extent"]
        == 0.5
    )


def test_matching_summary_separates_f_inliers_from_verified_pair_groups():
    summary = runner._matching_summary(
        [
            {
                "status": "verified",
                "raw_knn_query_count": 100,
                "mutual_ratio_match_count": 18,
                "fundamental_model_inlier_count": 9,
            },
            {
                "status": "fewer_than_8_F_inliers",
                "raw_knn_query_count": 80,
                "mutual_ratio_match_count": 12,
                "fundamental_model_inlier_count": 5,
            },
        ]
    )

    assert summary["pairs_with_verified_geometry"] == 1
    assert summary["fundamental_model_inlier_count_total"] == 14
    assert summary["verified_f_inlier_count_total"] == 9


def test_point_correspondence_multiplicity_exposes_many_to_many_mapping():
    summary = runner._counterpart_multiplicity(
        [
            {"front_point3d_id": 1, "back_point3d_id": 10},
            {"front_point3d_id": 1, "back_point3d_id": 11},
            {"front_point3d_id": 2, "back_point3d_id": 11},
        ]
    )

    assert summary["front_points_with_multiple_back_counterparts"] == 1
    assert summary["back_points_with_multiple_front_counterparts"] == 1
    assert summary["max_back_counterparts_per_front_point"] == 2
    assert summary["max_front_counterparts_per_back_point"] == 2
