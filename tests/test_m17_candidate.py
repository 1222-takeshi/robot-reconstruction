import itertools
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


def cross(radius, y):
    """Four vertices at exactly `radius` from the Y axis on the plane at y."""
    return [(radius, y, 0.0), (-radius, y, 0.0),
            (0.0, y, radius), (0.0, y, -radius)]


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

    def measure(self, pts, side=1, tire_radius=TIRE_RADIUS):
        return cg.hub_measure(pts, (0.0, 0.0, 0.0), side, tire_radius)

    def test_min_plane_vertex_count_boundary(self):
        self.assertIsNone(self.measure(cross(26.0, 11.9)[:3]))
        self.check(cross(26.0, 11.9), 1, 52.0, 11.9)

    def test_plane_min_radial_boundary(self):
        base = cross(26.0, 11.9)[:3]
        self.check(base + [(12.0, 11.9, 0.0)], 1, 52.0, 11.9)
        self.assertIsNone(self.measure(base + [(11.999, 11.9, 0.0)]))

    def test_hub_min_radial_boundary(self):
        self.check(cross(15.0, 11.9), 1, 30.0, 11.9)
        self.assertIsNone(self.measure(cross(14.999, 11.9)))

    def test_disc_margin_limit_boundary(self):
        # tire_radius 35.0 puts the limit at exactly 30.0 mm.
        result = self.measure(cross(30.0, 11.9), tire_radius=35.0)
        self.assertAlmostEqual(result[0], 11.9)
        self.assertAlmostEqual(result[1], 60.0)
        self.assertIsNone(self.measure(cross(30.001, 11.9), tire_radius=35.0))

    def test_plane_at_tire_centre_is_not_outer(self):
        pts = cross(26.0, 0.0) + cross(10.0, 0.0)
        for side in (1, -1):
            with self.subTest(side=side):
                self.assertIsNone(self.measure(pts, side))
        self.check(cross(26.0, 0.1) + cross(10.0, 0.1), 1, 52.0, 0.1)

    def test_planes_split_by_rounded_y(self):
        # 11.94 and 11.96 round to different 0.1 mm planes: the outer one
        # (with its own vertices only) is the face.
        self.check(cross(26.0, 11.94) + cross(22.0, 11.96), 1, 44.0, 11.96)
        # 11.86 and 11.94 round to the same plane: one face, mean Y.
        self.check(cross(26.0, 11.86) + cross(22.0, 11.94), 1, 52.0, 11.90)

    def test_uniform_rim_without_outer_vertices_qualifies(self):
        # The bare-ring rule needs vertices beyond the limit on the same
        # plane; a recessed rim alone is a hub face.
        self.check(tire(None, 0.0) + ring(26.0, 11.9), 1, 52.0, 11.9)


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

    def test_bare_ring_tolerance_boundary(self):
        outer = cross(TIRE_RADIUS, 12.3)
        self.assertIsNone(self.measure(
            outer + cross(26.0, 12.3) + cross(26.5, 12.3)))
        face_y, diameter = self.measure(
            outer + cross(26.0, 12.3) + cross(26.6, 12.3))
        self.assertAlmostEqual(face_y, 12.3)
        self.assertAlmostEqual(diameter, 53.2)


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

    def test_empty(self):
        self.assertEqual(cg.parse_part_specs([]), {})


class WidthTests(unittest.TestCase):
    def test_inside_and_outside_plate(self):
        self.assertAlmostEqual(cg.width_at_x(PLATE, PLATE_EDGES, 0.0), 100.0)
        self.assertIsNone(cg.width_at_x(PLATE, PLATE_EDGES, 500.0))

    def test_edge_in_section_plane_gives_section_end(self):
        pts = [(-10, 0, 0), (10, 0, 0), (0, -2, 0), (0, 2, 0)]
        edges = [(0, 1), (2, 3)]
        self.assertEqual(cg.width_at_x(pts, edges, 0.0), 4.0)

    def test_section_at_plate_ends(self):
        for x in (-80.0, 120.0):
            with self.subTest(x=x):
                self.assertAlmostEqual(
                    cg.width_at_x(PLATE, PLATE_EDGES, x), 100.0)
        for x in (-80.001, 120.001):
            with self.subTest(x=x):
                self.assertIsNone(cg.width_at_x(PLATE, PLATE_EDGES, x))

    def test_no_edges(self):
        self.assertIsNone(cg.width_at_x(PLATE, [], 0.0))

    def test_edge_endpoint_on_section_plane(self):
        # No edge lies in X = 0; the section is found only because an
        # edge that ends exactly on the plane counts.
        pts = [(-10, 0, 0), (0, -2, 0), (10, 0, 0), (0, 2, 0)]
        edges = [(0, 1), (1, 2), (2, 3), (3, 0)]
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

    def test_origin_tolerance_per_axis(self):
        for axis in range(3):
            for value in (1.001, -1.001):
                with self.subTest(axis=axis, value=value):
                    centre = [0.0, 0.0, 0.0]
                    centre[axis] = value
                    self.assertEqual(
                        len(cg.validate_frame({"Axle": centre})), 1)

    def test_tire_on_the_axle_plane_fails_side_check(self):
        for name, expected in (("Tire_Left", "expected > 0"),
                               ("Tire_Right", "expected < 0")):
            with self.subTest(tire=name):
                failures = cg.validate_frame({name: [0.0, 0.0, 0.0]})
                self.assertEqual(len(failures), 1)
                self.assertIn(expected, failures[0])

    def test_axle_takes_priority_over_tire_midpoint(self):
        centres = {"Axle": [0.0, 0.0, 0.0],
                   "Tire_Left": [5.0, 60.0, 0.0],
                   "Tire_Right": [5.0, -60.0, 0.0]}
        self.assertEqual(cg.validate_frame(centres), [])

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


class OrientationTests(unittest.TestCase):
    def transform(self, pts, transform_point):
        return {name: [transform_point(x, y, z) for x, y, z in points]
                for name, points in pts.items()}

    def test_valid(self):
        pts = robot()
        self.assertEqual(cg.validate_orientation(pts), [])
        self.assertIs(cg.check_frame(pts), True)

    def test_x_reflection_stops_frame_check_and_extraction(self):
        pts = self.transform(robot(), lambda x, y, z: (-x, y, z))
        reason = r"registered front/rear.*front gap 46\.400 mm, rear gap 86\.400 mm"
        with self.assertRaisesRegex(ValueError, reason):
            cg.check_frame(pts)
        with self.assertRaisesRegex(ValueError, reason):
            cg.extract_dimensions(pts, PLATE_EDGES)

    def test_z_reflection(self):
        pts = self.transform(robot(), lambda x, y, z: (x, y, -z))
        with self.assertRaisesRegex(
                ValueError, r"registered up/down.*centre Z -11\.500 mm, "
                            r"reference Z 0\.000 mm"):
            cg.check_frame(pts)

    def test_z_reflected_plate_with_nan(self):
        pts = robot()
        pts["BasePlate"] = [(x, y, -z) for x, y, z in pts["BasePlate"]]
        x, y, _ = pts["BasePlate"][0]
        pts["BasePlate"][0] = (x, y, math.nan)
        with self.assertRaisesRegex(ValueError, "non-finite coordinate in BasePlate"):
            cg.check_frame(pts)

    def test_tire_with_nan_without_plate(self):
        pts = robot("Tire_Left", "Tire_Right", "Axle")
        x, y, _ = pts["Tire_Left"][0]
        pts["Tire_Left"][0] = (x, y, math.nan)
        with self.assertRaisesRegex(ValueError, "non-finite coordinate in Tire_Left"):
            cg.check_frame(pts)

    def test_half_turn_about_y_reports_both_reasons(self):
        pts = self.transform(robot(), lambda x, y, z: (-x, y, -z))
        with self.assertRaises(ValueError) as caught:
            cg.check_frame(pts)
        self.assertIn("registered front/rear", str(caught.exception))
        self.assertIn("registered up/down", str(caught.exception))

    def test_swap_x_and_z(self):
        pts = self.transform(robot(), lambda x, y, z: (z, y, x))
        with self.assertRaisesRegex(
                ValueError, r"BasePlate length is not aligned with X.*"
                            r"X extent 3\.000 mm, Z extent 200\.000 mm"):
            cg.check_frame(pts)

    def test_front_rear_tolerance_boundaries(self):
        pts = robot()
        for difference in (-1.0, 0.0, 1.0):
            with self.subTest(difference=difference):
                pts["BasePlate"], _ = box((-100.0, -50.0, 10.0),
                                          (100.0 + difference, 50.0, 13.0))
                with self.assertRaisesRegex(
                        ValueError, r"cannot verify front/rear.*nearly equal.*"
                                    r"front gap .* mm, rear gap 66\.400 mm"):
                    cg.check_frame(pts)

        pts["BasePlate"], _ = box((-100.0, -50.0, 10.0),
                                  (101.001, 50.0, 13.0))
        self.assertEqual(cg.validate_orientation(pts), [])

    def test_plate_centre_at_reference_height(self):
        pts = robot()
        pts["BasePlate"], _ = box((-80.0, -50.0, -1.5), (120.0, 50.0, 1.5))
        with self.assertRaisesRegex(ValueError, "cannot verify up/down"):
            cg.check_frame(pts)

    def test_up_down_tolerance_boundaries(self):
        pts = robot()
        for height, reason in ((-1.001, "registered up/down"),
                               (-1.0, "cannot verify up/down"),
                               (1.0, "cannot verify up/down")):
            with self.subTest(height=height):
                pts["BasePlate"], _ = box((-80.0, -50.0, height - 1.5),
                                          (120.0, 50.0, height + 1.5))
                with self.assertRaisesRegex(ValueError, reason):
                    cg.check_frame(pts)

        pts["BasePlate"], _ = box((-80.0, -50.0, 1.001 - 1.5),
                                  (120.0, 50.0, 1.001 + 1.5))
        self.assertEqual(cg.validate_orientation(pts), [])

    def test_plate_with_equal_x_and_z_extents(self):
        pts = robot("BasePlate")
        pts["BasePlate"], _ = box((-80.0, -50.0, 10.0), (120.0, 50.0, 210.0))
        with self.assertRaisesRegex(ValueError, "BasePlate length is not aligned with X"):
            cg.check_frame(pts)

    def test_plate_x_extent_just_above_z_extent(self):
        pts = robot("BasePlate")
        pts["BasePlate"], _ = box((-80.0, -50.0, 10.0), (120.0, 50.0, 209.999))
        self.assertEqual(cg.validate_orientation(pts), [])

    def test_degenerate_plate(self):
        pts = robot("BasePlate")
        pts["BasePlate"] = [(0.0, 0.0, 12.0)]
        with self.assertRaisesRegex(
                ValueError, r"BasePlate length is not aligned with X.*"
                            r"X extent 0\.000 mm, Z extent 0\.000 mm"):
            cg.check_frame(pts)

    def test_infinite_coordinates(self):
        for name in ("BasePlate", "Axle"):
            for value in (math.inf, -math.inf):
                with self.subTest(part=name, value=value):
                    pts = robot()
                    x, y, _ = pts[name][0]
                    pts[name][0] = (x, y, value)
                    with self.assertRaisesRegex(
                            ValueError, f"non-finite coordinate in {name}"):
                        cg.check_frame(pts)

    def test_axle_takes_priority_over_tires_for_height(self):
        # With the tires raised to the plate centre, the tire average would
        # leave up/down unverifiable; the Axle is the reference instead.
        pts = robot()
        for name in cg.TIRE_NAMES:
            pts[name] = [(x, y, z + 11.5) for x, y, z in pts[name]]
        self.assertEqual(cg.validate_orientation(pts), [])
        self.assertIs(cg.check_frame(pts), True)

    def test_tires_provide_height_reference_without_axle(self):
        pts = robot("BasePlate", "Tire_Left", "Tire_Right")
        # The tire-centre average is at Z = 0.5 mm.
        pts["Tire_Left"] = [(x, y, z - 19.5) for x, y, z in pts["Tire_Left"]]
        pts["Tire_Right"] = [(x, y, z + 20.5) for x, y, z in pts["Tire_Right"]]
        pts["BasePlate"], _ = box((-80.0, -50.0, -0.25), (120.0, 50.0, 2.75))
        with self.assertRaisesRegex(
                ValueError, r"cannot verify up/down.*plate centre Z 1\.250 mm, "
                            r"reference Z 0\.500 mm"):
            cg.check_frame(pts)
        pts["BasePlate"] = [(x, y, -z) for x, y, z in pts["BasePlate"]]
        with self.assertRaisesRegex(ValueError, "registered up/down"):
            cg.check_frame(pts)

    def test_one_tire_is_enough_for_front_rear_check(self):
        for name in cg.TIRE_NAMES:
            with self.subTest(tire=name):
                pts = self.transform(robot("BasePlate", name),
                                     lambda x, y, z: (-x, y, z))
                with self.assertRaisesRegex(ValueError, "registered front/rear"):
                    cg.check_frame(pts)

    def test_plate_and_axle(self):
        pts = robot("BasePlate", "Axle")
        self.assertEqual(cg.validate_orientation(pts), [])
        self.assertIs(cg.check_frame(pts), True)
        pts["BasePlate"] = [(x, y, -z) for x, y, z in pts["BasePlate"]]
        with self.assertRaisesRegex(ValueError, "registered up/down"):
            cg.check_frame(pts)

    def test_plate_only(self):
        pts = robot("BasePlate")
        self.assertEqual(cg.validate_orientation(pts), [])
        self.assertIs(cg.check_frame(pts), False)
        swapped = self.transform(pts, lambda x, y, z: (z, y, x))
        with self.assertRaisesRegex(ValueError, "length is not aligned with X"):
            cg.check_frame(swapped)

    def test_no_plate(self):
        pts = robot("Tire_Left", "Tire_Right", "Axle")
        self.assertEqual(cg.validate_orientation(pts), [])
        self.assertIs(cg.check_frame(pts), True)


class DimensionTests(unittest.TestCase):
    def test_range(self):
        cg.validate_dimensions((0, 0, 0), (206.3, 151.8, 67.2))
        for hi in ((0.2, 0.15, 0.07), (206300, 151800, 67200)):
            with self.assertRaisesRegex(ValueError, "--unit"):
                cg.validate_dimensions((0, 0, 0), hi)

    def test_range_boundaries(self):
        for largest in (10.0, 5000.0):
            with self.subTest(largest=largest):
                cg.validate_dimensions((0, 0, 0), (largest, 0.0, 0.0))
        for largest in (9.999, 5000.001):
            with self.subTest(largest=largest):
                with self.assertRaisesRegex(ValueError, "--unit"):
                    cg.validate_dimensions((0, 0, 0), (largest, 0.0, 0.0))

    def test_non_finite_extent_is_rejected_on_any_axis(self):
        for hi in ((math.nan, 0.0, 0.0), (math.nan, 206.0, 0.0),
                   (206.0, math.nan, 0.0), (206.0, 0.0, math.nan),
                   (206.0, math.inf, 0.0)):
            with self.subTest(hi=hi):
                with self.assertRaisesRegex(ValueError, "non-finite"):
                    cg.validate_dimensions((0.0, 0.0, 0.0), hi)

    def outcome(self, pts):
        try:
            cg.validate_dimensions(*cg.bounds(pts))
        except ValueError as error:
            return str(error)
        return None

    def test_non_finite_result_ignores_vertex_order(self):
        finite = [(0.0, 0.0, 0.0), (206.0, 100.0, 50.0)]
        cases = [[tuple(value if i == axis else 1.0 for i in range(3))]
                 for axis in range(3)
                 for value in (math.nan, math.inf, -math.inf)]
        cases.append([(math.nan, 1.0, 1.0), (math.inf, 1.0, 1.0),
                      (-math.inf, 1.0, 1.0)])
        for extra in cases:
            with self.subTest(extra=extra):
                outcomes = {self.outcome(list(order)) for order in
                            itertools.permutations(finite + extra)}
                self.assertEqual(len(outcomes), 1, outcomes)
                self.assertIn("non-finite", outcomes.pop() or "")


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

    def test_unknown_part_is_reported_before_frame_check(self):
        pts = robot()
        pts["Axle"] = [(x + 20.0, y, z) for x, y, z in pts["Axle"]]
        pts["Wheel"] = list(PLATE)
        with self.assertRaisesRegex(ValueError, r"unknown parts: \['Wheel'\]"):
            cg.extract_dimensions(pts, PLATE_EDGES)

    def test_combined_mixed_with_unknown_part(self):
        with self.assertRaisesRegex(ValueError, "Combined cannot be mixed"):
            cg.extract_dimensions({"Combined": PLATE, "Wheel": PLATE}, [])

    def test_non_finite_coordinate_stops_extraction(self):
        for value in (math.nan, math.inf, -math.inf):
            with self.subTest(value=value):
                pts = robot()
                x, y, _ = pts["Axle"][0]
                pts["Axle"][0] = (x, y, value)
                with self.assertRaisesRegex(
                        ValueError, "non-finite coordinate in Axle"):
                    cg.extract_dimensions(pts, PLATE_EDGES)

    def test_tire_size_comes_from_tire_left(self):
        pts = robot()
        pts["Tire_Right"] = [(1.1 * x, y, z) for x, y, z in pts["Tire_Right"]]
        values, notes = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertAlmostEqual(values["tire_diameter"], 67.2)
        self.assertAlmostEqual(values["tire_width"], 24.6)
        self.assertFalse(any("measured on Tire_Right" in n for n in notes))

    def test_hub_values_combine_both_sides(self):
        pts = robot()
        pts["Tire_Right"] = tire(22.0, 11.9, -1, (0.0, -63.6, 0.0))
        values, notes = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertAlmostEqual(values["hub_diameter"], 48.0)
        self.assertAlmostEqual(values["hub_face_spacing"], 151.0)
        self.assertIn("Tire_Right hub face plane at Y = -75.500 mm, "
                      "diameter 44.000 mm", notes)

    def test_hub_note_kept_for_the_side_that_has_one(self):
        pts = robot()
        pts["Tire_Right"] = tire(None, 0.0, centre=(0.0, -63.6, 0.0))
        _, notes = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertIn("Tire_Left hub face plane at Y = 75.500 mm, "
                      "diameter 52.000 mm", notes)
        self.assertFalse(any(n.startswith("Tire_Right hub") for n in notes))

    def test_axle_is_the_height_reference_for_plate_top(self):
        pts = robot()
        for name in cg.TIRE_NAMES:
            pts[name] = [(x, y, z + 11.5) for x, y, z in pts[name]]
        values, _ = cg.extract_dimensions(pts, PLATE_EDGES)
        self.assertAlmostEqual(values["plate_top_above_axle"], 13.0)

    def test_left_tire_only_without_axle(self):
        values, notes = self.extract("BasePlate", "Tire_Left")
        self.assertEqual(nulls(values), {
            "overall_width", "tire_centre_spacing", "hub_face_spacing",
            "hub_diameter"})
        expected = {"tire_diameter": 67.2, "plate_end_to_tire_rear": 46.4,
                    "plate_end_to_tire_front": 86.4,
                    "plate_top_above_axle": 13.0, "plate_width": 100.0}
        for name, value in expected.items():
            self.assertAlmostEqual(values[name], value, msg=name)
        self.assertIn("plate_end_to_tire_rear, plate_end_to_tire_front "
                      "use Tire_Left only", notes)
        self.assertIn("plate_width, plate_top_above_axle use the tire "
                      "centres because Axle is missing", notes)
        self.assertFalse(any("measured on Tire_Right" in n for n in notes))

    def test_axle_only(self):
        values, notes = self.extract("Axle")
        self.assertEqual(nulls(values), set(cg.ITEM_NAMES))
        self.assertIn("plate_width, plate_length, plate_end_to_tire_rear, "
                      "plate_end_to_tire_front, plate_top_above_axle not "
                      "extractable: no BasePlate", notes)

    def test_invalid_part_sets(self):
        with self.assertRaises(ValueError):
            cg.extract_dimensions({"Wheel": PLATE}, [])
        with self.assertRaises(ValueError):
            cg.extract_dimensions({"Combined": PLATE, "Axle": PLATE}, [])


if __name__ == "__main__":
    unittest.main()
