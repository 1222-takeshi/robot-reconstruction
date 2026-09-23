#!/usr/bin/env python3
"""Read-only geometry diagnostics for the #73 deterministic R116 model."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import shutil
import sqlite3
import struct
import tempfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path

import numpy as np

from scripts.analyze_colmap_v4_nondeterminism import compare_databases
from scripts.analyze_colmap_view_graph import _image_pair

FILES = ("cameras.bin", "images.bin", "points3D.bin", "frames.bin", "rigs.bin")
EXPECTED_SPARSE_SHA256 = {
    "cameras.bin": "4febc1fa684e7052f9adf5c4df5bf1cfb9f545c0f456dad8e56a21b8972900b0",
    "images.bin": "9b8312d87074175df084ae4429e572d19e9ba524befea99149dea061935079fe",
    "points3D.bin": "aa4867348cce73e34423cf648e5b8a3444341cab80778f45d87247da9cf53c54",
    "frames.bin": "82f3398ffa50f649d570819cd172c6d987ab77662ac965a457ec4fc68db78314",
    "rigs.bin": "73e4d5f0da0a84a5711b46ae716a149f1532832f95bb09b4b01e73cf2c5afbe9",
}
ROOT = Path("results/colmap/main-front/thread-determinism-v1")
OUTPUT = Path("results/colmap/main-front/r116-geometry-validation-v1")
MISSING_NUMBERS = {31, 32, 33, 34, 118, 119, 120, 121, 122}
VERIFIED_GEOMETRY_CONFIGS = {2, 3, 4, 5, 6, 9}
SFM_TRANSLATION_CONFIGS = {2, 3, 4, 9}
REPO = Path(__file__).resolve().parents[1]
HANDOFF = REPO / "results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper"
HISTORICAL_SHM_SHA256 = (
    "84ed9ef262a63a316fdc5e04e2d9ddcdc1081bc6ab9b5f87ae30a6200e5459b3"
)
INCIDENT_SHM_SHA256 = "1ebba14273b922588cf32301a0288638c89f0ae0cbfaaaf3341cd16d4884fefd"


def protected_raw_roots() -> tuple[Path, ...]:
    return tuple((HANDOFF / f"capture-{arm}" / "raw").resolve() for arm in "AB")


def assert_safe_sqlite_path(
    database: Path, protected_roots: tuple[Path, ...] | None = None
) -> Path:
    """Reject raw evidence even through a symlink before any SQLite API call."""
    resolved = database.resolve()
    roots = protected_raw_roots() + tuple(
        root.resolve() for root in (protected_roots or ())
    )
    if any(resolved.is_relative_to(root) for root in roots):
        raise ValueError(
            f"SQLite access to protected raw evidence is forbidden: {database}"
        )
    return resolved


def safe_sqlite_connect(
    database: Path, protected_roots: tuple[Path, ...] | None = None
) -> sqlite3.Connection:
    resolved = assert_safe_sqlite_path(database, protected_roots)
    if not resolved.is_file():
        raise ValueError(f"SQLite working-copy database is missing: {resolved}")
    return sqlite3.connect(f"{resolved.as_uri()}?mode=ro", uri=True)


def copy_handoff_db_wal(raw: Path, destination: Path, expected: dict[str, str]) -> Path:
    """Copy intact DB/WAL bytes; never open or copy the historical SHM."""
    assert_safe_sqlite_path(destination / "database.db")
    if destination.exists() or destination.resolve().is_relative_to(raw.resolve()):
        raise ValueError("working-copy directory must be new and outside raw evidence")
    for name in ("database.db", "database.db-wal"):
        if sha256(raw / name) != expected[name]:
            raise ValueError(f"historical raw hash differs: {name}")
    destination.mkdir(parents=True)
    for name in ("database.db", "database.db-wal"):
        shutil.copy2(raw / name, destination / name)
        if sha256(destination / name) != expected[name]:
            raise ValueError(f"working copy hash differs: {name}")
    database = destination / "database.db"
    assert_safe_sqlite_path(database)
    return database


def raw_file_hashes(raw: Path) -> dict[str, str]:
    return {
        name: sha256(raw / name)
        for name in ("database.db", "database.db-wal", "database.db-shm")
    }


def safe_compare_databases(left: Path, right: Path) -> dict:
    assert_safe_sqlite_path(left)
    assert_safe_sqlite_path(right)
    return compare_databases(left, right)


def working_sqlite_metadata(database: Path) -> dict:
    with closing(safe_sqlite_connect(database)) as connection:
        result = {
            name: connection.execute(f"PRAGMA {name}").fetchone()[0]
            for name in (
                "journal_mode",
                "page_size",
                "page_count",
                "freelist_count",
                "schema_version",
                "user_version",
            )
        }
        result["tables"] = {
            name: connection.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for (name,) in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            )
        }
    result["checkpoint_operations_not_run"] = True
    result["wal_present"] = database.with_name("database.db-wal").exists()
    return result


def semantic_recovery(output: Path, capture_b_reference: dict) -> dict:
    """Compare disposable A/B DB+WAL copies to the recorded #67 semantics."""
    historical = json.loads(
        (HANDOFF.parent / "comparisons/pre-mapper-comparison.json").read_text()
    )
    raw_a, raw_b = (HANDOFF / f"capture-{arm}" / "raw" for arm in "AB")
    expected_a = {
        item["filename"]: item["sha256"]
        for item in historical["byte_level"]["A"]["files"]
    }
    expected_b = capture_b_reference["expected_hashes"]
    before_b = raw_file_hashes(raw_b)
    if any(
        before_b[name] != expected_b[name]
        for name in ("database.db", "database.db-wal")
    ):
        raise ValueError("Capture B DB/WAL differs from historical bytes")
    if before_b["database.db-shm"] != INCIDENT_SHM_SHA256:
        raise ValueError("Capture B incident SHM changed again")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="sqlite-working-", dir=output) as temporary:
        temporary_root = Path(temporary)
        copy_a = copy_handoff_db_wal(raw_a, temporary_root / "A", expected_a)
        copy_b = copy_handoff_db_wal(raw_b, temporary_root / "B", expected_b)
        metadata_b = working_sqlite_metadata(copy_b)
        if metadata_b != historical["sqlite_metadata"]["B"]:
            raise ValueError("working-copy SQLite metadata differs from #67 evidence")
        comparison = safe_compare_databases(copy_a, copy_b)
        if comparison != historical["semantic_level"]:
            raise ValueError(
                "working-copy semantic state differs from recorded #67 evidence"
            )
        if raw_file_hashes(raw_b) != before_b:
            raise ValueError("raw Capture B files changed during semantic inspection")
    return {
        "status": "DB/WAL semantic state recovered/verified on isolated working copy; historical SHM byte identity remains unavailable",
        "historical_shm_sha256": HISTORICAL_SHM_SHA256,
        "current_shm_sha256": before_b["database.db-shm"],
        "capture_b_raw_sha256": before_b,
        "comparison": comparison,
        "sqlite_metadata": metadata_b,
        "source": "semantic inspection working copy derived from intact historical DB + WAL",
    }


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_sparse_hashes(model: Path) -> dict[str, str]:
    observed = {name: sha256(model / name) for name in FILES}
    if observed != EXPECTED_SPARSE_SHA256:
        raise ValueError("#73 sparse binary hash differs from recorded candidate")
    return observed


def read_exact(source, fmt: str) -> tuple:
    size = struct.calcsize(fmt)
    data = source.read(size)
    if len(data) != size:
        raise ValueError("truncated COLMAP binary model")
    return struct.unpack(fmt, data)


def read_model(path: Path) -> tuple[dict, dict, dict]:
    cameras = {}
    with (path / "cameras.bin").open("rb") as source:
        for _ in range(read_exact(source, "<Q")[0]):
            camera_id, model_id, width, height = read_exact(source, "<IIQQ")
            if model_id != 2:
                raise ValueError("expected SIMPLE_RADIAL camera")
            params = read_exact(source, "<4d")
            if camera_id in cameras:
                raise ValueError("duplicate camera ID")
            cameras[camera_id] = (model_id, width, height, params)
        if source.read(1):
            raise ValueError("camera binary has trailing bytes")
    images = {}
    with (path / "images.bin").open("rb") as source:
        for _ in range(read_exact(source, "<Q")[0]):
            image_id = read_exact(source, "<I")[0]
            pose = read_exact(source, "<7d")
            camera_id = read_exact(source, "<I")[0]
            name_bytes = bytearray()
            while (byte := source.read(1)) != b"\0":
                if not byte:
                    raise ValueError("truncated image name")
                name_bytes.extend(byte)
            name = Path(name_bytes.decode("utf-8")).name
            count = read_exact(source, "<Q")[0]
            observations = [read_exact(source, "<ddQ") for _ in range(count)]
            if image_id in images:
                raise ValueError("duplicate image ID")
            images[image_id] = {
                "name": name,
                "pose": pose,
                "camera_id": camera_id,
                "observations": observations,
            }
        if source.read(1):
            raise ValueError("image binary has trailing bytes")
    points = {}
    with (path / "points3D.bin").open("rb") as source:
        for _ in range(read_exact(source, "<Q")[0]):
            point_id = read_exact(source, "<Q")[0]
            xyz = read_exact(source, "<3d")
            rgb = read_exact(source, "<3B")
            error = read_exact(source, "<d")[0]
            count = read_exact(source, "<Q")[0]
            track = [read_exact(source, "<II") for _ in range(count)]
            if point_id in points:
                raise ValueError("duplicate Point3D ID")
            points[point_id] = {"xyz": xyz, "rgb": rgb, "error": error, "track": track}
        if source.read(1):
            raise ValueError("point binary has trailing bytes")
    return cameras, images, points


def rotation(q: tuple | np.ndarray) -> np.ndarray:
    w, x, y, z = q
    return np.array(
        [
            [1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
            [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
            [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)],
        ]
    )


def camera_center(pose: tuple) -> np.ndarray:
    return -rotation(pose[:4]).T @ np.asarray(pose[4:])


def validate_membership(
    names: set[str], expected: set[str], missing: set[str], supplementary: set[str]
) -> None:
    if len(expected) != 125 or len(names) != 116 or names != expected - missing:
        raise ValueError("R116 membership differs from #73")
    if (
        len(missing) != 9
        or {int(name.split("_")[1].split(".")[0]) for name in missing}
        != MISSING_NUMBERS
    ):
        raise ValueError("unregistered canonical set differs")
    if len(supplementary) != 5 or not supplementary <= names:
        raise ValueError("supplementary membership differs")


def validate_model(cameras: dict, images: dict, points: dict) -> None:
    if len(cameras) != 1 or len(images) != 116:
        raise ValueError("unexpected camera/image count")
    camera_id, (model, width, height, params) = next(iter(cameras.items()))
    if model != 2 or (width, height) != (2160, 3840):
        raise ValueError("unexpected camera model or size")
    if (
        not np.all(np.isfinite(params))
        or params[0] <= 0
        or tuple(params[1:3]) != (1080, 1920)
    ):
        raise ValueError("invalid camera parameters")
    seen_names = set()
    for image_id, image in images.items():
        if image["camera_id"] != camera_id or image["name"] in seen_names:
            raise ValueError("invalid or duplicate image camera/name")
        seen_names.add(image["name"])
        pose = np.asarray(image["pose"])
        if not np.all(np.isfinite(pose)) or abs(np.linalg.norm(pose[:4]) - 1) > 1e-5:
            raise ValueError("invalid image pose")
        matrix = rotation(pose[:4])
        if (
            not np.allclose(matrix.T @ matrix, np.eye(3), atol=1e-5)
            or np.linalg.det(matrix) < 0.99999
        ):
            raise ValueError("invalid image rotation")
        for index, (x, y, point_id) in enumerate(image["observations"]):
            if not math.isfinite(x) or not math.isfinite(y):
                raise ValueError("nonfinite image observation")
            if point_id != 2**64 - 1 and (
                point_id not in points
                or (image_id, index) not in points[point_id]["track"]
            ):
                raise ValueError("observation references missing/nonreciprocal Point3D")
    for point_id, point in points.items():
        if not np.all(np.isfinite((*point["xyz"], point["error"]))):
            raise ValueError("nonfinite Point3D")
        track = point["track"]
        if len(track) < 2 or len(track) != len(set(track)):
            raise ValueError("invalid/duplicate track elements")
        for image_id, index in track:
            if image_id not in images or index >= len(images[image_id]["observations"]):
                raise ValueError("track references missing image/observation")
            if images[image_id]["observations"][index][2] != point_id:
                raise ValueError("nonreciprocal track reference")


def percentile(values, quantiles=(0, 25, 50, 75, 90, 95, 99, 100)) -> dict:
    array = np.asarray(values, dtype=float)
    return {f"p{q}": float(np.percentile(array, q)) for q in quantiles}


def reprojection_error(camera: tuple, pose: tuple, xyz: tuple, xy: tuple) -> float:
    f, cx, cy, k = camera
    projection = rotation(pose[:4]) @ np.asarray(xyz) + np.asarray(pose[4:])
    if projection[2] <= 0:
        raise ValueError("Point3D behind observing camera")
    normalized = projection[:2] / projection[2]
    distorted = normalized * (1 + k * float(normalized @ normalized))
    return float(
        np.linalg.norm(np.asarray([f * distorted[0] + cx, f * distorted[1] + cy]) - xy)
    )


def triangulation_angle(centers: np.ndarray, xyz: tuple) -> float:
    rays = np.asarray(xyz, dtype=float) - np.asarray(centers, dtype=float)
    rays /= np.linalg.norm(rays, axis=1)[:, None]
    cosine = np.clip(rays @ rays.T, -1, 1)
    return float(np.degrees(np.arccos(np.min(cosine))))


def track_summary(points: dict) -> dict:
    lengths = [len(point["track"]) for point in points.values()]
    counts = {
        "2": lengths.count(2),
        "ge3": sum(n >= 3 for n in lengths),
        "ge4": sum(n >= 4 for n in lengths),
        "ge6": sum(n >= 6 for n in lengths),
        "ge10": sum(n >= 10 for n in lengths),
    }
    return {
        "length": percentile(lengths, (0, 50, 90, 95, 100)),
        "mean": float(np.mean(lengths)),
        "counts": counts,
        "fractions": {key: value / len(lengths) for key, value in counts.items()},
        "two_view_observations": 2 * counts["2"],
    }


def timestamps(selection: Path, v4: Path) -> tuple[dict[str, float], set[str]]:
    selected = json.loads(selection.read_text())["frames"]
    result = {
        Path(item["frame"]).name: float(item["timestamp_seconds"])
        for item in selected
        if item["decision"] == "keep"
    }
    supplementary = json.loads(v4.read_text())["supplementary_frames"]
    for item in supplementary:
        if item["filename"] in result:
            raise ValueError("supplementary filename collides with canonical input")
        result[item["filename"]] = float(item["timestamp_seconds"])
    if len(result) != 125 or not all(math.isfinite(value) for value in result.values()):
        raise ValueError("invalid unified input timestamps")
    return result, {item["filename"] for item in supplementary}


def chronological(names: set[str], times: dict[str, float]) -> list[str]:
    if not names <= times.keys():
        raise ValueError("missing source timestamps")
    return sorted(names, key=lambda name: (times[name], name))


def robust_flags(values: list[float]) -> list[int]:
    array = np.asarray(values)
    median = np.median(array)
    mad = np.median(np.abs(array - median))
    scale = max(1.4826 * mad, 1e-12)
    return [int(index) for index in np.flatnonzero(array > median + 6 * scale)]


def robust_summary(values: list[float]) -> dict:
    array = np.asarray(values)
    median = float(np.median(array))
    mad = float(np.median(np.abs(array - median)))
    return {
        "median": median,
        "mad": mad,
        "flag_threshold": median + 6 * max(1.4826 * mad, 1e-12),
    }


def trajectory(images: dict, times: dict[str, float]) -> dict:
    by_name = {image["name"]: image for image in images.values()}
    ordered = chronological(set(by_name), times)
    centers = np.array([camera_center(by_name[name]["pose"]) for name in ordered])
    extent = float(
        np.linalg.norm(
            np.percentile(centers, 99, axis=0) - np.percentile(centers, 1, axis=0)
        )
    )
    if extent <= 0:
        raise ValueError("degenerate camera trajectory")
    steps = []
    for index in range(1, len(ordered)):
        before, after = ordered[index - 1 : index + 1]
        gap = times[after] - times[before]
        if gap <= 0:
            raise ValueError("non-increasing source timestamp")
        displacement = float(np.linalg.norm(centers[index] - centers[index - 1]))
        a = rotation(by_name[before]["pose"][:4])
        b = rotation(by_name[after]["pose"][:4])
        angle = float(
            np.degrees(np.arccos(np.clip((np.trace(a @ b.T) - 1) / 2, -1, 1)))
        )
        steps.append(
            {
                "from": before,
                "to": after,
                "gap_s": gap,
                "displacement": displacement,
                "normalized_step": displacement / extent,
                "rotation_deg": angle,
                "speed_per_s": displacement / gap,
                "rotation_per_s": angle / gap,
            }
        )
    for key in ("speed_per_s", "rotation_per_s"):
        for index in robust_flags([item[key] for item in steps]):
            steps[index][f"{key}_outlier"] = True
    return {
        "order": ordered,
        "extent": extent,
        "steps": steps,
        "center_by_name": dict(zip(ordered, centers.tolist(), strict=True)),
        "normalized_step_distribution": percentile(
            [item["normalized_step"] for item in steps]
        ),
        "displacement_distribution": percentile(
            [item["displacement"] for item in steps]
        ),
        "rotation_distribution_deg": percentile(
            [item["rotation_deg"] for item in steps]
        ),
        "gap_distribution_s": percentile([item["gap_s"] for item in steps]),
        "speed_robust": robust_summary([item["speed_per_s"] for item in steps]),
        "rotation_rate_robust": robust_summary(
            [item["rotation_per_s"] for item in steps]
        ),
    }


def align_sim3(
    source: np.ndarray, target: np.ndarray
) -> tuple[float, np.ndarray, np.ndarray, np.ndarray]:
    if source.shape != target.shape or source.shape[0] < 3:
        raise ValueError("insufficient common camera centers")
    source_mean, target_mean = source.mean(axis=0), target.mean(axis=0)
    x, y = source - source_mean, target - target_mean
    u, singular, vt = np.linalg.svd(y.T @ x / len(x))
    diagonal = np.diag([1, 1, np.linalg.det(u @ vt)])
    world_rotation = u @ diagonal @ vt
    scale = float(
        np.trace(np.diag(singular) @ diagonal) / np.mean(np.sum(x * x, axis=1))
    )
    translation = target_mean - scale * world_rotation @ source_mean
    return (
        scale,
        world_rotation,
        translation,
        (scale * (world_rotation @ source.T)).T + translation,
    )


def cross_run(reference: dict, other: dict, extent: float) -> dict:
    first = {image["name"]: image for image in reference.values()}
    second = {image["name"]: image for image in other.values()}
    if first.keys() != second.keys():
        raise ValueError("auto R116 membership differs")
    names = sorted(first)
    target = np.array([camera_center(first[name]["pose"]) for name in names])
    source = np.array([camera_center(second[name]["pose"]) for name in names])
    scale, world_rotation, _, aligned = align_sim3(source, target)
    distance = np.linalg.norm(aligned - target, axis=1) / extent
    angles = []
    relative_angles = []
    rows = []
    anchor = "frame_000059_t000031_000000.jpg"
    if anchor not in first:
        anchor = names[0]
    reference_anchor = rotation(first[anchor]["pose"][:4])
    other_anchor = rotation(second[anchor]["pose"][:4])
    for index, name in enumerate(names):
        a = rotation(first[name]["pose"][:4]).T
        b = world_rotation @ rotation(second[name]["pose"][:4]).T
        angle = float(
            np.degrees(np.arccos(np.clip((np.trace(a @ b.T) - 1) / 2, -1, 1)))
        )
        angles.append(angle)
        relative_a = rotation(first[name]["pose"][:4]) @ reference_anchor.T
        relative_b = rotation(second[name]["pose"][:4]) @ other_anchor.T
        relative_angle = float(
            np.degrees(
                np.arccos(np.clip((np.trace(relative_a @ relative_b.T) - 1) / 2, -1, 1))
            )
        )
        relative_angles.append(relative_angle)
        rows.append(
            {
                "name": name,
                "position_fraction_of_reference_extent": float(distance[index]),
                "rotation_deg": angle,
                "rotation_relative_to_forced_initial_image_deg": relative_angle,
            }
        )
    return {
        "scale": scale,
        "position_fraction_of_reference_extent": percentile(distance, (50, 95, 100)),
        "rotation_deg": percentile(angles, (50, 95, 100)),
        "relative_rotation_anchor": anchor,
        "relative_rotation_deg": percentile(relative_angles, (50, 95, 100)),
        "worst_rotation_images": sorted(rows, key=lambda row: -row["rotation_deg"])[
            :10
        ],
        "worst_position_images": sorted(
            rows, key=lambda row: -row["position_fraction_of_reference_extent"]
        )[:10],
    }


def missing_support(database: Path, missing: set[str], images: dict) -> dict:
    registered = {image["name"]: image for image in images.values()}
    result = {
        name: {
            "raw_pairs": 0,
            "raw_matches": 0,
            "verified_pairs": 0,
            "verified_matches": 0,
            "nontranslation_geometry_pairs": 0,
            "nontranslation_geometry_matches": 0,
            "excluded_geometry_pairs": 0,
            "excluded_geometry_matches": 0,
            "unique_existing_points": 0,
            "usable_2d3d": 0,
        }
        for name in missing
    }
    with closing(safe_sqlite_connect(database)) as connection:
        ids = {
            Path(name).name: image_id
            for name, image_id in connection.execute(
                "SELECT name, image_id FROM images"
            )
        }
        if not set(registered) | missing <= ids.keys():
            raise ValueError("frozen DB image membership differs")
        image_by_id = {image_id: name for name, image_id in ids.items()}
        keypoint_rows = dict(connection.execute("SELECT image_id, rows FROM keypoints"))
        point_maps = {
            name: [obs[2] for obs in image["observations"]]
            for name, image in registered.items()
        }
        links = {name: defaultdict(set) for name in missing}
        for table in ("matches", "two_view_geometries"):
            columns = "pair_id, rows, cols, data"
            if table == "two_view_geometries":
                columns += ", config"
            for record in connection.execute(
                f"SELECT {columns} FROM {table} WHERE rows > 0"
            ):
                pair_id, rows, cols, blob = record[:4]
                first_id, second_id = _image_pair(pair_id)
                first, second = image_by_id.get(first_id), image_by_id.get(second_id)
                if first in missing and second in registered:
                    absent, present, absent_col, present_col = first, second, 0, 1
                elif second in missing and first in registered:
                    absent, present, absent_col, present_col = second, first, 1, 0
                else:
                    continue
                if (
                    table == "two_view_geometries"
                    and record[4] not in VERIFIED_GEOMETRY_CONFIGS
                ):
                    result[absent]["excluded_geometry_pairs"] += 1
                    result[absent]["excluded_geometry_matches"] += rows
                    continue
                pair_key, count_key = (
                    ("raw_pairs", "raw_matches")
                    if table == "matches"
                    else ("verified_pairs", "verified_matches")
                )
                result[absent][pair_key] += 1
                result[absent][count_key] += rows
                if table == "two_view_geometries":
                    if record[4] not in SFM_TRANSLATION_CONFIGS:
                        result[absent]["nontranslation_geometry_pairs"] += 1
                        result[absent]["nontranslation_geometry_matches"] += rows
                        continue
                    if cols != 2 or blob is None or len(blob) != rows * cols * 4:
                        raise ValueError("invalid two-view correspondence blob")
                    pairs = np.frombuffer(blob, dtype="<u4").reshape(rows, cols)
                    mapped = point_maps[present]
                    absent_limit = keypoint_rows[ids[absent]]
                    present_limit = keypoint_rows[ids[present]]
                    for pair in pairs:
                        present_index = int(pair[present_col])
                        absent_index = int(pair[absent_col])
                        if (
                            present_index >= len(mapped)
                            or present_index >= present_limit
                            or absent_index >= absent_limit
                        ):
                            raise ValueError(
                                "verified correspondence outside image observations"
                            )
                        point_id = mapped[present_index]
                        if point_id != 2**64 - 1:
                            links[absent][absent_index].add(point_id)
        for name in missing:
            result[name]["unique_existing_points"] = (
                len(set().union(*links[name].values())) if links[name] else 0
            )
            result[name]["usable_2d3d"] = sum(
                len(ids) == 1 for ids in links[name].values()
            )
    return result


def plot_diagnostics(
    output: Path,
    points: dict,
    camera_centers: dict,
    image_rows: list[dict],
    angles: list[float],
) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    xyz = np.array([point["xyz"] for point in points.values()])
    centers = np.array(list(camera_centers.values()))
    limits = np.percentile(xyz, [1, 99], axis=0)
    mask = np.all((xyz >= limits[0]) & (xyz <= limits[1]), axis=1)
    fig = plt.figure(figsize=(10, 8))
    ax = fig.add_subplot(projection="3d")
    ax.scatter(*xyz[mask][::4].T, s=0.2, alpha=0.3)
    ax.plot(*centers.T, color="crimson", linewidth=1)
    ax.scatter(*centers.T, color="crimson", s=3)
    fig.savefig(output / "sparse-trajectory-3d.png", dpi=150)
    plt.close(fig)
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    for ax, dims, title in zip(
        axes, ((0, 1), (0, 2)), ("top XY", "side XZ"), strict=True
    ):
        ax.scatter(xyz[mask, dims[0]][::4], xyz[mask, dims[1]][::4], s=0.2, alpha=0.3)
        ax.plot(centers[:, dims[0]], centers[:, dims[1]], color="crimson", linewidth=1)
        ax.set_title(title)
        ax.set_aspect("equal")
    fig.savefig(output / "sparse-trajectory-top-side.png", dpi=150)
    plt.close(fig)
    for key, filename, ylabel in (
        ("median_px", "reprojection-by-image.png", "median residual (px)"),
        ("observations", "observations-by-image.png", "Point3D observations"),
    ):
        fig, ax = plt.subplots(figsize=(15, 4))
        ax.plot(
            [row["timestamp_s"] for row in image_rows],
            [row[key] for row in image_rows],
            marker=".",
            linewidth=0.7,
        )
        ax.set(xlabel="source timestamp (s)", ylabel=ylabel)
        fig.savefig(output / filename, dpi=150)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(8, 5))
    ax.hist(angles, bins=100, range=(0, 180))
    ax.set(xlabel="maximum pairwise viewing-ray angle (deg)", ylabel="Point3D count")
    fig.savefig(output / "triangulation-angle.png", dpi=150)
    plt.close(fig)
    with (output / "sparse-points.ply").open("w") as ply:
        ply.write(
            f"ply\nformat ascii 1.0\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
        )
        for point in points.values():
            ply.write("{} {} {} {} {} {}\n".format(*point["xyz"], *point["rgb"]))


def run(root: Path = ROOT, output: Path = OUTPUT) -> dict:
    if (output / "analysis.json").exists():
        raise ValueError("geometry analysis already exists")
    summaries = []
    hashes = {}
    for index in range(1, 11):
        replay = root / "single" / f"replay-{index:03d}"
        models = list((replay / "sparse").glob("*/cameras.bin"))
        if len(models) != 1:
            raise ValueError(f"missing/ambiguous #73 sparse artifact: {replay}")
        observed = verify_sparse_hashes(models[0].parent)
        if hashes and observed != hashes:
            raise ValueError("single-thread sparse files are not byte-identical")
        hashes = observed
        summaries.append(json.loads((replay / "summary.json").read_text()))
    if any(
        summary["registered_images"] != summaries[0]["registered_images"]
        or summary["unregistered_images"] != summaries[0]["unregistered_images"]
        for summary in summaries
    ):
        raise ValueError("#73 replay membership differs")
    representative = root / "single/replay-001/sparse/0"
    reference = json.loads((root / "source/capture-B-reference.json").read_text())
    source = Path(reference["source"])
    source_hashes = raw_file_hashes(source)
    if (
        any(
            source_hashes[name] != reference["expected_hashes"][name]
            for name in ("database.db", "database.db-wal")
        )
        or source_hashes["database.db-shm"] != INCIDENT_SHM_SHA256
    ):
        raise ValueError("Capture B DB/WAL or incident SHM changed")
    semantic = semantic_recovery(output, reference)
    colmap = Path(summaries[0]["environment"]["colmap_path"])
    if sha256(colmap) != reference["colmap_sha256"]:
        raise ValueError("COLMAP binary hash differs")
    v4 = Path("configs/main-front-frontier-chain-v4.json")
    if sha256(v4) != "47857fd01f22d70deebb12456cb5332d34c6b6889cf6ffe0518c01f493242d28":
        raise ValueError("v4 manifest differs")
    times, supplementary = timestamps(Path("configs/selections/main-front-v1.json"), v4)
    cameras, images, points = read_model(representative)
    names = {image["name"] for image in images.values()}
    missing = set(summaries[0]["unregistered_images"])
    validate_membership(names, set(times), missing, supplementary)
    validate_model(cameras, images, points)
    params = next(iter(cameras.values()))[3]
    residuals = []
    by_image = defaultdict(list)
    centers = {
        image_id: camera_center(image["pose"]) for image_id, image in images.items()
    }
    for point in points.values():
        for image_id, index in point["track"]:
            image = images[image_id]
            error = reprojection_error(
                params, image["pose"], point["xyz"], image["observations"][index][:2]
            )
            residuals.append(error)
            by_image[image["name"]].append(error)
    angles = []
    angle_by_image = defaultdict(list)
    repeated_image_tracks = 0
    for point in points.values():
        track = point["track"]
        if len({image_id for image_id, _ in track}) != len(track):
            repeated_image_tracks += 1
        angle = triangulation_angle(
            np.array([centers[image_id] for image_id, _ in track]), point["xyz"]
        )
        angles.append(angle)
        for image_id in {image_id for image_id, _ in track}:
            angle_by_image[images[image_id]["name"]].append(angle)
    ordered = chronological(names, times)
    image_rows = [
        {
            "name": name,
            "timestamp_s": times[name],
            "observations": len(by_image[name]),
            "median_px": float(np.median(by_image[name])),
            "p95_px": float(np.percentile(by_image[name], 95)),
            "max_px": max(by_image[name]),
        }
        for name in ordered
    ]
    movement = trajectory(images, times)
    xyz = np.array([point["xyz"] for point in points.values()])
    p1, p99 = np.percentile(xyz, [1, 99], axis=0)
    full_min, full_max = xyz.min(axis=0), xyz.max(axis=0)
    robust_extent = float(np.linalg.norm(p99 - p1))
    full_extent = float(np.linalg.norm(full_max - full_min))
    inside_robust_box = np.all((xyz >= p1) & (xyz <= p99), axis=1)
    cells = np.floor((xyz[inside_robust_box] - p1) / (p99 - p1) * 10)
    cells = np.clip(cells.astype(int), 0, 9)
    cell_counts = sorted(
        (int(count) for count in np.unique(cells, axis=0, return_counts=True)[1]),
        reverse=True,
    )
    with tempfile.TemporaryDirectory(prefix="sqlite-support-", dir=output) as temporary:
        working_db = copy_handoff_db_wal(
            source, Path(temporary) / "B", reference["expected_hashes"]
        )
        support = missing_support(working_db, missing, images)
    if raw_file_hashes(source) != source_hashes:
        raise ValueError("Capture B raw files changed during support analysis")
    angle_image_rows = [
        {
            "name": name,
            "point_count": len(angle_by_image[name]),
            "median_deg": float(np.median(angle_by_image[name])),
            "fraction_below_5_deg": float(
                np.mean(np.asarray(angle_by_image[name]) < 5)
            ),
        }
        for name in ordered
    ]
    auto_ids = (1, 2, 3, 5, 7, 8, 9, 10)
    comparisons = {}
    for index in auto_ids:
        replay = root / "auto" / f"replay-{index:03d}"
        summary = json.loads((replay / "summary.json").read_text())
        if summary["registered_images"] != summaries[0]["registered_images"]:
            raise ValueError("expected auto R116 membership")
        auto_cameras, auto_images, _ = read_model(replay / "sparse/0")
        comparison = cross_run(images, auto_images, movement["extent"])
        auto_params = next(iter(auto_cameras.values()))[3]
        comparison["focal_difference"] = auto_params[0] - params[0]
        comparison["radial_difference"] = auto_params[3] - params[3]
        comparisons[replay.name] = comparison
    plot_diagnostics(output, points, movement["center_by_name"], image_rows, angles)
    result = {
        "provenance": {
            "representative": str(representative),
            "single_replay_count": 10,
            "sparse_sha256": hashes,
            "source_capture_b_sha256": source_hashes,
            "historical_capture_b_shm_sha256": HISTORICAL_SHM_SHA256,
            "database_source_label": semantic["source"],
            "colmap_binary_sha256": sha256(colmap),
            "v4_manifest_sha256": sha256(v4),
            "mapper_command": summaries[0]["mapper_command"],
        },
        "integrity": {
            "registered": len(images),
            "unregistered": len(missing),
            "unregistered_names": sorted(missing),
            "supplementary_registered": sorted(supplementary),
            "cameras": len(cameras),
            "points": len(points),
            "repeated_image_distinct_observation_tracks": repeated_image_tracks,
            "violations": [],
        },
        "reprojection": {
            "observations": len(residuals),
            "mean_px": float(np.mean(residuals)),
            "distribution_px": percentile(residuals),
            "fractions_above_px": {
                str(value): float(np.mean(np.asarray(residuals) > value))
                for value in (2, 4, 8)
            },
            "images": image_rows,
            "worst_median": sorted(image_rows, key=lambda row: -row["median_px"])[:10],
            "worst_p95": sorted(image_rows, key=lambda row: -row["p95_px"])[:10],
            "lowest_observations": sorted(
                image_rows, key=lambda row: row["observations"]
            )[:10],
        },
        "tracks": track_summary(points),
        "triangulation": {
            "metric": "maximum pairwise angle between point-to-camera rays",
            "distribution_deg": percentile(angles, (10, 25, 50, 75, 90)),
            "fractions_below_deg": {
                str(value): float(np.mean(np.asarray(angles) < value))
                for value in (1, 2, 5)
            },
            "images": angle_image_rows,
            "highest_weak_fraction": sorted(
                angle_image_rows, key=lambda row: -row["fraction_below_5_deg"]
            )[:10],
        },
        "trajectory": movement,
        "intrinsics": {
            "model": "SIMPLE_RADIAL",
            "width": 2160,
            "height": 3840,
            "focal": params[0],
            "principal_point": params[1:3],
            "radial": params[3],
            "horizontal_fov_deg": math.degrees(2 * math.atan(2160 / (2 * params[0]))),
            "vertical_fov_deg": math.degrees(2 * math.atan(3840 / (2 * params[0]))),
        },
        "missing_support": support,
        "semantic_recovery": semantic,
        "spatial": {
            "p1_bbox_min": p1.tolist(),
            "p99_bbox_max": p99.tolist(),
            "full_bbox_min": full_min.tolist(),
            "full_bbox_max": full_max.tolist(),
            "robust_extent": robust_extent,
            "full_extent": full_extent,
            "full_to_robust_extent_ratio": full_extent / robust_extent,
            "points_outside_p1_p99_box": int(np.count_nonzero(~inside_robust_box)),
            "top_10_of_1000_voxel_fraction_of_robust_box_points": sum(cell_counts[:10])
            / int(np.count_nonzero(inside_robust_box)),
        },
        "cross_run": comparisons,
        "artifacts": [str(path) for path in sorted(output.iterdir())],
    }
    (output / "analysis.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--safety-gate", action="store_true")
    args = parser.parse_args()
    if args.safety_gate:
        reference = json.loads(
            (args.root / "source/capture-B-reference.json").read_text()
        )
        recovery = semantic_recovery(args.output, reference)
        (args.output / "semantic-recovery.json").write_text(
            json.dumps(recovery, indent=2) + "\n"
        )
        print(json.dumps({"status": recovery["status"]}, indent=2))
    else:
        print(json.dumps(run(args.root, args.output)["integrity"], indent=2))
