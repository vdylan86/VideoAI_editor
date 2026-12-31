"""T0.4 API test & benchmark for Stage 1 (SDXL + IP-Adapter FaceID Plus v2 + Location Scene Anchor)."""

import asyncio
import copy
import io
import json
from pathlib import Path
import sys
import time
import uuid

import aiohttp
from PIL import Image


COMFY_HTTP = "http://127.0.0.1:8188"
COMFY_WS = "ws://127.0.0.1:8188/ws"
WORKFLOW_PATH = Path(__file__).resolve().parent.parent / "workflows" / "stage1_keyframe.json"
COMFY_INPUT_DIR = Path(r"C:\Higgs_clone_data\comfyui\input")
TEMP_DIR = Path(r"C:\Higgs_clone_data\temp")


async def run_comfy_prompt(session: aiohttp.ClientSession, workflow: dict) -> tuple[dict, float]:
    client_id = str(uuid.uuid4())
    t0 = time.perf_counter()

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

    elapsed = time.perf_counter() - t0
    async with session.get(f"{COMFY_HTTP}/history/{prompt_id}") as hist_resp:
        assert hist_resp.status == 200
        history = await hist_resp.json()
    return history[prompt_id], elapsed


async def fetch_first_image(session: aiohttp.ClientSession, history_entry: dict) -> bytes:
    outputs = history_entry.get("outputs", {})
    for node_out in outputs.values():
        images = node_out.get("images", [])
        if images:
            img_meta = images[0]
            params = {
                "filename": img_meta["filename"],
                "subfolder": img_meta.get("subfolder", ""),
                "type": img_meta.get("type", "output"),
            }
            async with session.get(f"{COMFY_HTTP}/view", params=params) as resp:
                assert resp.status == 200, f"Failed to fetch output image: {resp.status}"
                return await resp.read()
    raise AssertionError(f"No output images found in history: {outputs}")


def make_txt2img_workflow(prompt: str, negative: str, width: int, height: int, seed: int, prefix: str) -> dict:
    return {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors"}},
        "2": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": prompt}},
        "3": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["1", 1], "text": negative}},
        "4": {"class_type": "EmptyLatentImage", "inputs": {"width": width, "height": height, "batch_size": 1}},
        "5": {
            "class_type": "KSampler",
            "inputs": {
                "model": ["1", 0],
                "positive": ["2", 0],
                "negative": ["3", 0],
                "latent_image": ["4", 0],
                "seed": seed,
                "steps": 22,
                "cfg": 5.5,
                "sampler_name": "dpmpp_2m",
                "scheduler": "karras",
                "denoise": 1.0,
            },
        },
        "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
        "7": {"class_type": "SaveImage", "inputs": {"images": ["6", 0], "filename_prefix": prefix}},
    }


async def ensure_test_assets(session: aiohttp.ClientSession) -> tuple[str, str]:
    COMFY_INPUT_DIR.mkdir(parents=True, exist_ok=True)
    char_name = "t04_test_char.png"
    loc_name = "t04_test_loc.png"
    char_path = COMFY_INPUT_DIR / char_name
    loc_path = COMFY_INPUT_DIR / loc_name

    neg = "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime"
    if not char_path.exists():
        print("[SETUP] Generating test character reference portrait...")
        wf = make_txt2img_workflow(
            "close up portrait photograph of a young East Asian woman with short bob black hair, wearing a red leather jacket, natural skin texture, looking straight at camera, neutral soft studio background, 85mm lens, sharp focus",
            neg,
            832,
            1024,
            101,
            "t04_ref_char",
        )
        hist, dt = await run_comfy_prompt(session, wf)
        char_path.write_bytes(await fetch_first_image(session, hist))
        print(f"[SETUP] Saved {char_path} ({dt:.2f}s)")

    if not loc_path.exists():
        print("[SETUP] Generating test location anchor image...")
        wf = make_txt2img_workflow(
            "wide angle interior photograph of an empty cozy retro diner at night, teal walls, red vinyl booth seats, warm amber pendant lamps, wet rain-streaked glass window with subtle neon reflections outside, cinematic lighting, no people",
            neg + ", people, person, woman, man",
            1024,
            576,
            202,
            "t04_ref_loc",
        )
        hist, dt = await run_comfy_prompt(session, wf)
        loc_path.write_bytes(await fetch_first_image(session, hist))
        print(f"[SETUP] Saved {loc_path} ({dt:.2f}s)")

    return char_name, loc_name


async def main() -> None:
    if not WORKFLOW_PATH.is_file():
        raise FileNotFoundError(f"Missing Stage 1 workflow template: {WORKFLOW_PATH}")

    template = json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    async with aiohttp.ClientSession() as session:
        char_name, loc_name = await ensure_test_assets(session)

        shots = [
            {
                "name": "shot1",
                "prompt": "cinematic medium shot photograph of a young East Asian woman with short black hair in a red leather jacket sitting inside a retro diner red vinyl booth, warm amber pendant lighting, looking thoughtfully toward the rain-streaked window, 35mm film still",
                "seed": 4242,
                "out": TEMP_DIR / "t04_shot1.png",
            },
            {
                "name": "shot2",
                "prompt": "cinematic wide-medium shot photograph from across the table of the same young East Asian woman with short black hair in a red leather jacket standing beside the red vinyl booth inside the retro diner, warm amber pendant lamps and rain-streaked window behind her, 35mm film still",
                "seed": 4243,
                "out": TEMP_DIR / "t04_shot2.png",
            },
        ]

        timings = []
        for shot in shots:
            wf = copy.deepcopy(template)
            wf["2"]["inputs"]["image"] = char_name
            wf["3"]["inputs"]["image"] = loc_name
            wf["8"]["inputs"]["text"] = shot["prompt"]
            wf["11"]["inputs"]["seed"] = shot["seed"]
            wf["13"]["inputs"]["filename_prefix"] = f"t04_{shot['name']}"

            hist, dt = await run_comfy_prompt(session, wf)
            img_bytes = await fetch_first_image(session, hist)
            shot["out"].write_bytes(img_bytes)

            with Image.open(io.BytesIO(img_bytes)) as im:
                assert im.format == "PNG", f"Expected PNG, got {im.format}"
                assert im.size == (1024, 576), f"Expected 1024x576, got {im.size}"

            timings.append(dt)
            print(f"[OK] {shot['name']}: 1024x576 PNG ({len(img_bytes)} bytes) in {dt:.2f}s -> {shot['out']}")
            assert dt < 45.0, f"{shot['name']} took {dt:.2f}s (>= 45s limit)"

        print(f"=== T0.4 Benchmark PASSED (timings: {[round(t, 2) for t in timings]}s) ===")


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
