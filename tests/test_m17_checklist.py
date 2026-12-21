import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_checklist"))

import generate_checklist as gc

FIXTURE = """\
\"\"\"Synthetic model fixture, not real measurements.\"\"\"
MEASURED_MM = 10.0          # [measured] calipers
DERIVED_MM = 5.0            # [derived] arithmetic
PROVISIONAL_MM = 3.0        # [provisional] placeholder thickness
                            # needs calipers before mating
ESTIMATED_MM = -2.5         # [estimated] visual only
# [provisional] tag in a comment block directly above
BLOCK_TAGGED_MM = 4.0
UNTAGGED_MM = 1.0           # [design] design choice
EXPRESSION_MM = PROVISIONAL_MM + 1.0  # [provisional] computed expression
NO_TAG_MM = 6.0
"""


class ExtractTest(unittest.TestCase):
    def test_extracts_only_provisional_and_estimated(self):
        entries = gc.extract_entries_from_source(FIXTURE, "fixture.py")
        by_name = {entry["name"]: entry for entry in entries}

        self.assertEqual(set(by_name), {
            "PROVISIONAL_MM", "ESTIMATED_MM", "BLOCK_TAGGED_MM",
        })
        self.assertNotIn("MEASURED_MM", by_name)
        self.assertNotIn("DERIVED_MM", by_name)
        self.assertNotIn("UNTAGGED_MM", by_name)
        self.assertNotIn("EXPRESSION_MM", by_name)
        self.assertNotIn("NO_TAG_MM", by_name)

        self.assertEqual(by_name["PROVISIONAL_MM"]["value"], 3.0)
        self.assertEqual(by_name["PROVISIONAL_MM"]["provenance"], "provisional")
        self.assertEqual(
            by_name["PROVISIONAL_MM"]["note"],
            "placeholder thickness needs calipers before mating",
        )
        self.assertEqual(by_name["PROVISIONAL_MM"]["source_file"], "fixture.py")

        self.assertEqual(by_name["ESTIMATED_MM"]["value"], -2.5)
        self.assertEqual(by_name["ESTIMATED_MM"]["provenance"], "estimated")
        self.assertEqual(by_name["ESTIMATED_MM"]["note"], "visual only")

        self.assertEqual(by_name["BLOCK_TAGGED_MM"]["value"], 4.0)
        self.assertEqual(by_name["BLOCK_TAGGED_MM"]["provenance"], "provisional")
        self.assertEqual(by_name["BLOCK_TAGGED_MM"]["note"], "tag in a comment block directly above")


class CliTest(unittest.TestCase):
    def _write(self, directory, name, text):
        path = Path(directory) / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_json_output_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "mock_model.py", FIXTURE)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = gc.main(["--model-script", str(path), "--format", "json"])
        self.assertEqual(rc, 0)
        payload = json.loads(out.getvalue())
        entries = payload["entries"]
        self.assertEqual(
            [entry["name"] for entry in entries],
            ["BLOCK_TAGGED_MM", "ESTIMATED_MM", "PROVISIONAL_MM"],
        )
        self.assertTrue(all("measured" not in e["provenance"] for e in entries))

    def test_markdown_output_and_out_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self._write(tmp, "mock_model.py", FIXTURE)
            out_path = Path(tmp) / "checklist.md"
            rc = gc.main([
                "--model-script", str(path),
                "--format", "markdown",
                "--out", str(out_path),
            ])
            self.assertEqual(rc, 0)
            text = out_path.read_text(encoding="utf-8")
        self.assertIn("`PROVISIONAL_MM`", text)
        self.assertIn("provisional", text)
        self.assertIn("`ESTIMATED_MM`", text)
        self.assertIn("estimated", text)
        self.assertNotIn("MEASURED_MM", text)
        self.assertNotIn("DERIVED_MM", text)
        self.assertLess(text.index("`BLOCK_TAGGED_MM`"), text.index("`PROVISIONAL_MM`"))

    def test_ordering_deterministic_by_file_then_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            path_b = self._write(
                tmp,
                "b_model.py",
                "BETA_MM = 2.0  # [estimated] b\nALPHA_MM = 1.0  # [provisional] a\n",
            )
            path_a = self._write(
                tmp,
                "a_model.py",
                "ZETA_MM = 4.0  # [estimated] z\n",
            )
            first = gc.collect_entries([str(path_b), str(path_a)])
            second = gc.collect_entries([str(path_a), str(path_b)])
        self.assertEqual(first, second)
        self.assertEqual(
            [(entry["source_file"], entry["name"]) for entry in first],
            [
                (path_a.as_posix(), "ZETA_MM"),
                (path_b.as_posix(), "ALPHA_MM"),
                (path_b.as_posix(), "BETA_MM"),
            ],
        )
        self.assertEqual(gc.render_markdown(first), gc.render_markdown(second))
        self.assertEqual(gc.render_json(first), gc.render_json(second))

    def test_real_base_script_reports_plate_thickness_provisional(self):
        base_script = ROOT / "scripts" / "m17_model" / "build_robot_base.py"
        entries = gc.collect_entries([str(base_script)])
        by_name = {entry["name"]: entry for entry in entries}
        self.assertIn("PLATE_THICKNESS_MM", by_name)
        self.assertEqual(by_name["PLATE_THICKNESS_MM"]["value"], 3.0)
        self.assertEqual(by_name["PLATE_THICKNESS_MM"]["provenance"], "provisional")
        self.assertIn("placeholder", by_name["PLATE_THICKNESS_MM"]["note"])
        self.assertNotIn("TIRE_DIAMETER_MM", by_name)
        self.assertNotIn("TIRE_CENTRE_SPACING_MM", by_name)

    def test_default_scripts_are_scanned(self):
        entries = gc.collect_entries(None)
        names = {entry["name"] for entry in entries}
        self.assertIn("PLATE_THICKNESS_MM", names)
        self.assertIn("BATTERY_BOX_X_MM", names)
        self.assertTrue(any(e["source_file"].endswith("build_robot_top.py") for e in entries))
        self.assertNotIn("TIRE_DIAMETER_MM", names)
        self.assertNotIn("FOOT_X_MM", names)  # [design], not on the checklist


if __name__ == "__main__":
    unittest.main()
