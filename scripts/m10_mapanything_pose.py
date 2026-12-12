#!/usr/bin/env python3
"""Frozen M10-08 ARKit-pose-conditioned MapAnything Apache adapter.

Paired ablation of M10-06: identical model, environment, preprocessing,
inference and candidate construction, plus frozen ARKit metric camera poses.
No intrinsics, ray directions, depth, LiDAR or external scale fitting.  The
M10-06 adapter is imported read-only and never modified.
"""

from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import importlib.metadata
import inspect
import json
import os
import platform
import resource
import secrets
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

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "configs" / "m10-08-mapanything-arkit-pose-v1.json"
PROTOCOL_SHA256 = "eaa1b64516f2cbfd23ad2b49f743a8ff043e09e16c69c788b4238d64f00055d1"
TIER = "medium"
FRAMES = 32
CAPTURES = ("capture-a", "capture-b")
ROW_ATOL = 1e-6
ROTATION_ATOL = 1e-4
DETERMINANT_ATOL = 1e-4

# Exact M10-06 infer() keywords (scripts/m10_mapanything.py run_inference).
M06_INFER_KWARGS = {
    "memory_efficient_inference": True,
    "minibatch_size": 1,
    "use_amp": True,
    "amp_dtype": "bf16",
    "apply_mask": True,
    "mask_edges": True,
    "edge_normal_threshold": 5.0,
    "edge_depth_threshold": 0.03,
    "apply_confidence_mask": False,
    "ignore_calibration_inputs": True,
    "ignore_depth_inputs": True,
    "ignore_pose_inputs": True,
    "ignore_depth_scale_inputs": True,
    "ignore_pose_scale_inputs": True,
    "use_multiview_confidence": False,
}
# The only changed keywords: consume the supplied pose and its metric scale.
INFER_KWARGS = {
    **M06_INFER_KWARGS,
    "ignore_pose_inputs": False,
    "ignore_pose_scale_inputs": False,
}
RGB_KEYS = frozenset({"img", "data_norm_type", "instance", "idx", "true_shape"})
POSE_KEYS = frozenset({"camera_poses", "is_metric_scale"})


def protocol_config(expected_sha256: str | None = None) -> dict:
    digest = common.sha256_file(PROTOCOL)
    if digest != PROTOCOL_SHA256:
        raise ValueError("frozen M10-08 protocol changed unexpectedly")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError(f"protocol SHA-256 mismatch: {digest}")
    config = common.load_json(PROTOCOL)
    m06.frozen_hashes(config)
    return config


def validate_c2w(poses: np.ndarray) -> np.ndarray:
    """Fail closed unless every matrix is a finite rigid right-handed c2w."""
    arr = np.asarray(poses, dtype=np.float64)
    if arr.ndim != 3 or arr.shape[1:] != (4, 4):
        raise ValueError("poses must have shape (views,4,4)")
    if not np.isfinite(arr).all():
        raise ValueError("poses must be finite")
    if not np.allclose(arr[:, 3, :], [0.0, 0.0, 0.0, 1.0], rtol=0, atol=ROW_ATOL):
        raise ValueError("pose homogeneous row is invalid")
    rot = arr[:, :3, :3]
    ortho = np.abs(rot.transpose(0, 2, 1) @ rot - np.eye(3)).max()
    if ortho > ROTATION_ATOL:
        raise ValueError(f"pose rotation is not orthonormal: {ortho}")
    det = np.linalg.det(rot)
    if (det <= 0).any() or np.abs(det - 1).max() > DETERMINANT_ATOL:
        raise ValueError("pose rotation determinant must be +1")
    return arr


def load_arkit_poses(
    datasets: Path, capture: str, indices: list[int], config: dict
) -> np.ndarray:
    """Canonical ARKit camera_transform for exactly the frozen tier, in order."""
    if capture not in CAPTURES:
        raise ValueError(f"unknown capture: {capture}")
    if indices != config["tier"]["frame_indices"][capture]:
        raise ValueError("frame membership/order differs from frozen M10-08 tier")
    path = datasets / capture / "poses" / "poses.jsonl"
    frozen = common.load_json(common.FROZEN_PATH)["captures"][capture]["poses_sha256"]
    digest = common.sha256_file(path)
    if digest != frozen or digest != config["pose_input"]["poses_sha256"][capture]:
        raise ValueError("canonical ARKit poses differ from frozen capture poses")
    by_index: dict[int, np.ndarray] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        record = json.loads(line)
        index = int(record["frame_index"])
        if index in by_index:
            raise ValueError(f"duplicate ARKit pose for frame {index}")
        by_index[index] = common.as_matrix(record["camera_transform"])
    missing = [i for i in indices if i not in by_index]
    if missing:
        raise ValueError(f"selected frames lack ARKit pose: {missing}")
    return validate_c2w(np.stack([by_index[i] for i in indices]))


def arkit_to_mapanything(arkit_c2w: np.ndarray) -> np.ndarray:
    """ARKit c2w -> OpenCV c2w by right-multiplying the camera-axis flip only."""
    arkit = validate_c2w(arkit_c2w)
    converted = np.stack([common.arkit_c2w_to_opencv_c2w(p) for p in arkit])
    if not np.array_equal(converted[:, :3, 3], arkit[:, :3, 3]):
        raise ValueError("conversion changed camera centres or metric translation")
    return validate_c2w(converted)


def pose_conditioned_views(
    rgb_views: list[dict], opencv_c2w: np.ndarray, torch_module: Any
) -> list[dict]:
    """Add only camera_poses + is_metric_scale to the M10-06 RGB-only views."""
    poses = validate_c2w(opencv_c2w)
    if len(rgb_views) != len(poses) or len(poses) != FRAMES:
        raise ValueError("pose count differs from frozen 32-view RGB input")
    views = []
    for i, view in enumerate(rgb_views):
        if not set(view) <= RGB_KEYS:
            raise ValueError("RGB view carries non-RGB inputs")
        conditioned = dict(view)
        conditioned["camera_poses"] = torch_module.from_numpy(
            poses[i][None].astype(np.float32)
        )
        conditioned["is_metric_scale"] = torch_module.ones(1, dtype=torch_module.bool)
        if not set(conditioned) <= RGB_KEYS | POSE_KEYS:
            raise ValueError("pose-only whitelist rejected inputs")
        views.append(conditioned)
    return views


def save_outputs(
    out: Path,
    predictions: list[dict],
    indices: list[int],
    arkit_c2w: np.ndarray,
    opencv_c2w: np.ndarray,
) -> tuple[int, dict]:
    """M10-06 native export plus the exact per-view input pose evidence."""
    retained, _ = m06._save_native_outputs(out, predictions, indices)
    for i, index in enumerate(indices):
        view_dir = out / f"view-{index:06d}"
        np.save(view_dir / "input_arkit_camera_to_world.npy", arkit_c2w[i])
        np.save(view_dir / "input_opencv_camera_to_world.npy", opencv_c2w[i])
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
    manifest = m06.candidate_manifest(args, frozen, indices, runtime, artifacts)
    label = frozen["captures"][args.capture]["label"]
    manifest["candidate_id"] = (
        f"{label}-candidate/mapanything-apache-arkit-pose/{TIER}/{args.role}"
    )
    manifest["method"]["name"] = "mapanything-apache-arkit-pose"
    manifest["scale_class"] = "METRIC_PRIOR_ASSISTED"
    manifest["coordinate_frame"] = "CANDIDATE_LOCAL"
    manifest["notes"] = (
        "MapAnything Apache conditioned on frozen ARKit metric camera poses only; "
        "no intrinsics/depth/LiDAR; no external scale fitting."
    )
    return manifest


def verify_environment(config: dict) -> None:
    env = config["environment"]
    for key in ("manifest", "lock"):
        if common.sha256_file(ROOT / env[key]) != env[f"{key}_sha256"]:
            raise ValueError("frozen environment provenance changed")
    manifest = common.load_json(ROOT / env["manifest"])
    if (
        platform.python_version() != manifest["python"]
        or Path(sys.prefix).resolve() != Path(manifest["environment"]).expanduser().resolve()
    ):
        raise ValueError("execution environment differs from M10-06 environment")
    for package, metadata in manifest["packages"].items():
        if importlib.metadata.version(package) != metadata["version"]:
            raise ValueError(f"frozen dependency version changed: {package}")


def run_inference(args: argparse.Namespace, *, smoke: bool = False) -> dict:
    import torch
    from mapanything.models import MapAnything
    from mapanything.utils.image import load_images

    config = protocol_config(args.protocol_sha256)
    verify_environment(config)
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
    indices, paths, frozen = m06.image_paths(args.capture, TIER, args.datasets)
    arkit = load_arkit_poses(args.datasets, args.capture, indices, config)
    opencv = arkit_to_mapanything(arkit)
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
    views = pose_conditioned_views(
        m06.rgb_only_views(paths, torch, load_images), opencv, torch
    )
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
        "input_frame_indices": indices,
        "started_utc": started_utc,
    }
    if smoke:
        del predictions, model
        torch.cuda.empty_cache()
        return {"status": "SUCCESS", "runtime": runtime, **common_fields}
    export_started = time.monotonic()
    retained, hashes = save_outputs(args.out, predictions, indices, arkit, opencv)
    runtime["geometry_export_s"] = time.monotonic() - export_started
    runtime["wall_clock_s"] = time.monotonic() - started
    log = {
        "issue": 140,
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
            "arkit": common.sha256_bytes(arkit.tobytes()),
            "opencv": common.sha256_bytes(opencv.tobytes()),
        },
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
        common.dump_json(candidate_manifest(args, frozen, indices, runtime, artifacts)),
        encoding="utf-8",
    )
    return {"candidate": str(args.out / "candidate.json"), "runtime": runtime}


ORDER = (
    ("capture-a", "primary"),
    ("capture-a", "rerun"),
    ("capture-b", "primary"),
    ("capture-b", "rerun"),
)


def _write_exclusive(path: Path, value: dict) -> None:
    with path.open("x", encoding="utf-8") as handle:
        handle.write(common.dump_json(value))
        handle.flush()
        os.fsync(handle.fileno())


def reserve_smoke(state: Path) -> Path:
    """Exactly one quality-blind capture-a/32 smoke; any prior record refuses."""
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


def smoke_status(state: Path) -> str | None:
    smoke = state / "smoke"
    terminal = [
        p for p in smoke.glob("capture-a-medium-*.json") if "RUNNING" not in p.name
    ]
    if not terminal:
        return None
    if len(terminal) != 1:
        raise RuntimeError("ambiguous smoke terminal records")
    return common.load_json(terminal[0])["status"]


def reserve_canonical(state: Path, *, capture: str, role: str, out: Path) -> Path:
    """Immutable ordered start/terminal receipts; exactly four canonical runs."""
    if smoke_status(state) != "SUCCESS":
        raise RuntimeError("canonical inference requires the successful resource smoke")
    receipts = state / "canonical-receipts"
    receipts.mkdir(parents=True, exist_ok=True)
    with (receipts / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        starts = sorted(receipts.glob("*-RUNNING.json"))
        for i, start_path in enumerate(starts):
            expected = f"{i + 1:02d}-{ORDER[i][0]}-{ORDER[i][1]}-RUNNING.json"
            if i >= len(ORDER) or start_path.name != expected:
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


VIEW_RENDERS = (
    "overview.png",
    "top.png",
    "front_pos_z.png",
    "back_neg_z.png",
    "side_pos_x.png",
    "side_neg_x.png",
)
SLICE_RENDERS = (
    "slice_020mm.png",
    "slice_050mm.png",
    "slice_080mm.png",
    "slice_110mm.png",
)


def contact_sheet(renders: Path, names: tuple[str, ...], code: str, out: Path) -> str:
    """3x2 grid of 600px renders with only the anonymous code and render name."""
    from PIL import Image, ImageDraw

    sheet = Image.new("RGB", (1800, 1240), "white")
    draw = ImageDraw.Draw(sheet)
    for i, name in enumerate(names):
        image = Image.open(renders / name).convert("RGB")
        if image.size != (600, 600):
            raise ValueError(f"unexpected render size: {renders / name}")
        x, y = (i % 3) * 600, (i // 3) * 620
        draw.text((x + 8, y + 4), f"{code} {name.removesuffix('.png')}", fill="black")
        sheet.paste(image, (x, y + 20))
    out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, format="PNG")
    return common.sha256_file(out)


def prepare_blind(spec: dict, out_root: Path, rng: Any = None) -> dict:
    """Randomly code per-capture candidates; private mapping stays outside Git."""
    rng = rng or secrets.SystemRandom()
    if out_root.exists():
        raise ValueError("blind output already exists; preserve evidence")
    mapping, sheets, sources = {}, {}, {}
    for label in ("A", "B"):
        entries = list(spec[label].items())
        rng.shuffle(entries)
        for n, (identity, renders) in enumerate(entries, start=1):
            code = f"{label}{n:02d}"
            renders = Path(renders)
            mapping[code] = identity
            for name in VIEW_RENDERS + SLICE_RENDERS:
                sources[str(renders / name)] = common.sha256_file(renders / name)
            for kind, names in (("views", VIEW_RENDERS), ("slices", SLICE_RENDERS)):
                path = out_root / "blind" / code / f"{kind}.png"
                sheets[str(path)] = contact_sheet(renders, names, code, path)
    nonce = secrets.token_hex(16)
    text = common.dump_json({"mapping": mapping, "nonce": nonce})
    (out_root / "blind-private-mapping.json").write_text(text, encoding="utf-8")
    return {
        "issue": 140,
        "mapping_sha256": common.sha256_bytes(text.encode("utf-8")),
        "mapping_serialization": (
            "m10_common.dump_json({mapping, nonce}) UTF-8 bytes; the 128-bit "
            "nonce is disclosed only at reveal"
        ),
        "mapping_withheld": True,
        "anonymous_sheets": sheets,
        "source_render_hashes": sources,
        "views_order": list(VIEW_RENDERS),
        "slices_order": list(SLICE_RENDERS),
        "sheet_wh": [1800, 1240],
    }


def paired_diagnostics(
    m06_result: dict, m08_result: dict, m06_log: dict, m08_log: dict
) -> dict:
    """Compact paired numeric diagnostics; both inputs are read-only results."""

    def pick(result: dict, log: dict) -> dict:
        frame, band = result["evaluation_frame"], result["metrics"]["robot_band"]
        factors = np.asarray(log["metric_scaling_factor"], dtype=np.float64).reshape(-1)
        return {
            "candidate_id": result["candidate_id"],
            "scale_class": result["scale_class"],
            "pose_alignment_rms_m": frame["pose_alignment_rms_m"],
            "rotation_residual_deg_median": frame["rotation_residual_deg_median"],
            "scale_free_fitted_scale": frame["scale_free_fitted_scale"],
            "registered_views": result["registered_views"],
            "input_views": result["input_views"],
            "sector_coverage_fraction": band["sector_coverage_fraction"],
            "largest_component_fraction": band["largest_component_fraction"],
            "isolated_voxel_fraction": band["isolated_voxel_fraction"],
            "roi_points": result["metrics"]["roi_points"],
            "metric_scaling_factor": {
                "min": float(factors.min()),
                "max": float(factors.max()),
                "unique": int(np.unique(factors).size),
            },
            "wall_clock_s": log["runtime"]["wall_clock_s"],
            "inference_s": log["runtime"]["inference_s"],
            "peak_reserved_gib": log["runtime"]["peak_reserved_gib"],
            "peak_total_gpu_used_mib": log["runtime"]["peak_total_gpu_used_mib"],
        }

    if m06_result["capture"] != m08_result["capture"]:
        raise ValueError("paired diagnostics must stay within one capture")
    return {
        "capture": m08_result["capture"],
        "m10_06": pick(m06_result, m06_log),
        "m10_08": pick(m08_result, m08_log),
    }


def paired_invariants(config: dict) -> dict:
    """Field-by-field M10-06 vs M10-08 comparison of comparable settings."""
    ref = common.load_json(ROOT / config["paired_reference"]["protocol"])
    rows = {}

    def put(name: str, before: Any, after: Any) -> None:
        rows[name] = {
            "m10_06": before,
            "m10_08": after,
            "status": "UNCHANGED" if before == after else "CHANGED",
        }

    put("upstream.commit", ref["upstream"]["commit"], config["upstream"]["commit"])
    put("upstream.path", ref["upstream"]["path"], config["upstream"]["path"])
    for key in ("revision", "filename", "bytes", "sha256"):
        put(f"checkpoint.{key}", ref["checkpoint"][key], config["checkpoint"][key])
    put("dino.commit", ref["dino"]["commit"], config["dino"]["commit"])
    put("dino.path", ref["dino"]["path"], config["dino"]["path"])
    for key in ("path", "manifest", "lock", "python", "torch", "torchvision"):
        put(f"environment.{key}", ref["environment"][key], config["environment"][key])
    put("preprocessing", ref["preprocessing"], config["preprocessing"])
    frozen = common.load_json(common.FROZEN_PATH)["captures"]
    for capture in CAPTURES:
        tiers = frozen[capture]["view_selection"]["tiers"]
        put(
            f"frames.{capture}",
            sorted(tiers["medium"]["frame_indices"]),
            config["tier"]["frame_indices"][capture],
        )
    for key, value in ref["inference"].items():
        if key in config["inference"]:
            put(f"inference.{key}", value, config["inference"][key])
    for key, value in M06_INFER_KWARGS.items():
        put(f"infer_kwargs.{key}", value, INFER_KWARGS[key])
    put(
        "is_metric_scale (value seen by the model)",
        True,  # M10-06 omitted the key; official preprocessing defaulted it True
        config["inference"]["is_metric_scale"],
    )
    for key in (
        "apply_mask",
        "mask_edges",
        "edge_normal_threshold",
        "edge_depth_threshold",
        "apply_confidence_mask",
        "confidence_percentile",
        "edge_rejection",
        "candidate",
        "additional_cleanup",
    ):
        put(f"filter.{key}", ref["filter"][key], config["filter"][key])
    put("camera_poses", "absent", "frozen ARKit metric c2w @ diag(1,-1,-1,1)")
    put("scale_class", ref["export"]["scale_class"], config["export"]["scale_class"])
    for name in (
        "scripts/m10_evaluate.py",
        "configs/m10-gate3-baselines-v1.json",
        "configs/m10-bakeoff-v1.json",
        "configs/m10-frozen-inputs-v1.json",
    ):
        put(
            f"frozen_hash.{name}",
            ref["frozen_hashes"][name],
            config["frozen_hashes"][name],
        )
    put(
        "reproducibility",
        {k: v for k, v in ref["reproducibility"].items() if k.endswith("_max")},
        {
            "depth_relative_p99_max": 0.001,
            "camera_centre_m_max": 0.001,
            "camera_rotation_deg_max": 0.1,
            "geometry_bounds_m_max": 0.001,
        },
    )
    changed = sorted(k for k, v in rows.items() if v["status"] == "CHANGED")
    return {"rows": rows, "changed": changed}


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
    cmp_ = sub.add_parser("compare")
    cmp_.add_argument("primary", type=Path)
    cmp_.add_argument("rerun", type=Path)
    blind = sub.add_parser("blind-prepare")
    blind.add_argument("spec", type=Path)
    blind.add_argument("--out", type=Path, required=True)
    sub.add_parser("invariants")
    paired = sub.add_parser("paired")
    paired.add_argument("m06_eval", type=Path)
    paired.add_argument("m06_canonical", type=Path)
    paired.add_argument("m08_eval", type=Path)
    paired.add_argument("m08_canonical", type=Path)
    args = parser.parse_args(argv)
    receipt = None
    try:
        if args.command == "compare":
            print(
                common.dump_json(m06.compare_native(args.primary, args.rerun)), end=""
            )
            return 0
        if args.command == "invariants":
            print(common.dump_json(paired_invariants(protocol_config())), end="")
            return 0
        if args.command == "blind-prepare":
            result = prepare_blind(common.load_json(args.spec), args.out)
            print(common.dump_json(result), end="")
            return 0
        if args.command == "paired":
            print(
                common.dump_json(
                    paired_diagnostics(
                        common.load_json(args.m06_eval / "result.json"),
                        common.load_json(args.m08_eval / "result.json"),
                        common.load_json(args.m06_canonical / "run_log.json"),
                        common.load_json(args.m08_canonical / "run_log.json"),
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
            try:
                result = run_inference(args, smoke=True)
            except Exception as error:
                runtime = getattr(error, "runtime", m06.GpuMonitor.last_runtime)
                _write_exclusive(
                    receipt.with_name("capture-a-medium-TERMINAL.json"),
                    {
                        "status": m06.fail_status(error, runtime),
                        "error_type": type(error).__name__,
                        "error": str(error),
                        "runtime": runtime,
                        "protocol_sha256": PROTOCOL_SHA256,
                    },
                )
                raise
            _write_exclusive(
                receipt.with_name("capture-a-medium-TERMINAL.json"), result
            )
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
        print(f"m10_mapanything_pose: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
