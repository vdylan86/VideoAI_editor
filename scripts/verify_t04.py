"""T0.4 API test & benchmark for Stage 1 (SDXL + IP-Adapter FaceID Plus v2 + Location Scene Anchor)."""

import asyncio, copy, io, json, sys
from pathlib import Path
import aiohttp
from PIL import Image
from _common import DEFAULT_DATA_ROOT, fetch_comfy_output, run_comfy_prompt

WORKFLOW_PATH = Path(__file__).resolve().parent.parent / "workflows" / "stage1_keyframe.json"
COMFY_INPUT_DIR, TEMP_DIR = DEFAULT_DATA_ROOT / "comfyui" / "input", DEFAULT_DATA_ROOT / "temp"

def make_txt2img_workflow(prompt: str, negative: str, width: int, height: int, seed: int, prefix: str) -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": negative}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "5": {"class_type": "KSampler", "inputs": {"model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0], "seed": seed, "steps": 22, "cfg": 5.5, "sampler_name": "dpmpp_2m", "scheduler": "karras", "denoise": 1.0}},
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": prefix}},
    }

async def ensure_test_assets(session: aiohttp.ClientSession) -> tuple[str, str]:
    COMFY_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    neg = "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime"
    assets = (
        ("t04_test_char.png", "Generating test character reference portrait...", "close up portrait photograph of a young East Asian woman with short bob black hair, wearing a red leather jacket, natural skin texture, looking straight at camera, neutral soft studio background, 85mm lens, sharp focus", neg, 832, 1024, 101, "t04_ref_char"),
        ("t04_test_loc.png", "Generating test location anchor image...", "wide angle interior photograph of an empty cozy retro diner at night, teal walls, red vinyl booth seats, warm amber pendant lamps, wet rain-streaked glass window with subtle neon reflections outside, cinematic lighting, no people", neg + ", people, person, woman, man", 1024, 576, 202, "t04_ref_loc"),
    )
    for fname, label, prompt, n_prompt, w, h, seed, prefix in assets:
        path = COMFY_INPUT_DIR / fname
        if not path.exists():
            print(f"[SETUP] {label}")
            hist, dt, _ = await run_comfy_prompt(session, make_txt2img_workflow(prompt, n_prompt, w, h, seed, prefix))
            path.write_bytes(await fetch_comfy_output(session, hist, ("images",)))
            print(f"[SETUP] Saved {path} ({dt:.2f}s)")
    return "t04_test_char.png", "t04_test_loc.png"

async def main() -> None:
    if not WORKFLOW_PATH.is_file():
        raise FileNotFoundError(f"Missing Stage 1 workflow template: {WORKFLOW_PATH}")
    template = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    shots = (
        ("shot1", "cinematic medium shot photograph of a young East Asian woman with short black hair in a red leather jacket sitting inside a retro diner red vinyl booth, warm amber pendant lighting, looking thoughtfully toward the rain-streaked window, 35mm film still", 4242),
        ("shot2", "cinematic wide-medium shot photograph from across the table of the same young East Asian woman with short black hair in a red leather jacket standing beside the red vinyl booth inside the retro diner, warm amber pendant lamps and rain-streaked window behind her, 35mm film still", 4243),
    )
    async with aiohttp.ClientSession() as session:
        char_name, loc_name = await ensure_test_assets(session)
        timings = []
        for name, prompt, seed in shots:
            wf = copy.deepcopy(template)
            wf["2"]["inputs"]["image"], wf["3"]["inputs"]["image"] = char_name, loc_name
            wf["8"]["inputs"]["text"], wf["11"]["inputs"]["seed"] = prompt, seed
            wf["13"]["inputs"]["filename_prefix"] = f"t04_{name}"
            hist, dt, _ = await run_comfy_prompt(session, wf)
            img_bytes = await fetch_comfy_output(session, hist, ("images",))
            (out := TEMP_DIR / f"t04_{name}.png").write_bytes(img_bytes)
            with Image.open(io.BytesIO(img_bytes)) as im:
                assert im.format == "PNG" and im.size == (1024, 576), f"Unexpected output: {im.format} {im.size}"
            timings.append(dt)
            print(f"[OK] {name}: 1024x576 PNG ({len(img_bytes)} bytes) in {dt:.2f}s -> {out}")
            assert dt < 45.0, f"{name} took {dt:.2f}s (>= 45s limit)"
        print(f"=== T0.4 Benchmark PASSED (timings: {[round(t, 2) for t in timings]}s) ===")

if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
