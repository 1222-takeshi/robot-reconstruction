"""Behavior tests for the shared, scale-free candidate metrics pipeline."""

import json
from pathlib import Path

import pytest

from scripts.evaluate_candidate_metrics import (
    evaluate_manifest,
    main,
    markdown_report,
)


def write_manifest(tmp_path: Path, *, metrics=None, artifacts=None):
    manifest = {
        "candidate_id": "fixture-a",
        "method": "fixture",
        "method_version": "test",
        "candidate_state": "generated",
        "dense_eligible": False,
        "inputs": {"source": "synthetic fixture"},
        "metrics": metrics
        or {
            "input_image_count": 5,
            "used_image_count": 4,
            "registered_image_count": 3,
            "sparse_point_count": 12,
            "dense_point_count": None,
            "mesh_vertex_count": None,
            "mesh_face_count": None,
            "connected_component_count": None,
            "reprojection_error_px": {
                "mean_px": 1.0,
                "median_px": 0.8,
                "p90_px": 1.8,
                "p95_px": 2.0,
                "max_px": 3.0,
            },
            "runtime_seconds": 4.5,
            "peak_vram_mib": None,
        },
        "artifacts": artifacts or [],
        "limitations": ["synthetic fixture"],
    }
    path = tmp_path / "candidate.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path


def test_manifest_normalizes_metrics_and_keeps_physical_validation_separate(tmp_path):
    result = evaluate_manifest(write_manifest(tmp_path))

    assert result["metrics"]["input_image_count"] == 5
    assert result["metrics"]["registered_image_count"] == 3
    assert result["metrics"]["reprojection_error_px"]["p95_px"] == 2.0
    assert result["physical_validation"] == {
        "status": "blocked_on_user_measurement",
        "measurements_provided": False,
        "metric_or_cad_accuracy_claim": False,
    }
    assert result["dense_eligible"] is False
    assert result["metrics"]["observation_count"] is None
    assert result["metrics"]["track_length"] is None


def test_existing_r116_record_is_rejected_and_not_dense_eligible():
    config = (
        Path(__file__).resolve().parents[1]
        / "configs/evaluation/colmap-r116-report.json"
    )
    result = evaluate_manifest(config)

    assert result["candidate_state"] == "rejected"
    assert result["dense_eligible"] is False
    assert result["metrics"]["registered_image_count"] == 116
    assert result["metrics"]["observation_count"] == 56482
    assert result["metrics"]["reprojection_error_px"]["median_px"] == 1.020
    assert result["metrics"]["reprojection_error_px"]["p90_px"] == 2.210
    assert result["source_artifact_hashes"]["points3D.bin"].startswith("aa486734")
    assert result["physical_validation"]["status"] == "blocked_on_user_measurement"


def test_ascii_ply_geometry_reports_counts_and_robust_scale_free_extent(tmp_path):
    point_cloud = tmp_path / "points.ply"
    points = [
        (float(index), float(index % 7), float(index % 3)) for index in range(100)
    ]
    points.append((10000.0, 10000.0, 10000.0))
    rows = "\n".join(f"{x} {y} {z}" for x, y, z in points)
    point_cloud.write_text(
        "ply\nformat ascii 1.0\nelement vertex 101\n"
        "property float x\nproperty float y\nproperty float z\n"
        "end_header\n" + rows + "\n",
        encoding="ascii",
    )
    result = evaluate_manifest(
        write_manifest(
            tmp_path,
            artifacts=[
                {
                    "role": "sparse_point_cloud",
                    "path": "points.ply",
                    "inspect_geometry": True,
                }
            ],
        )
    )

    geometry = result["geometry"]
    assert geometry["vertex_count"] == 101
    assert geometry["face_count"] == 0
    assert geometry["coordinate_summary"]["coordinate_units"] == (
        "unspecified_arbitrary_reconstruction_units"
    )
    assert geometry["coordinate_summary"]["full_bbox"]["max"] == [10000.0] * 3
    assert geometry["coordinate_summary"]["robust_to_full_extent_ratio"] < 0.1


def test_large_obj_uses_deterministic_reservoir_and_labels_percentiles_approximate(
    tmp_path,
):
    geometry = tmp_path / "large.obj"
    geometry.write_text(
        "".join(f"v {index} {index % 5} 0\n" for index in range(100_001)),
        encoding="utf-8",
    )
    manifest = write_manifest(
        tmp_path,
        artifacts=[
            {"role": "point_cloud", "path": "large.obj", "inspect_geometry": True}
        ],
    )

    first = evaluate_manifest(manifest)["geometry"]["coordinate_summary"]
    second = evaluate_manifest(manifest)["geometry"]["coordinate_summary"]

    assert first == second
    assert first["vertex_count"] == 100_001
    assert first["percentile_sample_count"] == 100_000
    assert first["percentile_method"] == "reservoir_100000_seed_20260926"


def test_obj_geometry_uses_manifest_relative_path_and_records_artifact_hash(tmp_path):
    geometry = tmp_path / "triangle.obj"
    geometry.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
    result = evaluate_manifest(
        write_manifest(
            tmp_path,
            artifacts=[
                {
                    "role": "mesh",
                    "path": "triangle.obj",
                    "record_sha256": True,
                    "inspect_geometry": True,
                }
            ],
        )
    )

    assert result["geometry"]["vertex_count"] == 3
    assert result["geometry"]["face_count"] == 1
    assert result["artifacts"][0]["size_bytes"] == geometry.stat().st_size
    assert len(result["artifacts"][0]["sha256"]) == 64
    assert result["total_artifact_bytes"] == geometry.stat().st_size


def test_raw_capture_evidence_is_rejected_even_through_symlink(tmp_path):
    raw = (
        tmp_path
        / "results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-B/raw/database.db"
    )
    raw.parent.mkdir(parents=True)
    raw.write_bytes(b"fixture only")
    link = tmp_path / "raw-link.db"
    link.symlink_to(raw)

    with pytest.raises(ValueError, match="protected raw evidence"):
        evaluate_manifest(
            write_manifest(
                tmp_path, artifacts=[{"role": "test", "path": "raw-link.db"}]
            )
        )


def test_raw_manifest_and_output_paths_are_rejected(tmp_path):
    raw = (
        tmp_path
        / "results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-A/raw"
    )
    raw.mkdir(parents=True)
    raw_manifest = raw / "manifest.json"
    raw_manifest.write_text("not parsed", encoding="utf-8")
    with pytest.raises(ValueError, match="refusing to read protected raw evidence"):
        evaluate_manifest(raw_manifest)

    manifest = write_manifest(tmp_path)
    linked_raw = tmp_path / "raw-output-link"
    linked_raw.symlink_to(raw, target_is_directory=True)
    output_path = linked_raw / "summary.json"
    with pytest.raises(SystemExit):
        main([str(manifest), "--json-output", str(output_path)])
    assert not (raw / "summary.json").exists()


@pytest.mark.parametrize("bad_value", [float("nan"), float("inf"), -1])
def test_invalid_reprojection_metric_is_rejected(tmp_path, bad_value):
    metrics = {
        "reprojection_error_px": {
            "mean_px": bad_value,
            "median_px": 1,
            "p95_px": 2,
            "max_px": 3,
        }
    }
    with pytest.raises(ValueError, match="reprojection_error_px.mean_px"):
        evaluate_manifest(write_manifest(tmp_path, metrics=metrics))


def test_markdown_report_does_not_equate_generated_with_dense_eligible(tmp_path):
    result = evaluate_manifest(write_manifest(tmp_path))
    report = markdown_report([result])

    assert "fixture-a" in report
    assert "generated" in report
    assert "| no |" in report
    assert "Physical/metric accuracy remains blocked" in report


def test_used_or_registered_counts_cannot_exceed_supporting_stage(tmp_path):
    metrics = {
        "input_image_count": 2,
        "used_image_count": 3,
        "registered_image_count": 4,
    }
    with pytest.raises(ValueError, match="used_image_count cannot exceed"):
        evaluate_manifest(write_manifest(tmp_path, metrics=metrics))


def test_reprojection_quantiles_must_be_ordered(tmp_path):
    metrics = {
        "reprojection_error_px": {
            "mean_px": 3,
            "median_px": 4,
            "p90_px": 3,
            "p95_px": 5,
            "max_px": 6,
        }
    }
    with pytest.raises(ValueError, match="reprojection quantiles"):
        evaluate_manifest(write_manifest(tmp_path, metrics=metrics))


def test_track_and_triangulation_quantiles_must_be_ordered(tmp_path):
    bad_track = {
        "track_length": {
            "min": 4,
            "median": 3,
            "mean": 5,
            "p90": 6,
            "p95": 8,
            "max": 9,
        }
    }
    with pytest.raises(ValueError, match="track-length quantiles"):
        evaluate_manifest(write_manifest(tmp_path, metrics=bad_track))

    bad_angles = {
        "triangulation_angle_deg": {
            "p10": 3,
            "p25": 2,
            "median": 4,
            "p75": 5,
            "p90": 6,
        }
    }
    with pytest.raises(ValueError, match="triangulation-angle quantiles"):
        evaluate_manifest(write_manifest(tmp_path, metrics=bad_angles))


def test_triangulation_angles_cannot_exceed_physical_angle_range(tmp_path):
    metrics = {
        "triangulation_angle_deg": {
            "p10": 1,
            "p25": 2,
            "median": 3,
            "p75": 4,
            "p90": 181,
        }
    }
    with pytest.raises(ValueError, match="triangulation_angle_deg.p90"):
        evaluate_manifest(write_manifest(tmp_path, metrics=metrics))
