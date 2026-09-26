"""Small synthetic-fixture mesh transform and OBJ/ASCII STL exporters."""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path

Vector3 = tuple[float, float, float]
Matrix3 = tuple[Vector3, Vector3, Vector3]

_RAW_EVIDENCE_ROOT = (
    "results",
    "colmap",
    "main-front",
    "pre-mapper-handoff-v1",
    "pre-mapper",
)


def _number(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be numeric")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _vertices(values: Sequence[Sequence[float]]) -> list[Vector3]:
    converted = []
    for index, vertex in enumerate(values):
        if len(vertex) != 3:
            raise ValueError(f"vertex {index} must have exactly three coordinates")
        converted.append(tuple(_number(value, f"vertex {index}") for value in vertex))
    if not converted:
        raise ValueError("mesh must contain at least one vertex")
    return converted


def _rotation(values: Sequence[Sequence[float]]) -> Matrix3:
    if len(values) != 3 or any(len(row) != 3 for row in values):
        raise ValueError("source_to_target_rotation must be a 3x3 matrix")
    matrix = tuple(
        tuple(_number(value, "rotation element") for value in row) for row in values
    )
    for row_index in range(3):
        for column_index in range(3):
            dot = sum(
                matrix[row_index][axis] * matrix[column_index][axis]
                for axis in range(3)
            )
            expected = 1.0 if row_index == column_index else 0.0
            if not math.isclose(dot, expected, rel_tol=0.0, abs_tol=1e-8):
                raise ValueError("source_to_target_rotation must be orthonormal")
    determinant = (
        matrix[0][0] * (matrix[1][1] * matrix[2][2] - matrix[1][2] * matrix[2][1])
        - matrix[0][1] * (matrix[1][0] * matrix[2][2] - matrix[1][2] * matrix[2][0])
        + matrix[0][2] * (matrix[1][0] * matrix[2][1] - matrix[1][1] * matrix[2][0])
    )
    if not math.isclose(determinant, 1.0, rel_tol=0.0, abs_tol=1e-8):
        raise ValueError("source_to_target_rotation must be a proper rotation")
    return matrix  # type: ignore[return-value]


def transform_vertices(
    vertices: Sequence[Sequence[float]],
    source_to_target_rotation: Sequence[Sequence[float]],
    scale_factor: float = 1.0,
) -> list[Vector3]:
    """Rotate source vertices into target axes and apply an explicit scalar.

    The target convention is +X forward, +Y left, +Z up. The scalar has no
    implied unit; 1.0 preserves the source's arbitrary scale.
    """
    points = _vertices(vertices)
    rotation = _rotation(source_to_target_rotation)
    scale = _number(scale_factor, "scale_factor")
    if scale <= 0:
        raise ValueError("scale_factor must be positive")
    transformed = [
        tuple(
            scale * sum(rotation[row][axis] * point[axis] for axis in range(3))
            for row in range(3)
        )
        for point in points
    ]
    if not all(math.isfinite(value) for point in transformed for value in point):
        raise ValueError("transformed coordinates must remain finite")
    return transformed


def _faces(
    values: Sequence[Sequence[int]], vertex_count: int
) -> list[tuple[int, int, int]]:
    converted = []
    for face_index, face in enumerate(values):
        if len(face) != 3:
            raise ValueError(f"face {face_index} must be a triangle")
        if any(isinstance(index, bool) or not isinstance(index, int) for index in face):
            raise TypeError(f"face {face_index} indices must be integers")
        triangle = tuple(face)
        if len(set(triangle)) != 3:
            raise ValueError(f"face {face_index} repeats a vertex index")
        if any(index < 0 or index >= vertex_count for index in triangle):
            raise ValueError(f"face {face_index} index is out of range")
        converted.append(triangle)
    if not converted:
        raise ValueError("mesh must contain at least one triangular face")
    return converted  # type: ignore[return-value]


def _output_path(path: Path) -> Path:
    resolved = path.resolve()
    parts = resolved.parts
    for capture in ("capture-A", "capture-B"):
        protected = (*_RAW_EVIDENCE_ROOT, capture, "raw")
        if any(
            parts[start : start + len(protected)] == protected
            for start in range(len(parts) - len(protected) + 1)
        ):
            raise ValueError(
                f"refusing to write inside protected raw evidence: {resolved}"
            )
    return resolved


def _format_vector(values: Sequence[float]) -> str:
    # 17 significant digits round-trip every IEEE-754 binary64 value. Lower
    # precision can collapse a valid small triangle at a large coordinate
    # offset when serializing OBJ/STL vertices.
    return " ".join(f"{value:.17g}" for value in values)


def _unit_triangle_normal(points: Sequence[Vector3], a: int, b: int, c: int) -> Vector3:
    first, second, third = points[a], points[b], points[c]
    edge1 = tuple(second[axis] - first[axis] for axis in range(3))
    edge2 = tuple(third[axis] - first[axis] for axis in range(3))
    normal = (
        edge1[1] * edge2[2] - edge1[2] * edge2[1],
        edge1[2] * edge2[0] - edge1[0] * edge2[2],
        edge1[0] * edge2[1] - edge1[1] * edge2[0],
    )
    magnitude = math.sqrt(sum(value * value for value in normal))
    if not math.isfinite(magnitude) or magnitude == 0:
        raise ValueError("triangle must have finite, non-zero area")
    return tuple(value / magnitude for value in normal)  # type: ignore[return-value]


def write_obj(
    path: Path, vertices: Sequence[Sequence[float]], faces: Sequence[Sequence[int]]
) -> None:
    """Write a triangular OBJ mesh after validating all inputs."""
    output = _output_path(path)
    points = _vertices(vertices)
    triangles = _faces(faces, len(points))
    for a, b, c in triangles:
        _unit_triangle_normal(points, a, b, c)
    lines = [*(f"v {_format_vector(point)}" for point in points)]
    lines.extend(f"f {a + 1} {b + 1} {c + 1}" for a, b, c in triangles)
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_ascii_stl(
    path: Path, vertices: Sequence[Sequence[float]], faces: Sequence[Sequence[int]]
) -> None:
    """Write an ASCII STL mesh, deriving unit facet normals from each triangle."""
    output = _output_path(path)
    points = _vertices(vertices)
    triangles = _faces(faces, len(points))
    lines = ["solid mesh"]
    for a, b, c in triangles:
        first, second, third = points[a], points[b], points[c]
        unit_normal = _unit_triangle_normal(points, a, b, c)
        lines.append(f"  facet normal {_format_vector(unit_normal)}")
        lines.append("    outer loop")
        lines.extend(
            f"      vertex {_format_vector(point)}" for point in (first, second, third)
        )
        lines.extend(("    endloop", "  endfacet"))
    lines.append("endsolid mesh")
    output.write_text("\n".join(lines) + "\n", encoding="utf-8")
