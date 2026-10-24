#!/usr/bin/env python3
"""M16-01: decimate the Capture A mesh, move it to the robot frame (mm, Z up) and write a binary STL.

No physical value is used. The checks compare the export with the M15 mesh and the metricized cloud.
"""

from __future__ import annotations

import argparse
import struct
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m12_02_evaluate as ev2
from scripts import m12_dimensions as base
from scripts import m14_register as reg1
from scripts import m15_mesh as m15

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m16-01-export-v1.json"
PROTOCOL_SHA256 = "f2b7e7e1cc769414e9298e59c807fede5501da638f297f96b2c9cc534bf95d67"
Unavailable = base.Unavailable


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M16-01 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    for name, pinned in config["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != pinned:
            raise ValueError(f"frozen hash mismatch: {name}")
    return config


def decimate_cluster(
    verts: np.ndarray, faces: np.ndarray, voxel: float
) -> tuple[np.ndarray, np.ndarray]:
    """Vertex clustering: one vertex (the mean) per voxel; collapsed and duplicate faces are dropped."""
    keys, inverse = np.unique(
        np.floor(verts / voxel).astype(np.int64), axis=0, return_inverse=True
    )
    inverse = inverse.reshape(-1)
    count = np.bincount(inverse)[:, None]
    new = np.zeros((len(keys), 3))
    np.add.at(new, inverse, verts)
    new /= count
    f = inverse[faces]
    ok = (f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])
    f = f[ok]
    # drop duplicate faces regardless of vertex order, keep the first orientation
    canon = np.sort(f, axis=1)
    _, first = np.unique(canon, axis=0, return_index=True)
    f = f[np.sort(first)]
    used = np.unique(f)
    remap = -np.ones(len(new), dtype=np.int64)
    remap[used] = np.arange(len(used))
    return new[used], remap[f]


def export_frame(
    frame: dict, up: np.ndarray, max_tilt_deg: float
) -> tuple[np.ndarray, dict]:
    """Rotation whose columns are the export axes (x long, y axle, z up) and the up alignment."""
    rot = frame["R"].copy()
    if rot[:, 2] @ up < 0:
        rot = rot @ np.diag(
            [1.0, -1.0, -1.0]
        )  # 180 degrees about x keeps the frame right-handed
    cos_up = float(rot[:, 2] @ up)
    info = {
        "z_dot_up": cos_up,
        "tilt_deg": float(np.degrees(np.arccos(np.clip(cos_up, -1, 1)))),
        "tilt_ok": bool(cos_up >= np.cos(np.deg2rad(max_tilt_deg))),
    }
    return rot, info


def to_export(
    points: np.ndarray, origin: np.ndarray, rot: np.ndarray, scale: float
) -> np.ndarray:
    return (points - origin) @ rot * scale


def write_stl(path: Path, verts: np.ndarray, faces: np.ndarray) -> None:
    tri = verts[faces].astype("<f4")
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    norm = np.linalg.norm(normal, axis=1, keepdims=True)
    normal = np.divide(normal, norm, out=np.zeros_like(normal), where=norm > 0).astype(
        "<f4"
    )
    rec = np.zeros(
        len(faces), dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]
    )
    rec["n"], rec["v"] = normal, tri
    path.write_bytes(
        b"M16-01 Capture A mesh, mm, Z up".ljust(80, b" ")
        + struct.pack("<I", len(faces))
        + rec.tobytes()
    )


def read_stl(path: Path) -> np.ndarray:
    data = path.read_bytes()
    (n,) = struct.unpack("<I", data[80:84])
    if len(data) != 84 + 50 * n:
        raise ValueError("STL size does not match its triangle count")
    rec = np.frombuffer(
        data,
        dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")],
        count=n,
        offset=84,
    )
    return rec["v"].astype(np.float64)


def stl_checks(tri: np.ndarray, n_faces: int, cfg: dict) -> dict:
    area = 0.5 * np.linalg.norm(
        np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]), axis=1
    )
    pts = tri.reshape(-1, 3)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    ext = hi - lo
    return {
        "triangles": len(tri),
        "matches_faces": len(tri) == n_faces,
        "finite": bool(np.isfinite(tri).all()),
        "degenerate_triangles": int((area <= cfg["degenerate_area_mm2"]).sum()),
        "bbox_min_mm": lo.tolist(),
        "bbox_max_mm": hi.tolist(),
        "extent_mm": ext.tolist(),
        "diagonal_mm": float(np.linalg.norm(ext)),
    }


def classify(result: dict, cfg: dict) -> str:
    t = cfg["thresholds"]
    if any(k not in result for k in ("stl", "deviation", "frame")) or "error" in result:
        return "D"
    stl, dev, frame = result["stl"], result["deviation"], result["frame"]
    if not (stl["finite"] and stl["matches_faces"]):
        return "D"
    if not (
        frame.get("rot_orthonormal")
        and frame.get("rot_det_ok")
        and stl.get("roundtrip_ok")
    ):
        return "D"
    ok = (
        t["faces_min"] <= result["faces"] <= t["faces_max"]
        and stl["degenerate_triangles"] == 0
        and t["diagonal_mm_min"] <= stl["diagonal_mm"] <= t["diagonal_mm_max"]
        and dev["decimated_to_mesh_median_m"] <= t["dev_median_m"]
        and dev["decimated_to_mesh_p99_m"] <= t["dev_p99_m"]
        and dev["mesh_to_decimated_p99_m"] <= t["dev_p99_m"]
        and dev["cloud_to_decimated_median_m"] <= t["c2m_median_m"]
        and dev["cloud_to_decimated_p90_m"] <= t["c2m_p90_m"]
        and frame["tilt_ok"]
    )
    if ok:
        return "A"
    if (
        dev["cloud_to_decimated_median_m"] > t["c2m_median_c_m"]
        or dev["mesh_to_decimated_p99_m"] > t["dev_p99_c_m"]
    ):
        return "C"
    return "B"


def run(config: dict, out_dir: Path) -> dict:
    cfg2 = ev2.protocol_config()
    ext = cfg2["v1"]
    mesh_path = ROOT / config["inputs"]["mesh"]
    if common.sha256_file(mesh_path) != config["inputs"]["mesh_sha256"]:
        raise ValueError("the M15 mesh differs from the pin")
    verts, vcols, faces = m15.read_mesh(mesh_path)
    cloud, _, _, roi = m15.load_cloud_with_normals("A", cfg2)
    result: dict = {"input_faces": len(faces), "input_vertices": len(verts)}
    dv, df = decimate_cluster(verts, faces, config["decimation"]["voxel_m"])
    result["faces"], result["vertices"] = len(df), len(dv)
    full, fcols, _ = base.load_geometry("A", cfg2)
    pts, pcols = base.robot_points(full, fcols, roi, ext)
    try:
        frame = reg1.robot_frame(pts, pcols, ext, config["frame"])
    except Unavailable as error:
        result["error"] = str(error)
        result["outcome"] = classify(result, config)
        return result
    up = np.array(config["frame"]["world_up"], dtype=float)
    rot, info = export_frame(frame, up, config["frame"]["max_tilt_deg"])
    result["frame"] = {
        **info,
        "origin_world_m": frame["origin"].tolist(),
        "axes_world": rot.T.tolist(),
    }
    ex = to_export(dv, frame["origin"], rot, config["export"]["scale_to_mm"])
    stl_path = out_dir / config["export"]["stl_name"]
    write_stl(stl_path, ex, df)
    tri = read_stl(stl_path)
    result["stl"] = stl_checks(tri, len(df), config["stl"])
    back = (tri / config["export"]["scale_to_mm"]) @ rot.T + frame["origin"]
    err = float(np.abs(back - dv[df]).max())
    result["stl"]["roundtrip_max_error_mm"] = err * config["export"]["scale_to_mm"]
    result["stl"]["roundtrip_ok"] = (
        err * config["export"]["scale_to_mm"] <= config["stl"]["roundtrip_tol_mm"]
    )
    result["frame"]["rot_orthonormal"] = bool(
        np.allclose(rot.T @ rot, np.eye(3), atol=1e-9)
    )
    result["frame"]["rot_det_ok"] = bool(abs(np.linalg.det(rot) - 1.0) < 1e-9)
    result["stl_sha256"] = common.sha256_file(stl_path)
    result["stl_bytes"] = stl_path.stat().st_size
    orig_s, _ = m15.surface_samples(verts, vcols, faces)
    new_s, _ = m15.surface_samples(dv, np.zeros((len(dv), 3), np.uint8), df)
    d_dm = reg1.nearest_distance(
        reg1.voxel_downsample(new_s, config["fidelity"]["downsample_m"]),
        reg1.voxel_downsample(orig_s, config["fidelity"]["downsample_m"]),
    )
    d_md = reg1.nearest_distance(
        reg1.voxel_downsample(orig_s, config["fidelity"]["downsample_m"]),
        reg1.voxel_downsample(new_s, config["fidelity"]["downsample_m"]),
    )
    cf = m15.fidelity(cloud, new_s, config["fidelity"])
    result["deviation"] = {
        "decimated_to_mesh_median_m": float(np.median(d_dm)), "decimated_to_mesh_p99_m": float(np.percentile(d_dm, 99)),
        "mesh_to_decimated_median_m": float(np.median(d_md)), "mesh_to_decimated_p99_m": float(np.percentile(d_md, 99)),
        "cloud_to_decimated_median_m": cf["cloud_to_mesh_median_m"], "cloud_to_decimated_p90_m": cf["cloud_to_mesh_p90_m"], "cloud_to_decimated_p99_m": cf["cloud_to_mesh_p99_m"],
    }  # fmt: skip
    result["mesh_stats_decimated"] = m15.mesh_stats(dv, df)
    result["area_ratio_decimated_over_mesh_descriptive"] = result[
        "mesh_stats_decimated"
    ]["area_m2"] / float(m15.face_areas(verts, faces).sum())
    result["outcome"] = classify(result, config)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--protocol-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        config = protocol_config(args.protocol_sha256)
        stl_path = args.out_dir / config["export"]["stl_name"]
        if args.out.exists() or stl_path.exists():
            raise ValueError("output exists")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        result = run(config, args.out_dir)
        result["provenance"] = {
            "protocol_sha256": common.sha256_file(PROTOCOL),
            "m16_export_sha256": common.sha256_file(Path(__file__).resolve()),
        }
        args.out.write_text(common.dump_json(result), encoding="utf-8")
        print(result["outcome"])
        return 0
    except Exception as error:  # noqa: BLE001
        print(f"m16_export: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
