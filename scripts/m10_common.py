"""Shared M10 bake-off conventions: config, identity, poses, ROI, view tiers.

Canonical poses are native ARKit `camera_transform` values (row-major,
camera-to-world, camera +X right / +Y up / looking along -Z, world +Y up,
meters). Conversions to other conventions exist only as explicit helpers for
method adapters; nothing here rewrites canonical data.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "m10-bakeoff-v1.json"
FROZEN_PATH = ROOT / "configs" / "m10-frozen-inputs-v1.json"
SCALE_CLASSES = (
    "METRIC_NATIVE",
    "METRIC_PRIOR_ASSISTED",
    "ARBITRARY_SCALE",
    "UNKNOWN",
)
ARKIT_TO_OPENCV_CAMERA = np.diag([1.0, -1.0, -1.0, 1.0])


class ContractError(ValueError):
    """Input violates the frozen M10 contract."""


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def dump_json(value: object) -> str:
    """Deterministic JSON text (sorted keys, fixed indent, trailing newline)."""
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def load_json(path: Path) -> dict:
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)


def load_config(path: Path | None = None) -> dict:
    config = load_json(path or CONFIG_PATH)
    if config.get("version") != "m10-bakeoff-v1":
        raise ContractError(f"unsupported config version {config.get('version')!r}")
    return config


def capture_by_identity(config: dict, session_uuid: str, digest: str) -> str:
    """Return the capture key whose frozen identity matches exactly."""
    for key, capture in config["captures"].items():
        if capture["session_uuid"] == session_uuid:
            if capture["package_digest_sha256"] != digest:
                raise ContractError(
                    f"{key}: package digest {digest} differs from frozen "
                    f"{capture['package_digest_sha256']}"
                )
            return key
    raise ContractError(f"session {session_uuid} is not a frozen M10 capture")


# --- poses -----------------------------------------------------------------


def as_matrix(rows: object) -> np.ndarray:
    matrix = np.asarray(rows, dtype=np.float64)
    if matrix.shape != (4, 4) or not np.all(np.isfinite(matrix)):
        raise ContractError("pose must be a finite 4x4 row-major matrix")
    return matrix


def arkit_c2w_to_opencv_c2w(c2w: np.ndarray) -> np.ndarray:
    """ARKit camera (+Y up, -Z forward) to OpenCV/COLMAP (+Y down, +Z forward)."""
    return as_matrix(c2w) @ ARKIT_TO_OPENCV_CAMERA


def opencv_c2w_to_arkit_c2w(c2w: np.ndarray) -> np.ndarray:
    return as_matrix(c2w) @ ARKIT_TO_OPENCV_CAMERA


def invert_rigid(c2w: np.ndarray) -> np.ndarray:
    matrix = as_matrix(c2w)
    rotation, translation = matrix[:3, :3], matrix[:3, 3]
    inverse = np.eye(4)
    inverse[:3, :3] = rotation.T
    inverse[:3, 3] = -rotation.T @ translation
    return inverse


def camera_centers_and_axes(transforms: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Camera centers and unit optical axes (ARKit cameras look along -Z)."""
    return transforms[:, :3, 3], -transforms[:, :3, 2]


def axis_convergence_point(centers: np.ndarray, axes: np.ndarray) -> np.ndarray:
    """Least-squares point closest to every optical-axis ray (pose-only)."""
    normal = np.zeros((3, 3))
    rhs = np.zeros(3)
    for center, axis in zip(centers, axes, strict=True):
        projector = np.eye(3) - np.outer(axis, axis)
        normal += projector
        rhs += projector @ center
    if np.linalg.cond(normal) > 1e8:
        raise ContractError("optical axes are degenerate (parallel); no convergence")
    return np.linalg.solve(normal, rhs)


def similarity_fit(
    source: np.ndarray, target: np.ndarray, *, with_scale: bool
) -> tuple[float, np.ndarray, np.ndarray, float]:
    """Umeyama fit target ~= s R source + t; returns (s, R, t, rms residual)."""
    if source.shape != target.shape or source.shape[0] < 3:
        raise ContractError("similarity fit needs >= 3 paired camera centers")
    mean_s, mean_t = source.mean(axis=0), target.mean(axis=0)
    src, dst = source - mean_s, target - mean_t
    variance = float((src**2).sum() / len(src))
    if variance <= 1e-12:
        raise ContractError("source camera centers are degenerate")
    spread = np.linalg.svd(src, compute_uv=False)
    if spread[1] / spread[0] < 1e-3:
        raise ContractError("camera centers are collinear; rotation undetermined")
    u, singular, vt = np.linalg.svd(dst.T @ src / len(src))
    sign = np.eye(3)
    if np.linalg.det(u) * np.linalg.det(vt) < 0:
        sign[2, 2] = -1.0
    rotation = u @ sign @ vt
    scale = float(np.trace(np.diag(singular) @ sign) / variance) if with_scale else 1.0
    translation = mean_t - scale * rotation @ mean_s
    fitted = scale * source @ rotation.T + translation
    rms = float(np.sqrt(((fitted - target) ** 2).sum(axis=1).mean()))
    return scale, rotation, translation, rms


def backproject(
    depth: np.ndarray, k_rgb: np.ndarray, rgb_size: tuple[int, int], c2w: np.ndarray
) -> np.ndarray:
    """Depth pixels to ARKit world points (docs/iphone-capture.md formula).

    K is scaled from RGB to depth resolution; pixel centres are (col + 0.5,
    row + 0.5); depth is z-depth along the optical axis in meters.
    """
    height, width = depth.shape
    sx, sy = width / rgb_size[0], height / rgb_size[1]
    fx, fy = k_rgb[0, 0] * sx, k_rgb[1, 1] * sy
    cx, cy = k_rgb[0, 2] * sx, k_rgb[1, 2] * sy
    rows, cols = np.mgrid[0:height, 0:width]
    z = depth.astype(np.float64)
    x = (cols + 0.5 - cx) / fx * z
    y = (rows + 0.5 - cy) / fy * z
    camera = np.stack([x, -y, -z, np.ones_like(z)], axis=-1).reshape(-1, 4)
    return (camera @ as_matrix(c2w).T)[:, :3]


# --- ROI ---------------------------------------------------------------------


def roi_masks(points: np.ndarray, roi: dict) -> tuple[np.ndarray, np.ndarray]:
    """(inside cylinder ROI, robot band above the support exclusion)."""
    center = roi["axis_xz_m"]
    radial = np.hypot(points[:, 0] - center[0], points[:, 2] - center[1])
    height = points[:, 1] - roi["support_y_m"]
    inside = (
        (radial <= roi["radius_m"])
        & (height >= -roi["below_support_m"])
        & (height <= roi["above_support_m"])
    )
    robot = inside & (height > roi["support_exclusion_m"])
    return inside, robot


# --- view selection ----------------------------------------------------------


def eligible_frames(frames: list[dict], target: np.ndarray) -> list[int]:
    """Normal-tracking frames whose image contains the convergence point."""
    eligible = []
    for record in frames:
        if record["tracking"]["state"] != "normal":
            continue
        camera = invert_rigid(as_matrix(record["camera_transform"])) @ np.append(
            target, 1.0
        )
        if camera[2] >= 0:  # ARKit cameras look along -Z
            continue
        k = np.asarray(record["camera_intrinsics"], dtype=np.float64)
        u = k[0, 0] * camera[0] / -camera[2] + k[0, 2]
        v = k[1, 1] * -camera[1] / -camera[2] + k[1, 2]
        if 0 <= u < record["rgb"]["width"] and 0 <= v < record["rgb"]["height"]:
            eligible.append(record["frame_index"])
    return eligible


def farthest_view_order(directions: np.ndarray, count: int) -> list[int]:
    """Greedy farthest-point order on unit view directions (row positions).

    Starts at row 0; ties resolve to the lowest row, so the order is fully
    determined by the poses. Prefixes form nested tiers.
    """
    count = min(count, len(directions))
    order = [0]
    nearest = np.arccos(np.clip(directions @ directions[0], -1.0, 1.0))
    while len(order) < count:
        nxt = int(np.argmax(nearest))  # argmax returns the first maximum
        order.append(nxt)
        angle = np.arccos(np.clip(directions @ directions[nxt], -1.0, 1.0))
        nearest = np.minimum(nearest, angle)
    return order


def coverage_stats(directions: np.ndarray, chosen: list[int]) -> dict:
    """Angular distance (deg) from every candidate view to the nearest chosen."""
    cosine = np.clip(directions @ directions[chosen].T, -1.0, 1.0)
    nearest = np.degrees(np.arccos(cosine.max(axis=1)))
    return {
        "max_gap_deg": round(float(nearest.max()), 3),
        "median_gap_deg": round(float(np.median(nearest)), 3),
    }


def select_view_tiers(frames: list[dict], tiers: dict) -> dict:
    normal = [f for f in frames if f["tracking"]["state"] == "normal"]
    transforms = np.stack([as_matrix(f["camera_transform"]) for f in normal])
    centers, axes = camera_centers_and_axes(transforms)
    target = axis_convergence_point(centers, axes)
    eligible = eligible_frames(frames, target)
    if not eligible:
        raise ContractError("no frame sees the pose convergence point")
    offsets = centers[eligible] - target
    directions = offsets / np.linalg.norm(offsets, axis=1, keepdims=True)
    sized = {name: size for name, size in tiers.items() if size is not None}
    order = farthest_view_order(directions, max(sized.values()))
    result = {
        "convergence_point_m": [round(float(x), 6) for x in target],
        "eligible_frame_count": len(eligible),
        "fps_order": [eligible[i] for i in order],
        "tiers": {},
    }
    for name, size in tiers.items():
        if size is None:
            # every saved frame; coverage is measured over eligible frames only
            indices = [f["frame_index"] for f in frames]
            stats = coverage_stats(directions, list(range(len(eligible))))
        else:
            if size > len(order):
                raise ContractError(f"tier {name} needs {size} eligible frames")
            indices = sorted(eligible[i] for i in order[:size])
            stats = coverage_stats(directions, order[:size])
            uniform = np.linspace(0, len(eligible) - 1, size).round().astype(int)
            stats["uniform_time_reference"] = coverage_stats(
                directions, sorted(set(uniform.tolist()))
            )
        result["tiers"][name] = {"frame_indices": indices, "coverage": stats}
    return result


def check_tier_indices(frozen: dict, capture: str, tier: str, indices: list) -> None:
    """Reject inputs that are not exactly one frozen tier of one capture."""
    captures = frozen["captures"]
    if capture not in captures:
        raise ContractError(f"unknown capture {capture!r}")
    tiers = captures[capture]["view_selection"]["tiers"]
    if tier not in tiers:
        raise ContractError(f"unknown tier {tier!r}")
    if list(indices) != tiers[tier]["frame_indices"]:
        raise ContractError(
            f"{capture}/{tier}: frame indices differ from the frozen tier "
            "(custom subsets and cross-capture inputs are not allowed)"
        )


def finite_round(value: float, digits: int = 6) -> float | None:
    return round(float(value), digits) if math.isfinite(value) else None
