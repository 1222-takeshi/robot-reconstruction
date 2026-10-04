"""Synthetic robot-reconstruction-capture-v1 packages for tests.

The scene is an analytic floor plane (ARKit world y = 0) observed by cameras
at known poses, so back-projected points must land on y = 0.  No real camera
imagery is involved; the JPEG is a structurally minimal header only.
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


def pose(yaw_deg: float, pitch_deg: float, position: tuple[float, float, float]):
    """Row-major camera-to-world: yaw about +Y, then pitch about camera +X."""
    yaw, pitch = math.radians(yaw_deg), math.radians(pitch_deg)
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    ry = [[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]]
    rx = [[1, 0, 0], [0, cp, -sp], [0, sp, cp]]
    r = [
        [sum(ry[i][k] * rx[k][j] for k in range(3)) for j in range(3)] for i in range(3)
    ]
    return [
        r[0] + [position[0]],
        r[1] + [position[1]],
        r[2] + [position[2]],
        [0, 0, 0, 1],
    ]


def intrinsics() -> list[list[float]]:
    return [[FX, 0.0, CX], [0.0, FY, CY], [0.0, 0.0, 1.0]]


def floor_depth(transform: list[list[float]]) -> list[float]:
    """Analytic z-depth of the plane y = 0 for every depth pixel centre."""
    sx = DEPTH_SIZE[0] / RGB_SIZE[0]
    sy = DEPTH_SIZE[1] / RGB_SIZE[1]
    fx, fy, cx, cy = FX * sx, FY * sy, CX * sx, CY * sy
    values = []
    for row in range(DEPTH_SIZE[1]):
        for col in range(DEPTH_SIZE[0]):
            ray = ((col + 0.5 - cx) / fx, -((row + 0.5 - cy) / fy), -1.0)
            world_y = sum(transform[1][k] * ray[k] for k in range(3))
            values.append(-transform[1][3] / world_y if world_y < 0 else math.nan)
    return values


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
) -> Path:
    dropped = dropped or []
    skipped = skipped or []
    package = root / "synthetic.rrcapture"
    package.mkdir(parents=True)
    unavailable = set(dropped) | set(skipped)
    total = len(poses) + len(unavailable)
    sample_ids = [i for i in range(total) if i not in unavailable]
    records = []
    for index, transform in enumerate(poses):
        depth = floor_depth(transform)
        depth_bytes = struct.pack(f"<{len(depth)}f", *depth)
        confidence = bytes(2 if (i % 3) else 1 for i in range(len(depth)))
        blobs = {
            "rgb": (f"rgb/{index:06d}.jpg", minimal_jpeg(*RGB_SIZE), RGB_SIZE),
            "depth_raw": (f"depth_raw/{index:06d}.f32", depth_bytes, DEPTH_SIZE),
            "depth_smoothed": (
                f"depth_smoothed/{index:06d}.f32",
                depth_bytes,
                DEPTH_SIZE,
            ),
            "confidence_raw": (
                f"confidence_raw/{index:06d}.u8",
                confidence,
                DEPTH_SIZE,
            ),
        }
        if smoothed_confidence:
            blobs["confidence_smoothed"] = (
                f"confidence_smoothed/{index:06d}.u8",
                confidence,
                DEPTH_SIZE,
            )
        record = {
            "frame_index": index,
            "sample_index": sample_ids[index],
            "ar_timestamp": 100.0 + 0.2 * sample_ids[index],
            "camera_transform": transform,
            "camera_intrinsics": intrinsics(),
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
