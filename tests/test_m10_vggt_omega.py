from __future__ import annotations

import numpy as np
import pytest

from scripts import m10_vggt_omega as adapter
from scripts.m10_vggt_omega import (
    depth_edge,
    filter_points,
    homogeneous_extrinsics,
    pixel_center_unproject,
    write_failure,
)


def test_depth_edge_and_filter_match_frozen_semantics():
    depth = np.ones((1, 3, 3, 1), np.float32)
    depth[0, 1, 1, 0] = 2
    points = np.zeros((1, 3, 3, 3), np.float32)
    confidence = np.arange(9, dtype=np.float32).reshape(1, 3, 3, 1)
    assert depth_edge(depth[..., 0])[0, 1, 1]
    kept = filter_points(points, depth, confidence)
    assert kept.shape == (9,) and kept.sum() < 9


def test_unprojection_uses_pixel_centers_and_camera_from_world_inverse():
    depth = np.ones((1, 1, 1, 1), np.float32)
    intrinsic = np.array([[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]])
    ext = np.array(
        [[[1.0, 0.0, 0.0, -1.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0]]]
    )
    point = pixel_center_unproject(depth, ext, intrinsic)[0, 0, 0]
    assert np.allclose(point, [1.5, 0.5, 1.0])
    assert homogeneous_extrinsics(ext).shape == (1, 4, 4)


def test_checkpoint_provenance_fails_closed_for_missing_or_wrong_name(tmp_path):
    from scripts.m10_vggt_omega import checkpoint_provenance

    with pytest.raises(ValueError, match="missing checkpoint"):
        checkpoint_provenance(tmp_path / "vggt_omega_1b_512.pt")
    wrong = tmp_path / "other.pt"
    wrong.write_bytes(b"x")
    with pytest.raises(ValueError, match="filename"):
        checkpoint_provenance(wrong)


def test_failure_evidence_is_compact_and_durable(tmp_path):
    from argparse import Namespace

    write_failure(
        tmp_path / "failure",
        Namespace(capture="capture-a", tier="large", profile=True, checkpoint="x"),
        RuntimeError("VRAM safety limit exceeded"),
    )
    record = __import__("json").loads((tmp_path / "failure/failure.json").read_text())
    assert record["error"] == "VRAM safety limit exceeded"
    assert record["capture"] == "capture-a"


def test_gpu_monitor_fails_closed_when_nvidia_smi_is_unavailable(monkeypatch):
    monitor = adapter.GpuMonitor()
    monkeypatch.setattr(
        adapter.subprocess,
        "check_output",
        lambda *args, **kwargs: (_ for _ in ()).throw(OSError("unavailable")),
    )
    monitor._sample()
    with pytest.raises(RuntimeError, match="nvidia-smi monitoring failed"):
        monitor.require_sample()


def test_cli_preserves_import_failure(monkeypatch, tmp_path):
    out = tmp_path / "out"
    monkeypatch.setattr(
        adapter, "run", lambda args: (_ for _ in ()).throw(ImportError("no vggt"))
    )
    monkeypatch.setattr(
        adapter.sys,
        "argv",
        [
            "m10",
            "--capture",
            "capture-a",
            "--tier",
            "small",
            "--checkpoint",
            "x",
            "--out",
            str(out),
        ],
    )
    assert adapter.main() == 1
    record = __import__("json").loads((out / "failure.json").read_text())
    assert record["error_type"] == "ImportError"
