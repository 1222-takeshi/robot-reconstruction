#!/usr/bin/env python3
"""M10-02 model-free metric baselines on one frozen capture at a time.

L0 (`arkit-lidar-raw`): native depth back-projected with native ARKit poses,
confidence filtered, nothing else. L1 (`arkit-rgbd-tsdf`): Open3D legacy TSDF
fusion of the same depth/poses (CPU, no color, no pose refinement). Both write
an m10-candidate-v1 run directory evaluated by the unmodified
scripts/m10_evaluate.py. Parameters come only from configs/m10-02-baseline-v1.json.
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import m10_common as common
from scripts import m10_intake

BASELINE_PATH = common.ROOT / "configs" / "m10-02-baseline-v1.json"
STREAM_DIRS = m10_intake.STREAM_DIRS


def load_baseline_config(path: Path | None = None) -> dict:
    config = common.load_json(path or BASELINE_PATH)
    if config.get("version") != "m10-02-baseline-v1":
        raise common.ContractError("unsupported baseline config version")
    tsdf = config["l1_tsdf"]
    for key in ("voxel_length_m", "sdf_trunc_m", "max_depth_m"):
        value = tsdf[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
            raise common.ContractError(f"l1_tsdf.{key} must be positive")
    if tsdf["sdf_trunc_m"] < 2 * tsdf["voxel_length_m"]:
        raise common.ContractError("sdf_trunc_m must span at least two voxels")
    for section in ("l0_raw", "l1_tsdf"):
        if config[section]["min_confidence"] not in (0, 1, 2):
            raise common.ContractError(f"{section}.min_confidence must be 0, 1 or 2")
    return config


def load_capture(dataset: Path, key: str) -> tuple[dict, list[dict]]:
    """Frozen record and source frame records after integrity checks."""
    frozen = common.load_json(common.FROZEN_PATH)
    if frozen["config_sha256"] != common.sha256_file(common.CONFIG_PATH):
        raise common.ContractError("bake-off config changed after freezing")
    if key not in frozen["captures"]:
        raise common.ContractError(f"unknown capture {key!r}")
    capture = frozen["captures"][key]
    manifest = m10_intake.verify_dataset(dataset)
    if (
        manifest["capture_key"] != key
        or manifest["identity"]["session_uuid"] != capture["session_uuid"]
        or manifest["identity"]["package_digest_sha256"]
        != capture["package_digest_sha256"]
        or manifest["files"]["poses/poses.jsonl"]["sha256"] != capture["poses_sha256"]
        or manifest["roi"] != capture["roi"]
        or manifest["view_selection"] != capture["view_selection"]
    ):
        raise common.ContractError(f"{dataset} does not match frozen {key}")
    text = (dataset / "source" / "frames.jsonl").read_text(encoding="utf-8")
    frames = [json.loads(line) for line in text.splitlines()]
    if [f["frame_index"] for f in frames] != list(range(len(frames))):
        raise common.ContractError("frame_index must be contiguous from 0")
    return capture, frames


def read_depth(
    dataset: Path, record: dict, stream: str, conf_stream: str
) -> tuple[np.ndarray, np.ndarray]:
    """(depth float32 meters, confidence uint8) for one frame; sizes checked."""
    info = record[stream]
    width, height = info["width"], info["height"]
    name = Path(info["path"]).name
    depth_path = dataset / STREAM_DIRS[stream] / name
    if record.get(conf_stream) is None:
        raise common.ContractError(f"frame {record['frame_index']}: no {conf_stream}")
    conf_name = Path(record[conf_stream]["path"]).name
    conf_path = dataset / STREAM_DIRS[conf_stream] / conf_name
    depth_bytes, conf_bytes = depth_path.read_bytes(), conf_path.read_bytes()
    if len(depth_bytes) != width * height * 4 or len(conf_bytes) != width * height:
        raise common.ContractError(f"frame {record['frame_index']}: malformed depth")
    depth = np.frombuffer(depth_bytes, "<f4").reshape(height, width)
    confidence = np.frombuffer(conf_bytes, np.uint8).reshape(height, width)
    if confidence.max(initial=0) > 2:
        raise common.ContractError(f"frame {record['frame_index']}: confidence > 2")
    return depth, confidence


def tier_frames(capture: dict, frames: list[dict], tier: str) -> list[dict]:
    tiers = capture["view_selection"]["tiers"]
    if tier not in tiers:
        raise common.ContractError(f"unknown tier {tier!r}")
    return [frames[i] for i in tiers[tier]["frame_indices"]]


# --- L0 ----------------------------------------------------------------------


def l0_points(dataset: Path, records: list[dict], params: dict) -> tuple[dict, dict]:
    """Back-project confidence-filtered native depth (frame order, row-major)."""
    chunks, stats = [], {"pixels": 0, "invalid_depth": 0, "confidence_counts": {}}
    hist = np.zeros(3, dtype=np.int64)
    for record in records:
        depth, confidence = read_depth(
            dataset, record, params["depth_stream"], params["confidence_stream"]
        )
        valid = np.isfinite(depth) & (depth > 0)
        hist += np.bincount(confidence[valid], minlength=3)
        stats["pixels"] += depth.size
        stats["invalid_depth"] += int((~valid).sum())
        keep = (valid & (confidence >= params["min_confidence"])).ravel()
        points = common.backproject(
            depth,
            np.asarray(record["camera_intrinsics"], dtype=np.float64),
            (record["rgb"]["width"], record["rgb"]["height"]),
            np.asarray(record["camera_transform"], dtype=np.float64),
        )[keep]
        chunks.append(
            (
                points,
                confidence.ravel()[keep],
                np.full(len(points), record["frame_index"], dtype=np.uint32),
            )
        )
    stats["confidence_counts"] = {
        name: int(hist[i]) for i, name in enumerate(("low", "medium", "high"))
    }
    cloud = {
        "xyz": np.concatenate([c[0] for c in chunks]).astype(np.float32),
        "confidence": np.concatenate([c[1] for c in chunks]),
        "frame_index": np.concatenate([c[2] for c in chunks]),
    }
    stats["kept_points"] = len(cloud["xyz"])
    return cloud, stats


def write_points_ply(path: Path, cloud: dict) -> None:
    dtype = np.dtype(
        [("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("confidence", "u1"),
         ("frame_index", "<u4")]
    )  # fmt: skip
    data = np.empty(len(cloud["xyz"]), dtype)
    for i, axis in enumerate("xyz"):
        data[axis] = cloud["xyz"][:, i]
    data["confidence"] = cloud["confidence"]
    data["frame_index"] = cloud["frame_index"]
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(data)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        "property uchar confidence\nproperty uint frame_index\nend_header\n"
    )
    path.write_bytes(header.encode("ascii") + data.tobytes())


# --- L1 ----------------------------------------------------------------------


def open3d_camera(record: dict, depth_shape: tuple[int, int]):
    """Open3D intrinsic (integer pixel centres) and world-to-camera extrinsic."""
    import open3d as o3d

    height, width = depth_shape
    k = np.asarray(record["camera_intrinsics"], dtype=np.float64)
    sx, sy = width / record["rgb"]["width"], height / record["rgb"]["height"]
    intrinsic = o3d.camera.PinholeCameraIntrinsic(
        width,
        height,
        k[0, 0] * sx,
        k[1, 1] * sy,
        k[0, 2] * sx - 0.5,  # M9 pixel centre (col + 0.5) -> Open3D col
        k[1, 2] * sy - 0.5,
    )
    c2w = common.arkit_c2w_to_opencv_c2w(np.asarray(record["camera_transform"]))
    return intrinsic, common.invert_rigid(c2w)


def new_volume(params: dict):
    import open3d as o3d

    return o3d.pipelines.integration.ScalableTSDFVolume(
        voxel_length=params["voxel_length_m"],
        sdf_trunc=params["sdf_trunc_m"],
        color_type=o3d.pipelines.integration.TSDFVolumeColorType.NoColor,
    )


def integrate_frame(volume, depth, confidence, record: dict, params: dict) -> None:
    """Integrate one confidence-masked depth map with its native ARKit pose."""
    import open3d as o3d

    masked = np.where(
        np.isfinite(depth) & (confidence >= params["min_confidence"]), depth, 0.0
    ).astype(np.float32)
    color = np.zeros((*masked.shape, 3), dtype=np.uint8)  # geometry only
    rgbd = o3d.geometry.RGBDImage.create_from_color_and_depth(
        o3d.geometry.Image(color),
        o3d.geometry.Image(masked),
        depth_scale=1.0,
        depth_trunc=params["max_depth_m"],
        convert_rgb_to_intensity=False,
    )
    intrinsic, extrinsic = open3d_camera(record, masked.shape)
    volume.integrate(rgbd, intrinsic, extrinsic)


def extract_mesh(volume) -> dict:
    mesh = volume.extract_triangle_mesh()
    return {
        "vertices": np.asarray(mesh.vertices, dtype=np.float64),
        "faces": np.asarray(mesh.triangles, dtype=np.int64),
    }


def tsdf_mesh(dataset: Path, records: list[dict], params: dict) -> dict:
    volume = new_volume(params)
    for record in sorted(records, key=lambda r: r["frame_index"]):
        depth, confidence = read_depth(
            dataset, record, params["depth_stream"], params["confidence_stream"]
        )
        integrate_frame(volume, depth, confidence, record, params)
    return extract_mesh(volume)


def write_mesh_ply(path: Path, mesh: dict) -> None:
    vertices = mesh["vertices"].astype("<f4")
    faces = np.empty(len(mesh["faces"]), np.dtype([("n", "u1"), ("i", "<i4", 3)]))
    faces["n"] = 3
    faces["i"] = mesh["faces"]
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(vertices)}\n"
        "property float x\nproperty float y\nproperty float z\n"
        f"element face {len(faces)}\nproperty list uchar int vertex_indices\n"
        "end_header\n"
    )
    path.write_bytes(header.encode("ascii") + vertices.tobytes() + faces.tobytes())


# --- candidate packaging ----------------------------------------------------------


def git_state() -> tuple[str, bool]:
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    dirty = bool(
        subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    return head, dirty


def write_poses(path: Path, records: list[dict]) -> None:
    path.write_text(
        "".join(
            json.dumps(
                {
                    "frame_index": r["frame_index"],
                    "camera_to_world": r["camera_transform"],
                }
            )
            + "\n"
            for r in records
        ),
        encoding="utf-8",
    )


def artifact(run_dir: Path, name: str) -> dict:
    return {"path": name, "sha256": common.sha256_file(run_dir / name)}


def candidate_manifest(
    *,
    capture: dict,
    key: str,
    tier: str,
    method: str,
    variant: str,
    run_dir: Path,
    artifacts: dict,
    runtime_s: float,
    parameters: dict,
    commit: str,
    argv: list[str],
    notes: str,
) -> dict:
    import numpy

    environment = {
        "python": platform.python_version(),
        "numpy": numpy.__version__,
        "venv": Path(sys.prefix).name,
        "platform": platform.platform(),
        "machine": platform.machine(),
        "parameters": parameters,
        "baseline_config_sha256": common.sha256_file(BASELINE_PATH),
    }
    if method == "arkit-rgbd-tsdf":
        import open3d

        environment["open3d"] = open3d.__version__
        environment["device"] = "CPU (legacy ScalableTSDFVolume)"
    indices = capture["view_selection"]["tiers"][tier]["frame_indices"]
    return {
        "contract_version": "m10-candidate-v1",
        "candidate_id": f"{capture['label']}-candidate/{method}/{tier}/{variant}",
        "method": {"name": method, "version": variant, "commit": commit},
        "model": {"unavailable": "model-free geometric baseline"},
        "capture": {
            "key": key,
            "label": capture["label"],
            "session_uuid": capture["session_uuid"],
            "package_digest_sha256": capture["package_digest_sha256"],
        },
        "input": {"tier": tier, "frame_indices": indices},
        "command": " ".join(argv),
        "seed": {"unavailable": "no randomness in this baseline"},
        "environment": environment,
        "status": "COMPLETED",
        "scale_class": "METRIC_NATIVE",
        "coordinate_frame": "ARKIT_WORLD",
        "runtime": {
            "wall_clock_s": round(runtime_s, 3),
            "gpu_time_s": {"unavailable": "CPU only"},
            "peak_vram_mb": {"unavailable": "CPU only; no GPU used"},
            "peak_cpu_ram_mb": round(
                resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1
            ),
        },
        "artifacts": artifacts,
        "registered_frame_indices": indices,
        "notes": notes,
    }


def resolve_params(config: dict, method: str, variant: str) -> dict:
    if method == "l0":
        return dict(config["l0_raw"])
    params = dict(config["l1_tsdf"])
    if variant != "primary":
        diagnostics = {d["name"]: d for d in params["diagnostic_runs"]}
        if variant not in diagnostics:
            raise common.ContractError(f"unknown variant {variant!r}")
        params.update(
            depth_stream=diagnostics[variant]["depth_stream"],
            confidence_stream=diagnostics[variant]["confidence_stream"],
        )
    return params


def run(args: argparse.Namespace, argv: list[str]) -> Path:
    start = time.perf_counter()  # wall clock covers verification through writing
    config = load_baseline_config()
    params = resolve_params(config, args.method, args.variant)
    commit, dirty = git_state()
    if dirty and not args.allow_dirty:
        raise common.ContractError("working tree modified; commit before final runs")
    run_dir = args.out
    if run_dir.exists():
        raise common.ContractError(f"{run_dir} already exists")
    dataset = args.datasets / args.capture
    capture, frames = load_capture(dataset, args.capture)
    records = tier_frames(capture, frames, args.tier)
    run_dir.mkdir(parents=True)
    unavailable = {"unavailable": "not produced by this baseline"}
    if args.method == "l0":
        cloud, stats = l0_points(dataset, records, params)
        write_points_ply(run_dir / "cloud.ply", cloud)
        method, variant = params["method"], "high-confidence-raw"
        produced = {"dense_points": artifact(run_dir, "cloud.ply"), "mesh": unavailable}
        parameters = {
            k: params[k]
            for k in ("depth_stream", "confidence_stream", "min_confidence")
        }
    else:
        mesh = tsdf_mesh(dataset, records, params)
        write_mesh_ply(run_dir / "mesh.ply", mesh)
        stats = {"vertices": len(mesh["vertices"]), "faces": len(mesh["faces"])}
        method, variant = params["method"], args.variant
        produced = {
            "dense_points": {"unavailable": "TSDF product is the mesh"},
            "mesh": artifact(run_dir, "mesh.ply"),
        }
        parameters = {
            k: params[k]
            for k in (
                "depth_stream",
                "confidence_stream",
                "min_confidence",
                "voxel_length_m",
                "sdf_trunc_m",
                "max_depth_m",
                "integration_order",
            )
        }
    write_poses(run_dir / "poses.jsonl", records)
    runtime = time.perf_counter() - start
    (run_dir / "run_log.json").write_text(
        common.dump_json({"stats": stats, "tracked_tree_dirty": dirty}),
        encoding="utf-8",
    )
    manifest = candidate_manifest(
        capture=capture,
        key=args.capture,
        tier=args.tier,
        method=method,
        variant=variant,
        run_dir=run_dir,
        artifacts={
            "camera_poses": artifact(run_dir, "poses.jsonl"),
            "sparse_points": {"unavailable": "no sparse stage"},
            **produced,
            "logs": artifact(run_dir, "run_log.json"),
        },
        runtime_s=runtime,
        parameters=parameters,
        commit=commit + ("-dirty" if dirty else ""),
        argv=argv,
        notes=(
            "camera poses are the native ARKit poses (placement residual is 0 by "
            "construction); diagnostic run, never a reference"
            if args.variant not in ("primary", "high-confidence-raw")
            else "camera poses are the native ARKit poses (placement residual is "
            "0 by construction)"
        ),
    )
    path = run_dir / "candidate.json"
    path.write_text(common.dump_json(manifest), encoding="utf-8")
    return path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=("l0", "l1"))
    parser.add_argument("--capture", required=True, choices=("capture-a", "capture-b"))
    parser.add_argument("--tier", required=True)
    parser.add_argument("--variant", default="primary")
    parser.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-dirty", action="store_true", help="smoke runs only")
    args = parser.parse_args(argv)
    if args.method == "l0":
        args.variant = "high-confidence-raw"
    try:
        command = ["scripts/m10_baseline.py", *(sys.argv[1:] if argv is None else argv)]
        print(run(args, command))
    except (OSError, KeyError, ValueError) as error:
        print(f"m10_baseline: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
