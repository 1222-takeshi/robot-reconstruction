#!/usr/bin/env python3
"""Read-only frame68–81 diagnosis of the #73 deterministic R116 model."""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from PIL import Image, ImageDraw

from scripts.analyze_colmap_view_graph import _image_pair
from scripts.validate_colmap_r116_geometry import (
    ROOT,
    align_sim3,
    camera_center,
    chronological,
    copy_handoff_db_wal,
    percentile,
    raw_file_hashes,
    read_model,
    reprojection_error,
    rotation,
    safe_sqlite_connect,
    semantic_recovery,
    sha256,
    timestamps,
    triangulation_angle,
    verify_sparse_hashes,
)

OUTPUT = Path("results/colmap/main-front/r116-local-pose-diagnostic-v1")
MODEL = ROOT / "single/replay-001/sparse/0"
COLMAP_BIN = Path("/home/mtake/.local/opt/colmap-4.0.1/install/bin/colmap")
LOCAL = tuple(range(68, 82))
PAIR_NUMBERS = tuple((number, number + 1) for number in range(68, 81))
CONFIG_NAMES = {
    0: "UNDEFINED",
    1: "DEGENERATE",
    2: "CALIBRATED",
    3: "UNCALIBRATED",
    4: "PLANAR",
    5: "PANORAMIC",
    6: "PLANAR_OR_PANORAMIC",
    7: "WATERMARK",
    8: "MULTIPLE",
    9: "CALIBRATED_RIG",
}
TRANSLATION_CONFIGS = {2, 3, 4, 9}
DIRECT_POSE_CONFIGS = {2, 9}
REGIONS = {
    "pre": set(range(68, 75)),
    "collapse": set(range(75, 79)),
    "post": set(range(79, 82)),
}


def frame_number(name: str) -> int:
    match = re.search(r"frame_(\d{6})_", Path(name).name)
    if not match:
        raise ValueError(f"not a canonical frame: {name}")
    return int(match.group(1))


def rotation_angle(matrix: np.ndarray) -> float:
    return float(np.degrees(np.arccos(np.clip((np.trace(matrix) - 1) / 2, -1, 1))))


def vector_angle(first: np.ndarray, second: np.ndarray) -> float:
    a, b = np.asarray(first, float), np.asarray(second, float)
    if min(np.linalg.norm(a), np.linalg.norm(b)) <= 1e-12:
        raise ValueError("translation direction is numerically undefined")
    return float(
        np.degrees(
            np.arccos(np.clip(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)), -1, 1))
        )
    )


def relative_pose(first: tuple, second: tuple) -> tuple[np.ndarray, np.ndarray]:
    """cam2_from_cam1 for COLMAP cam_from_world poses."""
    r1, r2 = rotation(first[:4]), rotation(second[:4])
    r21 = r2 @ r1.T
    return r21, np.asarray(second[4:], float) - r21 @ np.asarray(first[4:], float)


def pose_eligibility(config: int, has_stored_pose: bool) -> str:
    if config not in TRANSLATION_CONFIGS:
        return "ambiguous_or_nontranslation"
    if has_stored_pose and config in DIRECT_POSE_CONFIGS:
        return "stored_metric_relative_pose"
    if config == 3:
        return "intrinsics_conditioned_8point_E_from_verified_matches"
    if config == 2:
        return "essential_decomposition"
    return "planar_ambiguous_baseline"


def undistort_normalized(xy: np.ndarray, params: tuple) -> np.ndarray:
    """Invert SIMPLE_RADIAL pixel projection by fixed-point iteration."""
    focal, cx, cy, k = params
    distorted = (np.asarray(xy, float) - [cx, cy]) / focal
    result = distorted.copy()
    for _ in range(20):
        result = distorted / (1 + k * np.sum(result * result, axis=-1, keepdims=True))
    if not np.all(np.isfinite(result)):
        raise ValueError("nonfinite undistorted observation")
    return result


def sampson_px(
    x1: np.ndarray, x2: np.ndarray, essential: np.ndarray, focal: float
) -> np.ndarray:
    """Square-root normalized Sampson error, scaled by focal into approximate px."""
    h1 = np.column_stack((x1, np.ones(len(x1))))
    h2 = np.column_stack((x2, np.ones(len(x2))))
    l2 = (essential @ h1.T).T
    l1 = (essential.T @ h2.T).T
    denominator = np.sum(l1[:, :2] ** 2 + l2[:, :2] ** 2, axis=1)
    if np.any(denominator <= 1e-24):
        raise ValueError("degenerate epipolar lines")
    return focal * np.abs(np.sum(h2 * l2, axis=1)) / np.sqrt(denominator)


def skew(vector: np.ndarray) -> np.ndarray:
    x, y, z = vector
    return np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])


def triangulate_pair(
    x1: np.ndarray, x2: np.ndarray, r: np.ndarray, t: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    p1 = np.column_stack((np.eye(3), np.zeros(3)))
    p2 = np.column_stack((r, t))
    positive = np.zeros(len(x1), dtype=bool)
    depths = np.zeros((len(x1), 2))
    for index, (a, b) in enumerate(zip(x1, x2, strict=True)):
        rows = np.array(
            [
                a[0] * p1[2] - p1[0],
                a[1] * p1[2] - p1[1],
                b[0] * p2[2] - p2[0],
                b[1] * p2[2] - p2[1],
            ]
        )
        _, _, vt = np.linalg.svd(rows)
        if abs(vt[-1, 3]) <= 1e-12:
            continue
        xyz = vt[-1, :3] / vt[-1, 3]
        depths[index] = (xyz[2], (r @ xyz + t)[2])
        positive[index] = bool(np.all(depths[index] > 0))
    return positive, depths


def pose_from_essential(essential: np.ndarray, x1: np.ndarray, x2: np.ndarray) -> dict:
    """SVD decomposition; choose fourfold ambiguity by maximum positive-depth count."""
    u, singular, vt = np.linalg.svd(essential)
    if singular[1] <= 1e-12 or singular[0] / singular[1] > 1e5:
        raise ValueError("degenerate essential estimate")
    if np.linalg.det(u @ vt) < 0:
        u[:, -1] *= -1
    w = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]])
    candidates = []
    for base in (u @ w @ vt, u @ w.T @ vt):
        if np.linalg.det(base) < 0:
            base = -base
        for sign in (1, -1):
            direction = sign * u[:, 2]
            mask, _ = triangulate_pair(x1, x2, base, direction)
            candidates.append((int(mask.sum()), base, direction))
    candidates.sort(key=lambda item: -item[0])
    return {
        "rotation": candidates[0][1],
        "translation_direction": candidates[0][2],
        "cheirality_positive": candidates[0][0],
        "cheirality_second": candidates[1][0],
        "cheirality_total": len(x1),
    }


def fit_essential_undistorted(x1: np.ndarray, x2: np.ndarray) -> np.ndarray:
    """Eight-point essential fit using already verified, undistorted matches."""
    if x1.shape != x2.shape or x1.ndim != 2 or x1.shape[1] != 2 or len(x1) < 8:
        raise ValueError("at least eight paired undistorted observations required")

    def normalize(xy: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        center = np.mean(xy, axis=0)
        radius = float(np.mean(np.linalg.norm(xy - center, axis=1)))
        if radius <= 1e-12:
            raise ValueError("degenerate pairwise observation coverage")
        scale = np.sqrt(2) / radius
        transform = np.array(
            [[scale, 0, -scale * center[0]], [0, scale, -scale * center[1]], [0, 0, 1]]
        )
        homogeneous = np.column_stack((xy, np.ones(len(xy))))
        normalized = (transform @ homogeneous.T).T
        return normalized[:, :2], transform

    a, t1 = normalize(np.asarray(x1, float))
    b, t2 = normalize(np.asarray(x2, float))
    design = np.column_stack(
        (
            b[:, 0] * a[:, 0],
            b[:, 0] * a[:, 1],
            b[:, 0],
            b[:, 1] * a[:, 0],
            b[:, 1] * a[:, 1],
            b[:, 1],
            a[:, 0],
            a[:, 1],
            np.ones(len(a)),
        )
    )
    _, _, vt = np.linalg.svd(design, full_matrices=True)
    fundamental = t2.T @ vt[-1].reshape(3, 3) @ t1
    u, singular, vtf = np.linalg.svd(fundamental)
    if singular[1] <= 1e-12:
        raise ValueError("degenerate pairwise essential fit")
    equal = (singular[0] + singular[1]) / 2
    return u @ np.diag([equal, equal, 0]) @ vtf


def parse_converter_txt(path: Path) -> dict[str, tuple[int, np.ndarray]]:
    result = {}
    with path.open() as source:
        for line in source:
            if line.startswith("#") or not line.strip():
                continue
            fields = line.split()
            if len(fields) != 10:
                raise ValueError("unexpected COLMAP images.txt pose row")
            name = Path(fields[9]).name
            result[name] = (
                int(fields[0]),
                np.array([float(value) for value in fields[1:8]]),
            )
            next(source)  # potentially enormous POINTS2D row
    return result


def verify_independent_poses(images: dict, txt: Path) -> dict:
    converted = parse_converter_txt(txt)
    by_name = {image["name"]: (image_id, image) for image_id, image in images.items()}
    rows = []
    for number in (68, 70, 71, 75, 78, 79, 81):
        name = next(name for name in by_name if frame_number(name) == number)
        image_id, image = by_name[name]
        txt_id, pose = converted[name]
        parsed = np.asarray(image["pose"], float)
        if image_id != txt_id or not np.allclose(parsed, pose, rtol=0, atol=1e-12):
            raise ValueError("independent COLMAP pose paths disagree")
        qnorm = float(np.linalg.norm(pose[:4]))
        if abs(qnorm - 1) > 1e-6:
            raise ValueError("non-normalized COLMAP quaternion")
        rotation_delta = float(
            np.max(np.abs(rotation(parsed[:4]) - rotation(pose[:4])))
        )
        translation_delta = float(np.max(np.abs(parsed[4:] - pose[4:])))
        if rotation_delta > 1e-12 or translation_delta > 1e-12:
            raise ValueError("independent COLMAP rotation/translation paths disagree")
        center_a = camera_center(parsed)
        center_b = -rotation(pose[:4]).T @ pose[4:]
        if not np.allclose(center_a, center_b, rtol=0, atol=1e-11):
            raise ValueError("independent camera-center paths disagree")
        rows.append(
            {
                "frame": number,
                "image_id": image_id,
                "qnorm": qnorm,
                "center": center_a.tolist(),
                "pose_max_abs_delta": float(np.max(np.abs(parsed - pose))),
                "rotation_matrix_max_abs_delta": rotation_delta,
                "translation_max_abs_delta": translation_delta,
            }
        )
    relatives = []
    for first, second in ((70, 71), (78, 79)):
        first_name = next(name for name in by_name if frame_number(name) == first)
        second_name = next(name for name in by_name if frame_number(name) == second)
        binary_r, binary_t = relative_pose(
            by_name[first_name][1]["pose"], by_name[second_name][1]["pose"]
        )
        txt_r, txt_t = relative_pose(
            converted[first_name][1], converted[second_name][1]
        )
        if not np.allclose(binary_r, txt_r, rtol=0, atol=1e-12) or not np.allclose(
            binary_t, txt_t, rtol=0, atol=1e-12
        ):
            raise ValueError("independent relative pose paths disagree")
        relatives.append(
            {
                "first": first,
                "second": second,
                "rotation_deg": rotation_angle(binary_r),
                "rotation_matrix_max_abs_delta": float(
                    np.max(np.abs(binary_r - txt_r))
                ),
                "translation_max_abs_delta": float(np.max(np.abs(binary_t - txt_t))),
            }
        )
    return {
        "source": str(txt),
        "rows": rows,
        "relative_rows": relatives,
        "tolerance": 1e-12,
        "agrees": True,
    }


def track_spans(
    points: dict, images: dict, centers: dict[int, np.ndarray], params: tuple
) -> dict:
    groups = {
        name: {
            image_id
            for image_id, image in images.items()
            if frame_number(image["name"]) in frames
        }
        for name, frames in REGIONS.items()
    }
    counts = Counter()
    bridging = defaultdict(list)
    local_points = set()
    for point_id, point in points.items():
        members = {
            name
            for name, image_ids in groups.items()
            if any(image_id in image_ids for image_id, _ in point["track"])
        }
        if not members:
            continue
        local_points.add(point_id)
        label = "+".join(
            name for name in ("pre", "collapse", "post") if name in members
        )
        counts[label] += 1
        if len(members) >= 2:
            local_track = [
                (image_id, index)
                for image_id, index in point["track"]
                if any(image_id in ids for ids in groups.values())
            ]
            residuals = [
                reprojection_error(
                    params,
                    images[image_id]["pose"],
                    point["xyz"],
                    images[image_id]["observations"][index][:2],
                )
                for image_id, index in local_track
            ]
            angle = triangulation_angle(
                np.array([centers[image_id] for image_id, _ in point["track"]]),
                point["xyz"],
            )
            track_centers = np.array(
                [centers[image_id] for image_id, _ in point["track"]]
            )
            max_baseline = float(
                np.max(
                    np.linalg.norm(
                        track_centers[:, None] - track_centers[None, :], axis=2
                    )
                )
            )
            bridging[label].append(
                {
                    "id": point_id,
                    "track_length": len(point["track"]),
                    "region_observations": {
                        name: sum(image_id in image_ids for image_id, _ in local_track)
                        for name, image_ids in groups.items()
                    },
                    "median_residual_px": float(np.median(residuals)),
                    "max_viewing_angle_deg": angle,
                    "max_camera_baseline": max_baseline,
                }
            )
    all_labels = (
        "pre",
        "collapse",
        "post",
        "pre+collapse",
        "collapse+post",
        "pre+post",
        "pre+collapse+post",
    )
    return {
        "local_point_count": len(local_points),
        "counts": {label: counts[label] for label in all_labels},
        "bridging": {
            label: {
                "count": len(rows),
                "track_length": percentile(
                    [row["track_length"] for row in rows], (50, 90)
                )
                if rows
                else None,
                "median_residual_px": percentile(
                    [row["median_residual_px"] for row in rows], (50, 90)
                )
                if rows
                else None,
                "max_viewing_angle_deg": percentile(
                    [row["max_viewing_angle_deg"] for row in rows], (50, 90)
                )
                if rows
                else None,
                "max_camera_baseline": percentile(
                    [row["max_camera_baseline"] for row in rows], (50, 90)
                )
                if rows
                else None,
                "examples": rows[:10],
            }
            for label, rows in bridging.items()
        },
    }


def shared_track_connectivity(
    point_sets: dict[int, set[int]], numbers: tuple[int, ...]
) -> np.ndarray:
    return np.array(
        [
            [len(point_sets[first] & point_sets[second]) for second in numbers]
            for first in numbers
        ],
        dtype=int,
    )


def pair_id(first: int, second: int) -> int:
    a, b = sorted((first, second))
    return a * 2147483647 + b


def blob_matrix(blob: bytes | None, shape: tuple[int, int]) -> list | None:
    if blob is None:
        return None
    if len(blob) != 8 * shape[0] * shape[1]:
        raise ValueError("unexpected matrix blob size")
    return np.frombuffer(blob, dtype="<f8").reshape(shape).tolist()


def read_pair(
    connection,
    first_id: int,
    second_id: int,
    params: tuple,
    first_pose: tuple,
    second_pose: tuple,
    extent: float,
) -> dict:
    """Read a chronological pair; transpose stored F when DB ID order is reversed."""
    pid = pair_id(first_id, second_id)
    raw = connection.execute(
        "SELECT rows FROM matches WHERE pair_id=?", (pid,)
    ).fetchone()
    row = connection.execute(
        "SELECT rows,cols,data,config,F,E,H,qvec,tvec FROM two_view_geometries WHERE pair_id=?",
        (pid,),
    ).fetchone()
    if row is None:
        return {
            "raw_matches": raw[0] if raw else 0,
            "verified_inliers": 0,
            "config": None,
        }
    count, cols, data, config, f_blob, e_blob, h_blob, q_blob, t_blob = row
    if config not in CONFIG_NAMES or (
        count and (cols != 2 or len(data or b"") != count * 8)
    ):
        raise ValueError("invalid two-view geometry")
    result = {
        "raw_matches": raw[0] if raw else 0,
        "verified_inliers": count,
        "config": config,
        "config_name": CONFIG_NAMES[config],
        "pose_eligibility": pose_eligibility(config, q_blob is not None),
    }
    f = np.asarray(blob_matrix(f_blob, (3, 3))) if f_blob is not None else None
    e = np.asarray(blob_matrix(e_blob, (3, 3))) if e_blob is not None else None
    h = blob_matrix(h_blob, (3, 3))
    if first_id > second_id:
        if f is not None:
            f = f.T
        if e is not None:
            e = e.T
    result.update(
        {
            "F": f.tolist() if f is not None else None,
            "E": e.tolist() if e is not None else None,
            "H_stored": h,
            "stored_qvec": np.frombuffer(q_blob, dtype="<f8").tolist()
            if q_blob is not None
            else None,
            "stored_tvec": np.frombuffer(t_blob, dtype="<f8").tolist()
            if t_blob is not None
            else None,
            "stored_triangulation_angle": None,
        }
    )
    if count == 0:
        return result
    pairs = np.frombuffer(data, dtype="<u4").reshape(count, 2)
    if first_id > second_id:
        pairs = pairs[:, ::-1]
    observations = []
    for image_id, indexes in ((first_id, pairs[:, 0]), (second_id, pairs[:, 1])):
        row_k = connection.execute(
            "SELECT rows,cols,data FROM keypoints WHERE image_id=?", (image_id,)
        ).fetchone()
        if (
            row_k is None
            or row_k[1] < 2
            or len(row_k[2]) != row_k[0] * row_k[1] * 4
            or np.any(indexes >= row_k[0])
        ):
            raise ValueError("invalid keypoint references")
        keypoints = np.frombuffer(row_k[2], dtype="<f4").reshape(row_k[0], row_k[1])
        observations.append(keypoints[indexes, :2].astype(float))
    xy1, xy2 = observations
    displacement = np.linalg.norm(xy2 - xy1, axis=1)
    direction = np.arctan2(xy2[:, 1] - xy1[:, 1], xy2[:, 0] - xy1[:, 0])
    cells1 = (
        np.clip((xy1[:, 0] / 2160 * 4).astype(int), 0, 3),
        np.clip((xy1[:, 1] / 3840 * 4).astype(int), 0, 3),
    )
    cells2 = (
        np.clip((xy2[:, 0] / 2160 * 4).astype(int), 0, 3),
        np.clip((xy2[:, 1] / 3840 * 4).astype(int), 0, 3),
    )
    result["image_motion"] = {
        "median_px": float(np.median(displacement)),
        "p90_px": float(np.percentile(displacement, 90)),
        "occupied_4x4_first": len(set(zip(*cells1, strict=True))),
        "occupied_4x4_second": len(set(zip(*cells2, strict=True))),
        "direction_resultant": float(abs(np.mean(np.exp(1j * direction)))),
        "direction_histogram_8_bins": np.histogram(
            direction, bins=np.linspace(-np.pi, np.pi, 9)
        )[0].tolist(),
        "median_dx_px": float(np.median(xy2[:, 0] - xy1[:, 0])),
        "median_dy_px": float(np.median(xy2[:, 1] - xy1[:, 1])),
    }
    u1, u2 = undistort_normalized(xy1, params), undistort_normalized(xy2, params)
    r_final, t_final = relative_pose(first_pose, second_pose)
    result["final_relative_rotation_deg"] = rotation_angle(r_final)
    result["final_baseline"] = float(np.linalg.norm(t_final))
    if np.linalg.norm(t_final) > 1e-7 * extent:
        final_error = sampson_px(u1, u2, skew(t_final) @ r_final, params[0])
        result["final_epipolar_sampson_px"] = percentile(final_error, (50, 90, 95))
    else:
        result["final_epipolar_sampson_px"] = None
        result["final_epipolar_unavailable_reason"] = (
            "near-zero reconstructed baseline; translation direction numerically unstable"
        )
    if f is not None and config in TRANSLATION_CONFIGS:
        result["db_F_raw_pixel_sampson_px"] = percentile(
            sampson_px(xy1, xy2, f, 1.0), (50, 90, 95)
        )
        if config == 3 and count >= 8:
            conditioned_e = fit_essential_undistorted(u1, u2)
            pair_error = sampson_px(u1, u2, conditioned_e, params[0])
            result["pairwise_epipolar_sampson_px"] = percentile(
                pair_error, (50, 90, 95)
            )
            candidate = pose_from_essential(conditioned_e, u1, u2)
            result["pairwise_pose_label"] = (
                "intrinsics-conditioned eight-point pose from undistorted verified matches"
            )
            result["pairwise_relative_rotation_deg"] = rotation_angle(
                candidate["rotation"]
            )
            result["rotation_disagreement_deg"] = rotation_angle(
                candidate["rotation"] @ r_final.T
            )
            result["cheirality"] = {
                key: candidate[key]
                for key in (
                    "cheirality_positive",
                    "cheirality_second",
                    "cheirality_total",
                )
            }
            if np.linalg.norm(t_final) > 1e-7 * extent:
                result["translation_direction_disagreement_deg"] = vector_angle(
                    candidate["translation_direction"], t_final
                )
            else:
                result["translation_direction_disagreement_deg"] = None
    if q_blob is not None and t_blob is not None and config in DIRECT_POSE_CONFIGS:
        stored_r = rotation(tuple(np.frombuffer(q_blob, dtype="<f8")))
        stored_t = np.frombuffer(t_blob, dtype="<f8")
        if first_id > second_id:
            stored_t = -stored_r.T @ stored_t
            stored_r = stored_r.T
        result["pairwise_pose_label"] = "stored COLMAP cam2_from_cam1"
        result["pairwise_relative_rotation_deg"] = rotation_angle(stored_r)
        result["rotation_disagreement_deg"] = rotation_angle(stored_r @ r_final.T)
        if np.linalg.norm(t_final) > 1e-7 * extent:
            result["translation_direction_disagreement_deg"] = vector_angle(
                stored_t, t_final
            )
    return result


def mapper_events(log: Path, ids: dict[int, int]) -> dict:
    text = log.read_text().splitlines()
    result = {}
    registration_lines = [
        index
        for index, line in enumerate(text)
        if re.search(r"Registering image #\d+\b", line)
    ]
    for number in LOCAL:
        image_id = ids[number]
        attempts = []
        failures = []
        successes = []
        for position, start in enumerate(registration_lines):
            if not re.search(rf"Registering image #{image_id}\b", text[start]):
                continue
            stop = (
                registration_lines[position + 1]
                if position + 1 < len(registration_lines)
                else len(text)
            )
            attempts.append(start + 1)
            failed = [
                index + 1
                for index in range(start + 1, stop)
                if "Could not register" in text[index]
            ]
            if failed:
                failures.extend(failed)
            else:
                successes.append(start + 1)
        result[number] = {
            "image_id": image_id,
            "first_attempt_line": attempts[0] if attempts else None,
            "success_line": successes[0] if successes else None,
            "attempts_logged": len(attempts),
            "failure_lines": failures,
        }
    result["global_ba_lines"] = [
        index + 1
        for index, line in enumerate(text)
        if "Global bundle adjustment" in line
        or "Retriangulation and Global bundle adjustment" in line
    ]
    result["local_ba_lines"] = [
        index + 1
        for index, line in enumerate(text)
        if "Local bundle adjustment" in line
    ]
    return result


def save_contact_sheet(output: Path, names: dict[int, str]) -> None:
    image_root = Path("datasets/prepared/main-front/photogrammetry-v1/frames")
    sheet = Image.new("RGB", (4 * 360, 4 * 660), "white")
    for index, number in enumerate(LOCAL):
        with Image.open(image_root / names[number]) as image:
            image.thumbnail((340, 600))
            tile = Image.new("RGB", (360, 660), "white")
            tile.paste(image, ((360 - image.width) // 2, 30))
            ImageDraw.Draw(tile).text((10, 8), f"frame{number}", fill="black")
        sheet.paste(tile, ((index % 4) * 360, (index // 4) * 660))
    sheet.save(output / "contact-sheet-frame68-81.png")


def save_plots(
    output: Path,
    frames: list[dict],
    pairs: list[dict],
    connectivity: np.ndarray,
    spans: dict,
) -> None:
    numbers = [row["frame"] for row in frames]
    centers = np.asarray([row["center"] for row in frames])
    fig, ax = plt.subplots(figsize=(8, 6))
    ax.plot(centers[:, 0], centers[:, 1], "-o")
    for number, center in zip(numbers, centers, strict=True):
        ax.annotate(str(number), center[:2])
    ax.set(xlabel="SfM X", ylabel="SfM Y", title="frame68–81 trajectory (top view)")
    fig.tight_layout()
    fig.savefig(output / "local-trajectory.png")
    plt.close(fig)
    time_by_number = {row["frame"]: row["timestamp_s"] for row in frames}
    x = [time_by_number[p["second"]] for p in pairs]
    specs = [
        (
            "relative-rotation.png",
            "rotation deg",
            [
                (
                    p.get("final_relative_rotation_deg", np.nan),
                    p.get("pairwise_relative_rotation_deg", np.nan),
                )
                for p in pairs
            ],
            ("final R116", "pairwise conditioned"),
        ),
        (
            "translation-disagreement.png",
            "translation direction disagreement deg",
            [
                (
                    np.nan
                    if p.get("translation_direction_disagreement_deg") is None
                    else p["translation_direction_disagreement_deg"],
                )
                for p in pairs
            ],
            ("available pairs",),
        ),
        (
            "verified-matches.png",
            "verified inliers",
            [(p["verified_inliers"],) for p in pairs],
            ("verified",),
        ),
        (
            "triangulation-angle.png",
            "median max viewing-ray angle deg",
            [(row["triangulation_median_deg"],) for row in frames],
            ("per image",),
        ),
    ]
    for filename, ylabel, values, labels in specs:
        fig, ax = plt.subplots(figsize=(8, 4))
        for column, label in enumerate(labels):
            axis_x = numbers if filename == "triangulation-angle.png" else x
            ax.plot(axis_x, [row[column] for row in values], "-o", label=label)
        ax.set(
            xlabel="source timestamp (s)"
            if filename != "triangulation-angle.png"
            else "frame",
            ylabel=ylabel,
        )
        if len(labels) > 1:
            ax.legend()
        fig.tight_layout()
        fig.savefig(output / filename)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(7, 6))
    image = ax.imshow(connectivity, cmap="viridis")
    ax.set_xticks(range(len(numbers)), numbers, rotation=90)
    ax.set_yticks(range(len(numbers)), numbers)
    fig.colorbar(image, ax=ax, label="shared Point3D")
    fig.tight_layout()
    fig.savefig(output / "shared-track-connectivity.png")
    plt.close(fig)
    fig, ax = plt.subplots(figsize=(10, 4))
    labels = list(spans["counts"])
    ax.bar(labels, list(spans["counts"].values()))
    ax.tick_params(axis="x", labelrotation=45)
    fig.tight_layout()
    fig.savefig(output / "track-span-counts.png")
    plt.close(fig)


def run(output: Path = OUTPUT) -> dict:
    if (output / "analysis.json").exists():
        raise ValueError("local diagnostic already exists")
    output.mkdir(parents=True, exist_ok=True)
    reference = json.loads((ROOT / "source/capture-B-reference.json").read_text())
    raw = Path(reference["source"])
    before = raw_file_hashes(raw)
    if any(
        before[name] != reference["expected_hashes"][name]
        for name in ("database.db", "database.db-wal")
    ):
        raise ValueError("raw DB/WAL differs from historical #67 evidence")
    if (
        before["database.db-shm"]
        != "1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd"
    ):
        raise ValueError("incident SHM changed")
    sparse_hashes = verify_sparse_hashes(MODEL)
    if sha256(COLMAP_BIN) != reference["colmap_sha256"]:
        raise ValueError("COLMAP 4.0.1 binary differs from #73 environment")
    semantic = semantic_recovery(output, reference)
    cameras, images, points = read_model(MODEL)
    params = next(iter(cameras.values()))[3]
    txt = output / "colmap-txt/images.txt"
    if not txt.exists():
        txt.parent.mkdir(parents=True, exist_ok=False)
        subprocess.run(
            [
                str(COLMAP_BIN),
                "model_converter",
                "--input_path",
                str(MODEL),
                "--output_path",
                str(txt.parent),
                "--output_type",
                "TXT",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    independent = verify_independent_poses(images, txt)
    if not independent["agrees"]:
        raise ValueError("pose convention verification failed")
    times, _ = timestamps(
        Path("configs/selections/main-front-v1.json"),
        Path("configs/main-front-frontier-chain-v4.json"),
    )
    by_number = {
        frame_number(image["name"]): (image_id, image)
        for image_id, image in images.items()
        if frame_number(image["name"]) in LOCAL
    }
    if set(by_number) != set(LOCAL):
        raise ValueError("local registered membership differs")
    ordered = chronological({by_number[n][1]["name"] for n in LOCAL}, times)
    if [frame_number(name) for name in ordered] != list(LOCAL):
        raise ValueError("unexpected local timestamp order")
    centers = {
        image_id: camera_center(image["pose"]) for image_id, image in images.items()
    }
    scene_centers = np.array(list(centers.values()))
    extent = float(
        np.linalg.norm(
            np.percentile(scene_centers, 99, axis=0)
            - np.percentile(scene_centers, 1, axis=0)
        )
    )
    frame_rows = []
    local_sets = {}
    for number in LOCAL:
        image_id, image = by_number[number]
        observations = [
            (index, obs)
            for index, obs in enumerate(image["observations"])
            if obs[2] != 2**64 - 1
        ]
        errors = [
            reprojection_error(params, image["pose"], points[obs[2]]["xyz"], obs[:2])
            for _, obs in observations
        ]
        angles = [
            triangulation_angle(
                np.array([centers[other] for other, _ in points[obs[2]]["track"]]),
                points[obs[2]]["xyz"],
            )
            for _, obs in observations
        ]
        local_sets[number] = {obs[2] for _, obs in observations}
        frame_rows.append(
            {
                "frame": number,
                "image_id": image_id,
                "name": Path(image["name"]).name,
                "timestamp_s": times[image["name"]],
                "registered": True,
                "center": centers[image_id].tolist(),
                "qvec_wxyz": list(image["pose"][:4]),
                "tvec": list(image["pose"][4:]),
                "observations": len(observations),
                "unique_point3d": len(local_sets[number]),
                "median_reprojection_px": float(np.median(errors)),
                "p95_reprojection_px": float(np.percentile(errors, 95)),
                "triangulation_median_deg": float(np.median(angles)),
                "triangulation_p10_deg": float(np.percentile(angles, 10)),
            }
        )
    spans = track_spans(points, images, centers, params)
    connectivity = shared_track_connectivity(local_sets, LOCAL)
    with tempfile.TemporaryDirectory(prefix="sqlite-local-", dir=output) as temp:
        db = copy_handoff_db_wal(raw, Path(temp) / "B", reference["expected_hashes"])
        with closing(safe_sqlite_connect(db)) as connection:
            db_ids = {
                Path(name).name: image_id
                for image_id, name in connection.execute(
                    "SELECT image_id,name FROM images"
                )
            }
            pairs = []
            for first, second in PAIR_NUMBERS:
                first_id, first_image = by_number[first]
                second_id, second_image = by_number[second]
                if (
                    db_ids[Path(first_image["name"]).name] != first_id
                    or db_ids[Path(second_image["name"]).name] != second_id
                ):
                    raise ValueError("DB/model image ID differs")
                row = read_pair(
                    connection,
                    first_id,
                    second_id,
                    params,
                    first_image["pose"],
                    second_image["pose"],
                    extent,
                )
                row.update(
                    {
                        "first": first,
                        "second": second,
                        "first_id": first_id,
                        "second_id": second_id,
                    }
                )
                pairs.append(row)
            verified_neighbors = {}
            image_to_number = {
                image_id: number for number, (image_id, _) in by_number.items()
            }
            for pid, count, config in connection.execute(
                "SELECT pair_id,rows,config FROM two_view_geometries WHERE rows>0"
            ):
                a, b = _image_pair(pid)
                for image_id, other in ((a, b), (b, a)):
                    if image_id not in image_to_number or other not in images:
                        continue
                    number = image_to_number[image_id]
                    verified_neighbors[number, other] = (count, config)
    if raw_file_hashes(raw) != before or verify_sparse_hashes(MODEL) != sparse_hashes:
        raise ValueError("source artifact changed during local diagnosis")
    neighbor_rows = defaultdict(list)
    point_sets = {
        image_id: {obs[2] for obs in image["observations"] if obs[2] != 2**64 - 1}
        for image_id, image in images.items()
    }
    for number, (image_id, _) in by_number.items():
        for other_id, other in images.items():
            if other_id == image_id:
                continue
            shared = local_sets[number] & point_sets[other_id]
            verified, config = verified_neighbors.get((number, other_id), (0, None))
            if not shared and not verified:
                continue
            angles = [
                triangulation_angle(
                    np.array([centers[image_id], centers[other_id]]),
                    points[point_id]["xyz"],
                )
                for point_id in shared
            ]
            neighbor_rows[number].append(
                {
                    "neighbor": frame_number(other["name"]),
                    "neighbor_name": Path(other["name"]).name,
                    "verified_inliers": verified,
                    "config": config,
                    "shared_point3d": len(shared),
                    "shared_ray_angle_median_deg": float(np.median(angles))
                    if angles
                    else None,
                    "shared_ray_angle_max_deg": max(angles) if angles else None,
                }
            )
    neighbors = {
        str(number): {
            "by_verified": sorted(
                neighbor_rows[number], key=lambda r: -r["verified_inliers"]
            )[:5],
            "by_shared_tracks": sorted(
                neighbor_rows[number], key=lambda r: -r["shared_point3d"]
            )[:5],
        }
        for number in LOCAL
    }
    ids = {number: by_number[number][0] for number in LOCAL}
    mapper = mapper_events(ROOT / "single/replay-001/mapper.log", ids)
    auto = {}
    reference_names = {image["name"]: image for image in images.values()}
    ordered_names = sorted(reference_names)
    target = np.array(
        [camera_center(reference_names[name]["pose"]) for name in ordered_names]
    )
    for index in (1, 2, 3, 5, 7, 8, 9, 10):
        _, auto_images, _ = read_model(ROOT / f"auto/replay-{index:03d}/sparse/0")
        auto_names = {image["name"]: image for image in auto_images.values()}
        source = np.array(
            [camera_center(auto_names[name]["pose"]) for name in ordered_names]
        )
        _, world_rotation, _, aligned = align_sim3(source, target)
        aligned_by_name = dict(zip(ordered_names, aligned, strict=True))
        collapse = np.array(
            [aligned_by_name[by_number[number][1]["name"]] for number in range(75, 79)]
        )
        auto[str(index)] = {
            "aligned_collapse_diameter_fraction": float(
                np.max(np.linalg.norm(collapse[:, None] - collapse[None, :], axis=2))
                / extent
            ),
            "aligned_local_center_delta_fraction": {},
            "aligned_local_rotation_delta_deg": {},
            "local_steps": [],
        }
        for number in LOCAL:
            name = by_number[number][1]["name"]
            final_center = centers[by_number[number][0]]
            auto[str(index)]["aligned_local_center_delta_fraction"][str(number)] = (
                float(np.linalg.norm(aligned_by_name[name] - final_center) / extent)
            )
            ref_world = rotation(by_number[number][1]["pose"][:4]).T
            other_world = world_rotation @ rotation(auto_names[name]["pose"][:4]).T
            auto[str(index)]["aligned_local_rotation_delta_deg"][str(number)] = (
                rotation_angle(ref_world @ other_world.T)
            )
        for first, second in PAIR_NUMBERS:
            first_name = by_number[first][1]["name"]
            second_name = by_number[second][1]["name"]
            first_pose = auto_names[first_name]["pose"]
            second_pose = auto_names[second_name]["pose"]
            auto[str(index)]["local_steps"].append(
                {
                    "first": first,
                    "second": second,
                    "rotation_deg": rotation_angle(
                        relative_pose(first_pose, second_pose)[0]
                    ),
                    "aligned_center_step_fraction": float(
                        np.linalg.norm(
                            aligned_by_name[second_name] - aligned_by_name[first_name]
                        )
                        / extent
                    ),
                }
            )
    auto_summary = {
        "collapse_count_numerically_near_zero": sum(
            row["aligned_collapse_diameter_fraction"] < 1e-7 for row in auto.values()
        ),
        "collapse_diameter_fraction": percentile(
            [row["aligned_collapse_diameter_fraction"] for row in auto.values()],
            (0, 50, 100),
        ),
        "local_frame_dispersion": {
            str(number): {
                "center_delta_fraction": percentile(
                    [
                        row["aligned_local_center_delta_fraction"][str(number)]
                        for row in auto.values()
                    ],
                    (50, 95),
                ),
                "orientation_delta_deg": percentile(
                    [
                        row["aligned_local_rotation_delta_deg"][str(number)]
                        for row in auto.values()
                    ],
                    (50, 95),
                ),
            }
            for number in LOCAL
        },
    }
    names = {number: Path(by_number[number][1]["name"]).name for number in LOCAL}
    save_contact_sheet(output, names)
    save_plots(output, frame_rows, pairs, connectivity, spans)
    result = {
        "provenance": {
            "representative": str(MODEL),
            "sparse_sha256": sparse_hashes,
            "capture_b_sha256_before_after": before,
            "database_source": semantic["source"],
            "model_converter_txt": str(txt),
            "colmap_binary_sha256": sha256(COLMAP_BIN),
            "model_converter_command": (
                f"{COLMAP_BIN} model_converter --input_path {MODEL} "
                f"--output_path {output / 'colmap-txt'} --output_type TXT"
            ),
        },
        "pose_convention": independent,
        "frames": frame_rows,
        "pairs": pairs,
        "track_spans": spans,
        "shared_track_matrix": connectivity.tolist(),
        "neighbors": neighbors,
        "mapper_chronology": mapper,
        "auto_secondary": auto,
        "auto_summary": auto_summary,
        "trajectory_extent": extent,
        "artifacts": [str(path) for path in sorted(output.iterdir())],
    }
    (output / "analysis.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    result = run()
    print(
        json.dumps(
            {
                "pose_convention_agrees": result["pose_convention"]["agrees"],
                "track_spans": result["track_spans"]["counts"],
                "pair_count": len(result["pairs"]),
            },
            indent=2,
        )
    )
