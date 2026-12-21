import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_compare"))

import alignment as al
import compare_logic as cl
from compare import check_render_log

try:
    import numpy as np
    from PIL import Image
    import compare
except ImportError:
    HAS_IMAGE_DEPS = False
else:
    HAS_IMAGE_DEPS = True


def load_alignment():
    return al.load_alignment(str(ROOT / "docs" / "m16-01-results" / "result.json"))


class AlignmentTests(unittest.TestCase):
    def test_origin_maps_to_zero_and_roundtrip(self):
        align = load_alignment()
        origin = align["origin_world_m"]
        self.assertEqual(al.world_to_robot(origin, align), (0.0, 0.0, 0.0))
        p = (0.12, -0.05, 0.03)
        back = al.world_to_robot(al.robot_to_world(p, align), align)
        for a, b in zip(p, back):
            self.assertAlmostEqual(a, b, places=9)

    def test_axes_are_robot_axes(self):
        # +Z of the robot frame must point up in the ARKit world
        # (gravity-aligned, +Y up): its Y component is the recorded
        # z_dot_up > 0.99 (tilt about 7 degrees, M16-01).
        align = load_alignment()
        self.assertGreater(align["axes_world"][2][1], 0.99)

    def test_camera_pose_rotation_transpose_sensitive(self):
        # A frame whose world rotation is the transpose of the
        # alignment axes must come out as the identity rotation in
        # the robot frame (A @ A^T = I); a transposed implementation
        # fails this.
        align = load_alignment()
        axes = align["axes_world"]
        rot_world = [[axes[j][i] for j in range(3)] for i in range(3)]
        origin = al.robot_to_world((0.1, 0.2, 0.3), align)
        frame = {"camera_transform": [
            rot_world[0] + [origin[0]],
            rot_world[1] + [origin[1]],
            rot_world[2] + [origin[2]],
            [0, 0, 0, 1]]}
        pos, rot = al.camera_pose_robot(frame, align)
        for got, want in zip(pos, (0.1, 0.2, 0.3)):
            self.assertAlmostEqual(got, want, places=9)
        for i in range(3):
            for j in range(3):
                self.assertAlmostEqual(rot[i][j], 1.0 if i == j else 0.0,
                                       places=9)
    def test_alignment_rejects_reflection(self):
        import json as _json
        import os
        import tempfile
        bad = {"frame": {"origin_world_m": [0, 0, 0],
                         "axes_world": [[1, 0, 0], [0, 1, 0], [0, 0, -1]]}}
        with tempfile.NamedTemporaryFile("w", suffix=".json",
                                         delete=False) as f:
            _json.dump(bad, f)
            path = f.name
        try:
            with self.assertRaises(ValueError):
                al.load_alignment(path)
        finally:
            os.unlink(path)

    def test_unproject_centre_and_scale(self):
        p = al.unproject_depth_pixel(10, 20, 0.5, 100.0, 100.0, 10.5, 20.5)
        self.assertEqual(p, (0.0, 0.0, -0.5))
        (fx, cx), (fy, cy) = al.scale_intrinsics(
            [[100, 0, 50], [0, 100, 40], [0, 0, 1]], (200, 160), (100, 80))
        self.assertEqual((fx, cx, fy, cy), (50.0, 25.0, 50.0, 20.0))

    def test_unproject_offcentre_signs(self):
        # x = (30.5-10.5)/100*0.5 = +0.1; image y down flips sign:
        # y_cam = -((10.5-20.5)/200*0.5) = +0.025
        p = al.unproject_depth_pixel(30, 10, 0.5, 100.0, 200.0, 10.5, 20.5)
        self.assertAlmostEqual(p[0], 0.1, places=12)
        self.assertAlmostEqual(p[1], 0.025, places=12)
        self.assertAlmostEqual(p[2], -0.5, places=12)

    def test_pixel_aspect_ratio(self):
        self.assertEqual(cl.pixel_aspect_ratio(100.0, 100.0), 1.0)
        self.assertAlmostEqual(cl.pixel_aspect_ratio(100.0, 80.0), 1.25)


class SelectionTests(unittest.TestCase):
    def candidates(self):
        out = []
        for i, az in enumerate(range(-170, 180, 17)):
            out.append({"frame_index": i, "azimuth_deg": float(az),
                        "elevation_deg": 30.0, "distance_m": 0.35})
        return out

    def test_sector_labels(self):
        self.assertEqual(cl.sector_label(0), "front")
        self.assertEqual(cl.sector_label(90), "left")
        self.assertEqual(cl.sector_label(-90), "right")
        self.assertEqual(cl.sector_label(180), "rear")
        self.assertEqual(cl.sector_label(-60), "front-right")

    def test_min_azimuth_separation(self):
        views = [{"azimuth_deg": 0.0}, {"azimuth_deg": 100.0},
                 {"azimuth_deg": -120.0}]
        self.assertAlmostEqual(cl.min_azimuth_separation(views), 100.0)

    def test_select_views_deterministic_and_separated(self):
        a = cl.select_views(self.candidates(), 3)
        b = cl.select_views(self.candidates(), 3)
        self.assertEqual([c["frame_index"] for c in a],
                         [c["frame_index"] for c in b])
        azs = [c["azimuth_deg"] for c in a]
        for i in range(3):
            for j in range(i + 1, 3):
                d = abs(azs[i] - azs[j]) % 360.0
                self.assertGreaterEqual(min(d, 360.0 - d), 60.0)


class PartRenderOnlyTests(unittest.TestCase):
    def test_render_only_px_is_visible_minus_overlap(self):
        stats = cl.render_only_stats({"A": (10, 4), "B": (5, 5)})
        self.assertEqual(stats["A"]["render_only_px"], 6)
        self.assertEqual(stats["B"]["render_only_px"], 0)

    def test_share_sums_to_one_when_total_positive(self):
        stats = cl.render_only_stats({"A": (10, 7), "B": (6, 5)})
        self.assertEqual(stats["A"]["render_only_share"], 0.75)
        self.assertEqual(stats["B"]["render_only_share"], 0.25)
        self.assertEqual(
            sum(s["render_only_share"] for s in stats.values()), 1.0)

    def test_share_is_zero_and_none_safe_when_total_zero(self):
        stats = cl.render_only_stats({"A": (4, 4), "B": (0, 0)})
        self.assertEqual(stats["A"]["render_only_px"], 0)
        self.assertEqual(stats["B"]["render_only_px"], 0)
        self.assertEqual(stats["A"]["render_only_share"], 0.0)
        self.assertEqual(stats["B"]["render_only_share"], 0.0)
        self.assertEqual(cl.render_only_stats({}), {})

    def test_part_fully_inside_photo_contributes_zero(self):
        stats = cl.render_only_stats({"Inside": (8, 8), "Partial": (4, 1)})
        self.assertEqual(stats["Inside"]["render_only_px"], 0)
        self.assertEqual(stats["Inside"]["render_only_share"], 0.0)
        self.assertEqual(stats["Partial"]["render_only_px"], 3)
        self.assertEqual(stats["Partial"]["render_only_share"], 1.0)

    def test_share_rounds_to_four_decimals(self):
        stats = cl.render_only_stats({"A": (3, 2), "B": (3, 2), "C": (3, 2)})
        for name in ("A", "B", "C"):
            self.assertEqual(stats[name]["render_only_px"], 1)
            self.assertEqual(stats[name]["render_only_share"], 0.3333)


class GridTests(unittest.TestCase):
    def test_grid_defects_and_stats(self):
        photo = [[False] * 8 for _ in range(6)]
        render = [[False] * 8 for _ in range(6)]
        photo[0][0] = photo[0][1] = True
        render[5][7] = True
        cells = cl.grid_defects(photo, render, cols=4, rows=3)
        self.assertEqual(cells[0]["photo_only_px"], 2)
        self.assertEqual(cells[0]["location"], "upper-left")
        stats = cl.mask_stats(photo)
        self.assertEqual(stats["px"], 2)
        self.assertEqual(stats["centroid"], [0.5, 0.0])

class IdColorTests(unittest.TestCase):
    def test_every_colour_decodes_to_its_part(self):
        for name, color in cl.PART_ID_COLORS.items():
            self.assertEqual(cl.decode_id_color(*color), name)
            self.assertTrue(set(color) <= set(cl.ID_LEVELS))

    def test_colours_unique_and_not_background(self):
        colors = list(cl.PART_ID_COLORS.values())
        self.assertEqual(len(set(colors)), len(colors))
        self.assertNotIn((0, 0, 0), colors)

    def test_legacy_base_colours(self):
        legacy = {(255, 0, 0): "BasePlate", (0, 255, 0): "Tire_Left",
                  (0, 0, 255): "Tire_Right", (255, 255, 0): "Axle"}
        for color, name in legacy.items():
            self.assertEqual(cl.decode_id_color(*color), name)

    def test_off_table_colour_is_none(self):
        self.assertIsNone(cl.decode_id_color(128, 128, 128))
        self.assertIsNone(cl.decode_id_color(0, 0, 0))

    def test_quantize_boundaries(self):
        got = [cl.quantize_level(v) for v in (0, 63, 64, 128, 191, 192, 255)]
        self.assertEqual(got, [0, 0, 128, 128, 128, 255, 255])

    def test_variant_parts(self):
        self.assertEqual(cl.FULL_PARTS, cl.BASE_PARTS + (
            "BatteryBox", "ControlBoard", "ConnectorBlock",
            "Motor_Left", "Motor_Right", "Caster"))
        self.assertEqual(set(cl.MODEL_VARIANTS), {"base", "full"})
        self.assertEqual(cl.MODEL_VARIANTS["base"], cl.BASE_PARTS)
        self.assertEqual(cl.MODEL_VARIANTS["full"], cl.FULL_PARTS)
        self.assertEqual(set(cl.PART_ID_COLORS), set(cl.FULL_PARTS))


@unittest.skipUnless(HAS_IMAGE_DEPS, "requires numpy and Pillow")
class DecodeIdPassTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "render_id.png"
        img = Image.new("RGB", (4, 1))
        img.putdata([(255, 0, 0), (255, 128, 0), (0, 0, 0), (128, 128, 128)])
        img.save(self.path)

    def test_full_variant_masks(self):
        masks = compare.decode_id_pass(self.path, "full")
        np.testing.assert_array_equal(masks["BasePlate"], [[True, False, False, False]])
        np.testing.assert_array_equal(masks["ConnectorBlock"], [[False, True, False, False]])
        for mask in masks.values():
            self.assertFalse(mask[:, 2:].any())

    def test_base_variant_excludes_connector_block(self):
        masks = compare.decode_id_pass(self.path, "base")
        self.assertNotIn("ConnectorBlock", masks)


@unittest.skipUnless(HAS_IMAGE_DEPS, "requires numpy and Pillow")
class CompareViewPartFieldsTests(unittest.TestCase):
    def test_compare_view_reports_render_only_fields(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        view_dir = Path(directory.name)
        stem = "frame_000000"
        photo = np.zeros((6, 8), dtype=bool)
        photo[0:2, 0:4] = True
        render = np.zeros((6, 8), dtype=bool)
        render[0:3, 0:4] = True
        np.save(view_dir / f"{stem}_photo_mask.npy", photo)
        np.save(view_dir / f"{stem}_valid_mask.npy",
                np.ones((6, 8), dtype=bool))
        Image.fromarray(render.astype(np.uint8) * 255).save(
            view_dir / f"{stem}_render_all.png")
        id_rgb = np.zeros((6, 8, 3), dtype=np.uint8)
        id_rgb[0:2, 0:2] = (255, 0, 0)
        id_rgb[0:3, 2:4] = (0, 255, 0)
        Image.fromarray(id_rgb).save(view_dir / f"{stem}_render_id.png")
        Image.new("RGB", (8, 6), (64, 64, 64)).save(
            view_dir / f"{stem}_photo.png")

        result = compare.compare_view(str(view_dir), 0, "base")

        self.assertEqual(result["iou"], 0.6667)
        self.assertEqual(result["iou_judged"], 0.6667)
        parts = result["parts"]
        self.assertEqual(parts["BasePlate"], {
            "visible_render_px": 4,
            "coverage": 1.0,
            "photo_excess_near_part_px": 0,
            "render_only_px": 0,
            "render_only_share": 0.0,
        })
        self.assertEqual(parts["Tire_Left"], {
            "visible_render_px": 6,
            "coverage": 0.6667,
            "photo_excess_near_part_px": 0,
            "render_only_px": 2,
            "render_only_share": 1.0,
        })
        self.assertEqual(parts["Tire_Right"], {
            "visible_render_px": 0,
            "coverage": None,
            "photo_excess_near_part_px": 0,
            "render_only_px": 0,
            "render_only_share": 0.0,
        })


class CheckRenderLogTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dir_path = Path(directory.name)
        self.log_path = self.dir_path / "render_log.json"

    def test_matching_variant(self):
        self.log_path.write_text(json.dumps([{"model_variant": "full"}]))
        self.assertIsNone(check_render_log(self.dir_path, "full"))

    def test_legacy_log(self):
        self.log_path.write_text(json.dumps([{"frame_index": 1}]))
        self.assertIn("Re-render the cycle", check_render_log(self.dir_path, "base"))

    def test_mismatched_variant(self):
        self.log_path.write_text(json.dumps([
            {"model_variant": "full"}, {"model_variant": "base"}]))
        self.assertIn("Re-render the cycle", check_render_log(self.dir_path, "full"))

    def test_missing_log(self):
        self.assertIn("Re-render the cycle", check_render_log(self.dir_path, "base"))



@unittest.skipUnless(shutil.which("bash"), "requires bash")
class RunAllVariantsDryRunTests(unittest.TestCase):
    SCRIPT = ROOT / "scripts" / "m17_compare" / "run_all_variants.sh"

    def run_dry(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        out_dir = Path(directory.name) / "all-variants"
        result = subprocess.run(
            ["bash", str(self.SCRIPT), "--dry-run",
             "dummy.rrcapture", str(ROOT), str(out_dir)],
            capture_output=True, text=True)
        return result, out_dir

    def test_dry_run_lists_both_variant_commands(self):
        result, out_dir = self.run_dry()
        self.assertEqual(result.returncode, 0, result.stderr)
        for variant in ("base", "full"):
            self.assertIn(f"{out_dir}/{variant}", result.stdout)
            # The command for each variant must end with that variant
            # as its final argument, matching its out-dir suffix.
            lines = [ln for ln in result.stdout.splitlines()
                     if ln.startswith("DRY_RUN: bash")
                     and f"{out_dir}/{variant}" in ln and "run_cycle" in ln]
            self.assertEqual(len(lines), 1, result.stdout)
            self.assertTrue(lines[0].rstrip().endswith(f" {variant}"),
                            lines[0])
        self.assertIn("run_cycle.sh", result.stdout)
        self.assertIn("dummy.rrcapture", result.stdout)

    def test_dry_run_shows_surfaceless_fallback_for_both_variants(self):
        result, out_dir = self.run_dry()
        self.assertEqual(result.returncode, 0, result.stderr)
        fallback = [ln for ln in result.stdout.splitlines()
                    if "fallback" in ln and "EGL_PLATFORM=surfaceless" in ln]
        self.assertEqual(len(fallback), 2, result.stdout)
        for variant in ("base", "full"):
            self.assertTrue(
                any(f"{out_dir}/{variant}" in ln and "run_cycle" in ln
                    for ln in fallback), result.stdout)

    def test_dry_run_creates_nothing_and_needs_no_package(self):
        result, out_dir = self.run_dry()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(out_dir.exists())

    def test_missing_arguments_fail(self):
        result = subprocess.run(
            ["bash", str(self.SCRIPT), "--dry-run"],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


@unittest.skipUnless(shutil.which("bash"), "requires bash")
class RunAllVariantsFallbackTests(unittest.TestCase):
    """Functional tests with a stub run_cycle.sh in a fake repo."""

    SCRIPT = ROOT / "scripts" / "m17_compare" / "run_all_variants.sh"

    STUB_OK_ON_SURFACELESS = """#!/bin/bash
echo "${EGL_PLATFORM:-default} $4" >> "$STUB_LOG"
if [ "${EGL_PLATFORM:-}" != "surfaceless" ]; then
    exit 1
fi
mkdir -p "$3"
printf '{"views": [{"iou": 0.5, "iou_judged": 0.5}]}' > "$3/comparison.json"
exit 0
"""

    STUB_OK_ALWAYS = """#!/bin/bash
echo "${EGL_PLATFORM:-default} $4" >> "$STUB_LOG"
mkdir -p "$3"
printf '{"views": [{"iou": 0.5, "iou_judged": 0.5}]}' > "$3/comparison.json"
exit 0
"""

    STUB_FAIL_ALWAYS = """#!/bin/bash
echo "${EGL_PLATFORM:-default} $4" >> "$STUB_LOG"
exit 1
"""

    def run_with_stub(self, stub_text):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        fake_repo = base / "repo"
        cycle_dir = fake_repo / "scripts" / "m17_compare"
        cycle_dir.mkdir(parents=True)
        shutil.copy(self.SCRIPT, cycle_dir / "run_all_variants.sh")
        stub = cycle_dir / "run_cycle.sh"
        stub.write_text(stub_text)
        stub.chmod(0o755)
        log = base / "attempts.log"
        out_dir = base / "out"
        env = dict(os.environ)
        env["STUB_LOG"] = str(log)
        env["M17COMPARE_PY"] = sys.executable
        result = subprocess.run(
            ["bash", str(cycle_dir / "run_all_variants.sh"),
             "dummy.rrcapture", str(fake_repo), str(out_dir)],
            capture_output=True, text=True, env=env)
        attempts = (log.read_text().splitlines()
                    if log.exists() else [])
        return result, attempts

    def test_fallback_retries_with_surfaceless_and_reports_path(self):
        result, attempts = self.run_with_stub(self.STUB_OK_ON_SURFACELESS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(attempts, ["default base", "surfaceless base",
                                     "default full", "surfaceless full"])
        self.assertIn("ALL_VARIANTS_DONE", result.stdout)
        for variant in ("base", "full"):
            line = [ln for ln in result.stdout.splitlines()
                    if ln.startswith(variant)]
            self.assertEqual(len(line), 1, result.stdout)
            self.assertTrue(line[0].rstrip().endswith("surfaceless"),
                            line[0])

    def test_no_retry_when_default_attempt_succeeds(self):
        result, attempts = self.run_with_stub(self.STUB_OK_ALWAYS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(attempts, ["default base", "default full"])
        self.assertIn("ALL_VARIANTS_DONE", result.stdout)
        for variant in ("base", "full"):
            line = [ln for ln in result.stdout.splitlines()
                    if ln.startswith(variant)]
            self.assertEqual(len(line), 1, result.stdout)
            self.assertTrue(line[0].rstrip().endswith("default"), line[0])

    def test_both_attempts_failing_stops_before_next_variant(self):
        result, attempts = self.run_with_stub(self.STUB_FAIL_ALWAYS)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(attempts, ["default base", "surfaceless base"])
        self.assertIn("surfaceless", result.stderr)


if __name__ == "__main__":
    unittest.main()
