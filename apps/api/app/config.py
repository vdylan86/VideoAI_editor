from __future__ import annotations

import shutil
import sys
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    DATA_ROOT: Path = Path(r"C:\Higgs_clone_data")
    COMFYUI_URL: str = "http://127.0.0.1:8188"
    API_PORT: int = 8000
    CORS_ORIGINS: list[str] = Field(
        default_factory=lambda: ["http://localhost:3000", "http://127.0.0.1:3000"]
    )

    @property
    def db_dir(self) -> Path:
        return self.DATA_ROOT / "db"

    @property
    def db_path(self) -> Path:
        return self.db_dir / "higgs_clone.db"

    @property
    def media_dir(self) -> Path:
        return self.DATA_ROOT / "media"

    @property
    def characters_dir(self) -> Path:
        return self.media_dir / "characters"

    @property
    def locations_dir(self) -> Path:
        return self.media_dir / "locations"

    @property
    def keyframes_dir(self) -> Path:
        return self.media_dir / "keyframes"

    @property
    def clips_dir(self) -> Path:
        return self.media_dir / "clips"

    @property
    def exports_dir(self) -> Path:
        return self.media_dir / "exports"

    @property
    def temp_dir(self) -> Path:
        return self.DATA_ROOT / "temp"

    @property
    def models_dir(self) -> Path:
        return self.DATA_ROOT / "models"

    def ensure_data_dirs(self) -> None:
        """Create required DATA_ROOT subdirectories if they do not exist."""
        for directory in (
            self.db_dir,
            self.characters_dir,
            self.locations_dir,
            self.keyframes_dir,
            self.clips_dir,
            self.exports_dir,
            self.temp_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)


def get_settings() -> Settings:
    """Return a Settings instance."""
    return Settings()


def resolve_binary(name: str) -> str | None:
    """Resolve a CLI binary from PATH or the active Conda env's Library/bin."""
    found = shutil.which(name)
    if found:
        return found
    for candidate_name in (f"{name}.exe", name):
        conda_bin = Path(sys.executable).parent / "Library" / "bin" / candidate_name
        if conda_bin.is_file():
            return str(conda_bin)
    return None
