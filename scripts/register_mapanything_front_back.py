#!/usr/bin/env python3
"""Estimate and validate a cross-capture MapAnything back-to-front Sim(3)."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import sys
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import mapanything_front_back_registration as registration
from scripts import validate_mapanything_candidate_geometry as candidate_validation

OUTPUT_ROOT = REPO / "results/mapanything/front-back-registration-v1"
MAIN_ROOT = REPO / "results/mapanything/main-front/gpu-run-v1"
BACK_ROOT = REPO / "results/mapanything/backside/gpu-run-v1"
MAIN_MODEL = MAIN_ROOT / "candidate-16-remediation-002-output"
BACK_MODEL = BACK_ROOT / "run-001-output"
ROBUST_EXTENT_REPORT = MAIN_ROOT / "geometry-validation-v1/geometry-validation.json"

EXPECTED = {
    "front": {
        "input_manifest": "e84c2078d49de60bd9f3385d921d712146d595188b2d30884ec7f731daf15157",
        "dense_mesh.glb": "28cfffa43ee59c5f90190992ee82ca6cb7e5110757fe8b789e88533ecc2b38c1",
        "cameras.bin": "36936b3893573db613a231c5ca9e9035bf844e6988f006a259571c68a30203cd",
        "images.bin": "a0b2664f755f731b53f6e0f34b7dbb548fe30d045ac3642648f8625c9bd7402c",
        "points3D.bin": "6d56ab5492b422fe7bc2a0d47419f79fcfa8870c09b26e1b784a17c9f7f0fca6",
        "points.ply": "17fc44b9a8a66f3bc6371f399df3c0bcdda85c4322ac89b3c62b93a6e19349f8",
    },
    "back": {
        "input_manifest": "fc7929e083bd975c9c912335327fef466b6554a708355200dd34ef9d1e9f7925",
        "dense_mesh.glb": "919f2402aed7350a4ad8186a349729748ccef8181bfdaf39932a3849dfe0ef4a",
        "cameras.bin": "b7dc96b3e6a37971ef8eecedc755fb6c62f6bcf0d0558332a13575c3b71b4f3b",
        "images.bin": "634e0d3c0544895a56710e8874198aa7d38eee341dbb934abe26bcc9f2eab1c8",
        "points3D.bin": "04addef2756be7bc5c03cbeb9edc0786abbe63e7f2dbf473696de14f8c8b94a7",
        "points.ply": "1e0332bae57e517ccf5c25a3ff5397672b1c74491b1df166db93f4be513903e1",
    },
}
RAW_CAPTURE_B = (
    REPO / "results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-B/raw"
)
EXPECTED_RAW = {
    "database.db": "89cdc9b9e60f98b085355b2b0b8d1af99a78aabb1a4232c436ccd79c4b95266d",
    "database.db-wal": "ed265b89cd85271b0ff4b4454d5ffd3898c850480027ea6b95dd05c2b8100e20",
    "database.db-shm": "1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd",
}
R116_SPARSE = (
    REPO / "results/colmap/main-front/thread-determinism-v1/single/replay-001/sparse/0"
)
EXPECTED_R116 = {
    "cameras.bin": "4febc1fa684e7052f9adf5c4df5bf1cfb9f545c0f456dad8e56a21b8972900b0",
    "images.bin": "9b8312d87074175df084ae4429e572d19e9ba524befea99149dea061935079fe",
    "points3D.bin": "aa4867348cce73e34423cf648e5b8a3444341cab80778f45d87247da9cf53c54",
    "frames.bin": "82f3398ffa50f649d570819cd172c6d987ab77662ac965a457ec4fc68db78314",
    "rigs.bin": "73e4d5f0da0a84a5711b46ae716a149f1532832f95bb09b4b01e73cf2c5afbe9",
}

MAPPING_MAX_PX = 1.0
SIFT_SETTINGS = {
    "nfeatures": 0,
    "nOctaveLayers": 3,
    "contrastThreshold": 0.04,
    "edgeThreshold": 10,
    "sigma": 1.6,
}
RATIO_TEST = 0.75
F_RANSAC_THRESHOLD_PX = 1.0
F_RANSAC_CONFIDENCE = 0.999
F_RANSAC_MAX_ITERATIONS = 10_000
SIM3_THRESHOLD_FRACTION = 0.01
SIM3_RANSAC_ITERATIONS = 10_000
SIM3_RANSAC_SEED = 108
SPLIT_FOLDS = 4
HOLDOUT_FOLD = 0
MESH_SUPPORT_RADIUS_FRACTION = 0.02
MESH_SAMPLE_LIMIT_PER_SIDE = 50_000


@dataclass
class CandidateImage:
    filename: str
    timestamp_seconds: float
    image_id: int
    camera_id: int
    width: int
    height: int
    camera_model: str
    camera_parameters: np.ndarray
    cam_from_world: np.ndarray
    center: np.ndarray
    observations_xy: np.ndarray
    point3d_ids: np.ndarray
    point3d_xyz: np.ndarray


def _hash_files(paths: dict[str, Path]) -> dict[str, str]:
    return {
        name: candidate_validation.sha256_file(path) for name, path in paths.items()
    }


def _snapshot_sources(candidates: dict[str, dict]) -> dict[str, str]:
    snapshot = {}
    for side, candidate in candidates.items():
        for role, path in candidate["source_paths"].items():
            key = f"{side}:{role}"
            snapshot[key] = candidate_validation.sha256_file(path)
    for name in EXPECTED_RAW:
        path = RAW_CAPTURE_B / name
        snapshot[f"raw_capture_b:{name}"] = candidate_validation.sha256_file(path)
    for name in EXPECTED_R116:
        path = R116_SPARSE / name
        snapshot[f"r116:{name}"] = candidate_validation.sha256_file(path)
    return snapshot


def _load_manifest_entries(root: Path, side: str) -> tuple[Path, list[dict]]:
    manifest_path = root / "candidate-16-input-manifest.json"
    input_dir = root / "inputs/candidate-16"
    if (
        candidate_validation.sha256_file(manifest_path)
        != EXPECTED[side]["input_manifest"]
    ):
        raise ValueError(f"{side} input manifest hash differs from its provenance")
    entries = candidate_validation.validate_input_manifest(manifest_path, input_dir)
    return manifest_path, entries


def _candidate_config(side: str) -> dict:
    if side == "front":
        root, model_dir = MAIN_ROOT, MAIN_MODEL
    else:
        root, model_dir = BACK_ROOT, BACK_MODEL
    manifest_path, entries = _load_manifest_entries(root, side)
    expected_names = {entry["filename"] for entry in entries}
    output_image_dir = model_dir / "images"
    output_names = {
        path.name
        for path in output_image_dir.iterdir()
        if path.is_file() and path.suffix.lower() in {".jpg", ".jpeg", ".png"}
    }
    if output_names != expected_names:
        raise ValueError(f"{side} processed image membership differs from its manifest")
    if any((output_image_dir / name).is_symlink() for name in output_names):
        raise ValueError(f"{side} processed image directory contains symlinks")

    artifact_paths = {
        "dense_mesh.glb": model_dir / "dense_mesh.glb",
        "cameras.bin": model_dir / "sparse/cameras.bin",
        "images.bin": model_dir / "sparse/images.bin",
        "points3D.bin": model_dir / "sparse/points3D.bin",
        "points.ply": model_dir / "sparse/points.ply",
    }
    actual_hashes = _hash_files(artifact_paths)
    actual_hashes["input_manifest"] = candidate_validation.sha256_file(manifest_path)
    registration.verify_hashes(actual_hashes, EXPECTED[side])

    m7_manifest_path = root / "candidate-16-m7-manifest.json"
    m7_manifest = json.loads(m7_manifest_path.read_text(encoding="utf-8"))
    if set(m7_manifest["inputs"]["selected_images"]) != expected_names:
        raise ValueError(f"{side} M7 candidate selection differs from input manifest")
    recorded_artifacts = m7_manifest["source_artifact_hashes"]
    for actual_name, provenance_name in (
        ("dense_mesh.glb", "dense_mesh_glb_sha256"),
        ("cameras.bin", "colmap_cameras_bin_sha256"),
        ("images.bin", "colmap_images_bin_sha256"),
        ("points3D.bin", "colmap_points3d_bin_sha256"),
    ):
        if recorded_artifacts[provenance_name] != actual_hashes[actual_name]:
            raise ValueError(f"{side} M7 manifest disagrees on {actual_name}")

    for name in sorted(expected_names):
        from PIL import Image

        with Image.open(output_image_dir / name) as image:
            if image.size != (294, 518):
                raise ValueError(
                    f"{side} processed image has unexpected dimensions: {name}"
                )

    image_manifest_hashes = {entry["filename"]: entry["sha256"] for entry in entries}
    processed_hashes = {
        name: candidate_validation.sha256_file(output_image_dir / name)
        for name in sorted(expected_names)
    }
    input_dir = root / "inputs/candidate-16"
    source_paths = {
        "input_manifest": manifest_path,
        "m7_manifest": m7_manifest_path,
        **{f"input_image:{name}": input_dir / name for name in sorted(expected_names)},
        **{
            f"processed_image:{name}": output_image_dir / name
            for name in sorted(expected_names)
        },
        **{f"primary:{name}": path for name, path in artifact_paths.items()},
    }

    return {
        "side": side,
        "root": root,
        "model_dir": model_dir,
        "manifest_path": manifest_path,
        "entries": entries,
        "expected_names": expected_names,
        "output_image_dir": output_image_dir,
        "artifact_paths": artifact_paths,
        "artifact_hashes": actual_hashes,
        "m7_manifest_hash": candidate_validation.sha256_file(m7_manifest_path),
        "source_image_hashes": image_manifest_hashes,
        "processed_image_hashes": processed_hashes,
        "source_paths": source_paths,
    }


def _load_model(candidate: dict, pycolmap) -> dict[str, CandidateImage]:
    reconstruction = pycolmap.Reconstruction(str(candidate["model_dir"] / "sparse"))
    expected_names = candidate["expected_names"]
    by_name = {image.name: image for image in reconstruction.images.values()}
    if set(by_name) != expected_names or len(by_name) != 16:
        raise ValueError(f"{candidate['side']} COLMAP image membership mismatch")
    if len(reconstruction.cameras) != 16 or len(reconstruction.points3D) < 3:
        raise ValueError(f"{candidate['side']} COLMAP model structure is incomplete")
    points_by_id = {
        int(point_id): np.asarray(point.xyz, dtype=float)
        for point_id, point in reconstruction.points3D.items()
    }
    timestamp_by_name = {
        entry["filename"]: float(entry["timestamp_seconds"])
        for entry in candidate["entries"]
    }
    if any(
        xyz.shape != (3,) or not np.isfinite(xyz).all() for xyz in points_by_id.values()
    ):
        raise ValueError(f"{candidate['side']} model has invalid Point3D coordinates")

    output = {}
    for name in sorted(expected_names):
        image = by_name[name]
        if not image.registered:
            raise ValueError(f"{candidate['side']} image is not registered: {name}")
        camera = reconstruction.cameras[image.camera_id]
        camera_model = getattr(camera.model, "name", str(camera.model).split(".")[-1])
        params = np.asarray(camera.params, dtype=float)
        if camera_model != "PINHOLE" or not np.isfinite(params).all():
            raise ValueError(
                f"{candidate['side']} camera is not finite PINHOLE: {name}"
            )
        if (camera.width, camera.height) != (294, 518):
            raise ValueError(f"{candidate['side']} camera dimensions differ: {name}")
        pose = np.asarray(image.cam_from_world.matrix(), dtype=float)
        center = candidate_validation.camera_center(pose)
        if not np.isfinite(pose).all() or not np.isfinite(center).all():
            raise ValueError(f"{candidate['side']} camera pose is non-finite: {name}")
        observations_xy, point_ids, observation_xyz = [], [], []
        for point2d in image.points2D:
            if not point2d.has_point3D():
                continue
            point_id = int(point2d.point3D_id)
            if point_id not in points_by_id:
                raise ValueError(
                    f"{candidate['side']} observation references absent point"
                )
            observations_xy.append(np.asarray(point2d.xy, dtype=float))
            point_ids.append(point_id)
            observation_xyz.append(points_by_id[point_id])
        if not observations_xy:
            raise ValueError(
                f"{candidate['side']} image has no Point3D observations: {name}"
            )
        xy = np.asarray(observations_xy, dtype=float)
        xyz = np.asarray(observation_xyz, dtype=float)
        if not np.isfinite(xy).all() or not np.isfinite(xyz).all():
            raise ValueError(
                f"{candidate['side']} projected observations are non-finite"
            )
        output[name] = CandidateImage(
            filename=name,
            timestamp_seconds=timestamp_by_name[name],
            image_id=int(image.image_id),
            camera_id=int(image.camera_id),
            width=int(camera.width),
            height=int(camera.height),
            camera_model=camera_model,
            camera_parameters=params,
            cam_from_world=pose,
            center=center,
            observations_xy=xy,
            point3d_ids=np.asarray(point_ids, dtype=np.int64),
            point3d_xyz=xyz,
        )
    return output


def _extract_features(images: dict[tuple[str, str], Path]) -> tuple[dict, dict]:
    import cv2

    cv2.setNumThreads(1)
    sift = cv2.SIFT_create(**SIFT_SETTINGS)
    features, shapes = {}, {}
    for key in sorted(images):
        image = cv2.imread(str(images[key]), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise ValueError(f"OpenCV could not read selected image {images[key]}")
        if image.shape != (518, 294):
            raise ValueError(f"feature image dimensions differ: {images[key]}")
        keypoints, descriptors = sift.detectAndCompute(image, None)
        features[key] = (keypoints, descriptors)
        shapes[key] = (image.shape[1], image.shape[0])
    return features, shapes


def _ratio_matches(cv2, descriptors_a: np.ndarray, descriptors_b: np.ndarray):
    if (
        descriptors_a is None
        or descriptors_b is None
        or min(len(descriptors_a), len(descriptors_b)) < 2
    ):
        return [], 0
    matcher = cv2.BFMatcher(cv2.NORM_L2, crossCheck=False)
    neighbours = matcher.knnMatch(descriptors_a, descriptors_b, k=2)
    accepted = {
        (int(pair[0].queryIdx), int(pair[0].trainIdx))
        for pair in neighbours
        if len(pair) == 2 and pair[0].distance < RATIO_TEST * pair[1].distance
    }
    return accepted, len(neighbours)


def _coverage(points: np.ndarray, width: int, height: int, cv2) -> dict:
    if len(points) == 0:
        return {"grid_occupancy_4x4": 0, "convex_hull_image_fraction": 0.0}
    grid = np.floor(points / np.array([width, height]) * 4).astype(int)
    grid = np.clip(grid, 0, 3)
    occupied = len({(int(x), int(y)) for x, y in grid})
    hull_fraction = 0.0
    if len(points) >= 3:
        hull = cv2.convexHull(points.astype(np.float32))
        hull_fraction = float(cv2.contourArea(hull) / (width * height))
    return {
        "grid_occupancy_4x4": occupied,
        "convex_hull_image_fraction": hull_fraction,
    }


def _verify_pair(
    cv2,
    group: str,
    keypoints_a,
    descriptors_a,
    shape_a: tuple[int, int],
    keypoints_b,
    descriptors_b,
    shape_b: tuple[int, int],
) -> tuple[dict, list[tuple[int, int]]]:
    forward, raw_count = _ratio_matches(cv2, descriptors_a, descriptors_b)
    backward, _ = _ratio_matches(cv2, descriptors_b, descriptors_a)
    mutual = sorted((i, j) for i, j in forward if (j, i) in backward)
    record = {
        "pair_group": group,
        "raw_knn_query_count": raw_count,
        "ratio_match_count": len(forward),
        "mutual_ratio_match_count": len(mutual),
        "geometric_model": "fundamental matrix / OpenCV USAC_MAGSAC",
        "geometric_threshold_px": F_RANSAC_THRESHOLD_PX,
        "fundamental_model_inlier_count": 0,
        "front_spatial_coverage": None,
        "back_spatial_coverage": None,
        "status": "not_estimated",
    }
    if len(mutual) < 8:
        record["status"] = "fewer_than_8_mutual_matches"
        return record, []

    points_a = np.asarray([keypoints_a[i].pt for i, _ in mutual], dtype=np.float32)
    points_b = np.asarray([keypoints_b[j].pt for _, j in mutual], dtype=np.float32)
    cv2.setRNGSeed(registration.deterministic_seed(group))
    matrix, mask = cv2.findFundamentalMat(
        points_a,
        points_b,
        cv2.USAC_MAGSAC,
        F_RANSAC_THRESHOLD_PX,
        F_RANSAC_CONFIDENCE,
        F_RANSAC_MAX_ITERATIONS,
    )
    if matrix is None or np.asarray(matrix).shape != (3, 3) or mask is None:
        record["status"] = "fundamental_fit_failed"
        return record, []
    inlier_indices = np.flatnonzero(np.asarray(mask).reshape(-1).astype(bool))
    record.update(
        {
            "status": "verified"
            if len(inlier_indices) >= 8
            else "fewer_than_8_F_inliers",
            "fundamental_matrix": np.asarray(matrix, dtype=float).tolist(),
            "fundamental_model_inlier_count": len(inlier_indices),
            "front_spatial_coverage": _coverage(
                points_a[inlier_indices], *shape_a, cv2
            ),
            "back_spatial_coverage": _coverage(points_b[inlier_indices], *shape_b, cv2),
        }
    )
    return record, [mutual[int(index)] for index in inlier_indices]


def _make_correspondences(
    pair_record: dict,
    inlier_matches: list[tuple[int, int]],
    keypoints_front,
    keypoints_back,
    front_image: CandidateImage,
    back_image: CandidateImage,
) -> tuple[list[dict], dict]:
    points_front = np.asarray(
        [keypoints_front[i].pt for i, _ in inlier_matches], dtype=float
    )
    points_back = np.asarray(
        [keypoints_back[j].pt for _, j in inlier_matches], dtype=float
    )
    front_mappings = registration.nearest_point2d_mappings(
        points_front,
        front_image.observations_xy,
        front_image.point3d_ids,
        front_image.point3d_xyz,
        max_distance_px=MAPPING_MAX_PX,
    )
    back_mappings = registration.nearest_point2d_mappings(
        points_back,
        back_image.observations_xy,
        back_image.point3d_ids,
        back_image.point3d_xyz,
        max_distance_px=MAPPING_MAX_PX,
    )
    candidates, rejected_front, rejected_back = [], 0, 0
    for front_xy, back_xy, front_map, back_map in zip(
        points_front, points_back, front_mappings, back_mappings, strict=True
    ):
        if not front_map["mapped"]:
            rejected_front += 1
            continue
        if not back_map["mapped"]:
            rejected_back += 1
            continue
        candidates.append(
            {
                "pair_group": pair_record["pair_group"],
                "front_filename": front_image.filename,
                "back_filename": back_image.filename,
                "front_point3d_id": front_map["point3d_id"],
                "back_point3d_id": back_map["point3d_id"],
                "front_xyz": front_map["xyz"],
                "back_xyz": back_map["xyz"],
                "front_feature_xy": front_xy.tolist(),
                "back_feature_xy": back_xy.tolist(),
                "front_mapping_error_px": front_map["nearest_distance_px"],
                "back_mapping_error_px": back_map["nearest_distance_px"],
                "front_second_point2d_distance_px": front_map[
                    "second_distinct_point_distance_px"
                ],
                "back_second_point2d_distance_px": back_map[
                    "second_distinct_point_distance_px"
                ],
                "front_distinct_point_candidates_within_1px": front_map[
                    "distinct_candidates_within_cap"
                ],
                "back_distinct_point_candidates_within_1px": back_map[
                    "distinct_candidates_within_cap"
                ],
                "mapping_method": "nearest synthetic exported Point2D, max 1.0 processed-image pixel",
                "mapping_error_sum_px": float(
                    front_map["nearest_distance_px"] + back_map["nearest_distance_px"]
                ),
                "match_xy": [front_xy.tolist(), back_xy.tolist()],
            }
        )
    summary = {
        "verified_f_inlier_count": len(inlier_matches),
        "mapped_on_both_sides_count": len(candidates),
        "front_mapping_rejected_count": rejected_front,
        "back_mapping_rejected_count": rejected_back,
    }
    pair_record.update(summary)
    return candidates, summary


def _percentiles(values: list[float] | np.ndarray) -> dict:
    array = np.asarray(values, dtype=float)
    array = array[np.isfinite(array)]
    if not len(array):
        return {"count": 0, "median": None, "p90": None, "p95": None, "max": None}
    return {
        "count": len(array),
        "median": float(np.median(array)),
        "p90": float(np.percentile(array, 90)),
        "p95": float(np.percentile(array, 95)),
        "max": float(np.max(array)),
    }


def _matching_summary(pair_records: list[dict]) -> dict:
    return {
        "pair_count": len(pair_records),
        "pairs_with_verified_geometry": sum(
            row["status"] == "verified" for row in pair_records
        ),
        "raw_knn_query_count_total": sum(
            row["raw_knn_query_count"] for row in pair_records
        ),
        "mutual_ratio_match_count_total": sum(
            row["mutual_ratio_match_count"] for row in pair_records
        ),
        "fundamental_model_inlier_count_total": sum(
            row.get("fundamental_model_inlier_count", 0) for row in pair_records
        ),
        "verified_f_inlier_count_total": sum(
            row.get("fundamental_model_inlier_count", 0)
            for row in pair_records
            if row["status"] == "verified"
        ),
    }


def _counterpart_multiplicity(rows: list[dict]) -> dict:
    front_to_back: dict[int, set[int]] = defaultdict(set)
    back_to_front: dict[int, set[int]] = defaultdict(set)
    for row in rows:
        front_to_back[int(row["front_point3d_id"])].add(int(row["back_point3d_id"]))
        back_to_front[int(row["back_point3d_id"])].add(int(row["front_point3d_id"]))
    front_counts = [len(values) for values in front_to_back.values()]
    back_counts = [len(values) for values in back_to_front.values()]
    return {
        "front_points_with_multiple_back_counterparts": sum(
            count > 1 for count in front_counts
        ),
        "back_points_with_multiple_front_counterparts": sum(
            count > 1 for count in back_counts
        ),
        "max_back_counterparts_per_front_point": max(front_counts, default=0),
        "max_front_counterparts_per_back_point": max(back_counts, default=0),
    }


def _robust_diagonal(points: np.ndarray) -> float:
    values = np.asarray(points, dtype=float)
    if values.ndim != 2 or values.shape[1] != 3 or len(values) < 2:
        raise ValueError("robust scene extent requires at least two Nx3 points")
    low, high = np.percentile(values, [1, 99], axis=0)
    diagonal = float(np.linalg.norm(high - low))
    if not math.isfinite(diagonal) or diagonal <= 0:
        raise ValueError("robust scene extent is invalid")
    return diagonal


def _spatial_support(points: np.ndarray) -> dict:
    values = np.asarray(points, dtype=float)
    if not len(values):
        return {"count": 0, "pca_stddev_ratios": [], "occupied_8cube_cells": 0}
    low, high = np.percentile(values, [1, 99], axis=0)
    centered = values - values.mean(axis=0)
    eigenvalues = np.maximum(
        np.linalg.eigvalsh(centered.T @ centered / len(values)), 0
    )[::-1]
    ratios = (
        (np.sqrt(eigenvalues / eigenvalues[0])).tolist()
        if eigenvalues[0] > 0
        else [0.0, 0.0, 0.0]
    )
    width = np.maximum(high - low, 1e-12)
    normalized = np.clip((values - low) / width, 0.0, 1.0 - 1e-12)
    cells = np.floor(normalized * 8).astype(int)
    occupied = len({tuple(row) for row in cells})
    return {
        "count": len(values),
        "percentile_1_99_extent": width.tolist(),
        "pca_stddev_ratios": ratios,
        "occupied_8cube_cells": occupied,
    }


def _rotation_delta_deg(first: np.ndarray, second: np.ndarray) -> float:
    relative = np.asarray(first) @ np.asarray(second).T
    cosine = np.clip((np.trace(relative) - 1.0) / 2.0, -1.0, 1.0)
    return float(np.degrees(np.arccos(cosine)))


def _transform_json(transform: dict) -> dict:
    return {
        "direction": "backside sparse world -> main-front sparse world",
        "scale": float(transform["scale"]),
        "rotation": np.asarray(transform["rotation"], dtype=float).tolist(),
        "translation": np.asarray(transform["translation"], dtype=float).tolist(),
        "equation": "p_front = scale * rotation @ p_back + translation",
    }


def _fit_folds(
    rows: list[dict], front_extent: float, back_extent: float, normalize_extent: float
) -> dict:
    by_fold = {
        fold: [
            row
            for row in rows
            if registration.pair_group_fold(row["pair_group"], folds=SPLIT_FOLDS)
            == fold
        ]
        for fold in range(SPLIT_FOLDS)
    }
    fold_results = {}
    fold_transforms = {}
    for held_out_fold in range(SPLIT_FOLDS):
        fit_rows = [
            row
            for fold, group_rows in by_fold.items()
            if fold != held_out_fold
            for row in group_rows
        ]
        held_rows = by_fold[held_out_fold]
        fit_groups = sorted({row["pair_group"] for row in fit_rows})
        held_groups = sorted({row["pair_group"] for row in held_rows})
        fold_result = {
            "fit_unique_3d_pairs": len(fit_rows),
            "fit_image_pair_groups": len(fit_groups),
            "held_out_unique_3d_pairs": len(held_rows),
            "held_out_image_pair_groups": len(held_groups),
            "fit_fold_ids": [
                fold for fold in range(SPLIT_FOLDS) if fold != held_out_fold
            ],
            "held_out_fold_id": held_out_fold,
        }
        if len(fit_rows) < 3:
            fold_result["status"] = "insufficient_fit_correspondences"
            fold_results[str(held_out_fold)] = fold_result
            continue
        source = np.asarray([row["back_xyz"] for row in fit_rows], dtype=float)
        target = np.asarray([row["front_xyz"] for row in fit_rows], dtype=float)
        threshold = SIM3_THRESHOLD_FRACTION * normalize_extent
        try:
            transform, inlier_mask = registration.ransac_sim3(
                source,
                target,
                threshold=threshold,
                iterations=SIM3_RANSAC_ITERATIONS,
                seed=SIM3_RANSAC_SEED,
                source_extent=back_extent,
                target_extent=front_extent,
            )
        except ValueError as error:
            fold_result["status"] = "fit_failed"
            fold_result["reason"] = str(error)
            fold_results[str(held_out_fold)] = fold_result
            continue
        fit_residuals = registration.correspondence_residuals(
            source, target, transform, normalization_extent=normalize_extent
        )
        fit_inlier_residuals = fit_residuals[inlier_mask]
        held_residuals = []
        if held_rows:
            held_source = np.asarray(
                [row["back_xyz"] for row in held_rows], dtype=float
            )
            held_target = np.asarray(
                [row["front_xyz"] for row in held_rows], dtype=float
            )
            held_residuals = registration.correspondence_residuals(
                held_source,
                held_target,
                transform,
                normalization_extent=normalize_extent,
            )
        fold_result.update(
            {
                "status": "estimated",
                "ransac_inlier_count": int(inlier_mask.sum()),
                "fit_residuals_all": _percentiles(fit_residuals),
                "fit_residuals_consensus": _percentiles(fit_inlier_residuals),
                "held_out_residuals": _percentiles(held_residuals),
                "transform": _transform_json(transform),
            }
        )
        fold_transforms[held_out_fold] = transform
        fold_results[str(held_out_fold)] = fold_result

    primary = fold_transforms.get(HOLDOUT_FOLD)
    stability = {
        "status": "insufficient_successful_folds",
        "pairwise_differences_from_fold_0": {},
    }
    if primary is not None:
        differences = {}
        for fold, transform in sorted(fold_transforms.items()):
            reference = primary
            differences[str(fold)] = {
                "relative_scale_difference": float(
                    transform["scale"] / reference["scale"] - 1.0
                ),
                "rotation_difference_degrees": _rotation_delta_deg(
                    transform["rotation"], reference["rotation"]
                ),
                "translation_difference_normalized": float(
                    np.linalg.norm(transform["translation"] - reference["translation"])
                    / normalize_extent
                ),
            }
        successful_folds = len(fold_transforms)
        stability = {
            "status": "four_folds_estimated"
            if successful_folds == SPLIT_FOLDS
            else "partial_folds_estimated",
            "successful_fold_count": successful_folds,
            "pairwise_differences_from_fold_0": differences,
            "max_abs_relative_scale_difference": max(
                (
                    abs(item["relative_scale_difference"])
                    for item in differences.values()
                ),
                default=None,
            ),
            "max_rotation_difference_degrees": max(
                (item["rotation_difference_degrees"] for item in differences.values()),
                default=None,
            ),
            "max_translation_difference_normalized": max(
                (
                    item["translation_difference_normalized"]
                    for item in differences.values()
                ),
                default=None,
            ),
        }
    return {
        "fold_count": SPLIT_FOLDS,
        "assignment": "int(SHA256(front_filename + '|' + back_filename)[:8], 16) % 4",
        "primary_fit_folds": [1, 2, 3],
        "primary_held_out_fold": HOLDOUT_FOLD,
        "normalization_extent_arbitrary_units": normalize_extent,
        "ransac_inlier_threshold_fraction": SIM3_THRESHOLD_FRACTION,
        "ransac_inlier_threshold_arbitrary_units": SIM3_THRESHOLD_FRACTION
        * normalize_extent,
        "ransac_iterations": SIM3_RANSAC_ITERATIONS,
        "ransac_seed": SIM3_RANSAC_SEED,
        "folds": fold_results,
        "transform_stability": stability,
        "primary_transform": _transform_json(primary) if primary is not None else None,
    }


def _load_mesh_nodes(
    glb_path: Path, filenames: set[str]
) -> tuple[list[dict], np.ndarray]:
    import re

    import trimesh

    scene = trimesh.load(glb_path, force="scene", process=False)
    geometry_nodes = []
    for node in scene.graph.nodes_geometry:
        transform, geometry_name = scene.graph.get(node)
        match = re.fullmatch(r"geometry_(\d+)", geometry_name)
        if not match:
            raise ValueError(
                f"unexpected MapAnything GLB geometry name: {geometry_name}"
            )
        geometry_nodes.append((int(match.group(1)), node, geometry_name, transform))
    geometry_nodes.sort(key=lambda row: row[0])
    export_names = sorted(filenames)
    if len(geometry_nodes) != 16 or [row[0] for row in geometry_nodes] != list(
        range(16)
    ):
        raise ValueError("MapAnything GLB per-view geometry membership is not 16 nodes")

    meshes, frame_transforms = [], []
    for export_index, node, geometry_name, transform in geometry_nodes:
        image_name = export_names[export_index]
        geometry = scene.geometry[geometry_name]
        vertices = np.asarray(geometry.vertices, dtype=float)
        faces = np.asarray(geometry.faces, dtype=np.int64)
        matrix = np.asarray(transform, dtype=float)
        if not np.isfinite(vertices).all() or not np.isfinite(matrix).all():
            raise ValueError(f"non-finite GLB data in {geometry_name}")
        world_vertices = candidate_validation.transform_scene_vertices(vertices, matrix)
        frame_transforms.append(matrix)
        colors = (
            np.asarray(geometry.visual.vertex_colors, dtype=np.uint8)
            if geometry.visual.kind == "vertex"
            else None
        )
        meshes.append(
            {
                "image_filename": image_name,
                "geometry_name": geometry_name,
                "node": str(node),
                "vertices": world_vertices,
                "faces": faces,
                "colors": colors,
            }
        )
    reference = frame_transforms[0]
    if any(
        not np.allclose(matrix, reference, atol=1e-6) for matrix in frame_transforms[1:]
    ):
        raise ValueError("per-view GLB nodes do not share one scene-frame transform")
    return meshes, reference


def _surface_neighborhood_points(
    meshes: list[dict],
    anchors_by_image: dict[str, list[np.ndarray]],
    *,
    radius: float,
    max_samples: int,
    seed: int,
) -> tuple[np.ndarray, dict]:
    from scipy.spatial import cKDTree

    triangles_by_mesh = []
    candidate_triangle_count = 0
    indexed_mesh_count = 0
    for mesh in meshes:
        anchors = anchors_by_image.get(mesh["image_filename"], [])
        if not anchors:
            continue
        vertices = np.asarray(mesh["vertices"], dtype=float)
        faces = np.asarray(mesh["faces"], dtype=np.int64)
        tree = cKDTree(vertices)
        neighborhoods = tree.query_ball_point(
            np.asarray(anchors, dtype=float), r=radius
        )
        nearby_vertex_ids = sorted(
            {index for result in neighborhoods for index in result}
        )
        if not nearby_vertex_ids:
            continue
        selected_faces = np.isin(faces, nearby_vertex_ids).any(axis=1)
        triangles = vertices[faces[selected_faces]]
        if len(triangles):
            triangles_by_mesh.append(triangles)
            candidate_triangle_count += len(triangles)
            indexed_mesh_count += 1

    if not triangles_by_mesh:
        return np.empty((0, 3)), {
            "status": "no_mesh_triangles_near_correspondence_anchors",
            "candidate_triangle_count": 0,
            "sample_count": 0,
            "indexed_mesh_count": indexed_mesh_count,
        }

    triangles = np.concatenate(triangles_by_mesh, axis=0)
    areas = 0.5 * np.linalg.norm(
        np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0]),
        axis=1,
    )
    valid = np.isfinite(areas) & (areas > 0)
    triangles, areas = triangles[valid], areas[valid]
    if not len(triangles) or float(areas.sum()) <= 0:
        return np.empty((0, 3)), {
            "status": "no_non_degenerate_mesh_triangles_near_correspondence_anchors",
            "candidate_triangle_count": candidate_triangle_count,
            "sample_count": 0,
            "indexed_mesh_count": indexed_mesh_count,
        }

    sample_count = min(max_samples, max(1000, len(triangles)))
    rng = np.random.default_rng(seed)
    selected = rng.choice(
        len(triangles), size=sample_count, replace=True, p=areas / areas.sum()
    )
    chosen = triangles[selected]
    root_u = np.sqrt(rng.random(sample_count))
    second_u = rng.random(sample_count)
    points = (
        (1 - root_u[:, None]) * chosen[:, 0]
        + (root_u * (1 - second_u))[:, None] * chosen[:, 1]
        + (root_u * second_u)[:, None] * chosen[:, 2]
    )
    return points, {
        "status": "sampled",
        "candidate_triangle_count": candidate_triangle_count,
        "non_degenerate_triangle_count": len(triangles),
        "sample_count": len(points),
        "indexed_mesh_count": indexed_mesh_count,
        "sampling": "deterministic area-weighted triangle sampling with seeded uniform barycentric coordinates",
    }


def _mesh_overlap(
    meshes_front: list[dict],
    meshes_back: list[dict],
    transform: dict,
    *,
    front_to_scene: np.ndarray,
    back_to_scene: np.ndarray,
    support_rows: list[dict],
    extent: float,
) -> dict:
    from scipy.spatial import cKDTree

    scene_transform = registration.scene_transform_sim3(
        transform, back_to_scene, front_to_scene
    )
    radius = MESH_SUPPORT_RADIUS_FRACTION * extent
    front_anchors: dict[str, list[np.ndarray]] = defaultdict(list)
    back_anchors: dict[str, list[np.ndarray]] = defaultdict(list)
    for row in support_rows:
        front_anchor = candidate_validation.transform_scene_vertices(
            np.asarray(row["front_xyz"], dtype=float)[None, :], front_to_scene
        )[0]
        back_anchor = candidate_validation.transform_scene_vertices(
            np.asarray(row["back_xyz"], dtype=float)[None, :], back_to_scene
        )[0]
        front_anchors[row["front_filename"]].append(front_anchor)
        back_anchors[row["back_filename"]].append(back_anchor)
    front_points, front_sample_info = _surface_neighborhood_points(
        meshes_front,
        front_anchors,
        radius=radius,
        max_samples=MESH_SAMPLE_LIMIT_PER_SIDE,
        seed=108,
    )
    back_points, back_sample_info = _surface_neighborhood_points(
        meshes_back,
        back_anchors,
        radius=radius,
        max_samples=MESH_SAMPLE_LIMIT_PER_SIDE,
        seed=109,
    )
    if not len(front_points) or not len(back_points):
        return {
            "status": "insufficient_mesh_surface_support_near_held_out_anchors",
            "support_radius_fraction_of_main_extent": MESH_SUPPORT_RADIUS_FRACTION,
            "front_surface_sampling": front_sample_info,
            "back_surface_sampling": back_sample_info,
            "symmetric_sampled_surface_distance": None,
        }
    back_points = registration.sim3_apply(back_points, scene_transform)
    front_tree, back_tree = cKDTree(front_points), cKDTree(back_points)
    front_to_back = back_tree.query(front_points, k=1, workers=1)[0] / extent
    back_to_front = front_tree.query(back_points, k=1, workers=1)[0] / extent
    return {
        "status": "measured_on_held_out_anchor_neighborhoods",
        "interpretation": "approximate symmetric surface proximity from deterministic area-weighted triangle samples in neighborhoods around held-out anchors; non-overlapping object regions are excluded",
        "support_radius_fraction_of_main_extent": MESH_SUPPORT_RADIUS_FRACTION,
        "front_surface_sampling": front_sample_info,
        "back_surface_sampling": back_sample_info,
        "front_overlap_sample_count": len(front_points),
        "back_overlap_sample_count": len(back_points),
        "front_to_back_normalized_distance": _percentiles(front_to_back),
        "back_to_front_normalized_distance": _percentiles(back_to_front),
        "symmetric_sampled_surface_distance": _percentiles(
            np.concatenate((front_to_back, back_to_front))
        ),
        "normal_agreement": "not computed; GLB per-view winding/normals are not treated as cross-capture truth",
        "scene_frame_sim3": _transform_json(scene_transform),
    }


def _render_registration(
    meshes_front: list[dict],
    meshes_back: list[dict],
    transform: dict,
    front_to_scene: np.ndarray,
    back_to_scene: np.ndarray,
    front_cameras: dict[str, CandidateImage],
    back_cameras: dict[str, CandidateImage],
    output_dir: Path,
) -> list[str]:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    scene_transform = registration.scene_transform_sim3(
        transform, back_to_scene, front_to_scene
    )
    back_aligned = [
        {
            **mesh,
            "vertices": registration.sim3_apply(mesh["vertices"], scene_transform),
        }
        for mesh in meshes_back
    ]
    views = [
        ("front", 0, 0),
        ("back", 0, 180),
        ("left", 0, 90),
        ("right", 0, -90),
        ("top", 90, 0),
        ("isometric", 28, -45),
    ]
    camera_rows = []
    for side, cameras in (("front", front_cameras), ("back", back_cameras)):
        for name, camera in cameras.items():
            source_frame = front_to_scene if side == "front" else back_to_scene
            center = candidate_validation.transform_scene_vertices(
                camera.center[None, :], source_frame
            )[0]
            if side == "back":
                center = registration.sim3_apply(center[None, :], scene_transform)[0]
            camera_rows.append((side, name, center))

    output_dir.mkdir(parents=True, exist_ok=True)
    files = []
    styles = (
        ("main-front-only", [("front", meshes_front, "#2b83ba")]),
        ("transformed-backside-only", [("back", back_aligned, "#fdae61")]),
        (
            "combined-diagnostic-colors",
            [("front", meshes_front, "#2b83ba"), ("back", back_aligned, "#fdae61")],
        ),
        (
            "combined-geometry-only",
            [("front", meshes_front, "#aab1b8"), ("back", back_aligned, "#d5d8dc")],
        ),
    )
    total_faces = sum(len(mesh["faces"]) for mesh in meshes_front + back_aligned)
    stride = max(1, math.ceil(total_faces / 90_000))
    for title, groups in styles:
        fig = plt.figure(figsize=(16, 10), dpi=120)
        all_vertices = np.concatenate(
            [mesh["vertices"] for _, meshes, _ in groups for mesh in meshes], axis=0
        )
        low, high = np.percentile(all_vertices, [1, 99], axis=0)
        middle = (low + high) / 2
        radius = max(float(np.max(high - low)) / 2, 1e-3)
        for index, (view_name, elevation, azimuth) in enumerate(views, start=1):
            ax = fig.add_subplot(2, 3, index, projection="3d")
            for side, meshes, color in groups:
                triangles = []
                colors = []
                for mesh in meshes:
                    faces = mesh["faces"]
                    selected = np.arange(0, len(faces), stride, dtype=np.int64)
                    if not len(selected):
                        continue
                    triangles.append(mesh["vertices"][faces[selected]])
                    if (
                        title == "combined-diagnostic-colors"
                        and mesh["colors"] is not None
                    ):
                        colors.append(
                            mesh["colors"][faces[selected], :3].mean(axis=1) / 255.0
                        )
                    else:
                        from matplotlib.colors import to_rgb

                        colors.append(np.tile(to_rgb(color), (len(selected), 1)))
                if triangles:
                    ax.add_collection3d(
                        Poly3DCollection(
                            np.concatenate(triangles, axis=0),
                            facecolors=np.concatenate(colors, axis=0),
                            edgecolors="none",
                            linewidths=0,
                            alpha=0.9 if title.startswith("combined") else 1.0,
                        )
                    )
            for side, _name, center in camera_rows:
                if title == "main-front-only" and side != "front":
                    continue
                if title == "transformed-backside-only" and side != "back":
                    continue
                marker = "o" if side == "front" else "^"
                color = "#2b83ba" if side == "front" else "#fdae61"
                ax.scatter(*center, marker=marker, color=color, s=4, alpha=0.45)
            ax.set_xlim(middle[0] - radius, middle[0] + radius)
            ax.set_ylim(middle[1] - radius, middle[1] + radius)
            ax.set_zlim(middle[2] - radius, middle[2] + radius)
            ax.set_box_aspect((1, 1, 1))
            ax.set_facecolor("#111820")
            ax.view_init(elev=elevation, azim=azimuth)
            ax.set_title(view_name, color="white")
            ax.set_axis_off()
        fig.patch.set_facecolor("#111820")
        fig.suptitle(
            f"{title} — tentative fold-0 Sim(3), arbitrary units", color="white"
        )
        fig.tight_layout()
        path = output_dir / f"{title}-views.png"
        fig.savefig(path, facecolor="#111820")
        plt.close(fig)
        files.append(str(path))
    return files


def _candidate_review_summary(
    candidate: dict, images: dict[str, CandidateImage]
) -> dict:
    all_xyz = np.concatenate([image.point3d_xyz for image in images.values()], axis=0)
    unique_xyz = np.asarray(
        [
            np.asarray(point.xyz, dtype=float)
            for point in candidate["reconstruction"].points3D.values()
        ],
        dtype=float,
    )
    return {
        "side": candidate["side"],
        "registered_images": len(images),
        "point3d_count": len(candidate["reconstruction"].points3D),
        "observation_count": int(
            sum(len(image.point3d_ids) for image in images.values())
        ),
        "robust_sparse_extent_arbitrary_units": _robust_diagonal(unique_xyz),
        "camera_centers": {
            name: image.center.tolist() for name, image in sorted(images.items())
        },
        "observation_count_by_image": {
            name: len(image.point3d_ids) for name, image in sorted(images.items())
        },
        "projected_observation_position_finiteness": bool(np.isfinite(all_xyz).all()),
    }


def _camera_trajectory_summary(
    images: dict[str, CandidateImage], poses: dict[str, np.ndarray], extent: float
) -> dict:
    ordered = sorted(
        images.values(), key=lambda image: (image.timestamp_seconds, image.filename)
    )
    centers = {name: -pose[:3, :3].T @ pose[:3, 3] for name, pose in poses.items()}
    consecutive = []
    for first, second in pairwise(ordered):
        center_step = float(
            np.linalg.norm(centers[second.filename] - centers[first.filename])
        )
        consecutive.append(
            {
                "from": first.filename,
                "to": second.filename,
                "timestamp_gap_seconds": second.timestamp_seconds
                - first.timestamp_seconds,
                "center_step_arbitrary_units": center_step,
                "center_step_normalized_by_main_front_extent": center_step / extent,
                "rotation_change_degrees": _rotation_delta_deg(
                    poses[first.filename][:3, :3], poses[second.filename][:3, :3]
                ),
            }
        )
    center_array = np.asarray([centers[image.filename] for image in ordered])
    low, high = np.percentile(center_array, [1, 99], axis=0)
    rotation_changes = [item["rotation_change_degrees"] for item in consecutive]
    normalized_steps = [
        item["center_step_normalized_by_main_front_extent"] for item in consecutive
    ]
    return {
        "timestamp_order": [image.filename for image in ordered],
        "camera_poses": {
            image.filename: {
                "timestamp_seconds": image.timestamp_seconds,
                "camera_center": centers[image.filename].tolist(),
                "cam_from_world_rotation": poses[image.filename][:3, :3].tolist(),
            }
            for image in ordered
        },
        "robust_camera_center_extent_arbitrary_units": float(
            np.linalg.norm(high - low)
        ),
        "consecutive_motion": consecutive,
        "consecutive_center_step_normalized": _percentiles(normalized_steps),
        "consecutive_rotation_degrees": _percentiles(rotation_changes),
    }


def _camera_alignment_summary(
    front_images: dict[str, CandidateImage],
    back_images: dict[str, CandidateImage],
    sparse_transform: dict,
    front_to_scene: np.ndarray,
    back_to_scene: np.ndarray,
    normalize_extent: float,
) -> dict:
    front_sparse_to_scene = {
        "scale": 1.0,
        "rotation": front_to_scene[:3, :3],
        "translation": front_to_scene[:3, 3],
    }
    back_sparse_to_scene = {
        "scale": 1.0,
        "rotation": back_to_scene[:3, :3],
        "translation": back_to_scene[:3, 3],
    }
    scene_transform = registration.scene_transform_sim3(
        sparse_transform, back_to_scene, front_to_scene
    )
    front_poses = {
        name: registration.camera_pose_sim3(image.cam_from_world, front_sparse_to_scene)
        for name, image in front_images.items()
    }
    back_poses = {
        name: registration.camera_pose_sim3(
            registration.camera_pose_sim3(image.cam_from_world, back_sparse_to_scene),
            scene_transform,
        )
        for name, image in back_images.items()
    }
    return {
        "pose_convention": "COLMAP cam_from_world; center=-R^T t; transformed camera poses preserve image projection under a positive world Sim(3)",
        "coordinate_frame": "both camera sets expressed in main-front GLB scene coordinates; backside sparse -> backside scene -> tentative back-to-front scene Sim(3)",
        "normalization_extent_main_front_robust_arbitrary_units": normalize_extent,
        "back_to_front_scene_transform": _transform_json(scene_transform),
        "front": _camera_trajectory_summary(
            front_images, front_poses, normalize_extent
        ),
        "backside_transformed": _camera_trajectory_summary(
            back_images, back_poses, normalize_extent
        ),
    }


def run(output_root: Path) -> dict:
    if output_root.exists():
        raise FileExistsError(
            f"refusing to overwrite registration workspace: {output_root}"
        )
    if not output_root.resolve().is_relative_to(
        (REPO / "results/mapanything").resolve()
    ):
        raise ValueError(
            "registration outputs must remain below ignored results/mapanything"
        )

    candidates = {side: _candidate_config(side) for side in ("front", "back")}
    import pycolmap

    reconstructions = {}
    camera_images = {}
    for side, candidate in candidates.items():
        reconstruction = pycolmap.Reconstruction(str(candidate["model_dir"] / "sparse"))
        candidate["reconstruction"] = reconstruction
        camera_images[side] = _load_model(candidate, pycolmap)
        reconstructions[side] = reconstruction

    raw_before = {
        name: candidate_validation.sha256_file(RAW_CAPTURE_B / name)
        for name in EXPECTED_RAW
    }
    r116_before = {
        name: candidate_validation.sha256_file(R116_SPARSE / name)
        for name in EXPECTED_R116
    }
    registration.verify_hashes(raw_before, EXPECTED_RAW)
    registration.verify_hashes(r116_before, EXPECTED_R116)
    source_snapshot_before = _snapshot_sources(candidates)

    output_root.mkdir(parents=True)
    staged_image_paths = {}
    staged_image_hashes = {}
    for side, candidate in candidates.items():
        target_dir = output_root / "source-images" / side
        target_dir.mkdir(parents=True)
        for name in sorted(candidate["expected_names"]):
            source = candidate["output_image_dir"] / name
            target = target_dir / name
            shutil.copy2(source, target)
            source_hash = candidate_validation.sha256_file(source)
            if candidate_validation.sha256_file(target) != source_hash:
                raise ValueError(f"staged image hash mismatch: {side}/{name}")
            staged_image_paths[(side, name)] = target
            staged_image_hashes[f"{side}:{name}"] = source_hash

    main_extent = float(
        json.loads(ROBUST_EXTENT_REPORT.read_text(encoding="utf-8"))["mesh"][
            "robust_geometry"
        ]["percentile_1_99_diagonal"]
    )
    protocol = {
        "issue": 108,
        "source_candidates": {
            side: {
                "input_manifest_sha256": candidate_validation.sha256_file(
                    candidate["manifest_path"]
                ),
                "m7_manifest_sha256": candidate["m7_manifest_hash"],
                "artifact_hashes": candidate["artifact_hashes"],
                "selected_input_hashes": candidate["source_image_hashes"],
                "processed_match_image_hashes": candidate["processed_image_hashes"],
            }
            for side, candidate in candidates.items()
        },
        "mapping": {
            "method": "nearest_exported_point2d_mapping",
            "semantics": "COLMAP Point2D observations are synthetic projections of the voxel-downsampled MapAnything 3D cloud, not source feature tracks",
            "coordinate_raster": "294x518 MapAnything processed candidate images",
            "max_mapping_error_px": MAPPING_MAX_PX,
            "second_nearest_and_candidates_within_cap_recorded": True,
            "limitations": "pixel displacement is bounded; it does not bound 3D depth/visibility correctness",
        },
        "image_matching": {
            "pair_count": 256,
            "opencv_version": None,
            "device": "CPU; OpenCV threads=1",
            "sift": SIFT_SETTINGS,
            "matcher": "BFMatcher NORM_L2 k=2, Lowe ratio=0.75 in both directions, reciprocal mutual intersection",
            "fundamental_matrix_method": "USAC_MAGSAC",
            "fundamental_matrix_threshold_px": F_RANSAC_THRESHOLD_PX,
            "confidence": F_RANSAC_CONFIDENCE,
            "max_iterations": F_RANSAC_MAX_ITERATIONS,
            "per_pair_rng_seed": "positive_31_bit(first_8_hex(SHA256(front_filename + '|' + back_filename)))",
        },
        "correspondence_split": {
            "fold_count": SPLIT_FOLDS,
            "rule": "int(SHA256(front_filename + '|' + back_filename)[:8],16) % 4",
            "primary_fit_folds": [1, 2, 3],
            "primary_holdout_fold": HOLDOUT_FOLD,
            "unique_3d_pair_group_assignment": "lexicographically first verified image-pair group; all duplicate occurrences retained as provenance",
        },
        "sim3": {
            "direction": "backside sparse world -> main-front sparse world",
            "equation": "p_front = s * R * p_back + t",
            "estimator": "3-point seeded NumPy RANSAC with Umeyama refit on consensus",
            "seed": SIM3_RANSAC_SEED,
            "iterations": SIM3_RANSAC_ITERATIONS,
            "inlier_threshold_fraction_of_front_robust_mesh_extent": SIM3_THRESHOLD_FRACTION,
            "front_mesh_extent_arbitrary_units_from_m7": main_extent,
            "inlier_threshold_arbitrary_units": SIM3_THRESHOLD_FRACTION * main_extent,
            "degenerate_sample_rule": "reject if twice triangle area <= 1e-8 * sparse 1-99 extent diagonal squared on either side",
            "scale_and_rotation": "scale must be positive; rotation must have determinant +1; no reflection",
        },
        "mesh_overlap": {
            "support_source": "held-out correspondence 3D anchors only",
            "neighborhood_radius_fraction_of_front_robust_extent": MESH_SUPPORT_RADIUS_FRACTION,
            "max_sample_count_per_side": MESH_SAMPLE_LIMIT_PER_SIDE,
            "metric": "symmetric nearest distance between deterministic area-weighted triangle samples from per-view mesh neighborhoods, normalized by main-front robust extent",
            "normal_agreement": "not computed",
        },
        "raw_sqlite": "not opened; this analysis does not use any Capture A/B database",
        "raw_and_r116_hashes_before": {"capture_b": raw_before, "r116": r116_before},
        "staged_processed_image_hashes": staged_image_hashes,
    }
    import cv2

    protocol["image_matching"]["opencv_version"] = cv2.__version__
    (output_root / "precommit.json").write_text(
        json.dumps(protocol, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )

    features, image_shapes = _extract_features(staged_image_paths)
    pair_records, correspondence_candidates = [], []
    for front_name in sorted(candidates["front"]["expected_names"]):
        for back_name in sorted(candidates["back"]["expected_names"]):
            group = registration.pair_group_key(front_name, back_name)
            record, inlier_indices = _verify_pair(
                cv2,
                group,
                *features[("front", front_name)],
                image_shapes[("front", front_name)],
                *features[("back", back_name)],
                image_shapes[("back", back_name)],
            )
            if record["status"] == "verified":
                mapped, _ = _make_correspondences(
                    record,
                    inlier_indices,
                    features[("front", front_name)][0],
                    features[("back", back_name)][0],
                    camera_images["front"][front_name],
                    camera_images["back"][back_name],
                )
                correspondence_candidates.extend(mapped)
            else:
                record.update(
                    {
                        "mapped_on_both_sides_count": 0,
                        "front_mapping_rejected_count": 0,
                        "back_mapping_rejected_count": 0,
                    }
                )
            pair_records.append(record)

    deduplicated = registration.deduplicate_point_pairs(correspondence_candidates)
    fold_data = _fit_folds(
        deduplicated,
        _robust_diagonal(
            np.asarray(
                [point.xyz for point in reconstructions["front"].points3D.values()]
            )
        ),
        _robust_diagonal(
            np.asarray(
                [point.xyz for point in reconstructions["back"].points3D.values()]
            )
        ),
        main_extent,
    )

    front_points = np.asarray(
        [point.xyz for point in reconstructions["front"].points3D.values()], dtype=float
    )
    back_points = np.asarray(
        [point.xyz for point in reconstructions["back"].points3D.values()], dtype=float
    )
    front_meshes, front_scene_frame = _load_mesh_nodes(
        candidates["front"]["artifact_paths"]["dense_mesh.glb"],
        candidates["front"]["expected_names"],
    )
    back_meshes, back_scene_frame = _load_mesh_nodes(
        candidates["back"]["artifact_paths"]["dense_mesh.glb"],
        candidates["back"]["expected_names"],
    )
    mesh_overlap = None
    renders = []
    primary = fold_data["primary_transform"]
    if primary is not None:
        transform = {
            "scale": primary["scale"],
            "rotation": np.asarray(primary["rotation"], dtype=float),
            "translation": np.asarray(primary["translation"], dtype=float),
        }
        primary_heldout_rows = [
            row
            for row in deduplicated
            if registration.pair_group_fold(row["pair_group"], folds=SPLIT_FOLDS)
            == HOLDOUT_FOLD
        ]
        mesh_overlap = _mesh_overlap(
            front_meshes,
            back_meshes,
            transform,
            front_to_scene=front_scene_frame,
            back_to_scene=back_scene_frame,
            support_rows=primary_heldout_rows,
            extent=main_extent,
        )
        renders = _render_registration(
            front_meshes,
            back_meshes,
            transform,
            front_scene_frame,
            back_scene_frame,
            camera_images["front"],
            camera_images["back"],
            output_root / "renders",
        )

    source_snapshot_after = _snapshot_sources(candidates)
    registration.verify_hashes(source_snapshot_after, source_snapshot_before)
    raw_after = {
        name: candidate_validation.sha256_file(RAW_CAPTURE_B / name)
        for name in EXPECTED_RAW
    }
    r116_after = {
        name: candidate_validation.sha256_file(R116_SPARSE / name)
        for name in EXPECTED_R116
    }
    registration.verify_hashes(raw_after, raw_before)
    registration.verify_hashes(r116_after, r116_before)

    mapping_front = [row["front_mapping_error_px"] for row in correspondence_candidates]
    mapping_back = [row["back_mapping_error_px"] for row in correspondence_candidates]
    unique_front_ids = len({row["front_point3d_id"] for row in deduplicated})
    unique_back_ids = len({row["back_point3d_id"] for row in deduplicated})
    pair_group_counts = len({row["pair_group"] for row in deduplicated})
    report = {
        "issue": 108,
        "status": "diagnostic_complete",
        "precommit": protocol,
        "candidate_models": {
            "front": _candidate_review_summary(
                candidates["front"], camera_images["front"]
            ),
            "back": _candidate_review_summary(
                candidates["back"], camera_images["back"]
            ),
        },
        "cross_capture_matching": {
            **_matching_summary(pair_records),
            "pair_records": pair_records,
        },
        "point2d_mapping": {
            "method": "nearest synthetic exported Point2D, max 1.0 processed-image pixel",
            "candidate_2d3d_correspondence_count_before_dedup": len(
                correspondence_candidates
            ),
            "unique_front_point3d_count": unique_front_ids,
            "unique_back_point3d_count": unique_back_ids,
            "unique_3d3d_pair_count": len(deduplicated),
            "image_pair_group_count": pair_group_counts,
            "point_correspondence_multiplicity": _counterpart_multiplicity(
                deduplicated
            ),
            "front_pixel_mapping_error": _percentiles(mapping_front),
            "back_pixel_mapping_error": _percentiles(mapping_back),
            "front_mapping_ambiguous_with_multiple_3d_points_within_1px": int(
                sum(
                    row["front_distinct_point_candidates_within_1px"] > 1
                    for row in correspondence_candidates
                )
            ),
            "back_mapping_ambiguous_with_multiple_3d_points_within_1px": int(
                sum(
                    row["back_distinct_point_candidates_within_1px"] > 1
                    for row in correspondence_candidates
                )
            ),
            "front_support_spatial": _spatial_support(
                np.asarray([row["front_xyz"] for row in deduplicated], dtype=float)
            )
            if deduplicated
            else _spatial_support(np.empty((0, 3))),
            "back_support_spatial": _spatial_support(
                np.asarray([row["back_xyz"] for row in deduplicated], dtype=float)
            )
            if deduplicated
            else _spatial_support(np.empty((0, 3))),
            "deduplicated_correspondences": deduplicated,
        },
        "sim3_estimation": fold_data,
        "mesh_overlap": mesh_overlap,
        "camera_consistency": {
            "source_pose_convention": "COLMAP cam_from_world; centers C=-R^T t",
            "backside_camera_centers_transformed": primary is not None,
            "front_sparse_robust_extent": _robust_diagonal(front_points),
            "back_sparse_robust_extent": _robust_diagonal(back_points),
            "front_scene_frame_transform": front_scene_frame.tolist(),
            "back_scene_frame_transform": back_scene_frame.tolist(),
            "aligned_camera_pose_diagnostics": (
                _camera_alignment_summary(
                    camera_images["front"],
                    camera_images["back"],
                    {
                        "scale": primary["scale"],
                        "rotation": np.asarray(primary["rotation"], dtype=float),
                        "translation": np.asarray(primary["translation"], dtype=float),
                    },
                    front_scene_frame,
                    back_scene_frame,
                    main_extent,
                )
                if primary is not None
                else None
            ),
            "interpretation": "arbitrary-scale internal consistency only; no physical pose ground truth",
        },
        "combined_renders": renders,
        "source_integrity": {
            "candidate_hashes_before": source_snapshot_before,
            "candidate_hashes_after": source_snapshot_after,
            "candidate_hashes_unchanged": source_snapshot_before
            == source_snapshot_after,
            "capture_b_raw_hashes_before": raw_before,
            "capture_b_raw_hashes_after": raw_after,
            "r116_hashes_before": r116_before,
            "r116_hashes_after": r116_after,
            "raw_sqlite_opened": False,
        },
        "result_interpretation": "numerical report only; no automatic acceptance or physical-scale claim",
    }
    path = output_root / "registration-analysis.json"
    path.write_text(
        json.dumps(registration.json_safe(report), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT_ROOT)
    args = parser.parse_args(argv)
    report = run(args.output_dir)
    print(
        json.dumps(
            {
                "output": str(args.output_dir / "registration-analysis.json"),
                "cross_capture_pairs": report["cross_capture_matching"]["pair_count"],
                "verified_pair_groups": report["cross_capture_matching"][
                    "pairs_with_verified_geometry"
                ],
                "candidate_3d3d_correspondences": report["point2d_mapping"][
                    "candidate_2d3d_correspondence_count_before_dedup"
                ],
                "unique_3d3d_correspondences": report["point2d_mapping"][
                    "unique_3d3d_pair_count"
                ],
                "sim3_status": report["sim3_estimation"]["transform_stability"][
                    "status"
                ],
                "render_count": len(report["combined_renders"]),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
