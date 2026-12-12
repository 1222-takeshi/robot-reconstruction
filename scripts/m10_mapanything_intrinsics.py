#!/usr/bin/env python3
"""Frozen M10-09 ARKit-pose + ARKit-intrinsics MapAnything Apache adapter.

Paired ablation of M10-08: identical model, environment, RGB preprocessing,
ARKit pose inputs, inference and candidate construction, plus frozen ARKit
intrinsics transformed by the pinned official camera-aware preprocessing.  No
depth, LiDAR, external rays or scale fitting.  The M10-06 and M10-08 adapters
are imported read-only and never modified.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import inspect
import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import m10_common as common
from scripts import m10_mapanything as m06
from scripts import m10_mapanything_pose as m08

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m10-09-mapanything-arkit-intrinsics-v1.json"
PROTOCOL_SHA256 = "3212fac7b782b87bd47a1796559f448474fa40653f6aad8d6f30327ee8342148"
TIER = m08.TIER
FRAMES = m08.FRAMES
CAPTURES = m08.CAPTURES
ORIGINAL_WH = (1920, 1440)
TARGET_WH = (518, 392)
FOCAL_RANGE = (800.0, 3000.0)
PRINCIPAL_FRACTION = (0.4, 0.6)
OFFICIAL_K_ATOL = 1e-9

# M10-08 keywords with calibration consumption enabled; nothing else changes.
INFER_KWARGS = {**m08.INFER_KWARGS, "ignore_calibration_inputs": False}
CALIBRATION_KEYS = frozenset({"intrinsics"})
EXIF_ORIENTATION = 0x0112


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M10-09 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    m06.frozen_hashes(config)
    return config


def validate_arkit_k(k: Any) -> np.ndarray:
    """Fail closed unless K is a finite landscape 1920x1440 pinhole matrix."""
    arr = np.asarray(k, dtype=np.float64)
    if arr.shape != (3, 3) or not np.isfinite(arr).all():
        raise ValueError("intrinsics must be a finite 3x3 matrix")
    if arr[0, 1] != 0 or arr[1, 0] != 0 or not np.array_equal(arr[2], [0, 0, 1]):
        raise ValueError("intrinsics must be a zero-skew pinhole matrix")
    fx, fy, cx, cy = arr[0, 0], arr[1, 1], arr[0, 2], arr[1, 2]
    if not (FOCAL_RANGE[0] <= fx <= FOCAL_RANGE[1]) or abs(fx - fy) > 1e-6 * fx:
        raise ValueError("invalid ARKit focal length")
    width, height = ORIGINAL_WH
    lo, hi = PRINCIPAL_FRACTION
    if not (lo * width <= cx <= hi * width and lo * height <= cy <= hi * height):
        raise ValueError("principal point outside defensible bounds")
    return arr


def load_arkit_intrinsics(
    datasets: Path, capture: str, indices: list[int], config: dict
) -> tuple[np.ndarray, list[dict]]:
    """Per-frame K from the same frozen record that supplies the ARKit pose."""
    m08.load_arkit_poses(datasets, capture, indices, config)  # hash/order/A-B checks
    raw = (datasets / capture / "poses" / "poses.jsonl").read_bytes()
    if common.sha256_bytes(raw) != config["pose_input"]["poses_sha256"][capture]:
        raise ValueError("canonical ARKit records differ from frozen capture poses")
    records: dict[int, dict] = {}
    for line in raw.decode("utf-8").splitlines():
        record = json.loads(line)
        records[int(record["frame_index"])] = record
    ks, provenance = [], []
    for index in indices:
        record = records[index]
        if "camera_intrinsics" not in record:
            raise ValueError(f"frame {index} lacks ARKit intrinsics")
        ks.append(validate_arkit_k(record["camera_intrinsics"]))
        provenance.append(
            {
                "frame_index": index,
                "sample_index": record.get("sample_index"),
                "ar_timestamp": record.get("ar_timestamp"),
                "record_sha256": common.sha256_bytes(
                    json.dumps(record, sort_keys=True).encode("utf-8")
                ),
            }
        )
    return np.stack(ks), provenance


def arkit_k_to_opencv(k: np.ndarray) -> np.ndarray:
    """M9 pixel centres (col+0.5,row+0.5) -> OpenCV integer pixel centres."""
    out = validate_arkit_k(k).copy()
    out[0, 2] -= 0.5
    out[1, 2] -= 0.5
    return out


def official_k_transform(
    k_opencv: np.ndarray,
    original_wh: tuple[int, int] = ORIGINAL_WH,
    target_wh: tuple[int, int] = TARGET_WH,
) -> tuple[np.ndarray, dict]:
    """Exact numpy reproduction of pinned cropping.crop_resize_if_necessary K math."""
    size = np.array(original_wh)
    target = np.array(target_wh)
    scale = max(target / size) + 1e-8
    resized = np.floor(size * scale).astype(int)
    k = np.asarray(k_opencv, dtype=np.float64).copy()
    # camera_matrix_of_crop(K, size, resized, scaling=scale): COLMAP centres.
    margins = size * scale - resized
    k[0, 2] += 0.5
    k[1, 2] += 0.5
    k[:2, :] *= scale
    k[:2, 2] -= 0.5 * margins
    k[0, 2] -= 0.5
    k[1, 2] -= 0.5
    # Crop bbox: camera_matrix_of_crop(scaling=1) + bbox_from_intrinsics_in_out.
    crop_offset = 0.5 * (resized - target)
    left, top = (int(v) for v in np.int32(np.round(crop_offset)))
    k[0, 2] -= left
    k[1, 2] -= top
    meta = {
        "original_wh": [int(v) for v in size],
        "scale_final": float(scale),
        "resized_wh": [int(v) for v in resized],
        "rescale_margin": [float(v) for v in margins],
        "crop_left_top": [left, top],
        "processed_wh": [int(v) for v in target],
    }
    return k, meta


def implied_pixel_map(
    uv: np.ndarray,
    original_wh: tuple[int, int] = ORIGINAL_WH,
    target_wh: tuple[int, int] = TARGET_WH,
) -> np.ndarray:
    """OpenCV pixel coordinates mapped by the official K transform semantics."""
    _, meta = official_k_transform(np.eye(3), original_wh, target_wh)
    uv = np.asarray(uv, dtype=np.float64)
    colmap = uv + 0.5
    scaled = colmap * meta["scale_final"] - 0.5 * np.array(meta["rescale_margin"])
    return scaled - 0.5 - np.array(meta["crop_left_top"])


def unproject(k: np.ndarray, uv: np.ndarray) -> np.ndarray:
    uv = np.asarray(uv, dtype=np.float64)
    rays = np.stack(
        [
            (uv[:, 0] - k[0, 2]) / k[0, 0],
            (uv[:, 1] - k[1, 2]) / k[1, 1],
            np.ones(len(uv)),
        ],
        axis=1,
    )
    return rays / np.linalg.norm(rays, axis=1, keepdims=True)


def calibrated_views(
    pose_views: list[dict], processed_k: np.ndarray, torch_module: Any
) -> list[dict]:
    """Add only `intrinsics` to the exact M10-08 pose-conditioned views."""
    if len(pose_views) != len(processed_k) or len(processed_k) != FRAMES:
        raise ValueError("intrinsics count differs from frozen 32-view input")
    allowed = m08.RGB_KEYS | m08.POSE_KEYS
    views = []
    for view, k in zip(pose_views, processed_k, strict=True):
        if not set(view) <= allowed or not m08.POSE_KEYS <= set(view):
            raise ValueError("view differs from the M10-08 pose-conditioned input")
        conditioned = dict(view)
        conditioned["intrinsics"] = torch_module.from_numpy(
            np.asarray(k, dtype=np.float32)[None]
        )
        if not set(conditioned) <= allowed | CALIBRATION_KEYS:
            raise ValueError("calibration whitelist rejected inputs")
        views.append(conditioned)
    return views


def official_preprocess(
    paths: list[str], k_opencv: np.ndarray, rgb_views: list[dict]
) -> tuple[np.ndarray, list[dict], str]:
    """Run the pinned official camera-aware preprocessing and prove RGB identity."""
    import PIL.Image
    import torch
    import torchvision.transforms as tvf
    from mapanything.utils.cropping import crop_resize_if_necessary
    from PIL.ImageOps import exif_transpose
    from uniception.models.encoders.image_normalizations import (
        IMAGE_NORMALIZATION_DICT,
    )

    norm = IMAGE_NORMALIZATION_DICT["dinov2"]
    to_tensor = tvf.Compose(
        [tvf.ToTensor(), tvf.Normalize(mean=norm.mean, std=norm.std)]
    )
    processed, meta, digests = [], [], []
    for path, k, view in zip(paths, k_opencv, rgb_views, strict=True):
        raw = PIL.Image.open(path)
        if raw.getexif().get(EXIF_ORIENTATION) is not None:
            raise ValueError(f"unexpected EXIF orientation: {path}")
        image = exif_transpose(raw).convert("RGB")
        if image.size != ORIGINAL_WH:
            raise ValueError(f"unexpected original RGB dimensions: {path}")
        plain = crop_resize_if_necessary(image, resolution=TARGET_WH)[0]
        calibrated, k_official = crop_resize_if_necessary(
            image, resolution=TARGET_WH, intrinsics=k
        )
        plain_px, calibrated_px = np.asarray(plain), np.asarray(calibrated)
        if not np.array_equal(plain_px, calibrated_px):
            raise ValueError("camera-aware preprocessing changed RGB pixels")
        if not torch.equal(to_tensor(calibrated)[None], view["img"]):
            raise ValueError("processed RGB tensor differs from the M10-08 path")
        k_numpy, transform = official_k_transform(k)
        if not np.allclose(k_numpy, k_official, rtol=0, atol=OFFICIAL_K_ATOL):
            raise ValueError("numpy K reproduction differs from official output")
        processed.append(np.asarray(k_official, dtype=np.float64))
        meta.append(transform)
        digests.append(common.sha256_bytes(calibrated_px.tobytes()))
    return (
        np.stack(processed),
        meta,
        common.sha256_bytes("".join(digests).encode("ascii")),
    )


def save_outputs(
    out: Path,
    predictions: list[dict],
    indices: list[int],
    arkit_c2w: np.ndarray,
    opencv_c2w: np.ndarray,
    arkit_k: np.ndarray,
    opencv_k: np.ndarray,
    processed_k: np.ndarray,
) -> tuple[int, dict]:
    retained, _ = m08.save_outputs(out, predictions, indices, arkit_c2w, opencv_c2w)
    for i, index in enumerate(indices):
        view_dir = out / f"view-{index:06d}"
        np.save(view_dir / "input_arkit_intrinsics.npy", arkit_k[i])
        np.save(view_dir / "input_opencv_intrinsics.npy", opencv_k[i])
        np.save(view_dir / "input_processed_intrinsics.npy", processed_k[i])
    hashes = {
        str(p.relative_to(out)): common.sha256_file(p)
        for p in sorted(out.rglob("*"))
        if p.is_file()
    }
    return retained, hashes


def candidate_manifest(
    args: argparse.Namespace,
    frozen: dict,
    indices: list[int],
    runtime: dict,
    artifacts: dict,
) -> dict:
    manifest = m08.candidate_manifest(args, frozen, indices, runtime, artifacts)
    label = frozen["captures"][args.capture]["label"]
    manifest["candidate_id"] = (
        f"{label}-candidate/mapanything-apache-arkit-pose-intrinsics/{TIER}/{args.role}"
    )
    manifest["method"]["name"] = "mapanything-apache-arkit-pose-intrinsics"
    manifest["notes"] = (
        "MapAnything Apache conditioned on frozen ARKit metric camera poses and "
        "ARKit intrinsics only; no depth/LiDAR; no external scale fitting."
    )
    return manifest


def prepare_inputs(args: argparse.Namespace, config: dict, torch_module: Any):
    from mapanything.utils.image import load_images

    indices, paths, frozen = m06.image_paths(args.capture, TIER, args.datasets)
    arkit_c2w = m08.load_arkit_poses(args.datasets, args.capture, indices, config)
    opencv_c2w = m08.arkit_to_mapanything(arkit_c2w)
    arkit_k, k_provenance = load_arkit_intrinsics(
        args.datasets, args.capture, indices, config
    )
    opencv_k = np.stack([arkit_k_to_opencv(k) for k in arkit_k])
    rgb_views = m06.rgb_only_views(paths, torch_module, load_images)
    processed_k, k_meta, rgb_digest = official_preprocess(paths, opencv_k, rgb_views)
    pose_views = m08.pose_conditioned_views(rgb_views, opencv_c2w, torch_module)
    views = calibrated_views(pose_views, processed_k, torch_module)
    inputs = {
        "indices": indices,
        "frozen": frozen,
        "arkit_c2w": arkit_c2w,
        "opencv_c2w": opencv_c2w,
        "arkit_k": arkit_k,
        "opencv_k": opencv_k,
        "processed_k": processed_k,
        "calibration_provenance": [
            {**prov, "original_k": k.tolist(), "processed_k": pk.tolist(), **meta}
            for prov, k, pk, meta in zip(
                k_provenance, arkit_k, processed_k, k_meta, strict=True
            )
        ],
        "processed_rgb_sha256": rgb_digest,
    }
    return views, inputs


def run_inference(args: argparse.Namespace, *, smoke: bool = False) -> dict:
    import torch
    from mapanything.models import MapAnything

    config = protocol_config(args.protocol_sha256)
    m08.verify_environment(config)
    m06.verify_source_pin(
        Path(config["upstream"]["path"]).expanduser(),
        config["upstream"]["commit"],
        config["upstream"]["repository"],
    )
    module_root = subprocess.check_output(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=Path(inspect.getfile(MapAnything)).parent,
        text=True,
    ).strip()
    if Path(module_root).resolve() != Path(config["upstream"]["path"]).expanduser().resolve():
        raise ValueError("imported MapAnything does not match frozen source path")
    if (
        common.sha256_file(args.checkpoint.parent / "config.json")
        != config["checkpoint"]["config_sha256"]
    ):
        raise ValueError("official model config hash mismatch")
    source = Path(config["dino"]["path"]).expanduser()
    dino = m06.verify_source_pin(source, config["dino"]["commit"])
    checkpoint = m06.checkpoint_provenance(args.checkpoint)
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
    views, inputs = prepare_inputs(args, config, torch)
    preprocessing_s = time.monotonic() - started
    if any(tuple(v["img"].shape[-2:]) != (392, 518) for v in views):
        raise ValueError("unexpected fixed_mapping preprocessing dimensions")
    torch.cuda.reset_peak_memory_stats()
    with (
        m06.GpuMonitor() as monitor,
        m06.LocalDinoHub(torch, source, config["dino"]["commit"]),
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
            not Path(p).is_relative_to(source.resolve()) for p in imported_dino.values()
        ):
            raise ValueError("actual DINOv2 modules differ from pinned architecture")
        dino["loaded_modules"] = imported_dino
        torch.cuda.synchronize()
        load_s = time.monotonic() - load_started
        inference_started = time.monotonic()
        predictions = model.infer(views, **INFER_KWARGS)
        torch.cuda.synchronize()
        inference_s = time.monotonic() - inference_started
    monitor.require_sample()
    runtime = {
        "input_frames": len(inputs["indices"]),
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
        runtime["peak_reserved_gib"] > m06.GPU_RESERVED_LIMIT_GIB
        or runtime["peak_total_gpu_used_mib"] > m06.GPU_TOTAL_LIMIT_MIB
    ):
        raise m06.ResourceFailure("VRAM safety limit exceeded", runtime)
    common_fields = {
        "protocol_sha256": PROTOCOL_SHA256,
        "adapter_sha256": common.sha256_file(Path(__file__)),
        "checkpoint": checkpoint,
        "dino": dino,
        "infer_kwargs": INFER_KWARGS,
        "input_frame_indices": inputs["indices"],
        "processed_rgb_sha256": inputs["processed_rgb_sha256"],
        "started_utc": started_utc,
    }
    if smoke:
        del predictions, model
        torch.cuda.empty_cache()
        return {"status": "SUCCESS", "runtime": runtime, **common_fields}
    export_started = time.monotonic()
    retained, hashes = save_outputs(
        args.out,
        predictions,
        inputs["indices"],
        inputs["arkit_c2w"],
        inputs["opencv_c2w"],
        inputs["arkit_k"],
        inputs["opencv_k"],
        inputs["processed_k"],
    )
    runtime["geometry_export_s"] = time.monotonic() - export_started
    runtime["wall_clock_s"] = time.monotonic() - started
    log = {
        "issue": 142,
        **common_fields,
        "execution_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip(),
        "command": sys.argv,
        "capture": args.capture,
        "tier": TIER,
        "role": args.role,
        "metric_scaling_factor": [
            float(m06._numpy(p, "metric_scaling_factor").reshape(-1)[0])
            for p in predictions
        ],
        "input_pose_sha256": {
            "arkit": common.sha256_bytes(inputs["arkit_c2w"].tobytes()),
            "opencv": common.sha256_bytes(inputs["opencv_c2w"].tobytes()),
        },
        "input_intrinsics_sha256": {
            "arkit": common.sha256_bytes(inputs["arkit_k"].tobytes()),
            "processed": common.sha256_bytes(inputs["processed_k"].tobytes()),
        },
        "calibration_provenance": inputs["calibration_provenance"],
        "runtime": runtime,
        "retained_points": retained,
        "native_output_hashes": hashes,
        "scale_class": "METRIC_PRIOR_ASSISTED",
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
        common.dump_json(
            candidate_manifest(
                args, inputs["frozen"], inputs["indices"], runtime, artifacts
            )
        ),
        encoding="utf-8",
    )
    return {"candidate": str(args.out / "candidate.json"), "runtime": runtime}


def preflight(datasets: Path, m08_canonical: Path) -> dict:
    """Quality-blind CPU check: RGB, pose and K invariants before any inference."""
    import torch
    from mapanything.utils.image import load_images

    config = protocol_config()
    report = {}
    for capture in CAPTURES:
        args = argparse.Namespace(capture=capture, datasets=datasets)
        _, inputs = prepare_inputs(args, config, torch)
        label = common.load_json(common.FROZEN_PATH)["captures"][capture]["label"]
        m08_dir = m08_canonical / f"{label}-primary"
        same_pose = all(
            np.array_equal(
                np.load(m08_dir / f"view-{i:06d}" / "input_opencv_camera_to_world.npy"),
                pose,
            )
            for i, pose in zip(inputs["indices"], inputs["opencv_c2w"], strict=True)
        )
        if not same_pose:
            raise ValueError("pose inputs differ from M10-08")
        _, paths, _ = m06.image_paths(capture, TIER, datasets)
        m08_views = m06.rgb_only_views(paths, torch, load_images)
        rgb_digest = common.sha256_bytes(
            b"".join(v["img"].numpy().tobytes() for v in m08_views)
        )
        report[capture] = {
            "frames": inputs["indices"],
            "processed_rgb_pixels_identical_with_and_without_intrinsics": True,
            "processed_rgb_tensors_identical_to_m10_08_path": True,
            "processed_rgb_uint8_sha256": inputs["processed_rgb_sha256"],
            "m10_08_path_normalized_tensor_sha256": rgb_digest,
            "pose_inputs_identical_to_m10_08_saved_inputs": same_pose,
            "official_numpy_k_equivalence_atol": OFFICIAL_K_ATOL,
            "calibration_provenance": inputs["calibration_provenance"],
        }
    return report


ORDER = m08.ORDER


def _write_exclusive(path: Path, value: dict) -> None:
    m08._write_exclusive(path, value)


def reserve_smoke(state: Path) -> Path:
    smoke = state / "smoke"
    smoke.mkdir(parents=True, exist_ok=True)
    with (smoke / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        if any(smoke.glob("*.json")):
            raise RuntimeError("resource smoke already attempted; no retry")
        receipt = smoke / "capture-a-medium-RUNNING.json"
        _write_exclusive(
            receipt,
            {
                "capture": "capture-a",
                "tier": TIER,
                "protocol_sha256": PROTOCOL_SHA256,
                "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            },
        )
        return receipt


def reserve_canonical(state: Path, *, capture: str, role: str, out: Path) -> Path:
    if m08.smoke_status(state) != "SUCCESS":
        raise RuntimeError("canonical inference requires the successful resource smoke")
    receipts = state / "canonical-receipts"
    receipts.mkdir(parents=True, exist_ok=True)
    with (receipts / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        starts = sorted(receipts.glob("*-RUNNING.json"))
        if len(starts) > len(ORDER):
            raise RuntimeError("canonical run count exceeded")
        for i, start_path in enumerate(starts):
            expected = f"{i + 1:02d}-{ORDER[i][0]}-{ORDER[i][1]}-RUNNING.json"
            if start_path.name != expected:
                raise RuntimeError("canonical start receipt identity/order mismatch")
            terminal = start_path.with_name(expected.replace("RUNNING", "SUCCESS"))
            if not terminal.exists():
                raise RuntimeError("prior canonical execution failed or unfinished")
            start, end = common.load_json(start_path), common.load_json(terminal)
            if end.get("status") != "SUCCESS" or any(
                start.get(k) != end.get(k)
                for k in ("capture", "role", "out", "protocol_sha256")
            ):
                raise RuntimeError("canonical start/terminal receipt mismatch")
        if len(starts) >= len(ORDER) or (capture, role) != ORDER[len(starts)]:
            raise RuntimeError("canonical primary/rerun order or run count violated")
        if out.exists():
            raise ValueError("canonical output already exists; preserve evidence")
        out.mkdir(parents=True)
        receipt = receipts / f"{len(starts) + 1:02d}-{capture}-{role}-RUNNING.json"
        _write_exclusive(
            receipt,
            {
                "capture": capture,
                "tier": TIER,
                "role": role,
                "out": str(out),
                "protocol_sha256": PROTOCOL_SHA256,
                "started_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            },
        )
        return receipt


def paired_invariants(config: dict) -> dict:
    """Field-by-field M10-08 vs M10-09 comparison of comparable settings."""
    ref = common.load_json(ROOT / config["paired_reference"]["protocol"])
    rows = {}

    def put(name: str, before: Any, after: Any) -> None:
        rows[name] = {
            "m10_08": before,
            "m10_09": after,
            "status": "UNCHANGED" if before == after else "CHANGED",
        }

    for key in (
        "upstream",
        "checkpoint",
        "dino",
        "environment",
        "preprocessing",
        "tier",
        "pose_input",
        "resource_smoke",
        "filter",
        "evaluation",
        "reproducibility",
    ):
        put(key, ref[key], config[key])
    for key in sorted(set(ref["inference"]) | set(config["inference"])):
        put(f"inference.{key}", ref["inference"].get(key), config["inference"].get(key))
    for key in m08.INFER_KWARGS:
        put(f"infer_kwargs.{key}", m08.INFER_KWARGS[key], INFER_KWARGS[key])
    put("intrinsics", "absent", "frozen ARKit K -> OpenCV -> official preprocessing")
    put(
        "view_keys",
        sorted(m08.RGB_KEYS | m08.POSE_KEYS),
        sorted(m08.RGB_KEYS | m08.POSE_KEYS | CALIBRATION_KEYS),
    )
    for key in (
        "scale_class",
        "coordinate_frame",
        "metric_scaling_factor",
        "native_pose",
    ):
        put(f"export.{key}", ref["export"][key], config["export"][key])
    for name, digest in ref["frozen_hashes"].items():
        put(f"frozen_hash.{name}", digest, config["frozen_hashes"].get(name))
    changed = sorted(k for k, v in rows.items() if v["status"] == "CHANGED")
    return {"rows": rows, "changed": changed}


def paired_diagnostics(
    ref_result: dict, new_result: dict, ref_log: dict, new_log: dict
) -> dict:
    out = m08.paired_diagnostics(ref_result, new_result, ref_log, new_log)
    return {"capture": out["capture"], "m10_08": out["m10_06"], "m10_09": out["m10_08"]}


def learned_calibration(canonical: Path) -> dict:
    """Predicted vs supplied processed intrinsics (read-only native outputs)."""
    rows = []
    for view in sorted(canonical.glob("view-*")):
        predicted = np.load(view / "intrinsics.npy").reshape(3, 3)
        supplied_path = view / "input_processed_intrinsics.npy"
        row = {"view": view.name, "predicted_fx": float(predicted[0, 0])}
        row["predicted_cx_cy"] = [float(predicted[0, 2]), float(predicted[1, 2])]
        if supplied_path.exists():
            supplied = np.load(supplied_path)
            row["supplied_fx"] = float(supplied[0, 0])
            row["supplied_cx_cy"] = [float(supplied[0, 2]), float(supplied[1, 2])]
        rows.append(row)
    fx = np.array([r["predicted_fx"] for r in rows])
    summary = {"views": len(rows), "predicted_fx_median": float(np.median(fx))}
    if all("supplied_fx" in r for r in rows):
        ratio = fx / np.array([r["supplied_fx"] for r in rows])
        summary["predicted_over_supplied_fx_median"] = float(np.median(ratio))
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("smoke", "run"):
        p = sub.add_parser(name)
        p.add_argument("--capture", choices=CAPTURES, required=True)
        p.add_argument("--checkpoint", type=Path, required=True)
        p.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
        p.add_argument("--state", type=Path, required=True)
        p.add_argument("--protocol-sha256", required=True)
        if name == "run":
            p.add_argument("--out", type=Path, required=True)
            p.add_argument("--role", choices=("primary", "rerun"), required=True)
    pre = sub.add_parser("preflight")
    pre.add_argument("--datasets", type=Path, default=Path("results/m10/datasets"))
    pre.add_argument("--m08-canonical", type=Path, required=True)
    sub.add_parser("invariants")
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("primary", type=Path)
    cmp_.add_argument("rerun", type=Path)
    blind = sub.add_parser("blind-prepare")
    blind.add_argument("spec", type=Path)
    blind.add_argument("--out", type=Path, required=True)
    paired = sub.add_parser("paired")
    for name in ("ref_eval", "ref_canonical", "new_eval", "new_canonical"):
        paired.add_argument(name, type=Path)
    calib = sub.add_parser("calibration")
    calib.add_argument("canonical", type=Path)
    args = parser.parse_args(argv)
    receipt = None
    try:
        if args.command == "invariants":
            print(common.dump_json(paired_invariants(protocol_config())), end="")
            return 0
        if args.command == "preflight":
            print(
                common.dump_json(preflight(args.datasets, args.m08_canonical)), end=""
            )
            return 0
        if args.command == "compare":
            print(
                common.dump_json(m06.compare_native(args.primary, args.rerun)), end=""
            )
            return 0
        if args.command == "blind-prepare":
            result = m08.prepare_blind(common.load_json(args.spec), args.out)
            print(common.dump_json({**result, "issue": 142}), end="")
            return 0
        if args.command == "calibration":
            print(common.dump_json(learned_calibration(args.canonical)), end="")
            return 0
        if args.command == "paired":
            print(
                common.dump_json(
                    paired_diagnostics(
                        common.load_json(args.ref_eval / "result.json"),
                        common.load_json(args.new_eval / "result.json"),
                        common.load_json(args.ref_canonical / "run_log.json"),
                        common.load_json(args.new_canonical / "run_log.json"),
                    )
                ),
                end="",
            )
            return 0
        args.tier = TIER
        protocol_config(args.protocol_sha256)
        m06.checkpoint_provenance(args.checkpoint)
        if args.command == "smoke":
            if args.capture != "capture-a":
                raise ValueError("the single resource smoke is capture-a only")
            receipt = reserve_smoke(args.state)
            terminal = receipt.with_name("capture-a-medium-TERMINAL.json")
            try:
                result = run_inference(args, smoke=True)
            except Exception as error:
                runtime = getattr(error, "runtime", m06.GpuMonitor.last_runtime)
                _write_exclusive(
                    terminal,
                    {
                        "status": m06.fail_status(error, runtime),
                        "error_type": type(error).__name__,
                        "error": str(error),
                        "runtime": runtime,
                        "protocol_sha256": PROTOCOL_SHA256,
                    },
                )
                raise
            _write_exclusive(terminal, result)
            print(common.dump_json(result), end="")
            return 0
        receipt = reserve_canonical(
            args.state, capture=args.capture, role=args.role, out=args.out
        )
        result = run_inference(args)
        _write_exclusive(
            receipt.with_name(receipt.name.replace("RUNNING", "SUCCESS")),
            {**common.load_json(receipt), "status": "SUCCESS", **result},
        )
        print(common.dump_json(result), end="")
        return 0
    except Exception as error:  # noqa: BLE001
        if receipt is not None and args.command == "run":
            _write_exclusive(
                args.out / "failure.json",
                {
                    "timestamp_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "error_type": type(error).__name__,
                    "error": str(error),
                    "runtime": getattr(error, "runtime", m06.GpuMonitor.last_runtime),
                    "capture": args.capture,
                    "role": args.role,
                    "protocol_sha256": PROTOCOL_SHA256,
                },
            )
        print(f"m10_mapanything_intrinsics: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
