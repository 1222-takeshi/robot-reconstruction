#!/usr/bin/env python3
"""Issue #116: robot-mask-restricted SIFT correspondence acquisition (no registration).

Pipeline (precommitted in #116):
accepted human masks -> one 7x7 all-ones binary erosion (effective feature masks)
-> masked SIFT -> all 256 front x back pairs -> F verification (#108 protocol)
-> #110 depth-aware per-view mesh ray mapping + nine-ray stability
-> #112 exact duplicate identity -> distribution summary -> audit packet.

The only intended variable relative to #108/#110 is the SIFT detection mask.
No Sim(3), 3D RANSAC, Umeyama, ICP, alignment, or physical measurement.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import sys
from collections import Counter
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from scripts import diagnose_mapanything_depth_mapping as dmm
from scripts import mapanything_front_back_depthaware_sim3 as r112
from scripts import register_mapanything_front_back as previous

MASK_ROOT = REPO / "results/mapanything/robot-mask-annotation-v1/revision-007"
ACCEPTED_FREEZE_CONTENT_SHA256 = (
    "36173ab57efeccf32ced6bfc845edaa56a2fb1b81a296f30aacacc3cc0c1e421"
)
ACCEPTED_FREEZE_FILE_SHA256 = (
    "32e4d8366c5b1ac10859ca8f865e4c44da9e4f20f82628a30548f6d8efd1d495"
)
ACCEPTANCE_RECORD_SHA256 = (
    "9b4869a21a1d7aa73f1638289017f23be36f793bc77a2cf802b7c25afdd37268"
)
OUTPUT_PARENT = REPO / "results/mapanything/robot-mask-correspondence-v1"
DEFAULT_OUTPUT = OUTPUT_PARENT / "run-v1"
EROSION_KERNEL = 7
AUDIT_LIMIT = 200
AUDIT_SEED = 116
STABLE = "stable_front_visible"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_accepted_masks(
    candidates: dict[str, dict],
) -> dict[tuple[str, str], np.ndarray]:
    """Load the accepted original masks and fail closed on any provenance mismatch."""
    from PIL import Image

    acceptance_path = MASK_ROOT / "mask-acceptance-v1.json"
    if _sha256(acceptance_path) != ACCEPTANCE_RECORD_SHA256:
        raise ValueError("mask acceptance record hash mismatch")
    acceptance = json.loads(acceptance_path.read_text())
    if (
        not acceptance.get("accepted")
        or acceptance.get("freeze_content_sha256") != ACCEPTED_FREEZE_CONTENT_SHA256
    ):
        raise ValueError("revision-007 is not the accepted mask set")
    freeze_path = MASK_ROOT / "mask-freeze-v1.json"
    freeze = json.loads(freeze_path.read_text())
    if freeze["freeze_content_sha256"] != ACCEPTED_FREEZE_CONTENT_SHA256:
        raise ValueError("accepted mask freeze content hash mismatch")
    if _sha256(freeze_path) != ACCEPTED_FREEZE_FILE_SHA256 or (
        acceptance["freeze_file_sha256"] != ACCEPTED_FREEZE_FILE_SHA256
    ):
        raise ValueError("accepted mask freeze file hash mismatch")
    masks = {}
    for entry in freeze["masks"]:
        side, name = entry["side"], entry["source_filename"]
        if name not in candidates[side]["expected_names"]:
            raise ValueError(f"mask for unexpected view: {side}/{name}")
        if entry["source_sha256"] != candidates[side]["processed_image_hashes"][name]:
            raise ValueError(
                f"mask source hash differs from #108 processed image: {side}/{name}"
            )
        path = MASK_ROOT / entry["mask_relative_path"]
        if _sha256(path) != entry["mask_sha256"]:
            raise ValueError(f"accepted mask bytes changed: {side}/{name}")
        array = np.asarray(Image.open(path))
        if (
            array.shape != (518, 294)
            or array.dtype != np.uint8
            or not set(np.unique(array)) <= {0, 255}
        ):
            raise ValueError(f"mask is not 294x518 binary uint8: {side}/{name}")
        masks[(side, name)] = array
    if len(masks) != 32 or Counter(side for side, _ in masks) != {
        "front": 16,
        "back": 16,
    }:
        raise ValueError("expected exactly 16 front and 16 back accepted masks")
    return masks


def erode_effective(mask: np.ndarray, cv2) -> np.ndarray:
    """Precommitted fixed 3-pixel boundary exclusion: one 7x7 all-ones binary erosion."""
    kernel = np.ones((EROSION_KERNEL, EROSION_KERNEL), dtype=np.uint8)
    effective = cv2.erode(mask, kernel, iterations=1)
    if (effective & ~mask).any():
        raise ValueError("effective mask is not a subset of the accepted mask")
    return effective


def extract_masked_features(images, effective, cv2):
    cv2.setNumThreads(1)
    sift = cv2.SIFT_create(**previous.SIFT_SETTINGS)
    features, shapes, stats = {}, {}, {}
    for key in sorted(images):
        image = cv2.imread(str(images[key]), cv2.IMREAD_GRAYSCALE)
        if image is None or image.shape != (518, 294):
            raise ValueError(f"feature image unreadable or wrong shape: {images[key]}")
        mask = effective[key]
        keypoints, descriptors = sift.detectAndCompute(image, mask)
        for kp in keypoints:  # fail closed: every retained centre inside effective mask
            x, y = int(np.floor(kp.pt[0] + 0.5)), int(np.floor(kp.pt[1] + 0.5))
            if not (0 <= x < 294 and 0 <= y < 518) or mask[y, x] == 0:
                raise RuntimeError(
                    f"keypoint centre outside effective mask: {key} {kp.pt}"
                )
        features[key] = (keypoints, descriptors)
        shapes[key] = (image.shape[1], image.shape[0])
        stats[f"{key[0]}/{key[1]}"] = {
            "keypoint_count": len(keypoints),
            "effective_mask_foreground_px": int((mask > 0).sum()),
        }
    return features, shapes, stats


def unmasked_sanity_check(images, effective, feature_stats, cv2) -> dict:
    """Unmasked SIFT keypoints whose centre lies in the effective mask must equal the masked count."""
    cv2.setNumThreads(1)
    sift = cv2.SIFT_create(**previous.SIFT_SETTINGS)
    totals = {"front": [0, 0, 0], "back": [0, 0, 0]}
    for key in sorted(images):
        image = cv2.imread(str(images[key]), cv2.IMREAD_GRAYSCALE)
        keypoints = sift.detect(image, None)
        inside = sum(
            effective[key][int(np.floor(k.pt[1] + 0.5)), int(np.floor(k.pt[0] + 0.5))]
            > 0
            for k in keypoints
        )
        masked = feature_stats[f"{key[0]}/{key[1]}"]["keypoint_count"]
        if inside != masked:
            raise RuntimeError(f"masked/unmasked keypoint count mismatch: {key}")
        totals[key[0]][0] += len(keypoints)
        totals[key[0]][1] += int(inside)
        totals[key[0]][2] += masked
    return {
        side: {
            "unmasked_keypoints": v[0],
            "unmasked_keypoints_inside_effective_mask": v[1],
            "masked_keypoints": v[2],
        }
        for side, v in totals.items()
    }


def decide_outcome(analysis: dict) -> dict:
    """Apply the precommitted #116 outcome rules that do not need the visual audit."""
    if analysis["verified_f_group_count"] == 0 and analysis["bilateral_mappings"] == 0:
        return {"outcome": "C", "audit_required": False}
    front = analysis["front_spatial_support"].get("occupied_8cube_cells", 0)
    back = analysis["back_spatial_support"].get("occupied_8cube_cells", 0)
    quantitative_a = (
        analysis["deduplicated_stable_rows"] >= 8
        and analysis["deduplicated_pair_group_count"] >= 3
        and analysis["distinct_front_views"] >= 3
        and analysis["distinct_back_views"] >= 3
        and (analysis["largest_group_fraction"] or 1.0) <= 0.5
        and front >= 3
        and back >= 3
    )
    if not quantitative_a:
        return {
            "outcome": "B",
            "audit_required": analysis["deduplicated_stable_rows"] > 0,
        }
    return {"outcome": "A_OR_B_PENDING_AUDIT", "audit_required": True}


def match_all_pairs(candidates, features, shapes, cv2):
    front_names = sorted(candidates["front"]["expected_names"])
    back_names = sorted(candidates["back"]["expected_names"])
    pair_records, match_rows = [], []
    for front_name in front_names:
        for back_name in back_names:
            group = f"{front_name}|{back_name}"
            fk, fd = features[("front", front_name)]
            bk, bd = features[("back", back_name)]
            record, inliers = previous._verify_pair(
                cv2,
                group,
                fk,
                fd,
                shapes[("front", front_name)],
                bk,
                bd,
                shapes[("back", back_name)],
            )
            record["front_feature_count"] = len(fk)
            record["back_feature_count"] = len(bk)
            pair_records.append(record)
            if record["status"] != "verified":
                continue
            for ordinal, (fi, bi) in enumerate(inliers):
                match_rows.append(
                    {
                        "match_id": f"{group}#{ordinal:03d}",
                        "pair_group": group,
                        "front_filename": front_name,
                        "back_filename": back_name,
                        "front_keypoint_index": int(fi),
                        "back_keypoint_index": int(bi),
                        "front_feature": dmm._feature_metadata(fk[fi]),
                        "back_feature": dmm._feature_metadata(bk[bi]),
                        "front_xy": [float(v) for v in fk[fi].pt],
                        "back_xy": [float(v) for v in bk[bi].pt],
                    }
                )
    if len(pair_records) != 256 or len({r["pair_group"] for r in pair_records}) != 256:
        raise RuntimeError("all 256 front x back pairs must be enumerated exactly once")
    return pair_records, match_rows


def image_plane_coverage(points: list[list[float]]) -> dict:
    if not points:
        return {"grid_occupancy_4x4": 0}
    grid = np.clip(
        np.floor(np.asarray(points) / np.array([294, 518]) * 4).astype(int), 0, 3
    )
    return {"grid_occupancy_4x4": len({(int(x), int(y)) for x, y in grid})}


def summarize(match_rows, mapped, pair_records) -> dict:
    rows = []
    for row in match_rows:
        front, back = mapped["front"][row["match_id"]], mapped["back"][row["match_id"]]
        rows.append(
            {
                **{
                    k: row[k]
                    for k in (
                        "match_id",
                        "pair_group",
                        "front_filename",
                        "back_filename",
                        "front_xy",
                        "back_xy",
                    )
                },
                "front_hit": bool(front["mapping_success"]),
                "back_hit": bool(back["mapping_success"]),
                "bilateral": bool(front["mapping_success"] and back["mapping_success"]),
                "stable_bilateral": bool(
                    front["mapping_success"]
                    and back["mapping_success"]
                    and front["local_pixel_stability"]["status"] == STABLE
                    and back["local_pixel_stability"]["status"] == STABLE
                ),
                "front_stability_status": front["local_pixel_stability"]["status"],
                "back_stability_status": back["local_pixel_stability"]["status"],
                "front_xyz": front.get("mapped_point_candidate_world")
                if front["mapping_success"]
                else None,
                "back_xyz": back.get("mapped_point_candidate_world")
                if back["mapping_success"]
                else None,
            }
        )
    stable = [dict(r) for r in rows if r["stable_bilateral"]]
    dedup, dup_report = r112.select_exact_duplicate_representatives(stable)
    groups = Counter(r["pair_group"] for r in dedup)
    verified = [r for r in pair_records if r["status"] == "verified"]
    status_counts = Counter(r["status"] for r in pair_records)
    return {
        "pairs_enumerated": len(pair_records),
        "pair_status_counts": dict(sorted(status_counts.items())),
        "raw_knn_query_count_total": sum(
            int(r["raw_knn_query_count"]) for r in pair_records
        ),
        "mutual_ratio_match_count_total": sum(
            int(r["mutual_ratio_match_count"]) for r in pair_records
        ),
        "fundamental_model_inlier_count_total": sum(
            int(r["fundamental_model_inlier_count"]) for r in pair_records
        ),
        "verified_f_group_count": len(verified),
        "verified_f_inlier_matches": len(match_rows),
        "front_ray_hits": sum(r["front_hit"] for r in rows),
        "back_ray_hits": sum(r["back_hit"] for r in rows),
        "bilateral_mappings": sum(r["bilateral"] for r in rows),
        "locally_stable_bilateral_mappings": len(stable),
        "deduplication": dup_report,
        "deduplicated_stable_rows": len(dedup),
        "deduplicated_pair_group_count": len(groups),
        "deduplicated_rows_by_pair_group": dict(sorted(groups.items())),
        "largest_group_fraction": (max(groups.values()) / len(dedup))
        if dedup
        else None,
        "distinct_front_views": len({r["front_filename"] for r in dedup}),
        "distinct_back_views": len({r["back_filename"] for r in dedup}),
        "front_spatial_support": r112._spatial_support(
            np.asarray([r["front_xyz"] for r in dedup], dtype=float).reshape(-1, 3)
        ),
        "back_spatial_support": r112._spatial_support(
            np.asarray([r["back_xyz"] for r in dedup], dtype=float).reshape(-1, 3)
        ),
        "front_image_plane_coverage": image_plane_coverage(
            [r["front_xy"] for r in dedup]
        ),
        "back_image_plane_coverage": image_plane_coverage(
            [r["back_xy"] for r in dedup]
        ),
        "rows": rows,
        "deduplicated_stable": dedup,
    }


def build_audit_packet(dedup: list[dict], candidates, output_root: Path) -> list[dict]:
    """Full-image overlays for every stable bilateral row (<=200) or a seed-116 sample of 200."""
    from PIL import Image, ImageDraw

    rows = sorted(dedup, key=lambda r: (r["pair_group"], r["match_id"]))
    if len(rows) > AUDIT_LIMIT:
        rows = sorted(
            random.Random(AUDIT_SEED).sample(rows, AUDIT_LIMIT),
            key=lambda r: (r["pair_group"], r["match_id"]),
        )
    out = output_root / "audit-panels"
    out.mkdir(parents=True, exist_ok=True)
    index = []
    for i, row in enumerate(rows):
        audit_id = f"M{i + 1:03d}"
        tiles = []
        for side in ("front", "back"):
            image = Image.open(
                candidates[side]["output_image_dir"] / row[f"{side}_filename"]
            ).convert("RGB")
            x, y = row[f"{side}_xy"]
            full = image.copy()
            d = ImageDraw.Draw(full)
            d.ellipse((x - 6, y - 6, x + 6, y + 6), outline=(255, 0, 255), width=2)
            d.line((x - 10, y, x + 10, y), fill=(255, 0, 255))
            d.line((x, y - 10, x, y + 10), fill=(255, 0, 255))
            box = (
                max(0, int(x) - 24),
                max(0, int(y) - 24),
                min(294, int(x) + 25),
                min(518, int(y) + 25),
            )
            crop = image.crop(box).resize(
                ((box[2] - box[0]) * 5, (box[3] - box[1]) * 5), Image.Resampling.NEAREST
            )
            cd = ImageDraw.Draw(crop)
            cx, cy = (x - box[0]) * 5, (y - box[1]) * 5
            cd.ellipse((cx - 8, cy - 8, cx + 8, cy + 8), outline=(255, 0, 255), width=2)
            tiles.append((side, full, crop))
        width = sum(t[1].width + t[2].width + 20 for t in tiles)
        panel = Image.new("RGB", (width, 518 + 24), "white")
        xo = 0
        for side, full, crop in tiles:
            panel.paste(full, (xo, 24))
            xo += full.width + 5
            panel.paste(crop, (xo, 24))
            xo += crop.width + 15
        ImageDraw.Draw(panel).text(
            (4, 6),
            f"{audit_id}  front {row['front_filename']} | back {row['back_filename']}  (features only; no geometry shown)",
            fill="black",
        )
        path = out / f"{audit_id}.png"
        panel.save(path, format="PNG", optimize=False)
        index.append(
            {
                "audit_id": audit_id,
                "match_id": row["match_id"],
                "pair_group": row["pair_group"],
                "panel": f"audit-panels/{audit_id}.png",
            }
        )
    return index


def run(output_root: Path) -> dict:
    import cv2
    import pycolmap
    from PIL import Image

    if cv2.__version__ != "4.10.0":
        raise RuntimeError(f"requires OpenCV 4.10.0, got {cv2.__version__}")
    if output_root.exists():
        raise FileExistsError(f"refusing to overwrite: {output_root}")
    if not output_root.resolve().is_relative_to(OUTPUT_PARENT.resolve()):
        raise ValueError(
            "outputs must stay under results/mapanything/robot-mask-correspondence-v1"
        )
    candidates = (
        dmm._source_candidates()
    )  # verifies 32 processed-image hashes against #108 precommit
    before = dmm._protected_snapshot(candidates)
    masks = load_accepted_masks(candidates)
    output_root.mkdir(parents=True)

    effective, mask_report = {}, {}
    (output_root / "effective-masks/front").mkdir(parents=True)
    (output_root / "effective-masks/back").mkdir(parents=True)
    for key, mask in sorted(masks.items()):
        eff = erode_effective(mask, cv2)
        if not eff.any():
            raise RuntimeError(f"effective mask empty after erosion: {key}")
        path = (
            output_root
            / "effective-masks"
            / key[0]
            / f"{Path(key[1]).stem}.effective-mask.png"
        )
        Image.fromarray(eff, mode="L").save(path, format="PNG", optimize=False)
        effective[key] = eff
        mask_report[f"{key[0]}/{key[1]}"] = {
            "accepted_mask_foreground_px": int((mask > 0).sum()),
            "effective_mask_foreground_px": int((eff > 0).sum()),
            "effective_subset_of_accepted": True,
            "effective_mask_sha256": _sha256(path),
        }
    precommit = {
        "issue": 116,
        "accepted_mask_freeze_content_sha256": ACCEPTED_FREEZE_CONTENT_SHA256,
        "erosion": {
            "operation": "cv2.erode",
            "kernel": "7x7 all-ones uint8",
            "iterations": 1,
            "border": "OpenCV default",
        },
        "sift_settings": previous.SIFT_SETTINGS,
        "ratio_test": previous.RATIO_TEST,
        "f_ransac": {
            "method": "USAC_MAGSAC",
            "threshold_px": previous.F_RANSAC_THRESHOLD_PX,
            "confidence": previous.F_RANSAC_CONFIDENCE,
            "max_iters": previous.F_RANSAC_MAX_ITERATIONS,
            "min_mutual": 8,
            "verified_min_inliers": 8,
        },
        "opencv_version": cv2.__version__,
        "opencv_threads": 1,
        "depth_mapping_method": "approximate_depth_aware_per_view_mesh_ray_intersection (#110 functions reused)",
        "dedup_identity": "#112 select_exact_duplicate_representatives",
        "audit": {"limit": AUDIT_LIMIT, "seed": AUDIT_SEED},
        "source_hashes_before": before,
        "effective_masks": mask_report,
        "sim3_estimated": False,
    }
    dmm._json_dump(output_root / "precommit.json", dmm._json_safe(precommit))

    images = {
        (side, name): candidates[side]["output_image_dir"] / name
        for side in ("front", "back")
        for name in sorted(candidates[side]["expected_names"])
    }
    features, shapes, feature_stats = extract_masked_features(images, effective, cv2)
    sanity = unmasked_sanity_check(images, effective, feature_stats, cv2)
    pair_records, match_rows = match_all_pairs(candidates, features, shapes, cv2)
    dmm._json_dump(
        output_root / "matching-evidence.json",
        dmm._json_safe(
            {
                "feature_stats": feature_stats,
                "pair_records": pair_records,
                "matches": match_rows,
            }
        ),
    )

    mapped = {"front": {}, "back": {}}
    semantics = None
    if match_rows:
        views, semantics = dmm._load_view_runtimes(candidates, pycolmap)
        for side in ("front", "back"):
            mapped[side] = dmm._map_candidate_side(
                side, match_rows, candidates, views, semantics, output_root
            )
    analysis = summarize(match_rows, mapped, pair_records)
    analysis["feature_stats"] = feature_stats
    analysis["audit_index"] = build_audit_packet(
        analysis["deduplicated_stable"], candidates, output_root
    )
    dmm._json_dump(
        output_root / "correspondence-analysis.json", dmm._json_safe(analysis)
    )
    dmm._json_dump(output_root / "depth-mapping-records.json", dmm._json_safe(mapped))

    after = dmm._protected_snapshot(candidates)
    if after != before:
        raise RuntimeError("protected source evidence changed during run")
    decision = decide_outcome(analysis)
    report = {
        "issue": 116,
        "status": (
            "completed_pending_object_membership_audit"
            if decision["audit_required"]
            else f"completed_outcome_{decision['outcome']}"
        ),
        "outcome": decision,
        "mask_handling_sanity_check": sanity,
        "source_hashes_unchanged": True,
        "sim3_estimated": False,
        "registration_performed": False,
        **{
            k: v
            for k, v in analysis.items()
            if k not in ("rows", "deduplicated_stable", "feature_stats", "audit_index")
        },
        "audit_panel_count": len(analysis["audit_index"]),
    }
    dmm._json_dump(output_root / "report.json", dmm._json_safe(report))
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    print(json.dumps(dmm._json_safe(run(args.output_dir)), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
