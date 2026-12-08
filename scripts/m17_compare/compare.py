#!/usr/bin/env python3
"""Compare rendered silhouettes with the depth-derived photo silhouette.

Per view (all on the 256x192 depth grid):
- whole-robot silhouette IoU, photo/render pixel counts
- alignment residual indicators: centroid offset (px) between the two
  masks and the ratio of their bbox widths/heights
- per-part indicators: coverage = |photo n render_part| / |render_part|
  (how much of the rendered part the photo silhouette confirms) and
  photo-excess px inside the part's dilated render bbox that no
  rendered part covers
- defect list: the largest mismatch regions from an 8x6 grid summary
  (compare_logic.grid_defects), each tagged with the dominant rendered
  part in the cell and a kind: model_excess (rendered but not in the
  photo silhouette) or model_missing (in the photo silhouette but not
  rendered)

Outputs comparison.json and per-view overlay PNGs (photo darkened;
overlap yellow, photo-only green, render-only red).
"""
import argparse
import json
import os
import sys

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_logic as cl

PARTS = ("BasePlate", "Tire_Left", "Tire_Right", "Axle")


def load_render_mask(path):
    img = Image.open(path).convert("L")
    return np.asarray(img) >= 128


def to_grid(mask):
    return [[bool(v) for v in row] for row in mask.tolist()]


def part_in_cell(part_masks, cell, shape, cols=8, rows=6):
    h, w = shape
    r, c = cell
    y0, y1 = r * h // rows, (r + 1) * h // rows
    x0, x1 = c * w // cols, (c + 1) * w // cols
    best, best_n = None, 0
    for name, m in part_masks.items():
        n = int(m[y0:y1, x0:x1].sum())
        if n > best_n:
            best, best_n = name, n
    return best


def compare_view(view_dir, frame_index):
    stem = f"frame_{frame_index:06d}"
    photo = np.load(os.path.join(view_dir, f"{stem}_photo_mask.npy"))
    render = load_render_mask(os.path.join(view_dir, f"{stem}_render_all.png"))
    part_masks = {p: load_render_mask(os.path.join(
        view_dir, f"{stem}_render_{p}.png")) for p in PARTS}
    inter = photo & render
    union = photo | render
    photo_only = photo & ~render
    render_only = render & ~photo
    ps, rs = cl.mask_stats(to_grid(photo)), cl.mask_stats(to_grid(render))
    centroid_offset = None
    if ps["centroid"] and rs["centroid"]:
        centroid_offset = [round(ps["centroid"][0] - rs["centroid"][0], 2),
                           round(ps["centroid"][1] - rs["centroid"][1], 2)]
    bbox_ratio = None
    if ps["bbox"] and rs["bbox"]:
        pw = ps["bbox"][2] - ps["bbox"][0] + 1
        ph = ps["bbox"][3] - ps["bbox"][1] + 1
        rw = rs["bbox"][2] - rs["bbox"][0] + 1
        rh = rs["bbox"][3] - rs["bbox"][1] + 1
        bbox_ratio = [round(pw / rw, 3), round(ph / rh, 3)]
    parts = {}
    for name, m in part_masks.items():
        ys, xs = np.nonzero(m)
        excess = 0
        if len(xs):
            pad_x = max(2, int(0.15 * (xs.max() - xs.min() + 1)))
            pad_y = max(2, int(0.15 * (ys.max() - ys.min() + 1)))
            x0 = max(0, xs.min() - pad_x)
            x1 = min(m.shape[1], xs.max() + pad_x + 1)
            y0 = max(0, ys.min() - pad_y)
            y1 = min(m.shape[0], ys.max() + pad_y + 1)
            excess = int((photo_only[y0:y1, x0:x1]).sum())
        parts[name] = {
            "render_px": int(m.sum()),
            "coverage": round(float((photo & m).sum() / m.sum()), 4) if m.sum() else None,
            "photo_excess_near_part_px": excess,
        }
    cells = cl.grid_defects(to_grid(photo_only), to_grid(render_only))
    defects = []
    for cell in cells[:5]:
        kind = ("model_excess" if cell["render_only_px"] >= cell["photo_only_px"]
                else "model_missing")
        defects.append({
            "location": cell["location"],
            "cell": cell["cell"],
            "kind": kind,
            "part": part_in_cell(part_masks, cell["cell"], photo.shape),
            "photo_only_px": cell["photo_only_px"],
            "render_only_px": cell["render_only_px"],
            "mismatch_px": cell["mismatch_px"],
        })
    overlay = np.asarray(Image.open(os.path.join(
        view_dir, f"{stem}_photo.png")).convert("RGB")).astype(np.float32)
    overlay *= 0.45
    overlay[inter] = (200, 180, 0)
    overlay[photo_only] = (0, 200, 0)
    overlay[render_only] = (220, 30, 30)
    Image.fromarray(overlay.astype(np.uint8)).save(
        os.path.join(view_dir, f"{stem}_overlay.png"))
    return {
        "frame_index": frame_index,
        "iou": round(float(inter.sum() / union.sum()), 4) if union.sum() else None,
        "photo_px": int(photo.sum()),
        "render_px": int(render.sum()),
        "centroid_offset_px": centroid_offset,
        "bbox_ratio_photo_over_render": bbox_ratio,
        "parts": parts,
        "defects": defects,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", required=True, help="cycle output directory")
    ap.add_argument("--selection", required=True)
    args = ap.parse_args()
    with open(args.selection) as f:
        selection = json.load(f)
    views = [compare_view(args.dir, v["frame_index"])
             for v in selection["selected"]]
    result = {"views": views}
    with open(os.path.join(args.dir, "comparison.json"), "w") as f:
        json.dump(result, f, indent=1)
    for v in views:
        print(f"COMPARE frame={v['frame_index']} IoU={v['iou']} "
              f"photo_px={v['photo_px']} render_px={v['render_px']} "
              f"centroid_offset={v['centroid_offset_px']}")
    print("COMPARE_DONE")


if __name__ == "__main__":
    raise SystemExit(main())
