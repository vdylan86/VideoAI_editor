from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.config import Settings
from app.postprocess import (
    probe_video,
    resolve_ffmpeg_binaries,
    run_postprocess,
)


def _create_synthetic_clip(
    dest: Path,
    *,
    width: int = 320,
    height: int = 180,
    fps: int = 16,
    duration_sec: float = 0.5,
    color: str = "blue",
) -> Path:
    """Create a tiny synthetic H.264 MP4 clip via FFmpeg."""
    ffmpeg, _ = resolve_ffmpeg_binaries()
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s={width}x{height}:r={fps}:d={duration_sec}",
        "-vf",
        "drawbox=x=10:y=10:w=40:h=40:color=yellow@0.9:t=fill",
        "-c:v",
        "libx264",
        "-pix_fmt",
        "yuv420p",
        str(dest),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    assert res.returncode == 0, f"FFmpeg failed creating synthetic clip: {res.stderr}"
    return dest


@pytest.mark.asyncio
async def test_run_postprocess_two_synthetic_clips_real_tools(
    test_settings: Settings,
) -> None:
    test_settings.ensure_data_dirs()
    clip1 = _create_synthetic_clip(
        test_settings.clips_dir / "clip_1.mp4",
        width=320,
        height=180,
        fps=16,
        duration_sec=0.5,
        color="navy",
    )
    clip2 = _create_synthetic_clip(
        test_settings.clips_dir / "clip_2.mp4",
        width=320,
        height=180,
        fps=16,
        duration_sec=0.5,
        color="darkred",
    )

    progress_updates: list[float] = []

    async def record_progress(pct: float) -> None:
        progress_updates.append(pct)

    output_path = await run_postprocess(
        [clip1, clip2],
        test_settings,
        export_id="exp-two-clips",
        resolution="1920x1080",
        fps=24,
        progress_callback=record_progress,
    )

    assert output_path == test_settings.exports_dir / "exp-two-clips.mp4"
    assert output_path.is_file()
    assert output_path.stat().st_size > 10_000

    _, ffprobe = resolve_ffmpeg_binaries()
    info = probe_video(ffprobe, output_path)
    assert info.codec_name == "h264"
    assert info.width == 1920
    assert info.height == 1080
    assert round(info.fps, 2) == 24.0
    # 2 x 0.5s clips @ 24fps ~= 24 frames (RIFE outputs 2n-1 frames per clip, so ~20-26 frames)
    assert 18 <= info.frames <= 30

    assert len(progress_updates) >= 8
    assert progress_updates == sorted(progress_updates)
    assert 0.0 < progress_updates[0] < progress_updates[-1] <= 1.0

    # Isolated work dir must be cleaned up, leaving temp_dir empty
    assert test_settings.temp_dir.is_dir()
    assert list(test_settings.temp_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_run_postprocess_single_clip_30fps(
    test_settings: Settings,
) -> None:
    test_settings.ensure_data_dirs()
    clip = _create_synthetic_clip(
        test_settings.clips_dir / "clip_single.mp4",
        width=160,
        height=90,
        fps=16,
        duration_sec=0.75,
        color="darkgreen",
    )

    output_path = await run_postprocess(
        [clip],
        test_settings,
        export_id="exp-single-30",
        resolution="1920x1080",
        fps=30,
    )

    assert output_path.is_file()
    _, ffprobe = resolve_ffmpeg_binaries()
    info = probe_video(ffprobe, output_path)
    assert info.codec_name == "h264"
    assert info.width == 1920
    assert info.height == 1080
    assert round(info.fps, 2) == 30.0
    assert info.frames >= 18
    assert list(test_settings.temp_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_run_postprocess_validation_and_missing_binaries(
    test_settings: Settings,
    tmp_path: Path,
) -> None:
    test_settings.ensure_data_dirs()
    valid_clip = _create_synthetic_clip(
        test_settings.clips_dir / "valid.mp4",
        width=160,
        height=90,
        fps=16,
        duration_sec=0.5,
    )

    with pytest.raises(RuntimeError, match="At least one input clip"):
        await run_postprocess([], test_settings)

    with pytest.raises(RuntimeError, match="Input clip not found"):
        await run_postprocess([tmp_path / "does_not_exist.mp4"], test_settings)

    with pytest.raises(RuntimeError, match="Invalid resolution"):
        await run_postprocess([valid_clip], test_settings, resolution="1920")

    with pytest.raises(RuntimeError, match="even integers"):
        await run_postprocess([valid_clip], test_settings, resolution="1921x1080")

    with pytest.raises(RuntimeError, match="Invalid fps"):
        await run_postprocess([valid_clip], test_settings, fps=60)

    with pytest.raises(RuntimeError, match="Missing rife binary"):
        await run_postprocess(
            [valid_clip],
            test_settings,
            rife_exe=tmp_path / "missing_rife.exe",
        )

    with pytest.raises(RuntimeError, match="Missing realesrgan binary"):
        await run_postprocess(
            [valid_clip],
            test_settings,
            esrgan_exe=tmp_path / "missing_esrgan.exe",
        )

    assert list(test_settings.temp_dir.iterdir()) == []


@pytest.mark.asyncio
async def test_run_postprocess_cleans_up_temp_and_partial_output_on_failure(
    test_settings: Settings,
) -> None:
    test_settings.ensure_data_dirs()
    corrupt_clip = test_settings.clips_dir / "corrupt.mp4"
    corrupt_clip.write_bytes(b"not a valid mp4 stream")

    export_id = "exp-failure-cleanup"
    with pytest.raises(RuntimeError):
        await run_postprocess(
            [corrupt_clip],
            test_settings,
            export_id=export_id,
        )

    assert not (test_settings.exports_dir / f"{export_id}.mp4").exists()
    assert list(test_settings.temp_dir.iterdir()) == []
