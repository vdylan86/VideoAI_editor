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
from typing import Literal

from app.config import Settings, resolve_binary

DEFAULT_RIFE_EXE = Path(r"C:\Higgs_clone_data\tools\rife-ncnn-vulkan\rife-ncnn-vulkan.exe")
DEFAULT_ESRGAN_EXE = Path(r"C:\Higgs_clone_data\tools\realesrgan-ncnn-vulkan\realesrgan-ncnn-vulkan.exe")
ALLOWED_FPS = frozenset({24, 30})
_RESOLUTION_RE = re.compile(r"^(\d+)x(\d+)$")
_TOOL_SPECS = {
    "rife": ("RIFE_BIN", "rife-ncnn-vulkan", DEFAULT_RIFE_EXE),
    "realesrgan": ("REALESRGAN_BIN", "realesrgan-ncnn-vulkan", DEFAULT_ESRGAN_EXE),
}


class PostprocessCancelledError(RuntimeError): pass


@dataclass(frozen=True)
class VideoProbeInfo:
    width: int; height: int; fps: float; frames: int; codec_name: str; duration: float | None = None


def parse_resolution(resolution: str) -> tuple[int, int]:
    if not (m := _RESOLUTION_RE.match(resolution.strip())):
        raise RuntimeError(f"Invalid resolution '{resolution}': expected WIDTHxHEIGHT (e.g. '1920x1080').")
    w, h = int(m.group(1)), int(m.group(2))
    if w < 2 or h < 2 or w % 2 != 0 or h % 2 != 0:
        raise RuntimeError(f"Invalid resolution '{resolution}': width and height must be even integers >= 2.")
    return w, h


def validate_fps(fps: int) -> int:
    if fps not in ALLOWED_FPS:
        raise RuntimeError(f"Invalid fps '{fps}': expected 24 or 30.")
    return fps


def resolve_tool_binary(tool: Literal["rife", "realesrgan"], settings: Settings, explicit_path: str | Path | None = None) -> Path:
    if explicit_path is not None:
        if (c := Path(explicit_path)).is_file(): return c
        raise RuntimeError(f"Missing {tool} binary at '{explicit_path}'.")
    env_var, name, default_exe = _TOOL_SPECS[tool]
    candidates = [Path(v)] if (v := os.environ.get(env_var)) else []
    tools_dir = settings.DATA_ROOT / "tools" / name
    candidates.extend([tools_dir / f"{name}.exe", tools_dir / name])
    if on_path := (shutil.which(name) or shutil.which(f"{name}.exe")):
        candidates.append(Path(on_path))
    candidates.append(default_exe)
    for c in candidates:
        if c.is_file(): return c
    raise RuntimeError(f"Missing {tool} binary ({name}). Searched: {', '.join(str(p) for p in candidates)}")


def resolve_ffmpeg_binaries(ffmpeg_bin: str | Path | None = None, ffprobe_bin: str | Path | None = None) -> tuple[str, str]:
    resolved = []
    for name, explicit in (("ffmpeg", ffmpeg_bin), ("ffprobe", ffprobe_bin)):
        if explicit is not None:
            found = str(explicit) if Path(explicit).is_file() else shutil.which(str(explicit))
            if not found: raise RuntimeError(f"Missing {name} binary at '{explicit}'.")
        elif not (found := resolve_binary(name)):
            raise RuntimeError(f"Missing {name} binary on PATH or Conda Library/bin.")
        resolved.append(found)
    return resolved[0], resolved[1]


def _detect_rife_model(rife_exe: Path) -> str:
    if (rife_exe.parent / "rife-v4.6").is_dir(): return "rife-v4.6"
    cands = sorted(p.name for p in rife_exe.parent.iterdir() if p.is_dir() and p.name.startswith("rife"))
    if not cands: raise RuntimeError(f"No RIFE model subdirectory found under '{rife_exe.parent}'.")
    return cands[-1]


def _run_subprocess(cmd: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed (exit {res.returncode}): {' '.join(cmd)}\nSTDOUT:\n{(res.stdout or '').strip()[-1000:]}\nSTDERR:\n{(res.stderr or '').strip()[-2000:]}")
    return res


def _parse_rate(raw: str | None) -> float:
    if not raw: return 0.0
    if "/" in raw:
        n, d = raw.split("/", 1)
        return float(n) / float(d) if float(d) > 0 else 0.0
    return float(raw)


def probe_video(ffprobe: str, video_path: Path) -> VideoProbeInfo:
    if not video_path.is_file():
        raise RuntimeError(f"Video file not found for probing: {video_path}")
    res = _run_subprocess([
        ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames",
        "-show_entries", "stream=codec_name,width,height,r_frame_rate,avg_frame_rate,nb_read_frames,nb_frames,duration",
        "-of", "json", str(video_path),
    ])
    streams = json.loads(res.stdout or "{}").get("streams") or []
    if not streams: raise RuntimeError(f"No video stream found in '{video_path}'.")
    s = streams[0]
    return VideoProbeInfo(
        width=int(s["width"]), height=int(s["height"]),
        fps=_parse_rate(s.get("r_frame_rate")) or _parse_rate(s.get("avg_frame_rate")),
        frames=int(s.get("nb_read_frames") or s.get("nb_frames") or 0),
        codec_name=str(s.get("codec_name") or ""),
        duration=float(s["duration"]) if s.get("duration") is not None else None,
    )


def _detect_png_seq(frames_dir: Path) -> tuple[str, int]:
    pngs = sorted(frames_dir.glob("*.png"))
    if not pngs: raise RuntimeError(f"No PNG frames produced in '{frames_dir}'.")
    if not (stem := pngs[0].stem).isdigit(): raise RuntimeError(f"Unexpected frame filename '{pngs[0].name}' in '{frames_dir}'.")
    return f"%0{len(stem)}d.png", int(stem)


async def run_postprocess(
    clip_paths: Sequence[Path | str], settings: Settings, *, export_id: str | None = None,
    resolution: str = "1920x1080", fps: int = 24,
    progress_callback: Callable[[float], Awaitable[None] | None] | None = None,
    cancel_check: Callable[[], bool] | None = None, rife_exe: str | Path | None = None,
    esrgan_exe: str | Path | None = None, ffmpeg_bin: str | Path | None = None, ffprobe_bin: str | Path | None = None,
) -> Path:
    if not clip_paths: raise RuntimeError("At least one input clip path is required for export.")
    clips = []
    for raw in clip_paths:
        if not (p := Path(raw)).is_file(): raise RuntimeError(f"Input clip not found: '{p}'.")
        clips.append(p)

    target_w, target_h = parse_resolution(resolution)
    target_fps = validate_fps(int(fps))
    rife = resolve_tool_binary("rife", settings, explicit_path=rife_exe)
    esrgan = resolve_tool_binary("realesrgan", settings, explicit_path=esrgan_exe)
    ffmpeg, ffprobe = resolve_ffmpeg_binaries(ffmpeg_bin=ffmpeg_bin, ffprobe_bin=ffprobe_bin)
    rife_model, resolved_id = _detect_rife_model(rife), export_id or str(uuid.uuid4())

    settings.temp_dir.mkdir(parents=True, exist_ok=True)
    settings.exports_dir.mkdir(parents=True, exist_ok=True)
    work_dir = settings.temp_dir / f"export_{resolved_id}"
    if work_dir.exists(): shutil.rmtree(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    output_path, norm_clips = settings.exports_dir / f"{resolved_id}.mp4", []

    async def emit(val: float) -> None:
        if progress_callback is not None and (res := progress_callback(min(max(float(val), 0.0), 1.0))) is not None:
            await res

    def check_cancel() -> None:
        if cancel_check is not None and cancel_check():
            raise PostprocessCancelledError("Post-processing cancelled.")

    try:
        total = len(clips)
        await emit(0.02)
        for idx, clip_path in enumerate(clips):
            check_cancel()
            clip_work = work_dir / f"clip_{idx:03d}"
            f_in, f_rife, f_up = clip_work / "01_frames_in", clip_work / "02_frames_rife", clip_work / "03_frames_up"
            norm_clip = work_dir / f"norm_{idx:03d}.mp4"
            for d in (f_in, f_rife, f_up): d.mkdir(parents=True, exist_ok=True)

            probe = await asyncio.to_thread(probe_video, ffprobe, clip_path)
            in_fps = probe.fps if probe.fps > 0 else 16.0
            scale = 3 if probe.width <= 640 else 2
            base, span = 0.05 + 0.85 * (idx / total), 0.85 / total

            await asyncio.to_thread(_run_subprocess, [ffmpeg, "-y", "-i", str(clip_path), str(f_in / "%06d.png")])
            _detect_png_seq(f_in); await emit(base + span * 0.25); check_cancel()

            await asyncio.to_thread(_run_subprocess, [str(rife), "-i", str(f_in), "-o", str(f_rife), "-m", rife_model], cwd=rife.parent)
            _detect_png_seq(f_rife); await emit(base + span * 0.50); check_cancel()

            await asyncio.to_thread(_run_subprocess, [str(esrgan), "-i", str(f_rife), "-o", str(f_up), "-n", "realesr-animevideov3", "-s", str(scale), "-f", "png"], cwd=esrgan.parent)
            up_pat, up_start = _detect_png_seq(f_up); await emit(base + span * 0.75); check_cancel()

            vf = f"fps={target_fps},scale={target_w}:{target_h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,eq=contrast=1.02:saturation=1.03"
            await asyncio.to_thread(_run_subprocess, [
                ffmpeg, "-y", "-framerate", f"{round(in_fps * 2.0, 4)}", "-start_number", str(up_start), "-i", str(f_up / up_pat),
                "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart", str(norm_clip),
            ])
            if not norm_clip.is_file() or norm_clip.stat().st_size == 0:
                raise RuntimeError(f"FFmpeg produced an empty intermediate clip at '{norm_clip}'.")
            norm_clips.append(norm_clip)
            shutil.rmtree(clip_work, ignore_errors=True)
            await emit(base + span)

        check_cancel()
        manifest = work_dir / "concat.txt"
        manifest.write_text("\n".join(f"file '{p.resolve().as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) * 2)}'" for p in norm_clips) + "\n", encoding="utf-8")
        await asyncio.to_thread(_run_subprocess, [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(manifest), "-c", "copy", "-movflags", "+faststart", str(output_path)])
        if not output_path.is_file() or output_path.stat().st_size == 0:
            raise RuntimeError(f"FFmpeg concatenation produced an invalid output at '{output_path}'.")
        await emit(0.98)
        return output_path
    except Exception:
        output_path.unlink(missing_ok=True)
        raise
    finally:
        if work_dir.exists(): shutil.rmtree(work_dir, ignore_errors=False)
