#!/usr/bin/env python3
"""Generate non-destructive, time-ordered visual-review contact sheets."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

try:
    from scripts.analyze_frame_quality import _load_frames
except ModuleNotFoundError:  # Direct execution places scripts/ on sys.path.
    from analyze_frame_quality import _load_frames

FRAMES_PER_SHEET = 30
THUMBNAIL = (240, 400)
TILE = (260, 560)
COLS = 5


def _metrics(
    path: Path,
    frames: list[dict[str, object]],
    session: str,
    preparation: str,
    source: str,
) -> dict[str, dict[str, str]]:
    try:
        with path.open(encoding="utf-8", newline="") as file:
            rows = list(csv.DictReader(file))
    except FileNotFoundError as exc:
        raise ValueError(f"metrics file does not exist: {path}") from exc
    expected = [frame["filename"] for frame in frames]
    found = [row.get("frame") for row in rows]
    if found != expected:
        raise ValueError("metrics frames must exactly match metadata order")
    for row, frame in zip(rows, frames, strict=True):
        identity = (
            row.get("session"),
            row.get("preparation_id"),
            row.get("source_filename"),
        )
        if (
            identity != (session, preparation, source)
            or float(row.get("timestamp_seconds", "nan")) != frame["timestamp_seconds"]
        ):
            raise ValueError(
                "metrics session, source, or timestamp does not match metadata"
            )
    return {row["frame"]: row for row in rows}


def review_candidates(metrics: dict[str, dict[str, str]]) -> list[dict[str, object]]:
    rows = list(metrics.values())
    if not rows:
        return []
    numeric = lambda row, key: float(row[key])
    candidates = [
        (min(rows, key=lambda row: numeric(row, "sharpness")), "lowest sharpness")
    ]
    if len(rows) > 1:
        candidates.append(
            (
                max(rows[1:], key=lambda row: numeric(row, "similarity_to_previous")),
                "highest similarity to previous",
            )
        )
    for key in ("brightness", "contrast"):
        candidates.extend(
            [
                (min(rows, key=lambda row: numeric(row, key)), f"lowest {key}"),
                (max(rows, key=lambda row: numeric(row, key)), f"highest {key}"),
            ]
        )
    return [
        {
            "frame": row["frame"],
            "timestamp_seconds": float(row["timestamp_seconds"]),
            "reason": reason,
            **(
                {"previous_frame": rows[rows.index(row) - 1]["frame"]}
                if reason == "highest similarity to previous"
                else {}
            ),
            "metrics": {
                key: float(row[key]) for key in ("sharpness", "brightness", "contrast")
            }
            | (
                {"similarity_to_previous": float(row["similarity_to_previous"])}
                if row["similarity_to_previous"]
                else {}
            ),
        }
        for row, reason in candidates
    ]


def _output_dir(session_dir: Path, output: Path) -> None:
    if (
        session_dir.resolve() in output.resolve().parents
        or output.resolve() == session_dir.resolve()
    ):
        raise ValueError("output directory must be outside the input session")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("output directory must be new or empty")
    output.mkdir(parents=True, exist_ok=True)


def generate_contact_sheets(
    session_dir: Path,
    metrics_path: Path,
    output: Path,
    frames_per_sheet: int = FRAMES_PER_SHEET,
) -> dict[str, object]:
    """Create review artifacts without modifying prepared images or metadata."""
    if frames_per_sheet < 1 or frames_per_sheet > 30:
        raise ValueError("frames_per_sheet must be between 1 and 30")
    session_dir = session_dir.resolve()
    metadata, frames = _load_frames(session_dir)
    session = session_dir.parent.name
    metrics = _metrics(
        metrics_path, frames, session, session_dir.name, metadata["source"]["filename"]
    )
    _output_dir(session_dir, output)
    candidates = review_candidates(metrics)
    candidate_frames = {candidate["frame"] for candidate in candidates} | {
        candidate["previous_frame"]
        for candidate in candidates
        if "previous_frame" in candidate
    }
    font = ImageFont.load_default(size=18)
    title_font = ImageFont.load_default(size=24)
    pages = []
    for page_number, start in enumerate(range(0, len(frames), frames_per_sheet), 1):
        page_frames = frames[start : start + frames_per_sheet]
        rows = -(-len(page_frames) // COLS)
        sheet = Image.new("RGB", (COLS * TILE[0] + 40, rows * TILE[1] + 80), "white")
        draw = ImageDraw.Draw(sheet)
        draw.text(
            (20, 20),
            f"{session} - review sheet {page_number}",
            fill="black",
            font=title_font,
        )
        labels = []
        for offset, frame in enumerate(page_frames):
            x = 20 + (offset % COLS) * TILE[0]
            y = 60 + (offset // COLS) * TILE[1]
            image_path = session_dir / frame["filename"]
            with Image.open(image_path) as image:
                thumbnail = ImageOps.contain(image.convert("RGB"), THUMBNAIL)
            sheet.paste(thumbnail, (x + (TILE[0] - thumbnail.width) // 2, y))
            metric = metrics[frame["filename"]]
            frame_index = Path(frame["filename"]).stem.split("_t", 1)[0]
            label = [
                frame_index,
                f"t={frame['timestamp_seconds']:.1f}s",
                f"S={float(metric['sharpness']):.1f}",
            ]
            if metric["similarity_to_previous"]:
                label.append(f"sim={float(metric['similarity_to_previous']):.3f}")
            if frame["filename"] in candidate_frames:
                draw.rectangle(
                    (x, y, x + TILE[0] - 1, y + TILE[1] - 1), outline="red", width=4
                )
                label.append("review candidate")
            draw.multiline_text(
                (x, y + THUMBNAIL[1] + 5),
                "\n".join(label),
                fill="black",
                font=font,
                spacing=2,
            )
            labels.append(
                {
                    "frame": frame["filename"],
                    "timestamp_seconds": frame["timestamp_seconds"],
                }
            )
        filename = f"{session}_contact_{page_number:02d}.jpg"
        sheet.save(output / filename, quality=95)
        pages.append({"file": filename, "frames": labels})
    result = {
        "schema_version": 1,
        "session": session,
        "source_filename": metadata["source"]["filename"],
        "frame_count": len(frames),
        "pages": pages,
        "review_candidates": candidates,
    }
    (output / "review_index.json").write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--metrics", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--frames-per-sheet", type=int, default=FRAMES_PER_SHEET)
    args = parser.parse_args(argv)
    try:
        print(
            json.dumps(generate_contact_sheets(args.session, args.metrics, args.output))
        )
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
