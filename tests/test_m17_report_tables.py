import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_compare"))

import report_tables as rt

PART_NAMES = ["BasePlate", "Tire_Left", "Tire_Right", "Axle", "BatteryBox",
              "ControlBoard", "ConnectorBlock", "Motor_Left", "Motor_Right",
              "Caster"]
SELECTION = [
    {"frame_index": 120, "sector": "front-right"},
    {"frame_index": 65, "sector": "rear-left"},
    {"frame_index": 93, "sector": "rear-right"},
]


def view(frame, iou, judged, photo, render, unknown, parts):
    return {
        "frame_index": frame, "iou": iou, "iou_judged": judged,
        "photo_px": photo, "render_px": render,
        "render_unknown_depth_px": unknown,
        "parts": {
            name: {"visible_render_px": v, "coverage": c,
                   "photo_excess_near_part_px": 0,
                   "render_only_px": r, "render_only_share": s}
            for name, (v, c, r, s) in zip(PART_NAMES, parts)
        },
        "defects": [],
    }


AXLE = (0, None, 0, 0.0)
BASE = {"model_variant": "base", "views": [
    view(120, 0.6910, 0.8008, 4894, 4848, 790, [
        (3285, 0.7933, 679, 0.7832), (323, 0.7059, 95, 0.1096),
        (1240, 0.9250, 93, 0.1073), AXLE]),
    view(65, 0.7242, 0.9327, 4021, 5224, 1199, [
        (3825, 0.7966, 778, 0.5802), (1013, 0.8253, 177, 0.1320),
        (386, 0.0000, 386, 0.2878), AXLE]),
    view(93, 0.6606, 0.9070, 4281, 5676, 1629, [
        (4407, 0.8071, 850, 0.4956), (464, 0.0000, 464, 0.2706),
        (805, 0.5019, 401, 0.2338), AXLE]),
]}
FULL = {"model_variant": "full", "views": [
    view(120, 0.6793, 0.7919, 4894, 4972, 835, [
        (2068, 0.7398, 538, 0.5484), (85, 0.6706, 28, 0.0285),
        (1240, 0.9250, 93, 0.0948), AXLE, (1264, 0.7492, 317, 0.3231),
        (247, 1.0000, 0, 0.0), (62, 1.0000, 0, 0.0), AXLE,
        (1, 1.0000, 0, 0.0), (5, 0.0000, 5, 0.0051)]),
    view(65, 0.7154, 0.9239, 4021, 5290, 1225, [
        (2343, 0.7525, 580, 0.4122), (1013, 0.8253, 177, 0.1258),
        (162, 0.0000, 162, 0.1151), AXLE, (1521, 0.7114, 439, 0.3120),
        (190, 0.7421, 49, 0.0348), (61, 1.0000, 0, 0.0), AXLE, AXLE, AXLE]),
    view(93, 0.6551, 0.9084, 4281, 5742, 1689, [
        (2470, 0.7490, 620, 0.3493), (315, 0.0000, 315, 0.1775),
        (805, 0.5019, 401, 0.2259), AXLE, (1957, 0.8068, 378, 0.2130),
        (183, 0.6667, 61, 0.0344), (6, 1.0000, 0, 0.0), AXLE,
        (6, 1.0000, 0, 0.0), AXLE]),
]}

OVERALL_HEAD = [
    "| Frame | IoU | IoU (judged only) | Photo px | Render px "
    "| Render px with no valid depth |",
    "| ---: | ---: | ---: | ---: | ---: | ---: |",
]
PART_HEAD = [
    "| Frame | Part | `visible_render_px` | `coverage` | `render_only_px` "
    "| `render_only_share` |",
    "| ---: | --- | ---: | ---: | ---: | ---: |",
]
BASE_OVERALL = OVERALL_HEAD + [
    "| 120 | 0.6910 | 0.8008 | 4894 | 4848 | 790 |",
    "| 65 | 0.7242 | 0.9327 | 4021 | 5224 | 1199 |",
    "| 93 | 0.6606 | 0.9070 | 4281 | 5676 | 1629 |",
]
BASE_PARTS = PART_HEAD + [
    "| 120 | BasePlate | 3285 | 0.7933 | 679 | 0.7832 |",
    "| 120 | Tire_Left | 323 | 0.7059 | 95 | 0.1096 |",
    "| 120 | Tire_Right | 1240 | 0.9250 | 93 | 0.1073 |",
    "| 120 | Axle | 0 | - | 0 | 0.0 |",
    "| 65 | BasePlate | 3825 | 0.7966 | 778 | 0.5802 |",
    "| 65 | Tire_Left | 1013 | 0.8253 | 177 | 0.1320 |",
    "| 65 | Tire_Right | 386 | 0.0000 | 386 | 0.2878 |",
    "| 65 | Axle | 0 | - | 0 | 0.0 |",
    "| 93 | BasePlate | 4407 | 0.8071 | 850 | 0.4956 |",
    "| 93 | Tire_Left | 464 | 0.0000 | 464 | 0.2706 |",
    "| 93 | Tire_Right | 805 | 0.5019 | 401 | 0.2338 |",
    "| 93 | Axle | 0 | - | 0 | 0.0 |",
]
FULL_OVERALL = OVERALL_HEAD + [
    "| 120 | 0.6793 | 0.7919 | 4894 | 4972 | 835 |",
    "| 65 | 0.7154 | 0.9239 | 4021 | 5290 | 1225 |",
    "| 93 | 0.6551 | 0.9084 | 4281 | 5742 | 1689 |",
]
FULL_PARTS = PART_HEAD + [
    "| 120 | BasePlate | 2068 | 0.7398 | 538 | 0.5484 |",
    "| 120 | Tire_Left | 85 | 0.6706 | 28 | 0.0285 |",
    "| 120 | Tire_Right | 1240 | 0.9250 | 93 | 0.0948 |",
    "| 120 | Axle | 0 | - | 0 | 0.0 |",
    "| 120 | BatteryBox | 1264 | 0.7492 | 317 | 0.3231 |",
    "| 120 | ControlBoard | 247 | 1.0000 | 0 | 0.0 |",
    "| 120 | ConnectorBlock | 62 | 1.0000 | 0 | 0.0 |",
    "| 120 | Motor_Left | 0 | - | 0 | 0.0 |",
    "| 120 | Motor_Right | 1 | 1.0000 | 0 | 0.0 |",
    "| 120 | Caster | 5 | 0.0000 | 5 | 0.0051 |",
    "| 65 | BasePlate | 2343 | 0.7525 | 580 | 0.4122 |",
    "| 65 | Tire_Left | 1013 | 0.8253 | 177 | 0.1258 |",
    "| 65 | Tire_Right | 162 | 0.0000 | 162 | 0.1151 |",
    "| 65 | Axle | 0 | - | 0 | 0.0 |",
    "| 65 | BatteryBox | 1521 | 0.7114 | 439 | 0.3120 |",
    "| 65 | ControlBoard | 190 | 0.7421 | 49 | 0.0348 |",
    "| 65 | ConnectorBlock | 61 | 1.0000 | 0 | 0.0 |",
    "| 65 | Motor_Left | 0 | - | 0 | 0.0 |",
    "| 65 | Motor_Right | 0 | - | 0 | 0.0 |",
    "| 65 | Caster | 0 | - | 0 | 0.0 |",
    "| 93 | BasePlate | 2470 | 0.7490 | 620 | 0.3493 |",
    "| 93 | Tire_Left | 315 | 0.0000 | 315 | 0.1775 |",
    "| 93 | Tire_Right | 805 | 0.5019 | 401 | 0.2259 |",
    "| 93 | Axle | 0 | - | 0 | 0.0 |",
    "| 93 | BatteryBox | 1957 | 0.8068 | 378 | 0.2130 |",
    "| 93 | ControlBoard | 183 | 0.6667 | 61 | 0.0344 |",
    "| 93 | ConnectorBlock | 6 | 1.0000 | 0 | 0.0 |",
    "| 93 | Motor_Left | 0 | - | 0 | 0.0 |",
    "| 93 | Motor_Right | 6 | 1.0000 | 0 | 0.0 |",
    "| 93 | Caster | 0 | - | 0 | 0.0 |",
]
SECTOR_TABLE = [
    "| Frame | Sector |", "| ---: | --- |",
    "| 120 | front-right |", "| 65 | rear-left |", "| 93 | rear-right |",
]


def render(comparison, selection=SELECTION):
    return rt.render_markdown(comparison, "comparison.json", "0" * 64,
                              selection)


def contains_block(text, block):
    return "\n".join(block) + "\n" in text


def extract_block(text, first_line):
    """Return the consecutive non-blank lines starting at first_line."""
    lines = text.split("\n")
    start = lines.index(first_line)
    end = start
    while end < len(lines) and lines[end] != "":
        end += 1
    return lines[start:end]


class ReportTablesTest(unittest.TestCase):
    def test_base_tables_match_record(self):
        text = render(BASE)
        self.assertTrue(contains_block(text, BASE_OVERALL))
        self.assertTrue(contains_block(text, BASE_PARTS))
        self.assertEqual(extract_block(text, OVERALL_HEAD[0]), BASE_OVERALL)
        self.assertEqual(extract_block(text, PART_HEAD[0]), BASE_PARTS)

    def test_full_tables_match_record(self):
        text = render(FULL)
        self.assertTrue(contains_block(text, FULL_OVERALL))
        self.assertTrue(contains_block(text, FULL_PARTS))
        self.assertEqual(extract_block(text, OVERALL_HEAD[0]), FULL_OVERALL)
        self.assertEqual(extract_block(text, PART_HEAD[0]), FULL_PARTS)

    def test_selected_frames_table(self):
        self.assertTrue(contains_block(render(BASE), SECTOR_TABLE))

    def test_selection_embedded_in_comparison(self):
        comparison = dict(BASE, selected=SELECTION)
        text = rt.render_markdown(comparison, "c.json", "0" * 64,
                                  comparison["selected"])
        self.assertTrue(contains_block(text, SECTOR_TABLE))

    def test_no_selection_omits_sector_table(self):
        text = render(BASE, None)
        self.assertNotIn("Sector", text)
        self.assertTrue(contains_block(text, BASE_OVERALL))

    def test_source_metadata_from_real_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "comparison.json"
            path.write_text(json.dumps(FULL), encoding="utf-8")
            comparison, sha = rt.load_comparison(path)
            expected = hashlib.sha256(path.read_bytes()).hexdigest()
            self.assertEqual(sha, expected)
            text = rt.render_markdown(comparison, str(path), sha, SELECTION)
        self.assertTrue(text.startswith("## Comparison tables (generated)\n"))
        self.assertIn("- Model variant: full", text)
        self.assertIn("- Source: comparison.json", text)
        self.assertIn(f"- SHA-256: {expected}", text)
        self.assertIn("- Views: 3", text)
        self.assertNotIn(tmp, text)

    def test_null_and_zero_formatting(self):
        self.assertEqual(rt.format_fixed(None), "-")
        self.assertEqual(rt.format_fixed(0.925), "0.9250")
        self.assertEqual(rt.format_share(0.0), "0.0")
        self.assertEqual(rt.format_share(0.0051), "0.0051")

    def test_null_iou_renders_dash(self):
        v = dict(BASE["views"][0], iou=None, iou_judged=None)
        self.assertEqual(rt.overall_rows(v)[1:3], ["-", "-"])

    def test_deterministic_single_trailing_newline(self):
        first, second = render(FULL), render(FULL)
        self.assertEqual(first, second)
        self.assertTrue(first.endswith("|\n"))
        self.assertFalse(first.endswith("\n\n"))

    def test_cli_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "comparison.json"
            sel = Path(tmp) / "selection.json"
            out = Path(tmp) / "out.md"
            src.write_text(json.dumps(BASE), encoding="utf-8")
            sel.write_text(json.dumps({"selected": SELECTION}),
                           encoding="utf-8")
            rt.main([str(src), "--selection", str(sel), "--out", str(out)])
            text = out.read_text(encoding="utf-8")
        self.assertTrue(contains_block(text, SECTOR_TABLE))

    def test_cli_refuses_to_overwrite_inputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "comparison.json"
            sel = Path(tmp) / "selection.json"
            src.write_text(json.dumps(BASE), encoding="utf-8")
            sel.write_text(json.dumps({"selected": SELECTION}),
                           encoding="utf-8")
            before = (src.read_bytes(), sel.read_bytes())
            for out in (src, sel, Path(tmp) / "." / "comparison.json"):
                with self.assertRaises(SystemExit):
                    rt.main([str(src), "--selection", str(sel),
                             "--out", str(out)])
            self.assertEqual((src.read_bytes(), sel.read_bytes()), before)


if __name__ == "__main__":
    unittest.main()
