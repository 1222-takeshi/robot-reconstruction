"""Synthetic robot-reconstruction-capture-v1 packages for tests.

The default scene is an analytic floor plane (ARKit world y = 0) observed by
cameras at known poses, so back-projected points must land on y = 0.
`scene_depth` renders arbitrary planes (e.g. floor + walls) at any resolution
for consistency tests.  No real camera imagery is involved; the JPEG is a
structurally minimal header only.
"""

from __future__ import annotations

import hashlib
import json
import math
import struct
from pathlib import Path

RGB_SIZE = (64, 48)
DEPTH_SIZE = (16, 12)
FX, FY = 50.0, 40.0  # fx != fy so fx/fy swaps are detected
CX, CY = 32.0, 24.0


def minimal_jpeg(width: int, height: int, exif_gps: bool = False) -> bytes:
    """SOI + optional EXIF APP1 + SOF0 + SOS + EOI (not decodable pixels)."""
    data = b"\xff\xd8"
    if exif_gps:
        ifd = struct.pack("<H", 1) + struct.pack("<HHII", 0x8825, 4, 1, 26)
        tiff = b"II*\x00" + struct.pack("<I", 8) + ifd + struct.pack("<I", 0)
        payload = b"Exif\x00\x00" + tiff
        data += b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    sof = struct.pack(">BHHB", 8, height, width, 1) + b"\x01\x11\x00"
    data += b"\xff\xc0" + struct.pack(">H", len(sof) + 2) + sof
    sos = b"\x01\x01\x00\x00\x3f\x00"
    data += b"\xff\xda" + struct.pack(">H", len(sos) + 2) + sos + b"\x00"
    return data + b"\xff\xd9"


def _matmul(a, b):
    return [
        [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)
    ]


def pose(
    yaw_deg: float,
    pitch_deg: float,
    position: tuple[float, float, float],
    roll_deg: float = 0.0,
):
    """Row-major camera-to-world: yaw about +Y, pitch about camera +X, then
    roll about the camera viewing axis (camera Z)."""
    yaw, pitch, roll = map(math.radians, (yaw_deg, pitch_deg, roll_deg))
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    cr, sr = math.cos(roll), math.sin(roll)
    ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rx = [[1, 0, 0], [0, cp, -sp], [0, sp, cp]]
    rz = [[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]]
    r = _matmul(_matmul(ry, rx), rz)
    return [
        r[0] + [position[0]],
        r[1] + [position[1]],
        r[2] + [position[2]],
        [0, 0, 0, 1],
    ]


def intrinsics() -> list[list[float]]:
    return [[FX, 0.0, CX], [0.0, FY, CY], [0.0, 0.0, 1.0]]


FLOOR = ((0.0, 1.0, 0.0), 0.0)  # plane n . X = offset


def scene_depth(
    transform: list[list[float]],
    planes=(FLOOR,),
    rgb_size: tuple[int, int] = RGB_SIZE,
    depth_size: tuple[int, int] = DEPTH_SIZE,
    k: list[list[float]] | None = None,
    mirror_u: bool = False,
    flip_v: bool = False,
    boxes=(),
) -> list[float]:
    """Analytic z-depth of the nearest plane or box for every depth pixel centre.

    boxes are axis-aligned ((xmin, ymin, zmin), (xmax, ymax, zmax)) solids,
    e.g. a foreground occluder.

    mirror_u / flip_v render with a deliberately wrong camera convention, used
    to build packages that a correct consistency check must reject.
    """
    k = k or intrinsics()
    sx, sy = depth_size[0] / rgb_size[0], depth_size[1] / rgb_size[1]
    fx, fy, cx, cy = k[0][0] * sx, k[1][1] * sy, k[0][2] * sx, k[1][2] * sy
    centre = [transform[r][3] for r in range(3)]
    values = []
    for row in range(depth_size[1]):
        for col in range(depth_size[0]):
            x = (col + 0.5 - cx) / fx
            y = (row + 0.5 - cy) / fy
            ray = (-x if mirror_u else x, y if flip_v else -y, -1.0)
            direction = [
                sum(transform[r][c] * ray[c] for c in range(3)) for r in range(3)
            ]
            best = math.inf
            for normal, offset in planes:
                denom = sum(n * d for n, d in zip(normal, direction))
                if abs(denom) < 1e-12:
                    continue
                t = (offset - sum(n * c for n, c in zip(normal, centre))) / denom
                if 0 < t < best:
                    best = t
            for low, high in boxes:
                t = _ray_box(centre, direction, low, high)
                if t is not None and t < best:
                    best = t
            # ray has camera z = -1, so the ray parameter t is the z-depth.
            values.append(best if math.isfinite(best) else math.nan)
    return values


def _ray_box(origin, direction, low, high) -> float | None:
    """Entry parameter of a ray into an axis-aligned box (slab method)."""
    t_near, t_far = -math.inf, math.inf
    for axis in range(3):
        if abs(direction[axis]) < 1e-12:
            if not low[axis] <= origin[axis] <= high[axis]:
                return None
            continue
        t1 = (low[axis] - origin[axis]) / direction[axis]
        t2 = (high[axis] - origin[axis]) / direction[axis]
        t_near, t_far = max(t_near, min(t1, t2)), min(t_far, max(t1, t2))
    if t_near > t_far or t_far <= 0:
        return None
    return t_near if t_near > 0 else None


def floor_depth(transform: list[list[float]]) -> list[float]:
    """Analytic z-depth of the plane y = 0 for every depth pixel centre."""
    return scene_depth(transform)


DEFAULT_POSES = (
    pose(0, -40, (0.0, 1.5, 0.0)),
    pose(35, -50, (0.4, 1.4, 0.3)),
    pose(-60, -35, (-0.5, 1.6, 0.8)),
)


def _session(saved: int, dropped: list[int], skipped: list[int]) -> dict:
    return {
        "schema_version": "robot-reconstruction-capture-v1",
        "session_id": "00000000-0000-4000-8000-000000000000",
        "status": "complete",
        "capture_started_at_utc": "2026-01-01T00:00:00Z",
        "capture_ended_at_utc": "2026-01-01T00:00:01Z",
        "app": {"bundle_version": "0.1.0", "build": "1"},
        "device": {"model_identifier": "synthetic", "system_version": "0"},
        "arkit": {"configuration": "ARWorldTrackingConfiguration"},
        "sampling": {"requested_saved_fps": 5},
        "counts": {
            "ar_frames_received": 60,
            "sampled_frames": saved + len(dropped) + len(skipped),
            "saved_frames": saved,
            "dropped_sampled_frames": len(dropped),
            "skipped_missing_depth": len(skipped),
            "dropped_sample_indices": dropped,
            "skipped_sample_indices": skipped,
        },
        "formats": {},
        "coordinate_convention": {},
        "privacy": {"location_requested": False},
    }


def write_checksums(package: Path) -> None:
    lines = []
    for file in package.rglob("*"):
        relative = file.relative_to(package).as_posix()
        if file.is_file() and relative != "checksums.sha256":
            digest = hashlib.sha256(file.read_bytes()).hexdigest()
            lines.append((relative, f"{digest}  {relative}"))
    lines.sort()
    (package / "checksums.sha256").write_text(
        "".join(line + "\n" for _, line in lines), encoding="utf-8"
    )


def build_package(
    root: Path,
    poses=DEFAULT_POSES,
    *,
    dropped: list[int] | None = None,
    skipped: list[int] | None = None,
    smoothed_confidence: bool = True,
    depth_fn=None,
    rgb_size: tuple[int, int] = RGB_SIZE,
    depth_size: tuple[int, int] = DEPTH_SIZE,
    k: list[list[float]] | None = None,
    confidence_fn=None,
) -> Path:
    """depth_fn(transform) -> row-major depth list of depth_size."""
    depth_fn = depth_fn or floor_depth
    k = k or intrinsics()
    confidence_fn = confidence_fn or (lambda i: 2 if (i % 3) else 1)
    dropped = dropped or []
    skipped = skipped or []
    package = root / "synthetic.rrcapture"
    package.mkdir(parents=True)
    unavailable = set(dropped) | set(skipped)
    total = len(poses) + len(unavailable)
    sample_ids = [i for i in range(total) if i not in unavailable]
    records = []
    for index, transform in enumerate(poses):
        depth = depth_fn(transform)
        depth_bytes = struct.pack(f"<{len(depth)}f", *depth)
        confidence = bytes(confidence_fn(i) for i in range(len(depth)))
        blobs = {
            "rgb": (f"rgb/{index:06d}.jpg", minimal_jpeg(*rgb_size), rgb_size),
            "depth_raw": (f"depth_raw/{index:06d}.f32", depth_bytes, depth_size),
            "depth_smoothed": (
                f"depth_smoothed/{index:06d}.f32",
                depth_bytes,
                depth_size,
            ),
            "confidence_raw": (
                f"confidence_raw/{index:06d}.u8",
                confidence,
                depth_size,
            ),
        }
        if smoothed_confidence:
            blobs["confidence_smoothed"] = (
                f"confidence_smoothed/{index:06d}.u8",
                confidence,
                depth_size,
            )
        record = {
            "frame_index": index,
            "sample_index": sample_ids[index],
            "ar_timestamp": 100.0 + 0.2 * sample_ids[index],
            "camera_transform": transform,
            "camera_intrinsics": k,
            "tracking": {"state": "normal", "reason": None},
            "confidence_smoothed": None,
        }
        for stream, (relative, data, (width, height)) in blobs.items():
            path = package / relative
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(data)
            record[stream] = {
                "path": relative,
                "width": width,
                "height": height,
                "sha256": hashlib.sha256(data).hexdigest(),
            }
        records.append(record)
    (package / "frames.jsonl").write_text(
        "".join(json.dumps(r, sort_keys=True) + "\n" for r in records),
        encoding="utf-8",
    )
    (package / "session.json").write_text(
        json.dumps(_session(len(poses), dropped, skipped), indent=2),
        encoding="utf-8",
    )
    write_checksums(package)
    return package


def rewrite(package: Path, edit_frames=None, edit_session=None) -> None:
    """Mutate metadata and refresh checksums so only the target check fails."""
    if edit_frames is not None:
        path = package / "frames.jsonl"
        records = [json.loads(line) for line in path.read_text().splitlines()]
        edit_frames(records)
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
    if edit_session is not None:
        path = package / "session.json"
        session = json.loads(path.read_text())
        edit_session(session)
        path.write_text(json.dumps(session))
    write_checksums(package)
