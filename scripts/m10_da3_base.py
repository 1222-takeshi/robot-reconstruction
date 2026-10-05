#!/usr/bin/env python3
"""Run the frozen RGB-only M10-05 DA3-BASE adapter."""

from __future__ import annotations

import argparse
import datetime
import json
import platform
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m10_intake

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs/m10-05-da3-base-v1.json"
PROTOCOL_SHA256 = "442c65223ae70917661ac53fd716d85da06de03eed371eedd2fb123d14e01bcb"
UPSTREAM_COMMIT = "3d835ec1a5802d64a8b8b15f817a1ab54809bfe4"
REVISION = "f4a6c9b3c95e41c82048423d3493a81ec3fa810e"
CHECKPOINT_SHA256 = "e01067dc1659613083d9145a9a2547ccdbe6ccbbf83c4fe7b3e8a4e2bdae78b5"
CHECKPOINT_BYTES = 541_518_028
AXIS = np.diag([1.0, -1.0, -1.0, 1.0])


def checkpoint_provenance(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"missing checkpoint: {path}")
    if path.name != "model.safetensors":
        raise ValueError("checkpoint filename differs from frozen DA3-BASE checkpoint")
    actual = common.sha256_file(path)
    if path.stat().st_size != CHECKPOINT_BYTES or actual != CHECKPOINT_SHA256:
        raise ValueError(
            "checkpoint size or SHA-256 differs from frozen official provenance"
        )
    return {
        "repository": "depth-anything/DA3-BASE",
        "revision": REVISION,
        "filename": path.name,
        "bytes": path.stat().st_size,
        "sha256": actual,
    }


def image_paths(
    capture: str, tier: str, datasets: Path
) -> tuple[list[int], list[str], dict]:
    if tier != "medium":
        raise ValueError("M10-05 only permits the precommitted medium tier")
    frozen = common.load_json(common.FROZEN_PATH)
    manifest = m10_intake.verify_dataset(datasets / capture)
    expected = frozen["captures"][capture]
    if (
        manifest["identity"]["session_uuid"] != expected["session_uuid"]
        or manifest["identity"]["package_digest_sha256"]
        != expected["package_digest_sha256"]
        or manifest["view_selection"] != expected["view_selection"]
    ):
        raise ValueError("canonical dataset does not match frozen capture identity")
    indices = sorted(expected["view_selection"]["tiers"][tier]["frame_indices"])
    paths = [datasets / capture / "rgb" / f"{i:06d}.jpg" for i in indices]
    if any(not path.is_file() for path in paths):
        raise ValueError("frozen input tier cannot be reproduced")
    return indices, [str(p) for p in paths], frozen


def homogeneous(ext: np.ndarray) -> np.ndarray:
    ext = np.asarray(ext)
    if ext.ndim != 3 or ext.shape[1:] not in ((3, 4), (4, 4)):
        raise ValueError("DA3 extrinsics must be (views,3|4,4)")
    if ext.shape[1:] == (4, 4):
        return ext
    out = np.zeros((len(ext), 4, 4), dtype=ext.dtype)
    out[:, :3] = ext
    out[:, 3, 3] = 1
    return out


def official_confidence_threshold(conf: np.ndarray, sky: np.ndarray | None) -> float:
    values = conf[~sky] if sky is not None and (~sky).sum() > 10 else conf
    return float(min(max(1.05, np.percentile(values, 40)), np.percentile(values, 90)))


def official_world_points(
    depth: np.ndarray,
    intrinsics: np.ndarray,
    w2c: np.ndarray,
    conf: np.ndarray,
    sky: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Equivalent to upstream glb._depths_to_world_points_with_colors, pre-display alignment."""
    depth = np.asarray(depth).copy()
    if sky is not None and np.any(~sky):
        depth[sky] = np.percentile(depth[~sky], 98.0)
    n, h, w = depth.shape
    u, v = np.meshgrid(np.arange(w), np.arange(h))
    pix = np.stack([u, v, np.ones_like(u)], -1).reshape(-1, 3)
    threshold = official_confidence_threshold(conf, sky)
    pieces = []
    for i in range(n):
        valid = (
            np.isfinite(depth[i])
            & (depth[i] > 0)
            & np.isfinite(conf[i])
            & (conf[i] >= threshold)
        )
        ids = np.flatnonzero(valid.reshape(-1))
        rays = np.linalg.inv(intrinsics[i]) @ pix[ids].T
        cam = rays * depth[i].reshape(-1)[ids][None]
        world = (
            np.linalg.inv(homogeneous(w2c)[i])
            @ np.vstack([cam, np.ones((1, len(ids)))])
        )[:3].T
        pieces.append(world.astype(np.float32))
    points = np.concatenate(pieces) if pieces else np.empty((0, 3), np.float32)
    return points[np.isfinite(points).all(axis=1)], np.array(threshold)


def write_ply(path: Path, points: np.ndarray) -> None:
    header = f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n"
    path.write_bytes(header.encode() + np.asarray(points, dtype="<f4").tobytes())


def compare_native(primary: Path, rerun: Path) -> dict:
    """Apply precommitted numerical bounds; gate decisions are checked separately."""
    names = (
        "depth.npy",
        "confidence.npy",
        "extrinsics_w2c.npy",
        "intrinsics.npy",
        "dense.ply",
        "poses.jsonl",
    )
    hashes = {
        name: {
            "primary": common.sha256_file(primary / name),
            "rerun": common.sha256_file(rerun / name),
        }
        for name in names
    }
    identical = all(v["primary"] == v["rerun"] for v in hashes.values())
    if identical:
        return {"byte_identical": True, "equivalent": True, "hashes": hashes}
    stats = {}
    for name in names[:4]:
        a, b = np.load(primary / name), np.load(rerun / name)
        if a.shape != b.shape or not np.isfinite(a).all() or not np.isfinite(b).all():
            return {
                "byte_identical": False,
                "equivalent": False,
                "reason": "invalid shape/nonfinite native outputs",
                "hashes": hashes,
            }
        if name != "extrinsics_w2c.npy":
            stats[name] = float(
                np.percentile(np.abs(a - b) / np.maximum(np.abs(a), 1e-6), 99)
            )
    a = np.linalg.inv(homogeneous(np.load(primary / "extrinsics_w2c.npy")))
    b = np.linalg.inv(homogeneous(np.load(rerun / "extrinsics_w2c.npy")))
    depth = np.load(primary / "depth.npy")
    scale = float(np.median(depth[np.isfinite(depth) & (depth > 0)]))
    stats["camera_centre_relative_max"] = float(
        np.linalg.norm(a[:, :3, 3] - b[:, :3, 3], axis=1).max() / max(scale, 1e-6)
    )
    rel = np.swapaxes(a[:, :3, :3], -1, -2) @ b[:, :3, :3]
    stats["camera_rotation_deg_max"] = float(
        np.degrees(
            np.arccos(np.clip((np.trace(rel, axis1=1, axis2=2) - 1) / 2, -1, 1))
        ).max()
    )
    counts = [
        common.load_json(p / "run_log.json")["retained_points"]
        for p in (primary, rerun)
    ]
    stats["point_count_relative"] = abs(counts[0] - counts[1]) / max(counts[0], 1)
    equivalent = all(
        value <= (0.01 if key == "camera_rotation_deg_max" else 1e-4)
        for key, value in stats.items()
    )
    return {
        "byte_identical": False,
        "equivalent": equivalent,
        "hashes": hashes,
        "numeric": stats,
    }


class GpuMonitor:
    def __init__(self):
        self.peak_mb = 0.0
        self.error = None
        self.samples = 0
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self):
        while not self.stop.is_set():
            try:
                used = (
                    subprocess.check_output(
                        [
                            "nvidia-smi",
                            "--query-gpu=memory.used",
                            "--format=csv,noheader,nounits",
                        ],
                        text=True,
                    )
                    .strip()
                    .splitlines()[0]
                )
                self.peak_mb = max(self.peak_mb, float(used))
                self.samples += 1
            except (
                OSError,
                subprocess.CalledProcessError,
                ValueError,
                IndexError,
            ) as error:
                self.error = str(error)
                return
            self.stop.wait(0.1)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()

    def require_sample(self):
        if self.error or not self.samples:
            raise RuntimeError(
                f"nvidia-smi monitoring failed: {self.error or 'no sample'}"
            )


def write_failure(
    path: Path | None, args: argparse.Namespace, error: Exception
) -> None:
    if path is None:
        return
    path.mkdir(parents=True, exist_ok=True)
    failure = path / f"failure-{time.time_ns()}.json"
    failure.write_text(
        common.dump_json(
            {
                "record_version": "m10-da3-base-failure-v1",
                "capture": args.capture,
                "tier": args.tier,
                "role": args.role,
                "timestamp_utc": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
                "checkpoint_path": str(args.checkpoint),
                "error_type": type(error).__name__,
                "error": str(error),
                "protocol_sha256": common.sha256_file(PROTOCOL),
            }
        ),
        encoding="utf-8",
    )


def run(args: argparse.Namespace) -> dict:
    import torch
    from depth_anything_3.api import DepthAnything3
    from depth_anything_3.model.dinov2 import vision_transformer
    from safetensors.torch import load_model

    if args.out.exists():
        raise ValueError("output directory already exists; preserve prior evidence")
    if common.sha256_file(PROTOCOL) != PROTOCOL_SHA256:
        raise ValueError("frozen M10-05 protocol changed unexpectedly")
    protocol = common.load_json(PROTOCOL)
    for name, digest in protocol["frozen_hashes"].items():
        if common.sha256_file(ROOT / name) != digest:
            raise ValueError(f"frozen contract file changed: {name}")
    provenance = checkpoint_provenance(args.checkpoint)
    indices, paths, frozen = image_paths(args.capture, args.tier, args.datasets)
    if indices != protocol["fixed_frame_indices"][args.capture]:
        raise ValueError("input tier differs from confirmatory precommit")
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("frozen bf16 inference is unavailable")
    timestamp = datetime.datetime.now(datetime.timezone.utc).isoformat()
    adapter_hash = common.sha256_file(Path(__file__))
    commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
    ).strip()
    upstream = Path(vision_transformer.__file__).resolve().parents[4]
    source_commit = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=upstream, text=True
    ).strip()
    if (
        source_commit != UPSTREAM_COMMIT
        or subprocess.check_output(
            ["git", "status", "--porcelain"],
            cwd=upstream,
            text=True,
        ).strip()
    ):
        raise ValueError("pinned upstream source identity changed")
    torch.manual_seed(0)
    torch.backends.cudnn.benchmark = False
    torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    selected = []
    original_selector = vision_transformer.select_reference_view

    def record_selector(*values, **kwargs):
        index = original_selector(*values, **kwargs)
        selected.extend(index.detach().cpu().tolist())
        return index

    vision_transformer.select_reference_view = record_selector
    model = DepthAnything3(model_name="da3-base").eval()
    missing, unexpected = load_model(model, str(args.checkpoint), strict=True)
    model = model.to("cuda")
    load_s = time.monotonic() - started
    stage_times = {}

    def time_stage(method, label):
        def measured(*values, **kwargs):
            start = time.monotonic()
            value = method(*values, **kwargs)
            torch.cuda.synchronize()
            stage_times[label] = time.monotonic() - start
            return value

        return measured

    model._preprocess_inputs = time_stage(model._preprocess_inputs, "preprocessing_s")
    model._run_model_forward = time_stage(model._run_model_forward, "inference_s")
    model._convert_to_prediction = time_stage(
        model._convert_to_prediction, "native_conversion_s"
    )
    inference_started = time.monotonic()
    with GpuMonitor() as monitor, torch.inference_mode():
        prediction = model.inference(
            paths,
            extrinsics=None,
            intrinsics=None,
            align_to_input_ext_scale=False,
            use_ray_pose=False,
            ref_view_strategy="saddle_balanced",
            process_res=504,
            process_res_method="upper_bound_resize",
            export_dir=None,
        )
    monitor.require_sample()
    vision_transformer.select_reference_view = original_selector
    allocated = torch.cuda.max_memory_allocated() / 2**30
    reserved = torch.cuda.max_memory_reserved() / 2**30
    runtime = {
        "input_frames": len(indices),
        "input_hw": list(prediction.depth.shape[1:]),
        "dtype": "official bf16 autocast",
        "peak_allocated_gib": allocated,
        "peak_reserved_gib": reserved,
        "peak_total_gpu_used_mib": monitor.peak_mb,
        "wall_clock_s": time.monotonic() - started,
        "checkpoint_model_load_s": load_s,
        "preprocessing_inference_conversion_s": time.monotonic() - inference_started,
        **stage_times,
    }
    if reserved > 10 or monitor.peak_mb > 11.5 * 1024:
        raise RuntimeError(f"VRAM safety limit exceeded: {runtime}")
    if prediction.depth.shape != (32, 378, 504) or prediction.conf is None:
        raise ValueError("unexpected DA3 output/preprocessing schema")
    if prediction.is_metric or prediction.scale_factor is not None:
        raise ValueError("unexpected metric DA3-BASE output semantics")
    if not all(
        np.isfinite(x).all()
        for x in (
            prediction.depth,
            prediction.conf,
            prediction.extrinsics,
            prediction.intrinsics,
        )
    ):
        raise ValueError("nonfinite native DA3 outputs")
    export_started = time.monotonic()
    points, threshold = official_world_points(
        prediction.depth,
        prediction.intrinsics,
        prediction.extrinsics,
        prediction.conf,
        getattr(prediction, "sky_mask", None),
    )
    args.out.mkdir(parents=True, exist_ok=False)
    for name, value in (
        ("depth.npy", prediction.depth),
        ("confidence.npy", prediction.conf),
        ("extrinsics_w2c.npy", prediction.extrinsics),
        ("intrinsics.npy", prediction.intrinsics),
        ("processed_images.npy", prediction.processed_images),
    ):
        np.save(args.out / name, value)
    for name in ("sky", "sky_mask"):
        value = getattr(prediction, name, None)
        if value is not None:
            np.save(args.out / f"{name}.npy", value)
    for name, value in (prediction.aux or {}).items():
        np.save(args.out / f"aux-{name}.npy", value)
    write_ply(args.out / "dense.ply", points)
    c2w = np.linalg.inv(homogeneous(prediction.extrinsics)) @ AXIS
    (args.out / "poses.jsonl").write_text(
        "".join(
            json.dumps(
                {"frame_index": i, "camera_to_world": p.tolist()}, sort_keys=True
            )
            + "\n"
            for i, p in zip(indices, c2w, strict=True)
        ),
        encoding="utf-8",
    )
    log = {
        "issue": 134,
        "role": args.role,
        "started_utc": timestamp,
        "protocol_precommit": commit,
        "adapter_sha256": adapter_hash,
        "command": sys.argv,
        "frame_indices": indices,
        "selected_reference_input_indices": selected,
        "checkpoint": provenance,
        "protocol_sha256": PROTOCOL_SHA256,
        "upstream_commit": UPSTREAM_COMMIT,
        "checkpoint_load": {
            "strict": True,
            "shared_tensor_load": "official load_model, strict=True",
            "missing_keys": sorted(missing),
            "unexpected_keys": sorted(unexpected),
        },
        "preprocessing": {
            "process_res": 504,
            "method": "upper_bound_resize",
            "network_input_hw": list(prediction.depth.shape[1:]),
        },
        "filter": {
            "confidence_threshold": float(threshold),
            "formula": "clamp(max(1.05,p40),p90)",
            "background_masking": "none",
            "subsampling": "none",
        },
        "runtime": runtime,
        "retained_points": len(points),
        "native_output_hashes": {
            p.name: common.sha256_file(p) for p in sorted(args.out.glob("*.npy"))
        },
    }
    runtime["geometry_export_s"] = time.monotonic() - export_started
    runtime["wall_clock_s"] = time.monotonic() - started
    (args.out / "run_log.json").write_text(common.dump_json(log), encoding="utf-8")
    cap = frozen["captures"][args.capture]

    def artifact(n):
        return {"path": n, "sha256": common.sha256_file(args.out / n)}

    manifest = {
        "contract_version": "m10-candidate-v1",
        "candidate_id": f"{cap['label']}-candidate/da3-base/m10-05/{args.tier}/{args.role}",
        "method": {"name": "da3-base", "version": "0.12b", "commit": UPSTREAM_COMMIT},
        "model": {
            "checkpoint": "model.safetensors",
            "hf_revision": REVISION,
            "checkpoint_sha256": CHECKPOINT_SHA256,
            "revision_sha256": CHECKPOINT_SHA256,
            "license": "Apache-2.0",
        },
        "capture": {
            "key": args.capture,
            "label": cap["label"],
            "session_uuid": cap["session_uuid"],
            "package_digest_sha256": cap["package_digest_sha256"],
        },
        "input": {"tier": args.tier, "frame_indices": indices},
        "command": " ".join(sys.argv),
        "seed": 0,
        "environment": {
            "python": platform.python_version(),
            "torch": torch.__version__,
            "device": torch.cuda.get_device_name(),
            "upstream_commit": UPSTREAM_COMMIT,
        },
        "status": "COMPLETED",
        "scale_class": "ARBITRARY_SCALE",
        "coordinate_frame": "CANDIDATE_LOCAL",
        "runtime": {
            "wall_clock_s": runtime["wall_clock_s"],
            "gpu_time_s": {"unavailable": "not separately measured"},
            "peak_vram_mb": round(reserved * 1024, 3),
            "peak_cpu_ram_mb": {"unavailable": "not sampled"},
        },
        "artifacts": {
            "camera_poses": artifact("poses.jsonl"),
            "sparse_points": {"unavailable": "no sparse stage"},
            "dense_points": artifact("dense.ply"),
            "mesh": {"unavailable": "depth point candidate; no post-hoc meshing"},
            "logs": artifact("run_log.json"),
        },
        "registered_frame_indices": indices,
        "notes": "DA3 model-local frame; evaluator-side Umeyama is diagnostic only.",
    }
    (args.out / "candidate.json").write_text(
        common.dump_json(manifest), encoding="utf-8"
    )
    return {"candidate": str(args.out / "candidate.json"), "runtime": runtime}


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", choices=("capture-a", "capture-b"), required=True)
    p.add_argument("--tier", choices=("medium",), default="medium")
    p.add_argument("--checkpoint", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--role", choices=("primary", "rerun"), required=True)
    p.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    args = p.parse_args()
    try:
        print(common.dump_json(run(args)), end="")
    except Exception as error:  # noqa: BLE001 - preserve every runtime failure
        write_failure(args.out.parent / "failures", args, error)
        print(f"m10_da3_base: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
