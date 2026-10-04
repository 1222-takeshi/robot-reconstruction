#!/usr/bin/env python3
"""M10 common candidate contract, geometry metrics, renders and gate summary.

`evaluate` validates one candidate manifest (m10-candidate-v1) against the
frozen inputs, places its geometry in the capture's ARKit evaluation frame
using only camera poses, applies the frozen ROI, normalizes density (mesh
surface sampling, 5 mm voxels) and writes a deterministic result JSON plus
fixed-view renders. `summarize` tabulates results per capture and tier.
Unavailable values stay `{"unavailable": reason}`; nothing is fabricated, and
arbitrary-scale candidates keep that class (no physical-accuracy claim).
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path, PurePosixPath

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import m10_common as common

CONTRACT_VERSION = "m10-candidate-v1"
RESULT_VERSION = "m10-result-v1"
STATUSES = ("COMPLETED", "FAILED", "OOM", "TIMEOUT")
FRAMES = ("ARKIT_WORLD", "CANDIDATE_LOCAL")
ARTIFACTS = ("camera_poses", "sparse_points", "dense_points", "mesh", "logs")
GEOMETRY_PRIORITY = ("dense_points", "mesh", "sparse_points")
RUNTIME = ("wall_clock_s", "gpu_time_s", "peak_vram_mb", "peak_cpu_ram_mb")
REQUIRED = (
    "contract_version",
    "candidate_id",
    "method",
    "model",
    "capture",
    "input",
    "command",
    "seed",
    "environment",
    "status",
    "scale_class",
    "coordinate_frame",
    "runtime",
    "artifacts",
    "registered_frame_indices",
    "notes",
)
PLY_TYPES = {
    "char": "i1",
    "uchar": "u1",
    "short": "i2",
    "ushort": "u2",
    "int": "i4",
    "uint": "u4",
    "float": "f4",
    "double": "f8",
    "int8": "i1",
    "uint8": "u1",
    "int16": "i2",
    "uint16": "u2",
    "int32": "i4",
    "uint32": "u4",
    "float32": "f4",
    "float64": "f8",
}


def unavailable(reason: str) -> dict:
    return {"unavailable": reason}


def is_unavailable(value: object) -> bool:
    return (
        isinstance(value, dict)
        and set(value) == {"unavailable"}
        and isinstance(value["unavailable"], str)
        and bool(value["unavailable"].strip())
    )


def available(value: object) -> bool:
    return isinstance(value, dict) and not is_unavailable(value)


def _optional(value: object, name: str, kind=(int, float)) -> None:
    if value is None:
        raise common.ContractError(f"{name}: null is not allowed; use unavailable")
    if is_unavailable(value):
        return
    if isinstance(value, bool) or not isinstance(value, kind):
        raise common.ContractError(f"{name}: wrong type")


# --- contract ----------------------------------------------------------------


def validate_candidate(manifest: dict, frozen: dict) -> None:
    missing = [key for key in REQUIRED if key not in manifest]
    if missing:
        raise common.ContractError(f"candidate missing keys {missing}")
    if manifest["contract_version"] != CONTRACT_VERSION:
        raise common.ContractError("unsupported contract_version")
    capture = manifest["capture"]
    if not isinstance(capture, dict) or not isinstance(capture.get("key"), str):
        raise common.ContractError("capture must be one object with a key")
    key = capture["key"]
    if key not in frozen["captures"]:
        raise common.ContractError(f"unknown capture {key!r}")
    expected = frozen["captures"][key]
    for field in ("label", "session_uuid", "package_digest_sha256"):
        if capture.get(field) != expected[field]:
            raise common.ContractError(f"capture.{field} does not match frozen {key}")
    if not str(manifest["candidate_id"]).startswith(f"{expected['label']}-candidate/"):
        raise common.ContractError(
            f"candidate_id must start with {expected['label']}-candidate/"
        )
    tier = manifest["input"]
    common.check_tier_indices(frozen, key, tier.get("tier"), tier.get("frame_indices"))
    for field in ("name", "version", "commit"):
        _optional(manifest["method"].get(field), f"method.{field}", str)
    if not is_unavailable(manifest["model"]):
        for field in ("checkpoint", "revision_sha256", "license"):
            _optional(manifest["model"].get(field), f"model.{field}", str)
    _optional(manifest["command"], "command", str)
    _optional(manifest["seed"], "seed", int)
    if manifest["status"] not in STATUSES:
        raise common.ContractError(f"status must be one of {STATUSES}")
    if manifest["scale_class"] not in common.SCALE_CLASSES:
        raise common.ContractError(f"scale_class must be one of {common.SCALE_CLASSES}")
    if manifest["coordinate_frame"] not in FRAMES:
        raise common.ContractError(f"coordinate_frame must be one of {FRAMES}")
    if manifest["coordinate_frame"] == "ARKIT_WORLD" and not manifest[
        "scale_class"
    ].startswith("METRIC_"):
        raise common.ContractError("ARKIT_WORLD output must have a METRIC_* class")
    for field in RUNTIME:
        _optional(manifest["runtime"].get(field), f"runtime.{field}")
    for name in ARTIFACTS:
        artifact = manifest["artifacts"].get(name)
        _optional(artifact, f"artifacts.{name}", dict)
        if is_unavailable(artifact):
            continue
        if set(artifact) != {"path", "sha256"}:
            raise common.ContractError(f"artifacts.{name} needs exactly path, sha256")
        path = PurePosixPath(artifact["path"])
        if path.is_absolute() or ".." in path.parts:
            raise common.ContractError(f"artifacts.{name} must stay in the run dir")
    registered = manifest["registered_frame_indices"]
    if manifest["status"] == "COMPLETED" and (
        is_unavailable(registered)
        or is_unavailable(manifest["artifacts"]["camera_poses"])
    ):
        raise common.ContractError(
            "COMPLETED candidates must provide camera_poses and "
            "registered_frame_indices (the gate-2 pose check is mandatory)"
        )
    if not is_unavailable(registered) and (
        registered != sorted(set(registered))
        or not set(registered) <= set(tier["frame_indices"])
    ):
        raise common.ContractError(
            "registered frames must be sorted, unique and from the input tier"
        )


def verify_artifacts(manifest: dict, base: Path) -> dict:
    hashes = {}
    for name in ARTIFACTS:
        artifact = manifest["artifacts"][name]
        if is_unavailable(artifact):
            hashes[name] = artifact
            continue
        path = base / artifact["path"]
        actual = common.sha256_file(path)
        if actual != artifact["sha256"]:
            raise common.ContractError(f"artifacts.{name}: sha256 mismatch")
        hashes[name] = {"sha256": actual, "bytes": path.stat().st_size}
    return hashes


def check_dataset(dataset: Path, capture: dict) -> dict[int, np.ndarray]:
    """Dataset identity/ROI/tiers must equal the frozen record; return poses."""
    manifest = common.load_json(dataset / "manifest.json")
    if (
        manifest["identity"]["session_uuid"] != capture["session_uuid"]
        or manifest["identity"]["package_digest_sha256"]
        != capture["package_digest_sha256"]
        or manifest["roi"] != capture["roi"]
        or manifest["view_selection"] != capture["view_selection"]
    ):
        raise common.ContractError(f"{dataset} does not match the frozen record")
    poses_path = dataset / "poses" / "poses.jsonl"
    if common.sha256_file(poses_path) != capture["poses_sha256"]:
        raise common.ContractError(f"{poses_path} hash mismatch")
    poses = {}
    for line in poses_path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        poses[record["frame_index"]] = common.as_matrix(record["camera_transform"])
    return poses


# --- geometry I/O --------------------------------------------------------------


def read_ply(path: Path) -> dict:
    """Vertices (N,3 float64) and optional triangle faces from a PLY file."""
    data = Path(path).read_bytes()
    end = data.index(b"end_header") + len(b"end_header")
    end = data.index(b"\n", end) + 1
    header = data[:end].decode("ascii").splitlines()
    fmt = header[1].split()[1]
    elements, current = [], None
    for line in header:
        parts = line.split()
        if parts[:1] == ["element"]:
            current = {"name": parts[1], "count": int(parts[2]), "props": []}
            elements.append(current)
        elif parts[:1] == ["property"]:
            current["props"].append(parts[1:])
    for element in elements:
        lists = [p for p in element["props"] if p[0] == "list"]
        if element["name"] == "face":
            if len(element["props"]) != 1 or not lists:
                raise common.ContractError("face must have exactly one list property")
        elif lists:
            raise common.ContractError(f"list property in element {element['name']}")
    if fmt not in ("ascii", "binary_little_endian"):
        raise common.ContractError(f"unsupported PLY format {fmt}")
    vertices = faces = None
    body, offset = data[end:], 0
    rows = iter(body.decode("ascii").splitlines()) if fmt == "ascii" else None
    for element in elements:
        if element["name"] == "face":
            if fmt == "ascii":
                table = [next(rows).split() for _ in range(element["count"])]
                if any(row[0] != "3" or len(row) != 4 for row in table):
                    raise common.ContractError("only triangle faces are supported")
                faces = np.array([row[1:] for row in table], dtype=np.int64)
                faces = faces.reshape(-1, 3)
                continue
            count_t, index_t = (PLY_TYPES[t] for t in element["props"][0][1:3])
            tri = np.dtype([("n", "<" + count_t), ("i", "<" + index_t, 3)])
            block = np.frombuffer(body, tri, element["count"], offset)
            if np.any(block["n"] != 3):
                raise common.ContractError("only triangle faces are supported")
            faces = block["i"].astype(np.int64)
            offset += tri.itemsize * element["count"]
            continue
        names = [p[-1] for p in element["props"]]
        if fmt == "ascii":
            table = np.array(
                [next(rows).split() for _ in range(element["count"])], dtype=np.float64
            ).reshape(-1, len(names))
            columns = {n: table[:, i] for i, n in enumerate(names)}
        else:
            dtype = np.dtype([(p[-1], "<" + PLY_TYPES[p[0]]) for p in element["props"]])
            columns = np.frombuffer(body, dtype, element["count"], offset)
            offset += dtype.itemsize * element["count"]
        if element["name"] == "vertex":
            vertices = np.stack([np.asarray(columns[a], np.float64) for a in "xyz"], 1)
    if vertices is None:
        raise common.ContractError("PLY has no vertex element")
    if (
        faces is not None
        and len(faces)
        and (faces.min() < 0 or faces.max() >= len(vertices))
    ):
        raise common.ContractError("face index out of range")
    return {"vertices": vertices, "faces": faces}


def read_poses(path: Path) -> dict[int, np.ndarray]:
    poses = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        index = int(record["frame_index"])
        if index in poses:
            raise common.ContractError(f"duplicate pose for frame {index}")
        poses[index] = common.as_matrix(record["camera_to_world"])
    return poses


# --- metrics -------------------------------------------------------------------

OFFSETS = np.array(
    [(x, y, z) for x in (-1, 0, 1) for y in (-1, 0, 1) for z in (-1, 0, 1)]
)


def _voxelize(points: np.ndarray, size: float) -> tuple[np.ndarray, np.ndarray]:
    cells = np.floor(points / size).astype(np.int64)
    unique, inverse = np.unique(cells, axis=0, return_inverse=True)
    return unique, inverse.ravel()


def voxel_centroids(points: np.ndarray, size: float) -> np.ndarray:
    """One centroid per occupied voxel: removes point-density differences."""
    cells, inverse = _voxelize(points, size)
    counts = np.bincount(inverse, minlength=len(cells))
    return np.stack(
        [np.bincount(inverse, points[:, i], len(cells)) / counts for i in range(3)], 1
    )


def _neighbor_lookup(cells: np.ndarray):
    """Map integer voxel coordinates to row ids via a sorted scalar key."""
    shift = cells.min(axis=0) - 2
    span = cells.max(axis=0) - shift + 3

    def encode(c: np.ndarray) -> np.ndarray:
        c = c - shift
        return (c[:, 0] * span[1] + c[:, 1]) * span[2] + c[:, 2]

    keys = encode(cells)
    order = np.argsort(keys)
    sorted_keys = keys[order]

    def find(query: np.ndarray) -> np.ndarray:
        encoded = encode(query)
        pos = np.clip(np.searchsorted(sorted_keys, encoded), 0, len(sorted_keys) - 1)
        return np.where(sorted_keys[pos] == encoded, order[pos], -1)

    return find


def component_stats(points: np.ndarray, size: float, significant: float) -> dict:
    cells, inverse = _voxelize(points, size)
    find = _neighbor_lookup(cells)
    labels = np.arange(len(cells))
    pairs = []
    for offset in OFFSETS:
        if tuple(offset) <= (0, 0, 0):
            continue
        other = find(cells + offset)
        mask = other >= 0
        pairs.append(np.stack([np.nonzero(mask)[0], other[mask]], axis=1))
    edges = np.concatenate(pairs)
    while True:
        low = np.minimum(labels[edges[:, 0]], labels[edges[:, 1]])
        new = labels.copy()
        np.minimum.at(new, edges[:, 0], low)
        np.minimum.at(new, edges[:, 1], low)
        new = new[new]
        if np.array_equal(new, labels):
            break
        labels = new
    _, sizes = np.unique(labels[inverse], return_counts=True)
    sizes = np.sort(sizes)[::-1]
    return {
        "component_count": len(sizes),
        "significant_component_count": int((sizes >= significant * len(points)).sum()),
        "largest_component_fraction": round(float(sizes[0] / len(points)), 6),
    }


def isolated_fraction(voxel_points: np.ndarray, size: float, minimum: int) -> float:
    """Fraction of occupied voxels with fewer than `minimum` occupied neighbours."""
    cells, _ = _voxelize(voxel_points, size)
    find = _neighbor_lookup(cells)
    neighbours = sum(
        (find(cells + offset) >= 0).astype(np.int64)
        for offset in OFFSETS
        if tuple(offset) != (0, 0, 0)
    )
    return round(float((neighbours < minimum).mean()), 6)


def thickness_stats(points: np.ndarray, config: dict) -> dict:
    """Raw-point local thickness (density dependent; evidence only)."""
    cells, inverse = _voxelize(points, config["noise_voxel_m"])
    count = np.bincount(inverse, minlength=len(cells)).astype(np.float64)
    mean = np.stack(
        [np.bincount(inverse, points[:, i], len(cells)) for i in range(3)], 1
    )
    mean /= count[:, None]
    centred = points - mean[inverse]
    cov = np.empty((len(cells), 3, 3))
    for i in range(3):
        for j in range(i, 3):
            value = np.bincount(inverse, centred[:, i] * centred[:, j], len(cells))
            cov[:, i, j] = cov[:, j, i] = value / count
    dense = count >= config["noise_min_points"]
    result = {
        "points_per_voxel_p10_p50_p90": [
            float(np.percentile(count, q)) for q in (10, 50, 90)
        ],
        "noise_voxels": int(dense.sum()),
    }
    if dense.any():
        smallest = np.linalg.eigvalsh(cov[dense])[:, 0]
        thickness = np.sqrt(np.clip(smallest, 0, None)) * 1000
        result["local_thickness_mm_p50_p90"] = [
            round(float(np.percentile(thickness, q)), 4) for q in (50, 90)
        ]
    else:
        result["local_thickness_mm_p50_p90"] = unavailable("no dense voxels")
    return result


def sector_coverage(voxel_points: np.ndarray, roi: dict, config: dict) -> dict:
    low, high = config["sector_height_range_m"]
    height = voxel_points[:, 1] - roi["support_y_m"]
    keep = (height >= low) & (height < high)
    dx = voxel_points[keep, 0] - roi["axis_xz_m"][0]
    dz = voxel_points[keep, 2] - roi["axis_xz_m"][1]
    az_bins, h_bins = config["sector_azimuth_bins"], config["sector_height_bins"]
    az = np.floor((np.arctan2(dx, dz) + np.pi) / (2 * np.pi) * az_bins).astype(int)
    hb = np.floor((height[keep] - low) / (high - low) * h_bins).astype(int)
    grid = np.zeros((az_bins, h_bins), dtype=np.int64)
    np.add.at(grid, (np.clip(az, 0, az_bins - 1), np.clip(hb, 0, h_bins - 1)), 1)
    occupied = grid >= config["sector_min_voxels"]
    return {
        "sector_coverage_fraction": round(float(occupied.mean()), 6),
        "azimuth_coverage_fraction": round(float(occupied.any(axis=1).mean()), 6),
    }


def roi_faces(vertices: np.ndarray, faces: np.ndarray, roi: dict) -> np.ndarray:
    inside, _ = common.roi_masks(vertices[faces].mean(axis=1), roi)
    return faces[inside]


def mesh_stats(vertices: np.ndarray, faces: np.ndarray, config: dict) -> dict:
    """Topology of ROI faces (eval-frame units); counts cover the whole mesh."""
    if faces is None or len(faces) == 0:
        return unavailable("mesh has no faces in the ROI")
    tri = vertices[faces]
    area = 0.5 * np.linalg.norm(
        np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
    )
    repeated = (
        (faces[:, 0] == faces[:, 1])
        | (faces[:, 1] == faces[:, 2])
        | (faces[:, 0] == faces[:, 2])
    )
    degenerate = (
        repeated | ~np.isfinite(area) | (area <= config["degenerate_triangle_area_m2"])
    )
    valid = faces[~repeated]
    edges = np.sort(
        np.concatenate([valid[:, [0, 1]], valid[:, [1, 2]], valid[:, [2, 0]]]), axis=1
    )
    _, uses = np.unique(edges, axis=0, return_counts=True)
    return {
        "roi_face_count": len(faces),
        "degenerate_face_fraction": round(float(degenerate.mean()), 6),
        "boundary_edge_count": int((uses == 1).sum()),
        "nonmanifold_edge_fraction": round(float((uses > 2).mean()), 6)
        if len(uses)
        else 0.0,
    }


def sample_surface(vertices: np.ndarray, faces: np.ndarray, config: dict) -> np.ndarray:
    """Deterministic area-weighted surface samples at a fixed spacing."""
    tri = vertices[faces]
    area = 0.5 * np.linalg.norm(
        np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
    )
    area = np.where(np.isfinite(area), area, 0.0)
    if area.sum() <= 0:
        return np.empty((0, 3))
    count = int(
        min(
            area.sum() / config["mesh_sample_spacing_m"] ** 2, config["mesh_sample_max"]
        )
    )
    rng = np.random.default_rng(config["mesh_sample_seed"])
    chosen = rng.choice(len(faces), size=max(count, 1), p=area / area.sum())
    u, v = rng.random((2, len(chosen)))
    flip = u + v > 1
    u[flip], v[flip] = 1 - u[flip], 1 - v[flip]
    t = tri[chosen]
    return t[:, 0] + u[:, None] * (t[:, 1] - t[:, 0]) + v[:, None] * (t[:, 2] - t[:, 0])


def geometry_metrics(points: np.ndarray, roi: dict, config: dict) -> dict:
    finite = np.all(np.isfinite(points), axis=1)
    points = points[finite]
    inside, robot = common.roi_masks(points, roi)
    result = {
        "finite_points": int(finite.sum()),
        "nonfinite_points": int((~finite).sum()),
        "roi_points": int(inside.sum()),
        "robot_band_points": int(robot.sum()),
        "roi_point_fraction": round(float(inside.mean()), 6) if len(points) else 0.0,
    }
    if robot.sum() < 10:
        result["robot_band"] = unavailable("fewer than 10 robot-band points")
        return result
    band = points[robot]
    voxels = voxel_centroids(band, config["normalization_voxel_m"])
    result["robot_band"] = {
        "normalized_voxel_count": len(voxels),
        "robust_extent_m_p1_p99": [
            round(
                float(np.percentile(voxels[:, i], 99) - np.percentile(voxels[:, i], 1)),
                6,
            )
            for i in range(3)
        ],
        "occupied_voxels": {
            str(size): len(_voxelize(band, size)[0]) for size in config["voxel_sizes_m"]
        },
        **sector_coverage(voxels, roi, config),
        **component_stats(
            voxels,
            config["connectivity_voxel_m"],
            config["significant_component_fraction"],
        ),
        "isolated_voxel_fraction": isolated_fraction(
            voxels,
            config["normalization_voxel_m"],
            config["isolated_min_occupied_neighbors"],
        ),
        "raw_density": thickness_stats(band, config),
    }
    return result


# --- evaluation frame and renders -----------------------------------------------


def _rotation_residual_deg(
    poses: dict, arkit: dict, ids: list, rotation: np.ndarray
) -> float:
    angles = []
    for i in ids:
        relative = arkit[i][:3, :3].T @ rotation @ poses[i][:3, :3]
        angles.append(
            np.degrees(np.arccos(np.clip((np.trace(relative) - 1) / 2, -1, 1)))
        )
    return round(float(np.median(angles)), 4)


def evaluation_transform(manifest: dict, base: Path, arkit: dict, config: dict):
    """4x4 candidate->ARKit world placement from registered camera poses only."""
    poses = read_poses(base / manifest["artifacts"]["camera_poses"]["path"])
    ids = manifest["registered_frame_indices"]
    if sorted(poses) != ids:
        raise common.ContractError(
            "camera poses must cover exactly the registered frames"
        )
    if len(ids) < config["min_paired_cameras"]:
        return None, unavailable(f"fewer than {config['min_paired_cameras']} cameras")
    source = np.array([poses[i][:3, 3] for i in ids])
    target = np.array([arkit[i][:3, 3] for i in ids])
    metric = manifest["scale_class"].startswith("METRIC_")
    try:
        free_scale = common.similarity_fit(source, target, with_scale=True)[0]
        if manifest["coordinate_frame"] == "ARKIT_WORLD":
            scale, rotation, translation = 1.0, np.eye(3), np.zeros(3)
            rms = float(np.sqrt(((source - target) ** 2).sum(axis=1).mean()))
            method = "identity (ARKIT_WORLD)"
        else:
            scale, rotation, translation, rms = common.similarity_fit(
                source, target, with_scale=not metric
            )
            method = "kabsch rigid" if metric else "umeyama similarity"
    except common.ContractError as error:
        return None, unavailable(str(error))
    transform = np.eye(4)
    transform[:3, :3] = scale * rotation
    transform[:3, 3] = translation
    return transform, {
        "method": method,
        "paired_cameras": len(ids),
        "fitted_scale": round(scale, 9),
        "scale_free_fitted_scale": round(free_scale, 9),
        "pose_alignment_rms_m": round(rms, 6),
        "rotation_residual_deg_median": _rotation_residual_deg(
            poses, arkit, ids, rotation
        ),
        "note": "placement only; ARKit poses are a reference, not ground truth; "
        "scale class unchanged",
    }


def render_views(points: np.ndarray, roi: dict, config: dict, out_dir: Path) -> dict:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    inside, _ = common.roi_masks(points, roi)
    pts = points[inside]
    rng = np.random.default_rng(config["seed"])
    if len(pts) > config["max_points"]:
        pts = pts[np.sort(rng.choice(len(pts), config["max_points"], replace=False))]
    cx, cz, r = roi["axis_xz_m"][0], roi["axis_xz_m"][1], roi["radius_m"]
    y0 = roi["support_y_m"] - roi["below_support_m"]
    y1 = roi["support_y_m"] + roi["above_support_m"]
    color = pts[:, 1]
    # (horizontal axis, vertical axis, xlim, ylim); limits ordered so every
    # view is a right-handed view from outside (top: looking down -Y).
    views = {
        "top": (0, 2, (cx - r, cx + r), (cz + r, cz - r)),
        "front_pos_z": (0, 1, (cx - r, cx + r), (y0, y1)),
        "back_neg_z": (0, 1, (cx + r, cx - r), (y0, y1)),
        "side_pos_x": (2, 1, (cz + r, cz - r), (y0, y1)),
        "side_neg_x": (2, 1, (cz - r, cz + r), (y0, y1)),
    }
    out_dir.mkdir(parents=True)
    written = {}
    for name, (a, b, xlim, ylim) in views.items():
        fig, ax = plt.subplots(figsize=(6, 6), dpi=100)
        ax.scatter(pts[:, a], pts[:, b], s=0.2, c=color, cmap="viridis", linewidths=0)
        ax.set(xlim=xlim, ylim=ylim, aspect="equal", title=name)
        written.update(_save(fig, out_dir / f"{name}.png", plt))
    fig = plt.figure(figsize=(6, 6), dpi=100)
    ax = fig.add_subplot(projection="3d")
    # (x, -z, y) keeps the plot right-handed with world +Y up
    ax.scatter(pts[:, 0], -pts[:, 2], pts[:, 1], s=0.2, c=color, linewidths=0)
    ax.set(xlim=(cx - r, cx + r), ylim=(-cz - r, -cz + r), zlim=(y0, y1))
    ax.view_init(config["overview_elev_deg"], config["overview_azim_deg"])
    written.update(_save(fig, out_dir / "overview.png", plt))
    for height in config["slice_heights_above_support_m"]:
        level = roi["support_y_m"] + height
        band = np.abs(pts[:, 1] - level) <= config["slice_thickness_m"] / 2
        fig, ax = plt.subplots(figsize=(6, 6), dpi=100)
        ax.scatter(pts[band, 0], pts[band, 2], s=0.5, c="k", linewidths=0)
        ax.set(xlim=(cx - r, cx + r), ylim=(cz + r, cz - r), aspect="equal")
        ax.set_title(f"slice {height * 100:.0f} cm above support (top view)")
        written.update(_save(fig, out_dir / f"slice_{height * 1000:03.0f}mm.png", plt))
    return written


def _save(fig, path: Path, plt) -> dict:
    fig.savefig(path, metadata={"Software": None})
    plt.close(fig)
    return {path.name: common.sha256_file(path)}


# --- gates -------------------------------------------------------------------


def _fail_or(reasons: list, otherwise: str) -> str:
    return "FAIL: " + ", ".join(reasons) if reasons else otherwise


def gate_status(result: dict, gates: dict, baseline: dict | None) -> dict:
    """Automatic gate checks; REVIEW_REQUIRED parts follow the doc checklist."""
    if result["status"] != "COMPLETED":
        return {"gate1": "FAIL: status " + result["status"]}
    out = {"gate1": "REVIEW_REQUIRED: repeat run within tolerance"}
    metrics, fit = result["metrics"], result["evaluation_frame"]
    band = metrics.get("robot_band")
    if not available(fit):
        out["gate2"] = "FAIL: no pose-based placement"
        return out
    g2 = gates["gate2_geometry_coherence"]
    reasons = []
    if fit["pose_alignment_rms_m"] > g2["max_pose_alignment_rms_m"]:
        reasons.append(f"pose rms {fit['pose_alignment_rms_m']} m")
    if (
        result["scale_class"].startswith("METRIC_")
        and abs(fit["scale_free_fitted_scale"] - 1) > g2["max_metric_scale_deviation"]
    ):
        reasons.append(f"metric scale {fit['scale_free_fitted_scale']}")
    if not available(band):
        reasons.append("no robot-band geometry in the evaluation frame")
    elif band["largest_component_fraction"] < g2["min_largest_component_fraction"]:
        reasons.append("fragmented")
    if reasons and not available(band):
        out["gate2"] = _fail_or(reasons, "")
        return out
    out["gate2"] = _fail_or(reasons, "REVIEW_REQUIRED")
    g3 = gates["gate3_robot_coverage"]
    reasons = []
    if result["view_fraction"] < g3["min_registered_view_fraction"]:
        reasons.append(f"registered views {result['view_fraction']}")
    if baseline == "SELF":
        otherwise = "BASELINE (reference; not evaluated)"
    elif baseline is None:
        otherwise = "NOT_EVALUATED: no pinned LiDAR baseline"
    else:
        ratio = band["sector_coverage_fraction"] / max(
            baseline["sector_coverage_fraction"], 1e-9
        )
        if ratio < g3["min_sector_coverage_vs_lidar_baseline"]:
            reasons.append(f"sector coverage ratio {ratio:.3f}")
        otherwise = "REVIEW_REQUIRED"
    out["gate3"] = _fail_or(reasons, otherwise)
    out["gate4"] = "REVIEW_REQUIRED: blind slice review"
    g5, mesh = gates["gate5_downstream_practicality"], metrics["mesh"]
    reasons = []
    for name, info in result["artifact_hashes"].items():
        if available(info) and info["bytes"] > g5["max_artifact_bytes"]:
            reasons.append(f"{name} too large")
    if available(mesh):
        if metrics["mesh_face_count"] > g5["max_mesh_faces"]:
            reasons.append("too many faces")
        if mesh["degenerate_face_fraction"] > g5["max_degenerate_face_fraction"]:
            reasons.append("degenerate faces")
        if mesh["nonmanifold_edge_fraction"] > g5["max_nonmanifold_edge_fraction"]:
            reasons.append("non-manifold edges")
        out["gate5"] = _fail_or(reasons, "PASS")
    else:
        out["gate5"] = _fail_or(reasons, "N/A: no mesh (meshing still required)")
    return out


# --- commands ------------------------------------------------------------------


def evaluate(candidate_path: Path, dataset_root: Path, out_dir: Path, render: bool):
    frozen = common.load_json(common.FROZEN_PATH)
    config = common.load_config()
    if frozen["config_sha256"] != common.sha256_file(common.CONFIG_PATH):
        raise common.ContractError("config changed after freezing; re-freeze first")
    manifest = common.load_json(candidate_path)
    validate_candidate(manifest, frozen)
    base = candidate_path.parent
    key = manifest["capture"]["key"]
    capture = frozen["captures"][key]
    arkit = check_dataset(dataset_root / key, capture)
    tier = manifest["input"]["frame_indices"]
    registered = manifest["registered_frame_indices"]
    result = {
        "result_version": RESULT_VERSION,
        "config_sha256": common.sha256_file(common.CONFIG_PATH),
        "frozen_sha256": common.sha256_file(common.FROZEN_PATH),
        "candidate_manifest_sha256": common.sha256_file(candidate_path),
        "candidate_id": manifest["candidate_id"],
        "method": manifest["method"],
        "capture": key,
        "label": capture["label"],
        "input_tier": manifest["input"]["tier"],
        "input_views": len(tier),
        "status": manifest["status"],
        "scale_class": manifest["scale_class"],
        "coordinate_frame": manifest["coordinate_frame"],
        "registered_views": registered
        if is_unavailable(registered)
        else len(registered),
        "view_fraction": registered
        if is_unavailable(registered)
        else round(len(registered) / len(tier), 6),
        "runtime": manifest["runtime"],
        "artifact_hashes": verify_artifacts(manifest, base),
        "notes": manifest["notes"],
    }
    if manifest["status"] != "COMPLETED":
        result["evaluation_frame"] = unavailable("run did not complete")
        result["metrics"] = unavailable("run did not complete")
        return result
    metric_config = config["metrics"]
    transform, fit = evaluation_transform(
        manifest, base, arkit, config["evaluation_frame"]
    )
    result["evaluation_frame"] = fit
    geometry, metrics = {}, {}
    for name in GEOMETRY_PRIORITY:
        if not is_unavailable(manifest["artifacts"][name]):
            geometry[name] = read_ply(base / manifest["artifacts"][name]["path"])
            metrics[f"{name}_count"] = len(geometry[name]["vertices"])
    if "mesh" in geometry and geometry["mesh"]["faces"] is not None:
        metrics["mesh_face_count"] = len(geometry["mesh"]["faces"])
    source = next((n for n in GEOMETRY_PRIORITY if n in geometry), None)
    metrics["mesh"] = unavailable("no mesh artifact")
    if source is None or transform is None:
        reason = "no geometry artifact" if source is None else fit["unavailable"]
        metrics["geometry_source"] = unavailable(reason)
        metrics["robot_band"] = unavailable(reason)
        result["metrics"] = metrics
        return result
    roi = capture["roi"]
    world = {
        name: g["vertices"] @ transform[:3, :3].T + transform[:3, 3]
        for name, g in geometry.items()
    }
    if "mesh" in geometry:
        faces = geometry["mesh"]["faces"]
        inside = roi_faces(world["mesh"], faces, roi) if faces is not None else None
        metrics["mesh"] = mesh_stats(world["mesh"], inside, metric_config)
    points = world[source]
    if source == "mesh" and available(metrics["mesh"]):
        points = sample_surface(world["mesh"], inside, metric_config)
    metrics["geometry_source"] = source
    metrics["density_comparable"] = source != "sparse_points"
    metrics.update(geometry_metrics(points, roi, metric_config))
    if render:
        result["renders"] = render_views(
            points, roi, config["visualization"], out_dir / "renders"
        )
    result["metrics"] = metrics
    return result


def load_baselines(path: Path | None, results: list[dict]) -> dict:
    """Pinned LiDAR baselines {capture: {tier: {candidate_id, result_sha256}}}."""
    if path is None:
        return {}
    pinned = common.load_json(path)
    found = {}
    for capture, tiers in pinned.items():
        for tier, entry in tiers.items():
            matches = [
                r
                for r in results
                if r["capture"] == capture
                and r["input_tier"] == tier
                and r["candidate_id"] == entry["candidate_id"]
            ]
            if len(matches) != 1 or matches[0]["_sha256"] != entry["result_sha256"]:
                raise common.ContractError(f"pinned baseline {capture}/{tier} missing")
            found[(capture, tier)] = matches[0]
    return found


def summarize(paths: list[Path], gates: dict, baselines: Path | None = None) -> str:
    results = []
    for path in paths:
        result = common.load_json(path)
        result["_sha256"] = common.sha256_file(path)
        results.append(result)
    frozen = common.load_json(common.FROZEN_PATH)
    config_sha = common.sha256_file(common.CONFIG_PATH)
    frozen_sha = common.sha256_file(common.FROZEN_PATH)
    for result in results:
        expected = frozen["captures"].get(result["capture"], {}).get("label")
        if expected != result["label"] or not result["candidate_id"].startswith(
            f"{expected}-candidate/"
        ):
            raise common.ContractError(f"{result['candidate_id']}: capture mismatch")
        if (result["config_sha256"], result["frozen_sha256"]) != (
            config_sha,
            frozen_sha,
        ):
            raise common.ContractError(f"{result['candidate_id']}: stale contract")
    pinned = load_baselines(baselines, results)
    lines = []
    for capture in sorted({r["capture"] for r in results}):
        for tier in sorted(
            {r["input_tier"] for r in results if r["capture"] == capture}
        ):
            rows = sorted(
                (
                    r
                    for r in results
                    if (r["capture"], r["input_tier"]) == (capture, tier)
                ),
                key=lambda r: (r["method"]["name"], r["candidate_id"]),
            )
            lines += [f"## {capture} / {tier} (never combined across captures)", ""]
            lines.append(
                "| candidate | status | scale | source | views | pose rms m "
                "| fitted scale | runtime s | VRAM MB | sector cov | largest comp "
                "| gates |"
            )
            lines.append("|" + " --- |" * 12)
            reference = pinned.get((capture, tier))
            for r in rows:
                metrics = r["metrics"] if available(r["metrics"]) else {}
                band = metrics.get("robot_band")
                fit = r["evaluation_frame"]
                if reference is r:
                    baseline = "SELF"
                elif reference is not None and available(
                    reference["metrics"].get("robot_band")
                ):
                    baseline = reference["metrics"]["robot_band"]
                else:
                    baseline = None
                g = gate_status(r, gates, baseline)
                ok = available(band)
                cells = [
                    r["candidate_id"],
                    r["status"],
                    r["scale_class"],
                    _fmt(metrics.get("geometry_source", "n/a")),
                    _fmt(r["registered_views"]),
                    _fmt(fit.get("pose_alignment_rms_m", "n/a"))
                    if available(fit)
                    else "n/a",
                    _fmt(fit.get("fitted_scale", "n/a")) if available(fit) else "n/a",
                    _fmt(r["runtime"]["wall_clock_s"]),
                    _fmt(r["runtime"]["peak_vram_mb"]),
                    _fmt(band["sector_coverage_fraction"]) if ok else "n/a",
                    _fmt(band["largest_component_fraction"]) if ok else "n/a",
                    "; ".join(f"{k} {v}" for k, v in sorted(g.items())),
                ]
                lines.append("| " + " | ".join(cells) + " |")
            lines.append("")
    lines.append(
        "Pose rms / fitted scale describe agreement with ARKit poses (a reference, "
        "not ground truth); no physical accuracy is implied. Compare within one "
        "capture and tier only."
    )
    return "\n".join(lines) + "\n"


def _fmt(value: object) -> str:
    if is_unavailable(value):
        return "unavailable"
    if isinstance(value, list):
        return "/".join(_fmt(v) for v in value)
    return str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("evaluate")
    ev.add_argument("candidate", type=Path)
    ev.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    ev.add_argument("--out", type=Path, required=True, help="new or empty directory")
    ev.add_argument("--no-render", action="store_true")
    sm = sub.add_parser("summarize")
    sm.add_argument("results", type=Path, nargs="+")
    sm.add_argument("--baselines", type=Path, help="pinned LiDAR baseline JSON")
    args = parser.parse_args(argv)
    try:
        if args.command == "evaluate":
            if args.out.exists() and any(args.out.iterdir()):
                raise common.ContractError(f"{args.out} is not empty")
            result = evaluate(
                args.candidate, args.datasets, args.out, not args.no_render
            )
            args.out.mkdir(parents=True, exist_ok=True)
            (args.out / "result.json").write_text(
                common.dump_json(result), encoding="utf-8"
            )
            print(args.out / "result.json")
        else:
            print(
                summarize(args.results, common.load_config()["gates"], args.baselines),
                end="",
            )
    except (OSError, KeyError, ValueError, IndexError) as error:
        print(f"m10_evaluate: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
