#!/usr/bin/env python3
"""Extract deterministic, display-oriented JPEG frames from one video session."""

from __future__ import annotations

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HDR_CONVERSION_FILTER = (
    "zscale=transfer=linear:npl=100,"
    "format=gbrpf32le,"
    "tonemap=tonemap=mobius:param=0.3:desat=0,"
    "zscale=primaries=bt709:transfer=bt709:matrix=bt709:range=full,"
    "format=yuvj420p"
)
SDR_CONVERSION_FILTER = "format=yuvj420p"
JPEG_QUALITY = "2"


@dataclass(frozen=True)
class SourceVideo:
    filename: str
    encoded_width: int
    encoded_height: int
    display_width: int
    display_height: int
    frame_rate: str
    frame_rate_fps: float
    duration_seconds: float
    codec: str
    profile: str | None
    pixel_format: str | None
    color_space: str | None
    color_transfer: str | None
    color_primaries: str | None
    rotation_degrees: int
    has_dolby_vision: bool


def _run(command: list[str], *, error_prefix: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(command, check=True, text=True, capture_output=True)
    except FileNotFoundError as exc:
        raise RuntimeError(f"{error_prefix}: command not found: {command[0]}") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or exc.stdout or "").strip().splitlines()
        suffix = f": {detail[-1]}" if detail else ""
        raise RuntimeError(f"{error_prefix}{suffix}") from exc


def _probe_json(command: list[str]) -> dict[str, Any]:
    return json.loads(_run(command, error_prefix="ffprobe failed").stdout)


def _fraction(value: str | None) -> float:
    if not value:
        return 0.0
    if "/" in value:
        numerator, denominator = value.split("/", 1)
        return float(numerator) / float(denominator)
    return float(value)


def _rotation(stream: dict[str, Any]) -> int:
    for side_data in stream.get("side_data_list", []):
        if side_data.get("side_data_type") == "Display Matrix":
            return round(float(side_data.get("rotation", 0)))
    return 0


def probe_source(path: Path) -> SourceVideo:
    if not path.is_file():
        raise ValueError(f"input file does not exist: {path}")

    stream_data = _probe_json(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=index,codec_name,profile,width,height,pix_fmt,r_frame_rate,avg_frame_rate,duration,color_space,color_transfer,color_primaries:stream_side_data=side_data_type,rotation",
            "-of",
            "json",
            str(path),
        ]
    )
    streams = stream_data.get("streams", [])
    if not streams:
        raise ValueError(f"input has no primary video stream: {path}")

    stream = streams[0]
    format_data = _probe_json(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(path),
        ]
    )
    duration = float(stream.get("duration") or format_data["format"]["duration"])
    rotation = _rotation(stream)
    quarter_turns = abs(rotation) % 180 == 90
    encoded_width = int(stream["width"])
    encoded_height = int(stream["height"])
    frame_rate = stream.get("r_frame_rate") or stream.get("avg_frame_rate") or "0/1"
    return SourceVideo(
        filename=path.name,
        encoded_width=encoded_width,
        encoded_height=encoded_height,
        display_width=encoded_height if quarter_turns else encoded_width,
        display_height=encoded_width if quarter_turns else encoded_height,
        frame_rate=frame_rate,
        frame_rate_fps=_fraction(frame_rate),
        duration_seconds=duration,
        codec=stream["codec_name"],
        profile=stream.get("profile"),
        pixel_format=stream.get("pix_fmt"),
        color_space=stream.get("color_space"),
        color_transfer=stream.get("color_transfer"),
        color_primaries=stream.get("color_primaries"),
        rotation_degrees=rotation,
        has_dolby_vision=any(
            data.get("side_data_type") == "DOVI configuration record"
            for data in stream.get("side_data_list", [])
        ),
    )


def _finite_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a number") from exc
    if not math.isfinite(parsed):
        raise argparse.ArgumentTypeError("must be finite")
    return parsed


def validate_options(
    start: float, end: float | None, fps: float, duration: float
) -> float:
    if start < 0:
        raise ValueError("start must be >= 0")
    if fps <= 0:
        raise ValueError("fps must be > 0")
    resolved_end = duration if end is None else end
    if resolved_end <= start:
        raise ValueError("end must be greater than start")
    if resolved_end > duration + 1e-6:
        raise ValueError("end must not exceed source duration")
    return min(resolved_end, duration)


def frame_name(index: int, timestamp_seconds: float) -> str:
    timestamp = f"{timestamp_seconds:013.6f}".replace(".", "_")
    return f"frame_{index:06d}_t{timestamp}.jpg"


def conversion_filter(source: SourceVideo) -> str:
    if source.color_transfer in {"arib-std-b67", "smpte2084"}:
        return HDR_CONVERSION_FILTER
    return SDR_CONVERSION_FILTER


def _ffmpeg_version() -> str:
    return _run(
        ["ffmpeg", "-version"], error_prefix="ffmpeg version lookup failed"
    ).stdout.splitlines()[0]


def _ensure_empty_output(output: Path, input_path: Path) -> None:
    if output.exists() and not output.is_dir():
        raise ValueError(f"output must be a directory: {output}")
    if output.resolve() == input_path.resolve():
        raise ValueError("output directory must differ from input file")
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError(f"output session directory must be empty: {output}")


def _metadata(
    source: SourceVideo,
    output: Path,
    start: float,
    end: float,
    fps: float,
    frames: list[dict[str, Any]],
    selected_filter: str,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "session_id": output.name,
        "source": {
            "filename": source.filename,
            "encoded_resolution": {
                "width": source.encoded_width,
                "height": source.encoded_height,
            },
            "display_resolution": {
                "width": source.display_width,
                "height": source.display_height,
            },
            "output_resolution": {
                "width": source.display_width,
                "height": source.display_height,
            },
            "frame_rate": source.frame_rate,
            "frame_rate_fps": source.frame_rate_fps,
            "duration_seconds": source.duration_seconds,
            "codec": source.codec,
            "profile": source.profile,
            "pixel_format": source.pixel_format,
            "color_space": source.color_space,
            "color_transfer": source.color_transfer,
            "color_primaries": source.color_primaries,
            "rotation_degrees": source.rotation_degrees,
            "dolby_vision_metadata": source.has_dolby_vision,
        },
        "extraction": {
            "start_seconds": start,
            "end_seconds": end,
            "fps": fps,
            "selected_video_stream": "0:v:0",
            "orientation": "ffmpeg autorotate",
            "conversion_filter": selected_filter,
            "output_format": "jpeg",
            "jpeg_quality": int(JPEG_QUALITY),
            "output_pixel_format": "yuvj420p",
            "metadata_stripped": True,
            "ffmpeg_version": _ffmpeg_version(),
        },
        "frame_count": len(frames),
        "frames": frames,
    }


def extract_frames(
    input_path: Path, output: Path, start: float, end: float | None, fps: float
) -> dict[str, Any]:
    input_path = input_path.expanduser().resolve()
    output = output.expanduser()
    source = probe_source(input_path)
    resolved_end = validate_options(start, end, fps, source.duration_seconds)
    _ensure_empty_output(output, input_path)

    temp_dir = Path(tempfile.mkdtemp(prefix=".frames-", dir=output))
    pattern = temp_dir / "tmp_%06d.jpg"
    selected_filter = conversion_filter(source)
    frame_dir = output / "frames"
    metadata_path = output / "metadata.json"
    command = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-autorotate",
        "1",
        "-i",
        str(input_path),
        "-map",
        "0:v:0",
        "-an",
        "-sn",
        "-dn",
        "-vf",
        (
            f"trim=start={start:.9f}:end={resolved_end:.9f},"
            f"setpts=PTS-STARTPTS,fps={fps:.12g},{selected_filter}"
        ),
        "-fps_mode",
        "vfr",
        "-map_metadata",
        "-1",
        "-map_chapters",
        "-1",
        "-c:v",
        "mjpeg",
        "-q:v",
        JPEG_QUALITY,
        "-pix_fmt",
        "yuvj420p",
        str(pattern),
    ]
    try:
        _run(command, error_prefix="ffmpeg extraction failed")
        temporary_frames = sorted(temp_dir.glob("tmp_*.jpg"))
        if not temporary_frames:
            raise RuntimeError("ffmpeg produced no frames")

        frame_dir.mkdir()
        frames = []
        for index, temporary_frame in enumerate(temporary_frames, start=1):
            timestamp = start + (index - 1) / fps
            if timestamp >= resolved_end + 1e-6:
                raise RuntimeError("frame timestamp exceeded end time")
            name = frame_name(index, timestamp)
            destination = frame_dir / name
            temporary_frame.rename(destination)
            frames.append(
                {"filename": f"frames/{name}", "timestamp_seconds": timestamp}
            )
        temp_dir.rmdir()

        metadata = _metadata(
            source, output, start, resolved_end, fps, frames, selected_filter
        )
        metadata_path.write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return metadata
    except Exception:
        shutil.rmtree(temp_dir, ignore_errors=True)
        shutil.rmtree(frame_dir, ignore_errors=True)
        metadata_path.unlink(missing_ok=True)
        raise


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path, help="source video path")
    parser.add_argument(
        "--output", required=True, type=Path, help="empty session output directory"
    )
    parser.add_argument(
        "--start", type=_finite_float, default=0.0, help="start time in seconds"
    )
    parser.add_argument(
        "--end", type=_finite_float, help="exclusive end time in seconds"
    )
    parser.add_argument(
        "--fps", required=True, type=_finite_float, help="output frames per second"
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        metadata = extract_frames(
            args.input, args.output, args.start, args.end, args.fps
        )
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        json.dumps({"output": str(args.output), "frame_count": metadata["frame_count"]})
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
