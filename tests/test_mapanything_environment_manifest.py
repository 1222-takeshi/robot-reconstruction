import json
from pathlib import Path

MANIFEST = Path(__file__).parents[1] / "configs" / "mapanything-environment.json"


def test_manifest_records_pinned_upstream_memory_and_export_contract() -> None:
    manifest = json.loads(MANIFEST.read_text())
    capabilities = manifest["upstream_capabilities"]

    assert manifest["source_commit"] == "3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9"
    assert capabilities["memory_efficient_inference"] is True
    assert "adaptive" in capabilities["minibatch_size"]
    assert "1 is the minimum-memory option" in capabilities["minibatch_size"]
    assert capabilities["mixed_precision_options"] == ["bf16", "fp16", "fp32"]
    assert capabilities["profiling_script"] == "scripts/profile_memory_runtime.py"
    assert "demo_colmap.py" in capabilities["colmap_export"]
    assert capabilities["glb_export"] == "scripts/demo_colmap.py --save_glb"


def test_manifest_does_not_promote_upstream_capabilities_to_measured_results() -> None:
    manifest = json.loads(MANIFEST.read_text())

    assert manifest["scope"] == "environment and API import validation only"
    assert manifest["cuda_available"] is False
    assert manifest["full_inference_run"] is False
    assert manifest["full_reconstruction_run"] is False
