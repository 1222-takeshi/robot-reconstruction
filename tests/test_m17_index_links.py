import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "m17_index"))

import check_links as cl


class LinkCheckTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory(dir=ROOT)
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def write_index(self, paths):
        index = {"documents": [{"path": p} for p in paths]}
        return self.write("docs/m17-asset-index.json", json.dumps(index))

    def test_ok(self):
        self.write("docs/m17-09-results/README.md",
                   "# Title\n\nSee [the other doc](other.md).\n")
        self.write("docs/m17-09-results/other.md", "# Other\n")
        index = self.write_index([
            "docs/m17-09-results/README.md",
            "docs/m17-09-results/other.md",
        ])
        self.assertEqual(cl.link_problems(self.root), [])
        self.assertEqual(cl.index_problems(self.root, index), [])
        self.assertEqual(cl.main(["--root", str(self.root)]), 0)

    def test_broken_link(self):
        self.write("docs/m17-09-results/README.md",
                   "# Title\n\nSee [missing](nope.md).\n")
        self.write_index(["docs/m17-09-results/README.md"])
        problems = cl.link_problems(self.root)
        self.assertEqual(len(problems), 1)
        self.assertIn("nope.md", problems[0])
        self.assertEqual(cl.main(["--root", str(self.root)]), 1)

    def test_external_and_anchor_links_are_skipped(self):
        self.write("docs/m17-09-results/README.md",
                   "# Title\n\n[web](https://example.com/x) "
                   "[anchor](#section) [mail](mailto:a@example.com)\n")
        self.write_index(["docs/m17-09-results/README.md"])
        self.assertEqual(cl.link_problems(self.root), [])

    def test_index_missing_and_extra(self):
        self.write("docs/m17-09-results/README.md", "# Title\n")
        index = self.write_index(["docs/m17-09-results/ghost.md"])
        problems = cl.index_problems(self.root, index)
        self.assertEqual(len(problems), 2)
        self.assertTrue(any("missing" in p and "README" in p for p in problems))
        self.assertTrue(any("ghost" in p for p in problems))


if __name__ == "__main__":
    unittest.main()
