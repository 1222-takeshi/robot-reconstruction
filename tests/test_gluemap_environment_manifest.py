import json
from pathlib import Path

MANIFEST = Path(__file__).parents[1] / "configs" / "gluemap-pi3-environment-v1.json"


def test_gluemap_manifest_pins_upstream_and_submodules() -> None:
    manifest = json.loads(MANIFEST.read_text())

    assert manifest["upstream_commit"] == "adc9e4bb5f41014d3f7c157a879edc278588c829"
    assert manifest["license"].startswith("BSD-3-Clause")
    assert manifest["python_requires"].startswith(">=3.11")
    assert len(manifest["submodules"]) == 5
    assert all(len(commit) == 40 for commit in manifest["submodules"].values())


def test_gluemap_manifest_separates_smoke_from_reconstruction() -> None:
    validation = json.loads(MANIFEST.read_text())["validation"]

    assert validation["pygluemap_import"] is True
    assert validation["pycolmap_import"] is True
    assert validation["gluemap_demo_help"] is True
    assert validation["full_or_subset_reconstruction"] is False
