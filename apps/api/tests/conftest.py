from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Provide isolated Settings backed by pytest tmp_path."""
    data_root = tmp_path / "higgs_data"
    return Settings(
        DATA_ROOT=data_root,
        COMFYUI_URL="http://127.0.0.1:8188",
        API_PORT=8000,
    )


@pytest.fixture
def temp_db_path(tmp_path: Path) -> Path:
    """Provide an isolated SQLite database path inside tmp_path."""
    return tmp_path / "db" / "test_higgs.db"
