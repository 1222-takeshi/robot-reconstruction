import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_compare"))

import compare  # noqa: E402
import compare_logic as cl  # noqa: E402


class ValidateBBoxTests(unittest.TestCase):
    def test_valid_bounds_allow_equal_endpoints_and_return_floats(self):
        lower, upper = cl.validate_bbox({"min_m": [-1, 0, 1], "max_m": [1, 0, 2]})
        self.assertEqual((lower, upper), ([-1.0, 0.0, 1.0], [1.0, 0.0, 2.0]))
        self.assertTrue(all(type(value) is float for value in lower + upper))

    def test_invalid_bounds(self):
        for bbox, reason in (
            ([], "object"),
            ({"min_m": [0, 0, 0]}, "missing max_m"),
            ({"min_m": [0, 0], "max_m": [1, 1, 1]}, "three numbers"),
            ({"min_m": [0, 0, 0], "max_m": [1, 1, "1"]}, "only numbers"),
            ({"min_m": [0, 0, False], "max_m": [1, 1, 1]}, "only numbers"),
            ({"min_m": [float("nan"), 0, 0], "max_m": [1, 1, 1]}, "finite"),
            ({"min_m": [0, 0, 0], "max_m": [1, 1, float("inf")]}, "finite"),
            ({"min_m": [0, 2, 0], "max_m": [1, 1, 1]}, "axis 1"),
        ):
            with self.subTest(bbox=bbox), self.assertRaisesRegex(ValueError, reason):
                cl.validate_bbox(bbox)


class ReferenceStatsTests(unittest.TestCase):
    def setUp(self):
        self.reference = cl.load_reference_bbox()
        self.stats = {
            "bbox_source": "reference",
            "bbox_min_m": self.reference["min_m"].copy(),
            "bbox_max_m": self.reference["max_m"].copy(),
            "margin_mm": 20.0,
        }

    def test_valid_stats_after_json_round_trip(self):
        stats = json.loads(json.dumps(self.stats))
        self.assertIsNone(cl.check_reference_stats(stats, self.reference))

    def test_mismatched_stats(self):
        for key, value in (
            ("bbox_source", "model"),
            ("bbox_min_m", [-0.07815, *self.stats["bbox_min_m"][1:]]),
            ("bbox_max_m", [0.12815, *self.stats["bbox_max_m"][1:]]),
            ("margin_mm", 21.0),
        ):
            with self.subTest(key=key):
                stats = {**self.stats, key: value}
                self.assertIn(key, cl.check_reference_stats(stats, self.reference))

    def test_missing_stats_keys(self):
        for key in self.stats:
            with self.subTest(key=key):
                stats = self.stats.copy()
                del stats[key]
                self.assertIn(f"missing {key}", cl.check_reference_stats(stats, self.reference))

    def test_frame_index(self):
        self.assertIsNone(cl.check_reference_stats(
            {**self.stats, "frame_index": 3}, self.reference, frame_index=3))
        self.assertIn("frame_index", cl.check_reference_stats(
            {**self.stats, "frame_index": 4}, self.reference, frame_index=3))
        self.assertIn("missing frame_index", cl.check_reference_stats(
            self.stats, self.reference, frame_index=3))

    def test_mask_hashes(self):
        hashes = {"photo_mask_sha256": "a" * 64, "valid_mask_sha256": "b" * 64}
        stats = {**self.stats, **hashes}
        self.assertIsNone(cl.check_reference_stats(stats, self.reference, mask_hashes=hashes))
        for key in hashes:
            with self.subTest(key=key):
                self.assertIn(key, cl.check_reference_stats(
                    {**stats, key: "c" * 64}, self.reference, mask_hashes=hashes))
                missing = stats.copy()
                del missing[key]
                self.assertIn(f"missing {key}", cl.check_reference_stats(
                    missing, self.reference, mask_hashes=hashes))


class LoadReferenceBBoxTests(unittest.TestCase):
    def test_recorded_bounds(self):
        self.assertEqual(cl.load_reference_bbox(), {
            "min_m": [-0.07815000414848328, -0.07590000331401825, -0.03359999880194664],
            "max_m": [0.12815000116825104, 0.07590000331401825, 0.03359999880194664],
        })

    def test_recorded_file_sha256(self):
        path = ROOT / "scripts" / "m17_compare" / "reference_bbox.json"
        self.assertEqual(
            hashlib.sha256(path.read_bytes()).hexdigest(),
            "4a75fdf4a225ade96f216a4cfbdaee55e703fd4940cb39b36f102b41755eb6f9",
        )


class CompareReferenceBBoxTests(unittest.TestCase):
    def enterContext(self, context_manager):
        # TestCase.enterContext exists only on Python 3.11+; the stack
        # keeps the same lifetime semantics on older interpreters.
        return self._stack.enter_context(context_manager)

    def setUp(self):
        self._stack = ExitStack()
        self.addCleanup(self._stack.close)
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.directory = Path(directory)
        self.frames = (11, 22, 33)
        selection = self.directory / "selection.json"
        selection.write_text(json.dumps({
            "selected": [{"frame_index": frame} for frame in self.frames],
        }), encoding="utf-8")
        (self.directory / "render_log.json").write_text(json.dumps([
            {"frame_index": frame, "model_variant": "base"} for frame in self.frames
        ]), encoding="utf-8")
        self.argv = ["compare.py", "--dir", directory, "--selection", str(selection),
                     "--model-variant", "base", "--require-reference-bbox"]
        self.stderr = self.enterContext(redirect_stderr(io.StringIO()))
        self.enterContext(redirect_stdout(io.StringIO()))
        self.compare_view = self.enterContext(patch.object(
            compare, "compare_view", side_effect=lambda _, frame, variant: {
                "frame_index": frame, "iou": 1.0, "iou_judged": 1.0,
                "photo_px": 1, "render_px": 1, "render_unknown_depth_px": 0,
                "centroid_offset_px": 0.0,
            }))
        reference = cl.load_reference_bbox()
        self.stats_paths = []
        for frame in self.frames:
            stats = {
                "frame_index": frame, "bbox_source": "reference",
                "bbox_min_m": reference["min_m"], "bbox_max_m": reference["max_m"],
                "margin_mm": 20.0,
            }
            for name in ("photo_mask", "valid_mask"):
                data = f"{frame} {name}".encode()
                (self.directory / f"frame_{frame:06d}_{name}.npy").write_bytes(data)
                stats[f"{name}_sha256"] = hashlib.sha256(data).hexdigest()
            path = self.directory / f"frame_{frame:06d}_photo_mask_stats.json"
            path.write_text(json.dumps(stats), encoding="utf-8")
            self.stats_paths.append(path)

    def update_last_stats(self, **changes):
        path = self.stats_paths[-1]
        stats = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps({**stats, **changes}), encoding="utf-8")

    def assert_compare_rejected(self, reason):
        with patch.object(sys, "argv", self.argv), self.assertRaises(SystemExit) as exc:
            compare.main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("frame 33:", self.stderr.getvalue())
        self.assertIn(reason, self.stderr.getvalue())
        self.compare_view.assert_not_called()

    def assert_compare_succeeds(self):
        with patch.object(sys, "argv", self.argv):
            self.assertIsNone(compare.main())
        self.assertEqual(self.compare_view.call_args_list, [
            call(str(self.directory), frame, "base") for frame in self.frames
        ])
        result = json.loads((self.directory / "comparison.json").read_text(encoding="utf-8"))
        self.assertEqual([view["frame_index"] for view in result["views"]], list(self.frames))

    def test_model_stats_in_last_view_rejects_all_views(self):
        self.update_last_stats(bbox_source="model")
        self.assert_compare_rejected("bbox_source")

    def test_missing_stats_rejects_all_views(self):
        self.stats_paths[-1].unlink()
        self.assert_compare_rejected(self.stats_paths[-1].name)

    def test_stale_stats_rejects_all_views(self):
        (self.directory / "frame_000033_photo_mask.npy").write_bytes(b"new mask")
        self.assert_compare_rejected("photo_mask_sha256")

    def test_wrong_frame_index_rejects_all_views(self):
        self.update_last_stats(frame_index=self.frames[0])
        self.assert_compare_rejected("frame_index")

    def test_missing_mask_rejects_all_views(self):
        path = self.directory / "frame_000033_valid_mask.npy"
        path.unlink()
        self.assert_compare_rejected(f"cannot read {path}")

    def test_all_views_valid(self):
        self.assert_compare_succeeds()

    def test_without_flag_allows_missing_stats(self):
        self.argv.remove("--require-reference-bbox")
        for path in self.stats_paths:
            path.unlink()
        self.assert_compare_succeeds()
