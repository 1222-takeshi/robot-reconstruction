#!/usr/bin/env python3
"""Back-project verified .rrcapture depth into an ARKit world-frame PLY.

Sensor-data correctness smoke test only: no ICP, no pose optimisation, no
rescaling. Every point is computed directly from recorded depth (meters),
intrinsics, and the native ARKit camera-to-world transform.

Convention (docs/iphone-capture.md):
  image pixel (u right, v down)  ->  OpenCV-style ray K^-1 [u, v, 1] * d
  ARKit camera = (x, -y, -z) of that ray   (camera looks down -Z, +Y up)
  world = camera_transform @ [camera, 1]   (row-major camera-to-world)
"""

from __future__ import annotations

import argparse
import json
import math
import struct
import sys
from pathlib import Path

try:
    from scripts.verify_rrcapture import (
        CaptureError,
        load_frames,
        safe_relative_path,
        verify_package,
    )
except ModuleNotFoundError:  # Direct execution places scripts/ on sys.path.
    from verify_rrcapture import (  # type: ignore[no-redef]
        CaptureError,
        load_frames,
        safe_relative_path,
        verify_package,
    )

CONFIDENCE_LEVELS = {"low": 0, "medium": 1, "high": 2}


def scale_intrinsics(
    intrinsics: list[list[float]],
    rgb_size: tuple[int, int],
    depth_size: tuple[int, int],
) -> tuple[float, float, float, float]:
    """Scale RGB-resolution K to the depth map (same field of view)."""
    sx = depth_size[0] / rgb_size[0]
    sy = depth_size[1] / rgb_size[1]
    return (
        intrinsics[0][0] * sx,
        intrinsics[1][1] * sy,
        intrinsics[0][2] * sx,
        intrinsics[1][2] * sy,
    )


def unproject(
    u: float, v: float, depth: float, fx: float, fy: float, cx: float, cy: float
) -> tuple[float, float, float]:
    """Pixel coordinates + z-depth (meters) -> ARKit camera-space point."""
    x = (u - cx) / fx * depth
    y = (v - cy) / fy * depth
    return (x, -y, -depth)


def transform_point(
    matrix: list[list[float]], point: tuple[float, float, float]
) -> tuple[float, float, float]:
    """Apply a row-major 4x4 rigid transform to a 3D point."""
    x, y, z = point
    return tuple(
        matrix[row][0] * x + matrix[row][1] * y + matrix[row][2] * z + matrix[row][3]
        for row in range(3)
    )


def select_frames(
    frames: list[dict[str, object]],
    indices: list[int] | None,
    every: int,
    include_limited: bool,
) -> list[dict[str, object]]:
    if indices is not None:
        by_index = {frame["frame_index"]: frame for frame in frames}
        missing = [i for i in indices if i not in by_index]
        if missing:
            raise CaptureError(f"requested frames not in capture: {missing}")
        chosen = [by_index[i] for i in indices]
    else:
        chosen = frames[::every]
    if not include_limited:
        chosen = [f for f in chosen if f["tracking"]["state"] == "normal"]
    if not chosen:
        raise CaptureError("no frames selected (tracking filter may exclude all)")
    return chosen


def frame_points(
    package: Path,
    frame: dict[str, object],
    depth_stream: str,
    min_confidence: int,
    stride: int,
    max_depth: float | None,
) -> tuple[list[tuple[float, float, float]], list[int]]:
    depth_entry = frame[depth_stream]
    confidence_stream = depth_stream.replace("depth", "confidence")
    confidence_entry = frame[confidence_stream]
    if min_confidence > 0 and confidence_entry is None:
        raise CaptureError(
            f"frame {frame['frame_index']}: {confidence_stream} missing but "
            "confidence filtering was requested"
        )
    width, height = depth_entry["width"], depth_entry["height"]
    depth_bytes = safe_relative_path(package, depth_entry["path"], "depth").read_bytes()
    depth = struct.unpack(f"<{width * height}f", depth_bytes)
    confidence = (
        safe_relative_path(package, confidence_entry["path"], "conf").read_bytes()
        if confidence_entry is not None
        else None
    )
    rgb = frame["rgb"]
    fx, fy, cx, cy = scale_intrinsics(
        frame["camera_intrinsics"], (rgb["width"], rgb["height"]), (width, height)
    )
    transform = frame["camera_transform"]
    points: list[tuple[float, float, float]] = []
    levels: list[int] = []
    for row in range(0, height, stride):
        for col in range(0, width, stride):
            offset = row * width + col
            d = depth[offset]
            level = confidence[offset] if confidence is not None else 255
            if not math.isfinite(d) or d <= 0:
                continue
            if max_depth is not None and d > max_depth:
                continue
            if min_confidence > 0 and level < min_confidence:
                continue
            # Depth pixel centre expressed in depth-map pixel units.
            camera = unproject(col + 0.5, row + 0.5, d, fx, fy, cx, cy)
            points.append(transform_point(transform, camera))
            levels.append(level)
    return points, levels


def write_ply(
    path: Path,
    points: list[tuple[float, float, float]],
    confidence: list[int],
    frame_ids: list[int],
) -> None:
    header = (
        "ply\n"
        "format binary_little_endian 1.0\n"
        "comment robot-reconstruction rrcapture_to_pointcloud\n"
        "comment frame=ARKit world, units=meters\n"
        f"element vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar confidence\n"
        "property uint frame_index\n"
        "end_header\n"
    )
    record = struct.Struct("<fffBI")
    with path.open("wb") as handle:
        handle.write(header.encode("ascii"))
        for point, level, frame_id in zip(points, confidence, frame_ids):
            handle.write(record.pack(*point, level, frame_id))


def axis_summary(points: list[tuple[float, float, float]]) -> dict[str, object]:
    summary = {}
    for axis, name in enumerate("xyz"):
        values = sorted(p[axis] for p in points)
        n = len(values)
        summary[name] = {
            "min": values[0],
            "p05": values[int(0.05 * (n - 1))],
            "p50": values[int(0.50 * (n - 1))],
            "p95": values[int(0.95 * (n - 1))],
            "max": values[-1],
        }
    return summary


def convert(
    package: Path,
    output: Path,
    *,
    depth_stream: str,
    min_confidence: str,
    frame_indices: list[int] | None,
    every: int,
    stride: int,
    max_depth: float | None,
    include_limited: bool,
) -> dict[str, object]:
    if output.resolve().is_relative_to(Path(package).resolve()):
        raise CaptureError("--output must not be inside the capture package")
    verification = verify_package(package)
    frames = select_frames(load_frames(package), frame_indices, every, include_limited)
    threshold = CONFIDENCE_LEVELS[min_confidence]
    all_points: list[tuple[float, float, float]] = []
    all_levels: list[int] = []
    all_frames: list[int] = []
    per_frame = []
    for frame in frames:
        points, levels = frame_points(
            package, frame, depth_stream, threshold, stride, max_depth
        )
        all_points.extend(points)
        all_levels.extend(levels)
        all_frames.extend([frame["frame_index"]] * len(points))
        transform = frame["camera_transform"]
        per_frame.append(
            {
                "frame_index": frame["frame_index"],
                "points": len(points),
                "camera_position_m": [transform[r][3] for r in range(3)],
            }
        )
    if not all_points:
        raise CaptureError("no valid depth points after filtering")
    output.parent.mkdir(parents=True, exist_ok=True)
    write_ply(output, all_points, all_levels, all_frames)
    return {
        "status": "pass",
        "package_digest_sha256": verification["package_digest_sha256"],
        "output": str(output),
        "coordinate_frame": "ARKit world (gravity-aligned, +Y up), meters",
        "depth_stream": depth_stream,
        "min_confidence": min_confidence,
        "stride": stride,
        "max_depth_m": max_depth,
        "include_limited_tracking": include_limited,
        "frames_used": [f["frame_index"] for f in frames],
        "point_count": len(all_points),
        "per_frame": per_frame,
        "world_axis_percentiles_m": axis_summary(all_points),
    }


def _frame_list(value: str) -> list[int]:
    try:
        indices = [int(item) for item in value.split(",") if item != ""]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("frames must be comma-separated ints") from exc
    if not indices or any(i < 0 for i in indices) or len(set(indices)) != len(indices):
        raise argparse.ArgumentTypeError("frames must be unique non-negative ints")
    return indices


def _positive(value: str) -> int:
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("package", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="output .ply")
    parser.add_argument(
        "--min-confidence",
        choices=sorted(CONFIDENCE_LEVELS),
        required=True,
        help="ARConfidenceLevel threshold; 'low' keeps every pixel",
    )
    parser.add_argument(
        "--depth", choices=("raw", "smoothed"), default="raw", help="depth stream"
    )
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--frames", type=_frame_list, help="e.g. 0,10,20")
    selection.add_argument("--every", type=_positive, default=1)
    parser.add_argument("--stride", type=_positive, default=1, help="pixel step")
    parser.add_argument("--max-depth", type=float, help="drop points beyond meters")
    parser.add_argument(
        "--include-limited-tracking",
        action="store_true",
        help="also use frames whose tracking state is not normal",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.max_depth is not None and not (
        math.isfinite(args.max_depth) and args.max_depth > 0
    ):
        print(json.dumps({"status": "fail", "error": "--max-depth must be > 0"}))
        return 2
    try:
        summary = convert(
            args.package,
            args.output,
            depth_stream=f"depth_{args.depth}",
            min_confidence=args.min_confidence,
            frame_indices=args.frames,
            every=args.every,
            stride=args.stride,
            max_depth=args.max_depth,
            include_limited=args.include_limited_tracking,
        )
    except (CaptureError, OSError, struct.error, OverflowError) as exc:
        print(json.dumps({"status": "fail", "error": str(exc)}))
        return 1
    print(json.dumps(summary, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
