from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.postprocess import probe_video, resolve_ffmpeg_binaries, run_postprocess
from conftest import create_synthetic_clip


@pytest.mark.asyncio
async def test_run_postprocess_two_synthetic_clips_real_tools(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    clip1 = create_synthetic_clip(test_settings.clips_dir / "clip_1.mp4", width=320, height=180, fps=16, duration_sec=0.5, color="navy", drawbox=True)
    clip2 = create_synthetic_clip(test_settings.clips_dir / "clip_2.mp4", width=320, height=180, fps=16, duration_sec=0.5, color="darkred", drawbox=True)
    progress: list[float] = []

    async def record(pct: float) -> None: progress.append(pct)

    out = await run_postprocess([clip1, clip2], test_settings, export_id="exp-two-clips", resolution="1920x1080", fps=24, progress_callback=record)
    assert out == test_settings.exports_dir / "exp-two-clips.mp4" and out.is_file() and out.stat().st_size > 10_000
    _, ffprobe = resolve_ffmpeg_binaries()
    info = probe_video(ffprobe, out)
    assert info.codec_name == "h264" and info.width == 1920 and info.height == 1080
    assert round(info.fps, 2) == 24.0 and 18 <= info.frames <= 30
    assert len(progress) >= 8 and progress == sorted(progress) and 0.0 < progress[0] < progress[-1] <= 1.0
    assert test_settings.temp_dir.is_dir() and list(test_settings.temp_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_run_postprocess_single_clip_30fps(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    clip = create_synthetic_clip(test_settings.clips_dir / "clip_single.mp4", width=160, height=90, fps=16, duration_sec=0.75, color="darkgreen", drawbox=True)
    out = await run_postprocess([clip], test_settings, export_id="exp-single-30", resolution="1920x1080", fps=30)
    assert out.is_file()
    _, ffprobe = resolve_ffmpeg_binaries()
    info = probe_video(ffprobe, out)
    assert info.codec_name == "h264" and info.width == 1920 and info.height == 1080
    assert round(info.fps, 2) == 30.0 and info.frames >= 18
    assert list(test_settings.temp_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_run_postprocess_validation_and_missing_binaries(test_settings: Settings, tmp_path: Path) -> None:
    test_settings.ensure_data_dirs()
    valid = create_synthetic_clip(test_settings.clips_dir / "valid.mp4", width=160, height=90, fps=16, duration_sec=0.5, drawbox=True)
    cases = [
        ("At least one input clip", [], {}),
        ("Input clip not found", [tmp_path / "does_not_exist.mp4"], {}),
        ("Invalid resolution", [valid], {"resolution": "1920"}),
        ("even integers", [valid], {"resolution": "1921x1080"}),
        ("Invalid fps", [valid], {"fps": 60}),
        ("Missing rife binary", [valid], {"rife_exe": tmp_path / "missing_rife.exe"}),
        ("Missing realesrgan binary", [valid], {"esrgan_exe": tmp_path / "missing_esrgan.exe"}),
    ]
    for msg, clips, kw in cases:
        with pytest.raises(RuntimeError, match=msg):
            await run_postprocess(clips, test_settings, **kw)
    assert list(test_settings.temp_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_run_postprocess_cleans_up_temp_and_partial_output_on_failure(test_settings: Settings) -> None:
    test_settings.ensure_data_dirs()
    corrupt = test_settings.clips_dir / "corrupt.mp4"
    corrupt.write_bytes(b"not a valid mp4 stream")
    with pytest.raises(RuntimeError):
        await run_postprocess([corrupt], test_settings, export_id="exp-failure-cleanup")
    assert not (test_settings.exports_dir / "exp-failure-cleanup.mp4").exists()
    assert list(test_settings.temp_dir.iterdir()) == []
