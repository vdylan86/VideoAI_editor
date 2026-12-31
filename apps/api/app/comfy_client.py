from __future__ import annotations

import inspect
import json
import mimetypes
import uuid
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager
from typing import Any

import httpx
import websockets

ProgressCallback = Callable[[float, dict[str, Any]], Awaitable[None] | None]
WsConnectFn = Callable[[str], AbstractAsyncContextManager[Any]]


class ComfyClientError(RuntimeError): pass
class ComfyExecutionError(ComfyClientError): pass
class ComfyInterruptedError(ComfyClientError): pass


def _default_ws_connect(url: str) -> AbstractAsyncContextManager[Any]:
    return websockets.connect(url, ping_interval=30, ping_timeout=180)


class ComfyClient:
    """Async HTTP + WebSocket client for headless ComfyUI."""

    def __init__(
        self, base_url: str = "http://127.0.0.1:8188", *, http_client: httpx.AsyncClient | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None, ws_connect: WsConnectFn | None = None, timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http_client, self._http_transport, self._ws_connect, self.timeout = http_client, http_transport, ws_connect, timeout

    def _ws_url(self, client_id: str) -> str:
        ws_base = self.base_url.replace("https://", "wss://", 1).replace("http://", "ws://", 1)
        return f"{ws_base}/ws?clientId={client_id}"

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            if self._http_client is not None:
                resp = await self._http_client.request(method, path, **kwargs)
            else:
                async with httpx.AsyncClient(base_url=self.base_url, transport=self._http_transport, timeout=self.timeout) as client:
                    resp = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ComfyClientError(f"ComfyUI {method} {path} request error: {exc}") from exc
        if resp.status_code >= 400:
            raise ComfyClientError(f"ComfyUI {method} {path} failed ({resp.status_code}): {resp.text}")
        return resp

    async def submit_prompt(self, workflow: dict[str, Any], client_id: str) -> str:
        payload = (await self._request("POST", "/prompt", json={"prompt": workflow, "client_id": client_id})).json()
        if not isinstance(pid := payload.get("prompt_id"), str) or not pid:
            raise ComfyClientError(f"ComfyUI /prompt response missing prompt_id: {payload}")
        return pid

    async def get_history(self, prompt_id: str) -> dict[str, Any]:
        return (await self._request("GET", f"/history/{prompt_id}")).json()

    async def interrupt(self) -> None:
        await self._request("POST", "/interrupt")

    async def get_system_stats(self) -> dict[str, Any]:
        return (await self._request("GET", "/system_stats")).json()

    async def get_view(self, filename: str, subfolder: str = "", folder_type: str = "output") -> bytes:
        return (await self._request("GET", "/view", params={"filename": filename, "subfolder": subfolder, "type": folder_type})).content

    async def upload_image(
        self, image_bytes: bytes, filename: str, *, subfolder: str = "", folder_type: str = "input",
        overwrite: bool = True, content_type: str | None = None,
    ) -> str:
        mime = content_type or mimetypes.guess_type(filename)[0] or "image/png"
        form = {"type": folder_type, "overwrite": "true" if overwrite else "false"}
        if subfolder:
            form["subfolder"] = subfolder
        payload = (await self._request("POST", "/upload/image", files={"image": (filename, image_bytes, mime)}, data=form)).json()
        if not isinstance(name := payload.get("name"), str) or not name:
            raise ComfyClientError(f"ComfyUI /upload/image response missing image name: {payload}")
        resp_sub = str(payload.get("subfolder") or "").strip("/")
        return f"{resp_sub}/{name}" if resp_sub else name

    async def _consume_ws_until_done(self, ws: Any, prompt_id: str, on_progress: ProgressCallback | None = None) -> dict[str, Any]:
        async for raw_msg in ws:
            if isinstance(raw_msg, (bytes, bytearray)):
                continue
            payload = json.loads(raw_msg) if isinstance(raw_msg, str) else (raw_msg if isinstance(raw_msg, dict) else None)
            if payload is None:
                continue
            msg_type, data = payload.get("type"), payload.get("data") or {}
            if (msg_pid := data.get("prompt_id")) is not None and msg_pid != prompt_id:
                continue
            if msg_type == "progress":
                if (max_val := data.get("max", 0)) and on_progress is not None:
                    res = on_progress(min(max(float(data.get("value", 0)) / float(max_val), 0.0), 1.0), data)
                    if inspect.isawaitable(res):
                        await res
            elif msg_type == "execution_success" or (msg_type == "executing" and data.get("node") is None and msg_pid == prompt_id):
                return data
            elif msg_type == "execution_error":
                raise ComfyExecutionError(f"ComfyUI execution_error for {prompt_id}: {data.get('exception_message') or json.dumps(data)}")
            elif msg_type == "execution_interrupted":
                raise ComfyInterruptedError(f"ComfyUI execution_interrupted for {prompt_id}")
        raise ComfyClientError(f"ComfyUI WebSocket closed before prompt {prompt_id} completed")

    async def listen_progress(self, client_id: str, prompt_id: str, on_progress: ProgressCallback | None = None) -> dict[str, Any]:
        async with (self._ws_connect or _default_ws_connect)(self._ws_url(client_id)) as ws:
            return await self._consume_ws_until_done(ws, prompt_id, on_progress=on_progress)

    async def run_prompt(self, workflow: dict[str, Any], *, client_id: str | None = None, on_progress: ProgressCallback | None = None) -> tuple[str, dict[str, Any]]:
        cid = client_id or str(uuid.uuid4())
        async with (self._ws_connect or _default_ws_connect)(self._ws_url(cid)) as ws:
            prompt_id = await self.submit_prompt(workflow, cid)
            result = await self._consume_ws_until_done(ws, prompt_id, on_progress=on_progress)
        return prompt_id, result
