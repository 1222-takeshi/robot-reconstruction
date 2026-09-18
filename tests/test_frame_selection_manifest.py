from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

from scripts.frame_selection_manifest import template, validate


def _session(tmp_path: Path) -> Path:
    session = tmp_path / "main-front" / "photogrammetry-v1"
    (session / "frames").mkdir(parents=True)
    frames = []
    for index in (1, 2):
        name = f"frames/frame_{index:06d}.jpg"
        Image.new("RGB", (2, 2)).save(session / name)
        frames.append({"filename": name, "timestamp_seconds": float(index)})
    (session / "metadata.json").write_text(
        json.dumps(
            {"frame_count": 2, "source": {"filename": "IMG.MOV"}, "frames": frames}
        )
    )
    return session


def test_template_preserves_frames_timestamps_and_defaults_to_review(
    tmp_path: Path,
) -> None:
    manifest = template(_session(tmp_path))
    assert [frame["decision"] for frame in manifest["frames"]] == ["review", "review"]
    assert [frame["timestamp_seconds"] for frame in manifest["frames"]] == [1.0, 2.0]


def test_validation_rejects_unknown_frame_and_decision(tmp_path: Path) -> None:
    session = _session(tmp_path)
    data = template(session)
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(data))
    assert validate(session, path)["session"] == "main-front"
    data["frames"][0]["decision"] = "automatic"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="decision"):
        validate(session, path)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda data: data["frames"][0].update(gps={"lat": 35}), "frame"),
        (lambda data: data["frames"][0].update(timestamp_seconds=True), "timestamp"),
        (lambda data: data.update(schema_version=True), "session or source"),
    ],
)
def test_validation_rejects_unknown_fields_and_boolean_timestamps(
    tmp_path: Path, change: object, message: str
) -> None:
    session = _session(tmp_path)
    data = template(session)
    path = tmp_path / "manifest.json"
    change(data)  # type: ignore[operator]
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match=message):
        validate(session, path)


def test_validation_rejects_duplicate_keys(tmp_path: Path) -> None:
    session = _session(tmp_path)
    path = tmp_path / "manifest.json"
    payload = json.dumps(template(session)).replace(
        '"reason": null', '"reason": "GPS: 35,139", "reason": null', 1
    )
    path.write_text(payload)
    with pytest.raises(ValueError, match="invalid manifest"):
        validate(session, path)


def test_cli_creates_and_validates_template(tmp_path: Path) -> None:
    session = _session(tmp_path)
    path = tmp_path / "manifest.json"
    command = [
        sys.executable,
        "-m",
        "scripts.frame_selection_manifest",
        "--session",
        str(session),
    ]
    assert (
        subprocess.run([*command, "--template", str(path)], check=False).returncode == 0
    )
    assert (
        subprocess.run([*command, "--validate", str(path)], check=False).returncode == 0
    )
    assert (
        subprocess.run(
            [*command, "--validate", str(tmp_path / "missing.json")], check=False
        ).returncode
        == 2
    )


def test_validation_rejects_non_string_decision(tmp_path: Path) -> None:
    session = _session(tmp_path)
    data = template(session)
    data["frames"][0]["decision"] = []
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="decision"):
        validate(session, path)
