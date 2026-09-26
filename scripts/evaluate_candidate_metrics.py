#!/usr/bin/env python3
"""Normalize reconstruction-candidate metrics without claiming metric accuracy."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
from pathlib import Path

SAMPLE_LIMIT = 100_000
SAMPLE_SEED = 20260926
COUNT_FIELDS = (
    "input_image_count",
    "used_image_count",
    "registered_image_count",
    "sparse_point_count",
    "dense_point_count",
    "mesh_vertex_count",
    "mesh_face_count",
    "connected_component_count",
)
REPROJECTION_FIELDS = ("mean_px", "median_px", "p90_px", "p95_px", "max_px")
TRACK_FIELDS = ("min", "median", "mean", "p90", "p95", "max")
ANGLE_FIELDS_DEG = ("p10", "p25", "median", "p75", "p90")
PROTECTED_RAW_PARTS = (
    ("results", "colmap", "main-front", "pre-mapper-handoff-v1", "pre-mapper"),
)


def _finite_number(
    value: object,
    name: str,
    *,
    minimum: float = 0.0,
    maximum: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (float, int)):
        raise TypeError(f"{name} must be a finite number")
    number = float(value)
    if (
        not math.isfinite(number)
        or number < minimum
        or (maximum is not None and number > maximum)
    ):
        suffix = f" and <= {maximum}" if maximum is not None else ""
        raise ValueError(f"{name} must be finite, >= {minimum}{suffix}")
    return number


def _optional_count(value: object, name: str) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an integer or null")
    if value < 0:
        raise ValueError(f"{name} must be non-negative")
    return value


def _is_protected_raw(path: Path) -> bool:
    resolved = path.resolve()
    parts = resolved.parts
    for prefix in PROTECTED_RAW_PARTS:
        for arm in ("capture-A", "capture-B"):
            raw_parts = (*prefix, arm, "raw")
            if any(
                parts[start : start + len(raw_parts)] == raw_parts
                for start in range(len(parts) - len(raw_parts) + 1)
            ):
                return True
    return False


def _artifact_path(value: str, manifest_path: Path) -> Path:
    path = Path(value)
    resolved = (
        (manifest_path.parent / path).resolve()
        if not path.is_absolute()
        else path.resolve()
    )
    if _is_protected_raw(resolved):
        raise ValueError(f"refusing to inspect protected raw evidence: {resolved}")
    if not resolved.is_file():
        raise ValueError(f"artifact file does not exist: {resolved}")
    return resolved


def _safe_output_path(path: Path) -> Path:
    resolved = path.resolve()
    if _is_protected_raw(resolved):
        raise ValueError(f"refusing to write inside protected raw evidence: {resolved}")
    return resolved


def _percentile(sorted_values: list[float], fraction: float) -> float:
    position = (len(sorted_values) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return sorted_values[lower]
    return sorted_values[lower] * (upper - position) + sorted_values[upper] * (
        position - lower
    )


def _coordinate_summary(
    points: list[tuple[float, float, float]], full_min, full_max, vertex_count: int
) -> dict:
    samples = [[point[axis] for point in points] for axis in range(3)]
    percentile_bounds = []
    for values in samples:
        values.sort()
        percentile_bounds.append([_percentile(values, 0.01), _percentile(values, 0.99)])
    full_extent = [full_max[axis] - full_min[axis] for axis in range(3)]
    robust_extent = [pair[1] - pair[0] for pair in percentile_bounds]
    full_diagonal = math.sqrt(sum(value * value for value in full_extent))
    robust_diagonal = math.sqrt(sum(value * value for value in robust_extent))
    return {
        "coordinate_units": "unspecified_arbitrary_reconstruction_units",
        "full_bbox": {"min": full_min, "max": full_max},
        "percentile_1_99_bbox": {
            "min": [pair[0] for pair in percentile_bounds],
            "max": [pair[1] for pair in percentile_bounds],
        },
        "full_diagonal": full_diagonal,
        "percentile_1_99_diagonal": robust_diagonal,
        "robust_to_full_extent_ratio": (
            robust_diagonal / full_diagonal if full_diagonal > 0 else None
        ),
        "percentile_method": (
            "exact"
            if vertex_count <= SAMPLE_LIMIT
            else f"reservoir_{SAMPLE_LIMIT}_seed_{SAMPLE_SEED}"
        ),
        "vertex_count": vertex_count,
        "percentile_sample_count": len(points),
    }


def _parse_ascii_ply(path: Path) -> dict:
    with path.open("r", encoding="ascii") as source:
        if source.readline().strip() != "ply":
            raise ValueError(f"not a PLY file: {path}")
        format_name = None
        current_element = None
        vertex_count = None
        face_count = 0
        vertex_properties = []
        for line in source:
            fields = line.strip().split()
            if not fields:
                continue
            if fields[0] == "format":
                format_name = fields[1] if len(fields) > 1 else None
            elif fields[0] == "element" and len(fields) == 3:
                current_element = fields[1]
                if current_element == "vertex":
                    vertex_count = int(fields[2])
                elif current_element == "face":
                    face_count = int(fields[2])
            elif fields[0] == "property" and current_element == "vertex":
                if len(fields) != 3:
                    raise ValueError(
                        "list-valued PLY vertex properties are unsupported"
                    )
                vertex_properties.append(fields[2])
            elif fields[0] == "end_header":
                break
        if format_name != "ascii" or vertex_count is None:
            raise ValueError("only ASCII PLY with a vertex element is supported")
        try:
            xyz_indices = [vertex_properties.index(axis) for axis in ("x", "y", "z")]
        except ValueError as exc:
            raise ValueError("PLY vertex properties must include x, y, z") from exc
        return _read_xyz_rows(
            source, vertex_count, xyz_indices, face_count, "ply_ascii"
        )


def _read_xyz_rows(
    source, count: int, indices: list[int], face_count: int, file_format: str
) -> dict:
    rng = random.Random(SAMPLE_SEED)
    samples: list[tuple[float, float, float]] = []
    full_min = [math.inf, math.inf, math.inf]
    full_max = [-math.inf, -math.inf, -math.inf]
    for row_index in range(count):
        row = source.readline()
        if not row:
            raise ValueError(f"geometry ended after {row_index} of {count} vertices")
        fields = row.split()
        try:
            point = tuple(float(fields[index]) for index in indices)
        except (IndexError, ValueError) as exc:
            raise ValueError(f"invalid vertex row {row_index}") from exc
        if not all(math.isfinite(value) for value in point):
            raise ValueError(f"non-finite geometry coordinate at vertex {row_index}")
        for axis, value in enumerate(point):
            full_min[axis] = min(full_min[axis], value)
            full_max[axis] = max(full_max[axis], value)
        if len(samples) < SAMPLE_LIMIT:
            samples.append(point)
        elif count > SAMPLE_LIMIT:
            replacement = rng.randrange(row_index + 1)
            if replacement < SAMPLE_LIMIT:
                samples[replacement] = point
    if count == 0:
        raise ValueError("geometry contains no vertices")
    return {
        "format": file_format,
        "vertex_count": count,
        "face_count": face_count,
        "coordinate_summary": _coordinate_summary(samples, full_min, full_max, count),
    }


def _parse_obj(path: Path) -> dict:
    rng = random.Random(SAMPLE_SEED)
    vertices = 0
    samples: list[tuple[float, float, float]] = []
    full_min = [math.inf, math.inf, math.inf]
    full_max = [-math.inf, -math.inf, -math.inf]
    face_count = 0
    with path.open("r", encoding="utf-8", errors="strict") as source:
        for line_number, line in enumerate(source, start=1):
            fields = line.strip().split()
            if not fields or fields[0].startswith("#"):
                continue
            if fields[0] == "v":
                if len(fields) < 4:
                    raise ValueError(f"invalid OBJ vertex at line {line_number}")
                point = tuple(float(value) for value in fields[1:4])
                if not all(math.isfinite(value) for value in point):
                    raise ValueError(
                        f"non-finite geometry coordinate at line {line_number}"
                    )
                for axis, value in enumerate(point):
                    full_min[axis] = min(full_min[axis], value)
                    full_max[axis] = max(full_max[axis], value)
                if len(samples) < SAMPLE_LIMIT:
                    samples.append(point)
                else:
                    replacement = rng.randrange(vertices + 1)
                    if replacement < SAMPLE_LIMIT:
                        samples[replacement] = point
                vertices += 1
            elif fields[0] == "f":
                if len(fields) < 4:
                    raise ValueError(f"invalid OBJ face at line {line_number}")
                face_count += 1
    if not vertices:
        raise ValueError("OBJ contains no vertices")
    return {
        "format": "obj",
        "vertex_count": vertices,
        "face_count": face_count,
        "coordinate_summary": _coordinate_summary(
            samples, full_min, full_max, vertices
        ),
    }


def inspect_geometry(path: Path) -> dict:
    suffix = path.suffix.lower()
    if suffix == ".ply":
        return _parse_ascii_ply(path)
    if suffix == ".obj":
        return _parse_obj(path)
    raise ValueError(f"unsupported geometry format for direct inspection: {suffix}")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def evaluate_manifest(manifest_path: Path) -> dict:
    manifest_path = manifest_path.resolve()
    if _is_protected_raw(manifest_path):
        raise ValueError(f"refusing to read protected raw evidence: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise TypeError("manifest root must be an object")
    required = ("candidate_id", "method", "candidate_state", "metrics")
    missing = [key for key in required if key not in manifest]
    if missing:
        raise ValueError(f"manifest is missing required fields: {', '.join(missing)}")
    metrics = manifest["metrics"]
    if not isinstance(metrics, dict):
        raise TypeError("metrics must be an object")
    normalized_metrics = {
        field: _optional_count(metrics.get(field), field) for field in COUNT_FIELDS
    }
    input_count = normalized_metrics["input_image_count"]
    used_count = normalized_metrics["used_image_count"]
    registered_count = normalized_metrics["registered_image_count"]
    if input_count is not None and used_count is not None and used_count > input_count:
        raise ValueError("used_image_count cannot exceed input_image_count")
    if (
        used_count is not None
        and registered_count is not None
        and registered_count > used_count
    ):
        raise ValueError("registered_image_count cannot exceed used_image_count")
    reprojection = metrics.get("reprojection_error_px")
    if reprojection is not None:
        if not isinstance(reprojection, dict):
            raise TypeError("reprojection_error_px must be an object or null")
        normalized_metrics["reprojection_error_px"] = {
            field: _finite_number(
                reprojection.get(field), f"reprojection_error_px.{field}"
            )
            if reprojection.get(field) is not None
            else None
            for field in REPROJECTION_FIELDS
        }
        reprojection_summary = normalized_metrics["reprojection_error_px"]
        ordered_reprojection = [
            reprojection_summary[field]
            for field in ("median_px", "p90_px", "p95_px", "max_px")
        ]
        if any(value is None for value in ordered_reprojection):
            raise ValueError("reprojection median/p90/p95/max are required together")
        if ordered_reprojection != sorted(ordered_reprojection):
            raise ValueError("reprojection quantiles must be non-decreasing")
        if (
            reprojection_summary["mean_px"] is not None
            and reprojection_summary["mean_px"] > reprojection_summary["max_px"]
        ):
            raise ValueError("reprojection mean_px cannot exceed max_px")
    else:
        normalized_metrics["reprojection_error_px"] = None
    for field in ("observation_count",):
        normalized_metrics[field] = _optional_count(metrics.get(field), field)
    for field in ("mean_track_length", "trajectory_extent_ratio"):
        value = metrics.get(field)
        normalized_metrics[field] = (
            None if value is None else _finite_number(value, field)
        )
    track_lengths = metrics.get("track_length")
    if track_lengths is not None:
        if not isinstance(track_lengths, dict):
            raise TypeError("track_length must be an object or null")
        normalized_metrics["track_length"] = {
            field: _finite_number(track_lengths.get(field), f"track_length.{field}")
            for field in TRACK_FIELDS
        }
        track = normalized_metrics["track_length"]
        ordered_track = [
            track[field] for field in ("min", "median", "p90", "p95", "max")
        ]
        if ordered_track != sorted(ordered_track):
            raise ValueError("track-length quantiles must be non-decreasing")
        if not track["min"] <= track["mean"] <= track["max"]:
            raise ValueError("track-length mean must lie between min and max")
    else:
        normalized_metrics["track_length"] = None
    angles = metrics.get("triangulation_angle_deg")
    if angles is not None:
        if not isinstance(angles, dict):
            raise TypeError("triangulation_angle_deg must be an object or null")
        normalized_metrics["triangulation_angle_deg"] = {
            field: _finite_number(
                angles.get(field),
                f"triangulation_angle_deg.{field}",
                maximum=180.0,
            )
            for field in ANGLE_FIELDS_DEG
        }
        angle_quantiles = [
            normalized_metrics["triangulation_angle_deg"][field]
            for field in ANGLE_FIELDS_DEG
        ]
        if angle_quantiles != sorted(angle_quantiles):
            raise ValueError("triangulation-angle quantiles must be non-decreasing")
    else:
        normalized_metrics["triangulation_angle_deg"] = None
    for field in ("runtime_seconds", "peak_vram_mib"):
        value = metrics.get(field)
        normalized_metrics[field] = (
            None if value is None else _finite_number(value, field)
        )

    artifacts = []
    total_bytes = 0
    geometry = None
    declared_artifacts = manifest.get("artifacts", [])
    if not isinstance(declared_artifacts, list):
        raise TypeError("artifacts must be a list")
    for artifact in declared_artifacts:
        if not isinstance(artifact, dict) or not isinstance(artifact.get("path"), str):
            raise TypeError("each artifact must contain a string path")
        path = _artifact_path(artifact["path"], manifest_path)
        size = path.stat().st_size
        total_bytes += size
        item = {
            "role": artifact.get("role", "unspecified"),
            "path": str(path),
            "size_bytes": size,
        }
        if artifact.get("record_sha256", False):
            item["sha256"] = _sha256(path)
        artifacts.append(item)
        if artifact.get("inspect_geometry", False):
            if geometry is not None:
                raise ValueError(
                    "at most one artifact may be selected for geometry inspection"
                )
            geometry = inspect_geometry(path)

    state = manifest["candidate_state"]
    if not isinstance(state, str):
        raise TypeError("candidate_state must be a string")
    if not state:
        raise ValueError("candidate_state must be a non-empty string")
    result = {
        "schema_version": 1,
        "candidate_id": manifest["candidate_id"],
        "method": manifest["method"],
        "method_version": manifest.get("method_version"),
        "candidate_state": state,
        "dense_eligible": manifest.get("dense_eligible", False),
        "inputs": manifest.get("inputs", {}),
        "metrics": normalized_metrics,
        "geometry": geometry,
        "artifacts": artifacts,
        "total_artifact_bytes": total_bytes if artifacts else None,
        "source_artifact_hashes": manifest.get("source_artifact_hashes", {}),
        "provenance": manifest.get("provenance", {}),
        "physical_validation": {
            "status": "blocked_on_user_measurement",
            "measurements_provided": False,
            "metric_or_cad_accuracy_claim": False,
        },
        "limitations": manifest.get("limitations", []),
    }
    if not isinstance(result["dense_eligible"], bool):
        raise TypeError("dense_eligible must be boolean")
    return result


def markdown_report(results: list[dict]) -> str:
    rows = [
        "| Candidate | Method | State | Input/used/registered | Sparse/dense points | Mesh vertices/faces | Components | Reprojection p95 (px) | Artifact bytes | Dense eligible |",
        "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in results:
        metrics = item["metrics"]
        reprojection = metrics["reprojection_error_px"]
        p95 = (
            "—"
            if reprojection is None or reprojection["p95_px"] is None
            else f"{reprojection['p95_px']:.3f}"
        )
        rows.append(
            "| {candidate} | {method} | {state} | {images} | {points} | {mesh} | {components} | {p95} | {bytes} | {dense} |".format(
                candidate=item["candidate_id"],
                method=item["method"],
                state=item["candidate_state"],
                images=_format_metric_counts(
                    metrics,
                    "input_image_count",
                    "used_image_count",
                    "registered_image_count",
                ),
                points=_format_metric_counts(
                    metrics, "sparse_point_count", "dense_point_count"
                ),
                mesh=_format_metric_counts(
                    metrics, "mesh_vertex_count", "mesh_face_count"
                ),
                components=_format_metric_counts(metrics, "connected_component_count"),
                p95=p95,
                bytes=(
                    "—"
                    if item["total_artifact_bytes"] is None
                    else item["total_artifact_bytes"]
                ),
                dense="yes" if item["dense_eligible"] else "no",
            )
        )
    rows.extend(
        [
            "",
            "Physical/metric accuracy remains blocked on user measurements; these are internal/scale-free diagnostics only.",
        ]
    )
    return "\n".join(rows) + "\n"


def _format_metric_counts(metrics: dict, *keys: str) -> str:
    return "/".join("—" if metrics[key] is None else str(metrics[key]) for key in keys)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifests", nargs="+", type=Path)
    parser.add_argument("--json-output", type=Path)
    parser.add_argument("--markdown-output", type=Path)
    args = parser.parse_args(argv)
    try:
        results = [evaluate_manifest(path) for path in args.manifests]
        output = json.dumps(results, indent=2, sort_keys=True) + "\n"
        if args.json_output:
            json_output = _safe_output_path(args.json_output)
            json_output.parent.mkdir(parents=True, exist_ok=True)
            json_output.write_text(output, encoding="utf-8")
        else:
            sys.stdout.write(output)
        if args.markdown_output:
            markdown_output = _safe_output_path(args.markdown_output)
            markdown_output.parent.mkdir(parents=True, exist_ok=True)
            markdown_output.write_text(markdown_report(results), encoding="utf-8")
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
