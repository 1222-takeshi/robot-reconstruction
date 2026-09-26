import json
from pathlib import Path

MANIFEST = Path(__file__).parents[1] / "configs" / "mapanything-environment.json"
GPU_MANIFEST = (
    Path(__file__).parents[1] / "configs" / "mapanything-gpu-environment.json"
)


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


def test_cpu_reference_manifest_remains_cpu_only() -> None:
    manifest = json.loads(MANIFEST.read_text())

    assert manifest["cuda_available"] is False
    assert manifest["full_inference_run"] is False


def test_gpu_manifest_records_candidate_without_accuracy_promotion() -> None:
    manifest = json.loads(GPU_MANIFEST.read_text())

    assert manifest["cuda_available"] is True
    assert manifest["checkpoint"]["license"] == "Apache-2.0"
    assert manifest["profiling"]["run_count"] == 1
    assert manifest["candidate"]["state"] == "metric-validation-pending"
    assert manifest["candidate"]["used_views"] == 16
    assert manifest["candidate"]["physical_scale_or_cad_accuracy_validated"] is False
    assert manifest["inference_run"] is True
    assert manifest["full_reconstruction_run"] is False


def test_gpu_manifest_records_verified_cuda_environment() -> None:
    manifest = json.loads(GPU_MANIFEST.read_text())

    assert manifest["source_commit"] == "3d10cf7a3016fc0f9bb13a071ee66c47b10be0d9"
    assert manifest["torch"] == "2.14.0+cu130"
    assert manifest["torchvision"] == "0.29.0+cu130"
    assert manifest["torch_cuda"] == "13.0"
    assert manifest["pytorch_index"].endswith("/cu130")
    assert manifest["cuda_available"] is True
    assert manifest["device"] == "NVIDIA GeForce RTX 4070 SUPER"
    assert manifest["vram_mib"] == 12282
    assert manifest["wsl_gpu_passthrough"] is True


def test_gpu_manifest_records_single_precommitted_profile_and_subset_run() -> None:
    manifest = json.loads(GPU_MANIFEST.read_text())

    assert manifest["scope"].startswith("isolated CUDA environment")
    assert manifest["checkpoint_downloaded"] is True
    assert manifest["profiling_run"] is True
    assert manifest["inference_run"] is True
    assert manifest["full_reconstruction_run"] is False
