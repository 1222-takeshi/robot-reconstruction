#!/usr/bin/env python3
"""Write diagnostic, non-destructive image metrics for one extracted session."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageStat

HASH_WIDTH = 9
HASH_HEIGHT = 8
SHARPNESS_MAX_DIMENSION = 512
CSV_FIELDS = (
    "session",
    "preparation_id",
    "source_filename",
    "frame",
    "timestamp_seconds",
    "sharpness",
    "brightness",
    "contrast",
    "similarity_to_previous",
)


class MetadataError(ValueError):
    """Raised when extraction metadata cannot safely trace a frame sequence."""


def _grayscale(image_path: Path) -> Image.Image:
    with Image.open(image_path) as image:
        return image.convert("L")


def _scaled_for_sharpness(image: Image.Image) -> Image.Image:
    scale = min(1.0, SHARPNESS_MAX_DIMENSION / max(image.size))
    if scale == 1.0:
        return image
    size = tuple(max(1, round(dimension * scale)) for dimension in image.size)
    return image.resize(size, Image.Resampling.BILINEAR)


def sharpness(image: Image.Image) -> float:
    """Return variance of a four-neighbour Laplacian on fixed-size luminance."""
    image = _scaled_for_sharpness(image)
    width, height = image.size
    if width < 3 or height < 3:
        return 0.0
    pixels = image.load()
    values = [
        4 * pixels[x, y]
        - pixels[x - 1, y]
        - pixels[x + 1, y]
        - pixels[x, y - 1]
        - pixels[x, y + 1]
        for y in range(1, height - 1)
        for x in range(1, width - 1)
    ]
    return statistics.pvariance(values)


def brightness_and_contrast(image: Image.Image) -> tuple[float, float]:
    stats = ImageStat.Stat(image)
    return stats.mean[0], stats.stddev[0]


def perceptual_hash(image: Image.Image) -> int:
    pixels = image.resize((HASH_WIDTH, HASH_HEIGHT), Image.Resampling.LANCZOS).load()
    value = 0
    for y in range(HASH_HEIGHT):
        for x in range(HASH_WIDTH - 1):
            value = (value << 1) | (pixels[x, y] >= pixels[x + 1, y])
    return value


def similarity(first_hash: int, second_hash: int) -> float:
    return 1.0 - ((first_hash ^ second_hash).bit_count() / (HASH_HEIGHT * 8))


def _load_frames(session_dir: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    metadata_path = session_dir / "metadata.json"
    try:
        metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ValueError(f"metadata file does not exist: {metadata_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"metadata is not valid JSON: {metadata_path}") from exc

    if not isinstance(metadata, dict):
        raise MetadataError("metadata must be an object")
    frames = metadata.get("frames")
    source = metadata.get("source")
    if not isinstance(frames, list) or not isinstance(source, dict):
        raise MetadataError("metadata must contain frames and source")
    if metadata.get("frame_count") != len(frames):
        raise MetadataError("metadata frame_count does not match frames")

    previous_timestamp = -math.inf
    checked_frames = []
    for frame in frames:
        if not isinstance(frame, dict):
            raise MetadataError("metadata frame must be an object")
        filename = frame.get("filename")
        timestamp = frame.get("timestamp_seconds")
        if not isinstance(filename, str) or type(timestamp) not in (int, float):
            raise MetadataError(
                "metadata frame requires filename and timestamp_seconds"
            )
        if not math.isfinite(timestamp) or timestamp <= previous_timestamp:
            raise MetadataError(
                "metadata timestamps must be finite and strictly increasing"
            )
        image_path = (session_dir / filename).resolve()
        if session_dir.resolve() not in image_path.parents or not image_path.is_file():
            raise MetadataError(
                f"metadata frame does not name a session image: {filename}"
            )
        checked_frames.append(
            {"filename": filename, "timestamp_seconds": float(timestamp)}
        )
        previous_timestamp = timestamp
    if not isinstance(source.get("filename"), str):
        raise MetadataError("metadata source requires filename")
    return metadata, checked_frames


def _prepare_output(session_dir: Path, output_dir: Path) -> None:
    if (
        output_dir.resolve() == session_dir.resolve()
        or session_dir.resolve() in output_dir.resolve().parents
    ):
        raise ValueError("output directory must be outside the input session")
    if output_dir.exists() and (not output_dir.is_dir() or any(output_dir.iterdir())):
        raise ValueError("output directory must be new or empty")
    output_dir.mkdir(parents=True, exist_ok=True)


def _distribution(values: list[float]) -> dict[str, float] | None:
    if not values:
        return None
    return {
        "min": min(values),
        "max": max(values),
        "mean": statistics.fmean(values),
        "median": statistics.median(values),
    }


def analyze_session(session_dir: Path, output_dir: Path) -> dict[str, Any]:
    """Analyze one session without writing inside it or changing its images."""
    session_dir = session_dir.expanduser().resolve()
    if not session_dir.is_dir():
        raise ValueError(f"session directory does not exist: {session_dir}")
    metadata, frames = _load_frames(session_dir)
    _prepare_output(session_dir, output_dir.expanduser())
    session = session_dir.parent.name
    preparation_id = session_dir.name
    previous_hash: int | None = None
    rows = []
    for frame in frames:
        image = _grayscale(session_dir / frame["filename"])
        frame_hash = perceptual_hash(image)
        brightness, contrast = brightness_and_contrast(image)
        rows.append(
            {
                "session": session,
                "preparation_id": preparation_id,
                "source_filename": metadata["source"]["filename"],
                "frame": frame["filename"],
                "timestamp_seconds": frame["timestamp_seconds"],
                "sharpness": sharpness(image),
                "brightness": brightness,
                "contrast": contrast,
                "similarity_to_previous": (
                    None
                    if previous_hash is None
                    else similarity(previous_hash, frame_hash)
                ),
            }
        )
        previous_hash = frame_hash

    with (output_dir / "frame_metrics.csv").open(
        "w", newline="", encoding="utf-8"
    ) as file:
        writer = csv.DictWriter(file, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "schema_version": 1,
        "session": session,
        "preparation_id": preparation_id,
        "source_filename": metadata["source"]["filename"],
        "frame_count": len(rows),
        "metrics": {
            key: _distribution([row[key] for row in rows if row[key] is not None])
            for key in ("sharpness", "brightness", "contrast", "similarity_to_previous")
        },
    }
    (output_dir / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=Path, help="prepared session")
    parser.add_argument(
        "--output", required=True, type=Path, help="new analysis output"
    )
    args = parser.parse_args(argv)
    try:
        print(
            json.dumps(analyze_session(args.session, args.output), ensure_ascii=False)
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
