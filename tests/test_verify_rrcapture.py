from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from rrcapture_synthetic import build_package, minimal_jpeg, rewrite, write_checksums

from scripts.verify_rrcapture import (
    FRAME_KEYS,
    SESSION_KEYS,
    CaptureError,
    jpeg_info,
    parse_matrix,
    safe_relative_path,
    verify_package,
)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_rrcapture.py"
SCHEMA = ROOT / "schemas" / "rrcapture-v1.schema.json"


def _replace_blob(package: Path, frame: int, stream: str, data: bytes) -> None:
    """Overwrite one stream file and update its per-frame hash."""
    records = [
        json.loads(line) for line in (package / "frames.jsonl").read_text().splitlines()
    ]
    (package / records[frame][stream]["path"]).write_bytes(data)

    def edit(items):
        items[frame][stream]["sha256"] = hashlib.sha256(data).hexdigest()

    rewrite(package, edit_frames=edit)


def test_valid_package_passes_and_reports_accounting(tmp_path: Path) -> None:
    package = build_package(tmp_path, dropped=[1], skipped=[3])
    report = verify_package(package)
    assert report["status"] == "pass"
    assert report["saved_frames"] == 3
    assert report["sampled_frames"] == 5
    assert report["dropped_sampled_frames"] == 1
    assert report["skipped_missing_depth"] == 1
    assert report["tracking_states"] == {"normal": 3}
    assert len(report["package_digest_sha256"]) == 64


def test_cli_runs_as_direct_script(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(package)],
        capture_output=True,
        text=True,
        check=False,
        cwd=tmp_path,
        env=env,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads(result.stdout)["status"] == "pass"


def test_cli_reports_failure_as_json(tmp_path: Path) -> None:
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(tmp_path / "missing.rrcapture")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "fail"


def test_schema_document_matches_verifier_keys() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    assert set(schema["required"]) == SESSION_KEYS
    frame = schema["$defs"]["frame_record"]
    assert set(frame["required"]) == FRAME_KEYS
    assert schema["properties"]["schema_version"]["const"] == (
        "robot-reconstruction-capture-v1"
    )


@pytest.mark.parametrize(
    "value",
    ["../x", "/etc/passwd", "rgb/../../x", "rgb\\x.jpg", "", "rgb//x", "./rgb", 3],
)
def test_path_traversal_and_malformed_paths_rejected(tmp_path: Path, value) -> None:
    with pytest.raises(CaptureError):
        safe_relative_path(tmp_path, value, "test")


def test_symlinked_file_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    outside = tmp_path / "outside.f32"
    outside.write_bytes(b"\x00" * 4)
    target = package / "depth_raw" / "000000.f32"
    target.unlink()
    target.symlink_to(outside)
    with pytest.raises(CaptureError, match="symlink"):
        verify_package(package)


def test_checksum_mismatch_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    (package / "depth_raw" / "000001.f32").write_bytes(b"\x00" * (16 * 12 * 4))
    with pytest.raises(CaptureError, match="hash mismatch"):
        verify_package(package)


def test_unlisted_file_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    (package / "rgb" / "extra.jpg").write_bytes(minimal_jpeg(64, 48))
    with pytest.raises(CaptureError, match="unlisted"):
        verify_package(package)


def test_depth_size_mismatch_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _replace_blob(package, 0, "depth_raw", b"\x00" * 100)
    with pytest.raises(CaptureError, match="bytes"):
        verify_package(package)


def test_confidence_size_mismatch_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _replace_blob(package, 1, "confidence_raw", b"\x02" * (16 * 12 - 1))
    with pytest.raises(CaptureError, match="bytes"):
        verify_package(package)


def test_non_monotonic_timestamps_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[2]["ar_timestamp"] = records[1]["ar_timestamp"]

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="strictly increasing"):
        verify_package(package)


def test_transposed_transform_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        matrix = records[1]["camera_transform"]
        records[1]["camera_transform"] = [list(col) for col in zip(*matrix)]

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="transposed"):
        verify_package(package)


@pytest.mark.parametrize(
    "value",
    [
        [[1, 0, 0], [0, 1, 0]],
        [[1, 0, 0], [0, 1, 0], [0, 0]],
        [[1, 0, 0], [0, float("nan"), 0], [0, 0, 1]],
        [[1, 0, 0], [0, "1", 0], [0, 0, 1]],
    ],
)
def test_matrix_parsing_rejects_malformed(value) -> None:
    with pytest.raises(CaptureError):
        parse_matrix(value, 3, "K")


def test_intrinsics_principal_point_must_be_inside_image(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["camera_intrinsics"][0][2] = 1000.0

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="principal point"):
        verify_package(package)


def test_accounting_mismatch_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path, dropped=[1])

    def edit(session):
        session["counts"]["sampled_frames"] = 6

    rewrite(package, edit_session=edit)
    with pytest.raises(CaptureError, match="accounting"):
        verify_package(package)


def test_dropped_count_must_match_index_list(tmp_path: Path) -> None:
    package = build_package(tmp_path, dropped=[1])

    def edit(session):
        session["counts"]["dropped_sampled_frames"] = 0

    rewrite(package, edit_session=edit)
    with pytest.raises(CaptureError, match="dropped"):
        verify_package(package)


@pytest.mark.parametrize(
    ("key", "value", "match"),
    [
        ("schema_version", "robot-reconstruction-capture-v0", "schema_version"),
        ("status", "incomplete", "status"),
    ],
)
def test_session_contract_rejected(tmp_path: Path, key, value, match) -> None:
    package = build_package(tmp_path)
    rewrite(package, edit_session=lambda s: s.__setitem__(key, value))
    with pytest.raises(CaptureError, match=match):
        verify_package(package)


def test_location_requested_true_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    rewrite(
        package,
        edit_session=lambda s: s["privacy"].__setitem__("location_requested", True),
    )
    with pytest.raises(CaptureError, match="location"):
        verify_package(package)


def test_duplicate_json_keys_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    path = package / "session.json"
    path.write_text(path.read_text().rstrip()[:-1] + ', "status": "complete"}')
    write_checksums(package)
    with pytest.raises(CaptureError, match="duplicate"):
        verify_package(package)


def test_missing_required_stream_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["depth_smoothed"] = None

    (package / "depth_smoothed" / "000000.f32").unlink()
    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="required"):
        verify_package(package)


def test_optional_smoothed_confidence_may_be_absent(tmp_path: Path) -> None:
    package = build_package(tmp_path, smoothed_confidence=False)
    assert verify_package(package)["status"] == "pass"


def test_confidence_value_outside_levels_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _replace_blob(package, 0, "confidence_raw", bytes([3]) * (16 * 12))
    with pytest.raises(CaptureError, match="ARConfidenceLevel"):
        verify_package(package)


def test_jpeg_header_parsing_and_gps_detection() -> None:
    assert jpeg_info(minimal_jpeg(64, 48)) == (64, 48, False)
    assert jpeg_info(minimal_jpeg(64, 48, exif_gps=True)) == (64, 48, True)
    with pytest.raises(CaptureError):
        jpeg_info(b"not a jpeg")


def test_gps_exif_in_rgb_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _replace_blob(package, 2, "rgb", minimal_jpeg(64, 48, exif_gps=True))
    with pytest.raises(CaptureError, match="GPS"):
        verify_package(package)


def test_rgb_dimension_mismatch_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _replace_blob(package, 0, "rgb", minimal_jpeg(48, 64))
    with pytest.raises(CaptureError, match="JPEG size"):
        verify_package(package)


def test_unexpected_frame_path_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["rgb"]["path"] = "rgb/000001.jpg"

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="path must be"):
        verify_package(package)


def test_zero_frame_package_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path, poses=())
    with pytest.raises(CaptureError, match="no saved frames"):
        verify_package(package)


def test_unexpected_device_identifier_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    rewrite(
        package,
        edit_session=lambda s: s["device"].__setitem__("name", "Someone's iPhone"),
    )
    with pytest.raises(CaptureError, match="device"):
        verify_package(package)


def test_run_calls_during_recording_must_be_zero(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    rewrite(
        package,
        edit_session=lambda s: s["arkit"].__setitem__("run_calls_during_recording", 1),
    )
    with pytest.raises(CaptureError, match="run_calls"):
        verify_package(package)


def test_boolean_frame_index_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[1]["frame_index"] = True

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="contiguous"):
        verify_package(package)


def test_unknown_tracking_reason_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["tracking"] = {"state": "limited", "reason": "bad"}

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="tracking"):
        verify_package(package)


def test_intrinsics_skew_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["camera_intrinsics"][0][1] = 0.5

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="focal lengths or layout"):
        verify_package(package)


def test_slightly_non_rigid_rotation_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)

    def edit(records):
        records[0]["camera_transform"][0][0] *= 1.005

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="orthonormal"):
        verify_package(package)


def test_depth_aspect_ratio_mismatch_rejected(tmp_path: Path) -> None:
    package = build_package(tmp_path)
    _replace_blob(package, 0, "depth_raw", b"\x00" * (16 * 16 * 4))
    _replace_blob(package, 0, "confidence_raw", b"\x02" * (16 * 16))

    def edit(records):
        records[0]["depth_raw"]["height"] = 16
        records[0]["confidence_raw"]["height"] = 16

    rewrite(package, edit_frames=edit)
    with pytest.raises(CaptureError, match="aspect"):
        verify_package(package)


def test_truncated_jpeg_rejected_without_traceback(tmp_path: Path) -> None:
    with pytest.raises(CaptureError, match="truncated"):
        jpeg_info(minimal_jpeg(64, 48)[:8])
    package = build_package(tmp_path)
    _replace_blob(package, 0, "rgb", minimal_jpeg(64, 48)[:8])
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(package)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    assert json.loads(result.stdout)["status"] == "fail"


def test_xmp_gps_detected() -> None:
    xmp = b"http://ns.adobe.com/xap/1.0/\x00<x:xmpmeta exif:GPSLatitude='1'/>"
    segment = b"\xff\xe1" + (len(xmp) + 2).to_bytes(2, "big") + xmp
    jpeg = minimal_jpeg(64, 48)
    assert jpeg_info(jpeg[:2] + segment + jpeg[2:]) == (64, 48, True)
