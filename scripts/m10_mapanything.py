#!/usr/bin/env python3
"""Frozen M10-06 RGB-only MapAnything Apache adapter.

The adapter deliberately keeps model loading and profiling separate from the
common evaluator.  In particular, profiling never writes candidate geometry.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import importlib.metadata
import json
import os
import platform
import resource
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, ClassVar

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m10_intake

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m10-06-mapanything-apache-v1.json"
PROTOCOL_SHA256 = "a4fdeac82c61898812a6cba1f007e9e0b62d1380a0c3ff5b013adba630f4421b"
UPSTREAM_COMMIT = "3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9"
HF_REVISION = "00f9c245bbcb60522d1ed7f9e9d88462c6e3f38a"
CHECKPOINT_BYTES = 4_914_062_480
CHECKPOINT_SHA256 = "fa06c0fdccefc5048e072c85935d5789b1e36b307f3859033c17f9dcb9fd5201"
DINO_SOURCE_REPOSITORY = "facebookresearch/dinov2"
AXIS = np.diag([1.0, -1.0, -1.0, 1.0])
TIERS = ("small", "medium", "large")
TIER_FRAMES = {"small": 16, "medium": 32, "large": 64}
STOP_STATUSES = {"SAFETY_LIMIT", "OOM", "ERROR"}
GPU_RESERVED_LIMIT_GIB = 10.0
GPU_TOTAL_LIMIT_MIB = 11.5 * 1024
CONFIG_SHA256 = "65701d09d99ed37a21d295f0d138978b3d584ab3bccdbcb4a2853da212b676c5"
PRECOMMIT = "bd03943318c16f0270e9bd68af43110842daf550"


class ResourceFailure(RuntimeError):
    def __init__(self, message: str, runtime: dict):
        super().__init__(message)
        self.runtime = runtime


def protocol_config(path: Path = PROTOCOL, expected_sha256: str | None = None) -> dict:
    """Load the frozen protocol and optionally enforce its caller-supplied hash."""
    digest = common.sha256_file(path)
    if path == PROTOCOL and digest != PROTOCOL_SHA256:
        raise ValueError("frozen M10-06 protocol changed unexpectedly")
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(path)
    declared = config.get("protocol_sha256")
    if declared and declared != digest:
        raise ValueError("protocol declares a different SHA-256")
    return config


def checkpoint_provenance(path: Path) -> dict:
    if not path.is_file():
        raise ValueError(f"missing checkpoint: {path}")
    if path.name != "model.safetensors":
        raise ValueError("checkpoint filename differs from frozen Apache checkpoint")
    actual = common.sha256_file(path)
    if path.stat().st_size != CHECKPOINT_BYTES or actual != CHECKPOINT_SHA256:
        raise ValueError("checkpoint size or SHA-256 differs from official provenance")
    return {
        "repository": "facebook/map-anything-apache",
        "revision": HF_REVISION,
        "filename": path.name,
        "bytes": path.stat().st_size,
        "sha256": actual,
        "license": "Apache-2.0",
    }


def verify_source_pin(
    path: Path, commit: str, repository: str = DINO_SOURCE_REPOSITORY
) -> dict:
    """Verify a clean local source tree; no floating torch.hub source is accepted."""
    path = Path(path).resolve()
    if not (path / ".git").exists():
        raise ValueError(f"pinned source is not a git checkout: {path}")
    actual = subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=path, text=True
    ).strip()
    dirty = subprocess.check_output(
        ["git", "status", "--porcelain"], cwd=path, text=True
    ).strip()
    if actual != commit or dirty:
        raise ValueError("pinned DINOv2 source commit or clean-tree check failed")
    origin = subprocess.check_output(
        ["git", "remote", "get-url", "origin"], cwd=path, text=True
    ).strip()
    if (
        origin.removesuffix(".git").removesuffix("/")
        != f"https://github.com/{repository}"
    ):
        raise ValueError("pinned source official repository identity mismatch")
    return {
        "repository": repository,
        "commit": actual,
        "path": str(path),
        "clean": True,
    }


def image_paths(
    capture: str, tier: str, datasets: Path
) -> tuple[list[int], list[str], dict]:
    if tier not in TIERS:
        raise ValueError(f"unknown frozen tier: {tier}")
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
    if len(indices) != TIER_FRAMES[tier] or indices != sorted(set(indices)):
        raise ValueError("frozen tier membership is invalid")
    paths = [datasets / capture / "rgb" / f"{i:06d}.jpg" for i in indices]
    if any(not p.is_file() for p in paths):
        raise ValueError("frozen input tier cannot be reproduced")
    return indices, [str(p) for p in paths], frozen


def rgb_only_views(
    image_paths_: list[str], torch_module: Any, load_images_fn: Any
) -> list[dict]:
    """Load official normalized views and reject every sensor/geometry input."""
    views = load_images_fn(
        image_paths_,
        resize_mode="fixed_mapping",
        resolution_set=518,
        norm_type="dinov2",
        patch_size=14,
        stride=1,
    )
    allowed = {"img", "data_norm_type", "instance", "idx", "true_shape"}
    if len(views) != len(image_paths_):
        raise ValueError("official loader skipped frozen input frames")
    for i, view in enumerate(views):
        forbidden = set(view) - allowed
        if forbidden:
            raise ValueError(f"RGB-only whitelist rejected inputs: {sorted(forbidden)}")
        if "img" not in view or "data_norm_type" not in view:
            raise ValueError("official image metadata is incomplete")
        idx = np.asarray(view.get("idx", i)).reshape(-1)
        if idx.tolist() != [i]:
            raise ValueError("official loader changed frozen input ordering")
    return views


def convert_c2w_to_m10(c2w: np.ndarray) -> np.ndarray:
    arr = np.asarray(c2w, dtype=np.float64)
    if arr.ndim != 3 or arr.shape[1:] != (4, 4) or not np.isfinite(arr).all():
        raise ValueError("camera_poses must be finite (views,4,4) camera-to-world")
    rotations = arr[:, :3, :3]
    if (
        not np.allclose(arr[:, 3, :], [0, 0, 0, 1], atol=1e-5)
        or not np.allclose(
            rotations @ rotations.transpose(0, 2, 1), np.eye(3), atol=1e-4
        )
        or not np.allclose(np.linalg.det(rotations), 1, atol=1e-4)
    ):
        raise ValueError("camera_poses must be rigid right-handed c2w matrices")
    return arr @ AXIS


def native_points(predictions: list[dict]) -> tuple[np.ndarray, np.ndarray]:
    """Apply the official combined mask and finite pts3d semantics exactly."""
    chunks, masks = [], []
    for prediction in predictions:
        pts = _numpy(prediction, "pts3d")
        mask = _numpy(prediction, "mask").astype(bool)
        if pts.ndim == 4 and pts.shape[0] == 1:
            pts = pts[0]
        if mask.ndim == 4 and mask.shape[0] == 1:
            mask = mask[0]
        mask = (
            np.squeeze(mask, axis=-1)
            if mask.ndim == 3 and mask.shape[-1] == 1
            else mask
        )
        if pts.shape[:-1] != mask.shape or pts.shape[-1] != 3:
            raise ValueError("native pts3d/mask shape mismatch")
        keep = mask & np.isfinite(pts).all(axis=-1)
        chunks.append(pts[keep].astype(np.float32))
        masks.append(keep)
    return (
        np.concatenate(chunks) if chunks else np.empty((0, 3), np.float32),
        np.concatenate([x.reshape(-1) for x in masks]) if masks else np.empty(0, bool),
    )


def _numpy(mapping: dict, key: str) -> np.ndarray:
    if key not in mapping:
        raise ValueError(f"MapAnything output missing {key}")
    value = mapping[key]
    return (
        value.detach().cpu().numpy() if hasattr(value, "detach") else np.asarray(value)
    )


def write_ply(path: Path, points: np.ndarray) -> None:
    header = (
        "ply\nformat binary_little_endian 1.0\n"
        f"element vertex {len(points)}\nproperty float x\nproperty float y\n"
        "property float z\nend_header\n"
    )
    path.write_bytes(header.encode("ascii") + np.asarray(points, dtype="<f4").tobytes())


class LocalDinoHub:
    """Reject floating torch.hub loads; permit only the frozen local source."""

    def __init__(self, torch_module: Any, source: Path, commit: str):
        self.torch = torch_module
        self.source = Path(source).resolve()
        self.commit = commit
        self.original = torch_module.hub.load

    def __enter__(self):
        original = self.original
        source = self.source

        def load(repo_or_dir, *args, **kwargs):
            requested = str(repo_or_dir)
            if requested in {"facebookresearch/dinov2", "facebookresearch/dinov2:main"}:
                kwargs["source"] = "local"
                kwargs["pretrained"] = False
                repo_or_dir = str(source)
            elif (
                kwargs.get("source") != "local" or Path(repo_or_dir).resolve() != source
            ):
                raise RuntimeError(
                    "floating/remote torch.hub load rejected by M10-06 pin"
                )
            return original(repo_or_dir, *args, **kwargs)

        self.torch.hub.load = load
        return self

    def __exit__(self, *_):
        self.torch.hub.load = self.original


def _torch_numpy(value: Any) -> np.ndarray:
    return (
        value.detach().cpu().numpy() if hasattr(value, "detach") else np.asarray(value)
    )


def _save_native_outputs(
    out: Path, predictions: list[dict], indices: list[int]
) -> tuple[int, dict]:
    """Persist every native prediction array and the evaluator point artifact."""
    out.mkdir(parents=True, exist_ok=True)
    all_points = []
    for view_index, prediction in enumerate(predictions):
        if np.asarray(_numpy(prediction, "camera_poses")).shape != (1, 4, 4):
            raise ValueError("unexpected native camera_poses schema")
        scale = _numpy(prediction, "metric_scaling_factor")
        if scale.size != 1 or not np.isfinite(scale).all() or not (scale > 0).all():
            raise ValueError("invalid native positive metric scaling factor")
        view_dir = out / f"view-{indices[view_index]:06d}"
        view_dir.mkdir()
        for name, value in sorted(prediction.items()):
            if hasattr(value, "detach") or isinstance(value, np.ndarray):
                np.save(view_dir / f"{name}.npy", _torch_numpy(value))
        points, _ = native_points([prediction])
        all_points.append(points)
    points = np.concatenate(all_points) if all_points else np.empty((0, 3), np.float32)
    write_ply(out / "dense.ply", points)
    c2w = []
    for prediction in predictions:
        if "camera_poses" not in prediction:
            raise ValueError("MapAnything output missing camera_poses")
        c2w.append(_torch_numpy(prediction["camera_poses"])[0])
    poses = convert_c2w_to_m10(np.stack(c2w))
    (out / "poses.jsonl").write_text(
        "".join(
            json.dumps(
                {"frame_index": i, "camera_to_world": pose.tolist()}, sort_keys=True
            )
            + "\n"
            for i, pose in zip(indices, poses, strict=True)
        ),
        encoding="utf-8",
    )
    hashes = {
        str(p.relative_to(out)): common.sha256_file(p)
        for p in sorted(out.rglob("*"))
        if p.is_file()
    }
    return len(points), hashes


def frozen_hashes(config: dict) -> dict[str, str]:
    values = config.get("frozen_hashes", {})
    if not isinstance(values, dict) or not values:
        raise ValueError("protocol lacks frozen_hashes")
    for name, digest in values.items():
        path = ROOT / name
        if not path.is_file() or common.sha256_file(path) != digest:
            raise ValueError(f"frozen contract hash mismatch: {name}")
    return values


def candidate_manifest(
    args: argparse.Namespace,
    frozen: dict,
    indices: list[int],
    runtime: dict,
    artifacts: dict,
) -> dict:
    capture = frozen["captures"][args.capture]
    return {
        "contract_version": "m10-candidate-v1",
        "candidate_id": f"{capture['label']}-candidate/mapanything-apache/{args.tier}/{args.role}",
        "method": {
            "name": "mapanything-apache",
            "version": "1.1.4",
            "commit": UPSTREAM_COMMIT,
        },
        "model": {
            "checkpoint": "model.safetensors",
            "hf_revision": HF_REVISION,
            "checkpoint_sha256": CHECKPOINT_SHA256,
            "revision_sha256": CHECKPOINT_SHA256,
            "license": "Apache-2.0",
        },
        "capture": {
            "key": args.capture,
            "label": capture["label"],
            "session_uuid": capture["session_uuid"],
            "package_digest_sha256": capture["package_digest_sha256"],
        },
        "input": {"tier": args.tier, "frame_indices": indices},
        "command": " ".join(sys.argv),
        "seed": 0,
        "status": "COMPLETED",
        "scale_class": "METRIC_NATIVE",
        "coordinate_frame": "CANDIDATE_LOCAL",
        "environment": {
            "python": platform.python_version(),
            "torch": runtime.get("torch"),
        },
        "runtime": {
            "wall_clock_s": runtime["wall_clock_s"],
            "gpu_time_s": {"unavailable": "GPU-only time not independently measured"},
            "peak_vram_mb": runtime["peak_reserved_gib"] * 1024,
            "peak_cpu_ram_mb": runtime.get(
                "peak_cpu_rss_mb", {"unavailable": "not sampled"}
            ),
        },
        "artifacts": artifacts,
        "registered_frame_indices": indices,
        "notes": "RGB-only native MapAnything metric output; no external scale fitting.",
    }


def run_inference(args: argparse.Namespace, *, profile: bool = False) -> dict:
    """Run one exact protocol invocation.  Kept injectable for CPU unit tests."""
    import torch
    from mapanything.models import MapAnything
    from mapanything.utils.image import load_images

    supplied = getattr(args, "protocol_sha256", None)
    if not supplied:
        raise ValueError("--protocol-sha256 is mandatory")
    config = protocol_config(PROTOCOL, supplied)
    frozen_hashes(config)
    for name in (config["environment"]["manifest"], config["environment"]["lock"]):
        frozen_bytes = subprocess.check_output(
            ["git", "show", f"{PRECOMMIT}:{name}"], cwd=ROOT
        )
        if common.sha256_file(ROOT / name) != common.sha256_bytes(frozen_bytes):
            raise ValueError("frozen environment provenance changed")
    manifest = common.load_json(ROOT / config["environment"]["manifest"])
    if (
        platform.python_version() != manifest["python"]
        or Path(sys.prefix).resolve() != Path(manifest["environment"]).expanduser().resolve()
    ):
        raise ValueError(
            "execution environment differs from frozen isolated environment"
        )
    for package, metadata in manifest["packages"].items():
        if importlib.metadata.version(package) != metadata["version"]:
            raise ValueError(f"frozen dependency version changed: {package}")
    verify_source_pin(
        Path(config["upstream"]["path"]).expanduser(),
        UPSTREAM_COMMIT,
        "facebookresearch/map-anything",
    )
    import inspect

    module_root = subprocess.check_output(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=Path(inspect.getfile(MapAnything)).parent,
        text=True,
    ).strip()
    if Path(module_root).resolve() != Path(config["upstream"]["path"]).expanduser().resolve():
        raise ValueError("imported MapAnything does not match frozen source path")
    if common.sha256_file(args.checkpoint.parent / "config.json") != CONFIG_SHA256:
        raise ValueError("official model config hash mismatch")
    source = Path(config.get("dino_path", config.get("dino", {}).get("path", "")))
    dino_commit = config.get("dino_commit", config.get("dino", {}).get("commit", ""))
    if not source or not dino_commit:
        raise ValueError("protocol lacks pinned DINOv2 source identity")
    dino = verify_source_pin(source, dino_commit)
    checkpoint = checkpoint_provenance(args.checkpoint)
    indices, paths, frozen = image_paths(args.capture, args.tier, args.datasets)
    if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
        raise RuntimeError("frozen CUDA/bf16 MapAnything execution is unavailable")
    torch.manual_seed(0)
    torch.cuda.manual_seed_all(0)
    torch.backends.cudnn.benchmark = False
    torch.backends.cuda.matmul.allow_tf32 = True
    torch.backends.cudnn.allow_tf32 = True
    if os.environ.get("PYTORCH_CUDA_ALLOC_CONF") != "expandable_segments:True":
        raise ValueError("frozen allocator configuration is absent")
    started = time.monotonic()
    started_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    views = rgb_only_views(paths, torch, load_images)
    preprocessing_s = time.monotonic() - started
    if any(tuple(v["img"].shape[-2:]) != (392, 518) for v in views):
        raise ValueError("unexpected fixed_mapping preprocessing dimensions")
    torch.cuda.reset_peak_memory_stats()
    with (
        GpuMonitor() as monitor,
        LocalDinoHub(torch, source, dino_commit),
        torch.inference_mode(),
    ):
        load_started = time.monotonic()
        model = (
            MapAnything.from_pretrained(
                str(args.checkpoint.parent), local_files_only=True, strict=True
            )
            .eval()
            .to("cuda")
        )
        imported_dino = {
            name: str(Path(module.__file__).resolve())
            for name, module in list(sys.modules.items())
            if name.startswith("dinov2") and getattr(module, "__file__", None)
        }
        if not imported_dino or any(
            not Path(p).is_relative_to(source) for p in imported_dino.values()
        ):
            raise ValueError(
                "actual DINOv2 modules differ from pinned local architecture"
            )
        dino["loaded_modules"] = imported_dino
        torch.cuda.synchronize()
        load_s = time.monotonic() - load_started
        inference_started = time.monotonic()
        predictions = model.infer(
            views,
            memory_efficient_inference=True,
            minibatch_size=1,
            use_amp=True,
            amp_dtype="bf16",
            apply_mask=True,
            mask_edges=True,
            edge_normal_threshold=5.0,
            edge_depth_threshold=0.03,
            apply_confidence_mask=False,
            ignore_calibration_inputs=True,
            ignore_depth_inputs=True,
            ignore_pose_inputs=True,
            ignore_depth_scale_inputs=True,
            ignore_pose_scale_inputs=True,
            use_multiview_confidence=False,
        )
        torch.cuda.synchronize()
        inference_s = time.monotonic() - inference_started
    monitor.require_sample()
    runtime = {
        "input_frames": len(indices),
        "input_hw": [392, 518],
        "dtype": "bf16 autocast; official heads disable autocast",
        "peak_allocated_gib": torch.cuda.max_memory_allocated() / 2**30,
        "peak_reserved_gib": torch.cuda.max_memory_reserved() / 2**30,
        "peak_total_gpu_used_mib": monitor.peak_mb,
        "wall_clock_s": time.monotonic() - started,
        "peak_cpu_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024,
        "torch": torch.__version__,
        "preprocessing_s": preprocessing_s,
        "checkpoint_model_load_s": load_s,
        "inference_s": inference_s,
        "tf32_matmul": torch.backends.cuda.matmul.allow_tf32,
        "tf32_cudnn": torch.backends.cudnn.allow_tf32,
        "native_dtypes": {
            k: str(v.dtype) for k, v in predictions[0].items() if hasattr(v, "dtype")
        },
    }
    if (
        runtime["peak_reserved_gib"] > GPU_RESERVED_LIMIT_GIB
        or runtime["peak_total_gpu_used_mib"] > GPU_TOTAL_LIMIT_MIB
    ):
        raise ResourceFailure("VRAM safety limit exceeded", runtime)
    if profile:
        del predictions, model
        torch.cuda.empty_cache()
        return {
            "status": "SUCCESS",
            "runtime": runtime,
            "checkpoint": checkpoint,
            "dino": dino,
            "protocol_sha256": PROTOCOL_SHA256,
            "adapter_sha256": common.sha256_file(Path(__file__)),
            "input_frame_indices": indices,
            "started_utc": started_utc,
        }
    if args.out is None:
        raise ValueError("--out is required for canonical inference")
    export_started = time.monotonic()
    retained, hashes = _save_native_outputs(args.out, predictions, indices)
    runtime["geometry_export_s"] = time.monotonic() - export_started
    runtime["wall_clock_s"] = time.monotonic() - started
    log = {
        "issue": 136,
        "started_utc": started_utc,
        "adapter_sha256": common.sha256_file(Path(__file__)),
        "execution_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "protocol_precommit": "bd03943318c16f0270e9bd68af43110842daf550",
        "command": sys.argv,
        "native_dtypes": {
            k: str(v.dtype) for k, v in predictions[0].items() if hasattr(v, "dtype")
        },
        "metric_scaling_factor": _numpy(
            predictions[0], "metric_scaling_factor"
        ).tolist(),
        "capture": args.capture,
        "tier": args.tier,
        "role": args.role,
        "protocol_sha256": common.sha256_file(PROTOCOL),
        "upstream_commit": UPSTREAM_COMMIT,
        "checkpoint": checkpoint,
        "dino": dino,
        "preprocessing": {
            "resolution_set": 518,
            "resize_mode": "fixed_mapping",
            "network_input_hw": [392, 518],
            "norm_type": "dinov2",
        },
        "input_frame_indices": indices,
        "runtime": runtime,
        "retained_points": retained,
        "native_output_hashes": hashes,
        "scale_class": "METRIC_NATIVE",
        "coordinate_frame": "CANDIDATE_LOCAL",
    }
    (args.out / "run_log.json").write_text(common.dump_json(log), encoding="utf-8")
    artifacts = {
        "camera_poses": {
            "path": "poses.jsonl",
            "sha256": common.sha256_file(args.out / "poses.jsonl"),
        },
        "dense_points": {
            "path": "dense.ply",
            "sha256": common.sha256_file(args.out / "dense.ply"),
        },
        "logs": {
            "path": "run_log.json",
            "sha256": common.sha256_file(args.out / "run_log.json"),
        },
        "mesh": {"unavailable": "no post-hoc mesh"},
        "sparse_points": {"unavailable": "no sparse stage"},
    }
    (args.out / "candidate.json").write_text(
        common.dump_json(candidate_manifest(args, frozen, indices, runtime, artifacts)),
        encoding="utf-8",
    )
    return {"candidate": str(args.out / "candidate.json"), "runtime": runtime}


class GpuMonitor:
    last_runtime: ClassVar[dict] = {}

    def __init__(self):
        type(self).last_runtime = {}
        self.peak_mb = 0.0
        self.samples = 0
        self.error: str | None = None
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._sample, daemon=True)

    def _sample(self):
        while not self.stop.is_set():
            try:
                out = subprocess.check_output(
                    [
                        "nvidia-smi",
                        "--query-gpu=memory.used",
                        "--format=csv,noheader,nounits",
                    ],
                    text=True,
                )
                self.peak_mb = max(self.peak_mb, float(out.strip().splitlines()[0]))
                self.samples += 1
            except (
                OSError,
                subprocess.CalledProcessError,
                ValueError,
                IndexError,
            ) as exc:
                self.error = str(exc)
                return
            self.stop.wait(0.05)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join()
        import torch

        type(self).last_runtime = {
            "peak_allocated_gib": torch.cuda.max_memory_allocated() / 2**30,
            "peak_reserved_gib": torch.cuda.max_memory_reserved() / 2**30,
            "peak_total_gpu_used_mib": self.peak_mb,
            "monitor_samples": self.samples,
            "monitor_error": self.error,
            "peak_cpu_rss_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            / 1024,
        }

    def require_sample(self):
        if self.error or not self.samples:
            raise RuntimeError(
                f"nvidia-smi monitoring failed: {self.error or 'no sample'}"
            )


def _read_ledger(path: Path) -> dict:
    if not path.exists():
        return {"version": "m10-06-profile-ledger-v1", "records": []}
    value = common.load_json(path)
    if value.get("version") != "m10-06-profile-ledger-v1":
        raise ValueError("unsupported profiling ledger")
    return value


def record_profile(
    path: Path, *, capture: str, tier: str, status: str, payload: dict
) -> dict:
    """Append one immutable profile event and refuse duplicate/unsafe retries."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with (path.parent / (path.name + ".lock")).open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        return _record_profile_locked(
            path, capture=capture, tier=tier, status=status, payload=payload
        )


def _record_profile_locked(
    path: Path, *, capture: str, tier: str, status: str, payload: dict
) -> dict:
    if tier not in TIERS or capture not in ("capture-a", "capture-b"):
        raise ValueError("invalid profiling capture/tier")
    if status not in {"RUNNING", "SUCCESS", "SAFETY_LIMIT", "OOM", "ERROR"}:
        raise ValueError("invalid profile status")
    ledger = _read_ledger(path)
    records = ledger["records"]
    if any(r["status"] in STOP_STATUSES for r in records):
        raise RuntimeError("profiling stopped; all further profiling is refused")
    prior = [r for r in records if r["capture"] == capture and r["tier"] == tier]
    if prior and not (prior[-1]["status"] == "RUNNING" and payload.get("finalize")):
        raise RuntimeError(
            "profile tier/capture already recorded; retry requires Roadmap decision"
        )
    expected = [
        (tier_name, cap) for tier_name in TIERS for cap in ("capture-a", "capture-b")
    ]
    completed = [r for r in records if r["status"] == "SUCCESS"]
    if not (prior and payload.get("finalize")):
        latest = {(r["tier"], r["capture"]): r["status"] for r in records}
        if "RUNNING" in latest.values():
            raise RuntimeError(
                "unfinished profile reservation; Roadmap decision required"
            )
        if (
            len(completed) >= len(expected)
            or (tier, capture) != expected[len(completed)]
        ):
            raise RuntimeError(
                "profiling order must be small A, small B, medium A, medium B, large A, large B"
            )
    tier_num = TIERS.index(tier)
    for record in records:
        if (
            record["status"] in STOP_STATUSES
            and TIERS.index(record["tier"]) <= tier_num
        ):
            raise RuntimeError(
                "profiling stopped; same or higher tier retry is refused"
            )
    event = {
        "capture": capture,
        "tier": tier,
        "status": status,
        "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        **payload,
    }
    records.append(event)
    event_path = (
        path.parent / f"event-{len(records):03d}-{tier}-{capture}-{status}.json"
    )
    with event_path.open("x", encoding="utf-8") as evidence:
        evidence.write(common.dump_json(event))
        evidence.flush()
        os.fsync(evidence.fileno())
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8"
    ) as handle:
        handle.write(common.dump_json(ledger))
        handle.flush()
        os.fsync(handle.fileno())
        tmp = Path(handle.name)
    os.replace(tmp, path)
    return event


def selected_tier(path: Path) -> str | None:
    records = _read_ledger(path)["records"]
    safe = {(r["tier"], r["capture"]) for r in records if r["status"] == "SUCCESS"}
    selected = None
    for tier in TIERS:
        if all((tier, cap) in safe for cap in ("capture-a", "capture-b")):
            selected = tier
        else:
            break
    return selected


def reserve_production(
    path: Path, *, capture: str, tier: str, role: str, out: Path
) -> Path:
    """Keep immutable start + terminal receipts; RUNNING records start evidence."""
    ledger = _read_ledger(path)
    if not ledger["records"] or any(r["status"] == "ERROR" for r in ledger["records"]):
        raise RuntimeError("profiling unavailable or ERROR; Roadmap decision required")
    if tier != selected_tier(path):
        raise ValueError(
            "canonical tier differs from mechanically selected joint-safe tier"
        )
    latest = {(r["tier"], r["capture"]): r["status"] for r in ledger["records"]}
    if "RUNNING" in latest.values() or (
        len(latest) < 6 and not any(s in STOP_STATUSES for s in latest.values())
    ):
        raise RuntimeError("profiling not finished")
    order = [
        ("capture-a", "primary"),
        ("capture-a", "rerun"),
        ("capture-b", "primary"),
        ("capture-b", "rerun"),
    ]
    receipts = path.parent / "production-receipts"
    receipts.mkdir(exist_ok=True)
    with (receipts / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        prior = sorted(receipts.glob("*-RUNNING.json"))
        success = set(receipts.glob("*-SUCCESS.json"))
        if any(
            p.with_name(p.name.replace("SUCCESS", "RUNNING")) not in prior
            for p in success
        ):
            raise RuntimeError("orphan canonical SUCCESS receipt")
        for i, p in enumerate(prior):
            start = common.load_json(p)
            if i >= 4:
                raise RuntimeError("canonical run count exceeded")
            expected_name = f"{i + 1:02d}-{order[i][0]}-{order[i][1]}-RUNNING.json"
            if (
                p.name != expected_name
                or (start.get("capture"), start.get("role")) != order[i]
                or start.get("tier") != tier
            ):
                raise RuntimeError("canonical start receipt identity/order mismatch")
            terminal = p.with_name(p.name.replace("RUNNING", "SUCCESS"))
            if not terminal.exists():
                raise RuntimeError(
                    "prior canonical execution failed or unfinished; terminal receipt missing"
                )
            if terminal.exists():
                end = common.load_json(terminal)
                if (
                    any(
                        start.get(k) != end.get(k)
                        for k in ("capture", "tier", "role", "out", "protocol_sha256")
                    )
                    or end.get("status") != "SUCCESS"
                ):
                    raise RuntimeError("canonical start/terminal receipt mismatch")
        if len(prior) >= 4 or (capture, role) != order[len(prior)]:
            raise RuntimeError("canonical primary/rerun order or run count violated")
        if (
            prior
            and not prior[-1]
            .with_name(prior[-1].name.replace("RUNNING", "SUCCESS"))
            .exists()
        ):
            raise RuntimeError("prior canonical execution failed or unfinished")
        if out.exists():
            raise ValueError("canonical output already exists; preserve evidence")
        out.mkdir(parents=True)
        receipt = receipts / f"{len(prior) + 1:02d}-{capture}-{role}-RUNNING.json"
        with receipt.open("x") as evidence:
            evidence.write(
                common.dump_json(
                    {
                        "capture": capture,
                        "tier": tier,
                        "role": role,
                        "out": str(out),
                        "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                        "protocol_sha256": PROTOCOL_SHA256,
                    }
                )
            )
            evidence.flush()
            os.fsync(evidence.fileno())
        return receipt


def fail_status(error: BaseException, runtime: dict | None = None) -> str:
    text = str(error).lower()
    if "out of memory" in text or "cuda oom" in text:
        return "OOM"
    if runtime and (
        runtime.get("peak_reserved_gib", 0) > GPU_RESERVED_LIMIT_GIB
        or runtime.get("peak_total_gpu_used_mib", 0) > GPU_TOTAL_LIMIT_MIB
    ):
        return "SAFETY_LIMIT"
    return "ERROR"


def compare_native(primary: Path, rerun: Path) -> dict:
    """Check stored native evidence against only the frozen numerical bounds."""
    from scripts.m10_evaluate import read_ply, read_poses

    try:
        names = [
            {str(p.relative_to(root)) for p in root.rglob("*.npy")}
            for root in (primary, rerun)
        ]
        if not names[0] or names[0] != names[1]:
            raise ValueError("missing or unequal native artifact membership")
        files = sorted(names[0] | {"poses.jsonl", "dense.ply"})
        hashes = {
            n: {
                k: common.sha256_file(root / n)
                for k, root in (("primary", primary), ("rerun", rerun))
            }
            for n in files
        }
        arrays = {n: (np.load(primary / n), np.load(rerun / n)) for n in names[0]}
        if any(a.size == 0 or a.shape != b.shape for a, b in arrays.values()):
            raise ValueError("empty or unequal native array shapes")
        poses = [read_poses(root / "poses.jsonl") for root in (primary, rerun)]
        if not poses[0] or poses[0].keys() != poses[1].keys():
            raise ValueError("missing/unequal pose membership")
        for values in poses:
            convert_c2w_to_m10(np.stack(list(values.values())))
        clouds = [read_ply(root / "dense.ply")["vertices"] for root in (primary, rerun)]
        if any(len(p) == 0 or not np.isfinite(p).all() for p in clouds):
            raise ValueError("empty/nonfinite candidate points")
        identical = all(h["primary"] == h["rerun"] for h in hashes.values())
        if identical:
            return {
                "byte_identical": True,
                "equivalent": True,
                "hashes": hashes,
                "gate_decisions": "must be checked separately",
            }
        relative = []
        for name, (a, b) in arrays.items():
            if name.endswith("/depth_z.npy"):
                valid = np.isfinite(a) & np.isfinite(b) & (a > 0) & (b > 0)
                if not valid.any():
                    raise ValueError("no paired valid positive depth")
                relative.append(np.abs(a[valid] - b[valid]) / a[valid])
        if not relative:
            raise ValueError("missing native positive depth")
        pa, pb = [np.stack([p[i] for i in sorted(p)]) for p in poses]
        rel = pa[:, :3, :3].transpose(0, 2, 1) @ pb[:, :3, :3]
        stats = {
            "depth_relative_p99": float(np.percentile(np.concatenate(relative), 99)),
            "camera_centres_max_m": float(
                np.linalg.norm(pa[:, :3, 3] - pb[:, :3, 3], axis=1).max()
            ),
            "rotation_geodesic_deg_max": float(
                np.degrees(
                    np.arccos(np.clip((np.trace(rel, axis1=1, axis2=2) - 1) / 2, -1, 1))
                ).max()
            ),
            "geometry_bounds_difference_m": float(
                np.max(
                    np.abs(
                        np.stack([clouds[0].min(0), clouds[0].max(0)])
                        - np.stack([clouds[1].min(0), clouds[1].max(0)])
                    )
                )
            ),
            "point_count": len(clouds[0]),
            "point_count_rerun": len(clouds[1]),
        }
        equivalent = (
            stats["depth_relative_p99"] <= 1e-3
            and stats["camera_centres_max_m"] <= 1e-3
            and stats["rotation_geodesic_deg_max"] <= 0.1
            and stats["geometry_bounds_difference_m"] <= 1e-3
            and len(clouds[0]) == len(clouds[1])
        )
        return {
            "byte_identical": False,
            "equivalent": equivalent,
            "hashes": hashes,
            "numeric": stats,
            "gate_decisions": "must be checked separately",
        }
    except (OSError, ValueError, KeyError, IndexError, common.ContractError) as error:
        return {"byte_identical": False, "equivalent": False, "reason": str(error)}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", choices=("capture-a", "capture-b"), required=True)
    parser.add_argument("--tier", choices=TIERS, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    parser.add_argument("--out", type=Path)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--profile-ledger", type=Path)
    parser.add_argument("--role", choices=("primary", "rerun"), default="primary")
    parser.add_argument("--protocol-sha256", required=True)
    args = parser.parse_args()
    receipt = None
    try:
        protocol_config(expected_sha256=args.protocol_sha256)
        checkpoint_provenance(args.checkpoint)
        image_paths(args.capture, args.tier, args.datasets)
        if args.profile:
            if args.out is not None:
                raise ValueError("profiling is quality-blind; --out is forbidden")
            if args.profile_ledger is None:
                raise ValueError(
                    "--profile-ledger is required for quality-blind profiling"
                )
            ledger = _read_ledger(args.profile_ledger)
            if any(
                r["capture"] == args.capture and r["tier"] == args.tier
                for r in ledger["records"]
            ):
                raise RuntimeError(
                    "profile attempt already reserved; retry requires Roadmap decision"
                )
            record_profile(
                args.profile_ledger,
                capture=args.capture,
                tier=args.tier,
                status="RUNNING",
                payload={
                    "protocol_sha256": common.sha256_file(PROTOCOL),
                    "adapter_sha256": common.sha256_file(Path(__file__)),
                    "upstream_commit": UPSTREAM_COMMIT,
                    "dino_commit": "7764ea0f912e53c92e82eb78a2a1631e92725fc8",
                    "checkpoint_sha256": CHECKPOINT_SHA256,
                    "command": sys.argv,
                },
            )
            attempt_started = time.monotonic()
            try:
                result = run_inference(args, profile=True)
                terminal = record_profile(
                    args.profile_ledger,
                    capture=args.capture,
                    tier=args.tier,
                    status="SAFETY_LIMIT"
                    if (
                        result["runtime"]["peak_reserved_gib"] > GPU_RESERVED_LIMIT_GIB
                        or result["runtime"]["peak_total_gpu_used_mib"]
                        > GPU_TOTAL_LIMIT_MIB
                    )
                    else "SUCCESS",
                    payload={"finalize": True, **result},
                )
            except Exception as error:
                runtime = getattr(error, "runtime", GpuMonitor.last_runtime)
                runtime.setdefault("wall_clock_s", time.monotonic() - attempt_started)
                runtime.setdefault(
                    "dtype",
                    "bf16 autocast; native dtype unavailable on failed execution",
                )
                status = fail_status(error, runtime)
                terminal = record_profile(
                    args.profile_ledger,
                    capture=args.capture,
                    tier=args.tier,
                    status=status,
                    payload={
                        "finalize": True,
                        "error_type": type(error).__name__,
                        "error": str(error),
                        "runtime": runtime,
                        "input_frames": TIER_FRAMES[args.tier],
                        "input_hw": [392, 518],
                        "protocol_sha256": PROTOCOL_SHA256,
                        "adapter_sha256": common.sha256_file(Path(__file__)),
                        "checkpoint_sha256": CHECKPOINT_SHA256,
                        "upstream_commit": UPSTREAM_COMMIT,
                    },
                )
                raise
            print(common.dump_json(terminal), end="")
            return 0
        if args.out is None:
            raise ValueError("--out is required for canonical inference")
        if args.profile_ledger is None:
            raise ValueError("canonical inference requires saved --profile-ledger")
        receipt = reserve_production(
            args.profile_ledger,
            capture=args.capture,
            tier=args.tier,
            role=args.role,
            out=args.out,
        )
        result = run_inference(args)
        with receipt.with_name(receipt.name.replace("RUNNING", "SUCCESS")).open(
            "x"
        ) as evidence:
            evidence.write(
                common.dump_json(
                    {**common.load_json(receipt), "status": "SUCCESS", **result}
                )
            )
        print(common.dump_json(result), end="")
        return 0
    except Exception as error:  # noqa: BLE001
        if receipt is not None:
            failure = {
                "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "error_type": type(error).__name__,
                "error": str(error),
                "runtime": getattr(error, "runtime", GpuMonitor.last_runtime),
                "capture": args.capture,
                "tier": args.tier,
                "role": args.role,
                "protocol_sha256": PROTOCOL_SHA256,
            }
            with (args.out / "failure.json").open("x") as evidence:
                evidence.write(common.dump_json(failure))
        print(f"m10_mapanything: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
