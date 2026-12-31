from __future__ import annotations

import sys
from pathlib import Path

import pytest

from app.config import Settings

SCRIPTS_DIR = Path(__file__).resolve().parents[3] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import audit_storage  # noqa: E402


def _make_clean_data_root(settings: Settings, fake_hf_home: Path) -> None:
    settings.ensure_data_dirs()
    (settings.models_dir / "checkpoints").mkdir(parents=True, exist_ok=True)
    (settings.models_dir / "checkpoints" / "sdxl.safetensors").write_bytes(b"x" * 1024)
    (settings.comfy_models_dir if hasattr(settings, "comfy_models_dir") else settings.DATA_ROOT / "comfyui" / "models").mkdir(parents=True, exist_ok=True)
    (settings.clips_dir / "shot1.mp4").write_bytes(b"mp4-clip")
    (settings.exports_dir / "export1.mp4").write_bytes(b"mp4-export")
    fake_hf_home.mkdir(parents=True, exist_ok=True)


def test_audit_passes_on_clean_data_root(test_settings: Settings, tmp_path: Path) -> None:
    fake_hf = tmp_path / "hf_cache"
    _make_clean_data_root(test_settings, fake_hf)

    report = audit_storage.audit_data_root(
        test_settings.DATA_ROOT,
        hf_cache_dir=fake_hf,
        max_total_gb=65.0,
    )

    assert report.passed is True
    assert report.temp_empty is True
    assert report.png_sequences_in_clips_or_exports == []
    assert report.duplicate_hf_weights == []
    assert report.duplicate_comfy_weights == []
    assert report.violations == []


def test_audit_fails_on_non_empty_temp_or_png_sequences_or_dup_hf(
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    fake_hf = tmp_path / "hf_cache"
    _make_clean_data_root(test_settings, fake_hf)

    (test_settings.temp_dir / "leftover.png").write_bytes(b"temp")
    (test_settings.clips_dir / "00001.png").write_bytes(b"frame")
    (test_settings.exports_dir / "frame_001.png").write_bytes(b"frame")
    dup_hf = fake_hf / "hub" / "model.safetensors"
    dup_hf.parent.mkdir(parents=True, exist_ok=True)
    dup_hf.write_bytes(b"0" * 128)
    dup_comfy = test_settings.DATA_ROOT / "comfyui" / "models" / "dup.gguf"
    dup_comfy.write_bytes(b"0" * 128)

    report = audit_storage.audit_data_root(
        test_settings.DATA_ROOT,
        hf_cache_dir=fake_hf,
        large_weight_threshold_bytes=64,
        max_total_gb=65.0,
    )

    assert report.passed is False
    assert report.temp_empty is False
    assert len(report.png_sequences_in_clips_or_exports) == 2
    assert len(report.duplicate_hf_weights) == 1
    assert len(report.duplicate_comfy_weights) == 1
    assert len(report.violations) >= 4
