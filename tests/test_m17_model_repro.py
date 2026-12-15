import copy
import os
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts" / "reproducibility"))

import m17_model_repro as repro


def png(pixels, width, height, channels=3, date=b"2026/01/01", filt=0):
    """Minimal PNG from a flat byte list; filter 0 or 1 (Sub)."""
    ctype = {1: 0, 2: 4, 3: 2, 4: 6}[channels]
    stride = width * channels
    raw = bytearray()
    for y in range(height):
        row = bytes(pixels[y * stride:(y + 1) * stride])
        if filt == 1:
            row = bytes((row[i] - (row[i - channels] if i >= channels else 0)) & 255
                        for i in range(stride))
        raw += bytes([filt]) + row

    def chunk(kind, body):
        crc = zlib.crc32(kind + body) & 0xFFFFFFFF
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", crc)

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, ctype, 0, 0, 0))
            + chunk(b"tEXt", b"Date\x00" + date)
            + chunk(b"IDAT", zlib.compress(bytes(raw)))
            + chunk(b"IEND", b""))


def stl(triangles, normal=(0, 0, 1), attr=0):
    out = bytearray(80) + struct.pack("<I", len(triangles))
    for t in triangles:
        out += struct.pack("<12fH", *normal, *t[0], *t[1], *t[2], attr)
    return bytes(out)


TRI_A = ((0, 0, 0), (1, 0, 0), (0, 1, 0))
TRI_B = ((0, 0, 1), (1, 0, 1), (0, 1, 1))


def record(**over):
    rec = {
        "inputs": {"a.py": "h1"},
        "environment": {"blender_version": ["Blender 4.0.2"]},
        "targets": {"base": {
            "returncode": 0,
            "reports": {"EXTRACTED_JSON": {"width_mm": 99.3, "nested": {"x": 1.0},
                                           "ok": True}},
            "files": {"model.stl": {"sha256": "aa", "bytes": 10},
                      "view.png": {"sha256": "p1", "bytes": 5}},
            "png_pixel_sha256": {"view.png": "px"},
            "png_chunk_sha256": {"view.png": {"tEXt:Date": "d1", "IDAT": "i"}},
            "geometry_sha256": {"model.stl": "g"},
        }},
        "scorer": {"gate": {"pass": True, "3_critical_dims": True},
                   "dims": {"tire_diameter_mm": {"value": 67.2, "pass": True}}},
    }
    rec.update(over)
    return rec


class DiffTreesTest(unittest.TestCase):
    def test_equal_numbers_have_no_tolerance(self):
        leaves, equal, worst, diffs = repro.diff_trees({"a": 1.0, "b": [1, 2]},
                                                       {"a": 1.0, "b": [1, 2]})
        self.assertEqual((leaves, equal, worst, diffs), (3, 3, 0.0, []))
        # a one-ulp difference is reported, not absorbed by a tolerance
        _, equal, worst, diffs = repro.diff_trees({"a": 1.0}, {"a": 1.0 + 2 ** -52})
        self.assertEqual(equal, 0)
        self.assertGreater(worst, 0)
        self.assertEqual(diffs[0]["path"], "a")

    def test_bool_is_not_a_number(self):
        _, equal, _, diffs = repro.diff_trees({"a": True}, {"a": 1})
        self.assertEqual(equal, 0)
        self.assertNotIn("abs_diff", diffs[0])

    def test_missing_key_and_list_length(self):
        leaves, equal, _, diffs = repro.diff_trees({"a": 1, "b": 2}, {"a": 1})
        self.assertEqual((leaves, equal), (2, 1))
        self.assertEqual((diffs[0]["a"], diffs[0]["b"]), (2, "<missing>"))
        self.assertEqual(diffs[0]["path"], "b")
        _, equal, _, diffs = repro.diff_trees({"l": [1, 2]}, {"l": [1, 2, 3]})
        self.assertEqual(equal, 0)

    def test_none_vs_none_equal(self):
        self.assertEqual(repro.tree_summary(None, None)["different"], 0)

    def test_summary_caps_listed_differences(self):
        a = {str(i): 0 for i in range(100)}
        b = {str(i): 1 for i in range(100)}
        s = repro.tree_summary(a, b)
        self.assertEqual(s["different"], 100)
        self.assertEqual(len(s["differences"]), repro.MAX_LISTED_DIFFS)
        self.assertEqual(s["max_abs_diff"], 1)


class PngTest(unittest.TestCase):
    PIX = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 110, 120]

    def test_decode_filters_agree(self):
        plain = repro.decode_png(png(self.PIX, 2, 2, filt=0))
        sub = repro.decode_png(png(self.PIX, 2, 2, filt=1))
        self.assertEqual(plain, (2, 2, 3, bytes(self.PIX)))
        self.assertEqual(plain, sub)

    def test_metadata_only_difference(self):
        a = png(self.PIX, 2, 2, date=b"2026/01/01")
        b = png(self.PIX, 2, 2, date=b"2026/01/02")
        self.assertNotEqual(a, b)
        self.assertEqual(repro.png_pixel_digest(a), repro.png_pixel_digest(b))
        ca, cb = repro.png_chunk_digests(a), repro.png_chunk_digests(b)
        differing = sorted(k for k in ca if ca[k] != cb[k])
        self.assertEqual(differing, ["tEXt:Date"])

    def test_undecodable_inputs(self):
        self.assertIsNone(repro.decode_png(b"not a png"))
        self.assertIsNone(repro.png_chunk_digests(b"not a png"))
        self.assertIsNone(repro.png_pixel_digest(b"x"))


class GeometryDigestTest(unittest.TestCase):
    def test_stl_order_and_start_vertex_insensitive(self):
        rotated = (TRI_A[1], TRI_A[2], TRI_A[0])
        self.assertEqual(repro.stl_geometry_digest(stl([TRI_A, TRI_B])),
                         repro.stl_geometry_digest(stl([TRI_B, rotated])))

    def test_stl_detects_moved_vertex_and_winding(self):
        moved = ((0, 0, 0), (1, 0, 0), (0, 1.001, 0))
        flipped = (TRI_A[0], TRI_A[2], TRI_A[1])
        base = repro.stl_geometry_digest(stl([TRI_A, TRI_B]))
        self.assertNotEqual(base, repro.stl_geometry_digest(stl([moved, TRI_B])))
        self.assertNotEqual(base, repro.stl_geometry_digest(stl([flipped, TRI_B])))

    def test_stl_keeps_stored_normal_and_attribute(self):
        base = repro.stl_geometry_digest(stl([TRI_A, TRI_B]))
        self.assertNotEqual(base, repro.stl_geometry_digest(stl([TRI_A, TRI_B], normal=(0, 0, -1))))
        self.assertNotEqual(base, repro.stl_geometry_digest(stl([TRI_A, TRI_B], attr=1)))

    def test_stl_rejects_bad_length(self):
        self.assertIsNone(repro.stl_geometry_digest(stl([TRI_A])[:-1]))
        self.assertIsNone(repro.stl_geometry_digest(b"short"))

    OBJ_1 = ("o P\nv 0 0 0\nv 1 0 0\nv 0 1 0\nv 1 1 0\n"
             "f 1//1 2//1 3//1\nf 2//1 4//1 3//1\n")
    # same two faces, vertices numbered differently, faces swapped/rotated
    OBJ_2 = ("o P\nv 1 1 0\nv 0 1 0\nv 1 0 0\nv 0 0 0\n"
             "f 1 2 3\nf 4 3 2\n")

    def test_obj_order_insensitive(self):
        self.assertEqual(repro.obj_geometry_digest(self.OBJ_1),
                         repro.obj_geometry_digest(self.OBJ_2))

    def test_obj_detects_material_loose_vertex_and_element_kind(self):
        a = "o P\nusemtl M1\nv 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"
        base = repro.obj_geometry_digest(a)
        self.assertNotEqual(base, repro.obj_geometry_digest(a.replace("M1", "M2")))
        self.assertNotEqual(base, repro.obj_geometry_digest(a + "v 5 5 5\n"))
        self.assertNotEqual(base, repro.obj_geometry_digest(a.replace("f 1 2 3", "l 1 2 3")))
        # negative (relative) indices resolve to the same vertices
        self.assertEqual(base, repro.obj_geometry_digest(a.replace("f 1 2 3", "f -3 -2 -1")))

    def test_obj_detects_changes_and_object_names(self):
        moved = self.OBJ_1.replace("v 1 1 0", "v 1 1 0.5")
        renamed = self.OBJ_1.replace("o P", "o Q")
        base = repro.obj_geometry_digest(self.OBJ_1)
        self.assertNotEqual(base, repro.obj_geometry_digest(moved))
        self.assertNotEqual(base, repro.obj_geometry_digest(renamed))
        self.assertIsNone(repro.obj_geometry_digest("# empty\n"))


class CompareRecordsTest(unittest.TestCase):
    def test_identical_records(self):
        cmp = repro.compare_records(record(), record())
        self.assertTrue(cmp["inputs_identical"])
        self.assertTrue(cmp["environment_identical"])
        self.assertTrue(cmp["scorer"]["gate_identical"])
        self.assertEqual(cmp["targets"]["base"]["dimensions"]["different"], 0)
        self.assertEqual(cmp["summary"]["files_by_kind"]["stl"]["identical"], 1)
        self.assertEqual(cmp["summary"]["scorer_values_different"], 0)

    def test_byte_difference_with_same_content(self):
        b = record()
        t = b["targets"]["base"]
        t["files"]["view.png"]["sha256"] = "p2"
        t["png_chunk_sha256"]["view.png"]["tEXt:Date"] = "d2"
        cmp = repro.compare_records(record(), b)
        entry = cmp["targets"]["base"]["files"]["view.png"]
        self.assertEqual(entry["status"], "different")
        self.assertTrue(entry["pixels_identical"])
        self.assertEqual(entry["png_differing_chunks"], ["tEXt:Date"])
        kinds = cmp["summary"]["files_by_kind"]["png"]
        self.assertEqual((kinds["different"], kinds["different_but_same_content"]), (1, 1))

    def test_geometry_change_is_not_masked(self):
        b = record()
        t = b["targets"]["base"]
        t["files"]["model.stl"]["sha256"] = "bb"
        t["geometry_sha256"]["model.stl"] = "other"
        cmp = repro.compare_records(record(), b)
        self.assertFalse(cmp["targets"]["base"]["files"]["model.stl"]["geometry_identical"])
        self.assertEqual(cmp["summary"]["files_by_kind"]["stl"]["different_but_same_content"], 0)

    def test_dimension_and_gate_differences_reported_without_tolerance(self):
        b = record()
        b["targets"]["base"]["reports"]["EXTRACTED_JSON"]["width_mm"] = 99.3 + 1e-9
        b["scorer"]["gate"]["pass"] = False
        b["scorer"]["dims"]["tire_diameter_mm"]["value"] = 67.2001
        cmp = repro.compare_records(record(), b)
        dims = cmp["targets"]["base"]["dimensions"]
        self.assertEqual(dims["different"], 1)
        self.assertEqual(dims["differences"][0]["path"], "EXTRACTED_JSON.width_mm")
        self.assertFalse(cmp["scorer"]["gate_identical"])
        self.assertEqual(cmp["scorer"]["all_values"]["different"], 2)
        self.assertEqual(cmp["summary"]["scorer_gate_identical"], False)

    def test_input_or_environment_mismatch_flagged(self):
        b = record()
        b["inputs"]["a.py"] = "h2"
        b["environment"]["blender_version"] = ["Blender 4.1"]
        cmp = repro.compare_records(record(), b)
        self.assertFalse(cmp["inputs_identical"])
        self.assertFalse(cmp["environment_identical"])

    def test_missing_target_and_file(self):
        b = record()
        del b["targets"]["base"]["files"]["view.png"]
        b["targets"]["top"] = copy.deepcopy(b["targets"]["base"])
        cmp = repro.compare_records(record(), b)
        self.assertEqual(cmp["targets"]["base"]["files"]["view.png"]["status"], "only_in_a")
        self.assertEqual(cmp["targets"]["top"]["status"], "only_in_b")
        self.assertEqual(cmp["summary"]["files_by_kind"]["png"]["other"], 1)

    def test_scorer_missing_on_one_side(self):
        b = record()
        del b["scorer"]
        cmp = repro.compare_records(record(), b)
        self.assertEqual(cmp["scorer"]["status"], "only_in_a")
        self.assertNotIn("scorer_gate_identical", cmp["summary"])

    def test_failed_build_records_compare(self):
        a = record()
        a["targets"]["base"].update(returncode=1, reports={}, files={})
        cmp = repro.compare_records(a, a)
        self.assertEqual(cmp["targets"]["base"]["return_codes"], [1, 1])
        self.assertEqual(cmp["targets"]["base"]["dimensions"]["different"], 0)

    def test_empty_comparison_is_not_reported_as_agreement(self):
        a = record()
        a["targets"]["base"].update(returncode=1, reports={}, files={})
        a["scorer"] = {"error": "scorer produced no output"}
        cmp = repro.compare_records(a, copy.deepcopy(a))
        s = cmp["summary"]
        self.assertEqual(s["targets_with_nonzero_return_code"], ["base"])
        self.assertEqual(s["targets_without_dimension_values"], ["base"])
        self.assertFalse(cmp["scorer"]["gate_identical"])
        self.assertEqual(s["scorer_compared"], True)
        md = repro.render_markdown(cmp)
        self.assertIn("targets with nonzero return code: base", md)
        self.assertIn("scorer gate identical: False", md)

    def test_missing_items_are_listed_in_summary(self):
        b = record()
        del b["targets"]["base"]["files"]["view.png"]
        b["targets"]["top"] = copy.deepcopy(b["targets"]["base"])
        s = repro.compare_records(record(), b)["summary"]
        self.assertEqual(s["files_missing_in_one_run"], ["base/view.png"])
        self.assertEqual(s["targets_missing_in_one_run"], ["top"])

    def test_markdown_contains_key_facts(self):
        b = record()
        b["targets"]["base"]["files"]["view.png"]["sha256"] = "p2"
        b["targets"]["base"]["png_chunk_sha256"]["view.png"]["tEXt:Date"] = "d2"
        md = repro.render_markdown(repro.compare_records(record(), b))
        for needle in ("inputs identical: True", "| png |", "tEXt:Date",
                       "scorer gate identical: True"):
            self.assertIn(needle, md)


class HelperTest(unittest.TestCase):
    def test_parse_reports(self):
        out = ('noise\nEXTRACTED_JSON: {"a": 1.5}\nFIT_JSON:{"b": [1]}\n'
               'BAD_JSON: {oops\nOBJ_CHECK: parts=[]\n')
        out_bad = repro.parse_reports(out)["BAD_JSON"]
        self.assertTrue(out_bad.startswith("<unparsable:"))
        # two different unparsable payloads must not compare equal
        self.assertNotEqual(out_bad, repro.parse_reports("BAD_JSON: {other\n")["BAD_JSON"])
        self.assertEqual(repro.parse_reports(out),
                         {"EXTRACTED_JSON": {"a": 1.5}, "FIT_JSON": {"b": [1]},
                          "BAD_JSON": out_bad})
        self.assertEqual(repro.parse_reports("nothing"), {})

    def test_hash_dir_relative_names_and_sizes(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "sub"))
            Path(d, "a.txt").write_bytes(b"abc")
            Path(d, "sub", "b.txt").write_bytes(b"")
            out = repro.hash_dir(d)
        self.assertEqual(list(out), ["a.txt", "sub/b.txt"])
        self.assertEqual(out["a.txt"]["bytes"], 3)
        self.assertEqual(out["a.txt"]["sha256"], repro.sha256_bytes(b"abc"))
        self.assertTrue(all(d not in k for k in out))

    def test_sanitise_removes_paths(self):
        home = os.path.expanduser("~")
        text = f"error at {home}/blender/bin/blender and /tmp/m17-repro-x/base/out"
        clean = repro.sanitise(text, "/tmp/m17-repro-x")
        self.assertNotIn(home, clean)
        self.assertNotIn("/tmp/", clean)
        self.assertIn("error at", clean)

    def test_main_compare_writes_outputs(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            pa, pb = os.path.join(d, "a.json"), os.path.join(d, "b.json")
            for p in (pa, pb):
                with open(p, "w") as f:
                    json.dump(record(), f)
            rc = repro.main(["compare", pa, pb, "--out-json", os.path.join(d, "c.json"),
                             "--out-md", os.path.join(d, "c.md")])
            self.assertEqual(rc, 0)
            with open(os.path.join(d, "c.json")) as f:
                self.assertTrue(json.load(f)["inputs_identical"])
            self.assertIn("Reproducibility comparison", Path(d, "c.md").read_text())


if __name__ == "__main__":
    unittest.main()
