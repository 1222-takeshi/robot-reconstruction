import json
from pathlib import Path

MANIFEST = Path(__file__).parents[1] / "configs" / "gluemap-pi3-gpu-environment-v1.json"


def test_gluemap_gpu_manifest_pins_environment_and_hardware() -> None:
    manifest = json.loads(MANIFEST.read_text())

    assert manifest["upstream_commit"] == ("adc9e4bb5f41014d3f7c157a879edc278588c829")
    assert manifest["environment"]["prefix"].endswith("gluemap-0.1.0-gpu")
    assert manifest["core_versions"]["pytorch"].startswith("2.4.1")
    assert manifest["core_versions"]["torchvision"] == "0.19.1"
    assert manifest["hardware"]["device"] == "NVIDIA GeForce RTX 4070 SUPER"
    assert manifest["validation"]["torch_cuda_available"] is True


def test_gluemap_gpu_manifest_records_failed_single_smoke_without_promotion() -> None:
    manifest = json.loads(MANIFEST.read_text())
    validation = manifest["validation"]

    assert validation["checkpoint_downloaded"] is True
    assert validation["image_smoke_attempted"] is True
    assert validation["image_smoke_succeeded"] is False
    assert validation["full_reconstruction"] is False
    assert manifest["smoke"]["attempt_count"] == 1
    assert manifest["smoke"]["colmap_or_candidate_geometry_exported"] is False
    assert "global_similarity_averaging" in manifest["smoke"]["status"]
