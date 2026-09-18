from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest
from PIL import Image

from scripts.generate_contact_sheets import (
    TILE,
    generate_contact_sheets,
    review_candidates,
)


def _session(tmp_path: Path, name: str, count: int = 3) -> tuple[Path, Path]:
    session = tmp_path / name / "photogrammetry-v1"
    frames = session / "frames"
    frames.mkdir(parents=True)
    entries = []
    rows = []
    for index in range(1, count + 1):
        filename = f"frames/frame_{index:06d}.jpg"
        Image.new("RGB", (30, 50), (index * 20, 0, 0)).save(session / filename)
        entries.append({"filename": filename, "timestamp_seconds": index / 2})
        rows.append(
            {
                "session": name,
                "preparation_id": "photogrammetry-v1",
                "source_filename": f"{name}.MOV",
                "frame": filename,
                "timestamp_seconds": index / 2,
                "sharpness": index,
                "brightness": index * 10,
                "contrast": index * 2,
                "similarity_to_previous": "" if index == 1 else 0.5 + index / 10,
            }
        )
    (session / "metadata.json").write_text(
        json.dumps(
            {
                "frame_count": count,
                "source": {"filename": f"{name}.MOV"},
                "frames": entries,
            }
        ),
        encoding="utf-8",
    )
    metrics = tmp_path / f"{name}.csv"
    with metrics.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=rows[0])
        writer.writeheader()
        writer.writerows(rows)
    return session, metrics


def test_sheets_preserve_order_labels_and_images(tmp_path: Path) -> None:
    session, metrics = _session(tmp_path, "main-front")
    images = sorted((session / "frames").iterdir())
    before = {path: hashlib.sha256(path.read_bytes()).hexdigest() for path in images}
    result = generate_contact_sheets(
        session, metrics, tmp_path / "review", frames_per_sheet=2
    )
    assert [page["file"] for page in result["pages"]] == [
        "main-front_contact_01.jpg",
        "main-front_contact_02.jpg",
    ]
    assert [frame["frame"] for page in result["pages"] for frame in page["frames"]] == [
        "frames/frame_000001.jpg",
        "frames/frame_000002.jpg",
        "frames/frame_000003.jpg",
    ]
    assert [
        frame["timestamp_seconds"]
        for page in result["pages"]
        for frame in page["frames"]
    ] == [0.5, 1.0, 1.5]
    with Image.open(tmp_path / "review" / "main-front_contact_01.jpg") as sheet:
        assert sheet.height == TILE[1] + 80
    assert {
        path: hashlib.sha256(path.read_bytes()).hexdigest() for path in images
    } == before


def test_sessions_and_candidates_are_isolated(tmp_path: Path) -> None:
    front, front_metrics = _session(tmp_path / "one", "main-front")
    back, back_metrics = _session(tmp_path / "two", "backside")
    front_result = generate_contact_sheets(front, front_metrics, tmp_path / "front")
    back_result = generate_contact_sheets(back, back_metrics, tmp_path / "back")
    assert front_result["session"] == "main-front"
    assert back_result["session"] == "backside"
    assert {item["reason"] for item in front_result["review_candidates"]} == {
        "lowest sharpness",
        "highest similarity to previous",
        "lowest brightness",
        "highest brightness",
        "lowest contrast",
        "highest contrast",
    }


def test_invalid_metric_reference_and_output_inside_session_are_rejected(
    tmp_path: Path,
) -> None:
    session, metrics = _session(tmp_path, "main-front")
    metrics.write_text(
        metrics.read_text(encoding="utf-8").replace("frame_000002", "missing"),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="exactly match"):
        generate_contact_sheets(session, metrics, tmp_path / "review")
    session, metrics = _session(tmp_path / "other", "main-front")
    with pytest.raises(ValueError, match="outside"):
        generate_contact_sheets(session, metrics, session / "review")


def test_candidates_need_no_rejection_threshold() -> None:
    rows = {
        "a": {
            "frame": "a",
            "timestamp_seconds": "1",
            "sharpness": "1",
            "brightness": "2",
            "contrast": "3",
            "similarity_to_previous": "",
        },
        "b": {
            "frame": "b",
            "timestamp_seconds": "2",
            "sharpness": "2",
            "brightness": "1",
            "contrast": "4",
            "similarity_to_previous": "0.9",
        },
    }
    assert all(
        "reject" not in candidate["reason"] for candidate in review_candidates(rows)
    )
