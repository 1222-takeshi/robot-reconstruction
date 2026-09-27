#!/usr/bin/env python3
"""Build a blind image packet, freeze labels, then join #112 evidence."""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import statistics
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

REPO = Path(__file__).resolve().parents[1]
SOURCE_MANIFEST = REPO / "configs/mapanything-front-back-depth-correspondences-v1.json"
EXPECTED_SOURCE_SHA256 = (
    "6aae88764ecd0534523003077807c4d527433cb1c5094698df9f51f7b81574df"
)
PREFIT_AUDIT = (
    REPO
    / "results/mapanything/front-back-registration-depthaware-v1/background-audit/background-audit.json"
)
EXPECTED_PREFIT_AUDIT_SHA256 = (
    "8d1fe314d229a8a7b362e809eebe2b8850c6437b2656881b58a424e3f839cc83"
)
MAIN_IMAGE_DIR = (
    REPO
    / "results/mapanything/main-front/gpu-run-v1/candidate-16-remediation-002-output/images"
)
BACK_IMAGE_DIR = REPO / "results/mapanything/backside/gpu-run-v1/run-001-output/images"
POSTFIT_ANALYSIS = (
    REPO
    / "results/mapanything/front-back-registration-depthaware-v1/depthaware-sim3-analysis.json"
)
POSTFIT_SUPPORT_AUDIT = (
    REPO
    / "results/mapanything/front-back-registration-depthaware-v1/postfit-support-audit.json"
)
OUTPUT_ROOT = REPO / "results/mapanything/front-back-object-audit-v1"
PACKET_ROOT = OUTPUT_ROOT / "blind-packet"
KEY_PATH = OUTPUT_ROOT / "coordinator-only/blind-id-map.json"
FREEZE_PATH = OUTPUT_ROOT / "annotation-freeze.json"
FINAL_MANIFEST = REPO / "configs/mapanything-front-back-object-audit-v1.json"

SEED = 114
EXPECTED_BILATERAL = 96
EXPECTED_STABLE = 92
EXPECTED_SECONDARY = 4
EXPECTED_ESTIMATOR = 77
EXPECTED_DUPLICATES = 15
SOURCE_IMAGE_SIZE = (294, 518)
PANEL_SCALE = 2
SIDE_LABELS = {
    "ROBOT_RIGID",
    "BACKGROUND_STATIC",
    "BOUNDARY_OR_OCCLUSION",
    "UNCERTAIN",
}
BACKGROUND_CONTEXTS = {
    "green_work_mat_grid",
    "other_static_background",
    "unclear",
    "not_applicable",
}
PAIR_LABELS = {
    "ROBOT_ROBOT",
    "BACKGROUND_BACKGROUND",
    "MIXED",
    "AMBIGUOUS",
}
COMPACT_SIDE_LABELS = {
    "R": "ROBOT_RIGID",
    "S": "BACKGROUND_STATIC",
    "G": "BACKGROUND_STATIC",
    "O": "BOUNDARY_OR_OCCLUSION",
    "U": "UNCERTAIN",
}
COMPACT_SIDE_CONTEXTS = {
    "R": "not_applicable",
    "S": "green_work_mat_grid",
    "G": "green_work_mat_grid",
    "O": "not_applicable",
    "U": "not_applicable",
}
REVIEWER_COUNT = 3


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_json_bytes(value: Any) -> bytes:
    return (
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        + "\n"
    ).encode("utf-8")


def canonical_json_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def _read_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise TypeError(f"expected JSON object: {path}")
    return value


def _stable_rows(manifest: dict) -> list[dict]:
    rows = manifest.get("correspondences")
    if not isinstance(rows, list):
        raise TypeError("frozen correspondence manifest has no row list")
    bilateral = [row for row in rows if row.get("bilateral_mapping") is True]
    stable = [row for row in bilateral if row.get("primary_stable_bilateral") is True]
    unstable = [
        row for row in bilateral if row.get("primary_stable_bilateral") is not True
    ]
    if (len(bilateral), len(stable), len(unstable)) != (
        EXPECTED_BILATERAL,
        EXPECTED_STABLE,
        EXPECTED_SECONDARY,
    ):
        raise ValueError("frozen 96/92/4 bilateral mapping counts differ")
    ids = [row.get("match_id") for row in stable]
    if any(not isinstance(value, str) or not value for value in ids):
        raise ValueError("stable rows must have nonempty match IDs")
    if len(ids) != len(set(ids)):
        raise ValueError("stable rows contain duplicate match IDs")
    return stable


def duplicate_representative_map(rows: list[dict]) -> tuple[dict[str, str], set[str]]:
    """Reproduce #112's rounded-pair key and lexicographic representative rule."""
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        groups[_point_pair_key(row)].append(row)
    mapping = {}
    representatives = set()
    for members in groups.values():
        representative = min(
            members, key=lambda row: (row["pair_group"], row["match_id"])
        )
        representatives.add(representative["match_id"])
        for row in members:
            mapping[row["match_id"]] = representative["match_id"]
    return mapping, representatives


def saved_and_threshold_count_record(saved_count: int, threshold_count: int) -> dict:
    """Keep #112's returned mask and final-transform rescore counts distinct."""
    return {
        "saved_ransac_mask_count": int(saved_count),
        "final_transform_threshold_support_count": int(threshold_count),
        "threshold_minus_saved_mask_count": int(threshold_count) - int(saved_count),
    }


def _image_record(row: dict, side: str) -> dict:
    value = row.get(side)
    if not isinstance(value, dict):
        raise TypeError(f"missing {side} observation")
    name = value.get("image_filename")
    xy = value.get("feature_xy_px")
    digest = value.get("processed_image_sha256")
    size = value.get("image_size_width_height")
    if not isinstance(name, str) or not name or Path(name).name != name:
        raise ValueError(f"invalid {side} image filename")
    if (
        not isinstance(xy, list)
        or len(xy) != 2
        or any(not isinstance(coord, (int, float)) for coord in xy)
    ):
        raise ValueError(f"invalid exact {side} feature coordinates")
    if size != list(SOURCE_IMAGE_SIZE):
        raise ValueError(f"unexpected {side} processed image dimensions")
    if not isinstance(digest, str) or len(digest) != 64:
        raise ValueError(f"missing {side} processed image SHA-256")
    return {"filename": name, "xy": [float(xy[0]), float(xy[1])], "sha256": digest}


def _overlay_full_image(path: Path, feature_xy: list[float]) -> Image.Image:
    with Image.open(path) as source:
        if source.size != SOURCE_IMAGE_SIZE:
            raise ValueError(f"processed image dimensions differ: {path.name}")
        image = source.convert("RGB").resize(
            (SOURCE_IMAGE_SIZE[0] * PANEL_SCALE, SOURCE_IMAGE_SIZE[1] * PANEL_SCALE),
            resample=Image.Resampling.NEAREST,
        )
    x = feature_xy[0] * PANEL_SCALE
    y = feature_xy[1] * PANEL_SCALE
    draw = ImageDraw.Draw(image)
    radius = 11
    draw.ellipse(
        (x - radius - 2, y - radius - 2, x + radius + 2, y + radius + 2),
        outline=(0, 0, 0),
        width=5,
    )
    draw.ellipse(
        (x - radius, y - radius, x + radius, y + radius),
        outline=(255, 40, 210),
        width=3,
    )
    draw.line((x - 17, y, x + 17, y), fill=(0, 0, 0), width=5)
    draw.line((x, y - 17, x, y + 17), fill=(0, 0, 0), width=5)
    draw.line((x - 17, y, x + 17, y), fill=(255, 255, 255), width=2)
    draw.line((x, y - 17, x, y + 17), fill=(255, 255, 255), width=2)
    draw.ellipse((x - 2, y - 2, x + 2, y + 2), fill=(255, 40, 210))
    return image


def _render_panel(
    blind_id: str,
    a_path: Path,
    a_xy: list[float],
    b_path: Path,
    b_xy: list[float],
) -> Image.Image:
    a_image = _overlay_full_image(a_path, a_xy)
    b_image = _overlay_full_image(b_path, b_xy)
    header = 42
    gutter = 18
    canvas = Image.new(
        "RGB",
        (a_image.width + b_image.width + gutter, a_image.height + header),
        (245, 245, 245),
    )
    draw = ImageDraw.Draw(canvas)
    font = ImageFont.load_default()
    draw.text((8, 12), f"Blind case {blind_id} — Image A", fill=(20, 20, 20), font=font)
    draw.text((a_image.width + gutter + 8, 12), "Image B", fill=(20, 20, 20), font=font)
    canvas.paste(a_image, (0, header))
    canvas.paste(b_image, (a_image.width + gutter, header))
    return canvas


def _write_contact_sheets(packet_root: Path, entries: list[dict]) -> list[dict]:
    sheet_dir = packet_root / "review-sheets"
    sheet_dir.mkdir(parents=True, exist_ok=True)
    sheet_entries = []
    chunk_size = 4
    for offset in range(0, len(entries), chunk_size):
        chunk = entries[offset : offset + chunk_size]
        panels = [
            Image.open(packet_root / item["panel_file"]).convert("RGB")
            for item in chunk
        ]
        width = max(image.width for image in panels)
        height = max(image.height for image in panels)
        sheet = Image.new("RGB", (width * 2, height * 2), (225, 225, 225))
        for index, image in enumerate(panels):
            sheet.paste(image, ((index % 2) * width, (index // 2) * height))
            image.close()
        name = f"sheet-{offset // chunk_size + 1:02d}.png"
        path = sheet_dir / name
        sheet.save(path, format="PNG", optimize=False)
        sheet_entries.append(
            {
                "sheet_file": f"review-sheets/{name}",
                "sha256": sha256_file(path),
                "blind_ids": [item["blind_id"] for item in chunk],
            }
        )
    return sheet_entries


def prepare_blind_packet(
    *,
    manifest_path: Path = SOURCE_MANIFEST,
    packet_root: Path = PACKET_ROOT,
    key_path: Path = KEY_PATH,
    front_image_dir: Path = MAIN_IMAGE_DIR,
    back_image_dir: Path = BACK_IMAGE_DIR,
    prefit_audit_path: Path = PREFIT_AUDIT,
    expected_sha256: str = EXPECTED_SOURCE_SHA256,
) -> dict:
    actual_hash = sha256_file(manifest_path)
    if actual_hash != expected_sha256:
        raise ValueError("frozen correspondence manifest SHA-256 gate failed")
    if sha256_file(prefit_audit_path) != EXPECTED_PREFIT_AUDIT_SHA256:
        raise ValueError("#110 pre-fit image-only audit SHA-256 gate failed")
    if packet_root.exists() or key_path.exists():
        raise FileExistsError("refusing to overwrite an existing blind packet or key")
    manifest = _read_json(manifest_path)
    prefit_reference = manifest.get("pre_fit_image_only_background_audit", {})
    if prefit_reference.get("sha256") != EXPECTED_PREFIT_AUDIT_SHA256:
        raise ValueError(
            "manifest does not reference the expected pre-fit image-only audit"
        )
    rows = sorted(_stable_rows(manifest), key=lambda row: row["match_id"])

    rng = random.Random(SEED)
    rng.shuffle(rows)
    packet_root.mkdir(parents=True, exist_ok=False)
    (packet_root / "panels").mkdir()
    key_path.parent.mkdir(parents=True, exist_ok=True)
    entries = []
    key_entries = []
    image_hash_cache: dict[tuple[str, str], str] = {}
    for index, row in enumerate(rows, start=1):
        blind_id = f"B{index:03d}"
        front = _image_record(row, "front")
        back = _image_record(row, "back")
        front_path = front_image_dir / front["filename"]
        back_path = back_image_dir / back["filename"]
        for role, path, record in (
            ("front", front_path, front),
            ("back", back_path, back),
        ):
            cache_key = (role, record["filename"])
            if cache_key not in image_hash_cache:
                image_hash_cache[cache_key] = sha256_file(path)
            actual_image_hash = image_hash_cache[cache_key]
            if actual_image_hash != record["sha256"]:
                raise ValueError(
                    f"{role} processed image hash mismatch: {record['filename']}"
                )
        front_first = bool(rng.getrandbits(1))
        a_record, b_record = (front, back) if front_first else (back, front)
        a_path, b_path = (
            (front_path, back_path) if front_first else (back_path, front_path)
        )
        panel = _render_panel(blind_id, a_path, a_record["xy"], b_path, b_record["xy"])
        panel_name = f"{blind_id}.png"
        panel_path = packet_root / "panels" / panel_name
        panel.save(panel_path, format="PNG", optimize=False)
        entries.append(
            {
                "blind_id": blind_id,
                "panel_file": f"panels/{panel_name}",
                "panel_sha256": sha256_file(panel_path),
                "panel_width_height": list(panel.size),
            }
        )
        key_entries.append(
            {
                "blind_id": blind_id,
                "match_id": row["match_id"],
                "image_a_is_front": front_first,
                "front_feature_xy_px": front["xy"],
                "back_feature_xy_px": back["xy"],
                "front_image_sha256": front["sha256"],
                "back_image_sha256": back["sha256"],
            }
        )
    sheet_entries = _write_contact_sheets(packet_root, entries)
    packet_manifest = {
        "schema_version": 1,
        "purpose": "blind visual feature-context review",
        "seed": SEED,
        "source_manifest_sha256": actual_hash,
        "stable_observation_count": EXPECTED_STABLE,
        "entries": entries,
        "review_sheets": sheet_entries,
    }
    manifest_path_out = packet_root / "packet-manifest.json"
    manifest_path_out.write_bytes(canonical_json_bytes(packet_manifest))
    key = {
        "schema_version": 1,
        "seed": SEED,
        "source_manifest_sha256": actual_hash,
        "entries": key_entries,
    }
    key_path.write_bytes(canonical_json_bytes(key))
    template_cases = [
        {
            "blind_id": item["blind_id"],
            "A_label": None,
            "B_label": None,
            "A_background_context": "not_applicable",
            "B_background_context": "not_applicable",
            "A_visual_note": "",
            "B_visual_note": "",
        }
        for item in entries
    ]
    for reviewer in range(1, REVIEWER_COUNT + 1):
        reviewer_dir = packet_root.parent / f"reviewer-{reviewer:02d}"
        reviewer_dir.mkdir(parents=True, exist_ok=True)
        template = {
            "reviewer_id": f"reviewer-{reviewer:02d}",
            "instructions": "Annotate A and B independently from each full image; do not infer one side from its paired image. Allowed labels only: ROBOT_RIGID, BACKGROUND_STATIC, BOUNDARY_OR_OCCLUSION, UNCERTAIN. If a side is BACKGROUND_STATIC, set its background_context to green_work_mat_grid, other_static_background, or unclear. For all other side labels use not_applicable. The context field is descriptive only and is not another side label. Preserve a short visual_note if helpful.",
            "cases": template_cases,
        }
        (reviewer_dir / "annotation-template.json").write_bytes(
            canonical_json_bytes(template)
        )
    return {
        "packet_manifest": manifest_path_out,
        "packet_sha256": sha256_file(manifest_path_out),
        "blind_id_key": key_path,
        "entry_count": len(entries),
        "review_sheet_count": len(sheet_entries),
        "processed_images_verified": len(image_hash_cache),
    }


def verify_reproducible_blind_binding(
    *,
    packet_manifest_path: Path,
    key_path: Path,
    manifest_path: Path = SOURCE_MANIFEST,
    prefit_audit_path: Path = PREFIT_AUDIT,
    front_image_dir: Path = MAIN_IMAGE_DIR,
    back_image_dir: Path = BACK_IMAGE_DIR,
) -> dict:
    """Rebuild the seed-114 packet and key, then require exact byte identity."""
    existing_packet = _read_json(packet_manifest_path)
    for entry in existing_packet.get("entries", []):
        panel_path = packet_manifest_path.parent / entry["panel_file"]
        if sha256_file(panel_path) != entry["panel_sha256"]:
            raise ValueError(f"blind panel SHA-256 mismatch: {entry['blind_id']}")
    for sheet in existing_packet.get("review_sheets", []):
        sheet_path = packet_manifest_path.parent / sheet["sheet_file"]
        if sha256_file(sheet_path) != sheet["sha256"]:
            raise ValueError(
                f"blind review-sheet SHA-256 mismatch: {sheet['sheet_file']}"
            )
    with tempfile.TemporaryDirectory(prefix="robot-object-audit-verify-") as temp:
        root = Path(temp)
        generated_packet = root / "blind-packet"
        generated_key = root / "coordinator-only/blind-id-map.json"
        prepare_blind_packet(
            manifest_path=manifest_path,
            packet_root=generated_packet,
            key_path=generated_key,
            front_image_dir=front_image_dir,
            back_image_dir=back_image_dir,
            prefit_audit_path=prefit_audit_path,
            expected_sha256=EXPECTED_SOURCE_SHA256,
        )
        generated_packet_manifest = generated_packet / "packet-manifest.json"
        expected_packet_sha256 = sha256_file(generated_packet_manifest)
        actual_packet_sha256 = sha256_file(packet_manifest_path)
        if expected_packet_sha256 != actual_packet_sha256:
            raise ValueError("blind packet differs from deterministic seed-114 rebuild")
        expected_key_sha256 = sha256_file(generated_key)
        actual_key_sha256 = sha256_file(key_path)
        if expected_key_sha256 != actual_key_sha256:
            raise ValueError("blind-ID key differs from deterministic seed-114 rebuild")
    return {
        "deterministic_rebuild_verified": True,
        "packet_manifest_sha256": actual_packet_sha256,
        "blind_id_key_sha256": actual_key_sha256,
    }


def pair_category(front_label: str, back_label: str) -> str:
    if front_label not in SIDE_LABELS or back_label not in SIDE_LABELS:
        raise ValueError("unsupported per-side label")
    if front_label == "ROBOT_RIGID" and back_label == "ROBOT_RIGID":
        return "ROBOT_ROBOT"
    if front_label == "BACKGROUND_STATIC" and back_label == "BACKGROUND_STATIC":
        return "BACKGROUND_BACKGROUND"
    if {front_label, back_label} == {"ROBOT_RIGID", "BACKGROUND_STATIC"}:
        return "MIXED"
    return "AMBIGUOUS"


def _resolve_side_label(labels: list[str]) -> str:
    if not labels or any(label not in SIDE_LABELS for label in labels):
        raise ValueError("reviewer label is missing or unsupported")
    counts = Counter(labels)
    label, count = counts.most_common(1)[0]
    if count == len(labels):
        return label
    if label == "ROBOT_RIGID":
        return "UNCERTAIN"
    if count > len(labels) / 2:
        return label
    return "UNCERTAIN"


def _resolve_background_context(contexts: list[str], resolved_label: str) -> str:
    if resolved_label != "BACKGROUND_STATIC":
        return "not_applicable"
    applicable = [value for value in contexts if value != "not_applicable"]
    if not applicable:
        return "unclear"
    if any(value not in BACKGROUND_CONTEXTS for value in applicable):
        raise ValueError("unsupported background context")
    counts = Counter(applicable)
    context, count = counts.most_common(1)[0]
    return context if count > len(applicable) / 2 else "unclear"


def _cohen_kappa(first: list[str], second: list[str], labels: set[str]) -> float | None:
    if not first or len(first) != len(second):
        return None
    observed = sum(a == b for a, b in zip(first, second, strict=True)) / len(first)
    first_counts = Counter(first)
    second_counts = Counter(second)
    expected = sum(
        (first_counts[label] / len(first)) * (second_counts[label] / len(first))
        for label in labels
    )
    return (observed - expected) / (1.0 - expected) if expected < 1.0 else None


def freeze_annotations(
    *,
    packet_manifest_path: Path,
    reviewer_annotation_paths: list[Path],
    freeze_path: Path = FREEZE_PATH,
) -> dict:
    if not 2 <= len(reviewer_annotation_paths) <= REVIEWER_COUNT:
        raise ValueError("two or three independent reviewer files are required")
    if freeze_path.exists():
        raise FileExistsError("refusing to overwrite a frozen annotation file")
    packet_manifest = _read_json(packet_manifest_path)
    entries = packet_manifest.get("entries")
    if not isinstance(entries, list) or len(entries) != EXPECTED_STABLE:
        raise ValueError("blind packet must contain exactly 92 entries")
    expected_ids = [item.get("blind_id") for item in entries]
    if len(expected_ids) != len(set(expected_ids)) or set(expected_ids) != {
        f"B{index:03d}" for index in range(1, EXPECTED_STABLE + 1)
    }:
        raise ValueError("blind packet IDs are incomplete or duplicated")
    for entry in entries:
        panel_path = packet_manifest_path.parent / entry["panel_file"]
        if sha256_file(panel_path) != entry["panel_sha256"]:
            raise ValueError(f"blind panel SHA-256 mismatch: {entry['blind_id']}")
    for sheet in packet_manifest.get("review_sheets", []):
        sheet_path = packet_manifest_path.parent / sheet["sheet_file"]
        if sha256_file(sheet_path) != sheet["sha256"]:
            raise ValueError(
                f"blind review-sheet SHA-256 mismatch: {sheet['sheet_file']}"
            )

    reviewer_labels = {}
    reviewer_hashes = {}
    for index, path in enumerate(reviewer_annotation_paths, start=1):
        reviewer = _read_json(path)
        reviewer_id = f"reviewer-{index:02d}"
        if reviewer.get("reviewer_id") != reviewer_id:
            raise ValueError(f"expected isolated {reviewer_id} annotation file")
        if reviewer.get("image_review_reliable") is not True:
            raise ValueError(f"{reviewer_id} did not confirm reliable image review")
        cases = reviewer.get("cases")
        if cases is None:
            cases = _expand_compact_reviewer_labels(reviewer, reviewer_id)
        if not isinstance(cases, list) or len(cases) != EXPECTED_STABLE:
            raise ValueError(f"{reviewer_id} must annotate exactly 92 cases")
        by_id = {}
        for case in cases:
            blind_id = case.get("blind_id")
            if blind_id in by_id:
                raise ValueError(f"{reviewer_id} repeats {blind_id}")
            if (
                case.get("A_label") not in SIDE_LABELS
                or case.get("B_label") not in SIDE_LABELS
            ):
                raise ValueError(f"{reviewer_id} has missing/invalid side labels")
            a_context = case.get(
                "A_background_context",
                "unclear"
                if case["A_label"] == "BACKGROUND_STATIC"
                else "not_applicable",
            )
            b_context = case.get(
                "B_background_context",
                "unclear"
                if case["B_label"] == "BACKGROUND_STATIC"
                else "not_applicable",
            )
            if (
                a_context not in BACKGROUND_CONTEXTS
                or b_context not in BACKGROUND_CONTEXTS
            ):
                raise ValueError(f"{reviewer_id} has invalid background context")
            for label, context in (
                (case["A_label"], a_context),
                (case["B_label"], b_context),
            ):
                if (label == "BACKGROUND_STATIC") == (context == "not_applicable"):
                    raise ValueError(
                        f"{reviewer_id} background context disagrees with side label"
                    )
            by_id[blind_id] = {
                "A_label": case["A_label"],
                "B_label": case["B_label"],
                "A_visual_note": str(case.get("A_visual_note", "")),
                "B_visual_note": str(case.get("B_visual_note", "")),
                "A_background_context": a_context,
                "B_background_context": b_context,
            }
        if set(by_id) != set(expected_ids):
            raise ValueError(f"{reviewer_id} omitted or added blind IDs")
        reviewer_labels[reviewer_id] = by_id
        reviewer_hashes[reviewer_id] = sha256_file(path)

    resolved_cases = []
    side_agreement = {
        side: {"exact": 0, "denominator": EXPECTED_STABLE} for side in ("A", "B")
    }
    pair_agreement = {"exact": 0, "denominator": EXPECTED_STABLE}
    for blind_id in expected_ids:
        original = [reviewer_labels[reviewer][blind_id] for reviewer in reviewer_labels]
        a_labels = [item["A_label"] for item in original]
        b_labels = [item["B_label"] for item in original]
        resolved_a = _resolve_side_label(a_labels)
        resolved_b = _resolve_side_label(b_labels)
        resolved_pair = pair_category(resolved_a, resolved_b)
        reviewer_pairs = [
            pair_category(item["A_label"], item["B_label"]) for item in original
        ]
        side_agreement["A"]["exact"] += int(len(set(a_labels)) == 1)
        side_agreement["B"]["exact"] += int(len(set(b_labels)) == 1)
        pair_agreement["exact"] += int(len(set(reviewer_pairs)) == 1)
        resolved_cases.append(
            {
                "blind_id": blind_id,
                "reviewer_labels": {
                    reviewer: reviewer_labels[reviewer][blind_id]
                    for reviewer in reviewer_labels
                },
                "resolved_A_label": resolved_a,
                "resolved_B_label": resolved_b,
                "resolved_A_background_context": _resolve_background_context(
                    [item["A_background_context"] for item in original], resolved_a
                ),
                "resolved_B_background_context": _resolve_background_context(
                    [item["B_background_context"] for item in original], resolved_b
                ),
                "resolved_pair_category": resolved_pair,
                "reviewer_pair_categories": reviewer_pairs,
            }
        )
    side_pairs = []
    pair_pairs = []
    reviewers = list(reviewer_labels)
    for i, first_id in enumerate(reviewers):
        for second_id in reviewers[i + 1 :]:
            for side in ("A", "B"):
                side_pairs.extend(
                    (
                        [
                            reviewer_labels[first_id][blind_id][f"{side}_label"]
                            for blind_id in expected_ids
                        ],
                        [
                            reviewer_labels[second_id][blind_id][f"{side}_label"]
                            for blind_id in expected_ids
                        ],
                    )
                )
            pair_pairs.extend(
                (
                    [
                        pair_category(
                            reviewer_labels[first_id][blind_id]["A_label"],
                            reviewer_labels[first_id][blind_id]["B_label"],
                        )
                        for blind_id in expected_ids
                    ],
                    [
                        pair_category(
                            reviewer_labels[second_id][blind_id]["A_label"],
                            reviewer_labels[second_id][blind_id]["B_label"],
                        )
                        for blind_id in expected_ids
                    ],
                )
            )
    kappas = []
    for offset in range(0, len(side_pairs), 2):
        kappas.append(
            _cohen_kappa(side_pairs[offset], side_pairs[offset + 1], SIDE_LABELS)
        )
    pair_kappas = []
    for offset in range(0, len(pair_pairs), 2):
        pair_kappas.append(
            _cohen_kappa(pair_pairs[offset], pair_pairs[offset + 1], PAIR_LABELS)
        )

    payload = {
        "schema_version": 1,
        "stage": "annotation_frozen_blind_ids_only",
        "source_manifest_sha256": packet_manifest["source_manifest_sha256"],
        "packet_manifest_sha256": sha256_file(packet_manifest_path),
        "packet_entry_count": len(expected_ids),
        "reviewer_count": len(reviewers),
        "reviewer_annotation_sha256": reviewer_hashes,
        "resolved_cases": resolved_cases,
        "agreement": {
            "exact_side_agreement": side_agreement,
            "exact_pair_category_agreement": pair_agreement,
            "mean_pairwise_side_cohen_kappa": statistics.mean(kappas)
            if kappas and all(v is not None for v in kappas)
            else None,
            "mean_pairwise_pair_category_cohen_kappa": statistics.mean(pair_kappas)
            if pair_kappas and all(v is not None for v in pair_kappas)
            else None,
        },
    }
    digest = canonical_json_sha256(payload)
    frozen = {**payload, "freeze_sha256": digest}
    freeze_path.parent.mkdir(parents=True, exist_ok=True)
    freeze_path.write_bytes(canonical_json_bytes(frozen))
    return {
        "freeze_path": freeze_path,
        "freeze_sha256": digest,
        "reviewer_count": len(reviewers),
        "entry_count": len(resolved_cases),
    }


def _expand_compact_reviewer_labels(reviewer: dict, reviewer_id: str) -> list[dict]:
    """Expand a compact, blind-ID-only annotation without adding fit metadata."""
    codes = reviewer.get("compact_label_codes")
    if not isinstance(codes, list) or len(codes) != EXPECTED_STABLE:
        raise ValueError(f"{reviewer_id} must provide exactly 92 compact labels")
    overrides = reviewer.get("background_context_overrides", {})
    if not isinstance(overrides, dict):
        raise TypeError(f"{reviewer_id} background context overrides must be an object")
    cases = []
    for index, pair in enumerate(codes, start=1):
        if not isinstance(pair, str) or len(pair) != 2:
            raise ValueError(f"{reviewer_id} has invalid compact label at B{index:03d}")
        try:
            labels = [COMPACT_SIDE_LABELS[code] for code in pair]
        except KeyError as error:
            raise ValueError(
                f"{reviewer_id} has unsupported compact label code {error.args[0]}"
            ) from error
        blind_id = f"B{index:03d}"
        case = {"blind_id": blind_id}
        for side, (code, label) in zip(
            ("A", "B"), zip(pair, labels, strict=True), strict=True
        ):
            context_key = f"{blind_id}:{side}"
            context = overrides.get(context_key, COMPACT_SIDE_CONTEXTS[code])
            if label != "BACKGROUND_STATIC" and context != "not_applicable":
                raise ValueError(
                    f"{reviewer_id} has background context on non-background {context_key}"
                )
            case[f"{side}_label"] = label
            case[f"{side}_background_context"] = context
        cases.append(case)
    if set(overrides) - {
        f"B{index:03d}:{side}"
        for index in range(1, EXPECTED_STABLE + 1)
        for side in ("A", "B")
    }:
        raise ValueError(f"{reviewer_id} has an override for an unknown blind side")
    return cases


def _frozen_reviewer_agreement(frozen_cases: list[dict]) -> dict:
    """Recompute agreement from immutable blind labels, never from fit data."""
    if not frozen_cases:
        raise ValueError("frozen reviewer agreement requires annotated cases")
    reviewer_ids = sorted(frozen_cases[0]["reviewer_labels"])
    side_exact = {side: 0 for side in ("A", "B")}
    pair_exact = 0
    side_pairs = {side: [] for side in ("A", "B")}
    category_pairs = []
    for first_index, first_id in enumerate(reviewer_ids):
        for second_id in reviewer_ids[first_index + 1 :]:
            for side in ("A", "B"):
                side_pairs[side].append(([], []))
            category_pairs.append(([], []))
    for case in frozen_cases:
        labels = case["reviewer_labels"]
        pair_categories = {
            reviewer_id: pair_category(
                labels[reviewer_id]["A_label"], labels[reviewer_id]["B_label"]
            )
            for reviewer_id in reviewer_ids
        }
        for side in ("A", "B"):
            side_labels = [
                labels[reviewer_id][f"{side}_label"] for reviewer_id in reviewer_ids
            ]
            side_exact[side] += int(len(set(side_labels)) == 1)
        pair_exact += int(len(set(pair_categories.values())) == 1)
        pair_index = 0
        for first_index, first_id in enumerate(reviewer_ids):
            for second_id in reviewer_ids[first_index + 1 :]:
                for side in ("A", "B"):
                    pair = side_pairs[side][pair_index]
                    pair[0].append(labels[first_id][f"{side}_label"])
                    pair[1].append(labels[second_id][f"{side}_label"])
                category_pairs[pair_index][0].append(pair_categories[first_id])
                category_pairs[pair_index][1].append(pair_categories[second_id])
                pair_index += 1
    denominators = {side: len(frozen_cases) for side in ("A", "B")}
    side_kappas = [
        _cohen_kappa(first, second, SIDE_LABELS)
        for pairs in side_pairs.values()
        for first, second in pairs
    ]
    category_kappas = [
        _cohen_kappa(first, second, PAIR_LABELS) for first, second in category_pairs
    ]
    return {
        "reviewer_count": len(reviewer_ids),
        "exact_side_agreement": {
            side: {
                "exact": side_exact[side],
                "disagreements": denominators[side] - side_exact[side],
                "denominator": denominators[side],
                "fraction": side_exact[side] / denominators[side]
                if denominators[side]
                else None,
            }
            for side in ("A", "B")
        },
        "exact_pair_category_agreement": {
            "exact": pair_exact,
            "disagreements": len(frozen_cases) - pair_exact,
            "denominator": len(frozen_cases),
            "fraction": pair_exact / len(frozen_cases) if frozen_cases else None,
        },
        "mean_pairwise_side_cohen_kappa": statistics.mean(side_kappas)
        if side_kappas and all(value is not None for value in side_kappas)
        else None,
        "mean_pairwise_pair_category_cohen_kappa": statistics.mean(category_kappas)
        if category_kappas and all(value is not None for value in category_kappas)
        else None,
    }


def verify_frozen_annotations(freeze_path: Path, expected_sha256: str) -> dict:
    frozen = _read_json(freeze_path)
    recorded = frozen.pop("freeze_sha256", None)
    actual = canonical_json_sha256(frozen)
    if recorded != actual or actual != expected_sha256:
        raise ValueError("annotation freeze SHA-256 gate failed")
    if frozen.get("stage") != "annotation_frozen_blind_ids_only":
        raise ValueError("expected a blind-only frozen annotation stage")
    if frozen.get("source_manifest_sha256") != EXPECTED_SOURCE_SHA256:
        raise ValueError("frozen annotation references a different source manifest")
    if frozen.get("packet_entry_count") != EXPECTED_STABLE:
        raise ValueError("frozen annotation count differs from 92")
    return frozen


def _point_pair_key(row: dict) -> tuple:
    return tuple(round(float(value), 8) for value in row["front_xyz"]) + tuple(
        round(float(value), 8) for value in row["back_xyz"]
    )


def _spatial_support(points: list[list[float]]) -> dict:
    import numpy as np

    values = np.asarray(points, dtype=float).reshape(-1, 3)
    if not len(values):
        return {"count": 0, "occupied_8cube_cells": 0, "pca_stddev_ratios": []}
    low, high = np.percentile(values, [1, 99], axis=0)
    extent = high - low
    centered = values - values.mean(axis=0)
    eigenvalues = np.maximum(
        np.linalg.eigvalsh(centered.T @ centered / len(values)), 0
    )[::-1]
    ratios = (
        (np.sqrt(eigenvalues / eigenvalues[0])).tolist()
        if eigenvalues[0]
        else [0.0, 0.0, 0.0]
    )
    valid = values[(values >= low).all(axis=1) & (values <= high).all(axis=1)]
    if np.any(extent <= 0) or not len(valid):
        occupied = 0
    else:
        indices = np.floor((valid - low) / extent * 8).astype(int)
        indices = np.clip(indices, 0, 7)
        occupied = len({tuple(item) for item in indices.tolist()})
    return {
        "count": len(values),
        "robust_1_99_min": low.tolist(),
        "robust_1_99_max": high.tolist(),
        "robust_1_99_extent": extent.tolist(),
        "pca_stddev_ratios": ratios,
        "occupied_8cube_cells": occupied,
    }


def _unique_vectors(rows: list[dict], side: str) -> list[list[float]]:
    unique = {
        tuple(float(value).hex() for value in row[f"{side}_xyz"]): row[f"{side}_xyz"]
        for row in rows
    }
    return [unique[key] for key in sorted(unique)]


def _support_summary(rows: list[dict]) -> dict:
    category_counts = Counter(row["resolved_pair_category"] for row in rows)
    front_views = {row["front_image_filename"] for row in rows}
    back_views = {row["back_image_filename"] for row in rows}
    groups = Counter(row["pair_group"] for row in rows)
    return {
        "count": len(rows),
        "pair_category_counts": {
            label: category_counts.get(label, 0) for label in sorted(PAIR_LABELS)
        },
        "image_pair_group_count": len(groups),
        "largest_group_support_fraction": max(groups.values(), default=0) / len(rows)
        if rows
        else None,
        "distinct_front_view_count": len(front_views),
        "distinct_backside_view_count": len(back_views),
        "front_spatial_support": _spatial_support([row["front_xyz"] for row in rows]),
        "backside_spatial_support": _spatial_support([row["back_xyz"] for row in rows]),
        "support_groups": dict(sorted(groups.items())),
    }


def _validate_hash_references(analysis: dict, support: dict) -> None:
    if analysis.get("frozen_manifest_sha256") != EXPECTED_SOURCE_SHA256:
        raise ValueError("#112 analysis references a different correspondence manifest")
    if support.get("frozen_manifest_sha256") != EXPECTED_SOURCE_SHA256:
        raise ValueError(
            "#112 support audit references a different correspondence manifest"
        )
    if not support.get("protected_sources_unchanged"):
        raise ValueError("#112 post-fit audit did not preserve protected sources")


def analyze_frozen_annotations(
    *,
    freeze_path: Path,
    expected_freeze_sha256: str,
    manifest_path: Path = SOURCE_MANIFEST,
    key_path: Path = KEY_PATH,
    packet_manifest_path: Path = PACKET_ROOT / "packet-manifest.json",
    prefit_audit_path: Path = PREFIT_AUDIT,
    front_image_dir: Path = MAIN_IMAGE_DIR,
    back_image_dir: Path = BACK_IMAGE_DIR,
    analysis_path: Path = POSTFIT_ANALYSIS,
    support_audit_path: Path = POSTFIT_SUPPORT_AUDIT,
    output_path: Path = FINAL_MANIFEST,
) -> dict:
    """Unblind and summarize only after verifying a complete frozen annotation."""
    frozen = verify_frozen_annotations(freeze_path, expected_freeze_sha256)
    reviewer_agreement = _frozen_reviewer_agreement(frozen["resolved_cases"])
    if sha256_file(packet_manifest_path) != frozen["packet_manifest_sha256"]:
        raise ValueError("blind packet manifest changed after annotation freeze")
    blind_binding = verify_reproducible_blind_binding(
        packet_manifest_path=packet_manifest_path,
        key_path=key_path,
        manifest_path=manifest_path,
        prefit_audit_path=prefit_audit_path,
        front_image_dir=front_image_dir,
        back_image_dir=back_image_dir,
    )
    if sha256_file(manifest_path) != EXPECTED_SOURCE_SHA256:
        raise ValueError("frozen correspondence manifest SHA-256 gate failed")
    manifest = _read_json(manifest_path)
    rows = _stable_rows(manifest)
    pre_analysis_image_hashes = {}
    for row in rows:
        for side, image_dir in (("front", front_image_dir), ("back", back_image_dir)):
            item = row[side]
            image_path = image_dir / item["image_filename"]
            actual = sha256_file(image_path)
            if actual != item["processed_image_sha256"]:
                raise ValueError(
                    f"processed source image changed: {side}/{image_path.name}"
                )
            pre_analysis_image_hashes[f"{side}:{image_path.name}"] = actual
    rows_by_match = {row["match_id"]: row for row in rows}
    key = _read_json(key_path)
    if key.get("source_manifest_sha256") != EXPECTED_SOURCE_SHA256:
        raise ValueError("blind-ID key references a different source manifest")
    key_by_id = {row["blind_id"]: row for row in key.get("entries", [])}
    if set(key_by_id) != {row["blind_id"] for row in frozen["resolved_cases"]}:
        raise ValueError("frozen labels and blind-ID key are not a one-to-one join")

    blind_rows = []
    for item in frozen["resolved_cases"]:
        blind_key = key_by_id[item["blind_id"]]
        source = rows_by_match.get(blind_key["match_id"])
        if source is None:
            raise ValueError("blind-ID key references a non-stable observation")
        a_is_front = blind_key["image_a_is_front"]
        if a_is_front:
            front_label, back_label = item["resolved_A_label"], item["resolved_B_label"]
            front_context, back_context = (
                item["resolved_A_background_context"],
                item["resolved_B_background_context"],
            )
            front_reviewer, back_reviewer = {}, {}
            for reviewer, labels in item["reviewer_labels"].items():
                front_reviewer[reviewer] = labels["A_label"]
                back_reviewer[reviewer] = labels["B_label"]
            front_notes = [
                labels["A_visual_note"] for labels in item["reviewer_labels"].values()
            ]
            back_notes = [
                labels["B_visual_note"] for labels in item["reviewer_labels"].values()
            ]
        else:
            front_label, back_label = item["resolved_B_label"], item["resolved_A_label"]
            front_context, back_context = (
                item["resolved_B_background_context"],
                item["resolved_A_background_context"],
            )
            front_reviewer, back_reviewer = {}, {}
            for reviewer, labels in item["reviewer_labels"].items():
                front_reviewer[reviewer] = labels["B_label"]
                back_reviewer[reviewer] = labels["A_label"]
            front_notes = [
                labels["B_visual_note"] for labels in item["reviewer_labels"].values()
            ]
            back_notes = [
                labels["A_visual_note"] for labels in item["reviewer_labels"].values()
            ]
        resolved_category = pair_category(front_label, back_label)
        if resolved_category != item["resolved_pair_category"]:
            raise ValueError("resolved pair category changed during unblinding")
        blind_rows.append(
            {
                "blind_id": item["blind_id"],
                "match_id": source["match_id"],
                "pair_group": source["pair_group"],
                "fold": source["pair_group_fold"],
                "front_image_filename": source["front"]["image_filename"],
                "back_image_filename": source["back"]["image_filename"],
                "front_feature_xy_px": source["front"]["feature_xy_px"],
                "back_feature_xy_px": source["back"]["feature_xy_px"],
                "front_xyz": source["front_xyz"],
                "back_xyz": source["back_xyz"],
                "front_label": front_label,
                "back_label": back_label,
                "front_background_context": front_context,
                "back_background_context": back_context,
                "reviewer_front_labels": front_reviewer,
                "reviewer_back_labels": back_reviewer,
                "front_visual_note": " | ".join(
                    value for value in front_notes if value
                ),
                "back_visual_note": " | ".join(value for value in back_notes if value),
                "resolved_pair_category": resolved_category,
                "estimator_selected_from_source_manifest": bool(
                    source.get("estimator_selected")
                ),
            }
        )
    if (
        len(blind_rows) != EXPECTED_STABLE
        or len({row["match_id"] for row in blind_rows}) != EXPECTED_STABLE
    ):
        raise ValueError(
            "post-freeze join did not retain exactly 92 unique observations"
        )

    representative_by_id, representative_ids = duplicate_representative_map(blind_rows)
    manifest_representatives = {
        row["match_id"] for row in rows if row.get("estimator_selected") is True
    }
    if (
        representative_ids != manifest_representatives
        or len(representative_ids) != EXPECTED_ESTIMATOR
    ):
        raise ValueError(
            "recomputed 92-to-77 representatives differ from frozen #112 selection"
        )
    for row in blind_rows:
        row["representative_match_id"] = representative_by_id[row["match_id"]]
        row["duplicate_relation"] = (
            "representative"
            if row["match_id"] == row["representative_match_id"]
            else "duplicate-derived"
        )
    representatives = [
        row for row in blind_rows if row["match_id"] in representative_ids
    ]
    duplicates = [
        row for row in blind_rows if row["match_id"] not in representative_ids
    ]
    if len(duplicates) != EXPECTED_DUPLICATES:
        raise ValueError("expected exactly 15 duplicate-derived observations")

    analysis = _read_json(analysis_path)
    support = _read_json(support_audit_path)
    _validate_hash_references(analysis, support)
    analysis_sha256 = sha256_file(analysis_path)
    support_sha256 = sha256_file(support_audit_path)
    threshold_membership = support.get(
        "stored_final_transform_threshold_support_fold_membership", {}
    )
    folds = analysis.get("sim3_estimation", {}).get("folds", {})
    audit_folds = support.get("folds", {})
    fold_summaries = {}
    saved_masks_complete = True
    for fold in range(4):
        fold_id = str(fold)
        analysis_fold = folds.get(fold_id, {})
        support_fold = audit_folds.get(fold_id, {})
        returned_count = analysis_fold.get("fit_consensus_count")
        if returned_count != support_fold.get(
            "ransac_returned_mask_count_recorded_by_original_run"
        ):
            raise ValueError(f"saved-mask count disagreement in fold {fold}")
        saved_mask_ids = analysis_fold.get("fit_consensus_match_ids")
        if saved_mask_ids is None:
            saved_mask_ids = analysis_fold.get("ransac_returned_mask_match_ids")
        if saved_mask_ids is None:
            saved_masks_complete = False
            saved_mask_summary = {
                "count": returned_count,
                "membership_available": False,
                "pair_category_counts": None,
                "group_count": analysis_fold.get("fit_consensus_group_count"),
                "group_names": analysis_fold.get("fit_consensus_groups", []),
                "largest_group_support_fraction": None,
                "distinct_front_view_count": None,
                "distinct_backside_view_count": None,
                "front_8x8x8_cell_count": None,
                "backside_8x8x8_cell_count": None,
                "limitation": "#112 persisted returned-mask count/group names but not point-level mask match IDs; exact saved-mask label composition cannot be reconstructed without rerunning RANSAC, which is prohibited.",
            }
        else:
            selected_ids = set(saved_mask_ids)
            selected = [
                row for row in representatives if row["match_id"] in selected_ids
            ]
            if len(selected) != returned_count:
                raise ValueError(f"saved-mask match IDs do not match fold {fold} count")
            saved_mask_summary = _support_summary(selected)
            saved_mask_summary["membership_available"] = True

        threshold_ids = {
            match_id
            for match_id, member_folds in threshold_membership.items()
            if fold in member_folds
        }
        threshold_rows = [
            row for row in representatives if row["match_id"] in threshold_ids
        ]
        recorded_threshold_count = support_fold.get(
            "stored_final_transform_threshold_rescore_count"
        )
        if len(threshold_rows) != recorded_threshold_count:
            raise ValueError(
                f"threshold support membership/count mismatch in fold {fold}"
            )
        threshold_summary = _support_summary(threshold_rows)
        threshold_summary["membership_available"] = True
        fold_summaries[fold_id] = {
            "saved_ransac_mask": saved_mask_summary,
            "final_transform_threshold_support": threshold_summary,
            **saved_and_threshold_count_record(
                returned_count, recorded_threshold_count
            ),
        }

    all_summary = _support_summary(blind_rows)
    representative_summary = _support_summary(representatives)
    duplicate_summary = _support_summary(duplicates)
    robot_rows = [
        row for row in representatives if row["resolved_pair_category"] == "ROBOT_ROBOT"
    ]
    robot_unique_front = _unique_vectors(robot_rows, "front")
    robot_unique_back = _unique_vectors(robot_rows, "back")
    robot_diagnostic = {
        "all_92_observations": sum(
            row["resolved_pair_category"] == "ROBOT_ROBOT" for row in blind_rows
        ),
        "representative_pairs": len(robot_rows),
        "unique_exact_front_coordinate_keys": len(robot_unique_front),
        "unique_exact_backside_coordinate_keys": len(robot_unique_back),
        "contributing_pair_groups": sorted({row["pair_group"] for row in robot_rows}),
        "contributing_front_views": sorted(
            {row["front_image_filename"] for row in robot_rows}
        ),
        "contributing_backside_views": sorted(
            {row["back_image_filename"] for row in robot_rows}
        ),
        "front_spatial_support": _spatial_support(robot_unique_front),
        "backside_spatial_support": _spatial_support(robot_unique_back),
        "interpretation": "descriptive object-membership evidence only; no transform estimated",
    }
    background_rows = [
        row
        for row in blind_rows
        if row["resolved_pair_category"] == "BACKGROUND_BACKGROUND"
    ]
    background_representatives = [
        row
        for row in representatives
        if row["resolved_pair_category"] == "BACKGROUND_BACKGROUND"
    ]
    background_diagnostic = {
        "all_92_observations": len(background_rows),
        "representative_pairs": len(background_representatives),
        "front_context_counts": dict(
            Counter(row["front_background_context"] for row in background_rows)
        ),
        "backside_context_counts": dict(
            Counter(row["back_background_context"] for row in background_rows)
        ),
        "representative_group_count": len(
            {row["pair_group"] for row in background_representatives}
        ),
        "representative_front_view_count": len(
            {row["front_image_filename"] for row in background_representatives}
        ),
        "representative_backside_view_count": len(
            {row["back_image_filename"] for row in background_representatives}
        ),
        "representative_front_spatial_support": _spatial_support(
            [row["front_xyz"] for row in background_representatives]
        ),
        "representative_backside_spatial_support": _spatial_support(
            [row["back_xyz"] for row in background_representatives]
        ),
        "visual_notes": {
            "front": [
                row["front_visual_note"]
                for row in blind_rows
                if row["resolved_pair_category"] == "BACKGROUND_BACKGROUND"
                and row["front_visual_note"]
            ],
            "backside": [
                row["back_visual_note"]
                for row in blind_rows
                if row["resolved_pair_category"] == "BACKGROUND_BACKGROUND"
                and row["back_visual_note"]
            ],
        },
        "interpretation": "visual context labels and geometry distribution; not a fitted background plane or transform",
    }
    support_by_fold = {
        fold: value["final_transform_threshold_support"]
        for fold, value in fold_summaries.items()
    }
    outcome_a = all(
        summary["count"] > 0
        and summary["pair_category_counts"]["ROBOT_ROBOT"] > summary["count"] / 2
        and summary["image_pair_group_count"] >= 3
        and summary["distinct_front_view_count"] >= 3
        and summary["distinct_backside_view_count"] >= 3
        and summary["front_spatial_support"]["occupied_8cube_cells"] >= 3
        and summary["backside_spatial_support"]["occupied_8cube_cells"] >= 3
        and summary["largest_group_support_fraction"] <= 0.5
        for summary in support_by_fold.values()
    )
    pooled_threshold_rows = [
        row
        for fold in range(4)
        for row in representatives
        if row["match_id"]
        in {
            match_id
            for match_id, member_folds in threshold_membership.items()
            if fold in member_folds
        }
    ]
    pooled_background_fraction = (
        sum(
            row["resolved_pair_category"] == "BACKGROUND_BACKGROUND"
            for row in pooled_threshold_rows
        )
        / len(pooled_threshold_rows)
        if pooled_threshold_rows
        else 0.0
    )
    pooled_threshold_summary = _support_summary(pooled_threshold_rows)
    background_majority_folds = sum(
        summary["pair_category_counts"]["BACKGROUND_BACKGROUND"] > summary["count"] / 2
        for summary in support_by_fold.values()
    )
    outcome_b = (
        not outcome_a
        and pooled_background_fraction > 0.5
        and background_majority_folds >= 3
    )
    outcome = "A" if outcome_a else "B" if outcome_b else "C"

    final_payload = {
        "schema_version": 1,
        "issue": 114,
        "outcome": outcome,
        "source_manifest_sha256": EXPECTED_SOURCE_SHA256,
        "pre_fit_image_only_audit_sha256": EXPECTED_PREFIT_AUDIT_SHA256,
        "blind_packet_manifest_sha256": frozen["packet_manifest_sha256"],
        "blind_binding_verification": blind_binding,
        "annotation_freeze_sha256": expected_freeze_sha256,
        "annotation_freeze_manifest": frozen,
        "reviewer_agreement_recomputed_from_frozen_labels": reviewer_agreement,
        "reviewer_agreement_note": "The immutable freeze labels are unchanged. The freeze's originally stored exact-side denominator was 184 although each side's exact count was measured over 92 cases; this post-freeze report recomputes agreement from the frozen labels with the correct per-side denominator.",
        "postfit_analysis_sha256": analysis_sha256,
        "postfit_support_audit_sha256": support_sha256,
        "populations": {
            "all_92_stable_observations": all_summary,
            "77_estimator_representatives": representative_summary,
            "15_duplicate_derived_observations": duplicate_summary,
        },
        "duplicate_provenance": [
            {
                "blind_id": row["blind_id"],
                "original_correspondence_id": row["match_id"],
                "representative_correspondence_id": row["representative_match_id"],
                "duplicate_relation": row["duplicate_relation"],
                "reviewer_front_labels": row["reviewer_front_labels"],
                "reviewer_back_labels": row["reviewer_back_labels"],
                "resolved_front_label": row["front_label"],
                "resolved_back_label": row["back_label"],
                "resolved_pair_category": row["resolved_pair_category"],
            }
            for row in blind_rows
        ],
        "fold_support": fold_summaries,
        "robot_only_evidence": robot_diagnostic,
        "background_evidence": background_diagnostic,
        "pooled_final_transform_threshold_support": pooled_threshold_summary,
        "pooled_final_transform_threshold_background_fraction": pooled_background_fraction,
        "background_majority_fold_count": background_majority_folds,
        "saved_mask_membership_complete": saved_masks_complete,
        "limitations": [
            "group-held-out does not equal landmark-independent held-out validation; same-side coordinate keys span folds, while exact full front/back pair keys do not",
            "the #112 source code did not persist point-level saved RANSAC mask match IDs; exact mask label composition is unavailable without a prohibited RANSAC rerun",
            "this audit does not establish metric accuracy, CAD accuracy, physical registration correctness, or Fusion eligibility",
        ],
        "source_side_observations": blind_rows,
    }
    if sha256_file(manifest_path) != EXPECTED_SOURCE_SHA256:
        raise ValueError(
            "frozen correspondence manifest changed during post-freeze analysis"
        )
    post_analysis_image_hashes = {}
    for row in rows:
        for side, image_dir in (("front", front_image_dir), ("back", back_image_dir)):
            image_path = image_dir / row[side]["image_filename"]
            post_analysis_image_hashes[f"{side}:{image_path.name}"] = sha256_file(
                image_path
            )
    if post_analysis_image_hashes != pre_analysis_image_hashes:
        raise ValueError("processed source images changed during post-freeze analysis")
    if sha256_file(analysis_path) != analysis_sha256:
        raise ValueError("#112 analysis artifact changed during post-freeze analysis")
    if sha256_file(support_audit_path) != support_sha256:
        raise ValueError(
            "#112 support audit artifact changed during post-freeze analysis"
        )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        raise FileExistsError("refusing to overwrite an existing final audit manifest")
    _write_json(output_path, final_payload)
    return {
        "output_path": output_path,
        "output_sha256": sha256_file(output_path),
        "outcome": outcome,
        "saved_mask_membership_complete": saved_masks_complete,
    }


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(canonical_json_bytes(value))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    prepare_parser = subparsers.add_parser("prepare")
    prepare_parser.add_argument("--manifest", type=Path, default=SOURCE_MANIFEST)
    prepare_parser.add_argument("--packet-root", type=Path, default=PACKET_ROOT)
    prepare_parser.add_argument("--key", type=Path, default=KEY_PATH)
    freeze_parser = subparsers.add_parser("freeze")
    freeze_parser.add_argument(
        "--packet-manifest", type=Path, default=PACKET_ROOT / "packet-manifest.json"
    )
    freeze_parser.add_argument("--reviewer", type=Path, action="append", required=True)
    freeze_parser.add_argument("--output", type=Path, default=FREEZE_PATH)
    analyze_parser = subparsers.add_parser("analyze-frozen")
    analyze_parser.add_argument("--freeze", type=Path, default=FREEZE_PATH)
    analyze_parser.add_argument("--expected-freeze-sha256", required=True)
    analyze_parser.add_argument("--key", type=Path, default=KEY_PATH)
    analyze_parser.add_argument(
        "--packet-manifest", type=Path, default=PACKET_ROOT / "packet-manifest.json"
    )
    analyze_parser.add_argument("--output", type=Path, default=FINAL_MANIFEST)
    args = parser.parse_args()
    if args.command == "prepare":
        result = prepare_blind_packet(
            manifest_path=args.manifest, packet_root=args.packet_root, key_path=args.key
        )
    elif args.command == "freeze":
        result = freeze_annotations(
            packet_manifest_path=args.packet_manifest,
            reviewer_annotation_paths=args.reviewer,
            freeze_path=args.output,
        )
    else:
        result = analyze_frozen_annotations(
            freeze_path=args.freeze,
            expected_freeze_sha256=args.expected_freeze_sha256,
            key_path=args.key,
            packet_manifest_path=args.packet_manifest,
            output_path=args.output,
        )
    print(
        json.dumps(
            {
                key: str(value) if isinstance(value, Path) else value
                for key, value in result.items()
            },
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
