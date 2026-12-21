import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_fitcheck"))
sys.path.insert(0, str(ROOT / "scripts" / "m17_checklist"))

import checklist_link as cl
import fitcheck as fc
import generate_checklist as gc
from fitcheck_steps import STEPS

FIXTURE = """\
\"\"\"Synthetic model fixture, not real measurements.\"\"\"
PLATE_THICKNESS_MM = 3.0     # [provisional] placeholder thickness
REAR_SLOT_LENGTH_MM = 12.0   # [estimated] visual only
MEASURED_MM = 10.0           # [measured] calipers
"""

FakeStep = namedtuple("FakeStep", "id params")


def entry(name, **kw):
    e = {"name": name, "value": 1.0, "provenance": "provisional", "source_file": "x.py", "note": ""}
    e.update(kw)
    return e


def write_json(directory, name, payload):
    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as f:
        if isinstance(payload, str):
            f.write(payload)
        else:
            json.dump(payload, f)
    return path


def checklist_payload(*entries):
    return {"schema": "m17-checklist/1", "entries": list(entries)}


class LinkTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name


class MockEndToEnd(LinkTestCase):
    def test_generate_load_link(self):
        model = write_json(self.dir, "model.py", FIXTURE)
        text = gc.render_json(gc.collect_entries([model]))
        path = write_json(self.dir, "checklist.json", text)
        entries = cl.load_checklist(path)
        report = cl.build_link_report(entries)
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["linked_count"], 1)
        self.assertEqual(report["unlinked_count"], 1)
        self.assertEqual(report["linked"][0]["name"], "PLATE_THICKNESS_MM")
        self.assertEqual(report["linked"][0]["matched_step_ids"], ["b1_thickness"])
        self.assertEqual([e["name"] for e in report["unlinked"]], ["REAR_SLOT_LENGTH_MM"])


class RealData(unittest.TestCase):
    def test_real_model_scripts(self):
        items = cl.link_entries(gc.collect_entries(None))
        thick = [e for e in items if e["name"] == "PLATE_THICKNESS_MM"]
        self.assertTrue(thick)
        self.assertTrue(any(e["matched_step_ids"] == ["b1_thickness"] for e in thick))
        unlinked = {e["name"] for e in items if not e["linked"]}
        self.assertIn("REAR_SLOT_LENGTH_MM", unlinked)
        width = [e for e in items if e["name"] == "PLATE_END_SECTION_WIDTH_MM"]
        self.assertTrue(width)
        self.assertTrue(all("b1_endwidth" in e["matched_step_ids"] for e in width))


class BracketSuffix(unittest.TestCase):
    def test_base_name(self):
        self.assertEqual(cl.base_name("SOME_MM[front]"), "SOME_MM")
        self.assertEqual(cl.base_name("PLAIN_MM"), "PLAIN_MM")
        self.assertEqual(cl.base_name("A[b][c]"), "A")

    def test_link_with_synthetic_steps(self):
        steps = (
            FakeStep("s1", (("SOME_MM[front]", "1"), ("OTHER_MM", "2"))),
            FakeStep("s2", (("SOME_MM[rear]", "1"), ("SOME_MM[front]", "1"))),
            FakeStep("s3", (("lower_case", "-"),)),
        )
        items = cl.link_entries([entry("SOME_MM"), entry("OTHER_MM"), entry("NOPE_MM")], steps)
        self.assertEqual(items[0]["matched_step_ids"], ["s1", "s2"])
        self.assertEqual(items[1]["matched_step_ids"], ["s1"])
        self.assertEqual(items[2]["matched_step_ids"], [])
        self.assertEqual([e["linked"] for e in items], [True, True, False])


class Purity(unittest.TestCase):
    def test_input_not_mutated(self):
        entries = [entry("PLATE_THICKNESS_MM"), entry("REAR_SLOT_LENGTH_MM")]
        snapshot = json.loads(json.dumps(entries))
        out = cl.link_entries(entries)
        self.assertEqual(entries, snapshot)
        self.assertNotIn("linked", entries[0])
        self.assertIsNot(out[0], entries[0])


class Validation(LinkTestCase):
    def test_invalid_payloads(self):
        good = entry("PLATE_THICKNESS_MM")
        bad_entry = {k: v for k, v in good.items() if k != "note"}
        cases = {
            "schema": {"schema": "other/1", "entries": []},
            "no_entries": {"schema": "m17-checklist/1"},
            "entries_not_list": {"schema": "m17-checklist/1", "entries": {}},
            "missing_key": checklist_payload(bad_entry),
            "entry_not_dict": checklist_payload("PLATE_THICKNESS_MM"),
            "not_object": [good],
            "name_not_string": checklist_payload(entry(123)),
            "name_null": checklist_payload(entry(None)),
        }
        for label, payload in cases.items():
            with self.subTest(label):
                path = write_json(self.dir, f"{label}.json", payload)
                with self.assertRaises(ValueError):
                    cl.load_checklist(path)

    def test_bad_json_and_missing_file(self):
        path = write_json(self.dir, "bad.json", "{not json")
        with self.assertRaises(ValueError):
            cl.load_checklist(path)
        with self.assertRaises(FileNotFoundError):
            cl.load_checklist(os.path.join(self.dir, "absent.json"))

    def test_valid(self):
        path = write_json(self.dir, "ok.json", checklist_payload(entry("A_MM")))
        self.assertEqual(cl.load_checklist(path), [entry("A_MM")])


class CliExitCodes(LinkTestCase):
    def run_main(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = cl.main(argv)
        return code, buf.getvalue()

    def test_unlinked_returns_1(self):
        path = write_json(self.dir, "c.json",
                          checklist_payload(entry("PLATE_THICKNESS_MM"), entry("REAR_SLOT_LENGTH_MM")))
        code, text = self.run_main([path])
        self.assertEqual(code, 1)
        self.assertIn("REAR_SLOT_LENGTH_MM", text)
        self.assertIn("PLATE_THICKNESS_MM -> b1_thickness", text)

    def test_all_linked_returns_0(self):
        path = write_json(self.dir, "c.json", checklist_payload(entry("PLATE_THICKNESS_MM")))
        code, text = self.run_main([path])
        self.assertEqual(code, 0)
        self.assertIn("Unlinked:\n  none", text)

    def test_steps_flag_adds_summary(self):
        path = write_json(self.dir, "c.json", checklist_payload(entry("PLATE_THICKNESS_MM")))
        code, text = self.run_main([path, "--steps"])
        self.assertEqual(code, 0)
        self.assertIn("By step:\n  b1_thickness: PLATE_THICKNESS_MM", text)

    def test_load_error_returns_2(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = cl.main([os.path.join(self.dir, "absent.json")])
        self.assertEqual(code, 2)
        self.assertIn("error", err.getvalue())

    def test_subprocess_unlinked_returns_1(self):
        path = write_json(self.dir, "c.json",
                          checklist_payload(entry("PLATE_THICKNESS_MM"), entry("REAR_SLOT_LENGTH_MM")))
        proc = subprocess.run(
            [sys.executable, "scripts/m17_fitcheck/checklist_link.py", path],
            cwd=ROOT, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertIn("REAR_SLOT_LENGTH_MM", proc.stdout)


class FitcheckIntegration(LinkTestCase):
    def checklist(self):
        return write_json(self.dir, "c.json",
                          checklist_payload(entry("PLATE_THICKNESS_MM"), entry("REAR_SLOT_LENGTH_MM")))

    def test_check_mode_summary_does_not_affect_exit_code(self):
        session = os.path.join(self.dir, "session.json")
        lines = []
        code = fc.main(["--file", session, "--check", "--checklist", self.checklist()], out=lines.append)
        text = "\n".join(lines)
        self.assertEqual(code, 1)  # all steps missing
        self.assertIn("=== Checklist link (separate from missing-data check) ===", text)
        self.assertIn("checklist: total 2, linked 1, unlinked 1", text)
        self.assertIn("unlinked: REAR_SLOT_LENGTH_MM", text)
        # Checklist output is printed after, and separate from, the missing-data report.
        self.assertLess(text.index("不足データチェック"), text.index("Checklist link"))

    def test_complete_session_still_returns_0_with_unlinked_entry(self):
        records = {
            s.id: {"part": s.part, "item": s.item, "status": "measured"}
            for s in STEPS
        }
        session = write_json(self.dir, "session.json",
                             {"schema": fc.SCHEMA, "created": "t", "updated": "t", "records": records})
        lines = []
        code = fc.main(["--file", session, "--check", "--checklist", self.checklist()], out=lines.append)
        text = "\n".join(lines)
        self.assertEqual(code, 0)
        self.assertIn("unlinked: REAR_SLOT_LENGTH_MM", text)
        self.assertIn("checklist: total 2, linked 1, unlinked 1", text)

    def test_check_output_unchanged_without_checklist(self):
        session = os.path.join(self.dir, "session.json")
        lines = []
        fc.main(["--file", session, "--check"], out=lines.append)
        self.assertNotIn("Checklist link", "\n".join(lines))

    def test_run_shows_summary_at_start(self):
        session = os.path.join(self.dir, "session.json")

        def eof(_prompt):
            raise EOFError

        lines = []
        code = fc.run(session, input_fn=eof, out=lines.append, checklist=self.checklist())
        text = "\n".join(lines)
        self.assertEqual(code, 130)
        self.assertIn("unlinked: REAR_SLOT_LENGTH_MM", text)
        self.assertLess(text.index(fc.INTRO), text.index("Checklist link"))

    def test_invalid_checklist_returns_2(self):
        session = os.path.join(self.dir, "session.json")
        bad = write_json(self.dir, "bad.json", {"schema": "nope", "entries": []})
        lines = []
        code = fc.main(["--file", session, "--check", "--checklist", bad], out=lines.append)
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
