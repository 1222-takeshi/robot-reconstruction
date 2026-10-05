#!/usr/bin/env python3
"""Run the frozen RGB-only M10-04 DA3-BASE adapter."""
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

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs/m10-04-da3-base-v1.json"
PROTOCOL_SHA256 = "261235b6cfeeb7723a804fc2da1c6305f5ce3a566f97eeb9df2e1d66eb22c083"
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
        raise ValueError("checkpoint size or SHA-256 differs from frozen official provenance")
    return {"repository": "depth-anything/DA3-BASE", "revision": REVISION,
            "filename": path.name, "bytes": path.stat().st_size, "sha256": actual}


def image_paths(capture: str, tier: str, datasets: Path) -> tuple[list[int], list[str], dict]:
    frozen = common.load_json(common.FROZEN_PATH)
    manifest = m10_intake.verify_dataset(datasets / capture)
    expected = frozen["captures"][capture]
    if (manifest["identity"]["session_uuid"] != expected["session_uuid"] or
            manifest["identity"]["package_digest_sha256"] != expected["package_digest_sha256"] or
            manifest["view_selection"] != expected["view_selection"]):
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
    if ext.shape[1:] == (4, 4): return ext
    out = np.zeros((len(ext), 4, 4), dtype=ext.dtype); out[:, :3] = ext; out[:, 3, 3] = 1
    return out


def official_confidence_threshold(conf: np.ndarray, sky: np.ndarray | None) -> float:
    values = conf[~sky] if sky is not None and (~sky).sum() > 10 else conf
    return float(min(max(1.05, np.percentile(values, 40)), np.percentile(values, 90)))


def official_world_points(depth: np.ndarray, intrinsics: np.ndarray, w2c: np.ndarray,
                          conf: np.ndarray, sky: np.ndarray | None = None) -> tuple[np.ndarray, np.ndarray]:
    """Equivalent to upstream glb._depths_to_world_points_with_colors, pre-display alignment."""
    n, h, w = depth.shape; u, v = np.meshgrid(np.arange(w), np.arange(h)); pix = np.stack([u, v, np.ones_like(u)], -1).reshape(-1, 3)
    threshold = official_confidence_threshold(conf, sky); pieces = []
    for i in range(n):
        valid = np.isfinite(depth[i]) & (depth[i] > 0) & np.isfinite(conf[i]) & (conf[i] >= threshold)
        ids = np.flatnonzero(valid.reshape(-1)); rays = np.linalg.inv(intrinsics[i]) @ pix[ids].T
        cam = rays * depth[i].reshape(-1)[ids][None]; world = (np.linalg.inv(homogeneous(w2c)[i]) @ np.vstack([cam, np.ones((1, len(ids))) ]))[:3].T
        pieces.append(world.astype(np.float32))
    return (np.concatenate(pieces) if pieces else np.empty((0, 3), np.float32), np.array(threshold))


def write_ply(path: Path, points: np.ndarray) -> None:
    header = f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\nend_header\n"
    path.write_bytes(header.encode() + np.asarray(points, dtype="<f4").tobytes())


class GpuMonitor:
    def __init__(self): self.peak_mb = 0.; self.error = None; self.samples = 0; self.stop = threading.Event(); self.thread = threading.Thread(target=self._sample, daemon=True)
    def _sample(self):
        while not self.stop.is_set():
            try:
                used = subprocess.check_output(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"], text=True).strip().splitlines()[0]
                self.peak_mb = max(self.peak_mb, float(used)); self.samples += 1
            except (OSError, subprocess.CalledProcessError, ValueError, IndexError) as error: self.error = str(error); return
            self.stop.wait(.1)
    def __enter__(self): self.thread.start(); return self
    def __exit__(self, *_): self.stop.set(); self.thread.join()
    def require_sample(self):
        if self.error or not self.samples: raise RuntimeError(f"nvidia-smi monitoring failed: {self.error or 'no sample'}")


def write_failure(path: Path | None, args: argparse.Namespace, error: Exception) -> None:
    if path is None: return
    path.mkdir(parents=True, exist_ok=True)
    (path / "failure.json").write_text(common.dump_json({"record_version": "m10-da3-base-failure-v1", "capture": args.capture, "tier": args.tier, "profile": args.profile, "checkpoint_path": str(args.checkpoint), "error_type": type(error).__name__, "error": str(error), "protocol_sha256": common.sha256_file(PROTOCOL)}), encoding="utf-8")


def run(args: argparse.Namespace) -> dict:
    import torch
    from safetensors.torch import load_file
    from depth_anything_3.api import DepthAnything3
    if common.sha256_file(PROTOCOL) != PROTOCOL_SHA256: raise ValueError("frozen M10-04 protocol changed unexpectedly")
    provenance = checkpoint_provenance(args.checkpoint); indices, paths, frozen = image_paths(args.capture, args.tier, args.datasets)
    torch.manual_seed(0); torch.backends.cudnn.benchmark = False; torch.cuda.reset_peak_memory_stats(); started = time.monotonic()
    model = DepthAnything3(model_name="da3-base").eval()
    incompatible = model.load_state_dict(load_file(str(args.checkpoint)), strict=False)
    model = model.to("cuda")
    with GpuMonitor() as monitor, torch.inference_mode():
        prediction = model.inference(paths, extrinsics=None, intrinsics=None, align_to_input_ext_scale=False, use_ray_pose=False, ref_view_strategy="saddle_balanced", process_res=504, process_res_method="upper_bound_resize", export_dir=None)
    monitor.require_sample(); allocated = torch.cuda.max_memory_allocated()/2**30; reserved = torch.cuda.max_memory_reserved()/2**30
    runtime = {"input_frames": len(indices), "input_hw": list(prediction.depth.shape[1:]), "dtype": "official bf16 autocast", "peak_allocated_gib": allocated, "peak_reserved_gib": reserved, "peak_total_gpu_used_mib": monitor.peak_mb, "wall_clock_s": time.monotonic()-started}
    if reserved > 10 or monitor.peak_mb > 11.5*1024: raise RuntimeError(f"VRAM safety limit exceeded: {runtime}")
    if args.profile:
        profile = {"profile": runtime, "checkpoint": provenance, "capture": args.capture, "tier": args.tier}
        args.failure_out.mkdir(parents=True, exist_ok=True)
        (args.failure_out / "profile.json").write_text(common.dump_json(profile), encoding="utf-8")
        return profile
    points, threshold = official_world_points(prediction.depth, prediction.intrinsics, prediction.extrinsics, prediction.conf, getattr(prediction, "sky_mask", None))
    args.out.mkdir(parents=True, exist_ok=False)
    for name, value in (("depth.npy",prediction.depth),("confidence.npy",prediction.conf),("extrinsics_w2c.npy",prediction.extrinsics),("intrinsics.npy",prediction.intrinsics)):
        np.save(args.out/name, value)
    write_ply(args.out/"dense.ply", points)
    c2w = np.linalg.inv(homogeneous(prediction.extrinsics)) @ AXIS
    (args.out/"poses.jsonl").write_text("".join(json.dumps({"frame_index":i,"camera_to_world":p.tolist()},sort_keys=True)+"\n" for i,p in zip(indices,c2w,strict=True)),encoding="utf-8")
    log={"checkpoint":provenance,"protocol_sha256":PROTOCOL_SHA256,"upstream_commit":UPSTREAM_COMMIT,"checkpoint_load":{"strict":False,"official_hub_default":True,"missing_keys":list(incompatible.missing_keys),"unexpected_keys":list(incompatible.unexpected_keys)},"preprocessing":{"process_res":504,"method":"upper_bound_resize","network_input_hw":list(prediction.depth.shape[1:])},"filter":{"confidence_threshold":float(threshold),"formula":"clamp(max(1.05,p40),p90)","background_masking":"none","subsampling":"none"},"runtime":runtime,"retained_points":len(points)}
    (args.out/"run_log.json").write_text(common.dump_json(log),encoding="utf-8")
    cap=frozen["captures"][args.capture]; artifact=lambda n:{"path":n,"sha256":common.sha256_file(args.out/n)}
    manifest={"contract_version":"m10-candidate-v1","candidate_id":f"{cap['label']}-candidate/da3-base/{args.tier}/primary","method":{"name":"da3-base","version":"0.12b","commit":UPSTREAM_COMMIT},"model":{"checkpoint":"model.safetensors","hf_revision":REVISION,"checkpoint_sha256":CHECKPOINT_SHA256,"license":"Apache-2.0"},"capture":{"key":args.capture,"label":cap["label"],"session_uuid":cap["session_uuid"],"package_digest_sha256":cap["package_digest_sha256"]},"input":{"tier":args.tier,"frame_indices":indices},"command":"scripts/m10_da3_base.py (frozen M10-04)","seed":0,"environment":{"python":platform.python_version(),"torch":torch.__version__,"device":torch.cuda.get_device_name(),"upstream_commit":UPSTREAM_COMMIT},"status":"COMPLETED","scale_class":"ARBITRARY_SCALE","coordinate_frame":"CANDIDATE_LOCAL","runtime":{"wall_clock_s":runtime["wall_clock_s"],"gpu_time_s":{"unavailable":"not separately measured"},"peak_vram_mb":round(reserved*1024,3),"peak_cpu_ram_mb":{"unavailable":"not sampled"}},"artifacts":{"camera_poses":artifact("poses.jsonl"),"sparse_points":{"unavailable":"no sparse stage"},"dense_points":artifact("dense.ply"),"mesh":{"unavailable":"depth point candidate; no post-hoc meshing"},"logs":artifact("run_log.json")},"registered_frame_indices":indices,"notes":"DA3 model-local frame; evaluator-side Umeyama is diagnostic only."}
    (args.out/"candidate.json").write_text(common.dump_json(manifest),encoding="utf-8"); return {"candidate":str(args.out/"candidate.json"),"runtime":runtime}


def main() -> int:
    p=argparse.ArgumentParser(description=__doc__); p.add_argument("--capture",choices=("capture-a","capture-b"),required=True); p.add_argument("--tier",choices=("small","medium","large"),required=True); p.add_argument("--checkpoint",type=Path,required=True); p.add_argument("--out",type=Path); p.add_argument("--datasets",type=Path,default=Path("results/m10/datasets")); p.add_argument("--profile",action="store_true"); p.add_argument("--failure-out",type=Path); args=p.parse_args()
    if not args.profile and args.out is None: p.error("--out is required without --profile")
    if args.profile and args.failure_out is None: p.error("--failure-out is required with --profile")
    try: print(common.dump_json(run(args)),end="")
    except Exception as error: write_failure(args.failure_out or args.out,args,error); print(f"m10_da3_base: {error}",file=sys.stderr); return 1
    return 0
if __name__ == "__main__": raise SystemExit(main())
