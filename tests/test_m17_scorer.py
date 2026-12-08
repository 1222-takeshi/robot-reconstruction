import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "m17_scorer"))

from score_logic import (
    DIMENSION_KEYS,
    coaxial_check,
    export_checks,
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

    def test_obj_export(self):
        good = export_checks(assembly_obj())
        self.assertTrue(good["unit_ok"])
        self.assertTrue(good["objects_ok"])
        self.assertFalse(export_checks(assembly_obj(scale=1000))["unit_ok"])
        unnamed = export_checks(assembly_obj(named=False))
        self.assertTrue(unnamed["unit_ok"])
        self.assertFalse(unnamed["objects_ok"])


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
                self.assertFalse(perturbation_expected_check("plate_length+10", base, valid_pert)[0])
                self.assertFalse(perturbation_expected_check("plate_length+10", REFS, pert)[0])


if __name__ == "__main__":
    unittest.main()
