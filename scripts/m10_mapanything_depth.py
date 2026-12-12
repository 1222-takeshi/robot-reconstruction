#!/usr/bin/env python3
"""Frozen M10-10 ARKit pose + intrinsics + raw sceneDepth MapAnything adapter.

Paired ablation of M10-09: identical model, environment, RGB preprocessing,
ARKit pose and intrinsics inputs, inference and candidate construction, plus the
raw ARKit sceneDepth sampled on the processed 518x392 pixel grid.  The evaluated
geometry is always the MapAnything output; the depth is a conditioning input.
No smoothed depth, confidence, TSDF, filtering or external scale fitting.  The
M10-06/08/09 adapters are imported read-only and never modified.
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
from scripts import m10_mapanything_intrinsics as m09
from scripts import m10_mapanything_pose as m08

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m10-10-mapanything-arkit-depth-v1.json"
PROTOCOL_SHA256 = "99b6389e5ae4d6c883b4f6032edc3b9a7009f6f32683f5b593381e0c5f98d849"
TIER = m08.TIER
FRAMES = m08.FRAMES
CAPTURES = m08.CAPTURES
ORIGINAL_WH = m09.ORIGINAL_WH
TARGET_WH = m09.TARGET_WH
DEPTH_WH = (256, 192)
# Precommitted input-adapter validation bounds (not reconstruction-quality gates).
DEPTH_COORD_ATOL = 1e-4  # depth px: coordinate map vs independent ray derivation
LATERAL_REL_MAX = 0.0040  # |dP| / z; half diagonal of a depth pixel / min focal
Z_EXACT = True

# M10-09 keywords with depth consumption enabled; nothing else changes.
INFER_KWARGS = {
    **m09.INFER_KWARGS,
    "ignore_depth_inputs": False,
    "ignore_depth_scale_inputs": False,
}
DEPTH_KEYS = frozenset({"depth_z"})
ALLOWED_VIEW_KEYS = m08.RGB_KEYS | m08.POSE_KEYS | m09.CALIBRATION_KEYS | DEPTH_KEYS


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M10-10 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    m06.frozen_hashes(config)
    return config


def depth_source_coordinates(
    original_wh: tuple[int, int] = ORIGINAL_WH,
    target_wh: tuple[int, int] = TARGET_WH,
    depth_wh: tuple[int, int] = DEPTH_WH,
) -> tuple[np.ndarray, np.ndarray]:
    """Continuous ARKit-depth coordinates (M9 pixel-centre convention) of every
    processed pixel centre, from the pinned official K transform semantics."""
    _, meta = m09.official_k_transform(np.eye(3), original_wh, target_wh)
    scale = meta["scale_final"]
    margin = np.array(meta["rescale_margin"])
    left, top = meta["crop_left_top"]
    cols = np.arange(target_wh[0]) + 0.5  # processed pixel centres, M9 convention
    rows = np.arange(target_wh[1]) + 0.5
    x_original = (cols + left + 0.5 * margin[0]) / scale
    y_original = (rows + top + 0.5 * margin[1]) / scale
    return (
        x_original * depth_wh[0] / original_wh[0],
        y_original * depth_wh[1] / original_wh[1],
    )


def depth_source_indices(
    original_wh: tuple[int, int] = ORIGINAL_WH,
    target_wh: tuple[int, int] = TARGET_WH,
    depth_wh: tuple[int, int] = DEPTH_WH,
) -> tuple[np.ndarray, np.ndarray]:
    """Nearest depth pixel per processed pixel: the cell containing the point."""
    x, y = depth_source_coordinates(original_wh, target_wh, depth_wh)
    cols, rows = np.floor(x).astype(int), np.floor(y).astype(int)
    if (
        cols.min() < 0
        or rows.min() < 0
        or cols.max() >= depth_wh[0]
        or rows.max() >= depth_wh[1]
    ):
        raise ValueError("processed pixel grid leaves the ARKit depth field of view")
    return rows, cols


def depth_source_coordinates_from_rays(
    k_arkit: np.ndarray,
    k_processed_opencv: np.ndarray,
    target_wh: tuple[int, int] = TARGET_WH,
    original_wh: tuple[int, int] = ORIGINAL_WH,
    depth_wh: tuple[int, int] = DEPTH_WH,
) -> tuple[np.ndarray, np.ndarray]:
    """Independent derivation: processed-pixel ray -> M9 depth-resolution K."""
    kp = np.asarray(k_processed_opencv, dtype=np.float64)
    x = (np.arange(target_wh[0]) - kp[0, 2]) / kp[0, 0]
    y = (np.arange(target_wh[1]) - kp[1, 2]) / kp[1, 1]
    k = np.asarray(k_arkit, dtype=np.float64)
    sx, sy = depth_wh[0] / original_wh[0], depth_wh[1] / original_wh[1]
    return k[0, 0] * sx * x + k[0, 2] * sx, k[1, 1] * sy * y + k[1, 2] * sy


def sample_depth(raw: np.ndarray) -> tuple[np.ndarray, dict]:
    """Nearest-neighbour z-depth on the processed grid; invalid values become 0."""
    raw = np.asarray(raw, dtype=np.float32)
    if raw.shape != (DEPTH_WH[1], DEPTH_WH[0]):
        raise ValueError("raw depth dimensions differ from the frozen 256x192")
    rows, cols = depth_source_indices()
    sampled = raw[np.ix_(rows, cols)].astype(np.float32)
    invalid = ~np.isfinite(sampled) | (sampled <= 0)
    sampled = np.where(invalid, np.float32(0.0), sampled).astype(np.float32)
    return sampled, {
        "invalid_fraction": float(invalid.mean()),
        "source_nonfinite": int((~np.isfinite(raw)).sum()),
        "source_zero_or_negative": int((np.isfinite(raw) & (raw <= 0)).sum()),
    }


def load_raw_depth(
    datasets: Path, capture: str, indices: list[int], config: dict
) -> tuple[np.ndarray, list[dict]]:
    """Raw ARKit sceneDepth for exactly the frozen frames, hash-checked."""
    manifest = common.load_json(datasets / capture / "manifest.json")
    frozen = common.load_json(common.FROZEN_PATH)["captures"][capture]
    if (
        manifest["identity"]["session_uuid"] != frozen["session_uuid"]
        or tuple(frozen["depth_resolution"]) != DEPTH_WH
        or tuple(frozen["rgb_resolution"]) != ORIGINAL_WH
    ):
        raise ValueError("depth capture identity or dimensions differ from frozen")
    poses = {}
    for line in (datasets / capture / "poses" / "poses.jsonl").read_text().splitlines():
        record = json.loads(line)
        poses[int(record["frame_index"])] = record
    arrays, provenance = [], []
    for index in indices:
        key = f"depth/raw/{index:06d}.f32"
        rgb_key = f"rgb/{index:06d}.jpg"
        if key not in manifest["files"] or rgb_key not in manifest["files"]:
            raise ValueError(f"missing raw depth or RGB for frame {index}")
        data = (datasets / capture / key).read_bytes()
        if common.sha256_bytes(data) != manifest["files"][key]["sha256"]:
            raise ValueError(f"raw depth hash mismatch: frame {index}")
        if len(data) != DEPTH_WH[0] * DEPTH_WH[1] * 4:
            raise ValueError(f"raw depth dimension mismatch: frame {index}")
        record = poses[index]
        if int(record["sample_index"]) != index:
            raise ValueError(f"sample/frame association differs: frame {index}")
        array = np.frombuffer(data, dtype="<f4").reshape(DEPTH_WH[1], DEPTH_WH[0])
        arrays.append(array.astype(np.float32))
        provenance.append(
            {
                "frame_index": index,
                "sample_index": record["sample_index"],
                "ar_timestamp": record["ar_timestamp"],
                "depth_path": key,
                "depth_sha256": manifest["files"][key]["sha256"],
                "rgb_path": rgb_key,
                "rgb_sha256": manifest["files"][rgb_key]["sha256"],
                "pose_k_record_sha256": common.sha256_bytes(
                    json.dumps(record, sort_keys=True).encode("utf-8")
                ),
            }
        )
    return np.stack(arrays), provenance


def depth_views(
    calibrated: list[dict], sampled: np.ndarray, torch_module: Any
) -> list[dict]:
    """Add only `depth_z` (B,H,W) to the exact M10-09 calibrated views."""
    if len(calibrated) != len(sampled) or len(sampled) != FRAMES:
        raise ValueError("depth count differs from frozen 32-view input")
    if sampled.shape[1:] != (TARGET_WH[1], TARGET_WH[0]):
        raise ValueError("depth is not on the processed pixel grid")
    required = m08.RGB_KEYS | m08.POSE_KEYS | m09.CALIBRATION_KEYS
    views = []
    for view, depth in zip(calibrated, sampled, strict=True):
        if set(view) - required or required - set(view) - {"instance", "true_shape"}:
            raise ValueError("view differs from the M10-09 calibrated input")
        conditioned = dict(view)
        conditioned["depth_z"] = torch_module.from_numpy(
            np.ascontiguousarray(depth[None], dtype=np.float32)
        )
        if not set(conditioned) <= ALLOWED_VIEW_KEYS:
            raise ValueError("depth whitelist rejected inputs")
        views.append(conditioned)
    return views


def alignment_report(
    raw: np.ndarray,
    k_arkit: np.ndarray,
    k_processed_opencv: np.ndarray,
    c2w_arkit: np.ndarray,
) -> dict:
    """Input-adapter validation against the frozen M9 backprojection convention."""
    sampled, stats = sample_depth(raw)
    rows, cols = depth_source_indices()
    # (1) coordinate map vs independent ray derivation.
    xr, yr = depth_source_coordinates_from_rays(k_arkit, k_processed_opencv)
    xc, yc = depth_source_coordinates()
    coord_err = float(max(np.abs(xr - xc).max(), np.abs(yr - yc).max()))
    # (2) M9 world points of the source pixels vs adapter world points.
    m9 = common.backproject(raw, k_arkit, ORIGINAL_WH, c2w_arkit).reshape(
        DEPTH_WH[1], DEPTH_WH[0], 3
    )
    c2w_cv = common.arkit_c2w_to_opencv_c2w(c2w_arkit)
    kp = np.asarray(k_processed_opencv, dtype=np.float64)
    u, v = np.meshgrid(np.arange(TARGET_WH[0]), np.arange(TARGET_WH[1]))
    z = sampled.astype(np.float64)
    cam = np.stack(
        [(u - kp[0, 2]) / kp[0, 0] * z, (v - kp[1, 2]) / kp[1, 1] * z, z], axis=-1
    )
    world = cam @ c2w_cv[:3, :3].T + c2w_cv[:3, 3]
    reference = m9[np.ix_(rows, cols)]
    diff = np.linalg.norm(world - reference, axis=-1)
    valid = z > 0
    return {
        "coordinate_derivation_max_abs_diff_depth_px": coord_err,
        "z_exact": bool(np.array_equal(sampled, raw[np.ix_(rows, cols)])),
        "lateral_rel_max": float((diff[valid] / z[valid]).max()),
        "lateral_rel_p99": float(np.percentile(diff[valid] / z[valid], 99)),
        "source_coverage_fraction": float(
            np.unique(rows[:, None] * DEPTH_WH[0] + cols[None, :]).size
            / (DEPTH_WH[0] * DEPTH_WH[1])
        ),
        **stats,
    }


def validate_alignment(report: dict) -> None:
    if report["coordinate_derivation_max_abs_diff_depth_px"] > DEPTH_COORD_ATOL:
        raise ValueError("depth coordinate map disagrees with ray derivation")
    if not report["z_exact"]:
        raise ValueError("sampled z-depth differs from the raw source samples")
    if report["lateral_rel_max"] > LATERAL_REL_MAX:
        raise ValueError("adapter geometry departs from the M9 convention")


def save_outputs(
    out: Path,
    predictions: list[dict],
    indices: list[int],
    inputs: dict,
) -> tuple[int, dict]:
    retained, _ = m09.save_outputs(
        out,
        predictions,
        indices,
        inputs["arkit_c2w"],
        inputs["opencv_c2w"],
        inputs["arkit_k"],
        inputs["opencv_k"],
        inputs["processed_k"],
    )
    for i, index in enumerate(indices):
        np.save(
            out / f"view-{index:06d}" / "input_depth_z_processed.npy",
            inputs["sampled_depth"][i],
        )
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
    manifest = m09.candidate_manifest(args, frozen, indices, runtime, artifacts)
    label = frozen["captures"][args.capture]["label"]
    manifest["candidate_id"] = (
        f"{label}-candidate/mapanything-apache-arkit-pose-intrinsics-depth/"
        f"{TIER}/{args.role}"
    )
    manifest["method"]["name"] = "mapanything-apache-arkit-pose-intrinsics-depth"
    manifest["notes"] = (
        "MapAnything Apache conditioned on ARKit metric poses, ARKit intrinsics and "
        "raw ARKit sceneDepth; evaluated geometry is the model output; no smoothed "
        "depth/confidence/LiDAR points; no external scale fitting."
    )
    return manifest


def prepare_inputs(args: argparse.Namespace, config: dict, torch_module: Any):
    calibrated, inputs = m09.prepare_inputs(args, config, torch_module)
    raw, provenance = load_raw_depth(
        args.datasets, args.capture, inputs["indices"], config
    )
    sampled, stats = [], []
    for i in range(len(raw)):
        depth, stat = sample_depth(raw[i])
        sampled.append(depth)
        stats.append(stat)
        report = alignment_report(
            raw[i],
            inputs["arkit_k"][i],
            inputs["processed_k"][i],
            inputs["arkit_c2w"][i],
        )
        validate_alignment(report)
        stats[-1].update(
            {
                key: report[key]
                for key in (
                    "coordinate_derivation_max_abs_diff_depth_px",
                    "lateral_rel_max",
                    "lateral_rel_p99",
                )
            }
        )
    sampled_array = np.stack(sampled)
    views = depth_views(calibrated, sampled_array, torch_module)
    inputs["sampled_depth"] = sampled_array
    inputs["depth_provenance"] = [
        {**p, **s} for p, s in zip(provenance, stats, strict=True)
    ]
    valid = sampled_array[sampled_array > 0]
    inputs["depth_summary"] = {
        "valid_fraction": float((sampled_array > 0).mean()),
        "invalid_fraction": float((sampled_array <= 0).mean()),
        "range_m": [float(valid.min()), float(valid.max())],
        "percentiles_m": {
            str(p): float(np.percentile(valid, p)) for p in (1, 5, 25, 50, 75, 95, 99)
        },
        "sampled_depth_sha256": common.sha256_bytes(sampled_array.tobytes()),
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
        "depth_summary": inputs["depth_summary"],
        "started_utc": started_utc,
    }
    if smoke:
        del predictions, model
        torch.cuda.empty_cache()
        return {"status": "SUCCESS", "runtime": runtime, **common_fields}
    export_started = time.monotonic()
    retained, hashes = save_outputs(args.out, predictions, inputs["indices"], inputs)
    runtime["geometry_export_s"] = time.monotonic() - export_started
    runtime["wall_clock_s"] = time.monotonic() - started
    log = {
        "issue": 144,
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
        "depth_provenance": inputs["depth_provenance"],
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


def preflight(datasets: Path, m09_canonical: Path) -> dict:
    """Quality-blind CPU check of every input invariant before any inference."""
    import torch

    config = protocol_config()
    report = {}
    for capture in CAPTURES:
        args = argparse.Namespace(capture=capture, datasets=datasets)
        views, inputs = prepare_inputs(args, config, torch)
        label = common.load_json(common.FROZEN_PATH)["captures"][capture]["label"]
        ref = m09_canonical / f"{label}-primary"
        order = list(zip(inputs["indices"], range(len(inputs["indices"]))))
        same = {
            "opencv_pose": all(
                np.array_equal(
                    np.load(ref / f"view-{i:06d}" / "input_opencv_camera_to_world.npy"),
                    inputs["opencv_c2w"][j],
                )
                for i, j in order
            ),
            "processed_intrinsics": all(
                np.array_equal(
                    np.load(ref / f"view-{i:06d}" / "input_processed_intrinsics.npy"),
                    inputs["processed_k"][j],
                )
                for i, j in order
            ),
            "arkit_intrinsics": all(
                np.array_equal(
                    np.load(ref / f"view-{i:06d}" / "input_arkit_intrinsics.npy"),
                    inputs["arkit_k"][j],
                )
                for i, j in order
            ),
        }
        if not all(same.values()):
            raise ValueError("pose or intrinsics inputs differ from M10-09")
        ref_log = common.load_json(ref / "run_log.json")
        if ref_log["processed_rgb_sha256"] != inputs["processed_rgb_sha256"]:
            raise ValueError("processed RGB differs from M10-09")
        if any(set(v) - ALLOWED_VIEW_KEYS for v in views):
            raise ValueError("unexpected view keys")
        report[capture] = {
            "frames": inputs["indices"],
            "processed_rgb_sha256_equals_m10_09_run_log": True,
            "pose_and_intrinsics_identical_to_m10_09_saved_inputs": same,
            "view_keys": sorted(views[0]),
            "depth_summary": inputs["depth_summary"],
            "depth_provenance": inputs["depth_provenance"],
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
    """Field-by-field M10-09 vs M10-10 comparison of comparable settings."""
    ref = common.load_json(ROOT / config["paired_reference"]["protocol"])
    rows = {}

    def put(name: str, before: Any, after: Any) -> None:
        rows[name] = {
            "m10_09": before,
            "m10_10": after,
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
        "intrinsics_input",
        "resource_smoke",
        "filter",
        "evaluation",
        "reproducibility",
    ):
        put(key, ref[key], config[key])
    for key in sorted(set(ref["inference"]) | set(config["inference"])):
        put(f"inference.{key}", ref["inference"].get(key), config["inference"].get(key))
    for key in m09.INFER_KWARGS:
        put(f"infer_kwargs.{key}", m09.INFER_KWARGS[key], INFER_KWARGS[key])
    put("depth_z", "absent", "raw ARKit sceneDepth, nearest sample on processed grid")
    put(
        "view_keys",
        sorted(m08.RGB_KEYS | m08.POSE_KEYS | m09.CALIBRATION_KEYS),
        sorted(ALLOWED_VIEW_KEYS),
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
    return {"capture": out["capture"], "m10_09": out["m10_06"], "m10_10": out["m10_08"]}


def predicted_depth_behavior(canonical: Path) -> dict:
    """Predicted z-depth vs the supplied conditioning depth (read-only evidence)."""
    rel, count = [], 0
    for view in sorted(canonical.glob("view-*")):
        supplied_path = view / "input_depth_z_processed.npy"
        if not supplied_path.exists():
            continue
        supplied = np.load(supplied_path)
        predicted = np.load(view / "depth_z.npy").reshape(supplied.shape)
        mask = (supplied > 0) & np.isfinite(predicted) & (predicted > 0)
        rel.append(np.abs(predicted[mask] - supplied[mask]) / supplied[mask])
        count += 1
    if not rel:
        return {"views": 0}
    r = np.concatenate(rel)
    return {
        "views": count,
        "relative_abs_diff_median": float(np.median(r)),
        "relative_abs_diff_p90": float(np.percentile(r, 90)),
    }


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
    pre.add_argument("--m09-canonical", type=Path, required=True)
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
    behavior = sub.add_parser("depth-behavior")
    behavior.add_argument("canonical", type=Path)
    args = parser.parse_args(argv)
    receipt = None
    try:
        if args.command == "invariants":
            print(common.dump_json(paired_invariants(protocol_config())), end="")
            return 0
        if args.command == "preflight":
            print(
                common.dump_json(preflight(args.datasets, args.m09_canonical)), end=""
            )
            return 0
        if args.command == "compare":
            print(
                common.dump_json(m06.compare_native(args.primary, args.rerun)), end=""
            )
            return 0
        if args.command == "blind-prepare":
            result = m08.prepare_blind(common.load_json(args.spec), args.out)
            print(common.dump_json({**result, "issue": 144}), end="")
            return 0
        if args.command == "depth-behavior":
            print(common.dump_json(predicted_depth_behavior(args.canonical)), end="")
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
        print(f"m10_mapanything_depth: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
