import importlib.util
import json
from pathlib import Path

import numpy as np
import pytest

from scripts import m15_mesh as m15

ROOT = Path(__file__).resolve().parents[1]
CFG = json.loads((ROOT / "configs/m15-01-mesh-v1.json").read_text())
COLMAP = Path(CFG["tool"]["colmap"])


def sphere_cloud(n=4000, r=0.05, seed=0):
    rng = np.random.default_rng(seed)
    v = rng.normal(size=(n, 3))
    v /= np.linalg.norm(v, axis=1)[:, None]
    return v * r, v, np.tile(np.array([200, 100, 50], np.uint8), (n, 1))


def test_mesh_roundtrip_and_stats(tmp_path):
    verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1]], float)
    faces = np.array([[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]])
    cols = np.array([[1, 2, 3]] * 4, np.uint8)
    m15.write_mesh(tmp_path / "t.ply", verts, cols, faces)
    v, c, f = m15.read_mesh(tmp_path / "t.ply")
    assert np.allclose(v, verts) and (c == cols).all() and (f == faces).all()
    stats = m15.mesh_stats(v, f)
    assert (
        stats["components"] == 1
        and stats["boundary_edges"] == 0
        and stats["non_manifold_edges"] == 0
    )
    assert stats["largest_component_area_fraction"] == pytest.approx(1.0)
    open_stats = m15.mesh_stats(v, f[:3])  # drop one face: three boundary edges
    assert open_stats["boundary_edges"] == 3


def test_two_components_are_counted():
    a = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float)
    verts = np.vstack([a, a + 5, a + 10])
    faces = np.array([[0, 1, 2], [3, 4, 5], [6, 7, 8]])
    stats = m15.mesh_stats(verts, faces)
    assert stats["components"] == 3 and stats[
        "largest_component_area_fraction"
    ] == pytest.approx(1 / 3)


def test_fidelity_zero_for_identical_and_detects_offset():
    pts, _, _ = sphere_cloud()
    same = m15.fidelity(pts, pts, CFG["fidelity"])
    assert same["cloud_to_mesh_median_m"] < 1e-6
    shifted = m15.fidelity(pts, pts + np.array([0.01, 0, 0]), CFG["fidelity"])
    assert shifted["cloud_to_mesh_median_m"] > 0.003


def test_surface_samples_include_centroids():
    verts = np.array([[0, 0, 0], [3, 0, 0], [0, 3, 0]], float)
    cols = np.array([[0, 0, 0], [30, 30, 30], [60, 60, 60]], np.uint8)
    s, c = m15.surface_samples(verts, cols, np.array([[0, 1, 2]]))
    assert len(s) == 4 and np.allclose(s[-1], [1, 1, 0]) and (c[-1] == 30).all()


def result(**over):
    fid = {
        "cloud_to_mesh_median_m": 0.002,
        "cloud_to_mesh_p90_m": 0.005,
        "mesh_to_cloud_p90_m": 0.005,
    }
    base = {
        "mesh_stats": {"faces": 5000, "largest_component_area_fraction": 0.99},
        "fidelity": fid,
        "mesh_minus_cloud_mm": {k: 0.5 for k in CFG["outcome_dimension_ids"]},
        "cloud_dims_available": CFG["outcome_dimension_ids"],
    }
    base.update(over)
    return base


def test_classify_precedence():
    assert m15.classify(result(), CFG) == "A"
    assert m15.classify(result(error="x"), CFG) == "D"
    assert (
        m15.classify(
            result(mesh_stats={"faces": 10, "largest_component_area_fraction": 1.0}),
            CFG,
        )
        == "D"
    )
    assert (
        m15.classify(
            result(fidelity={**result()["fidelity"], "cloud_to_mesh_median_m": 0.01}),
            CFG,
        )
        == "C"
    )
    assert (
        m15.classify(
            result(mesh_stats={"faces": 5000, "largest_component_area_fraction": 0.3}),
            CFG,
        )
        == "C"
    )
    assert (
        m15.classify(
            result(mesh_stats={"faces": 5000, "largest_component_area_fraction": 0.7}),
            CFG,
        )
        == "B"
    )
    bad = {k: 0.5 for k in CFG["outcome_dimension_ids"]} | {"E02": 6.0}
    assert m15.classify(result(mesh_minus_cloud_mm=bad), CFG) == "B"
    assert m15.classify(result(mesh_minus_cloud_mm={}), CFG) == "B"  # fail closed
    few = {"E02": 0.1, "E03": 0.1, "E04": 0.1}
    assert (
        m15.classify(
            result(mesh_minus_cloud_mm=few, cloud_dims_available=list(few)), CFG
        )
        == "B"
    )
    missing = {k: 0.5 for k in CFG["outcome_dimension_ids"][:4]}
    assert (
        m15.classify(result(mesh_minus_cloud_mm=missing), CFG) == "B"
    )  # an available cloud dim lost in the mesh


@pytest.mark.skipif(not COLMAP.exists(), reason="COLMAP binary not installed")
def test_real_poisson_mesher_on_a_sphere(tmp_path):
    pts, nrm, col = sphere_cloud(6000)
    src, dst = tmp_path / "in.ply", tmp_path / "mesh.ply"
    m15.write_input_ply(src, pts, nrm, col)
    m15.run_mesher(str(COLMAP), src, dst, 6, 0)
    v, c, f = m15.read_mesh(dst)
    assert len(f) > 1000
    stats = m15.mesh_stats(v, f)
    assert stats["largest_component_area_fraction"] > 0.9
    r = np.linalg.norm(v, axis=1)
    assert abs(np.median(r) - 0.05) < 0.002
    s, _ = m15.surface_samples(v, c, f)
    assert m15.fidelity(pts, s, CFG["fidelity"])["cloud_to_mesh_median_m"] < 0.003


def test_cli_pin_and_no_overwrite(tmp_path, monkeypatch):
    assert (
        m15.main(
            [
                "--protocol-sha256",
                "0" * 64,
                "--out",
                str(tmp_path / "x.json"),
                "--work-dir",
                str(tmp_path / "w"),
            ]
        )
        == 1
    )
    assert not (tmp_path / "x.json").exists()
    out = tmp_path / "o.json"
    out.write_text("{}")
    assert (
        m15.main(
            [
                "--protocol-sha256",
                m15.PROTOCOL_SHA256,
                "--out",
                str(out),
                "--work-dir",
                str(tmp_path / "w"),
            ]
        )
        == 1
    )
    assert out.read_text() == "{}"


def test_run_with_fake_mesher(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "syn", ROOT / "tests" / "test_m12_02.py"
    )
    syn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(syn)
    p, c = syn.synthetic(seed=0)
    normals = np.zeros_like(p)
    normals[:, 1] = 1.0
    monkeypatch.setattr(
        m15,
        "load_cloud_with_normals",
        lambda label, cfg2: (p, normals, c, {"support_y_m": -9.0}),
    )
    monkeypatch.setattr(
        m15.common,
        "roi_masks",
        lambda pts, roi: (np.ones(len(pts), bool), np.ones(len(pts), bool)),
    )
    monkeypatch.setattr(
        m15.common,
        "sha256_file",
        lambda path: (
            CFG["tool"]["colmap_sha256"]
            if str(path) == CFG["tool"]["colmap"]
            else __import__("hashlib").sha256(Path(path).read_bytes()).hexdigest()
        ),
    )

    def fake_mesher(colmap, src, dst, depth, trim):
        verts = p[::20]
        faces = np.array([[i, i + 1, i + 2] for i in range(0, len(verts) - 3, 3)])
        m15.write_mesh(dst, verts, c[::20], faces)

    monkeypatch.setattr(m15, "run_mesher", fake_mesher)
    out = m15.run(CFG | {"sensitivity": CFG["sensitivity"][:1]}, tmp_path)
    assert out["outcome"] in set("ABCD") and out["primary"]["mesh_stats"]["faces"] > 0
    assert len(out["sensitivity_not_decisive"]) == 1


def test_voxel_downsample_colors_rule():
    pts = np.array([[0.0, 0, 0], [0.0004, 0, 0], [0.01, 0, 0]])
    cols = np.array([[10, 10, 10], [30, 30, 30], [200, 0, 0]], np.uint8)
    p, c = m15.voxel_downsample_colors(pts, cols, 0.001)
    assert len(p) == 2 and (c[0] == 20).all() and (c[1] == [200, 0, 0]).all()


def test_non_finite_fidelity_is_D(tmp_path, monkeypatch):
    verts = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], float) * 0.1
    faces = np.array([[0, 1, 2]] * 1200)

    def fake(colmap, src, dst, depth, trim):
        m15.write_mesh(dst, verts, np.zeros((3, 3), np.uint8), faces)

    monkeypatch.setattr(m15, "run_mesher", fake)
    monkeypatch.setattr(m15, "write_input_ply", lambda *a, **k: None)
    monkeypatch.setattr(m15, "fidelity", lambda *a, **k: {"x": float("nan")})
    out = m15.run_one(
        CFG,
        9,
        7,
        tmp_path,
        verts,
        verts,
        np.zeros((3, 3), np.uint8),
        {"support_y_m": 0.0},
        {},
        {},
    )
    assert out["outcome"] == "D" and out["error"] == "non-finite fidelity"
