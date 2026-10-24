import json
from pathlib import Path

import numpy as np
import pytest

from scripts import m16_export as m16

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "configs/m16-01-export-v1.json").read_text())


def grid_mesh(n=60, size=0.12):
    xs = np.linspace(0, size, n)
    xx, yy = np.meshgrid(xs, xs)
    verts = np.c_[xx.ravel(), yy.ravel(), 0.01 * np.sin(xx.ravel() * 40)]
    faces = []
    for i in range(n - 1):
        for j in range(n - 1):
            a = i * n + j
            faces += [[a, a + 1, a + n], [a + 1, a + n + 1, a + n]]
    return verts, np.array(faces)


def test_decimation_reduces_and_keeps_surface():
    v, f = grid_mesh()
    dv, df = m16.decimate_cluster(v, f, 0.006)
    assert len(df) < len(f) and len(dv) < len(v)
    assert len(df) == len(np.unique(np.sort(df, axis=1), axis=0))  # no duplicate faces
    assert (
        (df[:, 0] != df[:, 1]) & (df[:, 1] != df[:, 2]) & (df[:, 0] != df[:, 2])
    ).all()
    assert df.max() == len(dv) - 1  # no unreferenced vertices
    d = m16.reg1.nearest_distance(dv, v)
    assert d.max() < 0.006  # within one cell
    area = lambda a, b: m16.m15.face_areas(a, b).sum()
    assert area(dv, df) == pytest.approx(area(v, f), rel=0.1)


def test_decimation_is_deterministic_and_drops_collapsed_faces():
    v = np.array([[0, 0, 0], [0.0001, 0, 0], [0.1, 0, 0], [0, 0.1, 0]], float)
    f = np.array([[0, 1, 2], [0, 2, 3], [1, 2, 3]])
    a = m16.decimate_cluster(v, f, 0.01)
    b = m16.decimate_cluster(v, f, 0.01)
    assert (a[0] == b[0]).all() and (a[1] == b[1]).all()
    assert len(a[1]) == 1  # the three faces collapse to the same triangle


def test_stl_roundtrip_and_checks(tmp_path):
    v, f = grid_mesh(10)
    path = tmp_path / "t.stl"
    m16.write_stl(path, v * 1000, f)
    tri = m16.read_stl(path)
    assert len(tri) == len(f) and np.allclose(tri, v[f] * 1000, atol=1e-3)
    chk = m16.stl_checks(tri, len(f), CFG["stl"])
    assert chk["matches_faces"] and chk["finite"] and chk["degenerate_triangles"] == 0
    assert chk["diagonal_mm"] == pytest.approx(
        np.linalg.norm(np.ptp(v * 1000, axis=0)), rel=1e-4
    )
    path.write_bytes(path.read_bytes()[:-10])
    with pytest.raises(ValueError):
        m16.read_stl(path)


def test_export_frame_makes_z_up_and_right_handed():
    up = np.array([0.0, 1.0, 0.0])
    for flip in (1.0, -1.0):
        z = np.array([0.0, flip, 0.0])
        x = np.array([1.0, 0.0, 0.0])
        y = np.cross(z, x)
        rot, info = m16.export_frame({"R": np.c_[x, y, z]}, up, 15.0)
        assert rot[:, 2] @ up > 0 and info["tilt_ok"]
        assert np.linalg.det(rot) == pytest.approx(1.0)
    tilted = np.array([0.0, np.cos(np.deg2rad(30)), np.sin(np.deg2rad(30))])
    x = np.array([1.0, 0, 0])
    _, info = m16.export_frame({"R": np.c_[x, np.cross(tilted, x), tilted]}, up, 15.0)
    assert not info["tilt_ok"] and info["tilt_deg"] == pytest.approx(30.0)


def test_to_export_units_and_origin():
    pts = np.array([[1.0, 2.0, 3.0]])
    out = m16.to_export(pts, np.array([1.0, 2.0, 3.0]), np.eye(3), 1000.0)
    assert np.allclose(out, 0.0)
    assert np.allclose(m16.to_export(pts, np.zeros(3), np.eye(3), 1000.0), pts * 1000.0)


def base_result(**over):
    r = {
        "faces": 150000,
        "stl": {"finite": True, "matches_faces": True, "degenerate_triangles": 0, "diagonal_mm": 350.0, "roundtrip_ok": True},
        "deviation": {"decimated_to_mesh_median_m": 0.0005, "decimated_to_mesh_p99_m": 0.0015, "mesh_to_decimated_p99_m": 0.0015,
                      "cloud_to_decimated_median_m": 0.001, "cloud_to_decimated_p90_m": 0.003},
        "frame": {"tilt_ok": True, "rot_orthonormal": True, "rot_det_ok": True},
    }  # fmt: skip
    r.update(over)
    return r


def test_classify_precedence():
    assert m16.classify(base_result(), CFG) == "A"
    assert m16.classify({"error": "x"}, CFG) == "D"
    assert (
        m16.classify(base_result(stl={**base_result()["stl"], "finite": False}), CFG)
        == "D"
    )
    assert (
        m16.classify(
            base_result(stl={**base_result()["stl"], "matches_faces": False}), CFG
        )
        == "D"
    )
    assert m16.classify(base_result(faces=10), CFG) == "B"
    assert (
        m16.classify(
            base_result(
                frame={"tilt_ok": False, "rot_orthonormal": True, "rot_det_ok": True}
            ),
            CFG,
        )
        == "B"
    )
    assert (
        m16.classify({k: v for k, v in base_result().items() if k != "frame"}, CFG)
        == "D"
    )
    assert (
        m16.classify(
            base_result(
                frame={"tilt_ok": True, "rot_orthonormal": True, "rot_det_ok": False}
            ),
            CFG,
        )
        == "D"
    )  # mirrored
    assert (
        m16.classify(
            base_result(stl={**base_result()["stl"], "roundtrip_ok": False}), CFG
        )
        == "D"
    )
    assert (
        m16.classify(base_result(stl={**base_result()["stl"], "diagonal_mm": 3.0}), CFG)
        == "B"
    )
    dev = {**base_result()["deviation"], "mesh_to_decimated_p99_m": 0.006}
    assert m16.classify(base_result(deviation=dev), CFG) == "C"
    dev = {**base_result()["deviation"], "cloud_to_decimated_median_m": 0.01}
    assert m16.classify(base_result(deviation=dev), CFG) == "C"
    dev = {**base_result()["deviation"], "decimated_to_mesh_p99_m": 0.003}
    assert m16.classify(base_result(deviation=dev), CFG) == "B"


def test_cli_pin_and_no_overwrite(tmp_path):
    assert (
        m16.main(
            [
                "--protocol-sha256",
                "0" * 64,
                "--out",
                str(tmp_path / "x.json"),
                "--out-dir",
                str(tmp_path / "o"),
            ]
        )
        == 1
    )
    out = tmp_path / "o.json"
    out.write_text("{}")
    assert (
        m16.main(
            [
                "--protocol-sha256",
                m16.PROTOCOL_SHA256,
                "--out",
                str(out),
                "--out-dir",
                str(tmp_path / "o"),
            ]
        )
        == 1
    )
    assert out.read_text() == "{}"


def test_a_mirrored_export_fails_the_roundtrip_check(tmp_path):
    v, f = grid_mesh(12)
    origin = np.array([0.01, 0.02, 0.03])
    good = np.diag([1.0, -1.0, -1.0])
    mirrored = np.diag([-1.0, 1.0, 1.0])
    for rot, expect_ok in ((good, True), (mirrored, False)):
        ex = m16.to_export(v, origin, rot, 1000.0)
        m16.write_stl(tmp_path / "t.stl", ex, f)
        tri = m16.read_stl(tmp_path / "t.stl")
        back = (
            tri / 1000.0
        ) @ good.T + origin  # the pipeline always inverts with the proper rotation
        ok = float(np.abs(back - v[f]).max()) * 1000.0 <= CFG["stl"]["roundtrip_tol_mm"]
        assert ok is expect_ok
        assert bool(abs(np.linalg.det(rot) - 1.0) < 1e-9) is expect_ok


def test_frame_and_stl_check_values_are_json_serializable():
    info = m16.export_frame({"R": np.eye(3)}, np.array([0.0, 0.0, 1.0]), 15.0)[1]
    json.dumps(info)
    v, f = grid_mesh(6)
    chk = m16.stl_checks(v[f] * 1000, len(f), CFG["stl"])
    json.dumps(chk)
