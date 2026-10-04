#!/usr/bin/env python3
"""Run the frozen M10-03 VGGT-Omega adapter without changing M10 scoring.

This intentionally has no knobs for model, preprocessing, filtering, or frame
selection.  It writes a CANDIDATE_LOCAL / ARBITRARY_SCALE point candidate;
``m10_evaluate.py`` alone performs the contract's diagnostic pose placement.
"""

from __future__ import annotations

import argparse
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

CHECKPOINT_BYTES = 4_576_706_117
CHECKPOINT_SHA256 = "c02da418b18bb01d0392598d3f6147366bcde1bb70fd08a5e3bf7925b0667934"
CHECKPOINT_REVISION = "1041e80fc0e911235d3426b0a3d9a81075111a53"
UPSTREAM_COMMIT = "48b23c8ce72c9a8fcf987f0d7f43d8e4870759f6"
AXIS = np.diag([1.0, -1.0, -1.0, 1.0])
ROOT = Path(__file__).resolve().parents[1]


def depth_edge(depth: np.ndarray, rtol: float = 0.03, kernel: int = 3) -> np.ndarray:
    """Local, dependency-free equivalent of upstream visual_util.depth_edge."""
    depth = np.asarray(depth)
    original = depth.shape
    depth = depth.reshape(-1, *original[-2:])
    pad = kernel // 2
    padded = np.pad(depth, ((0, 0), (pad, pad), (pad, pad)), mode="edge")
    high, low = np.full_like(depth, -np.inf), np.full_like(depth, np.inf)
    for row in range(kernel):
        for col in range(kernel):
            window = padded[:, row : row + depth.shape[-2], col : col + depth.shape[-1]]
            high, low = np.maximum(high, window), np.minimum(low, window)
    return ((high - low) / np.maximum(np.abs(depth), 1e-6) > rtol).reshape(original)


def filter_points(
    points: np.ndarray, depth: np.ndarray, confidence: np.ndarray
) -> np.ndarray:
    """Upstream predictions_to_glb defaults, except its display-only subsampling."""
    confidence = np.asarray(confidence, dtype=np.float32).copy()
    confidence[depth_edge(np.asarray(depth)[..., 0], rtol=0.03, kernel=3)] = 0.0
    flat_points, flat_conf = points.reshape(-1, 3), confidence.reshape(-1)
    finite = np.isfinite(flat_points).all(axis=1) & np.isfinite(flat_conf)
    threshold = np.percentile(flat_conf[finite], 20.0) if np.any(finite) else np.inf
    return finite & (flat_conf >= threshold) & (flat_conf > 1e-5)


def homogeneous_extrinsics(extrinsic: np.ndarray) -> np.ndarray:
    """Expand official OpenCV camera-from-world 3x4 matrices to 4x4."""
    extrinsic = np.asarray(extrinsic)
    if extrinsic.ndim != 3 or extrinsic.shape[1:] != (3, 4):
        raise ValueError("VGGT extrinsic must have shape (views, 3, 4)")
    out = np.zeros((len(extrinsic), 4, 4), dtype=extrinsic.dtype)
    out[:, :3] = extrinsic
    out[:, 3, 3] = 1.0
    return out


def pixel_center_unproject(
    depth: np.ndarray, extrinsic: np.ndarray, intrinsic: np.ndarray
) -> np.ndarray:
    """Training convention: u+0.5/v+0.5, then OpenCV camera-to-world."""
    depth = np.asarray(depth)[..., 0]
    _, height, width = depth.shape
    v, u = np.meshgrid(
        np.arange(height, dtype=np.float32) + 0.5,
        np.arange(width, dtype=np.float32) + 0.5,
        indexing="ij",
    )
    xyz = np.stack(
        (
            (u[None] - intrinsic[:, None, None, 0, 2])
            / intrinsic[:, None, None, 0, 0]
            * depth,
            (v[None] - intrinsic[:, None, None, 1, 2])
            / intrinsic[:, None, None, 1, 1]
            * depth,
            depth,
        ),
        axis=-1,
    )
    c2w = np.linalg.inv(homogeneous_extrinsics(extrinsic))
    return np.einsum("nij,nhwj->nhwi", c2w[:, :3, :3], xyz) + c2w[:, None, None, :3, 3]


def write_ply(path: Path, points: np.ndarray) -> None:
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(points)}\n"
        "property float x\nproperty float y\nproperty float z\nend_header\n"
    )
    path.write_bytes(header.encode("ascii") + np.asarray(points, dtype="<f4").tobytes())


def checkpoint_provenance(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"missing checkpoint: {path}")
    if path.name != "vggt_omega_1b_512.pt":
        raise ValueError("checkpoint filename differs from frozen primary checkpoint")
    actual = common.sha256_file(path)
    if path.stat().st_size != CHECKPOINT_BYTES or actual != CHECKPOINT_SHA256:
        raise ValueError(
            "checkpoint size or SHA-256 differs from frozen official provenance"
        )
    return {
        "repository": "facebook/VGGT-Omega",
        "revision": CHECKPOINT_REVISION,
        "filename": path.name,
        "bytes": path.stat().st_size,
        "sha256": actual,
    }


def image_paths(
    capture: str, tier: str, datasets: Path
) -> tuple[list[int], list[str], dict]:
    frozen = common.load_json(common.FROZEN_PATH)
    dataset = datasets / capture
    manifest = m10_intake.verify_dataset(dataset)
    expected = frozen["captures"][capture]
    if (
        manifest["identity"]["session_uuid"] != expected["session_uuid"]
        or manifest["identity"]["package_digest_sha256"]
        != expected["package_digest_sha256"]
        or manifest["view_selection"] != expected["view_selection"]
    ):
        raise ValueError("canonical dataset does not match frozen capture identity")
    indices = frozen["captures"][capture]["view_selection"]["tiers"][tier][
        "frame_indices"
    ]
    indices = sorted(indices)
    paths = [datasets / capture / "rgb" / f"{index:06d}.jpg" for index in indices]
    if any(not path.is_file() for path in paths):
        raise ValueError("frozen input tier cannot be reproduced")
    return indices, [str(path) for path in paths], frozen


class GpuMonitor:
    def __init__(self) -> None:
        self.peak_mb = 0.0
        self.sample_count = 0
        self.error: str | None = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self) -> None:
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
                self.sample_count += 1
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

    def require_sample(self) -> None:
        if self.error is not None or self.sample_count == 0:
            raise RuntimeError(
                f"nvidia-smi monitoring failed: {self.error or 'no sample'}"
            )


def write_failure(
    path: Path | None, args: argparse.Namespace, error: Exception
) -> None:
    """Persist non-scientific execution failure evidence when an output is named."""
    if path is None:
        return
    path.mkdir(parents=True, exist_ok=True)
    record = {
        "record_version": "m10-vggt-omega-failure-v1",
        "capture": args.capture,
        "tier": args.tier,
        "profile": args.profile,
        "checkpoint_path": str(args.checkpoint),
        "error_type": type(error).__name__,
        "error": str(error),
        "protocol_sha256": common.sha256_file(
            ROOT / "configs" / "m10-03-vggt-omega-v1.json"
        ),
    }
    (path / "failure.json").write_text(common.dump_json(record), encoding="utf-8")


def run(args: argparse.Namespace) -> dict:
    import torch
    from vggt_omega.models import VGGTOmega
    from vggt_omega.utils.load_fn import load_and_preprocess_images
    from vggt_omega.utils.pose_enc import encoding_to_camera

    protocol = ROOT / "configs" / "m10-03-vggt-omega-v1.json"
    if (
        common.sha256_file(protocol)
        != "86ce0b30c2b50130a697a30822846527f430fe97bf367b16ed9c87d9d827bed3"
    ):
        raise ValueError("frozen M10-03 protocol changed unexpectedly")
    provenance = checkpoint_provenance(args.checkpoint)
    provenance["access_approval"] = (
        "HF gated access approved before download; authenticated user 1222-takeshi"
    )
    indices, paths, frozen = image_paths(args.capture, args.tier, args.datasets)
    torch.manual_seed(0)
    torch.backends.cudnn.benchmark = False
    torch.cuda.reset_peak_memory_stats()
    started = time.monotonic()
    images = load_and_preprocess_images(paths, mode="balanced", image_resolution=512)
    if tuple(images.shape[-2:]) != (448, 592):
        raise ValueError(
            f"unexpected frozen preprocessing shape {tuple(images.shape[-2:])}"
        )
    state = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
    if isinstance(state, dict):
        state = state.get("model", state.get("state_dict", state))
    model = VGGTOmega().eval()
    model.load_state_dict(state, strict=True)
    with GpuMonitor() as monitor, torch.inference_mode():
        model = model.to("cuda")
        prediction = model(images.to("cuda"))
        extrinsic, intrinsic = encoding_to_camera(
            prediction["pose_enc"], prediction["images"].shape[-2:]
        )
        depth = prediction["depth"].detach().float().cpu().numpy()[0]
        confidence = prediction["depth_conf"].detach().float().cpu().numpy()[0]
        extrinsic = extrinsic.detach().float().cpu().numpy()[0]
        intrinsic = intrinsic.detach().float().cpu().numpy()[0]
    monitor.require_sample()
    allocated = torch.cuda.max_memory_allocated() / 2**30
    reserved = torch.cuda.max_memory_reserved() / 2**30
    runtime = {
        "input_frames": len(indices),
        "input_tensor_shape": list(images.shape),
        "dtype": "bf16 autocast (upstream default)",
        "peak_allocated_gib": allocated,
        "peak_reserved_gib": reserved,
        "peak_total_gpu_used_mib": monitor.peak_mb,
        "wall_clock_s": time.monotonic() - started,
    }
    if reserved > 10.0 or monitor.peak_mb > 11.5 * 1024:
        raise RuntimeError(f"VRAM safety limit exceeded: {runtime}")
    if args.profile:
        return {
            "profile": runtime,
            "checkpoint": provenance,
            "capture": args.capture,
            "tier": args.tier,
        }
    points = pixel_center_unproject(depth, extrinsic, intrinsic)
    keep = filter_points(points, depth, confidence)
    args.out.mkdir(parents=True, exist_ok=False)
    np.save(args.out / "depth.npy", depth)
    np.save(args.out / "depth_conf.npy", confidence)
    np.save(args.out / "extrinsic.npy", extrinsic)
    np.save(args.out / "intrinsic.npy", intrinsic)
    write_ply(args.out / "dense.ply", points.reshape(-1, 3)[keep])
    c2w = np.linalg.inv(homogeneous_extrinsics(extrinsic)) @ AXIS
    (args.out / "poses.jsonl").write_text(
        "".join(
            json.dumps(
                {"frame_index": i, "camera_to_world": pose.tolist()},
                allow_nan=False,
                sort_keys=True,
            )
            + "\n"
            for i, pose in zip(indices, c2w, strict=True)
        ),
        encoding="utf-8",
    )
    log = {
        "checkpoint": provenance,
        "protocol_sha256": common.sha256_file(protocol),
        "upstream_commit": UPSTREAM_COMMIT,
        "preprocessing": {
            "mode": "balanced",
            "image_resolution": 512,
            "network_input_hw": [448, 592],
            "crop": "none",
        },
        "filter": {
            "depth_edge": {"rtol": 0.03, "kernel": 3},
            "confidence_percentile": 20,
            "confidence_floor": 1e-5,
            "masking": "none",
            "subsampling": "none",
        },
        "unprojection": "pixel centers u+0.5, v+0.5",
        "runtime": runtime,
        "retained_points": int(keep.sum()),
    }
    (args.out / "run_log.json").write_text(common.dump_json(log), encoding="utf-8")
    capture = frozen["captures"][args.capture]
    artifact = lambda name: {
        "path": name,
        "sha256": common.sha256_file(args.out / name),
    }
    manifest = {
        "contract_version": "m10-candidate-v1",
        "candidate_id": f"{capture['label']}-candidate/vggt-omega-1b-512/{args.tier}/primary",
        "method": {
            "name": "vggt-omega",
            "version": "1b-512",
            "commit": UPSTREAM_COMMIT,
        },
        "model": {
            "checkpoint": "vggt_omega_1b_512.pt",
            "revision_sha256": CHECKPOINT_SHA256,
            "hf_revision": CHECKPOINT_REVISION,
            "checkpoint_sha256": CHECKPOINT_SHA256,
            "license": "FAIR Noncommercial Research License v1; RESEARCH-COMPARISON-ONLY",
        },
        "capture": {
            "key": args.capture,
            "label": capture["label"],
            "session_uuid": capture["session_uuid"],
            "package_digest_sha256": capture["package_digest_sha256"],
        },
        "input": {"tier": args.tier, "frame_indices": indices},
        "command": "scripts/m10_vggt_omega.py (frozen M10-03)",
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
            "mesh": {"unavailable": "VGGT depth point candidate; no post-hoc meshing"},
            "logs": artifact("run_log.json"),
        },
        "registered_frame_indices": indices,
        "notes": "Model-local frame is first frozen input; evaluator-side Umeyama is diagnostic only.",
    }
    (args.out / "candidate.json").write_text(
        common.dump_json(manifest), encoding="utf-8"
    )
    return {"candidate": str(args.out / "candidate.json"), "runtime": runtime}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", choices=("capture-a", "capture-b"), required=True)
    parser.add_argument("--tier", choices=("small", "medium", "large"), required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--failure-out", type=Path)
    args = parser.parse_args()
    if not args.profile and args.out is None:
        parser.error("--out is required without --profile")
    if args.profile and args.failure_out is None:
        parser.error("--failure-out is required with --profile")
    try:
        print(common.dump_json(run(args)), end="")
    except Exception as error:  # noqa: BLE001 - persist all runtime failures
        write_failure(args.failure_out or args.out, args, error)
        print(f"m10_vggt_omega: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
