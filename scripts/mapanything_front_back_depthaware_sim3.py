#!/usr/bin/env python3
"""Freeze #110 depth-aware correspondences and run its precommitted Sim(3) folds."""

from __future__ import annotations

import argparse
import colorsys
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import mapanything_front_back_registration as registration
from scripts import register_mapanything_front_back as prior_runner

DEPTH_ROOT = REPO / "results/mapanything/front-back-depth-mapping-v1/run-v1"
REG_ROOT = (
    REPO / "results/mapanything/front-back-registration-v1/recovery-after-summary-fix"
)
OUTPUT_ROOT = REPO / "results/mapanything/front-back-registration-depthaware-v1"
CORRESPONDENCE_PATH = (
    REPO / "configs/mapanything-front-back-depth-correspondences-v1.json"
)
ROBUST_EXTENT_REPORT = (
    REPO
    / "results/mapanything/main-front/gpu-run-v1/geometry-validation-v1/geometry-validation.json"
)

DEPTH_FILES = (
    "depth-mapping-analysis.json",
    "mapping-semantics.json",
    "matching-evidence-regenerated.json",
    "old-mapping-regeneration.json",
    "precommit.json",
    "report.json",
)
EXPECTED_DEPTH_HASHES = {
    "depth-mapping-analysis.json": "2b9c255c8dfdd2f16031fd684b41728954d7a060e1219cb841c5ff5138017fa7",
    "mapping-semantics.json": "b8398e2680cc1e4d6076e5111d645fa5e9b8277a969a6946e1105e07125340cf",
    "matching-evidence-regenerated.json": "fb865118ab6cd39b836e19b34c44f0f2954fa797cb74e79bc5e7edb9bdf4493f",
    "precommit.json": "e472dc731772c8581ae4a9200a71585278353d35f7f5dcacfc0a8edce988f66f",
    "report.json": "701c93a9ddcd284059224c51514bcd3b9398c9c269f194f07d55cd3383cd5426",
}
EXPECTED_DEPTH_HASHES["old-mapping-regeneration.json"] = (
    "e89e57936a49b41817f63ec7bf7a6e09dd521ad8b61a69e69d3e5f7f106a8ea1"
)

EXPECTED_RAW = prior_runner.EXPECTED_RAW
EXPECTED_R116 = prior_runner.EXPECTED_R116
EXPECTED_M7_MANIFESTS = {
    "front": "7ab1d83130b33ebfdba08eca58006b5e29a4115c84d742d562708185cba5a019",
    "back": "d49b3038623c3265aa3536c591352ed2b9be6683c8cc42a0e44938dc6dd9b98e",
}

STABLE_STATUS = "stable_front_visible"
FOLD_COUNT = 4
RANSAC_ITERATIONS = 10_000
RANSAC_SEED = 108
INLIER_RADIUS_FRACTION = 0.01
DUPLICATE_COORDINATE_DECIMALS = 8
CROP_RADIUS_PX = 20
GREEN_HUE_DEGREES = 120.0
GREEN_HUE_HALF_WIDTH_DEGREES = 60.0
PLANARITY_FACE_RINGS = 2
_GLB_CACHE: dict[str, object] = {}
_MESH_CACHE: dict[tuple[str, str], tuple[object, np.ndarray, object]] = {}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_hash(value: object) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _depth_artifact_hashes() -> dict[str, str]:
    actual = {name: sha256_file(DEPTH_ROOT / name) for name in DEPTH_FILES}
    for name, expected in EXPECTED_DEPTH_HASHES.items():
        if expected == "__TO_BE_VERIFIED__":
            raise ValueError(f"expected #110 artifact hash is not pinned: {name}")
        if actual[name] != expected:
            raise ValueError(f"#110 artifact hash mismatch: {name}")
    return actual


def _source_candidates() -> dict[str, dict]:
    return {side: prior_runner._candidate_config(side) for side in ("front", "back")}


def protected_source_hashes(candidates: dict[str, dict]) -> dict[str, str]:
    """Hash protected evidence without opening any SQLite database."""
    result = prior_runner._snapshot_sources(candidates)
    for side, candidate in candidates.items():
        m7_path = candidate["root"] / "candidate-16-m7-manifest.json"
        digest = sha256_file(m7_path)
        if digest != EXPECTED_M7_MANIFESTS[side]:
            raise ValueError(f"{side} M7 candidate manifest hash mismatch")
        result[f"{side}:candidate_m7_manifest"] = digest
    result["front:robust_extent_report"] = sha256_file(ROBUST_EXTENT_REPORT)
    result["#108:registration_analysis"] = sha256_file(
        REG_ROOT / "registration-analysis.json"
    )
    result["#108:precommit"] = sha256_file(REG_ROOT / "precommit.json")
    result.update(
        {f"#110:{name}": digest for name, digest in _depth_artifact_hashes().items()}
    )
    return dict(sorted(result.items()))


def _rgb_hsv_and_green_score(image: Image.Image, x: float, y: float) -> dict:
    rgb_image = image.convert("RGB")
    width, height = rgb_image.size
    px = math.floor(x + 0.5)
    py = math.floor(y + 0.5)
    if not (0 <= px < width and 0 <= py < height):
        raise ValueError("feature pixel is outside the processed source image")
    center_rgb = list(rgb_image.getpixel((px, py)))
    x0, x1 = max(0, px - 2), min(width, px + 3)
    y0, y1 = max(0, py - 2), min(height, py + 3)
    patch = np.asarray(rgb_image.crop((x0, y0, x1, y1)), dtype=np.float64)
    mean_rgb_float = patch.mean(axis=(0, 1))
    mean_rgb = [round(value) for value in mean_rgb_float]
    h, s, v = colorsys.rgb_to_hsv(*(value / 255.0 for value in mean_rgb_float))
    hue_degrees = h * 360.0
    circular_green_distance = abs(
        (hue_degrees - GREEN_HUE_DEGREES + 180.0) % 360.0 - 180.0
    )
    score = s * max(0.0, 1.0 - circular_green_distance / GREEN_HUE_HALF_WIDTH_DEGREES)
    center_hsv = colorsys.rgb_to_hsv(*(value / 255.0 for value in center_rgb))
    return {
        "sampling": "nearest integer pixel floor(coord + 0.5); RGB from processed image",
        "pixel_xy_integer": [px, py],
        "center_rgb": center_rgb,
        "center_hsv_h_degrees_s_v_0_1": [
            center_hsv[0] * 360.0,
            center_hsv[1],
            center_hsv[2],
        ],
        "patch_mean_5x5_rgb": mean_rgb,
        "patch_mean_rgb_hsv_h_degrees_s_v_0_1": [hue_degrees, s, v],
        "continuous_green_chroma_score_0_1": score,
        "green_score_definition": "patch-mean HSV saturation * max(0, 1 - circular_hue_distance_to_120deg / 60deg); image-only diagnostic, not a semantic class",
    }


def _point_pair_key(row: dict, decimals: int = DUPLICATE_COORDINATE_DECIMALS) -> tuple:
    front = tuple(round(float(value), decimals) for value in row["front_xyz"])
    back = tuple(round(float(value), decimals) for value in row["back_xyz"])
    return front + back


def cross_fold_location_overlap(rows: list[dict]) -> dict:
    """Audit shared single-side coordinate identities across group folds.

    Location identity uses the same eight-decimal serialization precision as
    duplicate handling. This is a dependence audit only; it does not alter rows.
    """
    locations = {}
    pair_locations = {}
    for row in rows:
        fold = int(row["pair_group_fold"])
        for side in ("front", "back"):
            key = tuple(
                round(float(value), DUPLICATE_COORDINATE_DECIMALS)
                for value in row[f"{side}_xyz"]
            )
            locations.setdefault(side, defaultdict(list))[key].append(
                {"fold": fold, "match_id": row["match_id"]}
            )
        pair_locations.setdefault(_point_pair_key(row), []).append(
            {"fold": fold, "match_id": row["match_id"]}
        )

    result = {
        "identity_rule": (
            "each serialized candidate-world coordinate rounded to 8 decimal places; "
            "same deterministic precision as exact 3D-pair duplicate handling"
        ),
        "folding_unit": "image-pair group",
        "interpretation": (
            "held-out image-pair groups can still share a single-side 3D location "
            "with fit groups; residuals are group-held-out, not fully independent "
            "at landmark level"
        ),
        "single_side_locations": {},
        "exact_3d_pair_locations_spanning_folds": 0,
    }
    for side in ("front", "back"):
        spanning = [
            records
            for records in locations[side].values()
            if len({record["fold"] for record in records}) > 1
        ]
        result["single_side_locations"][side] = {
            "unique_location_count": len(locations[side]),
            "location_keys_spanning_multiple_folds": len(spanning),
            "observations_at_locations_spanning_multiple_folds": sum(
                len(records) for records in spanning
            ),
            "fold_membership": [
                [
                    {
                        "fold": fold,
                        "match_ids": sorted(
                            record["match_id"]
                            for record in records
                            if record["fold"] == fold
                        ),
                    }
                    for fold in sorted({record["fold"] for record in records})
                ]
                for records in spanning
            ],
        }
    result["exact_3d_pair_locations_spanning_folds"] = sum(
        len({record["fold"] for record in records}) > 1
        for records in pair_locations.values()
    )
    return result


def select_exact_duplicate_representatives(rows: list[dict]) -> tuple[list[dict], dict]:
    """Keep a deterministic representative for serialized repeated 3D pairs."""
    grouped: dict[tuple, list[dict]] = defaultdict(list)
    front_locs: Counter = Counter()
    back_locs: Counter = Counter()
    for row in rows:
        pair_key = _point_pair_key(row)
        grouped[pair_key].append(row)
        front_locs[pair_key[:3]] += 1
        back_locs[pair_key[3:]] += 1
    chosen = []
    duplicate_report = {
        "input_stable_observations": len(rows),
        "unique_front_locations": len(front_locs),
        "repeated_front_location_observations": sum(front_locs.values())
        - len(front_locs),
        "front_repeated_location_key_count": sum(
            value > 1 for value in front_locs.values()
        ),
        "front_max_location_multiplicity": max(front_locs.values(), default=0),
        "unique_back_locations": len(back_locs),
        "repeated_back_location_observations": sum(back_locs.values()) - len(back_locs),
        "back_repeated_location_key_count": sum(
            value > 1 for value in back_locs.values()
        ),
        "back_max_location_multiplicity": max(back_locs.values(), default=0),
        "unique_3d_pair_count": len(grouped),
        "exact_duplicate_3d_pair_observations_removed": len(rows) - len(grouped),
        "repeated_3d_pair_key_count": sum(len(value) > 1 for value in grouped.values()),
        "max_3d_pair_multiplicity": max(
            (len(value) for value in grouped.values()), default=0
        ),
        "identity_rule": "concatenate front_xyz then back_xyz after rounding each serialized candidate-world coordinate to 8 decimal places; representative is lexicographically minimum (pair_group, match_id); all source rows remain in the frozen manifest; no residual-based deduplication",
    }
    for pair_key, candidates in sorted(grouped.items()):
        winner = min(
            candidates, key=lambda item: (item["pair_group"], item["match_id"])
        )
        winner["duplicate_source_match_ids"] = sorted(
            item["match_id"] for item in candidates
        )
        winner["duplicate_source_pair_groups"] = sorted(
            {item["pair_group"] for item in candidates}
        )
        chosen.append(winner)
    return chosen, duplicate_report


def _convert_match(match: dict, candidates: dict[str, dict], crop_dir: Path) -> dict:
    depth = match["depth_aware"]
    front, back = depth["front"], depth["back"]
    primary = all(
        side["mapping_success"]
        and side["local_pixel_stability"]["status"] == STABLE_STATUS
        for side in (front, back)
    )
    bilateral = bool(front["mapping_success"] and back["mapping_success"])
    side_records = {}
    for label, record, feature_xy in (
        ("front", front, match["front_xy"]),
        ("back", back, match["back_xy"]),
    ):
        image_path = candidates[label]["output_image_dir"] / match[f"{label}_filename"]
        with Image.open(image_path) as image:
            if image.size != (294, 518):
                raise ValueError(
                    f"processed image dimensions differ: {label}/{image_path.name}"
                )
            pixel_diagnostic = _rgb_hsv_and_green_score(image, *feature_xy)
            x, y = pixel_diagnostic["pixel_xy_integer"]
            crop_path = (
                crop_dir
                / label
                / f"{match['match_id'].replace('|', '__').replace('#', '_')}.png"
            )
            crop_path.parent.mkdir(parents=True, exist_ok=True)
            crop = image.convert("RGB").crop(
                (
                    max(0, x - CROP_RADIUS_PX),
                    max(0, y - CROP_RADIUS_PX),
                    min(image.width, x + CROP_RADIUS_PX + 1),
                    min(image.height, y + CROP_RADIUS_PX + 1),
                )
            )
            crop.save(crop_path, format="PNG", optimize=False)
        side_records[label] = {
            "capture_side": label,
            "image_filename": match[f"{label}_filename"],
            "processed_image_sha256": candidates[label]["processed_image_hashes"][
                match[f"{label}_filename"]
            ],
            "feature_xy_px": [float(feature_xy[0]), float(feature_xy[1])],
            "feature": match[f"{label}_feature"],
            "pixel_rgb_hsv_diagnostic": pixel_diagnostic,
            "crop_reference": str(crop_path.relative_to(REPO)),
            "mapping_success": bool(record["mapping_success"]),
            "mapping_method": record["mapping_method"],
            "mapped_point_candidate_world": record.get("mapped_point_candidate_world"),
            "camera_frame_depth_z": record.get("camera_frame_depth_z"),
            "ray_distance": record.get("ray_distance"),
            "per_view_geometry": record.get("per_view_geometry"),
            "triangle_id": record.get("triangle_id"),
            "barycentric_coordinates": record.get("barycentric_coordinates"),
            "surface_normal_candidate_world": (
                record.get("surface_normal_candidate_world") or _first_normal(record)
            ),
            "normal_dot_toward_camera": record.get("normal_dot_toward_camera"),
            "center_depth_layer_count": record.get("center_depth_layer_count"),
            "first_visible_depth": record.get("first_visible_depth"),
            "second_visible_depth": record.get("second_visible_depth"),
            "normalized_first_second_depth_separation": record.get(
                "first_second_depth_separation_normalized_by_candidate_extent"
            ),
            "local_pixel_stability": record["local_pixel_stability"],
            "intrinsics_fx_fy_cx_cy": record["intrinsics_fx_fy_cx_cy"],
            "camera_model": record["camera_model"],
            "image_size_width_height": record["image_size_width_height"],
            "cam_from_world": record["cam_from_world"],
            "glb_scene_from_candidate_world": record["glb_scene_from_candidate_world"],
        }
    return {
        "match_id": match["match_id"],
        "pair_group": match["pair_group"],
        "pair_group_fold": registration.pair_group_fold(
            match["pair_group"], folds=FOLD_COUNT
        ),
        "front": side_records["front"],
        "back": side_records["back"],
        "bilateral_mapping": bilateral,
        "primary_stable_bilateral": primary,
        "estimator_selected": False,
        "estimator_dedup_key": list(
            _point_pair_key(
                {
                    "front_xyz": front.get("mapped_point_candidate_world")
                    or [math.nan] * 3,
                    "back_xyz": back.get("mapped_point_candidate_world")
                    or [math.nan] * 3,
                }
            )
        )
        if bilateral
        else None,
        "front_xyz": front.get("mapped_point_candidate_world"),
        "back_xyz": back.get("mapped_point_candidate_world"),
        "old_synthetic_mapping": match.get("old"),
        "old_new_comparison": match.get("old_new_location_comparison"),
    }


def _first_normal(record: dict) -> list[float] | None:
    layers = record.get("center_depth_layers", [])
    if not layers:
        return None
    representative = layers[0].get("representative", {})
    return representative.get("normal_candidate_world")


def _make_contact_sheet(rows: list[dict], side: str, output: Path) -> None:
    ordered = sorted(
        (row for row in rows if row["primary_stable_bilateral"]),
        key=lambda row: row["match_id"],
    )
    columns, tile_w, tile_h, crop_w = 4, 480, 98, 80
    rows_n = math.ceil(len(ordered) / columns)
    sheet = Image.new("RGB", (columns * tile_w, rows_n * tile_h), (32, 32, 32))
    draw = ImageDraw.Draw(sheet)
    for index, row in enumerate(ordered):
        col, line = index % columns, index // columns
        item = row[side]
        crop = Image.open(REPO / item["crop_reference"]).convert("RGB")
        x0, y0 = col * tile_w, line * tile_h
        sheet.paste(crop, (x0, y0))
        green = item["pixel_rgb_hsv_diagnostic"]["continuous_green_chroma_score_0_1"]
        draw.text((x0 + crop_w + 6, y0 + 2), row["match_id"][:56], fill=(245, 245, 245))
        draw.text(
            (x0 + crop_w + 6, y0 + 20), item["image_filename"], fill=(195, 195, 195)
        )
        draw.text(
            (x0 + crop_w + 6, y0 + 38),
            f"RGB {item['pixel_rgb_hsv_diagnostic']['center_rgb']}  green={green:.3f}",
            fill=(195, 195, 195),
        )
        draw.text(
            (x0 + crop_w + 6, y0 + 56),
            f"stable; z={item['camera_frame_depth_z']:.3f}",
            fill=(195, 195, 195),
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, format="PNG", optimize=False)


def local_mesh_planarity(
    glb_path: Path,
    mesh_name: str,
    triangle_id: int,
    glb_scene_from_candidate_world: list[list[float]],
    barycentric_coordinates: list[float],
    expected_point_candidate_world: list[float],
    expected_normal_candidate_world: list[float] | None,
    *,
    rings: int = PLANARITY_FACE_RINGS,
) -> dict:
    """Measure local PCA flatness over a precommitted face-adjacency ring."""
    import trimesh

    glb_key = str(glb_path.resolve())
    cache_key = (glb_key, mesh_name)
    if cache_key not in _MESH_CACHE:
        if glb_key not in _GLB_CACHE:
            _GLB_CACHE[glb_key] = trimesh.load(glb_path, force="scene", process=False)
        scene = _GLB_CACHE[glb_key]
        if mesh_name not in scene.geometry:
            raise ValueError(f"GLB is missing mapped mesh {mesh_name}")
        mesh = scene.geometry[mesh_name]
        node_transform, geometry_name = scene.graph.get(mesh_name)
        if geometry_name != mesh_name:
            raise ValueError("GLB node and geometry identity differ")
        from scipy.sparse import csr_matrix

        face_adjacency = np.asarray(mesh.face_adjacency, dtype=np.int64)
        both_directions = np.concatenate(
            (face_adjacency, face_adjacency[:, ::-1]), axis=0
        )
        adjacency = csr_matrix(
            (
                np.ones(len(both_directions), dtype=np.uint8),
                (both_directions[:, 0], both_directions[:, 1]),
            ),
            shape=(len(mesh.faces), len(mesh.faces)),
        )
        adjacency.sort_indices()
        _MESH_CACHE[cache_key] = (
            mesh,
            np.asarray(node_transform, dtype=float),
            adjacency,
        )
    mesh, node_transform, adjacency = _MESH_CACHE[cache_key]
    if not 0 <= triangle_id < len(mesh.faces):
        raise ValueError("mapped triangle id is outside its mesh")
    face_set = {triangle_id}
    frontier = np.asarray([triangle_id], dtype=np.int64)
    for _ in range(rings):
        next_frontiers = [
            adjacency.indices[adjacency.indptr[face] : adjacency.indptr[face + 1]]
            for face in frontier
        ]
        candidates = (
            np.unique(np.concatenate(next_frontiers))
            if next_frontiers
            else np.empty(0, dtype=np.int64)
        )
        frontier = np.asarray(
            [face for face in candidates if int(face) not in face_set], dtype=np.int64
        )
        face_set.update(int(face) for face in frontier)
    vertex_ids = np.unique(mesh.faces[sorted(face_set)].reshape(-1))
    points = np.asarray(mesh.vertices[vertex_ids], dtype=float)
    node_transform = np.asarray(node_transform, dtype=float)
    if not np.allclose(node_transform[3], [0, 0, 0, 1], atol=1e-8):
        raise ValueError("GLB per-view node transform is not affine")
    scene_from_world = np.asarray(glb_scene_from_candidate_world, dtype=float)
    if scene_from_world.shape != (4, 4) or not np.isfinite(scene_from_world).all():
        raise ValueError("#110 GLB scene/world transform is malformed")
    if not np.allclose(
        node_transform[:3, :3].T @ node_transform[:3, :3], np.eye(3), atol=1e-6
    ):
        raise ValueError("per-view GLB node transform is not rigid")
    candidate_from_local = np.linalg.inv(scene_from_world) @ node_transform
    if not np.allclose(
        candidate_from_local[:3, :3].T @ candidate_from_local[:3, :3],
        np.eye(3),
        atol=1e-6,
    ):
        raise ValueError("combined GLB/candidate transform is not rigid")
    candidate_points = (
        points @ candidate_from_local[:3, :3].T + candidate_from_local[:3, 3]
    )
    triangle_candidate = (
        np.asarray(mesh.vertices[mesh.faces[triangle_id]], dtype=float)
        @ candidate_from_local[:3, :3].T
        + candidate_from_local[:3, 3]
    )
    weights = np.asarray(barycentric_coordinates, dtype=float)
    if (
        weights.shape != (3,)
        or not np.isfinite(weights).all()
        or not np.isclose(weights.sum(), 1.0, atol=1e-5)
    ):
        raise ValueError("#110 barycentric coordinates are invalid")
    reconstructed_point = weights @ triangle_candidate
    point_error = float(
        np.linalg.norm(
            reconstructed_point
            - np.asarray(expected_point_candidate_world, dtype=float)
        )
    )
    if point_error > 5e-5:
        raise ValueError(
            "GLB node/candidate transform does not reproduce the frozen mapped point"
        )
    computed_normal = np.asarray(
        _normal_for_triangle(
            mesh, triangle_id, node_transform, np.linalg.inv(scene_from_world)
        ),
        dtype=float,
    )
    normal_agreement = None
    if expected_normal_candidate_world is not None:
        expected_normal = np.asarray(expected_normal_candidate_world, dtype=float)
        expected_normal /= np.linalg.norm(expected_normal)
        normal_agreement = float(np.dot(computed_normal, expected_normal))
        if normal_agreement < 1.0 - 1e-4:
            raise ValueError(
                "GLB normal/frame convention differs from frozen #110 normal"
            )
    centered = candidate_points - candidate_points.mean(axis=0)
    eigenvalues = np.maximum(
        np.linalg.eigvalsh(centered.T @ centered / len(points)), 0.0
    )[::-1]
    return {
        "face_adjacency_rings": rings,
        "neighborhood_triangle_count": len(face_set),
        "neighborhood_unique_vertex_count": len(points),
        "pca_eigenvalues_descending_mesh_units": eigenvalues.tolist(),
        "local_planarity_lambda_min_over_lambda_max": float(
            eigenvalues[-1] / eigenvalues[0]
        )
        if eigenvalues[0]
        else None,
        "normal_reference_candidate_world": _normal_for_triangle(
            mesh, triangle_id, node_transform, np.linalg.inv(scene_from_world)
        ),
        "mapped_point_reconstruction_error_candidate_units": point_error,
        "mapped_normal_dot_with_frozen_mapping": normal_agreement,
        "note": "PCA of vertices in the mapped triangle plus two edge-adjacency rings; rigid GLB/candidate frame transforms preserve the ratio",
    }


def _normal_for_triangle(
    mesh, triangle_id: int, node_transform: np.ndarray, candidate_from_scene: np.ndarray
) -> list[float]:
    normal = np.asarray(mesh.face_normals[triangle_id], dtype=float)
    normal = candidate_from_scene[:3, :3] @ node_transform[:3, :3] @ normal
    norm = np.linalg.norm(normal)
    return (normal / norm).tolist() if norm else [math.nan] * 3


def freeze_correspondences(
    *, manifest_path: Path = CORRESPONDENCE_PATH, output_root: Path = OUTPUT_ROOT
) -> dict:
    candidates = _source_candidates()
    source_hashes = protected_source_hashes(candidates)
    depth_analysis = json.loads(
        (DEPTH_ROOT / "depth-mapping-analysis.json").read_text(encoding="utf-8")
    )
    matching = json.loads(
        (DEPTH_ROOT / "matching-evidence-regenerated.json").read_text(encoding="utf-8")
    )
    prior_report = json.loads(
        (REG_ROOT / "registration-analysis.json").read_text(encoding="utf-8")
    )
    if matching["counts_gate"]["verified_f_inlier_count_total"] != 118:
        raise ValueError("#110 verified-match count changed")
    if len(depth_analysis["matches"]) != 118:
        raise ValueError("#110 match row count differs from the fixed evidence set")
    crop_root = output_root / "background-audit" / "crops"
    rows = [
        _convert_match(match, candidates, crop_root)
        for match in depth_analysis["matches"]
        if match["depth_aware"]["front"]["mapping_success"]
        and match["depth_aware"]["back"]["mapping_success"]
    ]
    if len(rows) != 96:
        raise ValueError(f"#110 bilateral mapping count changed: {len(rows)}")
    primary_rows = [row for row in rows if row["primary_stable_bilateral"]]
    secondary_rows = [row for row in rows if not row["primary_stable_bilateral"]]
    if len(primary_rows) != 92 or len(secondary_rows) != 4:
        raise ValueError(
            "#110 primary/secondary stability counts differ from precommit"
        )
    selected, duplicate_report = select_exact_duplicate_representatives(primary_rows)
    selected_ids = {row["match_id"] for row in selected}
    for row in rows:
        row["estimator_selected"] = row["match_id"] in selected_ids
    for side in ("front", "back"):
        for row in rows:
            item = row[side]
            if item["mapping_success"]:
                item["local_mesh_planarity"] = local_mesh_planarity(
                    candidates[side]["artifact_paths"]["dense_mesh.glb"],
                    item["per_view_geometry"],
                    int(item["triangle_id"]),
                    item["glb_scene_from_candidate_world"],
                    item["barycentric_coordinates"],
                    item["mapped_point_candidate_world"],
                    item["surface_normal_candidate_world"],
                )
    group_counts_all = Counter(row["pair_group"] for row in primary_rows)
    group_counts_unique = Counter(row["pair_group"] for row in selected)
    _make_contact_sheet(
        rows,
        "front",
        output_root / "background-audit" / "front-stable-contact-sheet.png",
    )
    _make_contact_sheet(
        rows, "back", output_root / "background-audit" / "back-stable-contact-sheet.png"
    )
    background_audit = {
        "created_before_any_sim3_fit": True,
        "scope": "image-only pixel / crop evidence plus unaligned per-view surface diagnostics; no fitted transform, residual, or inlier state is referenced",
        "categorical_robot_background_labels": "not assigned; RGB/HSV green-chroma is continuous diagnostic only",
        "green_score": {
            "formula": "patch-mean HSV saturation * max(0, 1 - circular_hue_distance_to_120deg / 60deg)",
            "patch": "5x5 pixel mean centered on nearest integer feature pixel floor(coord + 0.5)",
            "primary_front_percentiles": _percentiles(
                [
                    row["front"]["pixel_rgb_hsv_diagnostic"][
                        "continuous_green_chroma_score_0_1"
                    ]
                    for row in primary_rows
                ]
            ),
            "primary_back_percentiles": _percentiles(
                [
                    row["back"]["pixel_rgb_hsv_diagnostic"][
                        "continuous_green_chroma_score_0_1"
                    ]
                    for row in primary_rows
                ]
            ),
        },
        "local_surface_geometry": {
            "measurement": "PCA flatness of mapped triangle and two face-edge adjacency rings",
            "rings": PLANARITY_FACE_RINGS,
            "normal": "GLB face normal transformed through node-to-scene and candidate-world orientation from #110 evidence",
        },
        "contact_sheets": [
            str(
                (
                    output_root / "background-audit" / "front-stable-contact-sheet.png"
                ).relative_to(REPO)
            ),
            str(
                (
                    output_root / "background-audit" / "back-stable-contact-sheet.png"
                ).relative_to(REPO)
            ),
        ],
        "primary_stable_bilateral_count": len(primary_rows),
    }
    background_path = output_root / "background-audit" / "background-audit.json"
    background_path.parent.mkdir(parents=True, exist_ok=True)
    background_path.write_text(
        json.dumps(background_audit, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    extent = float(
        json.loads(ROBUST_EXTENT_REPORT.read_text(encoding="utf-8"))["mesh"][
            "robust_geometry"
        ]["percentile_1_99_diagonal"]
    )
    if not math.isclose(extent, 11.867107127091222, rel_tol=0, abs_tol=1e-10):
        raise ValueError("main-front robust geometry extent differs from #108")
    row_records = rows
    for row in row_records:
        row["pair_group_fold"] = registration.pair_group_fold(
            row["pair_group"], folds=FOLD_COUNT
        )
    manifest = {
        "schema_version": 1,
        "issue": 112,
        "purpose": "Frozen depth-aware bilateral 2D->3D correspondence evidence for one controlled back-to-front Sim(3) re-estimation; no fitting result is included.",
        "source_candidates": {
            side: {
                "candidate_issue": 99 if side == "front" else 106,
                "input_manifest_sha256": candidates[side]["artifact_hashes"][
                    "input_manifest"
                ],
                "candidate_m7_manifest_sha256": candidates[side]["m7_manifest_hash"],
                "artifact_hashes": candidates[side]["artifact_hashes"],
                "processed_image_hashes": candidates[side]["processed_image_hashes"],
            }
            for side in ("front", "back")
        },
        "evidence_provenance": {
            "depth_mapping_issue": 110,
            "depth_mapping_artifact_hashes": _depth_artifact_hashes(),
            "prior_registration_issue": 108,
            "prior_registration_artifact_hashes": {
                "registration_analysis.json": sha256_file(
                    REG_ROOT / "registration-analysis.json"
                ),
                "precommit.json": sha256_file(REG_ROOT / "precommit.json"),
            },
            "matching_identity_limitation": "The 118 feature identities are deterministic evidence regenerated under the exact recorded #108 protocol and verified to reproduce its counts/F matrices; they are not recovery of the original #108 feature-match sidecar identities.",
            "below_gate_matches_excluded": 28,
        },
        "matching_protocol_provenance": {
            "all_256_pairs_processed_once": matching["all_256_pairs_processed_once"],
            "opencv_version": matching["opencv_version"],
            "matching_protocol_source": matching["matching_protocol_source"],
            "counts_gate": matching["counts_gate"],
            "qualifying_groups": matching["verified_groups"],
        },
        "mapping": {
            "method": "#110 per-view camera-ray/all-intersections against that image's own GLB geometry; select first positive camera-Z layer",
            "primary": "92 bilateral mappings stable_front_visible on both sides",
            "secondary_only": "4 bilateral mappings with at least one unstable local pixel neighborhood; excluded from primary estimator, retained in this manifest",
            "bilateral_total": 96,
            "width_height": [294, 518],
        },
        "pre_fit_image_only_background_audit": {
            "artifact": str(background_path.relative_to(REPO)),
            "sha256": sha256_file(background_path),
            "classification_policy": "No categorical robot/background classification is made. RGB/HSV and continuous green-chroma are image-only diagnostics; Sim(3) residuals/inliers are not used.",
        },
        "deduplication": {
            **duplicate_report,
            "all_correspondences_preserved": True,
            "estimator_rows_count": len(selected),
            "observed_group_count_before_dedup": len(group_counts_all),
            "group_observation_counts_before_dedup": dict(
                sorted(group_counts_all.items())
            ),
            "group_unique_3d_pair_counts_after_dedup": dict(
                sorted(group_counts_unique.items())
            ),
        },
        "registration_contract": {
            "direction": "backside sparse-world -> main-front sparse-world",
            "equation": "p_front = s * R * p_back + t",
            "estimator": "seeded 3-point NumPy RANSAC followed by Umeyama refit on consensus",
            "ransac_iterations": RANSAC_ITERATIONS,
            "seed": RANSAC_SEED,
            "positive_scale_required": True,
            "proper_rotation_det_plus_one_required": True,
            "reflection_rejected": True,
            "inlier_radius_fraction_of_main_front_1_99_robust_mesh_extent": INLIER_RADIUS_FRACTION,
            "main_front_1_99_mesh_extent_candidate_units_from_#108": extent,
            "inlier_radius_candidate_units": extent * INLIER_RADIUS_FRACTION,
            "threshold_interpretation": "inherited estimator configuration, not a physical/CAD accuracy threshold",
            "fold_count": FOLD_COUNT,
            "group_fold_assignment": "int(SHA256(front_filename + '|' + back_filename)[:8], 16) % 4",
            "per_fold_fit": "fit on the other 3 group folds; evaluate on held-out image-pair groups",
            "source_robust_sparse_extent_for_degenerate_sample_guard": {
                side: prior_report["candidate_models"][side][
                    "robust_sparse_extent_arbitrary_units"
                ]
                for side in ("front", "back")
            },
            "no_residual_based_dedup_or_pruning": True,
        },
        "protected_source_hashes": source_hashes,
        "correspondences": row_records,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "manifest_path": manifest_path,
        "manifest_sha256": sha256_file(manifest_path),
        "background_audit_path": background_path,
        "background_audit_sha256": sha256_file(background_path),
        "stable_bilateral": len(primary_rows),
        "unstable_bilateral": len(secondary_rows),
        "estimator_rows": len(selected),
        "duplicate_report": duplicate_report,
        "group_counts": dict(sorted(group_counts_unique.items())),
        "source_hashes": source_hashes,
    }


def _percentiles(values: list[float] | np.ndarray) -> dict:
    data = np.asarray(values, dtype=float)
    data = data[np.isfinite(data)]
    if not len(data):
        return {"count": 0, "median": None, "p90": None, "p95": None, "max": None}
    return {
        "count": len(data),
        "median": float(np.percentile(data, 50)),
        "p90": float(np.percentile(data, 90)),
        "p95": float(np.percentile(data, 95)),
        "max": float(np.max(data)),
    }


def _rotation_delta_deg(first: np.ndarray, second: np.ndarray) -> float:
    relative = np.asarray(first) @ np.asarray(second).T
    value = np.clip((np.trace(relative) - 1.0) / 2.0, -1.0, 1.0)
    return float(np.degrees(np.arccos(value)))


def _spatial_support(points: np.ndarray) -> dict:
    points = np.asarray(points, dtype=float)
    if not len(points):
        return {"count": 0, "occupied_8cube_cells": 0, "pca_stddev_ratios": []}
    low, high = np.percentile(points, [1, 99], axis=0)
    extent = high - low
    centered = points - points.mean(axis=0)
    vals = np.maximum(np.linalg.eigvalsh(centered.T @ centered / len(points)), 0)[::-1]
    ratios = (np.sqrt(vals / vals[0])).tolist() if vals[0] else [0.0, 0.0, 0.0]
    valid = points[(points >= low).all(axis=1) & (points <= high).all(axis=1)]
    if np.any(extent <= 0) or not len(valid):
        occupied = 0
    else:
        indices = np.floor((valid - low) / extent * 8).astype(int)
        indices = np.clip(indices, 0, 7)
        occupied = len({tuple(row) for row in indices.tolist()})
    return {
        "count": len(points),
        "robust_1_99_min": low.tolist(),
        "robust_1_99_max": high.tolist(),
        "robust_1_99_extent": extent.tolist(),
        "pca_stddev_ratios": ratios,
        "occupied_8cube_cells": occupied,
    }


def _jaccard(first: set[str], second: set[str]) -> float | None:
    union = first | second
    return len(first & second) / len(union) if union else None


def write_postfit_support_audit(
    *,
    manifest_path: Path,
    report_path: Path,
    expected_manifest_sha256: str,
    expected_background_sha256: str,
    output_root: Path = OUTPUT_ROOT,
) -> dict:
    """Describe already-estimated fold support; this function does not refit Sim(3)."""
    manifest, _ = _load_expected_manifest(
        manifest_path, expected_manifest_sha256, expected_background_sha256
    )
    before = _assert_sources_unchanged(manifest)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    if report.get("frozen_manifest_sha256") != expected_manifest_sha256:
        raise ValueError(
            "analysis result references a different frozen correspondence set"
        )
    if report.get("protected_source_hashes_before") != before:
        raise ValueError(
            "analysis report protected-source snapshot differs from current sources"
        )
    selected = estimator_rows_from_manifest(manifest)
    threshold = float(
        manifest["registration_contract"]["inlier_radius_candidate_units"]
    )
    folds = report["sim3_estimation"]["folds"]
    audit_folds = {}
    membership: dict[str, list[int]] = defaultdict(list)
    for fold in range(FOLD_COUNT):
        result = folds[str(fold)]
        transform_data = result.get("transform")
        if result.get("status") != "estimated" or not transform_data:
            audit_folds[str(fold)] = {"status": "no_estimate_to_audit"}
            continue
        transform = {
            "scale": transform_data["scale"],
            "rotation": np.asarray(transform_data["rotation"], dtype=float),
            "translation": np.asarray(transform_data["translation"], dtype=float),
        }
        fit = [row for row in selected if row["pair_group_fold"] != fold]
        held = [row for row in selected if row["pair_group_fold"] == fold]
        fit_source = np.asarray([row["back_xyz"] for row in fit], dtype=float)
        fit_target = np.asarray([row["front_xyz"] for row in fit], dtype=float)
        fit_errors = np.linalg.norm(
            registration.sim3_apply(fit_source, transform) - fit_target, axis=1
        )
        fit_mask = fit_errors <= threshold
        rescored_count = int(fit_mask.sum())
        inlier_rows = [row for row, mask in zip(fit, fit_mask, strict=True) if mask]
        group_counts = Counter(row["pair_group"] for row in inlier_rows)
        for row in inlier_rows:
            membership[row["match_id"]].append(fold)
        held_groups = {}
        for group in sorted({row["pair_group"] for row in held}):
            group_rows = [row for row in held if row["pair_group"] == group]
            source = np.asarray([row["back_xyz"] for row in group_rows], dtype=float)
            target = np.asarray([row["front_xyz"] for row in group_rows], dtype=float)
            normalized = np.linalg.norm(
                registration.sim3_apply(source, transform) - target, axis=1
            ) / float(
                manifest["registration_contract"][
                    "main_front_1_99_mesh_extent_candidate_units_from_#108"
                ]
            )
            held_groups[group] = {
                "count": len(group_rows),
                "residuals_normalized": _percentiles(normalized),
            }
        front_green = [
            row["front"]["pixel_rgb_hsv_diagnostic"][
                "continuous_green_chroma_score_0_1"
            ]
            for row in inlier_rows
        ]
        back_green = [
            row["back"]["pixel_rgb_hsv_diagnostic"]["continuous_green_chroma_score_0_1"]
            for row in inlier_rows
        ]
        front_planarity = [
            row["front"]["local_mesh_planarity"][
                "local_planarity_lambda_min_over_lambda_max"
            ]
            for row in inlier_rows
        ]
        back_planarity = [
            row["back"]["local_mesh_planarity"][
                "local_planarity_lambda_min_over_lambda_max"
            ]
            for row in inlier_rows
        ]
        audit_folds[str(fold)] = {
            "status": "audited_existing_transform_no_refit",
            "ransac_returned_mask_count_recorded_by_original_run": result[
                "fit_consensus_count"
            ],
            "ransac_returned_mask_group_names_recorded_by_original_run": result[
                "fit_consensus_groups"
            ],
            "stored_final_transform_threshold_rescore_count": rescored_count,
            "stored_final_transform_threshold_rescore_minus_returned_mask_count": rescored_count
            - result["fit_consensus_count"],
            "stored_final_transform_threshold_rescore_group_count": len(group_counts),
            "stored_final_transform_threshold_rescore_group_counts": dict(
                sorted(group_counts.items())
            ),
            "largest_group_fraction_of_final_transform_threshold_support": max(
                group_counts.values(), default=0
            )
            / len(inlier_rows)
            if inlier_rows
            else None,
            "held_out_residuals_by_image_pair_group": held_groups,
            "fit_consensus_image_only_green_chroma": {
                "front": _percentiles(front_green),
                "back": _percentiles(back_green),
                "classification": "continuous color descriptor only; no semantic label",
            },
            "fit_consensus_local_planarity_ratio": {
                "front": _percentiles(front_planarity),
                "back": _percentiles(back_planarity),
                "interpretation": "small lambda-min/lambda-max values describe locally sheet-like geometry but do not identify a physical plane or object/background class",
            },
        }
    consensus_rows = [row for row in selected if row["match_id"] in membership]
    consensus_sheet = (
        output_root / "background-audit" / "fit-consensus-contact-sheet.png"
    )
    _make_consensus_contact_sheet(consensus_rows, membership, consensus_sheet)
    after = _assert_sources_unchanged(manifest)
    audit = {
        "purpose": "Post-fit support composition audit and held-out per-group residual decomposition; reuses the four stored transforms and does not rerun RANSAC, refit, or alter evidence.",
        "frozen_manifest_sha256": expected_manifest_sha256,
        "source_hashes_before": before,
        "source_hashes_after": after,
        "protected_sources_unchanged": before == after,
        "stored_final_transform_threshold_support_match_union_count": len(
            consensus_rows
        ),
        "consensus_contact_sheet": str(consensus_sheet.relative_to(REPO)),
        "stored_final_transform_threshold_support_fold_membership": {
            key: value for key, value in sorted(membership.items())
        },
        "cross_fold_single_side_location_overlap": cross_fold_location_overlap(
            selected
        ),
        "folds": audit_folds,
        "semantic_classification": "uncertain; no automated robot/background class was assigned. Image-only contact sheets show green grid-like patches as well as colorful/printed-looking patches; this does not support a reliable claim that consensus is robot-only or mat-only.",
    }
    output_path = output_root / "postfit-support-audit.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(audit, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {"path": output_path, "sha256": sha256_file(output_path), "audit": audit}


def _make_consensus_contact_sheet(
    rows: list[dict], membership: dict[str, list[int]], output: Path
) -> None:
    ordered = sorted(rows, key=lambda row: row["match_id"])
    columns, tile_w, tile_h, crop_w = 4, 480, 112, 80
    sheet = Image.new(
        "RGB",
        (columns * tile_w, math.ceil(len(ordered) / columns) * tile_h),
        (32, 32, 32),
    )
    draw = ImageDraw.Draw(sheet)
    for index, row in enumerate(ordered):
        col, line = index % columns, index // columns
        x0, y0 = col * tile_w, line * tile_h
        for side_index, side in enumerate(("front", "back")):
            item = row[side]
            crop = Image.open(REPO / item["crop_reference"]).convert("RGB")
            sheet.paste(crop, (x0 + side_index * (crop_w + 2), y0))
        first_side = row["front"]
        text_x = x0 + (crop_w * 2) + 10
        draw.text((text_x, y0 + 2), row["match_id"][:58], fill=(245, 245, 245))
        draw.text(
            (text_x, y0 + 20),
            f"fit consensus folds={membership[row['match_id']]}",
            fill=(220, 220, 220),
        )
        draw.text((text_x, y0 + 38), row["pair_group"][:32], fill=(195, 195, 195))
        draw.text(
            (text_x, y0 + 56),
            f"green F/B={row['front']['pixel_rgb_hsv_diagnostic']['continuous_green_chroma_score_0_1']:.3f}/{row['back']['pixel_rgb_hsv_diagnostic']['continuous_green_chroma_score_0_1']:.3f}",
            fill=(195, 195, 195),
        )
        draw.text(
            (text_x, y0 + 74),
            f"planarity λmin/max={first_side['local_mesh_planarity']['local_planarity_lambda_min_over_lambda_max']:.4g}",
            fill=(195, 195, 195),
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(output, format="PNG", optimize=False)


def _load_expected_manifest(
    path: Path, expected_hash: str, expected_audit_hash: str
) -> tuple[dict, str]:
    if sha256_file(path) != expected_hash:
        raise ValueError("frozen correspondence manifest SHA-256 gate failed")
    manifest = json.loads(path.read_text(encoding="utf-8"))
    audit_path = REPO / manifest["pre_fit_image_only_background_audit"]["artifact"]
    if sha256_file(audit_path) != expected_audit_hash:
        raise ValueError("pre-fit background audit SHA-256 gate failed")
    if manifest["pre_fit_image_only_background_audit"]["sha256"] != expected_audit_hash:
        raise ValueError("manifest and supplied background audit hashes differ")
    estimator_rows_from_manifest(manifest)
    return manifest, expected_hash


def estimator_rows_from_manifest(manifest: dict) -> list[dict]:
    """Validate the frozen 96/92/4 split and return only stable deduplicated rows."""
    rows = manifest.get("correspondences")
    if not isinstance(rows, list):
        raise TypeError("frozen manifest has no correspondence list")
    bilateral = [row for row in rows if row.get("bilateral_mapping")]
    stable = [row for row in bilateral if row.get("primary_stable_bilateral")]
    secondary = [row for row in bilateral if not row.get("primary_stable_bilateral")]
    selected = [row for row in rows if row.get("estimator_selected")]
    expected = manifest.get("mapping", {})
    if (
        len(bilateral) != expected.get("bilateral_total")
        or len(stable) != 92
        or len(secondary) != 4
    ):
        raise ValueError("frozen bilateral/stability counts differ from #110 precommit")
    if len(selected) != manifest.get("deduplication", {}).get("estimator_rows_count"):
        raise ValueError("frozen estimator row count differs from deduplication record")
    stable_ids = {row["match_id"] for row in stable}
    if any(row["match_id"] not in stable_ids for row in selected):
        raise ValueError("unstable/secondary evidence entered primary estimator rows")
    keys = [_point_pair_key(row) for row in selected]
    if len(keys) != len(set(keys)):
        raise ValueError("frozen estimator rows contain duplicate 3D pairs")
    return sorted(selected, key=lambda row: (row["pair_group"], row["match_id"]))


def _assert_sources_unchanged(manifest: dict) -> dict:
    candidates = _source_candidates()
    actual = protected_source_hashes(candidates)
    expected = manifest["protected_source_hashes"]
    registration.verify_hashes(actual, expected)
    return actual


def evaluate_folds(
    rows: list[dict],
    *,
    front_extent: float,
    back_extent: float,
    normalization_extent: float,
) -> dict:
    if len(rows) < 3:
        raise ValueError("fewer than three frozen estimator correspondences")
    threshold = INLIER_RADIUS_FRACTION * normalization_extent
    fold_rows: dict[int, list[dict]] = {
        fold: [row for row in rows if row["pair_group_fold"] == fold]
        for fold in range(FOLD_COUNT)
    }
    folds = {}
    transforms = {}
    consensus_ids_by_fold = {}
    all_back = np.asarray([row["back_xyz"] for row in rows], dtype=float)
    all_front = np.asarray([row["front_xyz"] for row in rows], dtype=float)
    for heldout in range(FOLD_COUNT):
        fit = [
            row for fold, group in fold_rows.items() if fold != heldout for row in group
        ]
        test = fold_rows[heldout]
        fit_groups = sorted({row["pair_group"] for row in fit})
        test_groups = sorted({row["pair_group"] for row in test})
        result = {
            "held_out_fold": heldout,
            "fit_fold_ids": [fold for fold in range(FOLD_COUNT) if fold != heldout],
            "fit_count": len(fit),
            "fit_group_count": len(fit_groups),
            "fit_groups": fit_groups,
            "held_out_count": len(test),
            "held_out_group_count": len(test_groups),
            "held_out_groups": test_groups,
            "ransac_iterations": RANSAC_ITERATIONS,
            "ransac_seed": RANSAC_SEED,
        }
        if len(fit) < 3:
            result.update(status="insufficient_fit_correspondences")
            folds[str(heldout)] = result
            continue
        source = np.asarray([row["back_xyz"] for row in fit], dtype=float)
        target = np.asarray([row["front_xyz"] for row in fit], dtype=float)
        try:
            transform, inlier_mask = registration.ransac_sim3(
                source,
                target,
                threshold=threshold,
                iterations=RANSAC_ITERATIONS,
                seed=RANSAC_SEED,
                source_extent=back_extent,
                target_extent=front_extent,
            )
        except ValueError as exc:
            result.update(status="fit_failed", reason=str(exc))
            folds[str(heldout)] = result
            continue
        fit_residuals = registration.correspondence_residuals(
            source, target, transform, normalization_extent=normalization_extent
        )
        test_source = np.asarray(
            [row["back_xyz"] for row in test], dtype=float
        ).reshape(-1, 3)
        test_target = np.asarray(
            [row["front_xyz"] for row in test], dtype=float
        ).reshape(-1, 3)
        test_residuals = (
            registration.correspondence_residuals(
                test_source,
                test_target,
                transform,
                normalization_extent=normalization_extent,
            )
            if len(test)
            else np.asarray([], dtype=float)
        )
        inlier_rows = [
            row for row, is_inlier in zip(fit, inlier_mask, strict=True) if is_inlier
        ]
        all_support_mask = (
            np.linalg.norm(
                registration.sim3_apply(all_back, transform) - all_front, axis=1
            )
            <= threshold
        )
        consensus_ids = {
            row["match_id"]
            for row, flag in zip(rows, all_support_mask, strict=True)
            if flag
        }
        consensus_ids_by_fold[heldout] = consensus_ids
        groups = sorted({row["pair_group"] for row in inlier_rows})
        green_front = [
            row["front"]["pixel_rgb_hsv_diagnostic"][
                "continuous_green_chroma_score_0_1"
            ]
            for row in inlier_rows
        ]
        green_back = [
            row["back"]["pixel_rgb_hsv_diagnostic"]["continuous_green_chroma_score_0_1"]
            for row in inlier_rows
        ]
        result.update(
            status="estimated",
            fit_consensus_count=int(inlier_mask.sum()),
            fit_consensus_group_count=len(groups),
            fit_consensus_groups=groups,
            fit_consensus_residuals_normalized=_percentiles(fit_residuals[inlier_mask]),
            fit_all_residuals_normalized=_percentiles(fit_residuals),
            held_out_residuals_normalized=_percentiles(test_residuals),
            transform={
                "scale": float(transform["scale"]),
                "rotation": np.asarray(transform["rotation"]).tolist(),
                "translation": np.asarray(transform["translation"]).tolist(),
                "det_rotation": float(np.linalg.det(transform["rotation"])),
                "direction": "backside sparse-world -> main-front sparse-world",
            },
            consensus_spatial_support={
                "main_front": _spatial_support(
                    np.asarray([row["front_xyz"] for row in inlier_rows])
                ),
                "backside": _spatial_support(
                    np.asarray([row["back_xyz"] for row in inlier_rows])
                ),
            },
            consensus_image_only_green_chroma={
                "front": _percentiles(green_front),
                "back": _percentiles(green_back),
                "note": "continuous pixel-color diagnostic only; not semantic robot/background classification",
            },
            consensus_all_estimator_rows_at_threshold={
                "count": len(consensus_ids),
                "group_count": len(
                    {
                        row["pair_group"]
                        for row in rows
                        if row["match_id"] in consensus_ids
                    }
                ),
                "match_ids": sorted(consensus_ids),
            },
        )
        transforms[heldout] = transform
        folds[str(heldout)] = result
    reference = transforms.get(0)
    stability = {
        "reference_fold": 0,
        "pairwise_from_fold_0": {},
        "consensus_support_jaccard": {},
    }
    if reference is not None:
        for fold, transform in sorted(transforms.items()):
            stability["pairwise_from_fold_0"][str(fold)] = {
                "scale_ratio_minus_one": float(
                    transform["scale"] / reference["scale"] - 1.0
                ),
                "rotation_degrees": _rotation_delta_deg(
                    transform["rotation"], reference["rotation"]
                ),
                "translation_displacement_normalized_by_front_extent": float(
                    np.linalg.norm(
                        np.asarray(transform["translation"])
                        - np.asarray(reference["translation"])
                    )
                    / normalization_extent
                ),
            }
        for first in transforms:
            for second in transforms:
                if first < second:
                    stability["consensus_support_jaccard"][f"{first}:{second}"] = (
                        _jaccard(
                            consensus_ids_by_fold.get(first, set()),
                            consensus_ids_by_fold.get(second, set()),
                        )
                    )
        stability["max_abs_scale_ratio_minus_one"] = max(
            (
                abs(item["scale_ratio_minus_one"])
                for item in stability["pairwise_from_fold_0"].values()
            ),
            default=None,
        )
        stability["max_rotation_degrees"] = max(
            (
                item["rotation_degrees"]
                for item in stability["pairwise_from_fold_0"].values()
            ),
            default=None,
        )
        stability["max_translation_displacement_normalized"] = max(
            (
                item["translation_displacement_normalized_by_front_extent"]
                for item in stability["pairwise_from_fold_0"].values()
            ),
            default=None,
        )
    return {
        "fold_count": FOLD_COUNT,
        "fold_assignment": "int(SHA256(front_filename + '|' + back_filename)[:8], 16) % 4",
        "normalization_extent_main_front_mesh_1_99": normalization_extent,
        "inlier_radius_fraction": INLIER_RADIUS_FRACTION,
        "inlier_radius_candidate_units": threshold,
        "inlier_radius_semantics": "inherited estimator configuration, not physical/CAD accuracy threshold",
        "folds": folds,
        "transform_stability": stability,
        "estimated_fold_count": len(transforms),
        "primary_transform_fold_0": folds.get("0", {}).get("transform"),
    }


def compare_old_new(old_report: dict, new_eval: dict) -> dict:
    old = old_report["sim3_estimation"]
    old_folds = old["folds"]
    fold_summary = {}
    for fold, data in new_eval["folds"].items():
        fold_summary[fold] = {
            "fit_count": data.get("fit_count"),
            "fit_group_count": data.get("fit_group_count"),
            "consensus_count": data.get("fit_consensus_count"),
            "consensus_groups": data.get("fit_consensus_group_count"),
            "held_out_count": data.get("held_out_count"),
            "held_out_group_count": data.get("held_out_group_count"),
            "held_out_median": data.get("held_out_residuals_normalized", {}).get(
                "median"
            ),
            "held_out_p90": data.get("held_out_residuals_normalized", {}).get("p90"),
            "held_out_p95": data.get("held_out_residuals_normalized", {}).get("p95"),
            "old_#108": {
                "fit_count": old_folds[fold]["fit_unique_3d_pairs"],
                "fit_group_count": old_folds[fold]["fit_image_pair_groups"],
                "consensus_count": old_folds[fold]["ransac_inlier_count"],
                "held_out_count": old_folds[fold]["held_out_unique_3d_pairs"],
                "held_out_group_count": old_folds[fold]["held_out_image_pair_groups"],
                "held_out_median": old_folds[fold]["held_out_residuals"]["median"],
                "held_out_p90": old_folds[fold]["held_out_residuals"]["p90"],
                "held_out_p95": old_folds[fold]["held_out_residuals"]["p95"],
            },
        }
    return {
        "mapping_only_variable": "#108 nearest synthetic Point2D mapping vs #110 frozen per-view depth-aware mappings; same pair-group SHA fold rule and RANSAC settings",
        "old_#108": {
            "input_pairs": old_folds["0"]["fit_unique_3d_pairs"]
            + old_folds["0"]["held_out_unique_3d_pairs"],
            "image_pair_groups": old_report["point2d_mapping"][
                "image_pair_group_count"
            ],
            "primary_fold0_fit_pairs": old_folds["0"]["fit_unique_3d_pairs"],
            "primary_fold0_fit_groups": old_folds["0"]["fit_image_pair_groups"],
            "primary_fold0_consensus": old_folds["0"]["ransac_inlier_count"],
            "primary_fold0_held_out_pairs": old_folds["0"]["held_out_unique_3d_pairs"],
            "primary_fold0_held_out_groups": old_folds["0"][
                "held_out_image_pair_groups"
            ],
            "primary_fold0_held_out_residuals": old_folds["0"]["held_out_residuals"],
            "fold_consensus_counts": [
                old_folds[str(fold)]["ransac_inlier_count"]
                for fold in range(FOLD_COUNT)
            ],
            "fold_held_out_medians": [
                old_folds[str(fold)]["held_out_residuals"]["median"]
                for fold in range(FOLD_COUNT)
            ],
            "scales": [
                old_folds[str(fold)]["transform"]["scale"] for fold in range(FOLD_COUNT)
            ],
            "max_relative_scale_variation": old["transform_stability"][
                "max_abs_relative_scale_difference"
            ],
            "max_rotation_difference_degrees": old["transform_stability"][
                "max_rotation_difference_degrees"
            ],
            "max_translation_difference_normalized": old["transform_stability"][
                "max_translation_difference_normalized"
            ],
        },
        "folds": fold_summary,
        "new_depth_aware": {
            "input_stable_observations": 92,
            "bilateral_including_unstable_secondary": 96,
            "after_exact_duplicate_handling": sum(
                data.get("fit_count", 0) + data.get("held_out_count", 0)
                for data in new_eval["folds"].values()
            )
            // FOLD_COUNT,
            "image_pair_groups": len(
                {
                    group
                    for data in new_eval["folds"].values()
                    for group in data.get("fit_groups", [])
                    + data.get("held_out_groups", [])
                }
            ),
            "fold_consensus_counts": [
                new_eval["folds"].get(str(fold), {}).get("fit_consensus_count")
                for fold in range(FOLD_COUNT)
            ],
            "fold_held_out_medians": [
                new_eval["folds"]
                .get(str(fold), {})
                .get("held_out_residuals_normalized", {})
                .get("median")
                for fold in range(FOLD_COUNT)
            ],
            "scales": [
                new_eval["folds"].get(str(fold), {}).get("transform", {}).get("scale")
                for fold in range(FOLD_COUNT)
            ],
            "stability": new_eval["transform_stability"],
        },
    }


def write_accepted_registration_manifest(
    path: Path, report: dict, *, accepted: bool
) -> bool:
    """Enforce that failed diagnostics cannot emit an accepted transform manifest."""
    if not accepted:
        if path.exists():
            raise FileExistsError(
                "refusing to leave an accepted manifest for a failed registration"
            )
        return False
    if report.get("outcome") not in {"A", "B"} or not report.get(
        "registration_acceptance", {}
    ).get("accepted"):
        raise ValueError(
            "accepted manifest requires a passing registration evidence gate"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    return True


def apply_outcome_decision(report: dict, outcome: str, decision_basis: str) -> dict:
    """Persist the completed diagnostic classification in its machine report."""
    if outcome not in {"A", "B", "C", "D"}:
        raise ValueError(f"unsupported registration outcome: {outcome}")
    report["outcome"] = outcome
    report["registration_acceptance"] = {
        "accepted": outcome in {"A", "B"},
        "decision_basis": decision_basis,
    }
    return report


def run_frozen_registration(
    *,
    manifest_path: Path,
    expected_manifest_sha256: str,
    expected_background_sha256: str,
    output_root: Path = OUTPUT_ROOT,
) -> dict:
    manifest, _ = _load_expected_manifest(
        manifest_path, expected_manifest_sha256, expected_background_sha256
    )
    before = _assert_sources_unchanged(manifest)
    rows = estimator_rows_from_manifest(manifest)
    prior = json.loads(
        (REG_ROOT / "registration-analysis.json").read_text(encoding="utf-8")
    )
    extent_report = json.loads(ROBUST_EXTENT_REPORT.read_text(encoding="utf-8"))
    front_mesh_extent = float(
        extent_report["mesh"]["robust_geometry"]["percentile_1_99_diagonal"]
    )
    sparse_extents = {
        side: float(
            prior["candidate_models"][side]["robust_sparse_extent_arbitrary_units"]
        )
        for side in ("front", "back")
    }
    evaluation = evaluate_folds(
        rows,
        front_extent=sparse_extents["front"],
        back_extent=sparse_extents["back"],
        normalization_extent=front_mesh_extent,
    )
    old_new = compare_old_new(prior, evaluation)
    after = _assert_sources_unchanged(manifest)
    report = {
        "issue": 112,
        "frozen_manifest_path": str(manifest_path.relative_to(REPO)),
        "frozen_manifest_sha256": expected_manifest_sha256,
        "pre_fit_background_audit_sha256": expected_background_sha256,
        "protected_source_hashes_before": before,
        "protected_source_hashes_after": after,
        "protected_sources_unchanged": before == after,
        "input_counts": {
            "bilateral_matches_total": 96,
            "stable_primary_observations": 92,
            "unstable_secondary_excluded": 4,
            "estimator_unique_3d_pairs": len(rows),
            "qualifying_image_pair_groups": len({row["pair_group"] for row in rows}),
        },
        "deduplication": manifest["deduplication"],
        "registration_contract": manifest["registration_contract"],
        "sim3_estimation": evaluation,
        "comparison_with_108": old_new,
        "mesh_overlap_camera_validation_combined_renders": "not run unless registration passes all evidence gates",
        "physical_scale_or_cad_accuracy": "not measured",
    }
    apply_outcome_decision(
        report,
        "C",
        "Outcome C: depth-aware mapping improves #108 stability and held-out residuals, but group-dependent held-out behavior, cross-fold single-side 3D-location dependence, concentrated thin-plane support, and uncertain image-only background identity prevent defensible registration; no physical accuracy claim",
    )
    output_root.mkdir(parents=True, exist_ok=True)
    report_path = output_root / "depthaware-sim3-analysis.json"
    report_path.write_text(
        json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return {
        "report_path": report_path,
        "report_sha256": sha256_file(report_path),
        "report": report,
    }


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    freeze_parser = subparsers.add_parser("freeze")
    freeze_parser.add_argument("--manifest", type=Path, default=CORRESPONDENCE_PATH)
    run_parser = subparsers.add_parser("run-frozen")
    run_parser.add_argument("--manifest", type=Path, default=CORRESPONDENCE_PATH)
    run_parser.add_argument("--expected-manifest-sha256", required=True)
    run_parser.add_argument("--expected-background-sha256", required=True)
    audit_parser = subparsers.add_parser("audit-existing")
    audit_parser.add_argument("--manifest", type=Path, default=CORRESPONDENCE_PATH)
    audit_parser.add_argument(
        "--report", type=Path, default=OUTPUT_ROOT / "depthaware-sim3-analysis.json"
    )
    audit_parser.add_argument("--expected-manifest-sha256", required=True)
    audit_parser.add_argument("--expected-background-sha256", required=True)
    args = parser.parse_args()
    if args.command == "freeze":
        result = freeze_correspondences(manifest_path=args.manifest)
        print(
            json.dumps(
                {
                    key: str(value) if isinstance(value, Path) else value
                    for key, value in result.items()
                },
                indent=2,
                sort_keys=True,
            )
        )
    elif args.command == "run-frozen":
        result = run_frozen_registration(
            manifest_path=args.manifest,
            expected_manifest_sha256=args.expected_manifest_sha256,
            expected_background_sha256=args.expected_background_sha256,
        )
        print(
            json.dumps(
                {
                    "report_path": str(result["report_path"]),
                    "report_sha256": result["report_sha256"],
                },
                indent=2,
            )
        )
    else:
        result = write_postfit_support_audit(
            manifest_path=args.manifest,
            report_path=args.report,
            expected_manifest_sha256=args.expected_manifest_sha256,
            expected_background_sha256=args.expected_background_sha256,
        )
        print(
            json.dumps(
                {"path": str(result["path"]), "sha256": result["sha256"]}, indent=2
            )
        )


if __name__ == "__main__":
    _main()
