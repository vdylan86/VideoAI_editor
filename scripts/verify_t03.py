"""T0.3 verification probe: verifies required ComfyUI custom node classes, model files, and HF cache hygiene."""

import json, sys, urllib.request
from pathlib import Path
from _common import COMFY_HTTP, DEFAULT_DATA_ROOT, find_large_files

MODELS_DIR = DEFAULT_DATA_ROOT / "models"
REQUIRED_NODES = [
    "IPAdapterFaceID", "IPAdapterUnifiedLoaderFaceID", "IPAdapterUnifiedLoader",
    "IPAdapterAdvanced", "UnetLoaderGGUF", "VHS_VideoCombine", "WanImageToVideo", "WanFirstLastFrameToVideo",
]
EXPECTED_SUBDIRS = {
    "checkpoints": (".safetensors", ".ckpt"), "ipadapter": (".safetensors", ".bin"),
    "insightface": (".onnx",), "clip_vision": (".safetensors",), "loras": (".safetensors",),
    "unet": (".gguf",), "text_encoders": (".safetensors", ".gguf"), "vae": (".safetensors",),
}

def check_object_info() -> dict:
    with urllib.request.urlopen(f"{COMFY_HTTP}/object_info", timeout=15) as resp:
        assert resp.status == 200, f"Unexpected HTTP status {resp.status}"
        data = json.loads(resp.read().decode("utf-8"))
    missing = [n for n in REQUIRED_NODES if n not in data]
    assert not missing, f"Missing required ComfyUI node classes: {missing}"
    print(f"[OK] All {len(REQUIRED_NODES)} required ComfyUI node classes registered: {REQUIRED_NODES}")
    return data

def check_model_files() -> None:
    for subdir, exts in EXPECTED_SUBDIRS.items():
        path = MODELS_DIR / subdir
        assert path.is_dir(), f"Missing models subdir: {path}"
        matches = [p for p in path.rglob("*") if p.is_file() and p.suffix.lower() in exts and p.stat().st_size > 1_000_000]
        assert matches, f"No model files ({exts}) >1MB found in {path}"
        print(f"[OK] {subdir}: {len(matches)} file(s), {sum(p.stat().st_size for p in matches) / (1024**3):.2f} GB ({[p.name for p in matches]})")

def check_no_duplicate_caches() -> None:
    for cache_dir in (Path.home() / ".cache" / "huggingface" / "hub", DEFAULT_DATA_ROOT / "comfyui" / "models"):
        large = find_large_files(cache_dir, 50_000_000)
        assert not large, f"Found large weights (>50MB) in {cache_dir}; consolidate into {MODELS_DIR}: {large}"
        print(f"[OK] No duplicate large weights in {cache_dir}")

if __name__ == "__main__":
    check_object_info(); check_model_files(); check_no_duplicate_caches()
    print("=== T0.3 Smoke Check PASSED ===")
    sys.exit(0)
