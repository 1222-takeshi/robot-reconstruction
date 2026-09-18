from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts.analyze_frame_quality import (
    analyze_session,
    brightness_and_contrast,
    perceptual_hash,
    sharpness,
    similarity,
)


def _image(values: list[list[int]]) -> Image.Image:
    image = Image.new("L", (len(values[0]), len(values)))
    image.putdata([value for row in values for value in row])
    return image


def _session(
    tmp_path: Path,
    timestamps: list[float] | None = None,
    *,
    session_name: str = "main-front",
    source_filename: str = "IMG_2077.MOV",
) -> Path:
    timestamps = [1.0, 2.0] if timestamps is None else timestamps
    session = tmp_path / session_name / "photogrammetry-v1"
    frames = session / "frames"
    frames.mkdir(parents=True)
    entries = []
    for index, timestamp in enumerate(timestamps, 1):
        name = f"frames/frame_{index:06d}.pgm"
        _image([[0, 255], [255, 0]] if index == 1 else [[20, 20], [20, 20]]).save(
            session / name
        )
        entries.append({"filename": name, "timestamp_seconds": timestamp})
    (session / "metadata.json").write_text(
        json.dumps(
            {
                "frame_count": len(entries),
                "source": {"filename": source_filename},
                "frames": entries,
            }
        ),
        encoding="utf-8",
    )
    return session


def test_metrics_are_deterministic() -> None:
    patterned = _image(
        [[0, 255, 0, 255], [255, 0, 255, 0], [0, 255, 0, 255], [255, 0, 255, 0]]
    )
    flat = _image([[100, 100, 100], [100, 100, 100], [100, 100, 100]])
    assert sharpness(patterned) == 1040400
    assert sharpness(flat) == 0
    assert brightness_and_contrast(flat) == (100.0, 0.0)


def test_similarity_is_identical_for_identical_images() -> None:
    image = _image([[0, 255] * 5 for _ in range(8)])
    assert similarity(perceptual_hash(image), perceptual_hash(image)) == 1.0
    assert similarity(0, 1) == 63 / 64
    assert similarity(0, (1 << 64) - 1) == 0.0


def test_analysis_preserves_metadata_order_and_does_not_modify_images(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)
    images = sorted((session / "frames").iterdir())
    before = {image: hashlib.sha256(image.read_bytes()).hexdigest() for image in images}
    summary = analyze_session(session, tmp_path / "results" / "main-front")
    with (tmp_path / "results" / "main-front" / "frame_metrics.csv").open() as file:
        rows = list(csv.DictReader(file))
    assert summary["frame_count"] == 2
    assert [row["timestamp_seconds"] for row in rows] == ["1.0", "2.0"]
    assert {row["session"] for row in rows} == {"main-front"}
    assert {row["preparation_id"] for row in rows} == {"photogrammetry-v1"}
    assert {row["source_filename"] for row in rows} == {"IMG_2077.MOV"}
    assert [row["frame"] for row in rows] == [
        "frames/frame_000001.pgm",
        "frames/frame_000002.pgm",
    ]
    assert {
        image: hashlib.sha256(image.read_bytes()).hexdigest() for image in images
    } == before


def test_analysis_uses_metadata_order_not_filename_order(tmp_path: Path) -> None:
    session = _session(tmp_path)
    metadata_path = session / "metadata.json"
    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    metadata["frames"][0]["filename"] = "frames/z-last-by-name.pgm"
    metadata["frames"][1]["filename"] = "frames/a-first-by-name.pgm"
    (session / "frames" / "frame_000001.pgm").rename(
        session / "frames" / "z-last-by-name.pgm"
    )
    (session / "frames" / "frame_000002.pgm").rename(
        session / "frames" / "a-first-by-name.pgm"
    )
    metadata_path.write_text(json.dumps(metadata), encoding="utf-8")
    analyze_session(session, tmp_path / "output")
    with (tmp_path / "output" / "frame_metrics.csv").open() as file:
        rows = list(csv.DictReader(file))
    assert [row["frame"] for row in rows] == [
        "frames/z-last-by-name.pgm",
        "frames/a-first-by-name.pgm",
    ]


def test_sessions_write_to_separate_outputs(tmp_path: Path) -> None:
    first = _session(tmp_path / "first")
    second = _session(
        tmp_path / "second", session_name="backside", source_filename="IMG_2078.MOV"
    )
    analyze_session(first, tmp_path / "results" / "first")
    analyze_session(second, tmp_path / "results" / "second")
    first_summary = json.loads(
        (tmp_path / "results" / "first" / "summary.json").read_text(encoding="utf-8")
    )
    second_summary = json.loads(
        (tmp_path / "results" / "second" / "summary.json").read_text(encoding="utf-8")
    )
    assert first_summary["session"] == "main-front"
    assert first_summary["source_filename"] == "IMG_2077.MOV"
    assert second_summary["session"] == "backside"
    assert second_summary["source_filename"] == "IMG_2078.MOV"
    assert (tmp_path / "results" / "first" / "summary.json").is_file()
    assert (tmp_path / "results" / "second" / "summary.json").is_file()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda data: data.pop("frames"), "frames and source"),
        (lambda data: data.update(frame_count=99), "frame_count"),
        (lambda data: data["frames"][1].update(timestamp_seconds=1.0), "timestamps"),
        (lambda data: data["frames"][1].update(timestamp_seconds=True), "timestamp"),
    ],
)
def test_malformed_metadata_is_rejected(
    tmp_path: Path, change: object, message: str
) -> None:
    session = _session(tmp_path)
    path = session / "metadata.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)  # type: ignore[operator]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        analyze_session(session, tmp_path / "output")


def test_missing_metadata_and_output_inside_session_are_rejected(
    tmp_path: Path,
) -> None:
    session = _session(tmp_path)
    (session / "metadata.json").unlink()
    with pytest.raises(ValueError, match="metadata file"):
        analyze_session(session, tmp_path / "output")
    _session(tmp_path / "other")
    other_session = tmp_path / "other" / "main-front" / "photogrammetry-v1"
    with pytest.raises(ValueError, match="outside"):
        analyze_session(other_session, other_session / "analysis")


def test_non_object_metadata_is_rejected(tmp_path: Path) -> None:
    session = _session(tmp_path)
    (session / "metadata.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError, match="object"):
        analyze_session(session, tmp_path / "output")
