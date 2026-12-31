"""Download consolidated Stage 1 & Stage 2 model weights directly into DATA_ROOT\\models\\ without HF cache duplication."""

from pathlib import Path
import sys, zipfile, requests

MODELS_DIR = Path(r"C:\Higgs_clone_data\models")
TEMP_DIR = Path(r"C:\Higgs_clone_data\temp")
BUFFALO_L_URL = "https://github.com/deepinsight/insightface/releases/download/v0.7/buffalo_l.zip"
BUFFALO_L_DIR = MODELS_DIR / "insightface" / "models" / "buffalo_l"

_HF = "https://huggingface.co"
_WAN = f"{_HF}/Comfy-Org/Wan_2.2_ComfyUI_Repackaged/resolve/main/split_files"
DOWNLOADS = [
    (f"{_HF}/RunDiffusion/Juggernaut-XL-v9/resolve/main/Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors", MODELS_DIR / "checkpoints" / "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"),
    (f"{_HF}/h94/IP-Adapter-FaceID/resolve/main/ip-adapter-faceid-plusv2_sdxl.bin", MODELS_DIR / "ipadapter" / "ip-adapter-faceid-plusv2_sdxl.bin"),
    (f"{_HF}/h94/IP-Adapter-FaceID/resolve/main/ip-adapter-faceid-plusv2_sdxl_lora.safetensors", MODELS_DIR / "loras" / "ip-adapter-faceid-plusv2_sdxl_lora.safetensors"),
    (f"{_HF}/h94/IP-Adapter/resolve/main/sdxl_models/ip-adapter-plus_sdxl_vit-h.safetensors", MODELS_DIR / "ipadapter" / "ip-adapter-plus_sdxl_vit-h.safetensors"),
    (f"{_HF}/h94/IP-Adapter/resolve/main/models/image_encoder/model.safetensors", MODELS_DIR / "clip_vision" / "CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors"),
    (f"{_HF}/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/HighNoise/Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf", MODELS_DIR / "unet" / "Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf"),
    (f"{_HF}/QuantStack/Wan2.2-I2V-A14B-GGUF/resolve/main/LowNoise/Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf", MODELS_DIR / "unet" / "Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf"),
    (f"{_WAN}/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", MODELS_DIR / "loras" / "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors"),
    (f"{_WAN}/loras/wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", MODELS_DIR / "loras" / "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors"),
    (f"{_WAN}/text_encoders/umt5_xxl_fp8_e4m3fn_scaled.safetensors", MODELS_DIR / "text_encoders" / "umt5_xxl_fp8_e4m3fn_scaled.safetensors"),
    (f"{_WAN}/vae/wan_2.1_vae.safetensors", MODELS_DIR / "vae" / "wan_2.1_vae.safetensors"),
]

def _write_stream(resp: requests.Response, part: Path, total: int, downloaded: int, mode: str = "wb") -> None:
    last_pct = -1
    with open(part, mode) as f:
        for chunk in resp.iter_content(chunk_size=8 * 1024 * 1024):
            if not chunk: continue
            f.write(chunk)
            downloaded += len(chunk)
            if total > 0 and ((pct := int(downloaded * 100 / total)) >= last_pct + 10 or pct == 100):
                last_pct = pct
                print(f"  ... {part.name}: {pct}% ({downloaded / (1024**3):.2f}/{total / (1024**3):.2f} GB)", flush=True)

def download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    head = requests.head(url, allow_redirects=True, timeout=30)
    head.raise_for_status()
    expected_size = int(head.headers.get("Content-Length", "0") or 0)
    if dest.exists() and expected_size > 0 and dest.stat().st_size == expected_size:
        print(f"[SKIP] {dest.name} ({expected_size / (1024**3):.2f} GB already complete)"); return
    part = dest.with_suffix(dest.suffix + ".part")
    resume_pos = part.stat().st_size if part.exists() else 0
    print(f"[GET] {dest.name} ({expected_size / (1024**3):.2f} GB) -> {dest}")
    with requests.get(url, stream=True, allow_redirects=True, headers={"Range": f"bytes={resume_pos}-"} if resume_pos > 0 else {}, timeout=60) as resp:
        if resp.status_code == 416:
            part.unlink(missing_ok=True)
            with requests.get(url, stream=True, allow_redirects=True, timeout=60) as resp_full:
                resp_full.raise_for_status()
                _write_stream(resp_full, part, expected_size, 0)
        else:
            resp.raise_for_status()
            mode = "ab" if resp.status_code == 206 and resume_pos > 0 else "wb"
            _write_stream(resp, part, expected_size, resume_pos if mode == "ab" else 0, mode=mode)
    if expected_size > 0 and part.stat().st_size != expected_size:
        raise RuntimeError(f"Size mismatch for {dest.name}: got {part.stat().st_size}, expected {expected_size}")
    part.replace(dest)
    print(f"[DONE] {dest.name}")

def ensure_buffalo_l() -> None:
    if all((BUFFALO_L_DIR / f).exists() for f in ("1k3d68.onnx", "2d106det.onnx", "det_10g.onnx", "genderage.onnx", "w600k_r50.onnx")):
        print(f"[SKIP] InsightFace buffalo_l already present at {BUFFALO_L_DIR}"); return
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    zip_path = TEMP_DIR / "buffalo_l.zip"
    download_file(BUFFALO_L_URL, zip_path)
    BUFFALO_L_DIR.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as zf:
        for m in zf.infolist():
            if not m.is_dir(): (BUFFALO_L_DIR / Path(m.filename).name).write_bytes(zf.read(m))
    zip_path.unlink(missing_ok=True)
    print(f"[DONE] Extracted InsightFace buffalo_l into {BUFFALO_L_DIR}")

if __name__ == "__main__":
    for url, dest in DOWNLOADS: download_file(url, dest)
    ensure_buffalo_l()
    print("=== All models downloaded cleanly ===")
    sys.exit(0)
