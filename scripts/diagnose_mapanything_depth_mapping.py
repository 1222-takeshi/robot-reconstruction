#!/usr/bin/env python3
"""Diagnose depth-aware per-view GLB mapping for frozen #108 matches."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import mapanything_depth_mapping as depth_mapping
from scripts import register_mapanything_front_back as previous

OUTPUT_PARENT = REPO / "results/mapanything/front-back-depth-mapping-v1"
DEFAULT_OUTPUT = OUTPUT_PARENT / "run-v1"
CANONICAL = (
    REPO / "results/mapanything/front-back-registration-v1/recovery-after-summary-fix"
)
CANONICAL_ANALYSIS = CANONICAL / "registration-analysis.json"
CANONICAL_PRECOMMIT = CANONICAL / "precommit.json"
CANONICAL_CAMERA_REPORT = CANONICAL / "camera-consistency.json"
EXPECTED_CANONICAL_HASHES = {
    "registration-analysis.json": "47b24a36bcf0849a366ea97e2b3f270ac551bcfe52b5eb962095a569fcf78e57",
    "precommit.json": "4953c36807a2843377c0bca6545ce52c954fe75e9ea769516c8b147ae929bcea",
    "camera-consistency.json": "3cc6b4bd2ffd6db3c0b1684156f2ac741125980f82ecfe44899b3dacb18879e8",
}
EXPECTED_GROUPS = depth_mapping.EXPECTED_VERIFIED_GROUP_COUNTS
EXPECTED_REGEN_TOTALS = {
    "pair_count": 256,
    "raw_knn_query_count_total": 185_216,
    "mutual_ratio_match_count_total": 922,
    "fundamental_model_inlier_count_total": 146,
    "verified_f_inlier_count_total": 118,
}
EXPECTED_OLD_MAPPING = {
    "bilateral_matches": 54,
    "deduplicated_3d_pairs": 46,
    "unique_front_point3d_ids": 41,
    "unique_back_point3d_ids": 43,
    "front_ambiguous_within_1px": 41,
    "back_ambiguous_within_1px": 23,
}
EXPECTED_RAW = previous.EXPECTED_RAW
EXPECTED_R116 = previous.EXPECTED_R116
EXPECTED_CANDIDATE_ARTIFACTS = {
    side: dict(expected) for side, expected in previous.EXPECTED.items()
}
SCENE_FROM_WORLD = np.array(
    [[1.0, 0.0, 0.0, 0.0], [0.0, -1.0, 0.0, 0.0], [0.0, 0.0, -1.0, 0.0], [0, 0, 0, 1]],
    dtype=float,
)
F_MATRIX_COMPARISON_TOLERANCE = 1e-6
VISUAL_FACE_SAMPLE_LIMIT = 12_000
VISUAL_POINT_SAMPLE_LIMIT = 15_000


@dataclass
class ViewRuntime:
    side: str
    filename: str
    image_id: int
    camera_id: int
    width: int
    height: int
    params: np.ndarray
    cam_from_world: np.ndarray
    geometry_name: str
    scene_from_world: np.ndarray
    mesh: object
    observations_xy: np.ndarray
    point3d_ids: np.ndarray
    point3d_xyz: np.ndarray


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _json_dump(path: Path, value: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _json_safe(value):
    if isinstance(value, np.ndarray):
        return _json_safe(value.tolist())
    if isinstance(value, np.generic):
        return _json_safe(value.item())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _canonical_report() -> dict:
    for name, expected_hash in EXPECTED_CANONICAL_HASHES.items():
        path = CANONICAL / name
        if _sha256(path) != expected_hash:
            raise ValueError(f"canonical #108 artifact hash mismatch: {name}")
    return json.loads(CANONICAL_ANALYSIS.read_text(encoding="utf-8"))


def _source_candidates() -> dict[str, dict]:
    candidates = {side: previous._candidate_config(side) for side in ("front", "back")}
    _canonical_report()
    precommit = json.loads(CANONICAL_PRECOMMIT.read_text(encoding="utf-8"))
    for side in ("front", "back"):
        actual = candidates[side]["processed_image_hashes"]
        expected = precommit["source_candidates"][side]["processed_match_image_hashes"]
        depth_mapping.candidate_hash_gate(actual, expected)
        expected_artifacts = EXPECTED_CANDIDATE_ARTIFACTS[side]
        artifact_hashes = candidates[side]["artifact_hashes"]
        depth_mapping.candidate_hash_gate(artifact_hashes, expected_artifacts)
    return candidates


def _protected_snapshot(candidates: dict[str, dict]) -> dict[str, str]:
    paths = {}
    for side, candidate in candidates.items():
        for role, path in candidate["source_paths"].items():
            paths[f"{side}:{role}"] = path
    for name in EXPECTED_CANONICAL_HASHES:
        paths[f"#108:{name}"] = CANONICAL / name
    for name in EXPECTED_RAW:
        paths[f"raw_capture_b:{name}"] = previous.RAW_CAPTURE_B / name
    for name in EXPECTED_R116:
        paths[f"r116:{name}"] = previous.R116_SPARSE / name
    actual = {key: _sha256(path) for key, path in paths.items()}
    for side in ("front", "back"):
        expected = candidates[side]["source_paths"]
        for role, path in expected.items():
            if not path.is_file() or path.is_symlink():
                raise ValueError(
                    f"protected candidate source is absent or symlink: {side}:{role}"
                )
    for filename, expected_hash in EXPECTED_RAW.items():
        if actual[f"raw_capture_b:{filename}"] != expected_hash:
            raise ValueError(f"Capture B filesystem hash mismatch: {filename}")
    for filename, expected_hash in EXPECTED_R116.items():
        if actual[f"r116:{filename}"] != expected_hash:
            raise ValueError(f"#73 R116 sparse hash mismatch: {filename}")
    return actual


def _normalized_f_matrix(matrix: list[list[float]]) -> np.ndarray:
    value = np.asarray(matrix, dtype=float)
    if value.shape != (3, 3) or not np.isfinite(value).all():
        raise ValueError("verified pair lacks a finite 3x3 fundamental matrix")
    norm = float(np.linalg.norm(value))
    if norm <= 0:
        raise ValueError("fundamental matrix has zero norm")
    value = value / norm
    index = np.unravel_index(np.argmax(np.abs(value)), value.shape)
    if value[index] < 0:
        value = -value
    return value


def _feature_metadata(keypoint) -> dict:
    return {
        "x": float(keypoint.pt[0]),
        "y": float(keypoint.pt[1]),
        "scale_px": float(keypoint.size),
        "orientation_degrees": float(keypoint.angle),
        "response": float(keypoint.response),
        "octave": int(keypoint.octave),
        "class_id": int(keypoint.class_id),
    }


def _regenerate_exact_evidence(
    candidates: dict[str, dict], output_root: Path
) -> tuple[list[dict], dict[str, object]]:
    import cv2

    if cv2.__version__ != "4.10.0":
        raise RuntimeError(
            f"evidence regeneration requires OpenCV 4.10.0, got {cv2.__version__}"
        )
    feature_images = {
        (side, name): candidate["output_image_dir"] / name
        for side, candidate in candidates.items()
        for name in sorted(candidate["expected_names"])
    }
    features, shapes = previous._extract_features(feature_images)
    front_names = sorted(candidates["front"]["expected_names"])
    back_names = sorted(candidates["back"]["expected_names"])
    pair_records = []
    match_rows = []
    for front_name in front_names:
        for back_name in back_names:
            group = f"{front_name}|{back_name}"
            front_keypoints, front_descriptors = features[("front", front_name)]
            back_keypoints, back_descriptors = features[("back", back_name)]
            record, inlier_matches = previous._verify_pair(
                cv2,
                group,
                front_keypoints,
                front_descriptors,
                shapes[("front", front_name)],
                back_keypoints,
                back_descriptors,
                shapes[("back", back_name)],
            )
            pair_records.append(record)
            if record["status"] != "verified":
                continue
            for ordinal, (front_index, back_index) in enumerate(inlier_matches):
                front_kp = front_keypoints[front_index]
                back_kp = back_keypoints[back_index]
                match_rows.append(
                    {
                        "match_id": f"{group}#{ordinal:03d}",
                        "pair_group": group,
                        "front_filename": front_name,
                        "back_filename": back_name,
                        "front_keypoint_index": int(front_index),
                        "back_keypoint_index": int(back_index),
                        "front_feature": _feature_metadata(front_kp),
                        "back_feature": _feature_metadata(back_kp),
                        "front_xy": [float(x) for x in front_kp.pt],
                        "back_xy": [float(x) for x in back_kp.pt],
                    }
                )

    accepted = {
        row["pair_group"]: int(row["fundamental_model_inlier_count"])
        for row in pair_records
        if row["status"] == "verified"
    }
    totals = {
        "pair_count": len(pair_records),
        "raw_knn_query_count_total": sum(
            int(row["raw_knn_query_count"]) for row in pair_records
        ),
        "mutual_ratio_match_count_total": sum(
            int(row["mutual_ratio_match_count"]) for row in pair_records
        ),
        "fundamental_model_inlier_count_total": sum(
            int(row["fundamental_model_inlier_count"]) for row in pair_records
        ),
        "verified_f_inlier_count_total": sum(accepted.values()),
    }
    old_pairs = {
        row["pair_group"]: row
        for row in _canonical_report()["cross_capture_matching"]["pair_records"]
        if row["status"] == "verified"
    }
    matrix_errors = {}
    failures = []
    if set(accepted) != set(old_pairs):
        failures.append("regenerated qualifying pair groups differ from #108")
    for group in sorted(set(accepted) & set(old_pairs)):
        if accepted[group] != int(old_pairs[group]["fundamental_model_inlier_count"]):
            failures.append(f"regenerated per-pair inlier count differs: {group}")
            continue
        current_f = _normalized_f_matrix(
            next(
                row["fundamental_matrix"]
                for row in pair_records
                if row["pair_group"] == group
            )
        )
        previous_f = _normalized_f_matrix(old_pairs[group]["fundamental_matrix"])
        error = float(np.linalg.norm(current_f - previous_f))
        matrix_errors[group] = error
        if error > F_MATRIX_COMPARISON_TOLERANCE:
            failures.append(
                f"regenerated F matrix differs from #108 for {group}: {error}"
            )
    try:
        depth_mapping.verify_regenerated_match_gate(totals, accepted)
    except ValueError as error:
        failures.append(str(error))
    if len(match_rows) != 118:
        failures.append(
            f"expected 118 regenerated verified matches, got {len(match_rows)}"
        )

    evidence = {
        "purpose": "deterministic evidence regeneration because #108 did not retain raw 118 feature coordinates/inlier identities",
        "opencv_version": cv2.__version__,
        "opencv_threads": 1,
        "matching_protocol_source": "scripts/register_mapanything_front_back.py from merged #109 base",
        "image_width_height": [294, 518],
        "image_array_shape": [518, 294],
        "all_256_pairs_processed_once": True,
        "counts_gate": totals,
        "verified_groups": accepted,
        "canonical_F_matrix_normalized_frobenius_difference": matrix_errors,
        "F_matrix_comparison_tolerance": F_MATRIX_COMPARISON_TOLERANCE,
        "raw_118_feature_coordinates_preserved": False,
        "feature_coordinates_regenerated_under_exact_recorded_protocol": True,
        "matches": match_rows,
        "pair_records": pair_records,
        "gate_failures": failures,
        "status": (
            "gate_failed_no_depth_analysis_performed"
            if failures
            else "passed_exact_recorded_count_and_F_matrix_gate"
        ),
    }
    _json_dump(output_root / "matching-evidence-regenerated.json", _json_safe(evidence))
    if failures:
        raise RuntimeError(
            "regenerated match evidence gate failed; preserved the regenerated sidecar and did not ray-map"
        )
    return match_rows, evidence


def _load_sparse_images(candidate: dict, pycolmap) -> dict[str, object]:
    reconstruction = pycolmap.Reconstruction(str(candidate["model_dir"] / "sparse"))
    by_name = {image.name: image for image in reconstruction.images.values()}
    if len(by_name) != 16 or set(by_name) != set(candidate["expected_names"]):
        raise ValueError(
            f"{candidate['side']} sparse image membership differs from manifest"
        )
    return reconstruction, by_name


def _old_mappings(
    match_rows: list[dict], candidates: dict[str, dict], output_root: Path
) -> tuple[dict[str, dict], dict]:
    import pycolmap

    old_views = {}
    reconstructions = {}
    for side, candidate in candidates.items():
        reconstruction, images = _load_sparse_images(candidate, pycolmap)
        reconstructions[side] = reconstruction
        image_data = {}
        for filename, image in images.items():
            points_xy, point_ids, point_xyz = [], [], []
            for observation in image.points2D:
                if not observation.has_point3D():
                    continue
                point_id = int(observation.point3D_id)
                points_xy.append(np.asarray(observation.xy, dtype=float))
                point_ids.append(point_id)
                point_xyz.append(
                    np.asarray(reconstruction.points3D[point_id].xyz, dtype=float)
                )
            image_data[filename] = (
                np.asarray(points_xy, dtype=float),
                np.asarray(point_ids, dtype=np.int64),
                np.asarray(point_xyz, dtype=float),
            )
        old_views[side] = image_data

    old_by_match = {}
    bilateral_rows = []
    for row in match_rows:
        front_xy = np.asarray(row["front_xy"], dtype=float)[None, :]
        back_xy = np.asarray(row["back_xy"], dtype=float)[None, :]
        per_side = {}
        for side, filename, point_xy in (
            ("front", row["front_filename"], front_xy),
            ("back", row["back_filename"], back_xy),
        ):
            obs_xy, ids, xyz = old_views[side][filename]
            mapped = previous.registration.nearest_point2d_mappings(
                point_xy, obs_xy, ids, xyz, max_distance_px=previous.MAPPING_MAX_PX
            )[0]
            if mapped["mapped"]:
                same_point = np.flatnonzero(ids == int(mapped["point3d_id"]))
                nearest_index = min(
                    same_point,
                    key=lambda index: (
                        float(np.linalg.norm(obs_xy[index] - point_xy[0])),
                        int(index),
                    ),
                )
                mapped["synthetic_point2d_xy"] = obs_xy[nearest_index].tolist()
            per_side[side] = mapped
        old_by_match[row["match_id"]] = per_side
        if per_side["front"]["mapped"] and per_side["back"]["mapped"]:
            bilateral_rows.append(
                (
                    row,
                    per_side["front"],
                    per_side["back"],
                )
            )

    unique_pairs = {
        (int(front["point3d_id"]), int(back["point3d_id"]))
        for _, front, back in bilateral_rows
    }
    actual = {
        "bilateral_matches": len(bilateral_rows),
        "deduplicated_3d_pairs": len(unique_pairs),
        "unique_front_point3d_ids": len({pair[0] for pair in unique_pairs}),
        "unique_back_point3d_ids": len({pair[1] for pair in unique_pairs}),
        "front_ambiguous_within_1px": sum(
            int(front["distinct_candidates_within_cap"]) > 1
            for _, front, _ in bilateral_rows
        ),
        "back_ambiguous_within_1px": sum(
            int(back["distinct_candidates_within_cap"]) > 1
            for _, _, back in bilateral_rows
        ),
    }
    if actual != EXPECTED_OLD_MAPPING:
        _json_dump(
            output_root / "old-mapping-regeneration.json",
            {
                "status": "gate_failed_no_depth_analysis_performed",
                "expected": EXPECTED_OLD_MAPPING,
                "actual": actual,
                "old_mappings": old_by_match,
            },
        )
        raise RuntimeError(
            "old #108 synthetic mapping counts did not regenerate exactly"
        )
    _json_dump(
        output_root / "old-mapping-regeneration.json",
        {
            "status": "passed",
            "source": "exact #108 nearest synthetic Point2D rule re-applied to the regenerated frozen 118 matches",
            "counts": actual,
            "mapping_by_match_id": old_by_match,
        },
    )
    return old_by_match, actual


def _load_view_runtimes(candidates: dict[str, dict], pycolmap) -> tuple[dict, dict]:
    import trimesh

    runtimes = {"front": {}, "back": {}}
    semantics = {"front": {}, "back": {}}
    for side, candidate in candidates.items():
        model_dir = candidate["model_dir"]
        reconstruction, sparse_images = _load_sparse_images(candidate, pycolmap)
        scene = trimesh.load(model_dir / "dense_mesh.glb", force="scene", process=False)
        names = sorted(candidate["expected_names"])
        geometry_names = set(scene.geometry)
        if geometry_names != {f"geometry_{i}" for i in range(16)}:
            raise ValueError(
                f"{side} GLB geometry membership/order differs from exporter"
            )
        if set(scene.graph.nodes_geometry) != geometry_names:
            raise ValueError(f"{side} GLB node-to-geometry mapping is incomplete")
        transformed_chunks = []
        view_records = {}
        for filename in names:
            geometry_name = depth_mapping.resolve_view_mesh_name(
                filename, names, geometry_names
            )
            scene_from_world, node_geometry_name = scene.graph[geometry_name]
            scene_from_world = depth_mapping.validate_rigid_transform(scene_from_world)
            if node_geometry_name != geometry_name:
                raise ValueError(f"{side} GLB node has unexpected mesh identity")
            if not np.allclose(scene_from_world, SCENE_FROM_WORLD, atol=1e-6):
                raise ValueError(
                    f"{side}/{geometry_name} GLB node transform differs from exporter contract"
                )
            image = sparse_images[filename]
            if not image.registered:
                raise ValueError(
                    f"{side} candidate image is not registered: {filename}"
                )
            camera = reconstruction.cameras[image.camera_id]
            model_name = getattr(camera.model, "name", str(camera.model).split(".")[-1])
            params = np.asarray(camera.params, dtype=float)
            if (
                model_name != "PINHOLE"
                or params.shape != (4,)
                or not np.isfinite(params).all()
            ):
                raise ValueError(f"{side}/{filename} camera is not finite PINHOLE")
            width, height = int(camera.width), int(camera.height)
            image_path = candidate["output_image_dir"] / filename
            from PIL import Image

            with Image.open(image_path) as image_file:
                width_image, height_image = image_file.size
            depth_mapping.validate_image_convention(
                width, height, (height_image, width_image)
            )
            if (width, height) != (294, 518):
                raise ValueError(f"{side}/{filename} camera raster is not 294x518")
            cam_from_world = np.asarray(image.cam_from_world.matrix(), dtype=float)
            if cam_from_world.shape != (3, 4) or not np.isfinite(cam_from_world).all():
                raise ValueError(
                    f"{side}/{filename} has an invalid cam_from_world pose"
                )
            mesh = scene.geometry[geometry_name]
            vertices = np.asarray(mesh.vertices, dtype=float)
            faces = np.asarray(mesh.faces, dtype=np.int32)
            if (
                vertices.ndim != 2
                or vertices.shape[1] != 3
                or not len(vertices)
                or not np.isfinite(vertices).all()
                or faces.ndim != 2
                or faces.shape[1] != 3
                or not len(faces)
                or faces.min() < 0
                or faces.max() >= len(vertices)
            ):
                raise ValueError(f"{side}/{geometry_name} has invalid mesh arrays")
            vertices_scene = depth_mapping.transform_points(vertices, scene_from_world)
            transformed_chunks.append(vertices_scene)
            view_records[filename] = ViewRuntime(
                side=side,
                filename=filename,
                image_id=int(image.image_id),
                camera_id=int(image.camera_id),
                width=width,
                height=height,
                params=params,
                cam_from_world=cam_from_world,
                geometry_name=geometry_name,
                scene_from_world=scene_from_world,
                mesh=mesh,
                observations_xy=np.empty((0, 2), dtype=float),
                point3d_ids=np.empty(0, dtype=np.int64),
                point3d_xyz=np.empty((0, 3), dtype=float),
            )
            semantics[side][filename] = {
                "image_id": int(image.image_id),
                "camera_id": int(image.camera_id),
                "camera_model": model_name,
                "width": width,
                "height": height,
                "image_array_shape": [height_image, width_image],
                "intrinsics_fx_fy_cx_cy": params.tolist(),
                "geometry_name": geometry_name,
                "glb_scene_node_transform": scene_from_world.tolist(),
                "mesh_vertex_count": len(vertices),
                "mesh_triangle_count": len(faces),
                "mesh_coordinates": "GLB node-local pointmap-world vertices; transformed once into GLB scene for ray casting",
            }
        all_scene_vertices = np.concatenate(transformed_chunks, axis=0)
        low, high = np.percentile(all_scene_vertices, [1, 99], axis=0)
        robust_extent = float(np.linalg.norm(high - low))
        max_abs = float(np.max(np.abs(all_scene_vertices)))
        if robust_extent <= 0 or not math.isfinite(robust_extent):
            raise ValueError(f"{side} candidate GLB has degenerate robust extent")
        semantics[side]["candidate_geometry"] = {
            "robust_1_99_bbox_min_glb_scene": low.tolist(),
            "robust_1_99_bbox_max_glb_scene": high.tolist(),
            "robust_1_99_diagonal_candidate_units": robust_extent,
            "max_abs_glb_scene_coordinate": max_abs,
            "depth_layer_grouping_tolerance_candidate_units": depth_mapping.depth_layer_tolerance(
                robust_extent, max_abs
            ),
        }
        runtimes[side] = view_records
    return runtimes, semantics


def _connected_components_and_raycast_scene(view: ViewRuntime):
    import open3d as o3d

    scene_from_world = view.scene_from_world
    vertices_scene = depth_mapping.transform_points(
        np.asarray(view.mesh.vertices, dtype=float), scene_from_world
    )
    faces = np.asarray(view.mesh.faces, dtype=np.int32)
    legacy = o3d.geometry.TriangleMesh(
        o3d.utility.Vector3dVector(vertices_scene),
        o3d.utility.Vector3iVector(faces),
    )
    legacy.compute_triangle_normals()
    component_tensor, component_sizes, _component_areas = (
        legacy.cluster_connected_triangles()
    )
    component_ids = np.asarray(component_tensor, dtype=np.int32)
    normals_scene = np.asarray(legacy.triangle_normals, dtype=float)
    ray_scene = o3d.t.geometry.RaycastingScene()
    ray_scene.add_triangles(o3d.t.geometry.TriangleMesh.from_legacy(legacy))
    return (
        ray_scene,
        vertices_scene,
        faces,
        normals_scene,
        component_ids,
        len(component_sizes),
    )


def _ray_bundle(
    pixels: list[np.ndarray], view: ViewRuntime
) -> tuple[np.ndarray, list[bool], np.ndarray]:
    world_from_camera = np.eye(4, dtype=float)
    world_from_camera[:3, :4] = np.linalg.inv(
        np.vstack([view.cam_from_world, [0.0, 0.0, 0.0, 1.0]])
    )[:3, :4]
    scene_from_camera = view.scene_from_world @ world_from_camera
    origins = scene_from_camera[:3, 3]
    directions = []
    valid = []
    camera_directions = []
    for pixel in pixels:
        in_bounds = depth_mapping.point_in_bounds(pixel, view.width, view.height)
        valid.append(in_bounds)
        if in_bounds:
            direction_camera = depth_mapping.pinhole_ray_camera(
                pixel, view.params, view.width, view.height
            )
        else:
            direction_camera = np.array([0.0, 0.0, 1.0])
        direction_scene = scene_from_camera[:3, :3] @ direction_camera
        direction_scene /= np.linalg.norm(direction_scene)
        directions.append(direction_scene)
        camera_directions.append(direction_camera)
    rays = np.column_stack(
        [
            np.repeat(origins[None, :], len(directions), axis=0),
            np.asarray(directions, dtype=float),
        ]
    )
    return rays.astype(np.float32), valid, np.asarray(camera_directions)


def _hit_dict(
    *,
    ray: np.ndarray,
    t_hit: float,
    triangle_id: int,
    primitive_uv: np.ndarray,
    view: ViewRuntime,
    vertices_scene: np.ndarray,
    faces: np.ndarray,
    normals_scene: np.ndarray,
    component_ids: np.ndarray,
) -> dict | None:
    if not math.isfinite(t_hit) or t_hit <= 0:
        return None
    scene_point = ray[:3].astype(float) + float(t_hit) * ray[3:].astype(float)
    world_from_scene = np.linalg.inv(view.scene_from_world)
    point_world = depth_mapping.transform_points(
        scene_point[None, :], world_from_scene
    )[0]
    camera_point = view.cam_from_world[:, :3] @ point_world + view.cam_from_world[:, 3]
    camera_depth = float(camera_point[2])
    if not math.isfinite(camera_depth) or camera_depth <= 0:
        return None
    uv = np.asarray(primitive_uv, dtype=float)
    barycentric = np.array([1.0 - uv.sum(), uv[0], uv[1]])
    if np.min(barycentric) < -1e-4 or np.max(barycentric) > 1.0 + 1e-4:
        raise ValueError("Open3D returned an invalid triangle barycentric coordinate")
    triangle = faces[triangle_id]
    barycentric_point = depth_mapping.barycentric_interpolate(
        vertices_scene[triangle], barycentric
    )
    if not np.allclose(scene_point, barycentric_point, atol=2e-4, rtol=2e-5):
        raise ValueError("Open3D ray hit and barycentric point do not agree")
    normal_scene = normals_scene[triangle_id]
    norm = float(np.linalg.norm(normal_scene))
    if norm <= 0 or not math.isfinite(norm):
        normal_world = None
        facing = None
    else:
        normal_scene = normal_scene / norm
        world_from_scene_rotation = np.linalg.inv(view.scene_from_world)[:3, :3]
        normal_world = world_from_scene_rotation @ normal_scene
        normal_world /= np.linalg.norm(normal_world)
        toward_camera = -ray[3:].astype(float)
        facing = float(np.dot(normal_scene, toward_camera))
    return {
        "camera_depth": camera_depth,
        "ray_distance": float(t_hit),
        "triangle_id": int(triangle_id),
        "barycentric": barycentric.tolist(),
        "point_candidate_world": point_world.tolist(),
        "point_glb_scene": scene_point.tolist(),
        "normal_candidate_world": normal_world.tolist()
        if normal_world is not None
        else None,
        "normal_dot_toward_camera": facing,
        "front_facing": (facing > 0) if facing is not None else None,
        "component_id": int(component_ids[triangle_id]),
    }


def _query_all_layers(
    ray_scene,
    rays: np.ndarray,
    valid: list[bool],
    view: ViewRuntime,
    vertices_scene: np.ndarray,
    faces: np.ndarray,
    normals_scene: np.ndarray,
    component_ids: np.ndarray,
    grouping_tolerance: float,
) -> list[dict]:
    import open3d as o3d

    ray_tensor = o3d.core.Tensor(rays, dtype=o3d.core.Dtype.Float32)
    intersections = ray_scene.list_intersections(ray_tensor, nthreads=1)
    splits = np.asarray(intersections["ray_splits"].numpy(), dtype=np.int64)
    t_hits = np.asarray(intersections["t_hit"].numpy(), dtype=float)
    primitive_ids = np.asarray(intersections["primitive_ids"].numpy(), dtype=np.int64)
    primitive_uvs = np.asarray(intersections["primitive_uvs"].numpy(), dtype=float)
    output = []
    for ray_id, begin in enumerate(splits[:-1]):
        end = splits[ray_id + 1]
        if not valid[ray_id]:
            output.append({"in_bounds": False, "layers": []})
            continue
        raw_hits = []
        for index in range(int(begin), int(end)):
            hit = _hit_dict(
                ray=rays[ray_id],
                t_hit=float(t_hits[index]),
                triangle_id=int(primitive_ids[index]),
                primitive_uv=primitive_uvs[index],
                view=view,
                vertices_scene=vertices_scene,
                faces=faces,
                normals_scene=normals_scene,
                component_ids=component_ids,
            )
            if hit is not None:
                raw_hits.append(hit)
        layers = depth_mapping.group_depth_layers(
            raw_hits, tolerance=grouping_tolerance
        )
        output.append({"in_bounds": True, "layers": layers})
    return output


def _map_feature(
    match_row: dict,
    side: str,
    view: ViewRuntime,
    ray_scene,
    vertices_scene: np.ndarray,
    faces: np.ndarray,
    normals_scene: np.ndarray,
    component_ids: np.ndarray,
    grouping_tolerance: float,
    robust_extent: float,
) -> dict:
    pixel = np.asarray(match_row[f"{side}_xy"], dtype=float)
    pixels = depth_mapping.probe_pixels(pixel)
    rays, valid, _camera_directions = _ray_bundle(pixels, view)
    samples = _query_all_layers(
        ray_scene,
        rays,
        valid,
        view,
        vertices_scene,
        faces,
        normals_scene,
        component_ids,
        grouping_tolerance,
    )
    for offset, sample in zip(depth_mapping.SUBPIXEL_OFFSETS, samples, strict=True):
        sample["pixel_xy"] = [float(pixel[0] + offset[0]), float(pixel[1] + offset[1])]
        sample["offset_xy"] = list(offset)
    local = depth_mapping.summarize_local_stability(
        samples, robust_extent=robust_extent
    )
    layers = samples[0]["layers"]
    first_layer = depth_mapping.first_visible_layer(layers)
    first = first_layer["representative"] if first_layer else None
    second = layers[1]["representative"] if len(layers) > 1 else None
    return {
        "match_id": match_row["match_id"],
        "pair_group": match_row["pair_group"],
        "capture_side": side,
        "image_filename": view.filename,
        "feature_pixel_xy": pixel.tolist(),
        "feature_scale_px": float(match_row[f"{side}_feature"]["scale_px"]),
        "per_view_geometry": view.geometry_name,
        "mapping_method": "camera ray / Open3D all-intersections on this image's own per-view GLB mesh; first positive camera-depth layer selected",
        "image_size_width_height": [view.width, view.height],
        "camera_model": "PINHOLE",
        "intrinsics_fx_fy_cx_cy": view.params.tolist(),
        "cam_from_world": view.cam_from_world.tolist(),
        "glb_scene_from_candidate_world": view.scene_from_world.tolist(),
        "mapping_success": first is not None,
        "mapped_point_candidate_world": first["point_candidate_world"]
        if first
        else None,
        "camera_frame_depth_z": first["camera_depth"] if first else None,
        "ray_distance": first["ray_distance"] if first else None,
        "triangle_id": first["triangle_id"] if first else None,
        "barycentric_coordinates": first["barycentric"] if first else None,
        "surface_normal_candidate_world": first["normal_candidate_world"]
        if first
        else None,
        "normal_dot_toward_camera": first["normal_dot_toward_camera"]
        if first
        else None,
        "front_facing": first["front_facing"] if first else None,
        "center_depth_layer_count": len(layers),
        "center_triangle_multiplicities": [
            layer["triangle_multiplicity"] for layer in layers
        ],
        "center_depth_layers": layers,
        "first_visible_depth": layers[0]["camera_depth"] if layers else None,
        "second_visible_depth": layers[1]["camera_depth"] if second else None,
        "first_second_depth_separation": (
            float(layers[1]["camera_depth"] - layers[0]["camera_depth"])
            if len(layers) > 1
            else None
        ),
        "first_second_depth_separation_normalized_by_candidate_extent": (
            float(
                (layers[1]["camera_depth"] - layers[0]["camera_depth"]) / robust_extent
            )
            if len(layers) > 1
            else None
        ),
        "local_pixel_stability": local,
        "subpixel_ray_samples": samples,
    }


def _camera_depth_image(ray_scene, view: ViewRuntime, output_path: Path) -> None:
    import open3d as o3d
    from PIL import Image

    y, x = np.mgrid[0 : view.height, 0 : view.width]
    camera_directions = np.stack(
        [
            (x - view.params[2]) / view.params[0],
            (y - view.params[3]) / view.params[1],
            np.ones_like(x, dtype=float),
        ],
        axis=-1,
    ).reshape(-1, 3)
    camera_directions /= np.linalg.norm(camera_directions, axis=1, keepdims=True)
    scene_from_camera = view.scene_from_world @ np.linalg.inv(
        np.vstack([view.cam_from_world, [0.0, 0.0, 0.0, 1.0]])
    )
    directions_scene = camera_directions @ scene_from_camera[:3, :3].T
    origins = np.repeat(
        scene_from_camera[:3, 3][None, :], len(directions_scene), axis=0
    )
    rays = np.column_stack([origins, directions_scene]).astype(np.float32)
    depth = np.full(len(rays), np.nan, dtype=float)
    for start in range(0, len(rays), 32_768):
        end = min(start + 32_768, len(rays))
        ray_tensor = o3d.core.Tensor(rays[start:end], dtype=o3d.core.Dtype.Float32)
        t_hit = np.asarray(
            ray_scene.cast_rays(ray_tensor)["t_hit"].numpy(), dtype=float
        )
        valid = np.isfinite(t_hit) & (t_hit > 0)
        block_depth = t_hit * camera_directions[start:end, 2]
        depth[start:end][valid] = block_depth[valid]
    depth_image = depth.reshape(view.height, view.width)
    valid = np.isfinite(depth_image)
    pixels = np.zeros((view.height, view.width), dtype=np.uint8)
    if np.any(valid):
        low, high = np.percentile(depth_image[valid], [2, 98])
        if high <= low:
            high = low + np.finfo(float).eps
        scaled = np.clip((high - depth_image[valid]) / (high - low), 0, 1)
        pixels[valid] = np.round(255 * scaled).astype(np.uint8)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(pixels, mode="L").save(output_path, format="PNG", optimize=False)


STATUS_COLORS = {
    "stable_front_visible": (40, 205, 60),
    "multi_depth": (255, 170, 20),
    "unstable_neighborhood": (235, 55, 55),
    "no_hit": (150, 150, 150),
}


def _save_feature_overlay(
    image_path: Path, view_records: list[dict], output_path: Path
) -> None:
    from PIL import Image, ImageDraw

    image = Image.open(image_path).convert("RGB")
    draw = ImageDraw.Draw(image)
    for record in sorted(view_records, key=lambda item: item["match_id"]):
        x, y = record["feature_pixel_xy"]
        color = STATUS_COLORS[record["local_pixel_stability"]["status"]]
        radius = 3
        draw.ellipse(
            (x - radius, y - radius, x + radius, y + radius),
            fill=color,
            outline=(0, 0, 0),
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    image.save(output_path, format="PNG", optimize=False)


def _save_geometry_overlay(
    view: ViewRuntime, view_records: list[dict], output_path: Path
) -> None:
    from PIL import Image, ImageDraw

    mesh = view.mesh
    local_vertices = np.asarray(mesh.vertices, dtype=float)
    # Source semantics: node-local vertices are prediction-world vertices.
    # Move them into GLB scene once and back into candidate world for this view.
    vertices_scene = depth_mapping.transform_points(
        local_vertices, view.scene_from_world
    )
    vertices_world = depth_mapping.transform_points(
        vertices_scene, np.linalg.inv(view.scene_from_world)
    )
    if len(vertices_world) > VISUAL_POINT_SAMPLE_LIMIT:
        indices = np.linspace(
            0, len(vertices_world) - 1, VISUAL_POINT_SAMPLE_LIMIT, dtype=int
        )
    else:
        indices = np.arange(len(vertices_world))
    sampled_vertices = vertices_world[indices]
    colors = np.asarray(mesh.visual.vertex_colors)
    if colors.ndim == 2 and len(colors) == len(vertices_world) and colors.shape[1] >= 3:
        sampled_colors = [tuple(int(x) for x in row[:3]) for row in colors[indices]]
    else:
        sampled_colors = [(150, 150, 150)] * len(indices)
    hit_points, hit_colors = [], []
    for record in view_records:
        point = record.get("mapped_point_candidate_world")
        if point is not None:
            hit_points.append(point)
            hit_colors.append(STATUS_COLORS[record["local_pixel_stability"]["status"]])

    width, panel_height, margin = 420, 420, 18
    canvas = Image.new("RGB", (width * 3, panel_height + 42), (250, 250, 250))
    draw = ImageDraw.Draw(canvas)
    axes = ((0, 1, "X / Y"), (0, 2, "X / Z"), (1, 2, "Y / Z"))
    combined = vertices_world
    for points in [np.asarray(hit_points)] if hit_points else []:
        combined = np.concatenate([combined, points], axis=0)
    low, high = np.percentile(combined, [1, 99], axis=0)
    spans = np.maximum(high - low, np.finfo(float).eps)
    for panel, (axis_x, axis_y, label) in enumerate(axes):
        draw.text(
            (panel * width + 8, 6),
            f"{view.side} {view.filename}  {label}",
            fill=(0, 0, 0),
        )

        def pixel(point, axis_x=axis_x, axis_y=axis_y, panel=panel):
            x = margin + (float(point[axis_x] - low[axis_x]) / spans[axis_x]) * (
                width - 2 * margin
            )
            y = margin + (1.0 - float(point[axis_y] - low[axis_y]) / spans[axis_y]) * (
                panel_height - 2 * margin
            )
            return panel * width + round(x), 24 + round(y)

        for point, color in zip(sampled_vertices, sampled_colors, strict=True):
            x, y = pixel(point)
            draw.point((x, y), fill=color)
        for point, color in zip(hit_points, hit_colors, strict=True):
            x, y = pixel(point)
            draw.ellipse(
                (x - 4, y - 4, x + 4, y + 4), fill=color, outline=(0, 0, 0), width=1
            )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(output_path, format="PNG", optimize=False)


def _map_candidate_side(
    side: str,
    match_rows: list[dict],
    candidates: dict[str, dict],
    views: dict[str, dict[str, ViewRuntime]],
    semantics: dict,
    output_root: Path,
) -> dict[str, dict]:
    import gc

    import open3d as o3d

    if o3d.__version__ != "0.19.0":
        raise RuntimeError(
            f"depth raycast environment expects Open3D 0.19.0, got {o3d.__version__}"
        )
    grouped = defaultdict(list)
    for row in match_rows:
        grouped[row[f"{side}_filename"]].append(row)
    mapped = {}
    geometry_summary = semantics[side]["candidate_geometry"]
    robust_extent = float(geometry_summary["robust_1_99_diagonal_candidate_units"])
    tolerance = float(
        geometry_summary["depth_layer_grouping_tolerance_candidate_units"]
    )
    for filename in sorted(grouped):
        view = views[side][filename]
        (
            ray_scene,
            vertices_scene,
            faces,
            normals_scene,
            component_ids,
            component_count,
        ) = _connected_components_and_raycast_scene(view)
        view_records = []
        for row in sorted(grouped[filename], key=lambda item: item["match_id"]):
            record = _map_feature(
                row,
                side,
                view,
                ray_scene,
                vertices_scene,
                faces,
                normals_scene,
                component_ids,
                tolerance,
                robust_extent,
            )
            record["per_view_connected_triangle_component_count"] = component_count
            mapped[row["match_id"]] = record
            view_records.append(record)

        _save_feature_overlay(
            candidates[side]["output_image_dir"] / filename,
            view_records,
            output_root / "renders/feature-overlays" / f"{side}__{filename}.png",
        )
        _camera_depth_image(
            ray_scene,
            view,
            output_root / "renders/depth-maps" / f"{side}__{filename}.png",
        )
        _save_geometry_overlay(
            view,
            view_records,
            output_root / "renders/mapped-3d-overlays" / f"{side}__{filename}.png",
        )
        del ray_scene, vertices_scene, faces, normals_scene, component_ids
        gc.collect()
    return mapped


def _distribution(values: list[float]) -> dict:
    data = np.asarray(values, dtype=float)
    data = data[np.isfinite(data)]
    if not len(data):
        return {
            "count": 0,
            "median": None,
            "p10": None,
            "p90": None,
            "p95": None,
            "max": None,
        }
    return {
        "count": len(data),
        "median": float(np.median(data)),
        "p10": float(np.percentile(data, 10)),
        "p90": float(np.percentile(data, 90)),
        "p95": float(np.percentile(data, 95)),
        "max": float(np.max(data)),
    }


def _candidate_location_key(point: list[float]) -> tuple[float, float, float]:
    # This only collapses exact repeated serialized ray hits; it is not a
    # cross-view physical-surface identity tolerance.
    return tuple(round(float(value), 8) for value in point)


def _join_and_summarize(
    match_rows: list[dict],
    old_by_match: dict[str, dict],
    new_by_side: dict[str, dict[str, dict]],
    semantics: dict,
    output_root: Path,
) -> dict:
    side_status = {side: Counter() for side in ("front", "back")}
    pair_status = Counter()
    old_ambiguity = {side: 0 for side in ("front", "back")}
    new_hits = {side: 0 for side in ("front", "back")}
    new_stable = {side: 0 for side in ("front", "back")}
    layer_counts = {side: Counter() for side in ("front", "back")}
    depth_separations = {side: [] for side in ("front", "back")}
    local_spreads = {side: [] for side in ("front", "back")}
    multiplicities = {side: [] for side in ("front", "back")}
    point_deviations = {side: [] for side in ("front", "back")}
    per_match = []
    bilateral_rows = []
    for row in match_rows:
        match_id = row["match_id"]
        joined = {**row, "old": {}, "depth_aware": {}}
        old_pair_success = True
        new_pair_success = True
        both_methods = True
        for side in ("front", "back"):
            old = old_by_match[match_id][side]
            new = new_by_side[side][match_id]
            old_xyz = old.get("xyz") if old.get("mapped") else None
            new_xyz = (
                new.get("mapped_point_candidate_world")
                if new.get("mapping_success")
                else None
            )
            side_status[side][
                depth_mapping.mapping_method_status(
                    np.asarray(old_xyz) if old_xyz is not None else None,
                    np.asarray(new_xyz) if new_xyz is not None else None,
                )
            ] += 1
            if old.get("mapped") and int(old["distinct_candidates_within_cap"]) > 1:
                old_ambiguity[side] += 1
            if new.get("mapping_success"):
                new_hits[side] += 1
            if new["local_pixel_stability"]["status"] == "stable_front_visible":
                new_stable[side] += 1
            layer_counts[side][str(new["center_depth_layer_count"])] += 1
            for layer in new["center_depth_layers"]:
                multiplicities[side].append(float(layer["triangle_multiplicity"]))
            separation = new.get(
                "first_second_depth_separation_normalized_by_candidate_extent"
            )
            if separation is not None:
                depth_separations[side].append(float(separation))
            spread = new["local_pixel_stability"][
                "first_surface_depth_spread_normalized_by_candidate_extent"
            ]
            if spread is not None:
                local_spreads[side].append(float(spread))
            old_pair_success &= bool(old.get("mapped"))
            new_pair_success &= bool(new.get("mapping_success"))
            both_methods &= bool(old.get("mapped") and new.get("mapping_success"))
            view_extent = float(
                semantics[side]["candidate_geometry"][
                    "robust_1_99_diagonal_candidate_units"
                ]
            )
            comparison = depth_mapping.compare_mapping_locations(
                np.asarray(old_xyz) if old_xyz is not None else None,
                np.asarray(new_xyz) if new_xyz is not None else None,
                robust_extent=view_extent,
            )
            if (
                comparison["old_new_distance_normalized_by_candidate_extent"]
                is not None
            ):
                point_deviations[side].append(
                    comparison["old_new_distance_normalized_by_candidate_extent"]
                )
            joined["old"][side] = {
                "mapped": bool(old.get("mapped")),
                "point3d_id": old.get("point3d_id"),
                "xyz": old.get("xyz"),
                "synthetic_point2d_xy": old.get("synthetic_point2d_xy"),
                "nearest_distance_px": old.get("nearest_distance_px"),
                "distinct_candidates_within_1px": old.get(
                    "distinct_candidates_within_cap"
                ),
                "second_distinct_point_distance_px": old.get(
                    "second_distinct_point_distance_px"
                ),
            }
            joined["depth_aware"][side] = new
            joined.setdefault("old_new_location_comparison", {})[side] = comparison
        if old_pair_success and new_pair_success:
            pair_status["both_methods_bilateral"] += 1
        elif old_pair_success:
            pair_status["old_bilateral_only"] += 1
        elif new_pair_success:
            pair_status["depth_aware_bilateral_only"] += 1
        else:
            pair_status["neither_complete_bilateral"] += 1
        if both_methods:
            pair_status["old_and_new_both_sides_available"] += 1
        if new_pair_success:
            bilateral_rows.append(joined)
        per_match.append(joined)

    per_side = {}
    for side in ("front", "back"):
        all_points = [
            row["depth_aware"][side]["mapped_point_candidate_world"]
            for row in bilateral_rows
        ]
        exact_unique = {
            _candidate_location_key(point): point
            for point in all_points
            if point is not None
        }
        per_side[side] = {
            "observation_mapping_availability": dict(sorted(side_status[side].items())),
            "old_synthetic_point2d_ambiguous_observation_count_within_1px": old_ambiguity[
                side
            ],
            "depth_aware_center_hit_count": new_hits[side],
            "depth_aware_stable_local_surface_count": new_stable[side],
            "center_depth_layer_count_distribution": dict(
                sorted(layer_counts[side].items(), key=lambda item: int(item[0]))
            ),
            "first_second_depth_separation_normalized_by_candidate_extent": _distribution(
                depth_separations[side]
            ),
            "local_subpixel_depth_spread_normalized_by_candidate_extent": _distribution(
                local_spreads[side]
            ),
            "triangle_multiplicity_per_depth_layer": _distribution(
                multiplicities[side]
            ),
            "old_new_location_difference_normalized_by_candidate_extent": _distribution(
                point_deviations[side]
            ),
            "unique_exact_repeated_candidate_world_locations_among_bilateral_matches": len(
                exact_unique
            ),
            "unique_location_semantics": "exact repeated serialized coordinates rounded to 1e-8 candidate units; no cross-view surface identity is inferred",
            "spatial_support_of_bilateral_mapping_observations": depth_mapping.spatial_summary(
                np.asarray(all_points, dtype=float).reshape(-1, 3)
            ),
            "spatial_support_of_exact_unique_locations": depth_mapping.spatial_summary(
                np.asarray(list(exact_unique.values()), dtype=float).reshape(-1, 3)
            ),
            "contributing_views": sorted(
                {
                    row[f"{side}_filename"]
                    for row in match_rows
                    if new_by_side[side][row["match_id"]]["mapping_success"]
                }
            ),
        }
    groups = Counter(row["pair_group"] for row in bilateral_rows)
    summary = {
        "primary_match_count": len(match_rows),
        "depth_aware_front_center_hits": new_hits["front"],
        "depth_aware_back_center_hits": new_hits["back"],
        "bilateral_depth_aware_matches": len(bilateral_rows),
        "bilateral_matches_with_stable_local_surface_on_both_sides": sum(
            row["depth_aware"]["front"]["local_pixel_stability"]["status"]
            == "stable_front_visible"
            and row["depth_aware"]["back"]["local_pixel_stability"]["status"]
            == "stable_front_visible"
            for row in bilateral_rows
        ),
        "bilateral_mapping_image_pair_group_count": len(groups),
        "bilateral_mapping_matches_by_image_pair_group": dict(sorted(groups.items())),
        "pair_level_old_new_availability": dict(sorted(pair_status.items())),
        "per_side": per_side,
        "matches": per_match,
    }
    _json_dump(output_root / "depth-mapping-analysis.json", _json_safe(summary))
    return summary


def _save_example_image(
    kind: str,
    row: dict,
    candidates: dict[str, dict],
    output_root: Path,
) -> dict:
    from PIL import Image, ImageDraw

    panels = []
    for side in ("front", "back"):
        filename = row[f"{side}_filename"]
        image = Image.open(candidates[side]["output_image_dir"] / filename).convert(
            "RGB"
        )
        draw = ImageDraw.Draw(image)
        feature = row[f"{side}_feature"]
        x, y = float(feature["x"]), float(feature["y"])
        new = row["depth_aware"][side]
        color = STATUS_COLORS[new["local_pixel_stability"]["status"]]
        draw.ellipse(
            (x - 5, y - 5, x + 5, y + 5), fill=color, outline=(255, 255, 255), width=1
        )
        old_xy = row["old"][side].get("synthetic_point2d_xy")
        if old_xy is not None:
            ox, oy = (float(value) for value in old_xy)
            draw.line((ox - 6, oy, ox + 6, oy), fill=(0, 220, 255), width=2)
            draw.line((ox, oy - 6, ox, oy + 6), fill=(0, 220, 255), width=2)
        caption = (
            f"{kind} | {side} | layers={new['center_depth_layer_count']} | "
            f"stability={new['local_pixel_stability']['status']} | "
            f"old={row['old'][side]['mapped']}"
        )
        panel = Image.new("RGB", (image.width, image.height + 32), (245, 245, 245))
        panel.paste(image, (0, 32))
        ImageDraw.Draw(panel).text((5, 6), caption, fill=(0, 0, 0))
        panels.append(panel)
    combined = Image.new(
        "RGB",
        (sum(panel.width for panel in panels), max(p.height for p in panels)),
        (255, 255, 255),
    )
    x = 0
    for panel in panels:
        combined.paste(panel, (x, 0))
        x += panel.width
    safe_id = row["match_id"].replace("|", "__").replace("#", "_")
    path = output_root / "renders/examples" / f"{kind}__{safe_id}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    combined.save(path, format="PNG", optimize=False)
    return {
        "kind": kind,
        "match_id": row["match_id"],
        "path": str(path.relative_to(REPO)),
    }


def select_high_mapping_ambiguity_example(rows: list[dict]) -> tuple[str, dict] | None:
    """Select the strongest multi-layer or, absent that, local-instability case."""
    multi_depth = [
        row
        for row in rows
        if any(
            row["depth_aware"][side]["center_depth_layer_count"] > 1
            for side in ("front", "back")
        )
    ]
    if multi_depth:
        selected = max(
            multi_depth,
            key=lambda row: (
                sum(
                    row["depth_aware"][side]["center_depth_layer_count"]
                    for side in ("front", "back")
                ),
                row["match_id"],
            ),
        )
        return "multi-depth", selected

    unstable = [
        row
        for row in rows
        if any(
            row["depth_aware"][side]["local_pixel_stability"]["status"]
            == "unstable_neighborhood"
            for side in ("front", "back")
        )
    ]
    if not unstable:
        return None
    selected = max(
        unstable,
        key=lambda row: (
            sum(
                row["depth_aware"][side]["local_pixel_stability"][
                    "first_surface_depth_spread_normalized_by_candidate_extent"
                ]
                or 0.0
                for side in ("front", "back")
            ),
            row["match_id"],
        ),
    )
    return "high-local-instability", selected


def _render_examples(
    analysis: dict, candidates: dict[str, dict], output_root: Path
) -> list[dict]:
    rows = analysis["matches"]
    selections = []
    low_candidates = [
        row
        for row in rows
        if all(
            row["depth_aware"][side]["mapping_success"]
            and row["depth_aware"][side]["local_pixel_stability"]["status"]
            == "stable_front_visible"
            for side in ("front", "back")
        )
    ]
    if low_candidates:
        selected = min(
            low_candidates,
            key=lambda row: (
                sum(
                    row["depth_aware"][side]["local_pixel_stability"][
                        "first_surface_depth_spread_normalized_by_candidate_extent"
                    ]
                    or 0.0
                    for side in ("front", "back")
                ),
                row["match_id"],
            ),
        )
        selections.append(("low-ambiguity", selected))

    high_ambiguity_example = select_high_mapping_ambiguity_example(rows)
    if high_ambiguity_example:
        selections.append(high_ambiguity_example)

    no_hit = [
        row
        for row in rows
        if any(
            not row["depth_aware"][side]["mapping_success"]
            for side in ("front", "back")
        )
    ]
    if no_hit:
        selections.append(("no-hit", min(no_hit, key=lambda row: row["match_id"])))

    disagreement = []
    for row in rows:
        differences = [
            row["old_new_location_comparison"][side][
                "old_new_distance_normalized_by_candidate_extent"
            ]
            for side in ("front", "back")
        ]
        finite = [value for value in differences if value is not None]
        if finite:
            disagreement.append((max(finite), row))
    if disagreement:
        selections.append(
            (
                "old-new-disagreement",
                max(disagreement, key=lambda item: (item[0], item[1]["match_id"]))[1],
            )
        )

    output = []
    seen = set()
    for kind, row in selections:
        key = (kind, row["match_id"])
        if key in seen:
            continue
        seen.add(key)
        output.append(_save_example_image(kind, row, candidates, output_root))
    return output


def run(output_root: Path) -> dict:
    if output_root.exists():
        raise FileExistsError(
            f"refusing to overwrite depth-mapping output: {output_root}"
        )
    if not output_root.resolve().is_relative_to(OUTPUT_PARENT.resolve()):
        raise ValueError(
            "derived outputs must stay below ignored results/mapanything/front-back-depth-mapping-v1"
        )
    candidates = _source_candidates()
    before = _protected_snapshot(candidates)
    output_root.mkdir(parents=True)
    precommit = {
        "issue": 110,
        "source_issue": 108,
        "source_canonical_analysis_sha256": EXPECTED_CANONICAL_HASHES[
            "registration-analysis.json"
        ],
        "source_precommit_sha256": EXPECTED_CANONICAL_HASHES["precommit.json"],
        "source_candidates": {
            side: {
                "candidate_artifact_hashes": candidates[side]["artifact_hashes"],
                "processed_image_hashes": candidates[side]["processed_image_hashes"],
            }
            for side in ("front", "back")
        },
        "primary_image_match_count": 118,
        "qualifying_image_pair_groups": EXPECTED_GROUPS,
        "below_gate_f_inliers_excluded": 28,
        "matching_regeneration": {
            "reason": "canonical #108 stores only 54 old-mapped records and does not retain exact raw 118 feature coordinates/inlier identities",
            "method": "same merged #109 runner functions, OpenCV 4.10.0 CPU, one thread, identical input bytes/settings/seeds",
            "hard_gate": {"totals": EXPECTED_REGEN_TOTALS, "groups": EXPECTED_GROUPS},
            "F_matrix_comparison_tolerance_normalized_frobenius": F_MATRIX_COMPARISON_TOLERANCE,
            "failure_behavior": "preserve regenerated evidence and stop before GLB ray mapping if any gate differs",
        },
        "depth_mapping": {
            "method": "per-view visible ray / all-intersections against the image's own GLB geometry_i",
            "subpixel_offsets_xy": [
                list(offset) for offset in depth_mapping.SUBPIXEL_OFFSETS
            ],
            "image_coordinate_convention": "294 width x 518 height; arrays are (518,294); PINHOLE params [fx,fy,cx,cy]",
            "scene_graph_policy": "node local mesh -> GLB scene with the exact per-view node transform once; transform saved COLMAP camera pose into that scene frame; inverse node transform once for candidate sparse-world output",
            "same_depth_grouping": "64 * float32 epsilon * max(candidate robust extent, max absolute GLB scene coordinate); triangle-hit numerical grouping only, not an accuracy threshold",
            "visible_surface": "first positive camera-Z layer; keep all later layers in trace; do not cull using winding",
            "sim3_or_alignment_estimated": False,
        },
        "source_hashes_before": before,
    }
    _json_dump(output_root / "precommit.json", precommit)

    # Verify per-view geometry, raster, intrinsics, pose, and scene-graph
    # semantics before regenerating any feature evidence or casting rays.
    import pycolmap

    views, semantics = _load_view_runtimes(candidates, pycolmap)
    depth_mapping_report = {
        "source_commit": "MapAnything 3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9",
        "exporter_semantics": {
            "source_pixel_grid_mesh": True,
            "triangle_topology_from_neighboring_pixels": True,
            "mask_removes_unreferenced_vertices": True,
            "decimation": False,
            "pixel_index_saved_in_glb": False,
            "uv_available": False,
            "vertex_colors_from_corresponding_image_pixels": True,
            "camera_nodes_in_glb": False,
            "glb_mesh_local_frame": "GLB node-local pointmap-world vertices before shared Rx(pi) display node transform",
            "per_view_mesh_order": "geometry_i -> lexically sorted selected processed-image list / COLMAP image names; verified from exporter sequence and GLB node names",
            "exact_grid_mapping_available_from_saved_glb": False,
            "selected_method_branch": "B",
            "selected_method": depth_mapping.DEPTH_MAPPING_METHOD_LABEL,
            "selected_method_detail": "camera ray intersects only the corresponding per-view mesh; GLB has no exact pixel-index or UV mapping",
            "node_transform_applied_once": True,
        },
        "per_view_camera_mesh_semantics": semantics,
        "old_mapping_gate": None,
        "all_118_regenerated_matches_used": 118,
        "below_gate_28_inliers_used": False,
        "sim3_estimated": False,
    }
    _json_dump(output_root / "mapping-semantics.json", _json_safe(depth_mapping_report))

    match_rows, matching_evidence = _regenerate_exact_evidence(candidates, output_root)
    old_by_match, old_counts = _old_mappings(match_rows, candidates, output_root)
    depth_mapping_report["old_mapping_gate"] = old_counts
    depth_mapping_report["matching_evidence_gate"] = {
        "counts": matching_evidence["counts_gate"],
        "F_matrix_comparison_tolerance": F_MATRIX_COMPARISON_TOLERANCE,
        "passed": True,
    }
    depth_mapping_report["matching_evidence"] = {
        "status": matching_evidence["status"],
        "coordinate_regeneration": matching_evidence[
            "feature_coordinates_regenerated_under_exact_recorded_protocol"
        ],
    }
    _json_dump(output_root / "mapping-semantics.json", _json_safe(depth_mapping_report))

    new_by_side = {}
    for side in ("front", "back"):
        new_by_side[side] = _map_candidate_side(
            side,
            match_rows,
            candidates,
            views,
            semantics,
            output_root,
        )
    analysis = _join_and_summarize(
        match_rows,
        old_by_match,
        new_by_side,
        semantics,
        output_root,
    )
    examples = _render_examples(analysis, candidates, output_root)
    after = _protected_snapshot(candidates)
    if after != before:
        raise RuntimeError("protected source evidence changed during depth mapping")
    summary = {
        "issue": 110,
        "status": "completed_mapping_diagnostic_no_registration_performed",
        "source_issue": 108,
        "canonical_source_directory": str(CANONICAL.relative_to(REPO)),
        "canonical_artifact_hashes": EXPECTED_CANONICAL_HASHES,
        "source_hashes_before": before,
        "source_hashes_after": after,
        "source_hashes_unchanged": True,
        "matching_regeneration_gate": matching_evidence["counts_gate"],
        "per_view_glb_mapping_semantics": depth_mapping_report["exporter_semantics"],
        "old_mapping_regeneration_gate": old_counts,
        "depth_mapping_summary": {
            key: value for key, value in analysis.items() if key != "matches"
        },
        "diagnostic_renders": {
            "feature_overlays": "renders/feature-overlays/",
            "depth_maps": "renders/depth-maps/",
            "mapped_3d_overlays": "renders/mapped-3d-overlays/",
            "deterministic_examples": examples,
        },
        "sim3_estimated": False,
        "physical_dimensions_introduced": False,
    }
    _json_dump(output_root / "report.json", _json_safe(summary))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    report = run(args.output_dir)
    print(json.dumps(_json_safe(report), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
