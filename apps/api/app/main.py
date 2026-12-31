from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.comfy_client import ComfyClient
from app.config import Settings, get_settings, resolve_binary
from app.db import connection_ctx, init_db
from app.models import HealthResponse
from app.queue import GpuJobQueue
from app.routers import characters, exports, jobs, locations, media, projects, shots
from app.stage1 import make_stage1_handler
from app.stage2 import make_stage2_handler
from app.stage3 import make_stage3_handler


def _check_sqlite(db_path: Path) -> bool:
    try:
        with connection_ctx(db_path) as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except Exception:
        return False


async def _check_comfyui(comfyui_url: str) -> bool:
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            return (await client.get(f"{comfyui_url.rstrip('/')}/system_stats")).status_code == 200
    except Exception:
        return False


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        app_settings.ensure_data_dirs()
        init_db(app_settings.db_path)
        app_instance.state.settings = app_settings
        if getattr(app_instance.state, "comfy_client", None) is None:
            app_instance.state.comfy_client = ComfyClient(base_url=app_settings.COMFYUI_URL, timeout=120.0)
        if created_queue := getattr(app_instance.state, "job_queue", None) is None:
            job_queue = GpuJobQueue(db_path=app_settings.db_path, comfy_client=app_instance.state.comfy_client)
            for stage, factory in (("stage1_keyframe", make_stage1_handler), ("stage2_animate", make_stage2_handler), ("stage3_export", make_stage3_handler)):
                job_queue.register_handler(stage, factory(app_settings))
            app_instance.state.job_queue = job_queue
            await job_queue.start()
        try:
            yield
        finally:
            if created_queue:
                await app_instance.state.job_queue.stop()

    app_instance = FastAPI(title="Higgs_clone API", version="0.1.0", lifespan=lifespan)
    app_instance.state.settings = app_settings
    app_instance.add_middleware(
        CORSMiddleware, allow_origins=app_settings.CORS_ORIGINS, allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
    )

    @app_instance.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        sqlite_ok, ffmpeg_ok = _check_sqlite(app_settings.db_path), resolve_binary("ffmpeg") is not None
        comfyui_ok = await _check_comfyui(app_settings.COMFYUI_URL)
        return HealthResponse(status="ok" if (sqlite_ok and comfyui_ok and ffmpeg_ok) else "degraded", sqlite=sqlite_ok, comfyui=comfyui_ok, ffmpeg=ffmpeg_ok)

    for router_mod in (projects, characters, locations, shots, exports, jobs, media):
        app_instance.include_router(router_mod.router)
    return app_instance


app = create_app()
