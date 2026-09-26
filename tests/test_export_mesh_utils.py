import math
from pathlib import Path

import pytest

from scripts.export_mesh_utils import transform_vertices, write_ascii_stl, write_obj


def test_transform_maps_synthetic_axes_and_applies_only_explicit_scale():
    vertices = [(0, 1, 0), (1, 0, 0), (0, 0, 1)]
    source_to_target = ((0, 1, 0), (-1, 0, 0), (0, 0, 1))

    assert transform_vertices(vertices, source_to_target, scale_factor=2) == [
        (2.0, 0.0, 0.0),
        (0.0, -2.0, 0.0),
        (0.0, 0.0, 2.0),
    ]
    assert transform_vertices(vertices, ((1, 0, 0), (0, 1, 0), (0, 0, 1)))[0] == (
        0.0,
        1.0,
        0.0,
    )


@pytest.mark.parametrize(
    ("rotation", "scale", "error"),
    [
        (((1, 0, 0), (0, 2, 0), (0, 0, 1)), 1, "orthonormal"),
        (((1, 0, 0), (0, 1, 0), (0, 0, -1)), 1, "proper rotation"),
        (((1, 0, 0), (0, 1, 0), (0, 0, 1)), 0, "positive"),
        (((1, 0, 0), (0, 1, 0), (0, 0, 1)), float("inf"), "finite"),
    ],
)
def test_transform_rejects_invalid_rotation_or_scale(rotation, scale, error):
    with pytest.raises(ValueError, match=error):
        transform_vertices([(0, 0, 0)], rotation, scale)


def test_transform_rejects_overflowed_output_coordinates():
    identity = ((1, 0, 0), (0, 1, 0), (0, 0, 1))
    with pytest.raises(ValueError, match="remain finite"):
        transform_vertices([(1e308, 0, 0)], identity, scale_factor=1e308)


def test_obj_export_uses_one_based_triangle_indices(tmp_path: Path):
    output = tmp_path / "fixture.obj"
    write_obj(output, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])

    assert output.read_text(encoding="utf-8") == (
        "v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
    )


def test_ascii_stl_exports_triangle_and_normal(tmp_path: Path):
    output = tmp_path / "fixture.stl"
    write_ascii_stl(output, [(0, 0, 0), (1, 0, 0), (0, 1, 0)], [(0, 1, 2)])
    content = output.read_text(encoding="utf-8")

    assert "facet normal 0 0 1" in content
    assert content.count("      vertex ") == 3
    assert content.startswith("solid mesh\n")
    assert content.endswith("endsolid mesh\n")


@pytest.mark.parametrize(
    ("writer", "suffix"), [(write_obj, "obj"), (write_ascii_stl, "stl")]
)
def test_export_preserves_small_triangle_at_large_coordinate_offset(
    tmp_path: Path, writer, suffix: str
):
    vertices = [(1e9, 0, 0), (1e9 + 0.1, 0, 0), (1e9, 0.1, 0)]
    output = tmp_path / f"precision.{suffix}"
    writer(output, vertices, [(0, 1, 2)])

    if writer is write_obj:
        serialized = [
            tuple(float(value) for value in line.split()[1:])
            for line in output.read_text(encoding="utf-8").splitlines()
            if line.startswith("v ")
        ]
    else:
        serialized = [
            tuple(float(value) for value in line.split()[1:])
            for line in output.read_text(encoding="utf-8").splitlines()
            if line.strip().startswith("vertex ")
        ]

    edge1 = tuple(serialized[1][axis] - serialized[0][axis] for axis in range(3))
    edge2 = tuple(serialized[2][axis] - serialized[0][axis] for axis in range(3))
    cross = (
        edge1[1] * edge2[2] - edge1[2] * edge2[1],
        edge1[2] * edge2[0] - edge1[0] * edge2[2],
        edge1[0] * edge2[1] - edge1[1] * edge2[0],
    )
    assert math.sqrt(sum(value * value for value in cross)) > 0


def test_export_rejects_degenerate_stl_triangle(tmp_path: Path):
    with pytest.raises(ValueError, match="non-zero area"):
        write_ascii_stl(
            tmp_path / "degenerate.stl", [(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)]
        )


def test_obj_export_rejects_degenerate_triangle(tmp_path: Path):
    with pytest.raises(ValueError, match="non-zero area"):
        write_obj(
            tmp_path / "degenerate.obj", [(0, 0, 0), (1, 0, 0), (2, 0, 0)], [(0, 1, 2)]
        )


@pytest.mark.parametrize(
    ("faces", "error"),
    [
        ([(0, 0, 2)], "repeats"),
        ([(0, 1, 3)], "out of range"),
        ([(0, 1, True)], "indices must be integers"),
    ],
)
def test_obj_export_rejects_invalid_face_indices(tmp_path: Path, faces, error):
    with pytest.raises((TypeError, ValueError), match=error):
        write_obj(tmp_path / "invalid.obj", [(0, 0, 0), (1, 0, 0), (0, 1, 0)], faces)


def test_export_rejects_paths_resolving_inside_protected_raw_evidence(tmp_path: Path):
    raw = (
        tmp_path
        / "results/colmap/main-front/pre-mapper-handoff-v1/pre-mapper/capture-B/raw"
    )
    raw.mkdir(parents=True)
    link = tmp_path / "raw-link"
    link.symlink_to(raw, target_is_directory=True)

    with pytest.raises(ValueError, match="protected raw evidence"):
        write_obj(link / "fixture.obj", [(0, 0, 0)], [(0, 0, 0)])
