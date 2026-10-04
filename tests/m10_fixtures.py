"""Synthetic two-capture M10 fixtures (no real imagery)."""

from __future__ import annotations

import json
import math
import shutil
from pathlib import Path

from rrcapture_synthetic import build_package, pose, rewrite, scene_depth

from scripts import m10_common as common
from scripts.verify_rrcapture import verify_package

ROBOT = ((-0.05, 0.0, -0.05), (0.05, 0.08, 0.05))
UUIDS = {
    "capture-a": "aaaaaaaa-0000-4000-8000-000000000000",
    "capture-b": "bbbbbbbb-0000-4000-8000-000000000000",
}


def orbit(count: int, phase: float = 0.0) -> list:
    """Cameras circling (0, 0.04, 0) at 0.3 m radius, two elevations."""
    poses = []
    for i in range(count):
        yaw = phase + 720.0 * i / count
        height = 0.25 if i < count // 2 else 0.12
        pitch = -math.degrees(math.atan2(height - 0.04, 0.3))
        rad = math.radians(yaw)
        poses.append(
            pose(yaw, pitch, (0.3 * math.sin(rad), height, 0.3 * math.cos(rad)))
        )
    return poses


def depth_fn(transform):
    return scene_depth(transform, boxes=(ROBOT,))


def make_world(tmp_path: Path, monkeypatch, frames: int = 40) -> dict:
    capture_dir = tmp_path / "capture-data"
    capture_dir.mkdir()
    config = common.load_config()
    for index, (key, uuid) in enumerate(UUIDS.items()):
        built = build_package(
            tmp_path / f"build-{key}", orbit(frames, 7.0 * index), depth_fn=depth_fn
        )
        rewrite(built, edit_session=lambda s, u=uuid: s.update(session_id=u))
        package = capture_dir / f"{uuid}.rrcapture"
        shutil.move(built, package)
        summary = verify_package(package)
        config["captures"][key].update(
            session_uuid=uuid,
            package_digest_sha256=summary["package_digest_sha256"],
            saved_frames=frames,
        )
    config["view_selection"]["tiers"] = {
        "small": 4,
        "medium": 8,
        "large": 16,
        "full": None,
    }
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")
    monkeypatch.setattr(common, "CONFIG_PATH", config_path)
    monkeypatch.setattr(common, "FROZEN_PATH", tmp_path / "frozen.json")
    return {
        "capture_dir": capture_dir,
        "out_root": tmp_path / "datasets",
        "frozen": tmp_path / "frozen.json",
        "config": config,
    }
