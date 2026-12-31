from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.comfy_client import ComfyClient
from app.config import Settings, get_settings, resolve_binary
from app.db import get_connection, init_db
from app.models import HealthResponse
from app.queue import GpuJobQueue
from app.routers import characters, exports, jobs, locations, media, projects, shots
from app.stage1 import make_stage1_handler
from app.stage2 import make_stage2_handler
from app.stage3 import make_stage3_handler


def _check_sqlite(db_path: Path) -> bool:
    """Return True if SQLite accepts a connection and responds to SELECT 1."""
    try:
        conn = get_connection(db_path)
        try:
            conn.execute("SELECT 1").fetchone()
        finally:
            conn.close()
        return True
    except Exception:
        return False


async def _check_comfyui(comfyui_url: str) -> bool:
    """Return True if ComfyUI /system_stats responds with HTTP 200."""
    target = f"{comfyui_url.rstrip('/')}/system_stats"
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(target)
        return response.status_code == 200
    except Exception:
        return False


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the Higgs_clone FastAPI application."""
    app_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app_instance: FastAPI) -> AsyncIterator[None]:
        app_settings.ensure_data_dirs()
        init_db(app_settings.db_path)
        app_instance.state.settings = app_settings

        if getattr(app_instance.state, "comfy_client", None) is None:
            app_instance.state.comfy_client = ComfyClient(
                base_url=app_settings.COMFYUI_URL,
                timeout=120.0,
            )

        created_queue = False
        if getattr(app_instance.state, "job_queue", None) is None:
            job_queue = GpuJobQueue(
                db_path=app_settings.db_path,
                comfy_client=app_instance.state.comfy_client,
            )
            job_queue.register_handler(
                "stage1_keyframe",
                make_stage1_handler(app_settings),
            )
            job_queue.register_handler(
                "stage2_animate",
                make_stage2_handler(app_settings),
            )
            job_queue.register_handler(
                "stage3_export",
                make_stage3_handler(app_settings),
            )
            app_instance.state.job_queue = job_queue
            await job_queue.start()
            created_queue = True

        try:
            yield
        finally:
            if created_queue:
                await app_instance.state.job_queue.stop()

    app_instance = FastAPI(
        title="Higgs_clone API",
        version="0.1.0",
        lifespan=lifespan,
    )
    app_instance.state.settings = app_settings

    app_instance.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app_instance.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        sqlite_ok = _check_sqlite(app_settings.db_path)
        ffmpeg_ok = resolve_binary("ffmpeg") is not None
        comfyui_ok = await _check_comfyui(app_settings.COMFYUI_URL)
        overall = "ok" if (sqlite_ok and comfyui_ok and ffmpeg_ok) else "degraded"
        return HealthResponse(
            status=overall,
            sqlite=sqlite_ok,
            comfyui=comfyui_ok,
            ffmpeg=ffmpeg_ok,
        )

    app_instance.include_router(projects.router)
    app_instance.include_router(characters.router)
    app_instance.include_router(locations.router)
    app_instance.include_router(shots.router)
    app_instance.include_router(exports.router)
    app_instance.include_router(jobs.router)
    app_instance.include_router(media.router)

    return app_instance


app = create_app()
