import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "m17_scorer"))

from score_logic import (
    DIMENSION_KEYS,
    coaxial_check,
    export_checks,
    interpenetration_fail,
    obj_to_imported,
    parse_obj_objects,
    perturbation_expected_check,
)
from score_run import REFS


def assembly_obj(*, right_z_offset=0.0, scale=1.0, named=True):
    # The axle is centred at X=Y=0 and shares the tires' Z=0.013 m.
    bounds = {
        "BasePlate": ((-0.1, -0.05, 0.02), (0.1, 0.05, 0.03)),
        "Tire_Left": ((-0.0336, -0.0759, -0.0206), (0.0336, -0.0513, 0.0466)),
        "Tire_Right": (
            (-0.0336, 0.0513, -0.0206 + right_z_offset),
            (0.0336, 0.0759, 0.0466 + right_z_offset),
        ),
        "Axle": ((-0.005, -0.0755, 0.008), (0.005, 0.0755, 0.018)),
    }
    lines = []
    for name, vertices in bounds.items():
        if named:
            lines.append(f"o {name}")
        for vertex in vertices:
            lines.append("v " + " ".join(str(c * scale) for c in vertex))
    return "\n".join(lines)


def imported_centres(text):
    return {
        name: obj_to_imported(stats["centre_obj_mm"])
        for name, stats in parse_obj_objects(text).items()
    }


class GeometryTests(unittest.TestCase):
    def test_good_assembly_and_old_axis_regression(self):
        centres = imported_centres(assembly_obj())
        axle = centres["Axle"]
        old_ok = all(
            abs(centres[tire][axis] - axle[axis]) <= 0.5
            for tire in ("Tire_Left", "Tire_Right")
            for axis in (0, 2)
        )
        self.assertFalse(old_ok)
        self.assertTrue(coaxial_check(centres)[0])

    def test_vertical_tire_offset_fails(self):
        centres = imported_centres(assembly_obj(right_z_offset=0.002))
        ok, details = coaxial_check(centres)
        self.assertFalse(ok)
        self.assertAlmostEqual(details["offsets_mm"]["Tire_Right"][1], -2.0)

    def test_prefixes_and_missing_part(self):
        centres = {name + ".001": centre for name, centre in
                   imported_centres(assembly_obj()).items()}
        self.assertTrue(coaxial_check(centres)[0])
        del centres["Axle.001"]
        self.assertEqual(coaxial_check(centres), (False, {"missing_parts": ["Axle"]}))

    def test_unnamed_vertices(self):
        parsed = parse_obj_objects("v 0 0 0\nv 0.002 0.004 0.006\n" + assembly_obj())
        self.assertEqual(parsed[""], {
            "centre_obj_mm": [1.0, 2.0, 3.0],
            "bbox_obj_mm": {"x": [0.0, 2.0], "y": [0.0, 4.0], "z": [0.0, 6.0]},
            "n_vertices": 2,
        })

    def test_empty_object_record(self):
        parsed = parse_obj_objects("o Empty\no Full\nv 0 0 0\nv 0.002 0 0\n")
        self.assertIsNone(parsed["Empty"]["centre_obj_mm"])
        self.assertEqual(parsed["Empty"]["n_vertices"], 0)
        self.assertEqual(parsed["Full"]["n_vertices"], 2)

    def test_x_offset_fails(self):
        # An offset along OBJ X (imported axis 0, perpendicular to the
        # axle) must fail coaxiality just like an offset in OBJ Z.
        text = assembly_obj().replace(
            "v 0.0336 0.0513 -0.0206", "v 0.0356 0.0513 -0.0206").replace(
            "v 0.0336 0.0759 0.0466", "v 0.0356 0.0759 0.0466")
        centres = imported_centres(text)
        self.assertFalse(coaxial_check(centres)[0])

    def test_malformed_vertex_lines_do_not_crash(self):
        parsed = parse_obj_objects("o P\nv a b c\nv 0 0\nv 0 0 0\nv 0.001 0 0\n")
        self.assertEqual(parsed["P"]["n_vertices"], 2)

    def test_interpenetration(self):
        # The axle-tire coaxial joint is exempt, suffixes tolerated.
        self.assertEqual(interpenetration_fail({"Axle|Tire_Left": 10}), (False, []))
        self.assertEqual(interpenetration_fail({"Axle.001|Tire_Right.002": 3}), (False, []))
        # Everything else overlapping fails.
        self.assertTrue(interpenetration_fail({"Tire_Left|Tire_Right": 1})[0])
        self.assertTrue(interpenetration_fail({"BasePlate.001|Axle.001": 1})[0])
        self.assertTrue(interpenetration_fail({"BasePlate|Tire_Left": 1})[0])
        self.assertTrue(interpenetration_fail({"Extra|Tire_Left": 1})[0])
        self.assertEqual(interpenetration_fail({"BasePlate|Tire_Left": 0}), (False, []))

    def test_obj_export(self):
        good = export_checks(assembly_obj())
        self.assertTrue(good["unit_ok"])
        self.assertTrue(good["objects_ok"])
        self.assertFalse(export_checks(assembly_obj(scale=1000))["unit_ok"])
        unnamed = export_checks(assembly_obj(named=False))
        self.assertTrue(unnamed["unit_ok"])
        self.assertFalse(unnamed["objects_ok"])
        # An empty `o` record does not satisfy a part, and a merely
        # prefixed name (AxleMount) is not the Axle.
        empty_part = assembly_obj().replace(
            "o BasePlate\nv ", "o BasePlate\no Decoy\nv ", 1)
        self.assertFalse(export_checks(empty_part)["objects_ok"])
        renamed = assembly_obj().replace("o Axle", "o AxleMount")
        self.assertFalse(export_checks(renamed)["objects_ok"])


class PerturbationTests(unittest.TestCase):
    def test_expected_shifts(self):
        self.assertEqual(set(DIMENSION_KEYS), set(REFS))
        for name, target, delta, cases in (
            ("plate_length+10", "plate_length_mm", 10, (
                (5, 5, {}, True),
                (0, 10, {}, True),
                (10, 0, {}, True),
                (0, 0, {}, False),
                (5, 5, {"plate_width_mm": 3}, False),
            )),
            ("tire_diameter+4", "tire_diameter_mm", 4, (
                (-2, -2, {}, True),
                (2, 2, {}, False),
                (-2, -2, {"hub_diameter_mm": 3}, False),
            )),
        ):
            for rear, front, extra, expected in cases:
                with self.subTest(name=name, rear=rear, front=front, extra=extra):
                    shifts = {
                        target: delta,
                        "plate_end_to_tire_rear_mm": rear,
                        "plate_end_to_tire_front_mm": front,
                        **extra,
                    }
                    pert = {key: value + shifts.get(key, 0) for key, value in REFS.items()}
                    ok, details = perturbation_expected_check(name, REFS, pert)
                    self.assertEqual(ok, expected, details)

    def test_expected_shifts_more_cases(self):
        def run(name, target, delta, shifts):
            pert = {k: v + shifts.get(k, 0) for k, v in REFS.items()}
            return perturbation_expected_check(name, REFS, pert)[0]
        # End gaps out of range although the sum is +10.
        self.assertFalse(run("plate_length+10", "plate_length_mm", 10,
            {"plate_length_mm": 10, "plate_end_to_tire_rear_mm": -2,
             "plate_end_to_tire_front_mm": 12}))
        # End gaps in range but the sum is not +10.
        self.assertFalse(run("plate_length+10", "plate_length_mm", 10,
            {"plate_length_mm": 10, "plate_end_to_tire_rear_mm": 4,
             "plate_end_to_tire_front_mm": 4}))
        # The perturbed dimension itself shifts by the wrong amount.
        self.assertFalse(run("plate_length+10", "plate_length_mm", 10,
            {"plate_length_mm": 8, "plate_end_to_tire_rear_mm": 5,
             "plate_end_to_tire_front_mm": 5}))
        # tire_centre_spacing is reported but not gated: a (contrived)
        # spacing shift alone does not fail the perturbation gate.
        self.assertTrue(run("plate_length+10", "plate_length_mm", 10,
            {"plate_length_mm": 10, "plate_end_to_tire_rear_mm": 5,
             "plate_end_to_tire_front_mm": 5, "tire_centre_spacing_mm": 3}))

    def test_missing_values_fail(self):
        valid_pert = {
            **REFS,
            "plate_length_mm": REFS["plate_length_mm"] + 10,
            "plate_end_to_tire_rear_mm": REFS["plate_end_to_tire_rear_mm"] + 5,
            "plate_end_to_tire_front_mm": REFS["plate_end_to_tire_front_mm"] + 5,
        }
        for key in DIMENSION_KEYS:
            with self.subTest(key=key):
                base = {**REFS, key: None}
                pert = {k: v for k, v in valid_pert.items() if k != key}
                if key == "tire_centre_spacing_mm":
                    # Consistency dimension (rubric v2 B1): reported,
                    # not gated, so its absence cannot fail gate 2.
                    self.assertTrue(perturbation_expected_check("plate_length+10", base, valid_pert)[0])
                    self.assertTrue(perturbation_expected_check("plate_length+10", REFS, pert)[0])
                    continue
                self.assertFalse(perturbation_expected_check("plate_length+10", base, valid_pert)[0])
                self.assertFalse(perturbation_expected_check("plate_length+10", REFS, pert)[0])
                dim_pert = {**REFS,
                            "tire_diameter_mm": REFS["tire_diameter_mm"] + 4,
                            "plate_end_to_tire_rear_mm": REFS["plate_end_to_tire_rear_mm"] - 2,
                            "plate_end_to_tire_front_mm": REFS["plate_end_to_tire_front_mm"] - 2}
                pert_d = {k: v for k, v in dim_pert.items() if k != key}
                self.assertFalse(perturbation_expected_check("tire_diameter+4", REFS, pert_d)[0])


if __name__ == "__main__":
    unittest.main()
