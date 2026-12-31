"""T0.5 API test & benchmark for Stage 2 (Wan 2.2 I2V GGUF + 4-step Lightning LoRA at 640x360 & 832x480)."""

import asyncio
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

import aiohttp


COMFY_HTTP = "http://127.0.0.1:8188"
COMFY_WS = "ws://127.0.0.1:8188/ws"
WORKFLOW_PATH = Path(__file__).resolve().parent.parent / "workflows" / "stage2_wan22_i2v.json"
COMFY_INPUT_DIR = Path(r"C:\Higgs_clone_data\comfyui\input")
TEMP_DIR = Path(r"C:\Higgs_clone_data\temp")


async def poll_vram_peak(session: aiohttp.ClientSession, stop_event: asyncio.Event) -> dict:
    peak_used_gb = 0.0
    peak_torch_gb = 0.0
    total_gb = 0.0
    while not stop_event.is_set():
        try:
            async with session.get(f"{COMFY_HTTP}/system_stats", timeout=aiohttp.ClientTimeout(total=5)) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    for dev in data.get("devices", []):
                        vram_total = dev.get("vram_total", 0)
                        vram_free = dev.get("vram_free", 0)
                        torch_total = dev.get("torch_vram_total", 0)
                        total_gb = max(total_gb, vram_total / (1024**3))
                        used_gb = (vram_total - vram_free) / (1024**3)
                        peak_used_gb = max(peak_used_gb, used_gb)
                        peak_torch_gb = max(peak_torch_gb, torch_total / (1024**3))
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            pass
    return {
        "vram_total_gb": round(total_gb, 2),
        "peak_device_used_gb": round(peak_used_gb, 2),
        "peak_torch_reserved_gb": round(peak_torch_gb, 2),
    }


async def run_comfy_prompt(session: aiohttp.ClientSession, workflow: dict) -> tuple[dict, float, dict]:
    client_id = str(uuid.uuid4())
    stop_event = asyncio.Event()
    vram_task = asyncio.create_task(poll_vram_peak(session, stop_event))
    t0 = time.perf_counter()

    try:
        async with session.ws_connect(f"{COMFY_WS}?clientId={client_id}") as ws:
            async with session.post(f"{COMFY_HTTP}/prompt", json={"prompt": workflow, "client_id": client_id}) as resp:
                body = await resp.json()
                assert resp.status == 200, f"ComfyUI /prompt failed ({resp.status}): {body}"
                prompt_id = body["prompt_id"]

            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    payload = json.loads(msg.data)
                    msg_type = payload.get("type")
                    data = payload.get("data", {})
                    if data.get("prompt_id") != prompt_id:
                        continue
                    if msg_type in ("execution_error", "execution_interrupted"):
                        raise RuntimeError(f"ComfyUI {msg_type}: {json.dumps(data, indent=2)}")
                    if msg_type == "execution_success" or (msg_type == "executing" and data.get("node") is None):
                        break
                elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED):
                    raise RuntimeError(f"WebSocket closed unexpectedly: {msg}")
    finally:
        stop_event.set()
        vram_stats = await vram_task

    elapsed = time.perf_counter() - t0
    async with session.get(f"{COMFY_HTTP}/history/{prompt_id}") as hist_resp:
        assert hist_resp.status == 200
        history = await hist_resp.json()
    return history[prompt_id], elapsed, vram_stats


async def fetch_first_video(session: aiohttp.ClientSession, history_entry: dict) -> bytes:
    outputs = history_entry.get("outputs", {})
    for node_out in outputs.values():
        for key in ("gifs", "videos"):
            items = node_out.get(key, [])
            if items:
                meta = items[0]
                params = {
                    "filename": meta["filename"],
                    "subfolder": meta.get("subfolder", ""),
                    "type": meta.get("type", "output"),
                }
                async with session.get(f"{COMFY_HTTP}/view", params=params) as resp:
                    assert resp.status == 200, f"Failed to fetch output video: {resp.status}"
                    return await resp.read()
    raise AssertionError(f"No output video found in history: {outputs}")


def resolve_ffprobe() -> str:
    found = shutil.which("ffprobe")
    if found:
        return found
    conda_ffprobe = Path(sys.executable).parent / "Library" / "bin" / "ffprobe.exe"
    if conda_ffprobe.is_file():
        return str(conda_ffprobe)
    raise FileNotFoundError("ffprobe executable not found on PATH or in Conda Library\\bin")


def verify_mp4_ffprobe(mp4_path: Path, expected_width: int, expected_height: int, expected_frames: int = 49, expected_fps: int = 16) -> dict:
    assert mp4_path.is_file() and mp4_path.stat().st_size > 10_000, f"Invalid MP4 file: {mp4_path}"
    cmd = [
        resolve_ffprobe(),
        "-v", "error",
        "-select_streams", "v:0",
        "-count_frames",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate,nb_read_frames",
        "-of", "json",
        str(mp4_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    probe = json.loads(res.stdout)
    streams = probe.get("streams", [])
    assert streams, f"No video stream found in {mp4_path}: {probe}"
    st = streams[0]
    width = int(st["width"])
    height = int(st["height"])
    frames = int(st["nb_read_frames"])
    num, den = st["r_frame_rate"].split("/")
    fps = round(float(num) / float(den), 2)
    assert width == expected_width and height == expected_height, (
        f"Expected {expected_width}x{expected_height}, got {width}x{height}"
    )
    assert frames == expected_frames, f"Expected {expected_frames} frames, got {frames}"
    assert abs(fps - expected_fps) < 0.1, f"Expected {expected_fps} fps, got {fps}"
    return {"codec": st["codec_name"], "width": width, "height": height, "frames": frames, "fps": fps}


async def main() -> None:
    if not WORKFLOW_PATH.is_file():
        raise FileNotFoundError(f"Missing Stage 2 workflow template: {WORKFLOW_PATH}")

    stage1_src = TEMP_DIR / "t04_shot1.png"
    assert stage1_src.is_file(), f"Run T0.4 first; missing Stage 1 keyframe at {stage1_src}"
    COMFY_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    input_name = "t05_start_frame.png"
    shutil.copyfile(stage1_src, COMFY_INPUT_DIR / input_name)

    template = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    runs = [
        {"name": "640x360", "width": 640, "height": 360, "seed": 7001, "out": TEMP_DIR / "t05_640x360.mp4"},
        {"name": "832x480", "width": 832, "height": 480, "seed": 7002, "out": TEMP_DIR / "t05_832x480.mp4"},
    ]

    results = []
    async with aiohttp.ClientSession() as session:
        for cfg in runs:
            wf = copy.deepcopy(template)
            wf["10"]["inputs"]["image"] = input_name
            wf["11"]["inputs"]["width"] = cfg["width"]
            wf["11"]["inputs"]["height"] = cfg["height"]
            wf["11"]["inputs"]["length"] = 49
            wf["12"]["inputs"]["noise_seed"] = cfg["seed"]
            wf["13"]["inputs"]["noise_seed"] = cfg["seed"]
            wf["15"]["inputs"]["filename_prefix"] = f"t05_{cfg['name']}"

            print(f"[RUN] Submitting Wan 2.2 I2V {cfg['name']} (49 frames, 4 steps)...")
            hist, dt, vram = await run_comfy_prompt(session, wf)
            video_bytes = await fetch_first_video(session, hist)
            cfg["out"].write_bytes(video_bytes)

            probe = verify_mp4_ffprobe(cfg["out"], cfg["width"], cfg["height"], expected_frames=49, expected_fps=16)
            entry = {
                "resolution": cfg["name"],
                "elapsed_sec": round(dt, 2),
                "size_mb": round(len(video_bytes) / (1024**2), 2),
                **vram,
                **probe,
            }
            results.append(entry)
            print(f"[OK] {cfg['name']}: {json.dumps(entry)}")

    print("=== T0.5 Benchmark PASSED ===")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
