"""T0.2 verification probe: checks local ROCm PyTorch GPU detection and ComfyUI /system_stats."""

import json
import sys
import urllib.error
import urllib.request


COMFY_URL = "http://127.0.0.1:8188/system_stats"


def check_torch_rocm() -> None:
    import torch

    print(f"PyTorch: {torch.__version__}")
    hip_ver = getattr(torch.version, "hip", None)
    print(f"torch.version.hip: {hip_ver}")
    assert torch.cuda.is_available(), "torch.cuda.is_available() returned False"
    device_count = torch.cuda.device_count()
    assert device_count >= 1, f"Expected >= 1 GPU, got {device_count}"
    name = torch.cuda.get_device_name(0)
    props = torch.cuda.get_device_properties(0)
    vram_gb = props.total_memory / (1024**3)
    print(f"GPU[0]: {name} ({vram_gb:.2f} GB VRAM)")
    assert "7600 XT" in name, f"Expected RX 7600 XT in device name, got: {name}"
    assert vram_gb >= 15.0, f"Expected ~16 GB VRAM, got {vram_gb:.2f} GB"


def check_comfy_system_stats() -> None:
    try:
        with urllib.request.urlopen(COMFY_URL, timeout=10) as resp:
            assert resp.status == 200, f"Expected HTTP 200, got {resp.status}"
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise AssertionError(f"Failed to reach {COMFY_URL}: {exc}") from exc

    devices = data.get("devices", [])
    assert devices, f"No devices reported by ComfyUI /system_stats: {data}"
    print("ComfyUI /system_stats devices:", json.dumps(devices, indent=2))
    gpu_names = " ".join(str(d.get("name", "")) for d in devices)
    assert "7600 XT" in gpu_names, f"RX 7600 XT not found in ComfyUI devices: {devices}"
    max_vram_gb = max((d.get("vram_total", 0) / (1024**3)) for d in devices)
    assert max_vram_gb >= 15.0, f"Expected >= 15 GB VRAM in ComfyUI, got {max_vram_gb:.2f} GB"
    print(f"[OK] ComfyUI reports RX 7600 XT with {max_vram_gb:.2f} GB VRAM")


if __name__ == "__main__":
    check_torch_rocm()
    check_comfy_system_stats()
    print("=== T0.2 Smoke Check PASSED ===")
    sys.exit(0)
