#!/usr/bin/env python3
"""Geometry helpers for depth-aware MapAnything per-view GLB mapping."""

from __future__ import annotations

import math

import numpy as np

SUBPIXEL_OFFSETS = (
    (0.0, 0.0),
    (-0.5, 0.0),
    (0.5, 0.0),
    (0.0, -0.5),
    (0.0, 0.5),
    (-0.5, -0.5),
    (-0.5, 0.5),
    (0.5, -0.5),
    (0.5, 0.5),
)
DEPTH_MAPPING_METHOD_LABEL = "approximate_depth_aware_per_view_mesh_ray_intersection"


def validate_image_convention(
    width: int, height: int, array_shape: tuple[int, int]
) -> None:
    if width <= 0 or height <= 0 or array_shape != (height, width):
        raise ValueError("image must use width/height with array shape (height,width)")


def validate_rigid_transform(transform: np.ndarray) -> np.ndarray:
    matrix = np.asarray(transform, dtype=float)
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("rigid transform must be a finite 4x4 matrix")
    if not np.allclose(matrix[3], [0, 0, 0, 1], atol=1e-8):
        raise ValueError("rigid transform must be affine")
    rotation = matrix[:3, :3]
    if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6):
        raise ValueError("rigid transform rotation must be orthonormal")
    if not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-6):
        raise ValueError("rigid transform must not reflect or scale")
    return matrix


def transform_points(points: np.ndarray, transform: np.ndarray) -> np.ndarray:
    values = np.asarray(points, dtype=float)
    matrix = validate_rigid_transform(transform)
    if values.ndim != 2 or values.shape[1] != 3 or not np.isfinite(values).all():
        raise ValueError("points must be finite Nx3 coordinates")
    return values @ matrix[:3, :3].T + matrix[:3, 3]


def pinhole_ray_camera(
    pixel_xy: np.ndarray, intrinsics: np.ndarray, width: int, height: int
) -> np.ndarray:
    """Unproject an (x,y) pixel into a unit +Z-forward COLMAP camera ray."""
    validate_image_convention(width, height, (height, width))
    pixel = np.asarray(pixel_xy, dtype=float)
    params = np.asarray(intrinsics, dtype=float)
    if pixel.shape != (2,) or not np.isfinite(pixel).all():
        raise ValueError("pixel coordinate must be a finite pair")
    if params.shape != (4,) or not np.isfinite(params).all():
        raise ValueError("PINHOLE intrinsics must be finite [fx,fy,cx,cy]")
    fx, fy, cx, cy = params
    if fx <= 0 or fy <= 0:
        raise ValueError("PINHOLE focal lengths must be positive")
    ray = np.array([(pixel[0] - cx) / fx, (pixel[1] - cy) / fy, 1.0])
    return ray / np.linalg.norm(ray)


def project_camera_point(
    point_camera: np.ndarray, intrinsics: np.ndarray
) -> tuple[np.ndarray, float]:
    point = np.asarray(point_camera, dtype=float)
    params = np.asarray(intrinsics, dtype=float)
    if point.shape != (3,) or params.shape != (4,) or not np.isfinite(point).all():
        raise ValueError("camera point and PINHOLE intrinsics have invalid shape")
    if point[2] <= 0 or not np.isfinite(params).all():
        raise ValueError("camera point must be in front of a finite PINHOLE camera")
    fx, fy, cx, cy = params
    pixel = np.array([fx * point[0] / point[2] + cx, fy * point[1] / point[2] + cy])
    return pixel, float(point[2])


def camera_ray_in_scene(
    pixel_xy: np.ndarray,
    intrinsics: np.ndarray,
    cam_from_world: np.ndarray,
    scene_from_world: np.ndarray,
    width: int,
    height: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return scene-frame ray and matching candidate-world camera pose.

    ``cam_from_world`` is COLMAP world-to-camera. The GLB node transform maps
    that sparse candidate world into GLB scene coordinates exactly once.
    """
    camera_pose = np.asarray(cam_from_world, dtype=float)
    if camera_pose.shape == (3, 4):
        camera_pose = np.vstack((camera_pose, [0.0, 0.0, 0.0, 1.0]))
    camera_pose = validate_rigid_transform(camera_pose)
    node = validate_rigid_transform(scene_from_world)
    world_from_camera = np.linalg.inv(camera_pose)
    scene_from_camera = node @ world_from_camera
    camera_ray = pinhole_ray_camera(pixel_xy, intrinsics, width, height)
    origin_scene = scene_from_camera[:3, 3]
    direction_scene = scene_from_camera[:3, :3] @ camera_ray
    direction_scene /= np.linalg.norm(direction_scene)
    return origin_scene, direction_scene, camera_pose[:3, :]


def depth_layer_tolerance(
    robust_extent: float, max_abs_scene_coordinate: float
) -> float:
    """Float32-scale tolerance for grouping duplicate triangle hits only."""
    scale = max(float(robust_extent), float(max_abs_scene_coordinate))
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("depth-layer scale must be finite and positive")
    return 64.0 * float(np.finfo(np.float32).eps) * scale


def group_depth_layers(intersections: list[dict], *, tolerance: float) -> list[dict]:
    """Group numerically coincident triangle hits while preserving multiplicity."""
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("depth grouping tolerance must be finite and positive")
    valid = []
    for hit in intersections:
        depth = float(hit["camera_depth"])
        if not math.isfinite(depth):
            raise ValueError("intersection depth must be finite")
        if depth > 0:
            valid.append(dict(hit))
    valid.sort(
        key=lambda hit: (
            float(hit["camera_depth"]),
            int(hit["triangle_id"]),
            tuple(float(x) for x in hit.get("barycentric", (0.0, 0.0, 0.0))),
        )
    )
    groups: list[list[dict]] = []
    for hit in valid:
        if (
            not groups
            or float(hit["camera_depth"]) - float(groups[-1][0]["camera_depth"])
            > tolerance
        ):
            groups.append([hit])
        else:
            groups[-1].append(hit)
    output = []
    for layer_index, group in enumerate(groups):
        representative = group[0]
        component_ids = sorted(
            {
                int(hit["component_id"])
                for hit in group
                if hit.get("component_id") is not None
            }
        )
        output.append(
            {
                "layer_index": layer_index,
                "camera_depth": float(
                    np.median([float(hit["camera_depth"]) for hit in group])
                ),
                "ray_distance": float(
                    np.median([float(hit["ray_distance"]) for hit in group])
                ),
                "triangle_multiplicity": len(group),
                "triangle_ids": sorted({int(hit["triangle_id"]) for hit in group}),
                "component_ids": component_ids,
                "representative": representative,
            }
        )
    return output


def first_visible_layer(layers: list[dict]) -> dict | None:
    positive = [layer for layer in layers if float(layer["camera_depth"]) > 0]
    return (
        min(positive, key=lambda layer: float(layer["camera_depth"]))
        if positive
        else None
    )


def barycentric_interpolate(
    triangle_vertices: np.ndarray, barycentric: np.ndarray
) -> np.ndarray:
    vertices = np.asarray(triangle_vertices, dtype=float)
    weights = np.asarray(barycentric, dtype=float)
    if vertices.shape != (3, 3) or weights.shape != (3,):
        raise ValueError("barycentric interpolation requires 3 vertices and 3 weights")
    if not np.isfinite(vertices).all() or not np.isfinite(weights).all():
        raise ValueError("barycentric interpolation inputs must be finite")
    if not np.isclose(weights.sum(), 1.0, atol=1e-6):
        raise ValueError("barycentric weights must sum to one")
    return weights @ vertices


def verify_regenerated_match_gate(
    totals: dict[str, int], groups: dict[str, int]
) -> None:
    expected_totals = {
        "pair_count": 256,
        "raw_knn_query_count_total": 185_216,
        "mutual_ratio_match_count_total": 922,
        "fundamental_model_inlier_count_total": 146,
        "verified_f_inlier_count_total": 118,
    }
    if totals != expected_totals or groups != EXPECTED_VERIFIED_GROUP_COUNTS:
        raise ValueError(
            "regenerated verified-match evidence differs from fixed #108 gate"
        )


EXPECTED_VERIFIED_GROUP_COUNTS = {
    "frame_000088_t000045_500000.jpg|frame_000027_t000015_000000.jpg": 10,
    "frame_000088_t000045_500000.jpg|frame_000029_t000016_000000.jpg": 9,
    "frame_000088_t000045_500000.jpg|frame_000040_t000021_500000.jpg": 8,
    "frame_000097_t000050_000000.jpg|frame_000032_t000017_500000.jpg": 9,
    "frame_000097_t000050_000000.jpg|frame_000037_t000020_000000.jpg": 8,
    "frame_000097_t000050_000000.jpg|frame_000040_t000021_500000.jpg": 10,
    "frame_000105_t000054_000000.jpg|frame_000001_t000002_000000.jpg": 21,
    "frame_000105_t000054_000000.jpg|frame_000003_t000003_000000.jpg": 9,
    "frame_000105_t000054_000000.jpg|frame_000019_t000011_000000.jpg": 9,
    "frame_000122_t000062_500000.jpg|frame_000024_t000013_500000.jpg": 8,
    "frame_000122_t000062_500000.jpg|frame_000032_t000017_500000.jpg": 8,
    "frame_000122_t000062_500000.jpg|frame_000040_t000021_500000.jpg": 9,
}


def probe_pixels(center_xy: np.ndarray) -> list[np.ndarray]:
    center = np.asarray(center_xy, dtype=float)
    if center.shape != (2,) or not np.isfinite(center).all():
        raise ValueError("probe center must be a finite pixel pair")
    return [center + np.asarray(offset) for offset in SUBPIXEL_OFFSETS]


def summarize_local_stability(ray_samples: list[dict], *, robust_extent: float) -> dict:
    if len(ray_samples) != len(SUBPIXEL_OFFSETS):
        raise ValueError("local stability requires exactly the precommitted 9 rays")
    if not math.isfinite(robust_extent) or robust_extent <= 0:
        raise ValueError("robust extent must be finite and positive")
    center_layers = ray_samples[0].get("layers", [])
    center = center_layers[0] if center_layers else None
    first_layers = [sample.get("layers", [])[:1] for sample in ray_samples]
    first_depths = [
        float(layers[0]["camera_depth"]) for layers in first_layers if layers
    ]
    first_components = [
        tuple(layers[0].get("component_ids", [])) for layers in first_layers if layers
    ]
    depth_spread = (
        float(np.percentile(first_depths, 90) - np.percentile(first_depths, 10))
        if first_depths
        else None
    )
    all_hit = len(first_depths) == len(SUBPIXEL_OFFSETS)
    same_component = bool(
        all_hit and len(set(first_components)) == 1 and first_components[0]
    )
    if center is None:
        status = "no_hit"
    elif len(center_layers) > 1:
        status = "multi_depth"
    elif not same_component:
        status = "unstable_neighborhood"
    else:
        status = "stable_front_visible"
    return {
        "status": status,
        "probe_count": len(ray_samples),
        "hit_count": len(first_depths),
        "no_hit_count": len(SUBPIXEL_OFFSETS) - len(first_depths),
        "same_connected_surface_component": same_component,
        "first_surface_depth_p10_p90_spread": depth_spread,
        "first_surface_depth_spread_normalized_by_candidate_extent": (
            depth_spread / robust_extent if depth_spread is not None else None
        ),
    }


def mapping_method_status(
    old_xyz: np.ndarray | None, new_xyz: np.ndarray | None
) -> str:
    old_ok = old_xyz is not None and np.isfinite(np.asarray(old_xyz, dtype=float)).all()
    new_ok = new_xyz is not None and np.isfinite(np.asarray(new_xyz, dtype=float)).all()
    if old_ok and new_ok:
        return "both_available"
    if old_ok:
        return "old_only"
    if new_ok:
        return "new_only"
    return "neither"


def compare_mapping_locations(
    old_xyz: np.ndarray | None, new_xyz: np.ndarray | None, *, robust_extent: float
) -> dict:
    if not math.isfinite(robust_extent) or robust_extent <= 0:
        raise ValueError("robust extent must be finite and positive")
    status = mapping_method_status(old_xyz, new_xyz)
    difference = None
    normalized = None
    if status == "both_available":
        old_point = np.asarray(old_xyz, dtype=float)
        new_point = np.asarray(new_xyz, dtype=float)
        if old_point.shape != (3,) or new_point.shape != (3,):
            raise ValueError("mapping locations must be 3D vectors")
        difference = float(np.linalg.norm(old_point - new_point))
        normalized = difference / robust_extent
    return {
        "availability": status,
        "old_new_distance_candidate_units": difference,
        "old_new_distance_normalized_by_candidate_extent": normalized,
    }


def resolve_view_mesh_name(
    filename: str, sorted_image_names: list[str], geometry_names: set[str]
) -> str:
    if len(sorted_image_names) != 16 or len(set(sorted_image_names)) != 16:
        raise ValueError("expected 16 unique sorted candidate image names")
    if filename not in sorted_image_names:
        raise ValueError("feature image is absent from the candidate image order")
    expected = {f"geometry_{index}" for index in range(16)}
    if geometry_names != expected:
        raise ValueError("GLB per-view geometry names do not match exporter contract")
    index = sorted_image_names.index(filename)
    return f"geometry_{index}"


def point_in_bounds(pixel_xy: np.ndarray, width: int, height: int) -> bool:
    point = np.asarray(pixel_xy, dtype=float)
    if point.shape != (2,) or not np.isfinite(point).all():
        return False
    return bool(0 <= point[0] < width and 0 <= point[1] < height)


def candidate_hash_gate(actual: dict[str, str], expected: dict[str, str]) -> None:
    if not expected or set(actual) != set(expected):
        raise ValueError("candidate hash set is incomplete or unexpected")
    mismatch = [key for key in sorted(expected) if actual[key] != expected[key]]
    if mismatch:
        raise ValueError(f"candidate source hashes changed: {mismatch}")


def spatial_summary(points: np.ndarray, *, bins: int = 8) -> dict:
    xyz = np.asarray(points, dtype=float)
    if xyz.ndim != 2 or xyz.shape[1] != 3 or not np.isfinite(xyz).all():
        raise ValueError("spatial support must be finite Nx3 points")
    if bins <= 0:
        raise ValueError("spatial bins must be positive")
    if not len(xyz):
        return {
            "count": 0,
            "robust_extent": None,
            "pca_axis_stddev_ratios": [],
            "occupied_grid_cells": 0,
        }
    low, high = np.percentile(xyz, [1, 99], axis=0)
    robust_extent = float(np.linalg.norm(high - low))
    centered = xyz - xyz.mean(axis=0)
    eigenvalues = np.maximum(np.linalg.eigvalsh(centered.T @ centered / len(xyz)), 0)[
        ::-1
    ]
    ratios = (
        (np.sqrt(eigenvalues / eigenvalues[0])).tolist()
        if eigenvalues[0] > 0
        else [0.0] * 3
    )
    span = np.maximum(high - low, np.finfo(float).eps)
    normalized = np.clip((xyz - low) / span, 0.0, np.nextafter(1.0, 0.0))
    cells = np.floor(normalized * bins).astype(int)
    occupied = len({tuple(int(value) for value in row) for row in cells})
    return {
        "count": len(xyz),
        "robust_extent_candidate_units": robust_extent,
        "percentile_1_99_min": low.tolist(),
        "percentile_1_99_max": high.tolist(),
        "pca_axis_stddev_ratios": ratios,
        "occupied_grid_cells": occupied,
        "grid_dimensions": [bins, bins, bins],
    }


def categorize_candidate_location(
    camera_point: np.ndarray,
    candidate_world_from_scene: np.ndarray,
    *,
    cam_from_world: np.ndarray,
    params: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Convert a ray hit to candidate world and reproject it through COLMAP pose."""
    scene_point = np.asarray(camera_point, dtype=float)
    if scene_point.shape != (3,) or not np.isfinite(scene_point).all():
        raise ValueError("scene ray-hit point must be finite XYZ")
    world_transform = validate_rigid_transform(candidate_world_from_scene)
    point_world = transform_points(scene_point[None, :], world_transform)[0]
    camera_from_world = np.asarray(cam_from_world, dtype=float)
    p = camera_from_world[:3, :3] @ point_world + camera_from_world[:3, 3]
    pixel, depth = project_camera_point(p, params)
    return point_world, np.array([pixel[0], pixel[1], depth])
