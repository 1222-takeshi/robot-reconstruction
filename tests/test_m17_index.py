import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_index"))

import generate_index as gi


class IndexTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def metadata(self, path, text):
        data = text.encode("utf-8")
        return {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}

    def test_determinism(self):
        self.write("docs/m17-09-results/README.md", "# 見出し\n| ✓ |\n")
        first = gi.render_json(gi.build_index(self.root)).encode("utf-8")
        second = gi.render_json(gi.build_index(self.root)).encode("utf-8")
        self.assertEqual(first, second)
        self.assertIn("見出し".encode(), first)
        self.assertTrue(first.endswith(b"}\n"))

    def test_documents(self):
        titled = "docs/m17-repro-222-results/nested/readme.md"
        titleless = "docs/m17-repro-222-results/nested/notes.md"
        plain = "docs/m16-02-results/asset.txt"
        markdown = "## Earlier heading\r\n#  寸法 `raw`  \r\n# Later\n"
        notes = "## Subheading only\n"
        raw = "# Plain asset\n"
        self.write(titled, markdown)
        self.write(titleless, notes)
        self.write(plain, raw)
        self.write("docs/m17-01-input-pack-extra/skip.md", "# Out of scope\n")
        self.assertEqual(gi.build_index(self.root)["documents"], [
            self.metadata(plain, raw),
            self.metadata(titleless, notes),
            {**self.metadata(titled, markdown), "title": " 寸法 `raw`  "},
        ])

    def test_documents_m18(self):
        design = "docs/m18-00-design/README.md"
        audit = "docs/m18-01-b0-audit/notes.txt"
        identity = "docs/m18-02-so101-identity/README.md"
        out_of_scope = "docs/m18-03-other/README.md"
        markdown = "# M18 設計\n本文\n"
        raw = "audit note\n"
        identity_markdown = "# M18-02 SO-101 identity\n本文\n"
        self.write(design, markdown)
        self.write(audit, raw)
        self.write(identity, identity_markdown)
        self.write(out_of_scope, "# Out of scope\n")
        self.assertEqual(gi.build_index(self.root)["documents"], [
            {**self.metadata(design, markdown), "title": "M18 設計"},
            self.metadata(audit, raw),
            {**self.metadata(identity, identity_markdown),
             "title": "M18-02 SO-101 identity"},
        ])

    def test_dimensions(self):
        ledger = "docs/m16-02-results/reference-sketch.json"
        raw = '{"length": 1.2345678901234567, "observations": [null, "unknown", -0.25]}'
        self.write(ledger, raw)
        self.assertEqual(gi.build_index(self.root)["dimensions"], {ledger: json.loads(raw)})

    def test_captures(self):
        self.assertEqual(gi.build_index(self.root)["captures"], [])
        self.write("docs/m17-01-input-pack/README.md", (
            "| Capture | Session ID | Orientation | Frames | RGB format | Package SHA-256 |\n"
            "| --- | --- | --- | ---: | --- | --- |\n"
            "| A | `sample-A` | Upright | 12 | 1920 x 1440 JPEG | `abcdef` |\n"
            "| B | `sample-B` | Upside-down | 7 |  JPEG  | `987654` |\n"
            "| AB | `ignored` | Upright | 0 | JPEG | `ignored` |\n"
        ))
        self.assertEqual(gi.build_index(self.root)["captures"], [
            {"capture": "A", "session_id": "sample-A", "orientation": "Upright",
             "frames": 12, "rgb_format": "1920 x 1440 JPEG", "package_sha256": "abcdef"},
            {"capture": "B", "session_id": "sample-B", "orientation": "Upside-down",
             "frames": 7, "rgb_format": "JPEG", "package_sha256": "987654"},
        ])

    def test_gate_records(self):
        earlier = "docs/m16-02-results/README.md"
        later = "docs/m17-07-results/README.md"
        self.write(later, "# Results\npass outside table\n| neutral | Pass |\n"
                          "  | row 1 | **PASS** |  \n| row 2 | FAIL |\n"
                          "| row 3 | fail |\n| row 4 | ✓ |\n| row 5 | ✗ |\n")
        self.write(earlier, " | lower | pass |\n")
        self.write("docs/m17-07-results/subdir/README.md", "| ignored | pass |\n")
        self.assertEqual(gi.build_index(self.root)["gate_records"], [
            {"source_file": earlier, "line": 1, "text": "| lower | pass |"},
            {"source_file": later, "line": 4, "text": "| row 1 | **PASS** |"},
            {"source_file": later, "line": 5, "text": "| row 2 | FAIL |"},
            {"source_file": later, "line": 6, "text": "| row 3 | fail |"},
            {"source_file": later, "line": 7, "text": "| row 4 | ✓ |"},
            {"source_file": later, "line": 8, "text": "| row 5 | ✗ |"},
        ])

    def test_structured_gate_records(self):
        self.assertEqual(gi.build_index(self.root)["structured_gate_records"], {})
        comparison = "docs/m17-repro-222-results/comparison.json"
        gates = {"gate_a": {"checks": [True, 1.25]}, "gate_b": None}
        self.write(comparison, json.dumps({"scorer": {**gates, "gate_identical": False}}))
        self.assertEqual(gi.build_index(self.root)["structured_gate_records"], {comparison: gates})

    def test_model_scripts(self):
        a = "scripts/m17_model/a.py"
        z = "scripts/m17_model/z.py"
        self.write(z, "Z = 2\n")
        self.write(a, "A = 1\n")
        self.write("scripts/m17_model/notes.txt", "skip\n")
        self.write("scripts/m17_model/nested/skip.py", "pass\n")
        self.assertEqual(gi.build_index(self.root)["model_scripts"], [
            self.metadata(a, "A = 1\n"), self.metadata(z, "Z = 2\n"),
        ])

    def test_cli_end_to_end(self):
        self.write("docs/m17-02-results/README.md", "# Résultats\n")
        out = self.root / "asset-index.json"
        args = ["--root", str(self.root), "--out", str(out)]
        self.assertEqual(gi.main(args), 0)
        first = out.read_bytes()
        self.assertEqual(json.loads(first), gi.build_index(self.root))
        self.assertEqual(json.loads(first)["schema"], "m17-asset-index/1")
        self.assertEqual(gi.main(args), 0)
        self.assertEqual(out.read_bytes(), first)
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(gi.main(args[:2]), 0)
        self.assertEqual(stdout.getvalue().encode("utf-8"), first)


if __name__ == "__main__":
    unittest.main()
