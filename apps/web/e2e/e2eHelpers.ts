import { expect, type Locator, type Page } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

export const ROOT_DIR = path.resolve(__dirname, "..", "..", "..");
export const API_DIR = path.join(ROOT_DIR, "apps", "api");
export const WEB_DIR = path.join(ROOT_DIR, "apps", "web");
export const PYTHON_EXE = process.env.HIGGS_PYTHON_EXE || "C:\\Users\\dylan\\anaconda3\\envs\\Higgs\\python.exe";
export const FFPROBE_EXE = process.env.HIGGS_FFPROBE_EXE || "C:\\Users\\dylan\\anaconda3\\envs\\Higgs\\Library\\bin\\ffprobe.exe";
export const NEXT_BIN = path.join(WEB_DIR, "node_modules", "next", "dist", "bin", "next");
export const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
export const WEB_URL = "http://127.0.0.1:3000";

export function createValidPngBuffer(width: number, height: number, rgb: [number, number, number]): Buffer {
  const crc32 = (buf: Buffer) => {
    let crc = 0xffffffff;
    for (let i = 0; i < buf.length; i += 1) {
      crc ^= buf[i];
      for (let j = 0; j < 8; j += 1) crc = (crc >>> 1) ^ (0xedb88320 & -(crc & 1));
    }
    return (crc ^ 0xffffffff) >>> 0;
  };
  const chunk = (type: string, data: Buffer) => {
    const t = Buffer.from(type, "ascii");
    const len = Buffer.alloc(4);
    len.writeUInt32BE(data.length, 0);
    const c = Buffer.alloc(4);
    c.writeUInt32BE(crc32(Buffer.concat([t, data])), 0);
    return Buffer.concat([len, t, data, c]);
  };
  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8;
  ihdr[9] = 2;
  const stride = 1 + width * 3;
  const raw = Buffer.alloc(stride * height);
  for (let y = 0; y < height; y += 1) {
    for (let x = 0; x < width; x += 1) raw.set(rgb, y * stride + 1 + x * 3);
  }
  return Buffer.concat([Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]), chunk("IHDR", ihdr), chunk("IDAT", zlib.deflateSync(raw)), chunk("IEND", Buffer.alloc(0))]);
}

export async function waitForHttpReady(url: string, timeoutMs: number, procName: string) {
  const deadline = Date.now() + timeoutMs;
  let lastErr: unknown;
  while (Date.now() < deadline) {
    try {
      if ((await fetch(url)).ok) return;
      lastErr = new Error(`HTTP error from ${url}`);
    } catch (err) {
      lastErr = err;
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`${procName} did not become ready at ${url} within ${timeoutMs}ms (${String(lastErr)})`);
}

export function killProcessTree(proc: ChildProcess | undefined) {
  if (!proc || proc.pid === undefined) return;
  if (process.platform === "win32") spawnSync("taskkill", ["/PID", String(proc.pid), "/T", "/F"], { stdio: "ignore" });
  else try { proc.kill("SIGKILL"); } catch { /* ignore */ }
}

export async function startStudioServers(dataRoot: string, comfyUrl: string) {
  let logs = "";
  const attach = (tag: string, p: ChildProcess) => {
    p.stdout?.on("data", (c) => (logs += `[${tag}] ${c.toString()}`));
    p.stderr?.on("data", (c) => (logs += `[${tag}] ${c.toString()}`));
    return p;
  };
  const apiProc = attach("api", spawn(PYTHON_EXE, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"], {
    cwd: API_DIR, env: { ...process.env, DATA_ROOT: dataRoot, COMFYUI_URL: comfyUrl }, stdio: ["ignore", "pipe", "pipe"],
  }));
  const webProc = attach("web", spawn(process.execPath, [NEXT_BIN, "start", "-p", "3000", "-H", "127.0.0.1"], {
    cwd: WEB_DIR, env: { ...process.env, NEXT_PUBLIC_API_URL: API_URL }, stdio: ["ignore", "pipe", "pipe"],
  }));
  try {
    await waitForHttpReady(`${API_URL}/health`, 30_000, "FastAPI");
    await waitForHttpReady(`${WEB_URL}/`, 30_000, "Next.js");
  } catch (err) {
    throw new Error(`${err instanceof Error ? err.message : String(err)}\n${logs}`);
  }
  return { apiProc, webProc };
}

export async function expectImageLoaded(img: Locator, width?: number, height?: number) {
  await expect(img).toBeVisible();
  await expect.poll(() => img.evaluate((el, dims) => {
    const i = el as HTMLImageElement;
    return i.complete && (dims ? i.naturalWidth === dims[0] && i.naturalHeight === dims[1] : i.naturalWidth > 0);
  }, width && height ? ([width, height] as [number, number]) : null)).toBe(true);
}

export async function expectVideoReady(video: Locator, width: number, height: number) {
  await expect.poll(() => video.evaluate((el, dims) => {
    const v = el as HTMLVideoElement;
    return v.readyState >= 1 && v.videoWidth === dims[0] && v.videoHeight === dims[1];
  }, [width, height] as [number, number]), { timeout: 30_000 }).toBe(true);
}

export async function saveFullScreenshot(page: Page, outPath: string, fullPage = false) {
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({ path: outPath, fullPage });
}

export interface FfprobeStreamSummary { codec_name: string; width: number; height: number; fps: number; frames: number; duration_sec: number; file_size_bytes: number }

export function runFfprobe(mp4Path: string): FfprobeStreamSummary {
  const bin = fs.existsSync(FFPROBE_EXE) ? FFPROBE_EXE : "ffprobe";
  const res = spawnSync(bin, ["-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries", "stream=codec_name,width,height,r_frame_rate,nb_read_frames,duration", "-of", "json", mp4Path], { encoding: "utf-8" });
  if (res.status !== 0) throw new Error(`ffprobe failed for ${mp4Path}: ${res.stderr}`);
  const s = JSON.parse(res.stdout).streams?.[0];
  if (!s) throw new Error(`No video stream found in ${mp4Path}`);
  const [num, den] = String(s.r_frame_rate || "0/1").split("/");
  const fps = Number(den) > 0 ? Number(num) / Number(den) : 0;
  return {
    codec_name: String(s.codec_name), width: Number(s.width), height: Number(s.height),
    fps: Math.round(fps * 100) / 100, frames: Number(s.nb_read_frames || 0),
    duration_sec: Math.round(Number(s.duration || 0) * 100) / 100, file_size_bytes: fs.statSync(mp4Path).size,
  };
}
