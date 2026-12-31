from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from app.config import Settings, resolve_binary

DEFAULT_RIFE_EXE = Path(
    r"C:\Higgs_clone_data\tools\rife-ncnn-vulkan\rife-ncnn-vulkan.exe"
)
DEFAULT_ESRGAN_EXE = Path(
    r"C:\Higgs_clone_data\tools\realesrgan-ncnn-vulkan\realesrgan-ncnn-vulkan.exe"
)
ALLOWED_FPS = frozenset({24, 30})
_RESOLUTION_RE = re.compile(r"^(\d+)x(\d+)$")


class PostprocessCancelledError(RuntimeError):
    """Raised when an active Stage 3 post-processing run is cancelled."""


@dataclass(frozen=True)
class VideoProbeInfo:
    """Basic video stream metadata returned by ffprobe."""

    width: int
    height: int
    fps: float
    frames: int
    codec_name: str
    duration: float | None = None


def parse_resolution(resolution: str) -> tuple[int, int]:
    """Validate and parse a WIDTHxHEIGHT string into even positive integers."""
    match = _RESOLUTION_RE.match(resolution.strip())
    if not match:
        raise RuntimeError(
            f"Invalid resolution '{resolution}': expected WIDTHxHEIGHT (e.g. '1920x1080')."
        )
    width = int(match.group(1))
    height = int(match.group(2))
    if width < 2 or height < 2 or width % 2 != 0 or height % 2 != 0:
        raise RuntimeError(
            f"Invalid resolution '{resolution}': width and height must be even integers >= 2."
        )
    return width, height


def validate_fps(fps: int) -> int:
    """Validate target export FPS (24 or 30)."""
    if fps not in ALLOWED_FPS:
        raise RuntimeError(f"Invalid fps '{fps}': expected 24 or 30.")
    return fps


def resolve_tool_binary(
    tool: Literal["rife", "realesrgan"],
    settings: Settings,
    explicit_path: str | Path | None = None,
) -> Path:
    """Resolve RIFE or Real-ESRGAN executable path with DATA_ROOT/tools, PATH, and default fallback."""
    if explicit_path is not None:
        candidate = Path(explicit_path)
        if candidate.is_file():
            return candidate
        raise RuntimeError(f"Missing {tool} binary at '{explicit_path}'.")

    if tool == "rife":
        env_var = "RIFE_BIN"
        folder = "rife-ncnn-vulkan"
        exe_stem = "rife-ncnn-vulkan"
        default_exe = DEFAULT_RIFE_EXE
    else:
        env_var = "REALESRGAN_BIN"
        folder = "realesrgan-ncnn-vulkan"
        exe_stem = "realesrgan-ncnn-vulkan"
        default_exe = DEFAULT_ESRGAN_EXE

    candidates: list[Path] = []
    env_val = os.environ.get(env_var)
    if env_val:
        candidates.append(Path(env_val))

    tools_dir = settings.DATA_ROOT / "tools" / folder
    candidates.append(tools_dir / f"{exe_stem}.exe")
    candidates.append(tools_dir / exe_stem)

    on_path = shutil.which(exe_stem) or shutil.which(f"{exe_stem}.exe")
    if on_path:
        candidates.append(Path(on_path))

    candidates.append(default_exe)

    for candidate in candidates:
        if candidate.is_file():
            return candidate

    searched = ", ".join(str(p) for p in candidates)
    raise RuntimeError(
        f"Missing {tool} binary ({exe_stem}). Searched: {searched}"
    )


def resolve_ffmpeg_binaries(
    ffmpeg_bin: str | Path | None = None,
    ffprobe_bin: str | Path | None = None,
) -> tuple[str, str]:
    """Resolve ffmpeg and ffprobe executables or raise RuntimeError."""
    resolved_ffmpeg = _resolve_single_ffmpeg_binary("ffmpeg", ffmpeg_bin)
    resolved_ffprobe = _resolve_single_ffmpeg_binary("ffprobe", ffprobe_bin)
    return resolved_ffmpeg, resolved_ffprobe


def _resolve_single_ffmpeg_binary(
    name: str,
    explicit_path: str | Path | None,
) -> str:
    if explicit_path is not None:
        raw = str(explicit_path)
        candidate = Path(raw)
        if candidate.is_file():
            return str(candidate)
        found = shutil.which(raw)
        if found:
            return found
        raise RuntimeError(f"Missing {name} binary at '{explicit_path}'.")

    found = resolve_binary(name)
    if not found:
        raise RuntimeError(
            f"Missing {name} binary on PATH or Conda Library/bin."
        )
    return found


def _detect_rife_model(rife_exe: Path) -> str:
    """Return 'rife-v4.6' if present next to rife_exe, else first rife* model subdir."""
    preferred = rife_exe.parent / "rife-v4.6"
    if preferred.is_dir():
        return preferred.name
    candidates = sorted(
        p.name
        for p in rife_exe.parent.iterdir()
        if p.is_dir() and p.name.startswith("rife")
    )
    if not candidates:
        raise RuntimeError(
            f"No RIFE model subdirectory found under '{rife_exe.parent}'."
        )
    return candidates[-1]


def _run_subprocess(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    """Execute a subprocess and raise RuntimeError on non-zero exit."""
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        stderr_tail = (res.stderr or "").strip()[-2000:]
        stdout_tail = (res.stdout or "").strip()[-1000:]
        raise RuntimeError(
            f"Command failed (exit {res.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{stdout_tail}\nSTDERR:\n{stderr_tail}"
        )
    return res


def _parse_frame_rate(raw_rate: str | None) -> float:
    if not raw_rate:
        return 0.0
    if "/" in raw_rate:
        num_s, den_s = raw_rate.split("/", 1)
        num = float(num_s)
        den = float(den_s)
        return num / den if den > 0 else 0.0
    return float(raw_rate)


def probe_video(ffprobe: str, video_path: Path) -> VideoProbeInfo:
    """Inspect a video file's primary video stream via ffprobe."""
    if not video_path.is_file():
        raise RuntimeError(f"Video file not found for probing: {video_path}")

    res = _run_subprocess(
        [
            ffprobe,
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=codec_name,width,height,r_frame_rate,avg_frame_rate,nb_read_frames,nb_frames,duration",
            "-of",
            "json",
            str(video_path),
        ]
    )
    payload: dict[str, Any] = json.loads(res.stdout or "{}")
    streams = payload.get("streams") or []
    if not streams:
        raise RuntimeError(f"No video stream found in '{video_path}'.")

    stream = streams[0]
    width = int(stream["width"])
    height = int(stream["height"])
    fps = _parse_frame_rate(stream.get("r_frame_rate")) or _parse_frame_rate(
        stream.get("avg_frame_rate")
    )
    raw_frames = stream.get("nb_read_frames") or stream.get("nb_frames") or 0
    frames = int(raw_frames)
    codec_name = str(stream.get("codec_name") or "")
    raw_duration = stream.get("duration")
    duration = float(raw_duration) if raw_duration is not None else None
    return VideoProbeInfo(
        width=width,
        height=height,
        fps=fps,
        frames=frames,
        codec_name=codec_name,
        duration=duration,
    )


def _detect_png_sequence_pattern(frames_dir: Path) -> tuple[str, int, int]:
    """Detect printf pattern, starting index, and frame count in a PNG frame folder."""
    pngs = sorted(frames_dir.glob("*.png"))
    if not pngs:
        raise RuntimeError(f"No PNG frames produced in '{frames_dir}'.")
    first_stem = pngs[0].stem
    if not first_stem.isdigit():
        raise RuntimeError(
            f"Unexpected frame filename '{pngs[0].name}' in '{frames_dir}'."
        )
    pattern = f"%0{len(first_stem)}d.png"
    return pattern, int(first_stem), len(pngs)


def _format_concat_line(path: Path) -> str:
    """Escape a file path for FFmpeg's concat demuxer manifest."""
    posix_path = path.resolve().as_posix().replace("'", r"'\''")
    return f"file '{posix_path}'"


async def _emit_progress(
    callback: Callable[[float], Awaitable[None] | None] | None,
    value: float,
) -> None:
    if callback is None:
        return
    clamped = min(max(float(value), 0.0), 1.0)
    result = callback(clamped)
    if result is not None:
        await result


def _check_cancelled(cancel_check: Callable[[], bool] | None) -> None:
    if cancel_check is not None and cancel_check():
        raise PostprocessCancelledError("Post-processing cancelled.")


async def run_postprocess(
    clip_paths: Sequence[Path | str],
    settings: Settings,
    *,
    export_id: str | None = None,
    resolution: str = "1920x1080",
    fps: int = 24,
    progress_callback: Callable[[float], Awaitable[None] | None] | None = None,
    cancel_check: Callable[[], bool] | None = None,
    rife_exe: str | Path | None = None,
    esrgan_exe: str | Path | None = None,
    ffmpeg_bin: str | Path | None = None,
    ffprobe_bin: str | Path | None = None,
) -> Path:
    """Run RIFE + Real-ESRGAN + FFmpeg color normalization & concat stitcher.

    Returns the final exported MP4 path inside settings.exports_dir.
    Guarantees removal of the isolated temp work directory in all cases.
    """
    if not clip_paths:
        raise RuntimeError("At least one input clip path is required for export.")

    resolved_clips: list[Path] = []
    for raw_path in clip_paths:
        clip_path = Path(raw_path)
        if not clip_path.is_file():
            raise RuntimeError(f"Input clip not found: '{clip_path}'.")
        resolved_clips.append(clip_path)

    target_w, target_h = parse_resolution(resolution)
    target_fps = validate_fps(int(fps))

    resolved_rife = resolve_tool_binary("rife", settings, explicit_path=rife_exe)
    resolved_esrgan = resolve_tool_binary(
        "realesrgan", settings, explicit_path=esrgan_exe
    )
    resolved_ffmpeg, resolved_ffprobe = resolve_ffmpeg_binaries(
        ffmpeg_bin=ffmpeg_bin,
        ffprobe_bin=ffprobe_bin,
    )
    rife_model = _detect_rife_model(resolved_rife)

    resolved_export_id = export_id or str(uuid.uuid4())
    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    settings.exports_dir.mkdir(parents=True, exist_ok=True)

    work_dir = settings.temp_dir / f"export_{resolved_export_id}"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    output_path = settings.exports_dir / f"{resolved_export_id}.mp4"
    normalized_clips: list[Path] = []

    try:
        total_clips = len(resolved_clips)
        await _emit_progress(progress_callback, 0.02)

        for idx, clip_path in enumerate(resolved_clips):
            _check_cancelled(cancel_check)
            clip_work = work_dir / f"clip_{idx:03d}"
            frames_in = clip_work / "01_frames_in"
            frames_rife = clip_work / "02_frames_rife"
            frames_up = clip_work / "03_frames_up"
            norm_clip = work_dir / f"norm_{idx:03d}.mp4"

            for d in (frames_in, frames_rife, frames_up):
                d.mkdir(parents=True, exist_ok=True)

            probe = await asyncio.to_thread(probe_video, resolved_ffprobe, clip_path)
            input_fps = probe.fps if probe.fps > 0 else 16.0
            esrgan_scale = 3 if probe.width <= 640 else 2

            base_pct = 0.05 + 0.85 * (idx / total_clips)
            clip_span = 0.85 / total_clips

            # 1. Extract PNG frames
            await asyncio.to_thread(
                _run_subprocess,
                [
                    resolved_ffmpeg,
                    "-y",
                    "-i",
                    str(clip_path),
                    str(frames_in / "%06d.png"),
                ],
            )
            _detect_png_sequence_pattern(frames_in)
            await _emit_progress(progress_callback, base_pct + clip_span * 0.25)
            _check_cancelled(cancel_check)

            # 2. RIFE 2x frame interpolation
            await asyncio.to_thread(
                _run_subprocess,
                [
                    str(resolved_rife),
                    "-i",
                    str(frames_in),
                    "-o",
                    str(frames_rife),
                    "-m",
                    rife_model,
                ],
                cwd=resolved_rife.parent,
            )
            _detect_png_sequence_pattern(frames_rife)
            await _emit_progress(progress_callback, base_pct + clip_span * 0.50)
            _check_cancelled(cancel_check)

            # 3. Real-ESRGAN upscale
            await asyncio.to_thread(
                _run_subprocess,
                [
                    str(resolved_esrgan),
                    "-i",
                    str(frames_rife),
                    "-o",
                    str(frames_up),
                    "-n",
                    "realesr-animevideov3",
                    "-s",
                    str(esrgan_scale),
                    "-f",
                    "png",
                ],
                cwd=resolved_esrgan.parent,
            )
            up_pattern, up_start, _up_count = _detect_png_sequence_pattern(frames_up)
            await _emit_progress(progress_callback, base_pct + clip_span * 0.75)
            _check_cancelled(cancel_check)

            # 4. FFmpeg color normalization & scale/pad encode
            interpolated_fps = round(input_fps * 2.0, 4)
            vf_filter = (
                f"fps={target_fps},"
                f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease:flags=lanczos,"
                f"pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,"
                "eq=contrast=1.02:saturation=1.03"
            )
            await asyncio.to_thread(
                _run_subprocess,
                [
                    resolved_ffmpeg,
                    "-y",
                    "-framerate",
                    f"{interpolated_fps}",
                    "-start_number",
                    str(up_start),
                    "-i",
                    str(frames_up / up_pattern),
                    "-vf",
                    vf_filter,
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    "-crf",
                    "18",
                    "-movflags",
                    "+faststart",
                    str(norm_clip),
                ],
            )
            if not norm_clip.is_file() or norm_clip.stat().st_size == 0:
                raise RuntimeError(
                    f"FFmpeg produced an empty intermediate clip at '{norm_clip}'."
                )
            normalized_clips.append(norm_clip)

            # Eagerly drop per-clip frame sequences to bound temp disk usage
            shutil.rmtree(clip_work, ignore_errors=True)
            await _emit_progress(progress_callback, base_pct + clip_span)

        _check_cancelled(cancel_check)

        # 5. Concatenate normalized clips via FFmpeg concat demuxer
        concat_manifest = work_dir / "concat.txt"
        concat_lines = [_format_concat_line(clip) for clip in normalized_clips]
        concat_manifest.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

        await asyncio.to_thread(
            _run_subprocess,
            [
                resolved_ffmpeg,
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat_manifest),
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                str(output_path),
            ],
        )
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise RuntimeError(
                f"FFmpeg concatenation produced an invalid output at '{output_path}'."
            )

        await _emit_progress(progress_callback, 0.98)
        return output_path
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=False)
