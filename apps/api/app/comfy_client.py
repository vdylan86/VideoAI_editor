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


class ComfyClientError(RuntimeError):
    """Base error for ComfyUI HTTP/WebSocket communication failures."""


class ComfyExecutionError(ComfyClientError):
    """Raised when ComfyUI reports an execution_error over WebSocket."""


class ComfyInterruptedError(ComfyClientError):
    """Raised when ComfyUI reports execution_interrupted over WebSocket."""


def _default_ws_connect(url: str) -> AbstractAsyncContextManager[Any]:
    return websockets.connect(url, ping_interval=30, ping_timeout=180)


class ComfyClient:
    """Async HTTP + WebSocket client for headless ComfyUI."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8188",
        *,
        http_client: httpx.AsyncClient | None = None,
        http_transport: httpx.AsyncBaseTransport | None = None,
        ws_connect: WsConnectFn | None = None,
        timeout: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http_client = http_client
        self._http_transport = http_transport
        self._ws_connect = ws_connect
        self.timeout = timeout

    def _ws_url(self, client_id: str) -> str:
        """Build the ComfyUI WebSocket URL using camelCase clientId."""
        if self.base_url.startswith("https://"):
            ws_base = "wss://" + self.base_url.removeprefix("https://")
        elif self.base_url.startswith("http://"):
            ws_base = "ws://" + self.base_url.removeprefix("http://")
        else:
            ws_base = self.base_url
        return f"{ws_base}/ws?clientId={client_id}"

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        """Execute an HTTP request via injected client/transport or a short-lived AsyncClient."""
        try:
            if self._http_client is not None:
                response = await self._http_client.request(method, path, **kwargs)
            else:
                async with httpx.AsyncClient(
                    base_url=self.base_url,
                    transport=self._http_transport,
                    timeout=self.timeout,
                ) as client:
                    response = await client.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            raise ComfyClientError(f"ComfyUI {method} {path} request error: {exc}") from exc

        if response.status_code >= 400:
            raise ComfyClientError(
                f"ComfyUI {method} {path} failed ({response.status_code}): {response.text}"
            )
        return response

    async def submit_prompt(self, workflow: dict[str, Any], client_id: str) -> str:
        """Submit a ComfyUI API workflow to POST /prompt using snake_case client_id."""
        response = await self._request(
            "POST",
            "/prompt",
            json={"prompt": workflow, "client_id": client_id},
        )
        payload = response.json()
        prompt_id = payload.get("prompt_id")
        if not isinstance(prompt_id, str) or not prompt_id:
            raise ComfyClientError(f"ComfyUI /prompt response missing prompt_id: {payload}")
        return prompt_id

    async def get_history(self, prompt_id: str) -> dict[str, Any]:
        """Fetch execution history for prompt_id from GET /history/{prompt_id}."""
        response = await self._request("GET", f"/history/{prompt_id}")
        return response.json()

    async def interrupt(self) -> None:
        """Request ComfyUI to interrupt the currently executing prompt."""
        await self._request("POST", "/interrupt")

    async def get_system_stats(self) -> dict[str, Any]:
        """Fetch ComfyUI system stats from GET /system_stats."""
        response = await self._request("GET", "/system_stats")
        return response.json()

    async def get_view(
        self,
        filename: str,
        subfolder: str = "",
        folder_type: str = "output",
    ) -> bytes:
        """Download an output/input asset from GET /view."""
        response = await self._request(
            "GET",
            "/view",
            params={"filename": filename, "subfolder": subfolder, "type": folder_type},
        )
        return response.content

    async def upload_image(
        self,
        image_bytes: bytes,
        filename: str,
        *,
        subfolder: str = "",
        folder_type: str = "input",
        overwrite: bool = True,
        content_type: str | None = None,
    ) -> str:
        """Upload an image via POST /upload/image and return its ComfyUI LoadImage name."""
        mime_type = content_type or mimetypes.guess_type(filename)[0] or "image/png"
        form_data = {
            "type": folder_type,
            "overwrite": "true" if overwrite else "false",
        }
        if subfolder:
            form_data["subfolder"] = subfolder

        response = await self._request(
            "POST",
            "/upload/image",
            files={"image": (filename, image_bytes, mime_type)},
            data=form_data,
        )
        payload = response.json()
        name = payload.get("name")
        if not isinstance(name, str) or not name:
            raise ComfyClientError(
                f"ComfyUI /upload/image response missing image name: {payload}"
            )
        resp_subfolder = str(payload.get("subfolder") or "").strip("/")
        return f"{resp_subfolder}/{name}" if resp_subfolder else name

    async def _consume_ws_until_done(
        self,
        ws: Any,
        prompt_id: str,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Consume WebSocket messages until prompt_id finishes, fails, or is interrupted."""
        async for raw_msg in ws:
            if isinstance(raw_msg, (bytes, bytearray)):
                continue
            if isinstance(raw_msg, str):
                payload = json.loads(raw_msg)
            elif isinstance(raw_msg, dict):
                payload = raw_msg
            else:
                continue

            msg_type = payload.get("type")
            data = payload.get("data") or {}
            msg_prompt_id = data.get("prompt_id")
            if msg_prompt_id is not None and msg_prompt_id != prompt_id:
                continue

            if msg_type == "progress":
                value = data.get("value", 0)
                max_val = data.get("max", 0)
                if max_val and on_progress is not None:
                    pct = min(max(float(value) / float(max_val), 0.0), 1.0)
                    result = on_progress(pct, data)
                    if inspect.isawaitable(result):
                        await result
            elif msg_type == "execution_success" or (
                msg_type == "executing"
                and data.get("node") is None
                and msg_prompt_id == prompt_id
            ):
                return data
            elif msg_type == "execution_error":
                detail = data.get("exception_message") or json.dumps(data)
                raise ComfyExecutionError(
                    f"ComfyUI execution_error for {prompt_id}: {detail}"
                )
            elif msg_type == "execution_interrupted":
                raise ComfyInterruptedError(
                    f"ComfyUI execution_interrupted for {prompt_id}"
                )

        raise ComfyClientError(
            f"ComfyUI WebSocket closed before prompt {prompt_id} completed"
        )

    async def listen_progress(
        self,
        client_id: str,
        prompt_id: str,
        on_progress: ProgressCallback | None = None,
    ) -> dict[str, Any]:
        """Connect to /ws?clientId={client_id} and track execution until completion."""
        connector = self._ws_connect or _default_ws_connect
        async with connector(self._ws_url(client_id)) as ws:
            return await self._consume_ws_until_done(ws, prompt_id, on_progress=on_progress)

    async def run_prompt(
        self,
        workflow: dict[str, Any],
        *,
        client_id: str | None = None,
        on_progress: ProgressCallback | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """Open WebSocket, submit workflow, and wait for completion without WS race conditions."""
        cid = client_id or str(uuid.uuid4())
        connector = self._ws_connect or _default_ws_connect
        async with connector(self._ws_url(cid)) as ws:
            prompt_id = await self.submit_prompt(workflow, cid)
            result = await self._consume_ws_until_done(ws, prompt_id, on_progress=on_progress)
        return prompt_id, result
