#!/usr/bin/env python3
"""Verify a robot-reconstruction-capture-v1 (.rrcapture) package offline.

Standard library only so that the same command runs on macOS and WSL.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
from pathlib import Path, PurePosixPath

SCHEMA_VERSION = "robot-reconstruction-capture-v1"
SESSION_FILE = "session.json"
FRAMES_FILE = "frames.jsonl"
CHECKSUMS_FILE = "checksums.sha256"

SESSION_KEYS = {
    "schema_version",
    "session_id",
    "status",
    "capture_started_at_utc",
    "capture_ended_at_utc",
    "app",
    "device",
    "arkit",
    "sampling",
    "counts",
    "formats",
    "coordinate_convention",
    "privacy",
}
COUNT_KEYS = {
    "ar_frames_received",
    "sampled_frames",
    "saved_frames",
    "dropped_sampled_frames",
    "skipped_missing_depth",
    "dropped_sample_indices",
    "skipped_sample_indices",
}
FRAME_KEYS = {
    "frame_index",
    "sample_index",
    "ar_timestamp",
    "rgb",
    "depth_raw",
    "confidence_raw",
    "depth_smoothed",
    "confidence_smoothed",
    "camera_transform",
    "camera_intrinsics",
    "tracking",
}
# Directory, file extension, and bytes per element (None for JPEG).
STREAMS = {
    "rgb": ("rgb", "jpg", None),
    "depth_raw": ("depth_raw", "f32", 4),
    "depth_smoothed": ("depth_smoothed", "f32", 4),
    "confidence_raw": ("confidence_raw", "u8", 1),
    "confidence_smoothed": ("confidence_smoothed", "u8", 1),
}
REQUIRED_STREAMS = ("rgb", "depth_raw", "depth_smoothed", "confidence_raw")
TRACKING_STATES = {"normal", "limited", "not_available"}
TRACKING_REASONS = {
    None,
    "initializing",
    "excessive_motion",
    "insufficient_features",
    "relocalizing",
    "unknown",
}
WORLD_MAPPING_STATUSES = {"not_available", "limited", "extending", "mapped", "unknown"}
# Only coarse hardware/OS identification is allowed (no serial, UDID, name).
DEVICE_KEYS = {"model_identifier", "system_name", "system_version"}
XMP_NAMESPACE = b"http://ns.adobe.com/xap/1.0/\x00"
CHECKSUM_LINE = re.compile(r"^([0-9a-f]{64})  (\S+)$")
SAFE_COMPONENT = re.compile(r"^[A-Za-z0-9_.-]+$")
SOF_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD}
EXIF_GPS_IFD_TAG = 0x8825
MATRIX_TOLERANCE = 1e-3
ROTATION_TOLERANCE = 1e-4
ASPECT_TOLERANCE = 0.01


class CaptureError(ValueError):
    """The package violates the capture-v1 contract."""


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise CaptureError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _load_json(text: str, where: str) -> object:
    try:
        return json.loads(text, object_pairs_hook=_no_duplicate_keys)
    except json.JSONDecodeError as exc:
        raise CaptureError(f"{where}: invalid JSON ({exc.msg})") from exc


def safe_relative_path(package: Path, value: object, where: str) -> Path:
    """Resolve a package-relative POSIX path, rejecting traversal and links."""
    if not isinstance(value, str) or not value:
        raise CaptureError(f"{where}: path must be a non-empty string")
    if "\\" in value or "\x00" in value:
        raise CaptureError(f"{where}: unsafe path {value!r}")
    pure = PurePosixPath(value)
    if pure.is_absolute() or any(
        part in ("", ".", "..") or not SAFE_COMPONENT.match(part)
        for part in value.split("/")
    ):
        raise CaptureError(f"{where}: unsafe path {value!r}")
    candidate = package.joinpath(*pure.parts)
    current = package
    for part in pure.parts:
        current = current / part
        if current.is_symlink():
            raise CaptureError(f"{where}: symlink not allowed {value!r}")
    if package.resolve() not in candidate.resolve().parents:
        raise CaptureError(f"{where}: path escapes package {value!r}")
    return candidate


def expected_stream_path(stream: str, frame_index: int) -> str:
    directory, extension, _ = STREAMS[stream]
    return f"{directory}/{frame_index:06d}.{extension}"


def parse_matrix(value: object, size: int, where: str) -> list[list[float]]:
    """Parse a row-major nested matrix: value[row][column]."""
    if not isinstance(value, list) or len(value) != size:
        raise CaptureError(f"{where}: expected {size} rows")
    rows = []
    for row in value:
        if not isinstance(row, list) or len(row) != size:
            raise CaptureError(f"{where}: expected {size}x{size} matrix")
        parsed = []
        for item in row:
            if type(item) not in (int, float) or not math.isfinite(item):
                raise CaptureError(f"{where}: non-finite matrix value")
            parsed.append(float(item))
        rows.append(parsed)
    return rows


def _det3(m: list[list[float]]) -> float:
    return (
        m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
        - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
        + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0])
    )


def validate_transform(value: object, where: str) -> list[list[float]]:
    matrix = parse_matrix(value, 4, where)
    bottom = matrix[3]
    if any(abs(a - b) > MATRIX_TOLERANCE for a, b in zip(bottom, (0, 0, 0, 1))):
        raise CaptureError(
            f"{where}: last row must be [0,0,0,1] (row-major camera-to-world); "
            "a translation in the last row indicates a transposed matrix"
        )
    rotation = [row[:3] for row in matrix[:3]]
    for i in range(3):
        for j in range(3):
            dot = sum(rotation[k][i] * rotation[k][j] for k in range(3))
            if abs(dot - (1.0 if i == j else 0.0)) > ROTATION_TOLERANCE:
                raise CaptureError(f"{where}: rotation is not orthonormal")
    if abs(_det3(rotation) - 1.0) > ROTATION_TOLERANCE:
        raise CaptureError(f"{where}: rotation determinant is not +1")
    return matrix


def validate_intrinsics(
    value: object, width: int, height: int, where: str
) -> list[list[float]]:
    matrix = parse_matrix(value, 3, where)
    if any(abs(a - b) > MATRIX_TOLERANCE for a, b in zip(matrix[2], (0, 0, 1))):
        raise CaptureError(f"{where}: last row must be [0,0,1] (row-major K)")
    fx, fy = matrix[0][0], matrix[1][1]
    cx, cy = matrix[0][2], matrix[1][2]
    off_diagonal = (matrix[0][1], matrix[1][0])
    if fx <= 0 or fy <= 0 or any(abs(v) > MATRIX_TOLERANCE for v in off_diagonal):
        raise CaptureError(f"{where}: invalid focal lengths or layout")
    if not (0 < cx < width and 0 < cy < height):
        raise CaptureError(f"{where}: principal point outside RGB image")
    return matrix


def _positive_int(value: object, where: str) -> int:
    if type(value) is not int or value <= 0:
        raise CaptureError(f"{where}: expected positive integer")
    return value


def jpeg_info(data: bytes) -> tuple[int, int, bool]:
    """Return (width, height, has_gps) from a baseline/progressive JPEG.

    has_gps is true for an EXIF GPS IFD pointer or GPS properties in XMP.
    """
    try:
        return _jpeg_info(data)
    except (struct.error, IndexError) as exc:
        raise CaptureError("truncated or malformed JPEG") from exc


def _jpeg_info(data: bytes) -> tuple[int, int, bool]:
    if data[:2] != b"\xff\xd8":
        raise CaptureError("not a JPEG file")
    offset = 2
    has_gps = False
    while offset + 4 <= len(data):
        if data[offset] != 0xFF:
            raise CaptureError("malformed JPEG marker stream")
        marker = data[offset + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            offset += 2
            continue
        (length,) = struct.unpack(">H", data[offset + 2 : offset + 4])
        segment = data[offset + 4 : offset + 2 + length]
        if marker == 0xE1 and segment.startswith(b"Exif\x00\x00"):
            has_gps = has_gps or _exif_has_gps(segment[6:])
        if marker == 0xE1 and segment.startswith(XMP_NAMESPACE):
            has_gps = has_gps or b"GPS" in segment
        if marker in SOF_MARKERS:
            height, width = struct.unpack(">HH", segment[1:5])
            return width, height, has_gps
        if marker == 0xDA:
            break
        offset += 2 + length
    raise CaptureError("JPEG has no frame header")


def _exif_has_gps(tiff: bytes) -> bool:
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return False
    endian = "<" if tiff[:2] == b"II" else ">"
    (ifd_offset,) = struct.unpack(endian + "I", tiff[4:8])
    if ifd_offset + 2 > len(tiff):
        return False
    (count,) = struct.unpack(endian + "H", tiff[ifd_offset : ifd_offset + 2])
    for index in range(count):
        start = ifd_offset + 2 + 12 * index
        if start + 2 > len(tiff):
            break
        (tag,) = struct.unpack(endian + "H", tiff[start : start + 2])
        if tag == EXIF_GPS_IFD_TAG:
            return True
    return False


def float32_stats(data: bytes) -> dict[str, object]:
    count = len(data) // 4
    values = struct.unpack(f"<{count}f", data)
    finite = [v for v in values if math.isfinite(v)]
    positive = [v for v in finite if v > 0]
    return {
        "elements": count,
        "finite": len(finite),
        "positive": len(positive),
        "negative": sum(1 for v in finite if v < 0),
        "min_positive_m": min(positive) if positive else None,
        "max_m": max(finite) if finite else None,
    }


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_session(package: Path) -> dict[str, object]:
    path = package / SESSION_FILE
    if not path.is_file():
        raise CaptureError(f"missing {SESSION_FILE}")
    session = _load_json(path.read_text(encoding="utf-8"), SESSION_FILE)
    if not isinstance(session, dict):
        raise CaptureError(f"{SESSION_FILE}: expected object")
    missing = SESSION_KEYS - set(session)
    if missing:
        raise CaptureError(f"{SESSION_FILE}: missing keys {sorted(missing)}")
    if session["schema_version"] != SCHEMA_VERSION:
        raise CaptureError(f"unsupported schema_version {session['schema_version']!r}")
    if session["status"] != "complete":
        raise CaptureError(f"capture status is {session['status']!r}, not complete")
    counts = session["counts"]
    if not isinstance(counts, dict) or COUNT_KEYS - set(counts):
        raise CaptureError(f"{SESSION_FILE}: counts must contain {sorted(COUNT_KEYS)}")
    for key in COUNT_KEYS - {"dropped_sample_indices", "skipped_sample_indices"}:
        if type(counts[key]) is not int or counts[key] < 0:
            raise CaptureError(f"counts.{key}: expected non-negative integer")
    for key in ("dropped_sample_indices", "skipped_sample_indices"):
        if not isinstance(counts[key], list) or any(
            type(i) is not int or i < 0 for i in counts[key]
        ):
            raise CaptureError(f"counts.{key}: expected list of indices")
    sampling = session["sampling"]
    if not isinstance(sampling, dict) or not (
        type(sampling.get("requested_saved_fps")) in (int, float)
        and sampling["requested_saved_fps"] > 0
    ):
        raise CaptureError("sampling.requested_saved_fps must be positive")
    device = session["device"]
    if (
        not isinstance(device, dict)
        or not set(device) <= DEVICE_KEYS
        or not all(isinstance(v, str) for v in device.values())
    ):
        raise CaptureError(f"device may only contain string keys {sorted(DEVICE_KEYS)}")
    arkit = session["arkit"]
    if not isinstance(arkit, dict) or arkit.get("run_calls_during_recording", 0) != 0:
        raise CaptureError("arkit.run_calls_during_recording must be 0")
    privacy = session["privacy"]
    if not isinstance(privacy, dict) or privacy.get("location_requested") is not False:
        raise CaptureError("privacy.location_requested must be false")
    return session


def load_frames(package: Path) -> list[dict[str, object]]:
    path = package / FRAMES_FILE
    if not path.is_file():
        raise CaptureError(f"missing {FRAMES_FILE}")
    frames = []
    for line_number, line in enumerate(
        path.read_text(encoding="utf-8").splitlines(), start=1
    ):
        if not line.strip():
            raise CaptureError(f"{FRAMES_FILE}:{line_number}: blank line")
        record = _load_json(line, f"{FRAMES_FILE}:{line_number}")
        if not isinstance(record, dict) or set(record) != FRAME_KEYS:
            raise CaptureError(
                f"{FRAMES_FILE}:{line_number}: keys must be {sorted(FRAME_KEYS)}"
            )
        frames.append(record)
    return frames


def verify_frame(
    package: Path, record: dict[str, object], expected_index: int
) -> dict[str, object]:
    where = f"frame {expected_index}"
    if (
        type(record["frame_index"]) is not int
        or record["frame_index"] != expected_index
    ):
        raise CaptureError(f"{where}: frame_index must be contiguous from 0")
    timestamp = record["ar_timestamp"]
    if type(timestamp) not in (int, float) or not math.isfinite(timestamp):
        raise CaptureError(f"{where}: ar_timestamp must be finite")
    tracking = record["tracking"]
    if (
        not isinstance(tracking, dict)
        or tracking.get("state") not in TRACKING_STATES
        or tracking.get("reason", None) not in TRACKING_REASONS
        or tracking.get("world_mapping_status", "unknown") not in WORLD_MAPPING_STATUSES
    ):
        raise CaptureError(f"{where}: invalid tracking state")

    rgb = record["rgb"]
    if not isinstance(rgb, dict):
        raise CaptureError(f"{where}: rgb must be an object")
    rgb_w = _positive_int(rgb.get("width"), f"{where}.rgb.width")
    rgb_h = _positive_int(rgb.get("height"), f"{where}.rgb.height")
    validate_transform(record["camera_transform"], f"{where}.camera_transform")
    validate_intrinsics(record["camera_intrinsics"], rgb_w, rgb_h, f"{where}.K")

    depth_stats = {}
    for stream, (_, _, element_bytes) in STREAMS.items():
        entry = record[stream]
        if entry is None:
            if stream in REQUIRED_STREAMS:
                raise CaptureError(f"{where}: {stream} is required")
            continue
        if not isinstance(entry, dict):
            raise CaptureError(f"{where}.{stream}: expected object or null")
        expected = expected_stream_path(stream, expected_index)
        if entry.get("path") != expected:
            raise CaptureError(f"{where}.{stream}: path must be {expected}")
        path = safe_relative_path(package, entry["path"], f"{where}.{stream}")
        if not path.is_file():
            raise CaptureError(f"{where}.{stream}: missing file {expected}")
        width = _positive_int(entry.get("width"), f"{where}.{stream}.width")
        height = _positive_int(entry.get("height"), f"{where}.{stream}.height")
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() != entry.get("sha256"):
            raise CaptureError(f"{where}.{stream}: sha256 mismatch")
        if element_bytes is None:
            jpeg_w, jpeg_h, has_gps = jpeg_info(data)
            if (jpeg_w, jpeg_h) != (rgb_w, rgb_h) or (width, height) != (
                rgb_w,
                rgb_h,
            ):
                raise CaptureError(f"{where}.rgb: JPEG size differs from record")
            if has_gps:
                raise CaptureError(f"{where}.rgb: JPEG contains GPS EXIF")
        elif len(data) != width * height * element_bytes:
            raise CaptureError(
                f"{where}.{stream}: {len(data)} bytes != "
                f"{width}x{height}x{element_bytes}"
            )
        elif stream.startswith("confidence") and any(b > 2 for b in data):
            raise CaptureError(f"{where}.{stream}: value outside ARConfidenceLevel")
        if stream.startswith("depth"):
            depth_stats[stream] = float32_stats(data)
    for confidence, depth in (
        ("confidence_raw", "depth_raw"),
        ("confidence_smoothed", "depth_smoothed"),
    ):
        entry = record[confidence]
        if entry is not None and (entry["width"], entry["height"]) != (
            record[depth]["width"],
            record[depth]["height"],
        ):
            raise CaptureError(f"{where}: {confidence} size differs from {depth}")
    rgb_aspect = rgb_w / rgb_h
    for depth in ("depth_raw", "depth_smoothed"):
        depth_aspect = record[depth]["width"] / record[depth]["height"]
        if abs(depth_aspect / rgb_aspect - 1.0) > ASPECT_TOLERANCE:
            raise CaptureError(
                f"{where}: {depth} aspect ratio differs from rgb; depth must cover "
                "the rgb field of view for intrinsics scaling"
            )
    return depth_stats


def verify_checksums(package: Path) -> str:
    path = package / CHECKSUMS_FILE
    if not path.is_file():
        raise CaptureError(f"missing {CHECKSUMS_FILE}")
    listed: dict[str, str] = {}
    previous = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        match = CHECKSUM_LINE.match(line)
        if not match:
            raise CaptureError(f"{CHECKSUMS_FILE}: malformed line {line!r}")
        digest, relative = match.groups()
        safe_relative_path(package, relative, CHECKSUMS_FILE)
        if relative <= previous:
            raise CaptureError(f"{CHECKSUMS_FILE}: paths must be unique and sorted")
        previous = relative
        listed[relative] = digest
    actual = set()
    for file in package.rglob("*"):
        if file.is_symlink():
            raise CaptureError(f"symlink not allowed: {file.relative_to(package)}")
        if file.is_file():
            actual.add(file.relative_to(package).as_posix())
    actual.discard(CHECKSUMS_FILE)
    if actual != set(listed):
        raise CaptureError(
            f"{CHECKSUMS_FILE}: unlisted {sorted(actual - set(listed))[:5]}, "
            f"missing {sorted(set(listed) - actual)[:5]}"
        )
    for relative, digest in listed.items():
        if sha256_file(package / relative) != digest:
            raise CaptureError(f"{CHECKSUMS_FILE}: hash mismatch for {relative}")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_package(package: Path) -> dict[str, object]:
    package = Path(package)
    if not package.is_dir() or package.is_symlink():
        raise CaptureError(f"package is not a directory: {package}")
    session = load_session(package)
    package_digest = verify_checksums(package)
    frames = load_frames(package)
    counts = session["counts"]
    if not frames:
        raise CaptureError("capture contains no saved frames")
    if counts["saved_frames"] != len(frames):
        raise CaptureError("counts.saved_frames differs from frames.jsonl")
    if counts["dropped_sampled_frames"] != len(counts["dropped_sample_indices"]):
        raise CaptureError("dropped_sampled_frames differs from its index list")
    if counts["skipped_missing_depth"] != len(counts["skipped_sample_indices"]):
        raise CaptureError("skipped_missing_depth differs from its index list")

    depth_totals: dict[str, dict[str, int]] = {}
    previous_timestamp = -math.inf
    sample_indices = []
    tracking_counts: dict[str, int] = {}
    for index, record in enumerate(frames):
        stats = verify_frame(package, record, index)
        if record["ar_timestamp"] <= previous_timestamp:
            raise CaptureError(f"frame {index}: ar_timestamp not strictly increasing")
        previous_timestamp = record["ar_timestamp"]
        sample_index = record["sample_index"]
        if type(sample_index) is not int or sample_index < 0:
            raise CaptureError(f"frame {index}: invalid sample_index")
        sample_indices.append(sample_index)
        state = record["tracking"]["state"]
        tracking_counts[state] = tracking_counts.get(state, 0) + 1
        for stream, values in stats.items():
            total = depth_totals.setdefault(stream, {})
            for key in ("elements", "finite", "positive", "negative"):
                total[key] = total.get(key, 0) + values[key]

    accounted = (
        sample_indices
        + counts["dropped_sample_indices"]
        + counts["skipped_sample_indices"]
    )
    if sorted(accounted) != list(range(counts["sampled_frames"])):
        raise CaptureError(
            "sample accounting mismatch: saved + dropped + skipped indices must "
            "partition range(sampled_frames)"
        )
    if sample_indices != sorted(sample_indices):
        raise CaptureError("sample_index must increase with frame_index")
    duration = frames[-1]["ar_timestamp"] - frames[0]["ar_timestamp"]
    return {
        "status": "pass",
        "schema_version": SCHEMA_VERSION,
        "session_id": session["session_id"],
        "package_digest_sha256": package_digest,
        "saved_frames": len(frames),
        "sampled_frames": counts["sampled_frames"],
        "dropped_sampled_frames": counts["dropped_sampled_frames"],
        "skipped_missing_depth": counts["skipped_missing_depth"],
        "ar_frames_received": counts["ar_frames_received"],
        "requested_saved_fps": session["sampling"]["requested_saved_fps"],
        "observed_saved_fps": (len(frames) - 1) / duration if duration > 0 else None,
        "ar_duration_seconds": duration,
        "tracking_states": tracking_counts,
        "depth": depth_totals,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, help="path to <session>.rrcapture")
    args = parser.parse_args(argv)
    try:
        report = verify_package(args.package)
    except (CaptureError, OSError, UnicodeDecodeError, struct.error) as exc:
        print(json.dumps({"status": "fail", "error": str(exc)}))
        return 1
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
