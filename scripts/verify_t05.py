"""T0.5 API test & benchmark for Stage 2 (Wan 2.2 I2V GGUF + 4-step Lightning LoRA at 640x360 & 832x480)."""

import asyncio, copy, json, shutil, sys
from pathlib import Path
import aiohttp
from _common import DEFAULT_DATA_ROOT, fetch_comfy_output, probe_mp4, run_comfy_prompt

WORKFLOW_PATH = Path(__file__).resolve().parent.parent / "workflows" / "stage2_wan22_i2v.json"
COMFY_INPUT_DIR, TEMP_DIR = DEFAULT_DATA_ROOT / "comfyui" / "input", DEFAULT_DATA_ROOT / "temp"

def verify_mp4_ffprobe(mp4_path: Path, expected_width: int, expected_height: int, expected_frames: int = 49, expected_fps: int = 16) -> dict:
    assert mp4_path.is_file() and mp4_path.stat().st_size > 10_000, f"Invalid MP4 file: {mp4_path}"
    st = probe_mp4(mp4_path)
    assert (st["width"], st["height"]) == (expected_width, expected_height), f"Expected {expected_width}x{expected_height}, got {st['width']}x{st['height']}"
    assert st["frames"] == expected_frames and abs(st["fps"] - expected_fps) < 0.1, f"Unexpected frames/fps: {st}"
    return st

async def main() -> None:
    if not WORKFLOW_PATH.is_file():
        raise FileNotFoundError(f"Missing Stage 2 workflow template: {WORKFLOW_PATH}")
    stage1_src = TEMP_DIR / "t04_shot1.png"
    assert stage1_src.is_file(), f"Run T0.4 first; missing Stage 1 keyframe at {stage1_src}"
    COMFY_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(stage1_src, COMFY_INPUT_DIR / (input_name := "t05_start_frame.png"))
    template = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    results = []
    async with aiohttp.ClientSession() as session:
        for name, width, height, seed in (("640x360", 640, 360, 7001), ("832x480", 832, 480, 7002)):
            wf = copy.deepcopy(template)
            wf["10"]["inputs"]["image"] = input_name
            wf["11"]["inputs"].update({"width": width, "height": height, "length": 49})
            wf["12"]["inputs"]["noise_seed"] = wf["13"]["inputs"]["noise_seed"] = seed
            wf["15"]["inputs"]["filename_prefix"] = f"t05_{name}"
            print(f"[RUN] Submitting Wan 2.2 I2V {name} (49 frames, 4 steps)...")
            hist, dt, vram = await run_comfy_prompt(session, wf, poll_vram=True)
            video_bytes = await fetch_comfy_output(session, hist, ("gifs", "videos"))
            (out := TEMP_DIR / f"t05_{name}.mp4").write_bytes(video_bytes)
            entry = {"resolution": name, "elapsed_sec": round(dt, 2), "size_mb": round(len(video_bytes) / (1024**2), 2), **vram, **verify_mp4_ffprobe(out, width, height)}
            results.append(entry)
            print(f"[OK] {name}: {json.dumps(entry)}")
    print("=== T0.5 Benchmark PASSED ===", json.dumps(results, indent=2), sep="\n")

if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
