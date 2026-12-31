"""T0.3 verification probe: verifies required ComfyUI custom node classes, model files, and HF cache hygiene."""

import json
import os
from pathlib import Path
import sys
import urllib.request


COMFY_OBJECT_INFO_URL = "http://127.0.0.1:8188/object_info"
DATA_ROOT = Path(r"C:\Higgs_clone_data")
MODELS_DIR = DATA_ROOT / "models"

REQUIRED_NODES = [
    "IPAdapterFaceID",
    "IPAdapterUnifiedLoaderFaceID",
    "IPAdapterUnifiedLoader",
    "IPAdapterAdvanced",
    "UnetLoaderGGUF",
    "VHS_VideoCombine",
    "WanImageToVideo",
    "WanFirstLastFrameToVideo",
]


def check_object_info() -> dict:
    with urllib.request.urlopen(COMFY_OBJECT_INFO_URL, timeout=15) as resp:
        assert resp.status == 200, f"Unexpected HTTP status {resp.status}"
        data = json.loads(resp.read().decode("utf-8"))

    missing = [node for node in REQUIRED_NODES if node not in data]
    assert not missing, f"Missing required ComfyUI node classes: {missing}"
    print(f"[OK] All {len(REQUIRED_NODES)} required ComfyUI node classes registered: {REQUIRED_NODES}")
    return data


def check_model_files() -> None:
    expected_subdirs = {
        "checkpoints": [".safetensors", ".ckpt"],
        "ipadapter": [".safetensors", ".bin"],
        "insightface": [".onnx"],
        "clip_vision": [".safetensors"],
        "loras": [".safetensors"],
        "unet": [".gguf"],
        "text_encoders": [".safetensors", ".gguf"],
        "vae": [".safetensors"],
    }
    for subdir, exts in expected_subdirs.items():
        path = MODELS_DIR / subdir
        assert path.is_dir(), f"Missing models subdir: {path}"
        matches = [
            p for p in path.rglob("*")
            if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 1_000_000
        ]
        assert matches, f"No model files ({exts}) >1MB found in {path}"
        total_gb = sum(p.stat().st_size for p in matches) / (1024**3)
        print(f"[OK] {subdir}: {len(matches)} file(s), {total_gb:.2f} GB ({[p.name for p in matches]})")


def check_no_duplicate_hf_cache() -> None:
    hf_cache = Path.home() / ".cache" / "huggingface" / "hub"
    if hf_cache.exists():
        large_files = [p for p in hf_cache.rglob("*") if p.is_file() and p.stat().st_size > 50_000_000]
        assert not large_files, (
            f"Found large weights (>50MB) in {hf_cache}; weights must be consolidated in {MODELS_DIR}: "
            f"{[str(p) for p in large_files]}"
        )
    print(f"[OK] No duplicate model weights in {hf_cache}")


def check_comfy_internal_models_empty() -> None:
    comfy_models = DATA_ROOT / "comfyui" / "models"
    if comfy_models.exists():
        large_files = [p for p in comfy_models.rglob("*") if p.is_file() and p.stat().st_size > 50_000_000]
        assert not large_files, (
            f"Found large weights (>50MB) inside {comfy_models}; consolidate into {MODELS_DIR}: "
            f"{[str(p) for p in large_files]}"
        )
    print(f"[OK] No duplicate large weights inside {comfy_models}")


if __name__ == "__main__":
    check_object_info()
    check_model_files()
    check_no_duplicate_hf_cache()
    check_comfy_internal_models_empty()
    print("=== T0.3 Smoke Check PASSED ===")
    sys.exit(0)
