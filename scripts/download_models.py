"""Download consolidated Stage 1 & Stage 2 model weights directly into DATA_ROOT\\models\\ without HF cache duplication."""

from pathlib import Path
import sys
import zipfile
import requests


MODELS_DIR = Path(r"C:\Higgs_clone_data\models")
TEMP_DIR = Path(r"C:\Higgs_clone_data\temp")

DOWNLOADS = [
    # Stage 1: SDXL + IP-Adapter FaceID Plus v2 + Scene Anchor IP-Adapter Plus + ViT-H CLIP Vision
    (
        "https://huggingface.co/RunDiffusion/Juggernaut-XL-v9/resolve/main/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
        MODELS_DIR / "checkpoints" / "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors",
    ),
    (
        "https://huggingface.co/h94/IP-Adapter-FaceID/resolve/main/ip-adapter-faceid-plusv2_sdxl.bin",
        MODELS_DIR / "ipadapter" / "ip-adapter-faceid-plusv2_sdxl.bin",
    ),
    (
        "https://huggingface.co/h94/IP-Adapter-FaceID/resolve/main/ip-adapter-faceid-plusv2_sdxl_lora.safetensors",
        MODELS_DIR / "loras" / "ip-adapter-faceid-plusv2_sdxl_lora.safetensors",
    ),
    (
        "https://huggingface.co/h94/IP-Adapter/resolve/main/sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors",
        MODELS_DIR / "ipadapter" / "ip-adapter-plus_sdxl_vit-h.safetensors",
    ),
    (
        "https://huggingface.co/h94/IP-Adapter/resolve/main/models/image_encoder/model.safetensors",
        MODELS_DIR / "clip_vision" / "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors",
    ),
    # Stage 2: Wan 2.2 I2V A14B GGUF (HighNoise + LowNoise Q4_K_M) + 4-step Lightning LoRAs + UMT5-XXL + VAE
    (
        "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf",
        MODELS_DIR / "unet" / "Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf",
    ),
    (
        "https://huggingface.co/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf",
        MODELS_DIR / "unet" / "Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf",
    ),
    (
        "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
        MODELS_DIR / "loras" / "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors",
    ),
    (
        "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
        MODELS_DIR / "loras" / "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors",
    ),
    (
        "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors",
        MODELS_DIR / "text_encoders" / "umt5_xxl_fp8_e4m3fn_scaled.safetensors",
    ),
    (
        "https://huggingface.co/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files/vae/wan_2.1_vae.safetensors",
        MODELS_DIR / "vae" / "wan_2.1_vae.safetensors",
    ),
]

BUFFALO_L_URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
BUFFALO_L_DIR = MODELS_DIR / "insightface" / "models" / "buffalo_l"


def download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    head = requests.head(url, allow_redirects=True, timeout=30)
    head.raise_for_status()
    expected_size = int(head.headers.get("Content-Length", "0") or 0)

    if dest.exists() and expected_size > 0 and dest.stat().st_size == expected_size:
        print(f"[SKIP] {dest.name} ({expected_size / (1024**3):.2f} GB already complete)")
        return

    part = dest.with_suffix(dest.suffix + ".part")
    resume_pos = part.stat().st_size if part.exists() else 0
    headers = {"Range": f"bytes={resume_pos}-"} if resume_pos > 0 else {}

    print(f"[GET] {dest.name} ({expected_size / (1024**3):.2f} GB) -> {dest}")
    with requests.get(url, stream=True, allow_redirects=True, headers=headers, timeout=60) as resp:
        if resp.status_code == 416:
            part.unlink(missing_ok=True)
            resume_pos = 0
            resp_full = requests.get(url, stream=True, allow_redirects=True, timeout=60)
            resp_full.raise_for_status()
            _write_stream(resp_full, part, expected_size, 0)
        else:
            resp.raise_for_status()
            mode = "ab" if resp.status_code == 206 and resume_pos > 0 else "wb"
            if mode == "wb":
                resume_pos = 0
            _write_stream(resp, part, expected_size, resume_pos, mode=mode)

    if expected_size > 0 and part.stat().st_size != expected_size:
        raise RuntimeError(
            f"Size mismatch for {dest.name}: got {part.stat().st_size}, expected {expected_size}"
        )
    part.replace(dest)
    print(f"[DONE] {dest.name}")


def _write_stream(resp: requests.Response, part: Path, total: int, downloaded: int, mode: str = "wb") -> None:
    last_pct = -1
    with open(part, mode) as f:
        for chunk in resp.iter_content(chunk_size=8 * 1024 * 1024):
            if not chunk:
                continue
            f.write(chunk)
            downloaded += len(chunk)
            if total > 0:
                pct = int((downloaded * 100) / total)
                if pct >= last_pct + 10 or pct == 100:
                    last_pct = pct
                    print(f"  ... {part.name}: {pct}% ({downloaded / (1024**3):.2f}/{total / (1024**3):.2f} GB)", flush=True)


def ensure_buffalo_l() -> None:
    required = ["1k3d68.onnx", "2d106det.onnx", "det_10g.onnx", "genderage.onnx", "w600k_r50.onnx"]
    if all((BUFFALO_L_DIR / f).exists() for f in required):
        print(f"[SKIP] InsightFace buffalo_l already present at {BUFFALO_L_DIR}")
        return

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = TEMP_DIR / "buffalo_l.zip"
    download_file(BUFFALO_L_URL, zip_path)
    BUFFALO_L_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            if member.is_dir():
                continue
            name = Path(member.filename).name
            target = BUFFALO_L_DIR / name
            with zf.open(member) as src, open(target, "wb") as dst:
                dst.write(src.read())
    zip_path.unlink(missing_ok=True)
    print(f"[DONE] Extracted InsightFace buffalo_l into {BUFFALO_L_DIR}")


if __name__ == "__main__":
    for url, dest in DOWNLOADS:
        download_file(url, dest)
    ensure_buffalo_l()
    print("=== All models downloaded cleanly ===")
    sys.exit(0)
