import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_compare"))

import alignment as al
import compare_logic as cl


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

    def test_camera_pose_uses_translation_column(self):
        align = load_alignment()
        frame = {"camera_transform": [
            [1, 0, 0, origin] if False else [1, 0, 0, align["origin_world_m"][0]],
            [0, 1, 0, align["origin_world_m"][1]],
            [0, 0, 1, align["origin_world_m"][2]],
            [0, 0, 0, 1]]}
        pos, _ = al.camera_pose_robot(frame, align)
        for v in pos:
            self.assertAlmostEqual(v, 0.0, places=9)

    def test_unproject_centre_and_scale(self):
        p = al.unproject_depth_pixel(10, 20, 0.5, 100.0, 100.0, 10.5, 20.5)
        self.assertEqual(p, (0.0, 0.0, -0.5))
        (fx, cx), (fy, cy) = al.scale_intrinsics(
            [[100, 0, 50], [0, 100, 40], [0, 0, 1]], (200, 160), (100, 80))
        self.assertEqual((fx, cx, fy, cy), (50.0, 25.0, 50.0, 20.0))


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


if __name__ == "__main__":
    unittest.main()
