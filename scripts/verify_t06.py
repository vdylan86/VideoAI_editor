"""T0.6 verification test: RIFE (ncnn-vulkan) + Real-ESRGAN (ncnn-vulkan) + FFmpeg -> 1080p 24fps H.264 MP4."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import time


DATA_ROOT = Path(r"C:\Higgs_clone_data")
TOOLS_DIR = DATA_ROOT / "tools"
TEMP_DIR = DATA_ROOT / "temp"

RIFE_EXE = TOOLS_DIR / "rife-ncnn-vulkan" / "rife-ncnn-vulkan.exe"
ESRGAN_EXE = TOOLS_DIR / "realesrgan-ncnn-vulkan" / "realesrgan-ncnn-vulkan.exe"


def resolve_binary(name: str) -> str:
    found = shutil.which(name)
    if found:
        return found
    conda_bin = Path(sys.executable).parent / "Library" / "bin" / f"{name}.exe"
    if conda_bin.is_file():
        return str(conda_bin)
    raise FileNotFoundError(f"{name} not found on PATH or in Conda Library\\bin")


def run_cmd(cmd: list[str], cwd: Path | None = None) -> None:
    print(f"[CMD] {' '.join(cmd)}")
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed ({res.returncode}): {' '.join(cmd)}\nSTDOUT:\n{res.stdout}\nSTDERR:\n{res.stderr}"
        )


def main() -> None:
    if not RIFE_EXE.is_file():
        raise FileNotFoundError(f"Missing rife-ncnn-vulkan binary: {RIFE_EXE}")
    if not ESRGAN_EXE.is_file():
        raise FileNotFoundError(f"Missing realesrgan-ncnn-vulkan binary: {ESRGAN_EXE}")

    ffmpeg = resolve_binary("ffmpeg")
    ffprobe = resolve_binary("ffprobe")

    input_clip = TEMP_DIR / "t05_832x480.mp4"
    if not input_clip.is_file():
        input_clip = TEMP_DIR / "t05_640x360.mp4"
    assert input_clip.is_file(), f"Run T0.5 first; no Stage 2 test clip found in {TEMP_DIR}"

    work_dir = TEMP_DIR / "t06_work"
    if work_dir.exists():
        shutil.rmtree(work_dir)
    frames_in = work_dir / "01_frames_in"
    frames_rife = work_dir / "02_frames_rife"
    frames_up = work_dir / "03_frames_up"
    for d in (frames_in, frames_rife, frames_up):
        d.mkdir(parents=True, exist_ok=True)

    out_mp4 = TEMP_DIR / "t06_1080p_24fps.mp4"
    t0 = time.perf_counter()

    try:
        # 1. Extract Stage 2 clip frames
        run_cmd([ffmpeg, "-y", "-i", str(input_clip), str(frames_in / "%06d.png")])
        in_count = len(list(frames_in.glob("*.png")))
        assert in_count >= 40, f"Expected >= 40 input frames, got {in_count}"
        print(f"[OK] Extracted {in_count} input frames")

        # 2. RIFE 2x interpolation (16 fps -> 32 fps before resampling to 24 fps)
        rife_model = RIFE_EXE.parent / "rife-v4.6"
        if not rife_model.is_dir():
            candidates = [p for p in RIFE_EXE.parent.iterdir() if p.is_dir() and p.name.startswith("rife")]
            assert candidates, f"No RIFE model folder found in {RIFE_EXE.parent}"
            rife_model = candidates[0]
        run_cmd([str(RIFE_EXE), "-i", str(frames_in), "-o", str(frames_rife), "-m", rife_model.name], cwd=RIFE_EXE.parent)
        rife_count = len(list(frames_rife.glob("*.png")))
        assert rife_count > in_count, f"Expected RIFE to increase frame count ({in_count} -> {rife_count})"
        print(f"[OK] RIFE interpolated {in_count} -> {rife_count} frames ({rife_model.name})")

        # 3. Real-ESRGAN 2x upscale (832x480 -> 1664x960, or 3x/4x scaled cleanly to 1920x1080 by ffmpeg)
        run_cmd(
            [
                str(ESRGAN_EXE),
                "-i", str(frames_rife),
                "-o", str(frames_up),
                "-n", "realesr-animevideov3",
                "-s", "3",
                "-f", "png",
            ],
            cwd=ESRGAN_EXE.parent,
        )
        up_count = len(list(frames_up.glob("*.png")))
        assert up_count == rife_count, f"Upscaled frame count mismatch: {up_count} != {rife_count}"
        print(f"[OK] Real-ESRGAN upscaled {up_count} frames")

        # 4. FFmpeg color normalization + exact 1920x1080 @ 24 fps H.264 encode
        # Input interpolated stream is 32 fps (2x 16 fps); resample smoothly to 24 fps and scale/pad to 1920x1080
        run_cmd([
            ffmpeg, "-y",
            "-framerate", "32",
            "-i", str(frames_up / "%08d.png"),
            "-vf", "fps=24,scale=1920:1080:force_original_aspect_ratio=decrease:flags=lanczos,pad=1920:1080:(ow-iw)/2:(oh-ih)/2,eq=contrast=1.02:saturation=1.03",
            "-c:v", "libx264",
            "-pix_fmt", "yuv420p",
            "-crf", "18",
            "-movflags", "+faststart",
            str(out_mp4),
        ])
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir)

    assert not work_dir.exists(), "Temporary frame directory was not cleaned up"
    assert out_mp4.is_file() and out_mp4.stat().st_size > 100_000, f"Invalid output MP4: {out_mp4}"

    # 5. Verify output via ffprobe
    probe_res = subprocess.run(
        [
            ffprobe, "-v", "error", "-select_streams", "v:0", "-count_frames",
            "-show_entries", "stream=codec_name,width,height,r_frame_rate,nb_read_frames",
            "-of", "json", str(out_mp4),
        ],
        capture_output=True, text=True, check=True,
    )
    probe = json.loads(probe_res.stdout)
    st = probe["streams"][0]
    width = int(st["width"])
    height = int(st["height"])
    num, den = st["r_frame_rate"].split("/")
    fps = round(float(num) / float(den), 2)
    frames = int(st["nb_read_frames"])
    codec = st["codec_name"]

    assert codec == "h264", f"Expected h264 codec, got {codec}"
    assert width == 1920 and height == 1080, f"Expected 1920x1080, got {width}x{height}"
    assert fps in (24.0, 30.0), f"Expected 24 or 30 fps, got {fps}"
    assert frames >= 60, f"Expected >= 60 frames, got {frames}"

    elapsed = time.perf_counter() - t0
    print(f"[OK] Output {out_mp4}: {codec} {width}x{height} @ {fps} fps, {frames} frames, {out_mp4.stat().st_size / (1024**2):.2f} MB in {elapsed:.2f}s")
    print("=== T0.6 Pipeline Check PASSED ===")


if __name__ == "__main__":
    main()
    sys.exit(0)
