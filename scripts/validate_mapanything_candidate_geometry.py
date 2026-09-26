#!/usr/bin/env python3
"""Read-only internal geometry checks for the existing MapAnything 16-view candidate."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import shutil
import sqlite3
import sys
from collections import Counter
from itertools import pairwise as adjacent_pairs
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))
ARTIFACT_ROOT = REPO / "results/mapanything/main-front/gpu-run-v1"
INPUT_MANIFEST = ARTIFACT_ROOT / "candidate-16-input-manifest.json"
INPUT_DIR = ARTIFACT_ROOT / "inputs/candidate-16"
OUTPUT_DIR = ARTIFACT_ROOT / "candidate-16-remediation-002-output"
SPARSE_DIR = OUTPUT_DIR / "sparse"
GLB_PATH = OUTPUT_DIR / "dense_mesh.glb"
REPORT_PATH = ARTIFACT_ROOT / "m7-candidate-16-report.json"
M7_MANIFEST = ARTIFACT_ROOT / "candidate-16-m7-manifest.json"
ANALYSIS_DIR = ARTIFACT_ROOT / "geometry-validation-v1"
EXPECTED_HASHES = {
    "dense_mesh.glb": "28cfffa43ee59c5f90190992ee82ca6cb7e5110757fe8b789e88533ecc2b38c1",
    "cameras.bin": "36936b3893573db613a231c5ca9e9035bf844e6988f006a259571c68a30203cd",
    "images.bin": "a0b2664f755f731b53f6e0f34b7dbb548fe30d045ac3642648f8625c9bd7402c",
    "points3D.bin": "6d56ab5492b422fe7bc2a0d47419f79fcfa8870c09b26e1b784a17c9f7f0fca6",
    "points.ply": "17fc44b9a8a66f3bc6371f399df3c0bcdda85c4322ac89b3c62b93a6e19349f8",
}
SPARSE_FILES = ("cameras.bin", "images.bin", "points3D.bin", "points.ply")
PAIRWISE_PROVENANCE = "intrinsics_conditioned_8point_E_from_verified_matches"
MAX_IMAGE_ID = 2**31 - 1
SAMPLE_SEED = 20260926
PROTECTED_RAW_RELATIVE = Path(
    "results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper"
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_primary_hashes(
    paths: dict[str, Path], expected_hashes: dict[str, str] | None = None
) -> dict[str, str]:
    actual = {name: sha256_file(path) for name, path in paths.items()}
    expected_values = EXPECTED_HASHES if expected_hashes is None else expected_hashes
    if not expected_values or not set(expected_values).issubset(paths):
        raise ValueError(
            "expected artifact hashes must name supplied primary artifacts"
        )
    for name, expected in expected_values.items():
        if actual.get(name) != expected:
            raise ValueError(f"candidate provenance hash mismatch for {name}")
    return actual


def validate_input_manifest(manifest_path: Path, input_dir: Path) -> list[dict]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries = manifest.get("images")
    if not isinstance(entries, list) or len(entries) != 16:
        raise ValueError("expected exactly 16 manifest image entries")
    names = [entry.get("filename") for entry in entries]
    if any(not isinstance(name, str) for name in names) or len(set(names)) != 16:
        raise ValueError("manifest image names must be unique strings")
    actual_names = {
        path.name
        for path in input_dir.iterdir()
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    }
    if actual_names != set(names):
        raise ValueError("input directory image membership differs from manifest")
    for entry in entries:
        image_path = input_dir / entry["filename"]
        if not image_path.is_file():
            raise ValueError(f"manifest input is missing: {entry['filename']}")
        if sha256_file(image_path) != entry.get("sha256"):
            raise ValueError(f"manifest input hash mismatch: {entry['filename']}")
        timestamp = entry.get("timestamp_seconds")
        if not isinstance(timestamp, (int, float)) or not math.isfinite(timestamp):
            raise ValueError(f"invalid timestamp for {entry['filename']}")
    return sorted(
        entries, key=lambda item: (item["timestamp_seconds"], item["filename"])
    )


def camera_center(cam_from_world: np.ndarray) -> np.ndarray:
    pose = np.asarray(cam_from_world, dtype=float)
    if pose.shape != (3, 4) or not np.isfinite(pose).all():
        raise ValueError("cam_from_world must be a finite 3x4 matrix")
    rotation, translation = pose[:, :3], pose[:, 3]
    return -rotation.T @ translation


def relative_rotation_degrees(
    first_world_to_camera: np.ndarray, second_world_to_camera: np.ndarray
) -> float:
    first = np.asarray(first_world_to_camera, dtype=float)
    second = np.asarray(second_world_to_camera, dtype=float)
    relative = second @ first.T
    cosine = float(np.clip((np.trace(relative) - 1.0) / 2.0, -1.0, 1.0))
    return math.degrees(math.acos(cosine))


def percentile_summary(values: list[float] | np.ndarray) -> dict:
    data = np.asarray(values, dtype=float)
    data = data[np.isfinite(data)]
    if not len(data):
        return {
            "count": 0,
            "min": None,
            "median": None,
            "mean": None,
            "p90": None,
            "p95": None,
            "p99": None,
            "max": None,
        }
    return {
        "count": len(data),
        "min": float(np.min(data)),
        "median": float(np.median(data)),
        "mean": float(np.mean(data)),
        "p90": float(np.percentile(data, 90)),
        "p95": float(np.percentile(data, 95)),
        "p99": float(np.percentile(data, 99)),
        "max": float(np.max(data)),
    }


def track_length_summary(lengths: list[int] | np.ndarray) -> dict:
    data = np.asarray(lengths, dtype=int)
    if not len(data) or np.any(data < 0):
        raise ValueError("Point3D tracks must have non-negative length")
    return {
        "min": int(np.min(data)),
        "median": float(np.median(data)),
        "mean": float(np.mean(data)),
        "p90": float(np.percentile(data, 90)),
        "p95": float(np.percentile(data, 95)),
        "max": int(np.max(data)),
        "counts": {
            "length_0": int(np.count_nonzero(data == 0)),
            "length_1": int(np.count_nonzero(data == 1)),
            "length_2": int(np.count_nonzero(data == 2)),
            "length_ge_3": int(np.count_nonzero(data >= 3)),
            "length_ge_4": int(np.count_nonzero(data >= 4)),
            "length_ge_6": int(np.count_nonzero(data >= 6)),
            "length_ge_10": int(np.count_nonzero(data >= 10)),
        },
        "observations_on_2_view_tracks": int(2 * np.count_nonzero(data == 2)),
        "observations_on_single_view_tracks": int(np.count_nonzero(data == 1)),
        "unobserved_point3d_count": int(np.count_nonzero(data == 0)),
    }


def pairwise_pose_allowed(config: int) -> bool:
    """Only COLMAP CALIBRATED / UNCALIBRATED configs imply a translation-bearing pose."""
    return config in (2, 3)


def map_source_pixels_to_preprocessed(
    points: np.ndarray,
    source_width: int,
    source_height: int,
    target_width: int,
    target_height: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Map source pixels through MapAnything's aspect-preserving resize + center crop."""
    if min(source_width, source_height, target_width, target_height) <= 0:
        raise ValueError("image dimensions must be positive")
    coordinates = np.asarray(points, dtype=float)
    if (
        coordinates.ndim != 2
        or coordinates.shape[1] != 2
        or not np.isfinite(coordinates).all()
    ):
        raise ValueError("source pixels must be a finite Nx2 array")
    scale = max(target_width / source_width, target_height / source_height) + 1e-8
    resized_width, resized_height = np.floor(
        np.array([source_width, source_height]) * scale
    ).astype(int)
    crop_left = (resized_width - target_width) // 2
    crop_top = (resized_height - target_height) // 2
    mapped = coordinates * scale - np.array([crop_left, crop_top])
    inside = (
        (mapped[:, 0] >= 0)
        & (mapped[:, 0] < target_width)
        & (mapped[:, 1] >= 0)
        & (mapped[:, 1] < target_height)
    )
    return mapped, inside


def model_membership_summary(
    image_membership: list[tuple[str, bool]], expected_names: set[str]
) -> dict:
    names = [name for name, _ in image_membership]
    if len(names) != len(set(names)):
        raise ValueError("duplicate image names in exported reconstruction")
    present = set(names)
    registered = {name for name, is_registered in image_membership if is_registered}
    return {
        "image_names_exactly_match_manifest": present == expected_names,
        "registered_image_count": len(registered),
        "unregistered_expected_images": sorted(expected_names & present - registered),
        "missing_expected_images": sorted(expected_names - present),
        "unexpected_images": sorted(present - expected_names),
    }


def robust_upper_outliers(
    values: list[float] | np.ndarray, *, mad_scale: float = 3.0
) -> tuple[float, float, np.ndarray]:
    data = np.asarray(values, dtype=float)
    if not len(data):
        return 0.0, 0.0, np.zeros(0, dtype=bool)
    median = float(np.median(data))
    mad = float(np.median(np.abs(data - median)))
    limit = median + mad_scale * 1.4826 * mad
    flagged = data > limit if mad > 0 else data > median
    return median, mad, flagged


def _robust_extent(points: np.ndarray) -> dict:
    points = np.asarray(points, dtype=float)
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError("geometry points must be a finite Nx3 array")
    low, high = np.percentile(points, [1, 99], axis=0)
    full_low, full_high = points.min(axis=0), points.max(axis=0)
    robust_size, full_size = high - low, full_high - full_low
    centered = points - np.mean(points, axis=0)
    eigenvalues = np.maximum(np.linalg.eigvalsh(centered.T @ centered / len(points)), 0)
    eigenvalues = eigenvalues[::-1]
    total = float(eigenvalues.sum())
    grid_points = points[(points >= low).all(axis=1) & (points <= high).all(axis=1)]
    if len(grid_points):
        bins = np.histogramdd(
            grid_points, bins=(16, 16, 16), range=list(zip(low, high, strict=True))
        )[0]
        occupied = bins[bins > 0]
        density = {
            "occupied_16cube_voxels": len(occupied),
            "voxels_with_points": int(np.count_nonzero(bins)),
            "points_in_top_1_percent_voxels_fraction": float(
                np.sort(occupied)[-max(1, math.ceil(len(occupied) * 0.01)) :].sum()
                / len(grid_points)
            ),
            "maximum_voxel_count": int(occupied.max()),
        }
    else:
        density = {"occupied_16cube_voxels": 0, "voxels_with_points": 0}
    return {
        "coordinate_units": "unspecified_arbitrary_reconstruction_units",
        "full_bbox": {
            "min": full_low.tolist(),
            "max": full_high.tolist(),
            "extent": full_size.tolist(),
        },
        "percentile_1_99_bbox": {
            "min": low.tolist(),
            "max": high.tolist(),
            "extent": robust_size.tolist(),
        },
        "full_diagonal": float(np.linalg.norm(full_size)),
        "percentile_1_99_diagonal": float(np.linalg.norm(robust_size)),
        "robust_to_full_diagonal_ratio": float(
            np.linalg.norm(robust_size) / np.linalg.norm(full_size)
        )
        if np.linalg.norm(full_size)
        else None,
        "pca_eigenvalues_descending": eigenvalues.tolist(),
        "pca_axis_stddev_ratios": (np.sqrt(eigenvalues / eigenvalues[0])).tolist()
        if eigenvalues[0]
        else [0.0, 0.0, 0.0],
        "pca_variance_fraction": (eigenvalues / total).tolist()
        if total
        else [0.0, 0.0, 0.0],
        "outside_1_99_bbox_fraction": float(1 - len(grid_points) / len(points)),
        "density_concentration": density,
    }


def _camera_model_name(camera) -> str:
    model = camera.model
    return getattr(model, "name", str(model).split(".")[-1])


def _project(camera, camera_points: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    model = _camera_model_name(camera)
    p = np.asarray(camera.params, dtype=float)
    xyz = np.asarray(camera_points, dtype=float)
    z = xyz[:, 2]
    valid = np.isfinite(xyz).all(axis=1) & (z > 0)
    normalized = np.zeros((len(xyz), 2), dtype=float)
    normalized[valid] = xyz[valid, :2] / z[valid, None]
    if model == "PINHOLE":
        fx, fy, cx, cy = p[:4]
        pixels = normalized * [fx, fy] + [cx, cy]
    elif model == "SIMPLE_PINHOLE":
        f, cx, cy = p[:3]
        pixels = normalized * f + [cx, cy]
    elif model == "SIMPLE_RADIAL":
        f, cx, cy, k1 = p[:4]
        r2 = np.sum(normalized * normalized, axis=1)
        pixels = normalized * (f * (1 + k1 * r2))[:, None] + [cx, cy]
    elif model == "RADIAL":
        f, cx, cy, k1, k2 = p[:5]
        r2 = np.sum(normalized * normalized, axis=1)
        pixels = normalized * (f * (1 + k1 * r2 + k2 * r2**2))[:, None] + [cx, cy]
    elif model == "OPENCV":
        fx, fy, cx, cy, k1, k2, p1, p2 = p[:8]
        x, y = normalized.T
        r2 = x * x + y * y
        radial = 1 + k1 * r2 + k2 * r2 * r2
        xd = x * radial + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)
        yd = y * radial + p1 * (r2 + 2 * y * y) + 2 * p2 * x * y
        pixels = np.column_stack((fx * xd + cx, fy * yd + cy))
    else:
        raise ValueError(f"reprojection unsupported for exported camera model {model}")
    return pixels, valid


def analyze_colmap_model(
    sparse_dir: Path, timestamped_entries: list[dict], pycolmap
) -> dict:
    reconstruction = pycolmap.Reconstruction(str(sparse_dir))
    loaded_images = list(reconstruction.images.values())
    expected_names = {entry["filename"] for entry in timestamped_entries}
    membership = model_membership_summary(
        [(image.name, bool(image.registered)) for image in loaded_images],
        expected_names,
    )
    images = {image.name: image for image in loaded_images}
    cameras = reconstruction.cameras
    points = reconstruction.points3D
    points_by_id = {int(point_id): point for point_id, point in points.items()}
    if set(images) != expected_names or len(images) != 16:
        raise ValueError(
            "exported COLMAP image membership differs from the exact 16-image manifest"
        )
    image_ids = [image.image_id for image in images.values()]
    point_ids = [int(point_id) for point_id in points]
    if len(set(image_ids)) != len(image_ids) or len(set(point_ids)) != len(point_ids):
        raise ValueError("duplicate image or Point3D IDs")

    local_issues = Counter()
    if membership["unregistered_expected_images"]:
        local_issues["expected_images_not_registered"] = len(
            membership["unregistered_expected_images"]
        )
    images_by_id = {image.image_id: image for image in images.values()}
    pose_by_name = {}
    center_by_name = {}
    camera_summary = {}
    image_rows = []
    residual_blocks = []
    lengths = []
    point_coordinates = []
    observation_total = 0
    for point_id, point in points.items():
        xyz = np.asarray(point.xyz, dtype=float)
        if xyz.shape != (3,) or not np.isfinite(xyz).all():
            local_issues["nonfinite_points3d"] += 1
        else:
            point_coordinates.append(xyz)
        track = list(point.track.elements)
        lengths.append(len(track))
        if len({(item.image_id, item.point2D_idx) for item in track}) != len(track):
            local_issues["duplicate_track_elements"] += 1
        observation_total += len(track)
        for item in track:
            image = images_by_id.get(item.image_id)
            if image is None or item.point2D_idx >= image.num_points2D():
                local_issues["invalid_track_references"] += 1
                continue
            if not image.point2D(item.point2D_idx).has_point3D() or int(
                image.point2D(item.point2D_idx).point3D_id
            ) != int(point_id):
                local_issues["asymmetric_track_references"] += 1

    for entry in timestamped_entries:
        name = entry["filename"]
        image = images[name]
        camera = cameras[image.camera_id]
        params = np.asarray(camera.params, dtype=float)
        if not np.isfinite(params).all() or camera.width <= 0 or camera.height <= 0:
            local_issues["invalid_camera_parameters"] += 1
        pose = np.asarray(image.cam_from_world.matrix(), dtype=float)
        if pose.shape != (3, 4) or not np.isfinite(pose).all():
            local_issues["invalid_pose"] += 1
            continue
        rotation = pose[:, :3]
        if not np.allclose(
            rotation @ rotation.T, np.eye(3), atol=1e-5
        ) or not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-5):
            local_issues["invalid_rotation"] += 1
        q = np.asarray(image.cam_from_world.rotation.quat, dtype=float)
        if not np.isfinite(q).all() or not np.isclose(
            np.linalg.norm(q), 1.0, atol=1e-6
        ):
            local_issues["invalid_quaternion"] += 1
        center = camera_center(pose)
        pose_by_name[name] = pose
        center_by_name[name] = center
        camera_summary[name] = {
            "camera_id": image.camera_id,
            "model": _camera_model_name(camera),
            "width": camera.width,
            "height": camera.height,
            "parameters": params.tolist(),
            "pose_rotation": rotation.tolist(),
            "pose_translation": pose[:, 3].tolist(),
            "camera_center": center.tolist(),
            "pose_quaternion_norm": float(np.linalg.norm(q)),
        }
        observations = []
        pixels = []
        xyzs = []
        bad_points = 0
        for point2D in image.points2D:
            if not point2D.has_point3D():
                continue
            point = points_by_id.get(int(point2D.point3D_id))
            if point is None:
                local_issues["observation_missing_point"] += 1
                bad_points += 1
                continue
            xyz = np.asarray(point.xyz, dtype=float)
            if not np.isfinite(xyz).all():
                bad_points += 1
                continue
            pixels.append(np.asarray(point2D.xy, dtype=float))
            xyzs.append(xyz)
            observations.append(point2D.point3D_id)
        if pixels:
            camera_xyz = (rotation @ np.asarray(xyzs).T).T + pose[:, 3]
            projected, front = _project(camera, camera_xyz)
            observed = np.asarray(pixels, dtype=float)
            residual = np.linalg.norm(projected - observed, axis=1)
            if not np.isfinite(residual).all():
                local_issues["nonfinite_reprojection"] += int(
                    np.count_nonzero(~np.isfinite(residual))
                )
            residual_blocks.append(residual[front & np.isfinite(residual)])
            bad_points += int(np.count_nonzero(~front))
            image_residual = residual[front & np.isfinite(residual)]
        else:
            image_residual = np.array([], dtype=float)
        image_rows.append(
            {
                "filename": name,
                "timestamp_seconds": float(entry["timestamp_seconds"]),
                "image_id": image.image_id,
                "camera_id": image.camera_id,
                "registered": bool(image.registered),
                "point2d_count": int(image.num_points2D()),
                "point3d_observation_count": int(image.num_points3D),
                "track_reference_issues": bad_points,
                "reprojection_px": percentile_summary(image_residual),
            }
        )

    all_xyz = np.asarray(point_coordinates, dtype=float)
    residuals = (
        np.concatenate(residual_blocks)
        if residual_blocks
        else np.array([], dtype=float)
    )
    track_distribution = track_length_summary(lengths)
    model_report = {
        **membership,
        "expected_image_count": len(expected_names),
        "camera_count": len(cameras),
        "camera_models": dict(
            Counter(_camera_model_name(camera) for camera in cameras.values())
        ),
        "camera_parameters_finite": all(
            np.isfinite(camera.params).all() for camera in cameras.values()
        ),
        "point3d_count": len(points),
        "observation_count": observation_total,
        "track_length": track_distribution,
        "integrity_issues": dict(local_issues),
        "integrity_valid": not local_issues,
        "per_image": image_rows,
        "lowest_support_images": sorted(
            (
                {
                    "filename": row["filename"],
                    "point3d_observation_count": row["point3d_observation_count"],
                }
                for row in image_rows
            ),
            key=lambda row: (row["point3d_observation_count"], row["filename"]),
        )[:5],
        "reprojection_residual_px": percentile_summary(residuals),
        "reprojection_interpretation": "export-specific 2D-3D reprojection consistency in the exported image pixel grid; generated correspondences are not independent calibration or physical ground truth",
        "reprojection_valid_projection_count": len(residuals),
        "point3d_coordinates": _robust_extent(all_xyz),
        "camera_pose_by_filename": {
            name: {
                "rotation_world_to_camera": pose[:, :3].tolist(),
                "translation_world_to_camera": pose[:, 3].tolist(),
                "center_world": center_by_name[name].tolist(),
            }
            for name, pose in pose_by_name.items()
        },
        "camera_parameters_by_filename": camera_summary,
        "poses_by_name": pose_by_name,
        "centers_by_name": center_by_name,
        "cameras_by_name": camera_summary,
    }
    return model_report


def analyze_trajectory(
    entries: list[dict], centers: dict[str, np.ndarray], poses: dict[str, np.ndarray]
) -> dict:
    ordered = sorted(
        entries, key=lambda item: (item["timestamp_seconds"], item["filename"])
    )
    centers_list = [
        np.asarray(centers[item["filename"]], dtype=float) for item in ordered
    ]
    pair_distances = np.linalg.norm(
        np.asarray(centers_list)[:, None] - np.asarray(centers_list)[None, :], axis=2
    )
    upper = pair_distances[np.triu_indices(len(ordered), 1)]
    robust_extent = float(np.percentile(upper, 95)) if len(upper) else 0.0
    steps = []
    distances = []
    rotations = []
    for first, second in adjacent_pairs(ordered):
        delta_t = float(second["timestamp_seconds"] - first["timestamp_seconds"])
        distance = float(
            np.linalg.norm(centers[second["filename"]] - centers[first["filename"]])
        )
        angle = relative_rotation_degrees(
            poses[first["filename"]][:, :3], poses[second["filename"]][:, :3]
        )
        distances.append(distance)
        rotations.append(angle)
        steps.append(
            {
                "from": first["filename"],
                "to": second["filename"],
                "timestamp_gap_seconds": delta_t,
                "camera_center_distance": distance,
                "normalized_center_step": distance / robust_extent
                if robust_extent
                else None,
                "relative_rotation_degrees": angle,
                "center_speed_per_second": distance / delta_t if delta_t > 0 else None,
            }
        )
    speeds = [item["center_speed_per_second"] for item in steps]
    angular_speeds = [
        item["relative_rotation_degrees"] / item["timestamp_gap_seconds"]
        for item in steps
    ]
    center_median, center_mad, center_outliers = robust_upper_outliers(speeds)
    rotation_median, rotation_mad, rotation_outliers = robust_upper_outliers(
        angular_speeds
    )
    for index, item in enumerate(steps):
        item["center_speed_robust_outlier"] = bool(center_outliers[index])
        item["rotation_speed_robust_outlier"] = bool(rotation_outliers[index])
    duplicate_tolerance = max(robust_extent * 1e-9, 1e-12)
    collapsed_pairs = []
    for index, first in enumerate(ordered):
        for second_index in range(index + 1, len(ordered)):
            second = ordered[second_index]
            distance = float(
                np.linalg.norm(centers[second["filename"]] - centers[first["filename"]])
            )
            if distance <= duplicate_tolerance:
                collapsed_pairs.append(
                    {
                        "first": first["filename"],
                        "second": second["filename"],
                        "distance": distance,
                    }
                )
    return {
        "ordering": [
            {
                "filename": item["filename"],
                "timestamp_seconds": item["timestamp_seconds"],
            }
            for item in ordered
        ],
        "robust_trajectory_extent_definition": "95th percentile of all pairwise camera-center distances in arbitrary reconstruction units",
        "robust_trajectory_extent": robust_extent,
        "consecutive_center_distance": percentile_summary(distances),
        "consecutive_rotation_degrees": percentile_summary(rotations),
        "center_speed_mad_outlier_rule": {
            "median": center_median,
            "mad": center_mad,
            "upper_limit": center_median + 3 * 1.4826 * center_mad,
        },
        "rotation_speed_mad_outlier_rule": {
            "median": rotation_median,
            "mad": rotation_mad,
            "upper_limit": rotation_median + 3 * 1.4826 * rotation_mad,
        },
        "near_duplicate_center_pairs_at_1e-9_extent": collapsed_pairs,
        "steps": steps,
    }


def _component_edges(faces: np.ndarray) -> tuple[int, int]:
    edges = np.concatenate(
        (faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]), axis=0
    )
    edges.sort(axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    return int(np.count_nonzero(counts == 1)), int(np.count_nonzero(counts > 2))


def transform_scene_vertices(vertices: np.ndarray, transform: np.ndarray) -> np.ndarray:
    points = np.asarray(vertices, dtype=float)
    matrix = np.asarray(transform, dtype=float)
    if points.ndim != 2 or points.shape[1] != 3 or not np.isfinite(points).all():
        raise ValueError("scene vertices must be a finite Nx3 array")
    if matrix.shape != (4, 4) or not np.isfinite(matrix).all():
        raise ValueError("scene transform must be a finite 4x4 matrix")
    if not np.allclose(matrix[3], [0.0, 0.0, 0.0, 1.0], atol=1e-8):
        raise ValueError("scene transform must be affine")
    return points @ matrix[:3, :3].T + matrix[:3, 3]


def cross_view_vertex_consistency(
    meshes: list[dict], *, robust_extent: float, sample_limit: int = 512
) -> dict:
    """Describe same-frame vertex proximity in the GLB's shared scene coordinates."""
    if sample_limit <= 0:
        raise ValueError("sample_limit must be positive")
    if len(meshes) < 2:
        return {
            "status": "insufficient_scene_nodes",
            "pair_count": 0,
            "pairs": [],
        }
    if not math.isfinite(robust_extent) or robust_extent <= 0:
        raise ValueError("robust_extent must be finite and positive")

    samples = []
    for mesh in meshes:
        vertices = np.asarray(mesh["world_vertices"], dtype=float)
        if (
            vertices.ndim != 2
            or vertices.shape[1] != 3
            or not np.isfinite(vertices).all()
        ):
            raise ValueError("cross-view vertices must be finite Nx3 arrays")
        if not len(vertices):
            samples.append(np.empty((0, 3), dtype=float))
            continue
        indices = np.linspace(
            0, len(vertices) - 1, min(len(vertices), sample_limit), dtype=np.int64
        )
        samples.append(vertices[indices])

    pairs = []
    for first_index, first in enumerate(meshes):
        for second_index in range(first_index + 1, len(meshes)):
            first_points, second_points = samples[first_index], samples[second_index]
            if not len(first_points) or not len(second_points):
                continue
            pair_distances = np.linalg.norm(
                first_points[:, None, :] - second_points[None, :, :], axis=2
            )
            forward = pair_distances.min(axis=1)
            reverse = pair_distances.min(axis=0)
            distances = np.concatenate((forward, reverse))
            normalized = distances / robust_extent
            pairs.append(
                {
                    "first_geometry": first["name"],
                    "first_source_image": first.get("source_image_filename"),
                    "second_geometry": meshes[second_index]["name"],
                    "second_source_image": meshes[second_index].get(
                        "source_image_filename"
                    ),
                    "sample_count_first": len(first_points),
                    "sample_count_second": len(second_points),
                    "symmetric_nearest_vertex_distance_extent_ratio": percentile_summary(
                        normalized
                    ),
                    "fraction_within_extent_ratio": {
                        str(ratio): float(np.mean(normalized <= ratio))
                        for ratio in (0.0025, 0.005, 0.01, 0.02)
                    },
                }
            )
    return {
        "status": "measured",
        "metric": "symmetric nearest distance between deterministic, evenly indexed per-node vertex samples, normalized by combined 1-99 percentile scene extent",
        "sampling_limit_per_node": sample_limit,
        "pair_count": len(pairs),
        "diagnostic_bins_only": True,
        "threshold_ratios_are_not_acceptance_criteria": True,
        "pairs": pairs,
    }


def analyze_mesh(
    glb_path: Path, ordered_entries: list[dict] | None = None
) -> tuple[dict, list[dict]]:
    import open3d as o3d
    import trimesh

    scene = trimesh.load(glb_path, force="scene", process=False)
    meshes = []
    for node in scene.graph.nodes_geometry:
        transform, geometry_name = scene.graph.get(node)
        geometry = scene.geometry[geometry_name]
        vertices = np.asarray(geometry.vertices, dtype=float)
        faces = np.asarray(geometry.faces, dtype=np.int64)
        if not np.isfinite(vertices).all() or faces.ndim != 2 or faces.shape[1] != 3:
            raise ValueError(f"invalid mesh geometry {geometry_name}")
        if faces.size and (faces.min() < 0 or faces.max() >= len(vertices)):
            raise ValueError(f"face index outside vertex array for {geometry_name}")
        world_vertices = transform_scene_vertices(vertices, transform)
        if not np.isfinite(world_vertices).all():
            raise ValueError(f"nonfinite transformed vertices in {geometry_name}")
        index_match = re.fullmatch(r"geometry_(\d+)", geometry_name)
        source_index = int(index_match.group(1)) if index_match else None
        source_entry = (
            ordered_entries[source_index]
            if ordered_entries is not None
            and source_index is not None
            and source_index < len(ordered_entries)
            else None
        )
        meshes.append(
            {
                "name": geometry_name,
                "node": node,
                "transform": np.asarray(transform, dtype=float),
                "source_image_index": source_index if source_entry else None,
                "source_image_filename": source_entry["filename"]
                if source_entry
                else None,
                "geometry": geometry,
                "vertices": vertices,
                "world_vertices": world_vertices,
                "faces": faces,
                "colors": np.asarray(geometry.visual.vertex_colors)
                if geometry.visual.kind == "vertex"
                else None,
            }
        )
    if not meshes:
        raise ValueError("GLB contains no mesh nodes")

    mesh_rows = []
    all_points = []
    all_face_count = 0
    all_area = 0.0
    component_face_counts = []
    aggregate = Counter()
    for mesh in meshes:
        vertices, faces = mesh["vertices"], mesh["faces"]
        all_points.append(mesh["world_vertices"])
        all_face_count += len(faces)
        edges_open, edges_nonmanifold = _component_edges(faces)
        aggregate["boundary_edges"] += edges_open
        aggregate["nonmanifold_edges"] += edges_nonmanifold
        triangles = mesh["world_vertices"][faces]
        side_a = np.linalg.norm(triangles[:, 1] - triangles[:, 0], axis=1)
        side_b = np.linalg.norm(triangles[:, 2] - triangles[:, 1], axis=1)
        side_c = np.linalg.norm(triangles[:, 0] - triangles[:, 2], axis=1)
        areas = (
            np.linalg.norm(
                np.cross(
                    triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]
                ),
                axis=1,
            )
            * 0.5
        )
        nonzero_areas = areas[areas > 0]
        median_area = float(np.median(nonzero_areas)) if len(nonzero_areas) else 0.0
        near_zero = areas <= max(1e-20, median_area * 1e-12)
        all_area += float(areas.sum())
        aspect = np.maximum.reduce((side_a**2, side_b**2, side_c**2)) / np.maximum(
            4 * math.sqrt(3) * areas, 1e-30
        )
        duplicate_vertices = len(vertices) - len(
            np.unique(mesh["world_vertices"], axis=0)
        )
        used_vertices = np.unique(faces)
        duplicate_faces = len(faces) - len(np.unique(np.sort(faces, axis=1), axis=0))
        topology = o3d.geometry.TriangleMesh(
            o3d.utility.Vector3dVector(vertices), o3d.utility.Vector3iVector(faces)
        )
        _labels, counts, _component_areas = topology.cluster_connected_triangles()
        count_array = np.asarray(counts, dtype=int)
        component_face_counts.extend(count_array.tolist())
        small = int(
            np.count_nonzero(count_array <= max(1, math.ceil(len(faces) * 0.001)))
        )
        mesh_rows.append(
            {
                "geometry_name": mesh["name"],
                "scene_node": str(
                    mesh["node"],
                ),
                "source_image_index": mesh["source_image_index"],
                "source_image_filename": mesh["source_image_filename"],
                "scene_transform_matrix": mesh["transform"].tolist(),
                "vertices": len(vertices),
                "faces": len(faces),
                "face_area_sum": float(areas.sum()),
                "zero_area_faces": int(np.count_nonzero(areas == 0)),
                "near_zero_area_faces": int(np.count_nonzero(near_zero)),
                "near_zero_area_fraction": float(np.mean(near_zero))
                if len(near_zero)
                else None,
                "triangle_aspect_ratio_p50_p95_max": [
                    float(np.percentile(aspect, p)) for p in (50, 95, 100)
                ],
                "duplicate_vertex_count": int(duplicate_vertices),
                "unreferenced_vertex_count": int(len(vertices) - len(used_vertices)),
                "duplicate_face_count": int(duplicate_faces),
                "boundary_edge_count": edges_open,
                "nonmanifold_edge_count": edges_nonmanifold,
                "connected_triangle_components": len(count_array),
                "largest_component_face_count": int(count_array.max())
                if len(count_array)
                else 0,
                "largest_component_face_fraction_within_source_mesh": float(
                    count_array.max() / len(faces)
                )
                if len(count_array) and len(faces)
                else None,
                "small_components_at_most_0_1_percent_source_faces": small,
                "watertight": bool(topology.is_watertight()),
                "edge_manifold_allowing_boundary": bool(
                    topology.is_edge_manifold(allow_boundary_edges=True)
                ),
                "vertex_manifold": bool(topology.is_vertex_manifold()),
                "vertex_color_available": mesh["colors"] is not None,
            }
        )

    world_points = np.concatenate(all_points, axis=0)
    robust_scene_extent = _robust_extent(world_points)["percentile_1_99_diagonal"]
    component_faces = np.asarray(component_face_counts, dtype=int)
    mesh_report = {
        "scene_node_count": len(meshes),
        "vertex_count": int(sum(len(mesh["vertices"]) for mesh in meshes)),
        "face_count": all_face_count,
        "finite_vertices": len(world_points),
        "finite_faces": all_face_count,
        "face_index_integrity": True,
        "finite_vertex_integrity": True,
        "surface_area_sum_arbitrary_units_squared": all_area,
        "connected_triangle_component_count_without_cross_node_welding": len(
            component_faces
        ),
        "largest_component_face_count": int(component_faces.max())
        if len(component_faces)
        else 0,
        "largest_component_face_fraction": float(component_faces.max() / all_face_count)
        if len(component_faces) and all_face_count
        else None,
        "component_face_count_distribution": percentile_summary(component_faces),
        "source_meshes_are_separate_scene_nodes": True,
        "source_image_mapping": "geometry_N maps to sorted input image index N from the pinned exporter: demo_colmap.py sorts image paths and predictions_to_glb adds per-view meshes in prediction order",
        "component_count_caveat": "components are triangle-connectivity components within each source node; no cross-view vertex welding was performed",
        "boundary_edge_count": int(aggregate["boundary_edges"]),
        "nonmanifold_edge_count": int(aggregate["nonmanifold_edges"]),
        "robust_geometry": _robust_extent(world_points),
        "cross_view_vertex_consistency": cross_view_vertex_consistency(
            meshes, robust_extent=robust_scene_extent
        ),
        "per_source_mesh": mesh_rows,
        "watertight_source_mesh_count": sum(
            bool(row["watertight"]) for row in mesh_rows
        ),
    }
    return mesh_report, meshes


def _fit_pairwise_from_verified_db(
    database_path: Path,
    entries: list[dict],
    cameras_by_name: dict,
    poses_by_name: dict,
    protected_raw_roots: tuple[Path, ...],
) -> dict:
    try:
        from scripts.diagnose_colmap_r116_local_pose import (
            fit_essential_undistorted,
            pose_from_essential,
            sampson_px,
            skew,
        )
    except ModuleNotFoundError:
        from diagnose_colmap_r116_local_pose import (
            fit_essential_undistorted,
            pose_from_essential,
            sampson_px,
            skew,
        )
    safe_path = assert_safe_sqlite_path(database_path, protected_raw_roots)
    connection = sqlite3.connect(f"{safe_path.as_uri()}?mode=ro", uri=True)
    try:
        image_rows = connection.execute(
            "SELECT image_id, name, camera_id FROM images"
        ).fetchall()
        by_name = {}
        for image_id, name, camera_id in image_rows:
            basename = Path(name).name
            if basename in by_name:
                raise ValueError(f"duplicate database image basename: {basename}")
            by_name[basename] = (int(image_id), int(camera_id))
        pairs = []
        for first, second in adjacent_pairs(entries):
            name1, name2 = first["filename"], second["filename"]
            if name1 not in by_name or name2 not in by_name:
                pairs.append(
                    {
                        "from": name1,
                        "to": name2,
                        "available": False,
                        "reason": "missing exact filename in existing verified-match database",
                    }
                )
                continue
            image1, db_camera1 = by_name[name1]
            image2, db_camera2 = by_name[name2]
            pair_id = MAX_IMAGE_ID * min(image1, image2) + max(image1, image2)
            raw_match_row = connection.execute(
                "SELECT rows FROM matches WHERE pair_id=?", (pair_id,)
            ).fetchone()
            raw_match_count = int(raw_match_row[0]) if raw_match_row else 0
            row = connection.execute(
                "SELECT rows, cols, data, config FROM two_view_geometries WHERE pair_id=?",
                (pair_id,),
            ).fetchone()
            if row is None:
                pairs.append(
                    {
                        "from": name1,
                        "to": name2,
                        "available": False,
                        "raw_match_count": raw_match_count,
                        "reason": "no stored verified geometry",
                    }
                )
                continue
            count, columns, data, config = row
            result = {
                "from": name1,
                "to": name2,
                "available": True,
                "raw_match_count": raw_match_count,
                "config": int(config),
                "verified_inlier_count": int(count),
            }
            if not count or data is None:
                result.update(
                    {
                        "pairwise_pose_eligibility": "unavailable",
                        "reason": "no verified inlier correspondences",
                    }
                )
                pairs.append(result)
                continue
            geometry = np.frombuffer(data, dtype="<u4").reshape(
                int(count), int(columns)
            )
            if image1 > image2:
                geometry = geometry[:, ::-1]
            if not pairwise_pose_allowed(int(config)):
                result.update(
                    {
                        "pairwise_pose_eligibility": "ambiguous_or_nontranslation",
                        "rotation_disagreement_degrees": None,
                    }
                )
                pairs.append(result)
                continue
            k1 = connection.execute(
                "SELECT rows, cols, data FROM keypoints WHERE image_id=?", (image1,)
            ).fetchone()
            k2 = connection.execute(
                "SELECT rows, cols, data FROM keypoints WHERE image_id=?", (image2,)
            ).fetchone()
            if k1 is None or k2 is None or columns != 2:
                result.update(
                    {
                        "pairwise_pose_eligibility": "unavailable",
                        "reason": "missing or malformed keypoint/inlier arrays",
                    }
                )
                pairs.append(result)
                continue
            if geometry.size and (
                np.any(geometry[:, 0] >= int(k1[0]))
                or np.any(geometry[:, 1] >= int(k2[0]))
            ):
                raise ValueError("verified match index outside keypoint rows")
            keypoints1 = np.frombuffer(k1[2], dtype="<f4").reshape(
                int(k1[0]), int(k1[1])
            )[:, :2]
            keypoints2 = np.frombuffer(k2[2], dtype="<f4").reshape(
                int(k2[0]), int(k2[1])
            )[:, :2]
            camera1 = cameras_by_name[name1]
            camera2 = cameras_by_name[name2]
            db_cam_rows = connection.execute(
                "SELECT camera_id, width, height FROM cameras WHERE camera_id IN (?,?)",
                (db_camera1, db_camera2),
            ).fetchall()
            db_sizes = {
                int(camera_id): (int(width), int(height))
                for camera_id, width, height in db_cam_rows
            }
            width1, height1 = db_sizes[db_camera1]
            width2, height2 = db_sizes[db_camera2]
            xy1_px, inside1 = map_source_pixels_to_preprocessed(
                keypoints1[geometry[:, 0]],
                width1,
                height1,
                camera1["width"],
                camera1["height"],
            )
            xy2_px, inside2 = map_source_pixels_to_preprocessed(
                keypoints2[geometry[:, 1]],
                width2,
                height2,
                camera2["width"],
                camera2["height"],
            )
            inside_crop = inside1 & inside2
            xy1_px, xy2_px = xy1_px[inside_crop], xy2_px[inside_crop]
            geometry = geometry[inside_crop]
            result["conditioned_fit_match_count"] = len(geometry)
            result["verified_matches_excluded_by_preprocessing_crop"] = int(
                count - len(geometry)
            )
            p1, p2 = (
                np.asarray(camera1["parameters"]),
                np.asarray(camera2["parameters"]),
            )
            if camera1["model"] != "PINHOLE" or camera2["model"] != "PINHOLE":
                result.update(
                    {
                        "pairwise_pose_eligibility": "unavailable",
                        "reason": "conditioned 8-point fit currently requires PINHOLE export",
                    }
                )
                pairs.append(result)
                continue
            x1 = (xy1_px - p1[2:4]) / p1[:2]
            x2 = (xy2_px - p2[2:4]) / p2[:2]
            if len(x1) < 8:
                result.update(
                    {
                        "pairwise_pose_eligibility": "unavailable",
                        "reason": "fewer than eight verified correspondences",
                    }
                )
                pairs.append(result)
                continue
            essential = fit_essential_undistorted(x1, x2)
            pairwise = pose_from_essential(essential, x1, x2)
            pose1, pose2 = poses_by_name[name1], poses_by_name[name2]
            final_rotation = pose2[:, :3] @ pose1[:, :3].T
            final_translation = pose2[:, 3] - final_rotation @ pose1[:, 3]
            final_essential = skew(final_translation) @ final_rotation
            focal = float(np.mean(np.concatenate((p1[:2], p2[:2]))))
            final_error = (
                sampson_px(x1, x2, final_essential, focal)
                if np.linalg.norm(final_translation) > 1e-12
                else np.array([])
            )
            delta_rotation = pairwise["rotation"] @ final_rotation.T
            result.update(
                {
                    "pairwise_pose_eligibility": PAIRWISE_PROVENANCE,
                    "conditioning_intrinsics": "exported MapAnything PINHOLE cameras; not calibration ground truth",
                    "coordinate_transform": "pinned MapAnything 3d10cf7 crop_resize_if_necessary: aspect-preserving scale then centered integer crop; correspondences outside crop excluded",
                    "pairwise_relative_rotation_degrees": float(
                        math.degrees(
                            math.acos(
                                np.clip((np.trace(pairwise["rotation"]) - 1) / 2, -1, 1)
                            )
                        )
                    ),
                    "candidate_relative_rotation_degrees": float(
                        math.degrees(
                            math.acos(
                                np.clip((np.trace(final_rotation) - 1) / 2, -1, 1)
                            )
                        )
                    ),
                    "rotation_disagreement_degrees": float(
                        math.degrees(
                            math.acos(
                                np.clip((np.trace(delta_rotation) - 1) / 2, -1, 1)
                            )
                        )
                    ),
                    "pairwise_sampson_approx_px": percentile_summary(
                        sampson_px(x1, x2, essential, focal)
                    ),
                    "candidate_pose_sampson_approx_px": percentile_summary(final_error),
                    "cheirality_positive_fraction": float(
                        pairwise["cheirality_positive"]
                        / max(1, pairwise["cheirality_total"])
                    ),
                    "image_evidence_source": "existing frozen Capture B verified two_view_geometries and keypoints, analyzed only on isolated DB+WAL working copy",
                }
            )
            pairs.append(result)
        return {
            "source": "semantic inspection working copy derived from intact historical DB + WAL; historical SHM byte identity unavailable",
            "raw_capture_b_sqlite_opened": False,
            "pairwise_provenance": PAIRWISE_PROVENANCE,
            "pairs": pairs,
        }
    finally:
        connection.close()


def assert_safe_sqlite_path(path: Path, protected_raw_roots: tuple[Path, ...]) -> Path:
    resolved = path.resolve()
    for root in protected_raw_roots:
        protected = root.resolve()
        if resolved == protected or protected in resolved.parents:
            raise ValueError(
                f"refusing SQLite path inside protected raw evidence: {path}"
            )
    return resolved


def raw_roots(repo: Path = REPO) -> tuple[Path, ...]:
    base = repo / PROTECTED_RAW_RELATIVE
    return tuple((base / f"capture-{arm}" / "raw").resolve() for arm in "AB")


def copy_sqlite_working_set(
    source_dir: Path, destination_dir: Path, protected_raw_roots: tuple[Path, ...]
) -> tuple[Path, dict]:
    source = source_dir.resolve()
    if source_dir.is_symlink() or any(
        source == root.resolve() or root.resolve() in source.parents
        for root in protected_raw_roots
    ):
        raise ValueError("source for SQLite copy must be a non-raw isolated copy")
    db_source, wal_source = source / "database.db", source / "database.db-wal"
    for source_file in (db_source, wal_source):
        if source_file.is_symlink():
            raise ValueError(
                f"SQLite working-copy input must not be a symlink: {source_file}"
            )
        assert_safe_sqlite_path(source_file, protected_raw_roots)
        if source_file.resolve().parent != source:
            raise ValueError(
                f"SQLite working-copy input escaped its isolated directory: {source_file}"
            )
    if not db_source.is_file() or not wal_source.is_file():
        raise ValueError("isolated DB+WAL source is incomplete")
    destination = destination_dir.resolve()
    assert_safe_sqlite_path(destination / "database.db", protected_raw_roots)
    if destination.exists():
        raise ValueError(f"working-copy destination already exists: {destination}")
    source_hashes = {
        name: sha256_file(source / name) for name in ("database.db", "database.db-wal")
    }
    destination.mkdir(parents=True)
    for name in source_hashes:
        shutil.copy2(source / name, destination / name)
    actual = {name: sha256_file(destination / name) for name in source_hashes}
    if source_hashes != actual:
        raise ValueError("isolated DB+WAL copy hash mismatch")
    return destination / "database.db", actual


def render_diagnostics(
    meshes: list[dict], entries: list[dict], input_dir: Path, output_dir: Path
) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    from PIL import Image, ImageDraw

    output_dir.mkdir(parents=True, exist_ok=True)
    # Deterministically sample a uniform face-index stride across all scene nodes.
    faces_total = sum(len(mesh["faces"]) for mesh in meshes)
    cap = 90_000
    stride = max(1, math.ceil(faces_total / cap))
    angles = [
        ("+X", 0, 0),
        ("-X", 0, 180),
        ("+Y", 0, 90),
        ("-Y", 0, 270),
        ("+Z", 90, 0),
        ("isometric", 30, -45),
    ]
    written = []
    for style in ("geometry", "vertex-color"):
        fig = plt.figure(figsize=(16, 10), dpi=120)
        for index, (label, elevation, azimuth) in enumerate(angles, start=1):
            ax = fig.add_subplot(2, 3, index, projection="3d")
            face_offset = 0
            all_world_triangles = []
            all_colors = []
            for mesh in meshes:
                faces = mesh["faces"]
                chosen = np.arange(0, len(faces), stride, dtype=int)
                if len(chosen):
                    selected_faces = faces[chosen]
                    selected_vertices = mesh["world_vertices"][selected_faces]
                    all_world_triangles.append(selected_vertices)
                    if style == "vertex-color" and mesh["colors"] is not None:
                        colors = mesh["colors"][selected_faces, :3].mean(axis=1) / 255.0
                        all_colors.append(colors)
                    else:
                        all_colors.append(np.tile([0.56, 0.59, 0.63], (len(chosen), 1)))
                face_offset += len(faces)
            triangles = np.concatenate(all_world_triangles, axis=0)
            face_colors = np.concatenate(all_colors, axis=0)
            collection = Poly3DCollection(
                triangles,
                facecolors=face_colors,
                edgecolors="none",
                linewidths=0,
                alpha=1.0,
            )
            ax.add_collection3d(collection)
            vertices = np.concatenate(
                [mesh["world_vertices"] for mesh in meshes], axis=0
            )
            low, high = np.percentile(vertices, [1, 99], axis=0)
            middle = (low + high) / 2
            radius = max(float(np.max(high - low)) / 2, 1e-3)
            ax.set_xlim(middle[0] - radius, middle[0] + radius)
            ax.set_ylim(middle[1] - radius, middle[1] + radius)
            ax.set_zlim(middle[2] - radius, middle[2] + radius)
            ax.set_box_aspect((1, 1, 1))
            ax.set_facecolor("#111820")
            ax.xaxis.set_pane_color((0.07, 0.09, 0.12, 1.0))
            ax.yaxis.set_pane_color((0.07, 0.09, 0.12, 1.0))
            ax.zaxis.set_pane_color((0.07, 0.09, 0.12, 1.0))
            ax.view_init(elev=elevation, azim=azimuth)
            ax.set_title(label, color="white")
            ax.set_axis_off()
        fig.patch.set_facecolor("#111820")
        fig.suptitle(
            f"MapAnything 16-view candidate — {style} — arbitrary coordinates",
            fontsize=15,
            color="white",
        )
        fig.tight_layout()
        path = output_dir / f"mesh-{style}-views.png"
        fig.savefig(path, facecolor="white")
        plt.close(fig)
        written.append(str(path))

    thumb_size = (240, 360)
    sheet = Image.new("RGB", (4 * thumb_size[0], 4 * (thumb_size[1] + 30)), "white")
    draw = ImageDraw.Draw(sheet)
    for index, entry in enumerate(entries):
        image_path = input_dir / entry["filename"]
        image = Image.open(image_path).convert("RGB")
        image.thumbnail(thumb_size)
        column, row = index % 4, index // 4
        x, y = column * thumb_size[0], row * (thumb_size[1] + 30)
        sheet.paste(image, (x + (thumb_size[0] - image.width) // 2, y))
        draw.text(
            (x + 4, y + thumb_size[1] + 4),
            f"{entry['timestamp_seconds']:g}s  {entry['filename']}",
            fill="black",
        )
    source_sheet = output_dir / "source-16-view-contact-sheet.jpg"
    sheet.save(source_sheet, quality=92, subsampling=0)
    written.append(str(source_sheet))
    return written


def analyze(args: argparse.Namespace) -> dict:
    import pycolmap

    artifact_paths = {
        "dense_mesh.glb": args.glb,
        "cameras.bin": args.sparse_dir / "cameras.bin",
        "images.bin": args.sparse_dir / "images.bin",
        "points3D.bin": args.sparse_dir / "points3D.bin",
        "points.ply": args.sparse_dir / "points.ply",
    }
    expected_hashes = (
        json.loads(args.expected_hashes.read_text(encoding="utf-8"))
        if args.expected_hashes
        else None
    )
    hashes = verify_primary_hashes(artifact_paths, expected_hashes)
    entries = validate_input_manifest(args.input_manifest, args.input_dir)
    candidate_manifest = json.loads(args.candidate_manifest.read_text(encoding="utf-8"))
    candidate_report_data = json.loads(
        args.candidate_report.read_text(encoding="utf-8")
    )
    candidate_report = (
        candidate_report_data[0]
        if isinstance(candidate_report_data, list)
        else candidate_report_data
    )
    expected = set(candidate_manifest["inputs"]["selected_images"])
    if expected != {entry["filename"] for entry in entries}:
        raise ValueError("input selection differs from #99 candidate manifest")
    if (
        candidate_report["source_artifact_hashes"]["dense_mesh_glb_sha256"]
        != hashes["dense_mesh.glb"]
    ):
        raise ValueError("M7 candidate report GLB provenance mismatch")

    model = analyze_colmap_model(args.sparse_dir, entries, pycolmap)
    centers_by_name = model.pop("centers_by_name")
    poses_by_name = model.pop("poses_by_name")
    trajectory = analyze_trajectory(entries, centers_by_name, poses_by_name)
    cameras_by_name = model.pop("cameras_by_name")
    mesh, meshes = analyze_mesh(args.glb, entries)
    source_hashes = {"candidate_primary_artifacts": hashes}
    pairwise = {
        "pairs": [],
        "status": "not analyzed",
        "reason": "no pre-existing backside verified-match artifact was supplied or generated in this Issue",
    }
    if args.verified_db_source:
        roots = raw_roots(args.repo)
        raw_capture_b = args.repo / PROTECTED_RAW_RELATIVE / "capture-B" / "raw"
        raw_before = {
            name: sha256_file(raw_capture_b / name)
            for name in ("database.db", "database.db-wal", "database.db-shm")
        }
        pairwise_work_dir = args.pairwise_work_dir or (
            args.output_dir / "pairwise-db-working-copy"
        )
        db_path, copied_hashes = copy_sqlite_working_set(
            args.verified_db_source, pairwise_work_dir, roots
        )
        pairwise = _fit_pairwise_from_verified_db(
            db_path, entries, cameras_by_name, poses_by_name, roots
        )
        raw_after = {name: sha256_file(raw_capture_b / name) for name in raw_before}
        if raw_before != raw_after:
            raise ValueError("raw Capture B filesystem hashes changed during analysis")
        source_hashes["raw_capture_b_hashes_before_after"] = {
            "before": raw_before,
            "after": raw_after,
        }
        source_hashes["isolated_pairwise_db_copy"] = copied_hashes
    renders = render_diagnostics(
        meshes, entries, args.input_dir, args.output_dir / "renders"
    )
    report = {
        "schema_version": 1,
        "candidate_id": candidate_manifest["candidate_id"],
        "analysis_scope": "read-only internal geometry validation; no MapAnything inference or candidate mutation",
        "provenance": {
            "source": str(args.artifact_root.relative_to(args.repo)),
            "input_manifest": str(args.input_manifest.relative_to(args.repo)),
            "candidate_manifest": str(args.candidate_manifest.relative_to(args.repo)),
            "candidate_report": str(args.candidate_report.relative_to(args.repo)),
            "input_selection_exact": True,
            "primary_artifact_hashes": hashes,
            "secondary_source_hashes": source_hashes,
            "all_16_input_hashes_match_manifest": True,
            "source_contact_sheet_and_mesh_renders": renders,
        },
        "sparse_colmap": model,
        "camera_trajectory": trajectory,
        "independent_pairwise_evidence": pairwise,
        "mesh": mesh,
        "source_image_coverage": {
            "input_video_set": args.source_label,
            "other_source_not_used": args.not_used_source_label,
            "separate_backside_source_not_used": (
                args.not_used_source_label == "separate backside source"
            ),
            "view_count": len(entries),
            "timestamp_range_seconds": [
                float(entries[0]["timestamp_seconds"]),
                float(entries[-1]["timestamp_seconds"]),
            ],
            "interpretation": "coverage is limited to the declared source sequence; compare other captures separately and do not assume coordinate or scale compatibility",
        },
        "limitations": [
            "All reconstruction coordinates are arbitrary scale; there is no physical pose or dimension ground truth.",
            f"MapAnything's 16 input views cover only {args.source_label}; {args.not_used_source_label} was not used in this candidate.",
            "Pairwise conditioned pose estimates use candidate intrinsics and fixed verified matches; they are diagnostics, not ground truth.",
            "Per-node topological components are not equivalent to object-part segmentation because no cross-view vertex welding was performed.",
            "Mesh watertightness is descriptive only and is not required for a CAD-reference mesh.",
        ],
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "geometry-validation.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, default=REPO)
    parser.add_argument("--artifact-root", type=Path, default=ARTIFACT_ROOT)
    parser.add_argument("--input-manifest", type=Path, default=INPUT_MANIFEST)
    parser.add_argument("--input-dir", type=Path, default=INPUT_DIR)
    parser.add_argument("--sparse-dir", type=Path, default=SPARSE_DIR)
    parser.add_argument("--glb", type=Path, default=GLB_PATH)
    parser.add_argument("--output-dir", type=Path, default=ANALYSIS_DIR)
    parser.add_argument("--candidate-manifest", type=Path, default=M7_MANIFEST)
    parser.add_argument("--candidate-report", type=Path, default=REPORT_PATH)
    parser.add_argument("--expected-hashes", type=Path, default=None)
    parser.add_argument("--source-label", default="main-front v4 subset only")
    parser.add_argument("--not-used-source-label", default="separate backside source")
    parser.add_argument("--verified-db-source", type=Path, default=None)
    parser.add_argument("--pairwise-work-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    result = analyze(args)
    print(
        json.dumps(
            {
                "registered_images": result["sparse_colmap"]["registered_image_count"],
                "points3d": result["sparse_colmap"]["point3d_count"],
                "observations": result["sparse_colmap"]["observation_count"],
                "mesh_vertices": result["mesh"]["vertex_count"],
                "mesh_faces": result["mesh"]["face_count"],
                "report": str(args.output_dir / "geometry-validation.json"),
            },
            indent=2,
        )
    )
    return 0


def main_guard() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    main_guard()
