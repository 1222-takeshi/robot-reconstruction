from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.extract_frames import (
    extract_frames,
    frame_name,
    validate_options,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "extract_frames.py"


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(command, check=True, text=True, capture_output=True)


@pytest.fixture
def synthetic_videos(tmp_path: Path) -> tuple[Path, Path]:
    source = tmp_path / "source.mov"
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-display_rotation",
            "90",
            "-i",
            "testsrc=size=8x4:rate=4:duration=2",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-shortest",
            "-c:v",
            "mpeg4",
            "-q:v",
            "3",
            "-c:a",
            "aac",
            "-metadata",
            "location=synthetic-test-location",
            str(source),
        ]
    )
    front = tmp_path / "front.mov"
    back = tmp_path / "back.mov"
    front.write_bytes(source.read_bytes())
    back.write_bytes(source.read_bytes())
    return front, back


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _output_probe(path: Path) -> dict[str, object]:
    result = _run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=width,height,pix_fmt,color_range:stream_tags",
            "-show_entries",
            "format_tags",
            "-of",
            "json",
            str(path),
        ]
    )
    return json.loads(result.stdout)


def test_cli_requires_input_and_fps() -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "--output", "/tmp/session"],
        check=False,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "--input" in result.stderr
    assert "--fps" in result.stderr


def test_input_and_time_fps_validation(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="does not exist"):
        extract_frames(tmp_path / "missing.mov", tmp_path / "session", 0, 1, 1)
    with pytest.raises(ValueError, match="start"):
        validate_options(-1, 1, 1, 2)
    with pytest.raises(ValueError, match="end"):
        validate_options(1, 1, 1, 2)
    with pytest.raises(ValueError, match="end"):
        validate_options(2, 3, 1, 2)
    with pytest.raises(ValueError, match="fps"):
        validate_options(0, 1, 0, 2)


def test_frame_names_are_ordered_and_timestamped() -> None:
    assert frame_name(1, 0) == "frame_000001_t000000_000000.jpg"
    assert frame_name(12, 1.25) == "frame_000012_t000001_250000.jpg"


def test_extraction_is_isolated_and_accounts_for_frames(
    synthetic_videos: tuple[Path, Path], tmp_path: Path
) -> None:
    front, back = synthetic_videos
    front_hash = _sha256(front)
    back_hash = _sha256(back)
    front_output = tmp_path / "front-session"
    back_output = tmp_path / "back-session"

    front_metadata = extract_frames(front, front_output, 0.25, 1.25, 2)
    back_metadata = extract_frames(back, back_output, 0.25, 1.25, 2)

    assert front_metadata["session_id"] == "front-session"
    assert back_metadata["session_id"] == "back-session"
    assert front_metadata["source"]["filename"] == "front.mov"
    assert back_metadata["source"]["filename"] == "back.mov"
    assert front_metadata["frame_count"] == len(front_metadata["frames"]) == 2
    assert back_metadata["frame_count"] == len(back_metadata["frames"]) == 2
    assert [frame["timestamp_seconds"] for frame in front_metadata["frames"]] == [
        0.25,
        0.75,
    ]
    assert [frame["timestamp_seconds"] for frame in back_metadata["frames"]] == [
        0.25,
        0.75,
    ]
    assert {
        front_output / frame["filename"] for frame in front_metadata["frames"]
    }.isdisjoint({back_output / frame["filename"] for frame in back_metadata["frames"]})
    assert sorted((front_output / "frames").iterdir())
    assert sorted((back_output / "frames").iterdir())
    assert _sha256(front) == front_hash
    assert _sha256(back) == back_hash

    with pytest.raises(ValueError, match="must be empty"):
        extract_frames(front, front_output, 0, 1, 1)


def test_orientation_conversion_and_metadata_stripping(
    synthetic_videos: tuple[Path, Path], tmp_path: Path
) -> None:
    source, _ = synthetic_videos
    output = tmp_path / "session"
    metadata = extract_frames(source, output, 0, 1, 2)

    assert metadata["source"]["display_resolution"] == {"width": 4, "height": 8}
    assert metadata["source"]["output_resolution"] == {"width": 4, "height": 8}
    assert metadata["extraction"]["output_pixel_format"] == "yuvj420p"
    assert metadata["extraction"]["metadata_stripped"] is True
    assert metadata["extraction"]["selected_video_stream"] == "0:v:0"
    frame = output / metadata["frames"][0]["filename"]
    probe = _output_probe(frame)
    stream = probe["streams"][0]
    assert stream["width"] == 4
    assert stream["height"] == 8
    assert stream["pix_fmt"] == "yuvj420p"
    assert stream.get("tags", {}) == {}
    assert probe.get("format", {}).get("tags", {}) == {}
    assert "location" not in json.dumps(metadata).lower()


def test_cli_rejects_invalid_fps_for_existing_input(
    synthetic_videos: tuple[Path, Path], tmp_path: Path
) -> None:
    source, _ = synthetic_videos
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--input",
            str(source),
            "--output",
            str(tmp_path / "session"),
            "--fps",
            "0",
        ],
        check=False,
        text=True,
        capture_output=True,
    )
    assert result.returncode == 2
    assert "fps must be > 0" in result.stderr
