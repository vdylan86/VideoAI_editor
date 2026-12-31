"""Shared utilities for Higgs_clone verification and maintenance scripts."""

from __future__ import annotations

import asyncio, json, shutil, subprocess, sys, time, uuid
from pathlib import Path
from typing import Any

DEFAULT_DATA_ROOT = Path(r"C:\Higgs_clone_data")
COMFY_HTTP = "http://127.0.0.1:8188"
COMFY_WS = "ws://127.0.0.1:8188/ws"

def resolve_binary(name: str) -> str:
    """Locate binary on PATH or in the active Conda env's Library\\bin."""
    if found := shutil.which(name):
        return found
    conda_bin = Path(sys.executable).parent / "Library" / "bin" / f"{name}.exe"
    if conda_bin.is_file():
        return str(conda_bin)
    raise FileNotFoundError(f"{name} not found on PATH or in Conda Library\\bin")

def find_large_files(root_dir: Path, threshold_bytes: int) -> list[str]:
    """Return sorted file paths under root_dir exceeding threshold_bytes."""
    if not root_dir.is_dir():
        return []
    out: list[str] = []
    for p in sorted(root_dir.rglob("*")):
        if p.is_file():
            try:
                if p.stat().st_size > threshold_bytes:
                    out.append(str(p))
            except OSError:
                pass
    return out

def probe_mp4(mp4_path: Path) -> dict[str, Any]:
    """Inspect video stream metadata of an MP4 using ffprobe."""
    res = subprocess.run(
        [resolve_binary("ffprobe"), "-v", "error", "-select_streams", "v:0", "-count_frames",
         "-show_entries", "stream=codec_name,width,height,r_frame_rate,nb_read_frames", "-of", "json", str(mp4_path)],
        capture_output=True, text=True, check=True,
    )
    streams = json.loads(res.stdout).get("streams", [])
    assert streams, f"No video stream found in {mp4_path}"
    st = streams[0]
    num, den = st["r_frame_rate"].split("/")
    return {"codec": st["codec_name"], "width": int(st["width"]), "height": int(st["height"]), "frames": int(st["nb_read_frames"]), "fps": round(float(num) / float(den), 2)}

async def _poll_vram_peak(session: Any, stop_event: asyncio.Event) -> dict[str, float]:
    peak_used_gb = peak_torch_gb = total_gb = 0.0
    while not stop_event.is_set():
        try:
            async with session.get(f"{COMFY_HTTP}/system_stats", timeout=5) as resp:
                if resp.status == 200:
                    for dev in (await resp.json()).get("devices", []):
                        vt = dev.get("vram_total", 0)
                        total_gb = max(total_gb, vt / (1024**3))
                        peak_used_gb = max(peak_used_gb, (vt - dev.get("vram_free", 0)) / (1024**3))
                        peak_torch_gb = max(peak_torch_gb, dev.get("torch_vram_total", 0) / (1024**3))
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=0.5)
        except asyncio.TimeoutError:
            pass
    return {"vram_total_gb": round(total_gb, 2), "peak_device_used_gb": round(peak_used_gb, 2), "peak_torch_reserved_gb": round(peak_torch_gb, 2)}

async def run_comfy_prompt(session: Any, workflow: dict[str, Any], *, poll_vram: bool = False) -> tuple[dict[str, Any], float, dict[str, float]]:
    """Submit a ComfyUI workflow over HTTP+WS, await completion, and return (history, elapsed, vram_stats)."""
    import aiohttp

    client_id, stop_event = str(uuid.uuid4()), asyncio.Event()
    vram_task = asyncio.create_task(_poll_vram_peak(session, stop_event)) if poll_vram else None
    t0 = time.perf_counter()
    try:
        async with session.ws_connect(f"{COMFY_WS}?clientId={client_id}") as ws:
            async with session.post(f"{COMFY_HTTP}/prompt", json={"prompt": workflow, "client_id": client_id}) as resp:
                body = await resp.json()
                assert resp.status == 200, f"ComfyUI /prompt failed ({resp.status}): {body}"
                prompt_id = body["prompt_id"]
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    p = json.loads(msg.data)
                    mtype, data = p.get("type"), p.get("data", {})
                    if data.get("prompt_id") != prompt_id:
                        continue
                    if mtype in ("execution_error", "execution_interrupted"):
                        raise RuntimeError(f"ComfyUI {mtype}: {json.dumps(data, indent=2)}")
                    if mtype == "execution_success" or (mtype == "executing" and data.get("node") is None):
                        break
                elif msg.type in (aiohttp.WSMsgType.ERROR, aiohttp.WSMsgType.CLOSED):
                    raise RuntimeError(f"WebSocket closed unexpectedly: {msg}")
    finally:
        stop_event.set()
        vram_stats = await vram_task if vram_task else {}
    async with session.get(f"{COMFY_HTTP}/history/{prompt_id}") as hresp:
        assert hresp.status == 200
        return (await hresp.json())[prompt_id], time.perf_counter() - t0, vram_stats

async def fetch_comfy_output(session: Any, history_entry: dict[str, Any], keys: tuple[str, ...]) -> bytes:
    """Download the first matching ComfyUI output artifact from /view."""
    outputs = history_entry.get("outputs", {})
    for node_out in outputs.values():
        for key in keys:
            if items := node_out.get(key, []):
                meta = items[0]
                async with session.get(f"{COMFY_HTTP}/view", params={"filename": meta["filename"], "subfolder": meta.get("subfolder", ""), "type": meta.get("type", "output")}) as resp:
                    assert resp.status == 200, f"Failed to fetch output: {resp.status}"
                    return await resp.read()
    raise AssertionError(f"No {keys} output found in history: {outputs}")
