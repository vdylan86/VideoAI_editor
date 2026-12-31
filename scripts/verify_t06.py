"""T0.6 verification test: RIFE (ncnn-vulkan) + Real-ESRGAN (ncnn-vulkan) + FFmpeg -> 1080p 24fps H.264 MP4."""

import shutil, subprocess, sys, time
from pathlib import Path
from _common import DEFAULT_DATA_ROOT, probe_mp4, resolve_binary

TOOLS_DIR, TEMP_DIR = DEFAULT_DATA_ROOT / "tools", DEFAULT_DATA_ROOT / "temp"
RIFE_EXE = TOOLS_DIR / "rife-ncnn-vulkan" / "rife-ncnn-vulkan.exe"
ESRGAN_EXE = TOOLS_DIR / "realesrgan-ncnn-vulkan" / "realesrgan-ncnn-vulkan.exe"

def run_cmd(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"[CMD] {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}")

def main() -> None:
    for label, exe in (("rife-ncnn-vulkan", RIFE_EXE), ("realesrgan-ncnn-vulkan", ESRGAN_EXE)):
        if not exe.is_file(): raise FileNotFoundError(f"Missing {label} binary: {exe}")
    ffmpeg = resolve_binary("ffmpeg")
    input_clip = next((p for p in (TEMP_DIR / "t05_832x480.mp4", TEMP_DIR / "t05_640x360.mp4") if p.is_file()), None)
    assert input_clip is not None, f"Run T0.5 first; no Stage 2 test clip found in {TEMP_DIR}"

    work_dir = TEMP_DIR / "t06_work"
    if work_dir.exists(): shutil.rmtree(work_dir)
    frames_in, frames_rife, frames_up = work_dir / "01_frames_in", work_dir / "02_frames_rife", work_dir / "03_frames_up"
    for d in (frames_in, frames_rife, frames_up): d.mkdir(parents=True, exist_ok=True)
    out_mp4, t0 = TEMP_DIR / "t06_1080p_24fps.mp4", time.perf_counter()
    try:
        run_cmd([ffmpeg, "-y", "-i", str(input_clip), str(frames_in / "%06d.png")])
        assert (in_count := len(list(frames_in.glob("*.png")))) >= 40, f"Expected >= 40 input frames, got {in_count}"
        print(f"[OK] Extracted {in_count} input frames")

        rife_model = RIFE_EXE.parent / "rife-v4.6"
        if not rife_model.is_dir():
            rife_model = next((p for p in RIFE_EXE.parent.iterdir() if p.is_dir() and p.name.startswith("rife")), None)
            assert rife_model is not None, f"No RIFE model folder found in {RIFE_EXE.parent}"
        run_cmd([str(RIFE_EXE), "-i", str(frames_in), "-o", str(frames_rife), "-m", rife_model.name], cwd=RIFE_EXE.parent)
        assert (rife_count := len(list(frames_rife.glob("*.png")))) > in_count, f"Expected RIFE to increase frame count ({in_count} -> {rife_count})"
        print(f"[OK] RIFE interpolated {in_count} -> {rife_count} frames ({rife_model.name})")

        run_cmd([str(ESRGAN_EXE), "-i", str(frames_rife), "-o", str(frames_up), "-n", "realesr-animevideov3", "-s", "3", "-f", "png"], cwd=ESRGAN_EXE.parent)
        assert (up_count := len(list(frames_up.glob("*.png")))) == rife_count, f"Upscaled frame count mismatch: {up_count} != {rife_count}"
        print(f"[OK] Real-ESRGAN upscaled {up_count} frames")

        run_cmd([
            ffmpeg, "-y", "-framerate", "32", "-i", str(frames_up / "%08d.png"),
            "-vf", "fps=24,scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,eq=contrast=1.02:saturation=1.03",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", "-movflags", "+faststart", str(out_mp4),
        ])
    finally:
        if work_dir.exists(): shutil.rmtree(work_dir)

    assert not work_dir.exists() and out_mp4.is_file() and out_mp4.stat().st_size > 100_000, f"Invalid output MP4: {out_mp4}"
    st = probe_mp4(out_mp4)
    assert st["codec"] == "h264" and (st["width"], st["height"]) == (1920, 1080) and st["fps"] in (24.0, 30.0) and st["frames"] >= 60, f"Unexpected probe: {st}"
    print(f"[OK] Output {out_mp4}: {st['codec']} {st['width']}x{st['height']} @ {st['fps']} fps, {st['frames']} frames, {out_mp4.stat().st_size / (1024**2):.2f} MB in {time.perf_counter() - t0:.2f}s")
    print("=== T0.6 Pipeline Check PASSED ===")

if __name__ == "__main__":
    main()
    sys.exit(0)
