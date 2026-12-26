import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_compare"))

import candidate_geometry as cg

TIRE_RADIUS = 33.6


def ring(radius, y, centre=(0.0, 0.0, 0.0), count=32):
    return [(centre[0] + radius * math.cos(2 * math.pi * i / count),
             centre[1] + y,
             centre[2] + radius * math.sin(2 * math.pi * i / count))
            for i in range(count)]


def tire(disc_radius, disc_y, side=1, centre=(0.0, 0.0, 0.0)):
    """Tread and sidewall rings, plus a hub disc face on the outer side."""
    pts = []
    for y in (-12.3, 12.3):
        pts += ring(TIRE_RADIUS, y, centre) + ring(30.6, y, centre)
    if disc_radius is not None:
        pts += (ring(disc_radius, side * disc_y, centre)
                + ring(10.0, side * disc_y, centre))
    return pts


def bored_tire(disc_radius, disc_y, side=1, inner=(), recess=()):
    """tire() plus the bore edge the maintained model has at radius 26 on
    both sidewall planes."""
    pts = tire(disc_radius, disc_y, side)
    pts += ring(26.0, -12.3) + ring(26.0, 12.3)
    for radius in inner:
        pts += ring(radius, side * disc_y)
    for radius, y in recess:
        pts += ring(radius, side * y)
    return pts


def box(lo, hi):
    pts = [(x, y, z) for x in (lo[0], hi[0]) for y in (lo[1], hi[1])
           for z in (lo[2], hi[2])]
    edges = [(i, j) for i in range(8) for j in range(i + 1, 8)
             if sum(a != b for a, b in zip(pts[i], pts[j])) == 1]
    return pts, edges


PLATE, PLATE_EDGES = box((-80.0, -50.0, 10.0), (120.0, 50.0, 13.0))


def robot(*names):
    parts = {
        "BasePlate": list(PLATE),
        "Tire_Left": tire(26.0, 11.9, 1, (0.0, 63.6, 0.0)),
        "Tire_Right": tire(26.0, 11.9, -1, (0.0, -63.6, 0.0)),
        "Axle": box((-3.0, -70.0, -3.0), (3.0, 70.0, 3.0))[0],
    }
    return {n: parts[n] for n in (names or cg.PART_NAMES)}


def nulls(values):
    return {k for k, v in values.items() if v is None}


class HubTests(unittest.TestCase):
    def check(self, pts, side, diameter, face_y):
        result = cg.hub_measure(pts, (0.0, 0.0, 0.0), side, TIRE_RADIUS)
        self.assertIsNotNone(result)
        self.assertAlmostEqual(result[0], face_y, places=6)
        self.assertAlmostEqual(result[1], diameter, places=6)

    def test_recessed_disc(self):
        self.check(tire(26.0, 11.9), 1, 52.0, 11.9)

    def test_disc_flush_with_sidewall(self):
        self.check(tire(26.0, 12.3), 1, 52.0, 12.3)

    def test_smaller_disc(self):
        self.check(tire(22.0, 11.9), 1, 44.0, 11.9)

    def test_disc_below_old_band(self):
        self.check(tire(19.0, 11.9), 1, 38.0, 11.9)

    def test_no_disc(self):
        self.assertIsNone(cg.hub_measure(tire(None, 0.0), (0.0, 0.0, 0.0),
                                         1, TIRE_RADIUS))

    def test_right_side_mirror(self):
        self.check(tire(26.0, 11.9, side=-1), -1, 52.0, -11.9)

    def test_face_y_is_mean_of_unrounded_vertices(self):
        pts = ring(26.0, 75.50, count=4) + [(20.0, 75.54, 0.0)]
        self.check(pts, 1, 52.0, 75.508)


class BoreEdgeTests(unittest.TestCase):
    def measure(self, pts, side=1):
        return cg.hub_measure(pts, (0.0, 0.0, 0.0), side, TIRE_RADIUS)

    def test_bore_edge_is_not_the_hub_face(self):
        for side in (1, -1):
            face_y, diameter = self.measure(
                bored_tire(26.0, 11.9, side, inner=(22.5,)), side)
            self.assertAlmostEqual(face_y, side * 11.9)
            self.assertAlmostEqual(diameter, 52.0)

    def test_disc_smaller_than_bore(self):
        face_y, diameter = self.measure(bored_tire(22.0, 11.9))
        self.assertAlmostEqual(face_y, 11.9)
        self.assertAlmostEqual(diameter, 44.0)

    def test_flush_disc_with_recessed_spokes(self):
        face_y, diameter = self.measure(
            bored_tire(26.0, 12.3, inner=(22.5,), recess=((23.3, 10.9),)))
        self.assertAlmostEqual(face_y, 12.3)
        self.assertAlmostEqual(diameter, 52.0)

    def test_bore_edge_without_disc(self):
        for side in (1, -1):
            self.assertIsNone(self.measure(bored_tire(None, 0.0, side), side))

    def test_inner_side_is_ignored(self):
        self.assertIsNone(self.measure(tire(None, 0.0) + ring(26.0, -10.3)))


class PartSpecTests(unittest.TestCase):
    def test_names_and_paths(self):
        self.assertEqual(
            cg.parse_part_specs(["BasePlate=a.stl", "Axle=d=1/b.stl"]),
            {"BasePlate": "a.stl", "Axle": "d=1/b.stl"})

    def test_duplicate_name(self):
        for second in ("Tire_Left=b.stl", "Tire_Left=a.stl"):
            with self.assertRaisesRegex(ValueError, "more than once"):
                cg.parse_part_specs(["Tire_Left=a.stl", second])

    def test_missing_separator(self):
        with self.assertRaisesRegex(ValueError, "NAME=PATH"):
            cg.parse_part_specs(["BasePlate"])


class WidthTests(unittest.TestCase):
    def test_inside_and_outside_plate(self):
        self.assertAlmostEqual(cg.width_at_x(PLATE, PLATE_EDGES, 0.0), 100.0)
        self.assertIsNone(cg.width_at_x(PLATE, PLATE_EDGES, 500.0))

    def test_edge_in_section_plane_gives_section_end(self):
        pts = [(-10, 0, 0), (10, 0, 0), (0, -2, 0), (0, 2, 0)]
        edges = [(0, 1), (2, 3)]
        self.assertEqual(cg.width_at_x(pts, edges, 0.0), 4.0)


class FrameTests(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(cg.validate_frame(cg.part_centres(robot())), [])

    def test_swapped_sides(self):
        pts = robot()
        pts["Tire_Left"], pts["Tire_Right"] = (pts["Tire_Right"],
                                               pts["Tire_Left"])
        self.assertEqual(len(cg.validate_frame(cg.part_centres(pts))), 2)

    def test_shifted_origin(self):
        centres = {"Axle": [0.0, 0.0, 1.5]}
        self.assertEqual(len(cg.validate_frame(centres)), 1)
        self.assertEqual(cg.validate_frame({"Axle": [1.0, -1.0, 1.0]}), [])

    def test_midpoint_used_without_axle(self):
        centres = {"Tire_Left": [5.0, 60.0, 0.0],
                   "Tire_Right": [5.0, -60.0, 0.0]}
        self.assertEqual(len(cg.validate_frame(centres)), 1)

    def test_single_tire_checks_side_only(self):
        self.assertEqual(
            cg.validate_frame({"Tire_Right": [40.0, -60.0, 9.0]}), [])
        self.assertEqual(
            len(cg.validate_frame({"Tire_Right": [0.0, 60.0, 0.0]})), 1)

    def test_extract_raises_on_wrong_frame(self):
        pts = robot()
        pts["Axle"] = [(x + 20.0, y, z) for x, y, z in pts["Axle"]]
        with self.assertRaisesRegex(ValueError, "robot frame"):
            cg.extract_dimensions(pts, PLATE_EDGES)


class DimensionTests(unittest.TestCase):
    def test_range(self):
        cg.validate_dimensions((0, 0, 0), (206.3, 151.8, 67.2))
        for hi in ((0.2, 0.15, 0.07), (206300, 151800, 67200)):
            with self.assertRaisesRegex(ValueError, "--unit"):
                cg.validate_dimensions((0, 0, 0), hi)


class ExtractTests(unittest.TestCase):
    def extract(self, *names):
        return cg.extract_dimensions(robot(*names), PLATE_EDGES)

    def test_all_parts(self):
        values, notes = self.extract()
        self.assertEqual(nulls(values), set())
        self.assertEqual(len(notes), 2)
        self.assertIn("Tire_Left hub face plane at Y = 75.500", notes[0])
        expected = {
            "tire_diameter": 67.2, "tire_width": 24.6,
            "overall_width": 151.8, "tire_centre_spacing": 127.2,
            "plate_length": 200.0, "plate_end_to_tire_rear": 46.4,
            "plate_end_to_tire_front": 86.4, "plate_top_above_axle": 13.0}
        for name, value in expected.items():
            self.assertAlmostEqual(values[name], value, msg=name)
        self.assertAlmostEqual(values["hub_diameter"], 52.0)
        self.assertAlmostEqual(values["hub_face_spacing"], 151.0)
        self.assertAlmostEqual(values["plate_width"], 100.0)

    def test_overall_width_ignores_protruding_axle(self):
        pts = robot()
        pts["Axle"], _ = box((-3.0, -80.0, -3.0), (3.0, 80.0, 3.0))
        values, _ = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertAlmostEqual(values["overall_width"], 151.8)

    def test_overall_width_ignores_protruding_plate(self):
        pts = robot()
        pts["BasePlate"], edges = box((-80.0, -80.0, 10.0), (120.0, 80.0, 13.0))
        values, _ = cg.extract_dimensions(pts, edges)
        self.assertAlmostEqual(values["overall_width"], 151.8)

    def test_no_axle(self):
        values, notes = self.extract("BasePlate", "Tire_Left", "Tire_Right")
        self.assertEqual(nulls(values), set())
        self.assertAlmostEqual(values["plate_top_above_axle"], 13.0)
        self.assertTrue(any("Axle is missing" in n for n in notes))

    def test_no_plate(self):
        values, _ = self.extract("Tire_Left", "Tire_Right", "Axle")
        self.assertEqual(nulls(values), {
            "plate_width", "plate_length", "plate_end_to_tire_rear",
            "plate_end_to_tire_front", "plate_top_above_axle"})

    def test_one_tire(self):
        values, notes = self.extract("BasePlate", "Tire_Right", "Axle")
        self.assertEqual(nulls(values), {
            "overall_width", "tire_centre_spacing", "hub_face_spacing",
            "hub_diameter"})
        self.assertAlmostEqual(values["tire_diameter"], 67.2)
        self.assertTrue(any("Tire_Right" in n for n in notes))

    def test_hub_missing_on_one_side(self):
        pts = robot()
        pts["Tire_Right"] = tire(None, 0.0, centre=(0.0, -63.6, 0.0))
        values, notes = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertEqual(nulls(values),
                         {"hub_face_spacing", "hub_diameter"})
        self.assertTrue(any("no hub face plane" in n for n in notes))

    def test_plate_only(self):
        values, _ = self.extract("BasePlate")
        self.assertEqual(set(values) - nulls(values), {"plate_length"})

    def test_plate_not_crossing_axle(self):
        pts = robot()
        pts["BasePlate"] = [(x + 500.0, y, z) for x, y, z in PLATE]
        values, notes = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertEqual(nulls(values), {"plate_width"})
        self.assertTrue(any("does not cross" in n for n in notes))

    def test_combined(self):
        pts = {"Combined": [p for ps in robot().values() for p in ps]}
        values, notes = cg.extract_dimensions(pts, [])
        self.assertEqual(nulls(values), set(cg.ITEM_NAMES))
        self.assertTrue(any("combined" in n for n in notes))

    def test_invalid_part_sets(self):
        with self.assertRaises(ValueError):
            cg.extract_dimensions({"Wheel": PLATE}, [])
        with self.assertRaises(ValueError):
            cg.extract_dimensions({"Combined": PLATE, "Axle": PLATE}, [])


if __name__ == "__main__":
    unittest.main()
