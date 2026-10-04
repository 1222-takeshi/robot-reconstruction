#!/usr/bin/env python3
"""M10 immutable intake: verify frozen captures and build canonical datasets.

Each capture is verified with scripts/verify_rrcapture.py, matched against the
frozen M9 identity, and copied byte-for-byte into its own canonical dataset
directory (never mixing captures). Pose-only view tiers and the common robot
ROI are computed once and frozen in configs/m10-frozen-inputs-v1.json; later
runs must reproduce that record exactly.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts import m10_common as common
from scripts.verify_rrcapture import CaptureError, verify_package

STREAM_DIRS = {
    "rgb": "rgb",
    "depth_raw": "depth/raw",
    "depth_smoothed": "depth/smoothed",
    "confidence_raw": "confidence/raw",
    "confidence_smoothed": "confidence/smoothed",
}
SOURCE_FILES = ("session.json", "frames.jsonl", "checksums.sha256")
POSES_FILE = "poses/poses.jsonl"
POSE_KEYS = (
    "frame_index",
    "sample_index",
    "ar_timestamp",
    "camera_transform",
    "camera_intrinsics",
    "tracking",
)


def load_frames(package: Path) -> list[dict]:
    text = (package / "frames.jsonl").read_text(encoding="utf-8")  # verified first
    return [json.loads(line) for line in text.splitlines()]


def estimate_support(
    package: Path, frames: list[dict], target: np.ndarray, config: dict
) -> dict:
    """Mode height of high-confidence native LiDAR points below the target."""
    roi, est = config["roi"], config["roi"]["support_estimation"]
    near, far = est["search_below_convergence_m"]
    low, high = target[1] - far, target[1] - near
    heights = []
    for record in frames[:: est["frame_stride"]]:
        if record["tracking"]["state"] != "normal":
            continue
        depth_info = record[est["depth_stream"]]
        shape = (depth_info["height"], depth_info["width"])
        depth = np.fromfile(package / depth_info["path"], "<f4").reshape(shape)
        conf_path = package / record[est["confidence_stream"]]["path"]
        confidence = np.fromfile(conf_path, np.uint8).reshape(shape)
        points = common.backproject(
            depth,
            np.asarray(record["camera_intrinsics"], dtype=np.float64),
            (record["rgb"]["width"], record["rgb"]["height"]),
            np.asarray(record["camera_transform"], dtype=np.float64),
        )[((confidence >= est["min_confidence"]) & (depth > 0)).ravel()]
        radial = np.hypot(points[:, 0] - target[0], points[:, 2] - target[2])
        keep = (radial <= roi["radius_m"]) & (points[:, 1] >= low)
        heights.append(points[keep & (points[:, 1] <= high), 1])
    values = np.concatenate(heights) if heights else np.empty(0)
    if values.size == 0:
        raise common.ContractError("no LiDAR support points inside the ROI search")
    bins = np.floor(values / est["histogram_bin_m"]).astype(np.int64)
    unique, counts = np.unique(bins, return_counts=True)
    mode = unique[int(np.argmax(counts))]  # lowest bin on ties
    support = (mode + 0.5) * est["histogram_bin_m"]
    if target[1] - support <= est["histogram_bin_m"]:
        raise common.ContractError("support plane is not below the convergence point")
    return {
        "support_y_m": round(float(support), 6),
        "convergence_above_support_m": round(float(target[1] - support), 6),
        "support_mode_points": int(counts.max()),
        "support_search_points": int(values.size),
    }


def frozen_record(package: Path, key: str, config: dict) -> tuple[dict, dict]:
    """Verify one capture and derive its frozen identity, tiers and ROI."""
    summary = verify_package(package)
    capture = config["captures"][key]
    found = common.capture_by_identity(
        config, summary["session_id"], summary["package_digest_sha256"]
    )
    if found != key or summary["saved_frames"] != capture["saved_frames"]:
        raise common.ContractError(f"{package} is not the frozen {key}")
    session = json.loads((package / "session.json").read_text(encoding="utf-8"))
    frames = load_frames(package)
    selection = common.select_view_tiers(frames, config["view_selection"]["tiers"])
    target = np.asarray(selection["convergence_point_m"])
    support = estimate_support(package, frames, target, config)
    roi_config = config["roi"]
    roi = {
        "policy": roi_config["policy"],
        "axis_xz_m": [float(target[0]), float(target[2])],
        "radius_m": roi_config["radius_m"],
        "below_support_m": roi_config["below_support_m"],
        "above_support_m": roi_config["above_support_m"],
        "support_exclusion_m": roi_config["support_exclusion_m"],
        **support,
    }
    first = frames[0]
    record = {
        "label": capture["label"],
        "session_uuid": summary["session_id"],
        "package_digest_sha256": summary["package_digest_sha256"],
        "verifier_status": summary["status"],
        "saved_frames": summary["saved_frames"],
        "sampled_frames": summary["sampled_frames"],
        "dropped_sampled_frames": summary["dropped_sampled_frames"],
        "skipped_missing_depth": summary["skipped_missing_depth"],
        "tracking_states": summary["tracking_states"],
        "ar_duration_seconds": round(summary["ar_duration_seconds"], 6),
        "requested_saved_fps": summary["requested_saved_fps"],
        "observed_saved_fps": round(summary["observed_saved_fps"], 6),
        "rgb_resolution": [first["rgb"]["width"], first["rgb"]["height"]],
        "depth_resolution": [
            first["depth_raw"]["width"],
            first["depth_raw"]["height"],
        ],
        "device_model_identifier": session["device"].get("model_identifier"),
        "poses_sha256": common.sha256_bytes(poses_text(frames).encode("utf-8")),
        "view_selection": selection,
        "roi": roi,
    }
    return record, {"session": session, "frames": frames, "verifier": summary}


def _copy_readonly(source: Path, target: Path, expected_sha256: str) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    if common.sha256_file(target) != expected_sha256:
        raise common.ContractError(f"copy of {source} does not match its checksum")
    target.chmod(0o444)


def _checksums(package: Path) -> dict[str, str]:
    listing = (package / "checksums.sha256").read_text(encoding="utf-8")
    return {
        line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in listing.splitlines()
    }


def poses_text(frames: list[dict]) -> str:
    return "".join(
        json.dumps({k: frame[k] for k in POSE_KEYS}, sort_keys=True) + "\n"
        for frame in frames
    )


def dataset_manifest(package: Path, key: str, record: dict, loaded: dict) -> dict:
    session, frames = loaded["session"], loaded["frames"]
    files = {
        f"source/{name}": {
            "source_path": name,
            "sha256": common.sha256_file(package / name),
        }
        for name in SOURCE_FILES
    }
    files[POSES_FILE] = {
        "source_path": "derived from frames.jsonl (POSE_KEYS, values unchanged)",
        "sha256": common.sha256_bytes(poses_text(frames).encode("utf-8")),
    }
    for frame in frames:
        for stream, directory in STREAM_DIRS.items():
            info = frame.get(stream)
            if info is None:
                continue
            name = Path(info["path"]).name
            files[f"{directory}/{name}"] = {
                "source_path": info["path"],
                "sha256": info["sha256"],
            }
    return {
        "manifest_version": "m10-dataset-v1",
        "capture_key": key,
        "label": record["label"],
        "candidate_label": f"{record['label']}-candidate",
        "identity": {k: record[k] for k in ("session_uuid", "package_digest_sha256")},
        "source_package": f"capture-data/{record['session_uuid']}.rrcapture",
        "capture_summary": {
            k: record[k] for k in record if k not in ("view_selection", "roi", "label")
        },
        "verifier": loaded["verifier"],
        "formats": session["formats"],
        "coordinate_convention": session["coordinate_convention"],
        "canonical_conventions": {
            "pose": "native ARKit camera_transform, camera-to-world, row-major "
            "m[row][col], translation in column 3, meters; unchanged",
            "camera_axes": "+X right, +Y up, looks along -Z (sensor landscape)",
            "world": "per-capture ARKit world, gravity aligned, +Y up, meters; "
            "A and B worlds are unrelated",
            "intrinsics": "row-major K in RGB pixels of that frame; unchanged",
            "depth": "float32 little-endian meters, row-major, top-left origin, "
            "z-depth along optical axis",
            "confidence": "uint8 ARConfidenceLevel 0=low 1=medium 2=high",
            "rgb": "original JPEG bytes, no recompression or resizing",
            "conversions": "only in method adapters "
            "(m10_common.arkit_c2w_to_opencv_c2w)",
        },
        "frame_index_mapping": "canonical file stem == source frame_index; "
        "sample_index and ar_timestamp copied in poses/poses.jsonl",
        "files": dict(sorted(files.items())),
        "view_selection": record["view_selection"],
        "roi": record["roi"],
    }


def _listed_files(out_dir: Path) -> set[str]:
    return {
        p.relative_to(out_dir).as_posix()
        for p in out_dir.rglob("*")
        if p.is_file() or p.is_symlink()
    }


def verify_dataset(out_dir: Path, manifest_text: str | None = None) -> dict:
    """Check the manifest text, every listed hash, and that nothing else exists."""
    text = (out_dir / "manifest.json").read_text(encoding="utf-8")
    if manifest_text is not None and text != manifest_text:
        raise common.ContractError(f"{out_dir} exists with a different manifest")
    manifest = json.loads(text)
    if _listed_files(out_dir) != set(manifest["files"]) | {"manifest.json"}:
        raise common.ContractError(f"{out_dir} has missing or unlisted files")
    for relative, info in manifest["files"].items():
        if common.sha256_file(out_dir / relative) != info["sha256"]:
            raise common.ContractError(f"{out_dir / relative} hash mismatch")
    return manifest


def build_dataset(
    package: Path, out_dir: Path, key: str, record: dict, loaded: dict
) -> dict:
    manifest = dataset_manifest(package, key, record, loaded)
    manifest_text = common.dump_json(manifest)
    if out_dir.exists():
        return verify_dataset(out_dir, manifest_text)
    partial = out_dir.with_name(out_dir.name + ".partial")
    if partial.exists():
        raise common.ContractError(
            f"stale {partial} from an interrupted build: inspect, then "
            f"`chmod -R u+w {partial} && rm -rf {partial}`"
        )
    checksums = _checksums(package)
    for relative, info in manifest["files"].items():
        if relative == POSES_FILE:
            continue
        source = info["source_path"]
        if (
            not relative.startswith("source/")
            and checksums.get(source) != info["sha256"]
        ):
            raise common.ContractError(f"{source} not in checksums")
        _copy_readonly(package / source, partial / relative, info["sha256"])
    poses = partial / POSES_FILE
    poses.parent.mkdir()
    poses.write_text(poses_text(loaded["frames"]), encoding="utf-8")
    poses.chmod(0o444)
    (partial / "manifest.json").write_text(manifest_text, encoding="utf-8")
    (partial / "manifest.json").chmod(0o444)
    verify_dataset(partial, manifest_text)
    partial.rename(out_dir)
    return manifest


def run(capture_dir: Path, out_root: Path, frozen_path: Path, write_frozen: bool):
    config = common.load_config()
    frozen = {
        "version": "m10-frozen-inputs-v1",
        "config_sha256": common.sha256_file(common.CONFIG_PATH),
        "captures": {},
    }
    if write_frozen and frozen_path.exists():
        raise common.ContractError(f"{frozen_path} is already frozen")
    for key, capture in config["captures"].items():
        package = capture_dir / f"{capture['session_uuid']}.rrcapture"
        if not package.is_dir():
            raise common.ContractError(
                f"{key} missing: copy the immutable {package.name} into "
                f"{capture_dir} (no substitutes)"
            )
        record, loaded = frozen_record(package, key, config)
        build_dataset(package, out_root / key, key, record, loaded)
        frozen["captures"][key] = record
    text = common.dump_json(frozen)
    if write_frozen:
        temporary = frozen_path.with_name(frozen_path.name + ".tmp")
        temporary.write_text(text, encoding="utf-8")
        temporary.rename(frozen_path)
    elif frozen_path.read_text(encoding="utf-8") != text:
        raise common.ContractError(f"recomputed record differs from {frozen_path}")
    return frozen


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture-dir", type=Path, default=Path("capture-data"))
    parser.add_argument("--out-root", type=Path, default=Path("results/m10/datasets"))
    parser.add_argument("--frozen", type=Path, default=common.FROZEN_PATH)
    parser.add_argument(
        "--write-frozen",
        action="store_true",
        help="create the frozen record once (refuses to overwrite)",
    )
    args = parser.parse_args(argv)
    try:
        frozen = run(args.capture_dir, args.out_root, args.frozen, args.write_frozen)
    except (CaptureError, OSError, ValueError, KeyError, IndexError) as error:
        print(f"m10_intake: {error}", file=sys.stderr)
        return 1
    for key, record in frozen["captures"].items():
        print(key, record["session_uuid"], record["package_digest_sha256"], "OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
