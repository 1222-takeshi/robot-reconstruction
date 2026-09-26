#!/usr/bin/env python3
"""Core math and deterministic evidence handling for MapAnything Sim(3) registration."""

from __future__ import annotations

import hashlib
import math
from collections import defaultdict

import numpy as np


def pair_group_key(front_filename: str, back_filename: str) -> str:
    if (
        not front_filename
        or not back_filename
        or "|" in front_filename
        or "|" in back_filename
    ):
        raise ValueError("pair filenames must be non-empty and cannot contain '|'")
    return f"{front_filename}|{back_filename}"


def deterministic_seed(key: str) -> int:
    """Map a stable key to OpenCV's non-negative signed 31-bit RNG seed."""
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return int(digest[:8], 16) & 0x7FFFFFFF


def verify_hashes(actual: dict[str, str], expected: dict[str, str]) -> None:
    if not expected:
        raise ValueError("expected hash map cannot be empty")
    missing = set(expected) - set(actual)
    if missing:
        raise ValueError(f"missing hashed artifacts: {sorted(missing)}")
    mismatched = [name for name, digest in expected.items() if actual[name] != digest]
    if mismatched:
        raise ValueError(f"artifact hash mismatch: {sorted(mismatched)}")


def nearest_point2d_mappings(
    query_xy: np.ndarray,
    observations_xy: np.ndarray,
    point3d_ids: np.ndarray,
    point3d_xyz: np.ndarray,
    *,
    max_distance_px: float,
) -> list[dict]:
    """Map pixels to nearest exported Point2D; retain bounded pixel uncertainty.

    This is explicitly approximate when the query coordinates are image
    features: MapAnything's exported Point2D entries are projected 3D points,
    not original feature tracks.
    """
    queries = np.asarray(query_xy, dtype=float)
    observations = np.asarray(observations_xy, dtype=float)
    ids = np.asarray(point3d_ids, dtype=np.int64)
    xyz = np.asarray(point3d_xyz, dtype=float)
    if queries.ndim != 2 or queries.shape[1] != 2 or not np.isfinite(queries).all():
        raise ValueError("query coordinates must be a finite Nx2 array")
    if (
        observations.ndim != 2
        or observations.shape[1] != 2
        or not np.isfinite(observations).all()
        or len(observations) != len(ids)
        or xyz.shape != (len(ids), 3)
        or not np.isfinite(xyz).all()
    ):
        raise ValueError("exported Point2D mappings are malformed")
    if not math.isfinite(max_distance_px) or max_distance_px <= 0:
        raise ValueError("maximum mapping distance must be positive")
    if not len(observations):
        return [{"mapped": False} for _ in queries]

    from scipy.spatial import cKDTree

    tree = cKDTree(observations)
    distances, _indices = tree.query(queries, k=min(2, len(observations)), workers=1)
    if len(observations) == 1:
        distances = np.column_stack((distances, np.full(len(queries), np.inf)))
    results = []
    for query, nearest_distances in zip(queries, distances, strict=True):
        radius = float(nearest_distances[1])
        if not math.isfinite(radius):
            radius = float(nearest_distances[0])
        candidate_indices = tree.query_ball_point(query, r=radius + 1e-12)
        candidate_indices = sorted(
            candidate_indices,
            key=lambda index: (
                float(np.linalg.norm(observations[index] - query)),
                int(ids[index]),
                int(index),
            ),
        )
        best = candidate_indices[0]
        best_distance = float(np.linalg.norm(observations[best] - query))
        second = next(
            (index for index in candidate_indices[1:] if ids[index] != ids[best]),
            None,
        )
        second_distance = (
            float(np.linalg.norm(observations[second] - query))
            if second is not None
            else None
        )
        within_cap = best_distance <= max_distance_px
        results.append(
            {
                "mapped": within_cap,
                "point3d_id": int(ids[best]) if within_cap else None,
                "xyz": xyz[best].tolist() if within_cap else None,
                "nearest_distance_px": best_distance,
                "second_distinct_point_distance_px": second_distance,
                "distinct_candidates_within_cap": len(
                    {
                        int(ids[index])
                        for index in candidate_indices
                        if np.linalg.norm(observations[index] - query)
                        <= max_distance_px
                    }
                ),
            }
        )
    return results


def json_safe(value):
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value


def pair_group_fold(key: str, *, folds: int = 4) -> int:
    if folds < 2:
        raise ValueError("at least two folds are required")
    return deterministic_seed(key) % folds


def deduplicate_point_pairs(rows: list[dict]) -> list[dict]:
    """Keep each front/back Point3D pair once and assign one stable source group.

    When the same 3D pair is observed from multiple image-pair groups, assign it
    to the lexicographically first group. This prevents that pair leaking across
    fit and hold-out folds.
    """
    occurrences: dict[tuple[int, int], list[dict]] = defaultdict(list)
    for row in rows:
        front_id = int(row["front_point3d_id"])
        back_id = int(row["back_point3d_id"])
        group = str(row["pair_group"])
        if front_id <= 0 or back_id <= 0 or not group:
            raise ValueError("correspondence IDs and pair group must be valid")
        occurrences[(front_id, back_id)].append(dict(row))

    deduplicated = []
    for (front_id, back_id), candidates in sorted(occurrences.items()):
        chosen = min(
            candidates,
            key=lambda item: (
                item["pair_group"],
                float(item.get("mapping_error_sum_px", math.inf)),
                tuple(item.get("match_xy", ())),
            ),
        )
        chosen["front_point3d_id"] = front_id
        chosen["back_point3d_id"] = back_id
        chosen["source_pair_groups"] = sorted(
            {str(item["pair_group"]) for item in candidates}
        )
        chosen["duplicate_occurrence_count"] = len(candidates) - 1
        deduplicated.append(chosen)
    return deduplicated


def split_pair_groups(
    rows: list[dict], *, validation_fold: int = 0, folds: int = 4
) -> tuple[list[dict], list[dict]]:
    if not 0 <= validation_fold < folds:
        raise ValueError("validation fold is outside the configured range")
    fit, held_out = [], []
    for row in rows:
        target = (
            held_out
            if pair_group_fold(row["pair_group"], folds=folds) == validation_fold
            else fit
        )
        target.append(row)
    return fit, held_out


def sim3_apply(points: np.ndarray, transform: dict) -> np.ndarray:
    values = np.asarray(points, dtype=float)
    rotation = np.asarray(transform["rotation"], dtype=float)
    translation = np.asarray(transform["translation"], dtype=float)
    scale = float(transform["scale"])
    if values.ndim != 2 or values.shape[1] != 3 or not np.isfinite(values).all():
        raise ValueError("points must be a finite Nx3 array")
    if rotation.shape != (3, 3) or translation.shape != (3,):
        raise ValueError("Sim(3) rotation/translation dimensions are invalid")
    if not np.isfinite(rotation).all() or not np.isfinite(translation).all():
        raise ValueError("Sim(3) values must be finite")
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("Sim(3) scale must be finite and positive")
    if not np.allclose(rotation.T @ rotation, np.eye(3), atol=1e-6):
        raise ValueError("Sim(3) rotation must be orthonormal")
    if not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-6):
        raise ValueError("Sim(3) rotation must be proper (no reflection)")
    return scale * (values @ rotation.T) + translation


def camera_pose_sim3(cam_from_world: np.ndarray, transform: dict) -> np.ndarray:
    """Express a world-to-camera pose after a positive world-frame Sim(3)."""
    pose = np.asarray(cam_from_world, dtype=float)
    if pose.shape == (3, 4):
        pose = np.vstack((pose, np.array([0.0, 0.0, 0.0, 1.0])))
    if pose.shape != (4, 4) or not np.isfinite(pose).all():
        raise ValueError("camera pose must be a finite 3x4 or 4x4 matrix")
    if not np.allclose(pose[3], [0, 0, 0, 1], atol=1e-8):
        raise ValueError("camera pose must be affine")
    old_rotation = pose[:3, :3]
    if not np.allclose(old_rotation.T @ old_rotation, np.eye(3), atol=1e-6):
        raise ValueError("camera pose rotation must be orthonormal")
    if not np.isclose(np.linalg.det(old_rotation), 1.0, atol=1e-6):
        raise ValueError("camera pose rotation must be proper")
    scale = float(transform["scale"])
    rotation = np.asarray(transform["rotation"], dtype=float)
    translation = np.asarray(transform["translation"], dtype=float)
    # sim3_apply performs the finite, positive-scale, and proper-rotation checks.
    sim3_apply(np.zeros((1, 3)), transform)
    new_rotation = old_rotation @ rotation.T
    new_translation = scale * pose[:3, 3] - new_rotation @ translation
    result = np.eye(4)
    result[:3, :3] = new_rotation
    result[:3, 3] = new_translation
    old_center = -old_rotation.T @ pose[:3, 3]
    new_center = -new_rotation.T @ new_translation
    expected_center = sim3_apply(old_center[None, :], transform)[0]
    if not np.allclose(new_center, expected_center, atol=1e-8):
        raise ValueError("transformed camera center is inconsistent with Sim(3)")
    return result


def fit_sim3_umeyama(source: np.ndarray, target: np.ndarray) -> dict:
    """Fit source->target with positive scale and a proper rotation only."""
    source = np.asarray(source, dtype=float)
    target = np.asarray(target, dtype=float)
    if (
        source.ndim != 2
        or target.ndim != 2
        or source.shape != target.shape
        or source.shape[1] != 3
        or len(source) < 3
    ):
        raise ValueError("Sim(3) fitting requires matching Nx3 arrays with N >= 3")
    if not np.isfinite(source).all() or not np.isfinite(target).all():
        raise ValueError("Sim(3) correspondences must be finite")

    source_mean = source.mean(axis=0)
    target_mean = target.mean(axis=0)
    source_centered = source - source_mean
    target_centered = target - target_mean
    source_singular = np.linalg.svd(source_centered, compute_uv=False)
    target_singular = np.linalg.svd(target_centered, compute_uv=False)
    if (
        source_singular[0] <= 0
        or target_singular[0] <= 0
        or source_singular[1] <= source_singular[0] * 1e-8
        or target_singular[1] <= target_singular[0] * 1e-8
    ):
        raise ValueError("Sim(3) sample is collinear or numerically degenerate")

    covariance = target_centered.T @ source_centered / len(source)
    u, singular_values, vt = np.linalg.svd(covariance)
    sign = 1.0 if np.linalg.det(u @ vt) >= 0 else -1.0
    correction = np.diag([1.0, 1.0, sign])
    rotation = u @ correction @ vt
    source_variance = float(np.sum(source_centered * source_centered) / len(source))
    if source_variance <= 0:
        raise ValueError("source geometry has zero variance")
    scale = float(np.sum(singular_values * np.diag(correction)) / source_variance)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("estimated Sim(3) scale is not positive")
    translation = target_mean - scale * (rotation @ source_mean)
    if not np.isclose(np.linalg.det(rotation), 1.0, atol=1e-6):
        raise ValueError("estimated rotation is not proper")
    return {
        "scale": scale,
        "rotation": rotation,
        "translation": translation,
    }


def correspondence_residuals(
    source: np.ndarray,
    target: np.ndarray,
    transform: dict,
    *,
    normalization_extent: float,
) -> np.ndarray:
    if not math.isfinite(normalization_extent) or normalization_extent <= 0:
        raise ValueError("normalization extent must be finite and positive")
    aligned = sim3_apply(source, transform)
    target = np.asarray(target, dtype=float)
    if target.shape != aligned.shape or not np.isfinite(target).all():
        raise ValueError("target points must be finite and match source shape")
    return np.linalg.norm(aligned - target, axis=1) / normalization_extent


def _sample_is_nondegenerate(
    source: np.ndarray,
    target: np.ndarray,
    *,
    source_extent: float,
    target_extent: float,
) -> bool:
    for points, extent in ((source, source_extent), (target, target_extent)):
        if not math.isfinite(extent) or extent <= 0:
            return False
        edge_a = points[1] - points[0]
        edge_b = points[2] - points[0]
        area_twice = np.linalg.norm(np.cross(edge_a, edge_b))
        if area_twice <= extent * extent * 1e-8:
            return False
    return True


def ransac_sim3(
    source: np.ndarray,
    target: np.ndarray,
    *,
    threshold: float,
    iterations: int = 10_000,
    seed: int = 108,
    source_extent: float,
    target_extent: float,
) -> tuple[dict, np.ndarray]:
    """Seeded 3-point RANSAC, followed by Umeyama refit on its consensus set."""
    source = np.asarray(source, dtype=float)
    target = np.asarray(target, dtype=float)
    if source.shape != target.shape or source.ndim != 2 or source.shape[1] != 3:
        raise ValueError("RANSAC inputs must be matching Nx3 arrays")
    if len(source) < 3:
        raise ValueError("RANSAC requires at least three correspondences")
    if not math.isfinite(threshold) or threshold <= 0 or iterations <= 0:
        raise ValueError("RANSAC threshold and iteration count must be positive")

    generator = np.random.default_rng(seed)
    best_mask = np.zeros(len(source), dtype=bool)
    best_median = math.inf
    for _ in range(iterations):
        indices = generator.choice(len(source), size=3, replace=False)
        sample_source, sample_target = source[indices], target[indices]
        if not _sample_is_nondegenerate(
            sample_source,
            sample_target,
            source_extent=source_extent,
            target_extent=target_extent,
        ):
            continue
        try:
            candidate = fit_sim3_umeyama(sample_source, sample_target)
            residuals = np.linalg.norm(sim3_apply(source, candidate) - target, axis=1)
        except (ValueError, np.linalg.LinAlgError):
            continue
        mask = residuals <= threshold
        count = int(mask.sum())
        if count < 3:
            continue
        median = float(np.median(residuals[mask]))
        if count > int(best_mask.sum()) or (
            count == int(best_mask.sum()) and median < best_median
        ):
            best_mask = mask
            best_median = median

    if int(best_mask.sum()) < 3:
        raise ValueError("RANSAC found no non-degenerate Sim(3) consensus")
    transform = fit_sim3_umeyama(source[best_mask], target[best_mask])
    final_residuals = np.linalg.norm(sim3_apply(source, transform) - target, axis=1)
    final_mask = final_residuals <= threshold
    if int(final_mask.sum()) < 3:
        raise ValueError("Umeyama refit lost the RANSAC consensus")
    transform = fit_sim3_umeyama(source[final_mask], target[final_mask])
    return transform, final_mask


def scene_transform_sim3(
    transform: dict, source_frame: np.ndarray, target_frame: np.ndarray
) -> dict:
    """Conjugate a sparse-frame Sim(3) into GLB scene frames.

    `source_frame` and `target_frame` map sparse-world coordinates to each
    candidate's GLB world coordinates. Both must be rigid orientation/translation
    transforms; they do not rescale the reconstruction.
    """
    source_frame = np.asarray(source_frame, dtype=float)
    target_frame = np.asarray(target_frame, dtype=float)
    if source_frame.shape != (4, 4) or target_frame.shape != (4, 4):
        raise ValueError("scene frame transforms must be 4x4")
    if not np.isfinite(source_frame).all() or not np.isfinite(target_frame).all():
        raise ValueError("scene frame transforms must be finite")
    if not np.allclose(source_frame[3], [0, 0, 0, 1], atol=1e-8) or not np.allclose(
        target_frame[3], [0, 0, 0, 1], atol=1e-8
    ):
        raise ValueError("scene frame transforms must be affine")
    source_rotation = source_frame[:3, :3]
    target_rotation = target_frame[:3, :3]
    if not np.allclose(
        source_rotation.T @ source_rotation, np.eye(3), atol=1e-6
    ) or not np.allclose(target_rotation.T @ target_rotation, np.eye(3), atol=1e-6):
        raise ValueError("scene frame transforms must have rigid rotations")
    if not np.isclose(np.linalg.det(source_rotation), 1.0, atol=1e-6) or not np.isclose(
        np.linalg.det(target_rotation), 1.0, atol=1e-6
    ):
        raise ValueError("scene frame rotations must be proper (no reflection)")

    scale = float(transform["scale"])
    rotation = np.asarray(transform["rotation"], dtype=float)
    translation = np.asarray(transform["translation"], dtype=float)
    source_origin = source_frame[:3, 3]
    target_origin = target_frame[:3, 3]
    aligned_rotation = target_rotation @ rotation @ source_rotation.T
    aligned_translation = (
        target_rotation
        @ (scale * rotation @ source_rotation.T @ -source_origin + translation)
        + target_origin
    )
    result = {
        "scale": scale,
        "rotation": aligned_rotation,
        "translation": aligned_translation,
    }
    sim3_apply(np.zeros((1, 3)), result)
    return result
