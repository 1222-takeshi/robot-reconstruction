"""Behavior tests for depth-aware candidate-frame image-to-surface mapping."""

from __future__ import annotations

import numpy as np
import pytest

from scripts import diagnose_mapanything_depth_mapping as diagnostic
from scripts import mapanything_depth_mapping as mapping


def test_processed_image_dimensions_use_width_height_and_height_width_array() -> None:
    mapping.validate_image_convention(294, 518, (518, 294))
    with pytest.raises(ValueError, match="width/height"):
        mapping.validate_image_convention(518, 294, (518, 294))


def test_method_provenance_label_identifies_approximate_per_view_ray_mapping() -> None:
    label = mapping.DEPTH_MAPPING_METHOD_LABEL
    assert "approximate" in label
    assert "depth_aware" in label
    assert "per_view_mesh_ray_intersection" in label
    assert "from_F" not in label


def test_pinhole_projection_and_unprojection_are_inverse_for_front_point() -> None:
    params = np.array([552.0, 553.0, 145.0, 258.0])
    point = np.array([0.18, -0.27, 2.5])
    pixel, depth = mapping.project_camera_point(point, params)
    ray = mapping.pinhole_ray_camera(pixel, params, 294, 518)
    assert depth == pytest.approx(point[2])
    np.testing.assert_allclose(ray, point / np.linalg.norm(point), atol=1e-12)


def test_cam_from_world_and_glb_node_transform_are_applied_once() -> None:
    angle = np.pi
    scene_from_world = np.array(
        [
            [1, 0, 0, 3],
            [0, np.cos(angle), -np.sin(angle), -2],
            [0, np.sin(angle), np.cos(angle), 5],
            [0, 0, 0, 1],
        ],
        dtype=float,
    )
    cam_from_world = np.column_stack([np.eye(3), np.zeros(3)])
    origin_scene, direction_scene, _ = mapping.camera_ray_in_scene(
        [145.0, 258.0],
        [552.0, 553.0, 145.0, 258.0],
        cam_from_world,
        scene_from_world,
        294,
        518,
    )
    np.testing.assert_allclose(origin_scene, [3, -2, 5], atol=1e-12)
    np.testing.assert_allclose(direction_scene, [0, 0, -1], atol=1e-12)
    scene_hit = origin_scene + 2.0 * direction_scene
    candidate_world_hit = mapping.transform_points(
        scene_hit[None, :], np.linalg.inv(scene_from_world)
    )[0]
    np.testing.assert_allclose(candidate_world_hit, [0, 0, 2], atol=1e-12)
    pixel, depth = mapping.project_camera_point(
        cam_from_world[:, :3] @ candidate_world_hit + cam_from_world[:, 3],
        [552.0, 553.0, 145.0, 258.0],
    )
    np.testing.assert_allclose(pixel, [145, 258], atol=1e-12)
    assert depth == pytest.approx(2.0)


def test_synthetic_plane_ray_intersection_reprojects_to_feature_pixel() -> None:
    params = np.array([552.0, 553.0, 145.0, 258.0])
    pixel = np.array([177.0, 301.0])
    cam_from_world = np.column_stack([np.eye(3), np.zeros(3)])
    node = np.eye(4)
    origin, direction, _ = mapping.camera_ray_in_scene(
        pixel, params, cam_from_world, node, 294, 518
    )
    plane_z = 3.25
    distance = (plane_z - origin[2]) / direction[2]
    assert distance > 0
    hit = origin + distance * direction
    reprojected, depth = mapping.project_camera_point(hit, params)
    np.testing.assert_allclose(reprojected, pixel, atol=1e-12)
    assert depth == pytest.approx(plane_z)


def test_two_depth_layers_keep_triangle_multiplicity_separate() -> None:
    hits = [
        {
            "camera_depth": 4.0,
            "ray_distance": 4.0,
            "triangle_id": 8,
            "barycentric": [1, 0, 0],
            "component_id": 3,
        },
        {
            "camera_depth": 2.0,
            "ray_distance": 2.0,
            "triangle_id": 5,
            "barycentric": [1, 0, 0],
            "component_id": 1,
        },
        {
            "camera_depth": 2.0 + 1e-8,
            "ray_distance": 2.0 + 1e-8,
            "triangle_id": 6,
            "barycentric": [0, 1, 0],
            "component_id": 1,
        },
        {
            "camera_depth": -1.0,
            "ray_distance": -1.0,
            "triangle_id": 9,
            "barycentric": [0, 0, 1],
            "component_id": 4,
        },
    ]
    layers = mapping.group_depth_layers(hits, tolerance=1e-6)
    assert len(layers) == 2
    assert layers[0]["camera_depth"] == pytest.approx(2.0)
    assert layers[0]["triangle_multiplicity"] == 2
    assert layers[0]["triangle_ids"] == [5, 6]
    assert layers[1]["camera_depth"] == pytest.approx(4.0)
    assert layers[1]["triangle_multiplicity"] == 1
    assert mapping.first_visible_layer(layers) is layers[0]


def test_depth_group_tolerance_does_not_chain_separated_layers() -> None:
    hits = [
        {
            "camera_depth": 1.0,
            "ray_distance": 1.0,
            "triangle_id": 0,
            "barycentric": [1, 0, 0],
        },
        {
            "camera_depth": 1.75,
            "ray_distance": 1.75,
            "triangle_id": 1,
            "barycentric": [1, 0, 0],
        },
        {
            "camera_depth": 2.5,
            "ray_distance": 2.5,
            "triangle_id": 2,
            "barycentric": [1, 0, 0],
        },
    ]
    layers = mapping.group_depth_layers(hits, tolerance=1.0)
    assert len(layers) == 2
    assert layers[0]["triangle_multiplicity"] == 2
    assert layers[1]["camera_depth"] == pytest.approx(2.5)


def test_barycentric_interpolation_returns_triangle_surface_point() -> None:
    triangle = np.array([[0, 0, 0], [2, 0, 0], [0, 2, 0]], dtype=float)
    point = mapping.barycentric_interpolate(triangle, [0.25, 0.5, 0.25])
    np.testing.assert_allclose(point, [1.0, 0.5, 0.0])
    with pytest.raises(ValueError, match="sum to one"):
        mapping.barycentric_interpolate(triangle, [0.2, 0.2, 0.2])


def test_view_mesh_identity_follows_sorted_exporter_index_not_scene_iteration() -> None:
    names = [f"frame_{index:02d}.jpg" for index in range(16)]
    geometries = {f"geometry_{index}" for index in range(16)}
    assert mapping.resolve_view_mesh_name(names[0], names, geometries) == "geometry_0"
    assert mapping.resolve_view_mesh_name(names[9], names, geometries) == "geometry_9"
    with pytest.raises(ValueError, match="exporter contract"):
        mapping.resolve_view_mesh_name(names[0], names, geometries - {"geometry_15"})


def test_fixed_local_pixel_probe_is_center_plus_eight_half_pixel_offsets() -> None:
    pixels = mapping.probe_pixels(np.array([100.25, 200.75]))
    assert len(pixels) == 9
    np.testing.assert_allclose(pixels[0], [100.25, 200.75])
    assert {tuple(pixel - pixels[0]) for pixel in pixels} == set(
        mapping.SUBPIXEL_OFFSETS
    )


def test_local_stability_uses_component_identity_and_reports_continuous_depth_spread() -> (
    None
):
    samples = [
        {"layers": [{"camera_depth": 2.0 + i * 1e-4, "component_ids": [4]}]}
        for i in range(9)
    ]
    stable = mapping.summarize_local_stability(samples, robust_extent=10.0)
    assert stable["status"] == "stable_front_visible"
    assert stable["same_connected_surface_component"] is True
    assert stable["first_surface_depth_spread_normalized_by_candidate_extent"] > 0
    samples[-1] = {"layers": []}
    unstable = mapping.summarize_local_stability(samples, robust_extent=10.0)
    assert unstable["status"] == "unstable_neighborhood"
    assert unstable["no_hit_count"] == 1


def test_center_with_multiple_depth_layers_is_classified_before_neighborhood() -> None:
    samples = [{"layers": [{"camera_depth": 2.0}, {"camera_depth": 4.0}]}] + [
        {"layers": [{"camera_depth": 2.0, "component_ids": [1]}]} for _ in range(8)
    ]
    summary = mapping.summarize_local_stability(samples, robust_extent=5.0)
    assert summary["status"] == "multi_depth"


def test_old_and_new_mapping_comparison_reports_availability_and_normalized_delta() -> (
    None
):
    old = np.array([0.0, 0.0, 0.0])
    new = np.array([3.0, 4.0, 0.0])
    comparison = mapping.compare_mapping_locations(old, new, robust_extent=10.0)
    assert comparison["availability"] == "both_available"
    assert comparison["old_new_distance_candidate_units"] == pytest.approx(5.0)
    assert comparison[
        "old_new_distance_normalized_by_candidate_extent"
    ] == pytest.approx(0.5)
    assert mapping.mapping_method_status(old, None) == "old_only"
    assert mapping.mapping_method_status(None, new) == "new_only"
    assert mapping.mapping_method_status(None, None) == "neither"


def test_regenerated_match_counts_and_pair_groups_are_fail_closed() -> None:
    totals = {
        "pair_count": 256,
        "raw_knn_query_count_total": 185_216,
        "mutual_ratio_match_count_total": 922,
        "fundamental_model_inlier_count_total": 146,
        "verified_f_inlier_count_total": 118,
    }
    mapping.verify_regenerated_match_gate(
        totals, mapping.EXPECTED_VERIFIED_GROUP_COUNTS
    )
    with pytest.raises(ValueError, match="fixed #108 gate"):
        mapping.verify_regenerated_match_gate(
            {**totals, "verified_f_inlier_count_total": 117},
            mapping.EXPECTED_VERIFIED_GROUP_COUNTS,
        )


def test_source_hash_gate_accepts_exact_map_and_rejects_mutated_source() -> None:
    expected = {"front:glb": "a" * 64, "back:glb": "b" * 64}
    mapping.candidate_hash_gate(dict(expected), expected)
    with pytest.raises(ValueError, match="hashes changed"):
        mapping.candidate_hash_gate(
            {"front:glb": "c" * 64, "back:glb": "b" * 64}, expected
        )


def _mapping_row(
    match_id: str,
    *,
    front_layers: int = 1,
    back_layers: int = 1,
    front_status: str = "stable_front_visible",
    back_status: str = "stable_front_visible",
    front_spread: float | None = 0.0,
    back_spread: float | None = 0.0,
) -> dict:
    return {
        "match_id": match_id,
        "depth_aware": {
            "front": {
                "center_depth_layer_count": front_layers,
                "local_pixel_stability": {
                    "status": front_status,
                    "first_surface_depth_spread_normalized_by_candidate_extent": front_spread,
                },
            },
            "back": {
                "center_depth_layer_count": back_layers,
                "local_pixel_stability": {
                    "status": back_status,
                    "first_surface_depth_spread_normalized_by_candidate_extent": back_spread,
                },
            },
        },
    }


def test_high_ambiguity_example_prefers_multi_depth_when_available() -> None:
    unstable = _mapping_row(
        "unstable", front_status="unstable_neighborhood", front_spread=0.1
    )
    multi = _mapping_row("multi", back_layers=2)
    kind, selected = diagnostic.select_high_mapping_ambiguity_example([unstable, multi])
    assert kind == "multi-depth"
    assert selected["match_id"] == "multi"


def test_high_ambiguity_example_uses_worst_local_instability_without_multilayer() -> (
    None
):
    lower = _mapping_row("lower", back_status="unstable_neighborhood", back_spread=0.02)
    higher = _mapping_row(
        "higher", front_status="unstable_neighborhood", front_spread=0.08
    )
    kind, selected = diagnostic.select_high_mapping_ambiguity_example([lower, higher])
    assert kind == "high-local-instability"
    assert selected["match_id"] == "higher"


def test_high_ambiguity_example_is_absent_when_all_mappings_are_stable_single_layer() -> (
    None
):
    row = _mapping_row("stable")
    assert diagnostic.select_high_mapping_ambiguity_example([row]) is None
