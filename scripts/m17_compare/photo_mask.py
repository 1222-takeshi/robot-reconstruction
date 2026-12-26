#!/usr/bin/env python3
"""Photo silhouette of the robot from ARKit depth (M17-08).

Method (depth-assisted masking): every pixel of the frame's smoothed
depth map with confidence >= 1 (medium or high) is unprojected with the
repo convention (alignment.unproject_depth_pixel, scaled intrinsics),
moved to the ARKit world with the recorded camera transform, and then
into the robot frame with the recorded M16-01 alignment.  A pixel
belongs to the photo silhouette when its 3D point falls inside the
selected bounding box dilated by
--margin-mm (default 20 mm).  The mask therefore depends on the model
only when its own bounding box (from render_views.py's bbox.json) is used.

For candidate comparisons, use --reference-bbox with the recorded
reference_bbox.json so each candidate uses the same photo mask crop.

Known inclusions: support/floor points that lie inside the dilated box
(e.g. the floor strip under the plate) count as robot.  Known
exclusions: robot parts outside the dilated box (none expected for the
base model; the margin covers the M12-02 Capture A extraction errors).

Runs on the depth grid (256x192), the comparison grid.
Outputs mask PNG (white = robot), mask .npy, a downscaled copy of the
photo for overlays, and a stats JSON.
"""
import argparse
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import alignment as al
import compare_logic as cl


def frame_record(package, frame_index):
    with open(os.path.join(package, "frames.jsonl")) as f:
        for line in f:
            rec = json.loads(line)
            if rec["frame_index"] == frame_index:
                return rec
    raise KeyError(f"frame {frame_index} not in package")


def load_plane(package, entry, dtype):
    path = os.path.join(package, entry["path"])
    arr = np.fromfile(path, dtype=dtype)
    return arr.reshape(entry["height"], entry["width"])


def build_mask(package, rec, align, bbox, margin_mm):
    depth = load_plane(package, rec["depth_smoothed"], "<f4")
    conf = load_plane(package, rec["confidence_smoothed"], np.uint8)
    h, w = depth.shape
    (fx, cx), (fy, cy) = al.scale_intrinsics(
        rec["camera_intrinsics"],
        (rec["rgb"]["width"], rec["rgb"]["height"]), (w, h))
    t = rec["camera_transform"]
    rot = tuple(tuple(t[i][j] for j in range(3)) for i in range(3))
    trans = (t[0][3], t[1][3], t[2][3])
    lo = np.array(bbox["min_m"]) - margin_mm / 1000.0
    hi = np.array(bbox["max_m"]) + margin_mm / 1000.0
    valid = (conf >= 1) & np.isfinite(depth) & (depth > 0.05) & (depth < 2.0)
    mask = np.zeros((h, w), dtype=bool)
    ys, xs = np.nonzero(valid)
    for u, v, d in zip(xs.tolist(), ys.tolist(), depth[valid].tolist()):
        p_cam = al.unproject_depth_pixel(u, v, d, fx, fy, cx, cy)
        p_world = al.transform_apply(rot, trans, p_cam)
        p_robot = al.world_to_robot(p_world, align)
        if all(lo[i] <= p_robot[i] <= hi[i] for i in range(3)):
            mask[v, u] = True
    return mask, valid, {"valid_depth_px": int(valid.sum()),
                         "robot_px": int(mask.sum())}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--package", required=True)
    ap.add_argument("--frame", type=int, required=True)
    ap.add_argument("--alignment", required=True)
    bbox_group = ap.add_mutually_exclusive_group(required=True)
    bbox_group.add_argument("--bbox", help="bbox.json from render_views.py")
    bbox_group.add_argument("--reference-bbox", help="recorded reference bbox JSON")
    ap.add_argument("--margin-mm", type=float, default=20.0)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    stem = f"frame_{args.frame:06d}"
    out_dir = Path(args.out_dir)
    stats_path = out_dir / f"{stem}_photo_mask_stats.json"
    stats_path.unlink(missing_ok=True)
    if not math.isfinite(args.margin_mm):
        ap.error("--margin-mm must be finite")

    bbox_path = args.bbox if args.reference_bbox is None else args.reference_bbox
    bbox_source = "model" if args.reference_bbox is None else "reference"
    try:
        bbox = cl.load_reference_bbox(bbox_path)
    except (OSError, ValueError) as exc:
        ap.error(f"{bbox_path}: {exc}")
    align = al.load_alignment(args.alignment)
    rec = frame_record(args.package, args.frame)
    mask, valid, stats = build_mask(args.package, rec, align, bbox,
                                    args.margin_mm)
    os.makedirs(args.out_dir, exist_ok=True)
    photo_mask_path = out_dir / f"{stem}_photo_mask.npy"
    valid_mask_path = out_dir / f"{stem}_valid_mask.npy"
    np.save(photo_mask_path, mask)
    np.save(valid_mask_path, valid)
    Image.fromarray((mask * 255).astype(np.uint8)).save(
        os.path.join(args.out_dir, f"{stem}_photo_mask.png"))
    photo = Image.open(os.path.join(args.package, rec["rgb"]["path"]))
    photo.resize((mask.shape[1], mask.shape[0])).save(
        os.path.join(args.out_dir, f"{stem}_photo.png"))
    stats.update({"frame_index": args.frame, "margin_mm": args.margin_mm,
                  "grid": [int(mask.shape[1]), int(mask.shape[0])],
                  "bbox_source": bbox_source, "bbox_min_m": bbox["min_m"],
                  "bbox_max_m": bbox["max_m"],
                  "photo_mask_sha256": hashlib.sha256(photo_mask_path.read_bytes()).hexdigest(),
                  "valid_mask_sha256": hashlib.sha256(valid_mask_path.read_bytes()).hexdigest()})
    with stats_path.open("w") as f:
        json.dump(stats, f, indent=1)
    print(f"PHOTO_MASK_DONE frame={args.frame} robot_px={stats['robot_px']} "
          f"valid_px={stats['valid_depth_px']}")


if __name__ == "__main__":
    raise SystemExit(main())
