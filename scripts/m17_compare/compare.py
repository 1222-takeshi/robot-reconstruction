#!/usr/bin/env python3
"""Compare rendered silhouettes with the depth-derived photo silhouette.

Per view (all on the 256x192 depth grid):
- whole-robot silhouette IoU against the photo mask.  The photo mask
  is a confidence-filtered, bounding-box-cropped depth mask, so this
  IoU is an overlap measure against that mask, not against the true
  robot outline.  Rendered pixels where the photo has no valid depth
  cannot be judged either way; they are reported separately
  (render_unknown_depth_px) and excluded in iou_judged, whose
  denominator only counts judged pixels.
- centroid offset (px) and bbox size ratio, as image-space
  diagnostics only (they do not bound registration error).
- per-part indicators from the visible-part ID pass: coverage =
  |photo n visible_part| / |visible_part| (silhouette overlap; it
  does not establish part identity in the photo), render_only_px =
  |visible_part| - |photo n visible_part|, render_only_share =
  that count divided by the frame's total render-only pixels across
  all parts (0.0 when the total is 0), and photo-excess px inside
  the part's dilated visible bbox that no rendered part covers.
- defect list: the largest mismatch regions from an 8x6 grid summary.
  A model_excess cell is attributed to the part whose visible ID
  dominates its render-only pixels; a model_missing cell is left
  unattributed (the photo silhouette alone cannot say which part is
  missing there).

The parts reported are those of --model-variant (base or full). Every
entry in render_log.json must record that variant. Cycles with missing,
legacy, or mismatched render logs must be re-rendered before comparison.

Outputs comparison.json and per-view overlay PNGs (photo darkened;
overlap yellow, photo-only green, render-only red).
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare_logic as cl


def check_render_log(dir_path, variant):
    path = os.path.join(dir_path, "render_log.json")
    message = (f"{path}: renders were produced by an older or different "
               f"pipeline. Re-render the cycle with --model-variant {variant}.")
    try:
        with open(path) as f:
            entries = json.load(f)
    except (FileNotFoundError, ValueError):
        return message
    if not isinstance(entries, list) or not entries or any(
            not isinstance(entry, dict) or entry.get("model_variant") != variant
            for entry in entries):
        return message
    return None


def load_render_mask(path):
    import numpy as np
    from PIL import Image

    img = Image.open(path).convert("L")
    return np.asarray(img) >= 128


def decode_id_pass(path, variant):
    """Visible-part masks from the flat-colour ID render.

    Each channel is quantized with compare_logic.quantize_level and the
    result must equal a part's colour exactly; other pixels belong to
    no part.
    """
    import numpy as np
    from PIL import Image

    rgb = np.asarray(Image.open(path).convert("RGB"))
    lut = np.array([cl.quantize_level(v) for v in range(256)], dtype=np.uint8)
    levels = lut[rgb]
    return {name: np.all(levels == cl.PART_ID_COLORS[name], axis=-1)
            for name in cl.MODEL_VARIANTS[variant]}


def to_grid(mask):
    return [[bool(v) for v in row] for row in mask.tolist()]


def dominant_part_in_cell(part_masks, mismatch, cell, shape, cols=8, rows=6):
    h, w = shape
    r, c = cell
    y0, y1 = r * h // rows, (r + 1) * h // rows
    x0, x1 = c * w // cols, (c + 1) * w // cols
    region = mismatch[y0:y1, x0:x1]
    best, best_n = None, 0
    for name, m in part_masks.items():
        n = int((m[y0:y1, x0:x1] & region).sum())
        if n > best_n:
            best, best_n = name, n
    return best


def compare_view(view_dir, frame_index, variant):
    import numpy as np
    from PIL import Image

    stem = f"frame_{frame_index:06d}"
    photo = np.load(os.path.join(view_dir, f"{stem}_photo_mask.npy"))
    valid = np.load(os.path.join(view_dir, f"{stem}_valid_mask.npy"))
    render = load_render_mask(os.path.join(view_dir, f"{stem}_render_all.png"))
    part_masks = decode_id_pass(
        os.path.join(view_dir, f"{stem}_render_id.png"), variant)
    inter = photo & render
    union = photo | render
    photo_only = photo & ~render
    render_only = render & ~photo
    unknown = render & ~valid
    judged_render_only = render_only & valid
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
    part_counts = {}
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
        visible_px = int(m.sum())
        overlap_px = int((photo & m).sum())
        part_counts[name] = (visible_px, overlap_px)
        parts[name] = {
            "visible_render_px": visible_px,
            "coverage": round(float(overlap_px / visible_px), 4) if visible_px else None,
            "photo_excess_near_part_px": excess,
        }
    render_only_parts = cl.render_only_stats(part_counts)
    for name, stats in render_only_parts.items():
        parts[name].update(stats)
    # Defect ranking uses judged pixels only: render-only pixels with
    # no valid photo depth are reported per cell, never counted as
    # model excess.
    cells = cl.grid_defects(to_grid(photo_only), to_grid(judged_render_only))
    defects = []
    for cell in cells[:5]:
        kind = ("model_excess" if cell["render_only_px"] >= cell["photo_only_px"]
                else "model_missing")
        part = (dominant_part_in_cell(part_masks, judged_render_only,
                                      cell["cell"], photo.shape)
                if kind == "model_excess" else None)
        r, c = cell["cell"]
        hh, ww = photo.shape
        y0, y1 = r * hh // 6, (r + 1) * hh // 6
        x0, x1 = c * ww // 8, (c + 1) * ww // 8
        defects.append({
            "location": cell["location"],
            "cell": cell["cell"],
            "kind": kind,
            "part": part,
            "photo_only_px": cell["photo_only_px"],
            "render_only_px": cell["render_only_px"],
            "render_unknown_depth_px": int(unknown[y0:y1, x0:x1].sum()),
            "mismatch_px": cell["mismatch_px"],
        })
    overlay = np.asarray(Image.open(os.path.join(
        view_dir, f"{stem}_photo.png")).convert("RGB")).astype(np.float32)
    overlay *= 0.45
    overlay[inter] = (200, 180, 0)
    overlay[photo_only] = (0, 200, 0)
    overlay[render_only] = (220, 30, 30)
    overlay[unknown] = (30, 30, 220)
    Image.fromarray(overlay.astype(np.uint8)).save(
        os.path.join(view_dir, f"{stem}_overlay.png"))
    denom_judged = int(photo.sum() + judged_render_only.sum())
    return {
        "frame_index": frame_index,
        "iou": round(float(inter.sum() / union.sum()), 4) if union.sum() else None,
        "iou_judged": round(float(inter.sum() / denom_judged), 4) if denom_judged else None,
        "photo_px": int(photo.sum()),
        "render_px": int(render.sum()),
        "render_unknown_depth_px": int(unknown.sum()),
        "centroid_offset_px": centroid_offset,
        "bbox_ratio_photo_over_render": bbox_ratio,
        "parts": parts,
        "defects": defects,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", required=True, help="cycle output directory")
    ap.add_argument("--selection", required=True)
    ap.add_argument("--model-variant", choices=sorted(cl.MODEL_VARIANTS),
                    default="base")
    ap.add_argument("--require-reference-bbox", action="store_true",
                    help="require reference bbox photo masks with a 20 mm margin")
    args = ap.parse_args()
    error = check_render_log(args.dir, args.model_variant)
    if error:
        ap.error(error)
    with open(args.selection) as f:
        selection = json.load(f)
    if args.require_reference_bbox:
        try:
            reference = cl.load_reference_bbox()
        except (OSError, ValueError) as exc:
            ap.error(f"cannot load reference_bbox.json: {exc}")
        for view in selection["selected"]:
            frame = view["frame_index"]
            stem = f"frame_{frame:06d}"
            path = Path(args.dir) / f"{stem}_photo_mask_stats.json"
            try:
                with open(path, encoding="utf-8") as f:
                    stats = json.load(f)
            except (OSError, ValueError) as exc:
                ap.error(f"frame {frame}: {path}: {exc}")
            mask_hashes = {}
            for name in ("photo_mask", "valid_mask"):
                mask_path = path.with_name(f"{stem}_{name}.npy")
                try:
                    mask_hashes[f"{name}_sha256"] = hashlib.sha256(
                        mask_path.read_bytes()).hexdigest()
                except OSError as exc:
                    ap.error(f"frame {frame}: cannot read {mask_path}: {exc}")
            error = cl.check_reference_stats(
                stats, reference, mask_hashes=mask_hashes, frame_index=frame)
            if error:
                ap.error(f"frame {frame}: {path}: {error}")
    views = [compare_view(args.dir, v["frame_index"], args.model_variant)
             for v in selection["selected"]]
    result = {"model_variant": args.model_variant, "views": views}
    with open(os.path.join(args.dir, "comparison.json"), "w") as f:
        json.dump(result, f, indent=1)
    for v in views:
        print(f"COMPARE frame={v['frame_index']} IoU={v['iou']} "
              f"IoU_judged={v['iou_judged']} photo_px={v['photo_px']} "
              f"render_px={v['render_px']} unknown_px={v['render_unknown_depth_px']} "
              f"centroid_offset={v['centroid_offset_px']}")
    print("COMPARE_DONE")


if __name__ == "__main__":
    raise SystemExit(main())
