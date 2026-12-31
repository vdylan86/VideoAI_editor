from __future__ import annotations

import shutil
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


class _MockAsyncClient:
    """Minimal async context manager stubbing httpx.AsyncClient."""

    def __init__(self, *, status_code: int = 200, exc: Exception | None = None) -> None:
        self._status_code = status_code
        self._exc = exc

    async def __aenter__(self) -> _MockAsyncClient:
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        return None

    async def get(self, url: str) -> httpx.Response:
        if self._exc is not None:
            raise self._exc
        return httpx.Response(
            status_code=self._status_code,
            json={"system": {"os": "nt"}},
            request=httpx.Request("GET", url),
        )


def test_settings_ensure_data_dirs(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()

    expected_dirs = [
        test_settings.db_dir,
        test_settings.media_dir / "characters",
        test_settings.media_dir / "locations",
        test_settings.media_dir / "keyframes",
        test_settings.media_dir / "clips",
        test_settings.media_dir / "exports",
        test_settings.temp_dir,
    ]
    for directory in expected_dirs:
        assert directory.is_dir(), f"Missing expected directory: {directory}"


def test_health_ok_when_all_dependencies_available(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/ffmpeg/ffmpeg.exe")
    monkeypatch.setattr(
        "app.main.httpx.AsyncClient",
        lambda *args, **kwargs: _MockAsyncClient(status_code=200),
    )

    app = create_app(test_settings)
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "sqlite": True,
        "comfyui": True,
        "ffmpeg": True,
    }
    assert test_settings.db_path.exists()


def test_health_degraded_when_comfyui_unreachable(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: "C:/ffmpeg/ffmpeg.exe")
    monkeypatch.setattr(
        "app.main.httpx.AsyncClient",
        lambda *args, **kwargs: _MockAsyncClient(
            exc=httpx.ConnectError("Connection refused")
        ),
    )

    app = create_app(test_settings)
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "sqlite": True,
        "comfyui": False,
        "ffmpeg": True,
    }


def test_health_degraded_when_ffmpeg_missing(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "no_conda" / "python.exe"))
    monkeypatch.setattr(
        "app.main.httpx.AsyncClient",
        lambda *args, **kwargs: _MockAsyncClient(status_code=200),
    )

    app = create_app(test_settings)
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "degraded",
        "sqlite": True,
        "comfyui": True,
        "ffmpeg": False,
    }


def test_health_finds_conda_ffmpeg_fallback(
    test_settings: Settings, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    conda_env = tmp_path / "conda_env"
    ffmpeg_path = conda_env / "Library" / "bin" / "ffmpeg.exe"
    ffmpeg_path.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg_path.write_bytes(b"stub-ffmpeg")

    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(sys, "executable", str(conda_env / "python.exe"))
    monkeypatch.setattr(
        "app.main.httpx.AsyncClient",
        lambda *args, **kwargs: _MockAsyncClient(status_code=200),
    )

    app = create_app(test_settings)
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "sqlite": True,
        "comfyui": True,
        "ffmpeg": True,
    }


def test_health_does_not_touch_default_data_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    isolated_root = tmp_path / "isolated_root"
    settings = Settings(DATA_ROOT=isolated_root)
    monkeypatch.setattr(shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr(
        "app.main.httpx.AsyncClient",
        lambda *args, **kwargs: _MockAsyncClient(status_code=503),
    )

    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "degraded"
    assert settings.db_path.exists()
    assert str(settings.db_path).startswith(str(isolated_root))


def test_create_app_wires_all_routers_and_queue_lifespan(
    test_settings: Settings,
) -> None:
    app = create_app(test_settings)
    with TestClient(app) as client:
        assert app.state.comfy_client is not None
        assert app.state.job_queue is not None
        assert "stage1_keyframe" in app.state.job_queue._handlers
        assert "stage2_animate" in app.state.job_queue._handlers
        assert "stage3_export" in app.state.job_queue._handlers
        assert client.get("/api/projects").status_code == 200
        assert client.get("/api/characters").status_code == 200
        assert client.get("/api/locations").status_code == 200
        assert client.get("/api/jobs").status_code == 200
        assert client.get("/media/nonexistent.png").status_code == 404
