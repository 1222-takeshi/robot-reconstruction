#!/usr/bin/env python3
"""M15-01: Poisson meshing of the metricized Capture A cloud and a frozen mesh-fidelity check.

The mesh is built only from the M11 metricized geometry (positions) with the M10-07 normals and
colours of the same vertices. Physical values are used only to describe, never to build or tune,
the mesh. The Outcome measures whether meshing preserves the cloud, not whether L1 is met.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m12_02_dimensions as v2
from scripts import m12_02_evaluate as ev2
from scripts import m12_dimensions as base
from scripts import m14_register as reg1

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m15-01-mesh-v1.json"
PROTOCOL_SHA256 = "58c09fe54eb870995f40c7e69ea40f089190c53d46cc8c33d24279138fead2d8"
Unavailable = base.Unavailable


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M15-01 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


def read_ply_rows(path: Path) -> tuple[list[str], int, bytes]:
    data = path.read_bytes()
    end = data.index(b"end_header\n") + len(b"end_header\n")
    return data[:end].decode("ascii").splitlines(), end, data


def load_cloud_with_normals(
    label: str, cfg2: dict
) -> tuple[np.ndarray, np.ndarray, np.ndarray, dict]:
    """Metricized xyz + M10-07 normals/colours of the frozen robot band (above the support exclusion)."""
    xyz, _, roi = base.load_geometry(label, cfg2)  # also verifies the input hash pins
    header, end, data = read_ply_rows(
        ROOT / cfg2["inputs"]["m10_07_root"] / f"{label}-primary" / "fused.ply"
    )
    n = int(next(h for h in header if h.startswith("element vertex")).split()[2])
    rows = np.frombuffer(
        data,
        dtype=np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("c", "u1", 3)]),
        count=n,
        offset=end,
    )
    _, robot = common.roi_masks(xyz, roi)
    return (
        xyz[robot].astype(np.float64),
        rows["n"][robot].astype(np.float64),
        rows["c"][robot],
        roi,
    )


def write_input_ply(
    path: Path, points: np.ndarray, normals: np.ndarray, colors: np.ndarray
) -> None:
    rows = np.zeros(
        len(points), dtype=[("p", "<f4", 3), ("n", "<f4", 3), ("c", "u1", 3)]
    )
    rows["p"], rows["n"], rows["c"] = points, normals, colors
    header = (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property float nx\nproperty float ny\nproperty float nz\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
    )
    path.write_bytes(header.encode("ascii") + rows.tobytes())


def run_mesher(colmap: str, src: Path, dst: Path, depth: int, trim: float) -> None:
    cmd = [
        colmap, "poisson_mesher", "--input_path", str(src), "--output_path", str(dst),
        "--PoissonMeshing.depth", str(depth), "--PoissonMeshing.trim", str(trim),
        "--PoissonMeshing.num_threads", "1", "--log_target", "stderr",
    ]  # fmt: skip
    subprocess.run(cmd, check=True, capture_output=True)


def read_mesh(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(vertices, colours, triangle indices) of a COLMAP Poisson mesh PLY (properties read from the header)."""
    header, end, data = read_ply_rows(path)
    nv = int(next(h for h in header if h.startswith("element vertex")).split()[2])
    nf = int(next(h for h in header if h.startswith("element face")).split()[2])
    kinds = {"float": "<f4", "uchar": "u1", "int": "<i4"}
    fields = []
    for line in header[
        : next(i for i, h in enumerate(header) if h.startswith("element face"))
    ]:
        if line.startswith("property"):
            _, kind, name = line.split()
            fields.append((name, kinds[kind]))
    vdt = np.dtype(fields)
    verts = np.frombuffer(data, dtype=vdt, count=nv, offset=end)
    faces = np.frombuffer(
        data, dtype="<i4", count=4 * nf, offset=end + nv * vdt.itemsize
    ).reshape(-1, 4)
    if nf and not (faces[:, 0] == 3).all():
        raise ValueError("non-triangle faces")
    pos = np.c_[verts["x"], verts["y"], verts["z"]].astype(np.float64)
    col = np.c_[verts["red"], verts["green"], verts["blue"]].astype(np.uint8)
    return pos, col, faces[:, 1:].astype(np.int64)


def write_mesh(
    path: Path, verts: np.ndarray, colors: np.ndarray, faces: np.ndarray
) -> None:
    vdt = np.dtype([("p", "<f4", 3), ("c", "u1", 3)])
    rows = np.zeros(len(verts), dtype=vdt)
    rows["p"], rows["c"] = verts, colors
    fr = np.zeros((len(faces), 4), dtype="<i4")
    fr[:, 0], fr[:, 1:] = 3, faces
    header = (
        f"ply\nformat binary_little_endian 1.0\nelement vertex {len(verts)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\n"
        f"element face {len(faces)}\nproperty list int int vertex_indices\nend_header\n"
    )
    path.write_bytes(header.encode("ascii") + rows.tobytes() + fr.tobytes())


def face_areas(verts: np.ndarray, faces: np.ndarray) -> np.ndarray:
    a, b, c = (verts[faces[:, i]] for i in range(3))
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def mesh_stats(verts: np.ndarray, faces: np.ndarray) -> dict:
    areas = face_areas(verts, faces)
    parent = np.arange(len(verts))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for a, b, c in faces:
        ra, rb, rc = find(a), find(b), find(c)
        parent[rb] = ra
        parent[find(rc)] = find(ra)
    root = np.array([find(f) for f in faces[:, 0]])
    comp_area = {}
    for r, ar in zip(root, areas):
        comp_area[r] = comp_area.get(r, 0.0) + float(ar)
    total = float(areas.sum())
    edges = np.sort(np.r_[faces[:, [0, 1]], faces[:, [1, 2]], faces[:, [2, 0]]], axis=1)
    _, counts = np.unique(edges, axis=0, return_counts=True)
    return {
        "vertices": len(verts),
        "faces": len(faces),
        "area_m2": total,
        "components": len(comp_area),
        "largest_component_area_fraction": max(comp_area.values()) / total
        if total
        else 0.0,
        "boundary_edges": int((counts == 1).sum()),
        "non_manifold_edges": int((counts > 2).sum()),
    }


def surface_samples(
    verts: np.ndarray, colors: np.ndarray, faces: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """Vertices plus face centroids (deterministic) with matching colours."""
    cen = verts[faces].mean(axis=1)
    cc = colors[faces].astype(float).mean(axis=1).round().astype(np.uint8)
    return np.vstack([verts, cen]), np.vstack([colors, cc])


def voxel_downsample_colors(
    points: np.ndarray, colors: np.ndarray, voxel: float
) -> tuple[np.ndarray, np.ndarray]:
    """Voxel centroids with the rounded mean colour (deterministic)."""
    keys, inverse = np.unique(
        np.floor(points / voxel).astype(np.int64), axis=0, return_inverse=True
    )
    inverse = inverse.reshape(-1)
    n = np.bincount(inverse)[:, None]
    pos = np.zeros((len(keys), 3))
    col = np.zeros((len(keys), 3))
    np.add.at(pos, inverse, points)
    np.add.at(col, inverse, colors.astype(float))
    return pos / n, np.round(col / n).astype(np.uint8)


def extraction_cloud(
    points: np.ndarray, colors: np.ndarray, roi: dict, cfg2: dict, rule: dict
) -> tuple[np.ndarray, np.ndarray]:
    """The frozen band + height crop, then the common voxel rule (same for cloud and mesh samples)."""
    _, robot = common.roi_masks(points, roi)
    keep = robot & (
        points[:, 1] - roi["support_y_m"] >= cfg2["v1"]["robot"]["min_height_m"]
    )
    return voxel_downsample_colors(points[keep], colors[keep], rule["voxel_m"])


def fidelity(cloud: np.ndarray, samples: np.ndarray, fcfg: dict) -> dict:
    a = reg1.voxel_downsample(cloud, fcfg["downsample_m"])
    b = reg1.voxel_downsample(samples, fcfg["downsample_m"])
    c2m = reg1.nearest_distance(a, b)
    m2c = reg1.nearest_distance(b, a)
    pct = lambda x, q: float(np.percentile(x, q))
    return {
        "cloud_to_mesh_median_m": pct(c2m, 50), "cloud_to_mesh_p90_m": pct(c2m, 90), "cloud_to_mesh_p99_m": pct(c2m, 99),
        "mesh_to_cloud_median_m": pct(m2c, 50), "mesh_to_cloud_p90_m": pct(m2c, 90), "mesh_to_cloud_p99_m": pct(m2c, 99),
        "cloud_points": len(a), "mesh_points": len(b),
    }  # fmt: skip


def classify(result: dict, cfg: dict) -> str:
    t = cfg["thresholds"]
    stats, fid = result.get("mesh_stats"), result.get("fidelity")
    if (
        "error" in result
        or stats is None
        or fid is None
        or stats["faces"] < t["min_faces"]
    ):
        return "D"
    diffs = result.get("mesh_minus_cloud_mm", {})
    ids = cfg["outcome_dimension_ids"]
    dims_ok = len([k for k in ids if k in diffs]) >= 4 and all(
        abs(diffs[k]) / 1000.0 <= t["dim_preserved_m"] for k in diffs if k in ids
    )
    a_ok = (
        fid["cloud_to_mesh_median_m"] <= t["c2m_median_m"]
        and fid["cloud_to_mesh_p90_m"] <= t["c2m_p90_m"]
        and fid["mesh_to_cloud_p90_m"] <= t["m2c_p90_m"]
        and stats["largest_component_area_fraction"] >= t["largest_component_min"]
        and dims_ok
        and len([k for k in ids if k in diffs])
        == len(result.get("cloud_dims_available", ids))
    )
    if a_ok:
        return "A"
    if (
        fid["cloud_to_mesh_median_m"] > t["c2m_median_c_m"]
        or stats["largest_component_area_fraction"] < t["largest_component_c"]
    ):
        return "C"
    return "B"


def run_one(
    config: dict,
    depth: int,
    trim: float,
    work: Path,
    cloud,
    normals,
    colors,
    roi: dict,
    cfg2: dict,
    cloud_dims: dict,
) -> dict:
    src, dst = work / "input.ply", work / f"mesh-d{depth}-t{trim}.ply"
    write_input_ply(src, cloud, normals, colors)
    out: dict = {"depth": depth, "trim": trim}
    try:
        run_mesher(str(Path(config["tool"]["colmap"]).expanduser()), src, dst, depth, trim)
        verts, vcols, faces = read_mesh(dst)
    except (subprocess.CalledProcessError, ValueError, KeyError, OSError) as error:
        out["error"] = str(error)
        out["outcome"] = "D"
        return out
    out["mesh_sha256"] = common.sha256_file(dst)
    if len(faces) < config["thresholds"]["min_faces"]:
        out["mesh_stats"] = {"vertices": len(verts), "faces": len(faces)}
        out["outcome"] = "D"
        return out
    out["mesh_stats"] = mesh_stats(verts, faces)
    samples, scol = surface_samples(verts, vcols, faces)
    out["fidelity"] = fidelity(cloud, samples, config["fidelity"])
    if not all(np.isfinite(v) for v in out["fidelity"].values()):
        out["error"] = "non-finite fidelity"
        out["outcome"] = "D"
        return out
    ep, ec = extraction_cloud(samples, scol, roi, cfg2, config["extraction_rule"])
    ex = v2.extract(ep, ec, cfg2)["dimensions"]
    out["mesh_dims_mm"] = {
        k: (v["value_m"] * 1000.0 if v["available"] else v.get("reason"))
        for k, v in ex.items()
    }
    out["cloud_dims_available"] = [
        k for k in config["outcome_dimension_ids"] if cloud_dims[k]["available"]
    ]
    out["mesh_minus_cloud_mm"] = {
        k: ex[k]["value_m"] * 1000.0 - cloud_dims[k]["value_mm"]
        for k in config["outcome_dimension_ids"]
        if ex[k]["available"] and cloud_dims[k]["available"]
    }
    out["outcome"] = classify(out, config)
    return out


def run(config: dict, work: Path) -> dict:
    cfg2 = ev2.protocol_config()
    if (
        common.sha256_file(Path(config["tool"]["colmap"]).expanduser())
        != config["tool"]["colmap_sha256"]
    ):
        raise ValueError("COLMAP binary differs from the pin")
    cloud, normals, colors, roi = load_cloud_with_normals("A", cfg2)
    cp, cc = extraction_cloud(cloud, colors, roi, cfg2, config["extraction_rule"])
    cloud_ex = v2.extract(cp, cc, cfg2)["dimensions"]
    cloud_dims = {
        k: ({**v, "value_mm": v["value_m"] * 1000.0} if v["available"] else v)
        for k, v in cloud_ex.items()
    }
    primary = run_one(
        config,
        config["poisson"]["depth"],
        config["poisson"]["trim"],
        work,
        cloud,
        normals,
        colors,
        roi,
        cfg2,
        cloud_dims,
    )
    result = {
        "capture": "A",
        "input_points": len(cloud),
        "cloud_dims_mm": {
            k: (v["value_mm"] if v["available"] else v.get("reason"))
            for k, v in cloud_dims.items()
        },
        "primary": primary,
        "outcome": primary["outcome"],
    }
    result["sensitivity_not_decisive"] = [
        run_one(
            config,
            s["depth"],
            s["trim"],
            work,
            cloud,
            normals,
            colors,
            roi,
            cfg2,
            cloud_dims,
        )
        for s in config["sensitivity"]
    ]
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--work-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        config = protocol_config(args.protocol_sha256)
        if args.out.exists() or any(args.work_dir.glob("mesh-*.ply")):
            raise ValueError("output exists")
        args.work_dir.mkdir(parents=True, exist_ok=True)
        result = run(config, args.work_dir)
        result["provenance"] = {
            "protocol_sha256": common.sha256_file(PROTOCOL),
            "m15_mesh_sha256": common.sha256_file(Path(__file__).resolve()),
        }
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(result["outcome"])
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m15_mesh: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
