import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_fitcheck"))

import fitcheck as fc
from fitcheck_steps import STEPS

# Synthetic dummy answers (not real measurements), in STEPS order.
ANSWERS = {
    "a1_slicer": ["40", "90", "49"],
    "a1_postprint": ["y"] * 3,
    "a2_seat": ["y"] * 4,
    "a2_gap": ["15"],
    "a3_photos": ["y"] * 5,
    "b1_pitch": ["5", "33", "25"],
    "b1_endwidth": ["110", "109"],
    "b1_thickness": ["3.1"],
    "b1_patches": ["y"] * 8 + [""],
    "b1_clamp": ["y", "straight edge", "3.1", "3.0"],
    "b1_fixing": ["1", "y"],
    "b2_battery": ["55", "91", "30", "86", "0", "wire to mount"],
    "b2_battery_h": ["25.5", "0.4"],
    "b2_board": ["50", "20", "1.6", "3.4", "42.15", "8", "2"],
    "b2_connector": ["14", "12", "83.15", "32", "1"],
    "b2_connector_h": ["9"],
    "b3_motor_bottom": ["19.6"],
    "b3_caster_height": ["43.8", "17.6"],
    "b3_motor": ["32", "22", "38", "38.5", "16", "-16"],
    "b3_caster": ["33.15", "0", "16", "16"],
    "b3_caster_ball": ["y", "20"],
    "b3_caster_attach": ["screws", "none"],
    "c_feel": ["2"],
}


def lines(*step_ids, overrides=None):
    overrides = overrides or {}
    return [x for s in STEPS if s.id in step_ids for x in overrides.get(s.id, ANSWERS[s.id])]


class Runner:
    """Feeds scripted lines; raises EOFError when exhausted (= interruption)."""

    def __init__(self, scripted):
        self.scripted = list(scripted)
        self.prompts = []
        self.out = []

    def input(self, prompt):
        self.prompts.append(prompt)
        if not self.scripted:
            raise EOFError
        return self.scripted.pop(0)

    def run(self, path, **kw):
        return fc.run(path, self.input, self.out.append, **kw)

    @property
    def text(self):
        return "\n".join(self.out)


class FitcheckTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = str(Path(self._tmp.name) / "session.json")

    def load(self):
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)["records"]

    def test_answers_cover_all_steps_in_order(self):
        self.assertEqual([s.id for s in STEPS], list(ANSWERS))

    def test_steps_match_guide_parameters(self):
        guide = (ROOT / "docs" / "m17-fitcheck" / "session-guide.md").read_text(encoding="utf-8")
        table = guide.split("### Fill-in table")[1].split("## Part C")[0]
        guide_params = set()
        for row in table.splitlines()[3:]:
            cell = row.split("|")[3] if row.count("|") > 5 else ""
            guide_params.update(re.findall(r"`([A-Z][A-Z0-9_]+)`", cell))
        tool_params = {k.split("[")[0] for s in STEPS for k, _ in s.params}
        self.assertGreater(len(guide_params), 25)
        self.assertEqual(guide_params - tool_params, set())

    def test_full_session_records_and_converts(self):
        r = Runner(lines(*ANSWERS))
        self.assertEqual(fc.run(self.path, r.input, r.out.append), 0)
        rec = self.load()
        self.assertEqual(set(rec), set(ANSWERS))
        self.assertTrue(all(v["status"] in ("measured", "observed") for v in rec.values()))
        d = {k: v for r_ in rec.values() for k, v in r_["derived"].items()}
        self.assertEqual(d["FRONT_SCREW_PITCH_X_MM"], 28.0)
        self.assertEqual(d["FRONT_SCREW_PITCH_Y_MM"], 20.0)
        self.assertEqual(d["battery_centre_x_offset_mm"], 70.15)  # 128.15 - (30 + 86) / 2
        self.assertEqual(d["battery_centre_y_offset_mm"], 0)
        self.assertEqual(d["BOARD_CENTRE_X_MM"], 86.0)
        self.assertEqual(d["BOARD_CENTRE_Y_MM"], -8.0)  # right = -Y
        self.assertEqual(d["CONNECTOR_CENTRE_Y_MM"], 32.0)  # left = +Y
        self.assertEqual(d["MOTOR_BOTTOM_MM"], -14.0)
        self.assertEqual(d["CASTER_BRACKET_BOTTOM_MM"], -16.0)
        self.assertEqual(d["CASTER_CENTRE_X_MM"], 95.0)
        self.assertEqual(d["CASTER_BALL_R_MM"], 10.0)
        self.assertEqual(d["MOTOR_CENTRE_Y_MM[right]"], -38.5)
        self.assertEqual(d["motor_centre_x_offset_mm"], 0)  # block straddles the axle line
        self.assertEqual(d["battery_wiring_note"], "wire to mount")
        self.assertEqual(d["caster_installed_height_expected_mm"], 43.7)  # 46.8 - 3.1
        self.assertIn("すべての項目が記録されました", r.text)
        self.assertEqual(fc.main(["--file", self.path, "--check"], out=lambda s: None), 0)

    def test_invalid_numbers_are_rejected_then_accepted(self):
        bad = ["abc", "-5", "", "nan", "1e3", "1_0", "5000", "0"]
        r = Runner(bad + ["４０", "90", "49"])  # full-width digits are normalised
        r.run(self.path)
        self.assertEqual(self.load()["a1_slicer"]["answers"], {"x": 40.0, "y": 90.0, "z": 49.0})
        self.assertEqual(r.text.count("  ! "), len(bad))
        self.assertIn("負の値は入力できません", r.text)
        self.assertIn("数値で入力してください", r.text)
        self.assertIn("0より大きい値", r.text)
        # nonneg fields accept 0 but still reject negatives
        r = Runner(lines("a1_postprint", "a2_seat") + ["-1", "0"])
        r.run(self.path)
        self.assertEqual(self.load()["a2_gap"]["derived"], {"battery_gap_mm": 0.0})

    def test_yes_no_and_choice_validation(self):
        r = Runner(lines("a1_slicer") + ["maybe", "y", "y", "y"])
        fc.run(self.path, r.input, r.out.append)
        self.assertIn("y か n で答えてください", r.text)
        self.assertEqual(self.load()["a1_postprint"]["answers"]["feet_flat"], True)

    def test_skip_needs_reason_and_is_reported_missing(self):
        scripted = lines("a1_slicer", "a1_postprint", "a2_seat") + ["s", "", "  ", "ruler lost"]
        scripted += lines(*list(ANSWERS)[4:])
        r = Runner(scripted)
        fc.run(self.path, r.input, r.out.append)
        rec = self.load()["a2_gap"]
        self.assertEqual((rec["status"], rec["reason"], rec["derived"]), ("skipped", "ruler lost", {}))
        self.assertIn("[スキップ] a2_gap", r.text)
        self.assertIn("ruler lost", r.text)
        self.assertEqual(fc.main(["--file", self.path, "--check"], out=lambda s: None), 1)
        # --retry-skipped asks only the skipped step and completes the record.
        r2 = Runner(["12"])
        fc.run(self.path, r2.input, r2.out.append, retry_skipped=True)
        self.assertEqual(self.load()["a2_gap"]["derived"], {"battery_gap_mm": 12.0})
        self.assertEqual(len(r2.prompts), 1)

    def test_interrupt_and_resume(self):
        first = Runner(lines("a1_slicer", "a1_postprint", "a2_seat") + ["15", "y", "y"])  # stops inside a3_photos
        self.assertEqual(first.run(self.path), 130)
        self.assertEqual(set(self.load()), {"a1_slicer", "a1_postprint", "a2_seat", "a2_gap"})  # partial step dropped
        self.assertIn("中断しました", first.text)
        second = Runner(lines(*list(ANSWERS)[4:]))
        self.assertEqual(second.run(self.path), 0)
        self.assertEqual(set(self.load()), set(ANSWERS))
        self.assertFalse(any("スライサー" in p for p in second.prompts))  # done steps not re-asked
        self.assertIn("すべての項目が記録されました", second.text)

    def test_quit_command_saves_and_exits(self):
        r = Runner(lines("a1_slicer") + ["q"])
        self.assertEqual(r.run(self.path), 130)
        self.assertEqual(set(self.load()), {"a1_slicer"})

    def test_missing_data_check_on_partial_file(self):
        r = Runner(lines("a1_slicer"))
        r.run(self.path)
        out = []
        self.assertEqual(fc.main(["--file", self.path, "--check"], out=out.append), 1)
        text = "\n".join(out)
        self.assertIn("完了 1/%d" % len(STEPS), text)
        self.assertIn("[未入力] b3_caster_ball", text)

    def test_estimate_is_not_promoted_to_measured(self):
        overrides = {"b3_caster_ball": ["n", "9.5", "y"]}
        r = Runner(lines(*ANSWERS, overrides=overrides))
        r.run(self.path)
        rec = self.load()["b3_caster_ball"]
        self.assertEqual(rec["status"], "estimated")
        self.assertNotIn("CASTER_BALL_R_MM", rec["derived"])
        self.assertIn("[推定のまま] b3_caster_ball", r.text)
        self.assertEqual(fc.main(["--file", self.path, "--check"], out=lambda s: None), 1)

    def test_model_values_are_never_recorded_as_measured(self):
        r = Runner(lines(*ANSWERS))
        r.run(self.path)
        for step in STEPS:
            rec = self.load()[step.id]
            for key, ref in rec.get("model_reference", {}).items():
                self.assertNotIn(key, rec["answers"])
            self.assertNotEqual(rec["status"], "skipped")

    def test_screwed_fixing_requires_measured_pitch(self):
        scripted = lines("a1_slicer", "a1_postprint", "a2_seat", "a2_gap", "a3_photos")
        scripted += ["s", "not measured"]  # b1_pitch skipped
        scripted += lines("b1_endwidth", "b1_thickness", "b1_patches", "b1_clamp")
        scripted += ["3", "1", "y"]  # screwed (rejected), then bonding, feasible
        r = Runner(scripted)
        r.run(self.path)
        self.assertIn("ネジ固定は項目1のピッチを実測済みの場合のみ", r.text)
        self.assertEqual(self.load()["b1_fixing"]["answers"]["method"], "bonding")

    def _motor_offset(self, xf, xr):
        r = Runner(["32", "22", "38", "38", xf, xr])
        step = next(s for s in STEPS if s.id == "b3_motor")
        session = fc.Session(self.path)
        fc.ask_step(step, session, r.input, r.out.append)
        return session.records["b3_motor"]["derived"]["motor_centre_x_offset_mm"]

    def test_motor_x_offset_is_signed_from_axle_line(self):
        self.assertEqual(self._motor_offset("20", "4"), 12.0)  # fully ahead
        self.assertEqual(self._motor_offset("-4", "-20"), -12.0)  # fully behind
        self.assertEqual(self._motor_offset("16", "-16"), 0.0)  # straddles the axle line
        r = Runner(["32", "22", "38", "38", "-5", "5", "5", "-5"])  # rear ahead of front is rejected
        step = next(s for s in STEPS if s.id == "b3_motor")
        fc.ask_step(step, fc.Session(self.path), r.input, r.out.append)
        self.assertIn("後面は前面より後ろ", r.text)

    def test_clamp_not_applicable_is_recorded_not_missing(self):
        scripted = lines("a1_slicer", "a1_postprint", "a2_seat", "a2_gap", "a3_photos", "b1_pitch", "b1_endwidth", "b1_thickness")
        # patches: flat, free = y/y; access, edge = n/a ("-"); then the optional photo
        scripted += ["y", "y", "y", "y", "-", "-", "-", "-", ""]
        scripted += ["n"]  # b1_clamp: not considering clamping
        scripted += ["1", "y"]  # b1_fixing: bonding, feasible
        r = Runner(scripted)
        r.run(self.path)
        rec = self.load()
        self.assertIsNone(rec["b1_patches"]["derived"]["access_left"])
        self.assertEqual(rec["b1_clamp"]["status"], "observed")
        self.assertIsNone(rec["b1_clamp"]["derived"]["clamp_plate_thickness_mm"])
        self.assertNotIn("b1_clamp", [s.id for s, _, _ in fc.Session(self.path).missing()])

    def test_clamping_choice_rejected_when_clamp_not_applicable(self):
        step = next(s for s in STEPS if s.id == "b1_fixing")
        session = fc.Session(self.path)
        session.records["b1_clamp"] = {"status": "observed", "answers": {"applicable": False}}
        r = Runner(["2", "1", "y"])
        fc.ask_step(step, session, r.input, r.out.append)
        self.assertIn("--redo b1_clamp", r.text)
        self.assertEqual(session.records["b1_fixing"]["answers"]["method"], "bonding")

    def test_yn_rejects_na_where_not_allowed(self):
        r = Runner(lines("a1_slicer") + ["-", "y", "y", "y"])
        fc.run(self.path, r.input, r.out.append)
        self.assertIn("y か n で答えてください", r.text)

    def test_malformed_session_files_exit_2_without_overwrite(self):
        for body in ('[]', '{"schema": "m17-fitcheck-session/1", "records": {"a1_slicer": {}}}',
                     '{"schema": "m17-fitcheck-session/1", "records": {"a1_slicer": {"status": "skipped"}}}',
                     '{"schema": "m17-fitcheck-session/1", "records": {"a1_slicer": 5}}'):
            Path(self.path).write_text(body, encoding="utf-8")
            for argv in (["--file", self.path], ["--file", self.path, "--check"]):
                out = []
                self.assertEqual(fc.main(argv, input_fn=lambda p: "", out=out.append), 2, body)
            self.assertEqual(Path(self.path).read_text(encoding="utf-8"), body)

    def test_unwritable_folder_fails_before_asking(self):
        missing_dir = str(Path(self._tmp.name) / "nope" / "s.json")
        asked = []
        self.assertEqual(fc.main(["--file", missing_dir], input_fn=lambda p: asked.append(p) or "", out=lambda s: None), 2)
        self.assertEqual(asked, [])

    def test_corrupt_session_file_is_not_overwritten(self):
        Path(self.path).write_text("{not json", encoding="utf-8")
        out = []
        self.assertEqual(fc.main(["--file", self.path], input_fn=lambda p: "", out=out.append), 2)
        self.assertEqual(Path(self.path).read_text(encoding="utf-8"), "{not json")

    def test_redo_unknown_step(self):
        out = []
        self.assertEqual(fc.run(self.path, lambda p: "", out.append, redo="nope"), 2)


if __name__ == "__main__":
    unittest.main()
