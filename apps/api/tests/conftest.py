from __future__ import annotations

import asyncio
import io
import json
import os
import subprocess
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.comfy_client import ComfyClient
from app.config import Settings
from app.db import init_db
from app.main import create_app
from app.postprocess import resolve_ffmpeg_binaries
from app.queue import GpuJobQueue
from app.stage1 import make_stage1_handler
from app.stage2 import make_stage2_handler
from app.stage3 import make_stage3_handler


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(DATA_ROOT=tmp_path / "higgs_data", COMFYUI_URL="http://127.0.0.1:8188", API_PORT=8000)


@pytest.fixture
def temp_db_path(tmp_path: Path) -> Path:
    return tmp_path / "db" / "test_higgs.db"


@pytest.fixture
def client(test_settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(test_settings)) as test_client:
        yield test_client


def make_png_bytes(width: int = 64, height: int = 64, color: tuple[int, int, int] = (20, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=color).save(buf, format="PNG")
    return buf.getvalue()


def is_comfyui_reachable(url: str = "http://127.0.0.1:8188") -> bool:
    if os.environ.get("RUN_LIVE_COMFYUI") == "0": return False
    if os.environ.get("RUN_LIVE_COMFYUI") == "1": return True
    try: return httpx.get(f"{url.rstrip('/')}/system_stats", timeout=0.5).status_code == 200
    except Exception: return False


class FakeWebSocket:
    def __init__(self, messages: list[str | bytes]) -> None: self._messages = list(messages)
    async def __aenter__(self) -> FakeWebSocket: return self
    async def __aexit__(self, *args: Any) -> None: return None
    def __aiter__(self) -> AsyncIterator[str | bytes]: return self._iter()
    async def _iter(self) -> AsyncIterator[str | bytes]:
        for msg in self._messages:
            await asyncio.sleep(0)
            yield msg


class StubComfyRuntime:
    """Mock ComfyUI HTTP + WS backend supporting both Stage 1 (PNG) and Stage 2 (MP4)."""

    def __init__(
        self, *, mode: str = "stage1", output_pngs: list[bytes] | None = None,
        output_mp4: bytes = b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isomFAKEVIDEO",
        history_output_key: str = "gifs", fail_message: str | None = None,
        fail_on_view: bool = False, interrupt_on_wait: bool = False, on_prompt_submitted: Any = None,
    ) -> None:
        self.mode, self.output_pngs, self.output_mp4 = mode, list(output_pngs or [make_png_bytes(1024, 576)]), output_mp4
        self.history_output_key, self.fail_message, self.fail_on_view = history_output_key, fail_message, fail_on_view
        self.interrupt_on_wait, self.on_prompt_submitted = interrupt_on_wait, on_prompt_submitted
        self.submitted_prompts: list[dict[str, Any]] = []
        self.uploaded_files: list[str] = []
        self.interrupt_called, self.prompt_started = asyncio.Event(), asyncio.Event()
        self._run_count = 0

    def build_client(self, base_url: str = "http://127.0.0.1:8188") -> ComfyClient:
        rt = self

        def http_handler(req: httpx.Request) -> httpx.Response:
            p = req.url.path
            if req.method == "POST" and p == "/upload/image":
                disp = req.content.decode("latin-1", errors="ignore")
                name = next((t.split('"', 1)[0] for t in disp.split('filename="')[1:] if t.split('"', 1)[0]), f"uploaded_{len(rt.uploaded_files)}.png")
                sub = "higgs_stage1" if "higgs_stage1" in disp else ("higgs_stage2" if "higgs_stage2" in disp else "")
                rt.uploaded_files.append(f"{sub}/{name}" if sub else name)
                return httpx.Response(200, json={"name": name, "subfolder": sub, "type": "input"})
            if req.method == "POST" and p == "/prompt":
                body = json.loads(req.content.decode("utf-8"))
                rt._run_count += 1
                pid = f"{rt.mode}-prompt-{rt._run_count}"
                rt.submitted_prompts.append({"prompt_id": pid, "prompt": body["prompt"], "client_id": body["client_id"]})
                if rt.on_prompt_submitted is not None: rt.on_prompt_submitted(pid)
                return httpx.Response(200, json={"prompt_id": pid, "number": rt._run_count})
            if req.method == "GET" and p.startswith("/history/"):
                pid = p.rsplit("/", 1)[-1]
                if rt.mode == "stage2":
                    out = {"15": {rt.history_output_key: [{"filename": f"{pid}_out.mp4", "subfolder": "", "type": "output", "format": "video/h264-mp4"}]}}
                else:
                    idx = int(pid.rsplit("-", 1)[-1]) - 1
                    out = {"13": {"images": [{"filename": f"stage1_out_{idx}.png", "subfolder": "", "type": "output"}]}}
                return httpx.Response(200, json={pid: {"outputs": out}})
            if req.method == "GET" and p == "/view":
                if rt.mode == "stage2":
                    if rt.fail_on_view: return httpx.Response(500, text="Failed to read video output")
                    return httpx.Response(200, content=rt.output_mp4, headers={"content-type": "video/mp4"})
                fn = req.url.params.get("filename", "")
                idx = int(fn.split("stage1_out_", 1)[1].split(".", 1)[0]) if "stage1_out_" in fn else 0
                return httpx.Response(200, content=rt.output_pngs[min(idx, len(rt.output_pngs) - 1)], headers={"content-type": "image/png"})
            if req.method == "POST" and p == "/interrupt":
                rt.interrupt_called.set(); return httpx.Response(200, json={})
            if req.method == "GET" and p == "/system_stats":
                return httpx.Response(200, json={"system": {"os": "nt"}})
            return httpx.Response(404, json={"error": f"Unhandled {req.method} {p}"})

        @asynccontextmanager
        async def ws_connect(_url: str) -> AsyncIterator[Any]:
            async def stream() -> AsyncIterator[str | bytes]:
                yield b"\x00\x01"
                pid = f"{rt.mode}-prompt-{rt._run_count}"
                rt.prompt_started.set()
                if rt.interrupt_on_wait:
                    await rt.interrupt_called.wait()
                    yield json.dumps({"type": "execution_interrupted", "data": {"prompt_id": pid}})
                    return
                if rt.fail_message is not None:
                    yield json.dumps({"type": "execution_error", "data": {"prompt_id": pid, "exception_message": rt.fail_message}})
                    return
                yield json.dumps({"type": "progress", "data": {"value": 1, "max": 2, "prompt_id": pid}})
                yield json.dumps({"type": "progress", "data": {"value": 2, "max": 2, "prompt_id": pid}})
                yield json.dumps({"type": "execution_success", "data": {"prompt_id": pid}})

            class _WS:
                async def __aenter__(self) -> _WS: return self
                async def __aexit__(self, *a: Any) -> None: return None
                def __aiter__(self) -> AsyncIterator[str | bytes]: return stream()
            yield _WS()

        return ComfyClient(base_url=base_url, http_transport=httpx.MockTransport(http_handler), ws_connect=ws_connect)


def setup_app_with_queue(
    test_settings: Settings, *, comfy: ComfyClient | None = None,
    stages: tuple[str, ...] = ("stage1_keyframe", "stage2_animate", "stage3_export"),
) -> tuple[Any, GpuJobQueue]:
    test_settings.ensure_data_dirs()
    init_db(test_settings.db_path)
    cc = comfy or ComfyClient(base_url=test_settings.COMFYUI_URL)
    queue = GpuJobQueue(db_path=test_settings.db_path, comfy_client=cc)
    factories = {"stage1_keyframe": make_stage1_handler, "stage2_animate": make_stage2_handler, "stage3_export": make_stage3_handler}
    for st in stages:
        queue.register_handler(st, factories[st](test_settings))
    app = create_app(test_settings)
    app.state.comfy_client, app.state.job_queue = cc, queue
    return app, queue


def assert_valid_comfy_graph(workflow: dict[str, Any]) -> None:
    assert workflow, "Workflow must not be empty"
    for nid, node in workflow.items():
        assert isinstance(node, dict) and "class_type" in node and isinstance(node.get("inputs", {}), dict)
        inputs = node["inputs"]
        if node["class_type"] == "LoadImage":
            assert isinstance(inputs.get("image"), str) and inputs["image"].strip(), f"LoadImage {nid} empty"
        for key, val in inputs.items():
            if isinstance(val, list) and len(val) == 2 and isinstance(val[0], str) and isinstance(val[1], int):
                assert val[0] in workflow, f"Node {nid}.{key} references missing node '{val[0]}'"


def create_synthetic_clip(
    dest: Path, *, width: int = 320, height: int = 180, fps: int = 16,
    duration_sec: float = 0.5, color: str = "blue", drawbox: bool = False,
) -> Path:
    ffmpeg, _ = resolve_ffmpeg_binaries()
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [ffmpeg, "-y", "-f", "lavfi", "-i", f"color=c={color}:s={width}x{height}:r={fps}:d={duration_sec}"]
    if drawbox:
        cmd.extend(["-vf", "drawbox=x=10:y=10:w=40:h=40:color=yellow@0.9:t=fill"])
    cmd.extend(["-c:v", "libx264", "-pix_fmt", "yuv420p", str(dest)])
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, f"FFmpeg failed creating clip: {res.stderr}"
    return dest
