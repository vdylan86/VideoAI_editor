import { expect, test } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";

const ROOT_DIR = path.resolve(__dirname, "..", "..", "..");
const API_DIR = path.join(ROOT_DIR, "apps", "api");
const WEB_DIR = path.join(ROOT_DIR, "apps", "web");

const PYTHON_EXE =
  process.env.HIGGS_PYTHON_EXE ||
  "C:\\Users\\dylan\\anaconda3\\envs\\Higgs\\python.exe";
const FFPROBE_EXE =
  process.env.HIGGS_FFPROBE_EXE ||
  "C:\\Users\\dylan\\anaconda3\\envs\\Higgs\\Library\\bin\\ffprobe.exe";
const NEXT_BIN = path.join(
  WEB_DIR,
  "node_modules",
  "next",
  "dist",
  "bin",
  "next"
);

const DATA_ROOT = process.env.DATA_ROOT || "C:\\Higgs_clone_data";
const CHAR_REF_PATH =
  process.env.E2E_CHAR_REF ||
  path.join(DATA_ROOT, "comfyui", "input", "t04_test_char.png");
const LOC_REF_PATH =
  process.env.E2E_LOC_REF ||
  path.join(DATA_ROOT, "comfyui", "input", "t04_test_loc.png");

const ARTIFACT_DIR =
  process.env.E2E_ARTIFACT_DIR ||
  "C:\\Users\\dylan\\.gemini\\antigravity\\brain\\eba9fe32-beb5-4d29-aa5d-ac9fb397d84f";

const COMFY_URL = process.env.COMFYUI_URL || "http://127.0.0.1:8188";
const API_URL = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8000";
const WEB_URL = "http://127.0.0.1:3000";

const RUN_LIVE = process.env.RUN_LIVE_ACCEPTANCE === "1";
const USE_EXTERNAL_SERVERS = process.env.E2E_USE_EXTERNAL_SERVERS === "1";

async function waitForHttpReady(
  url: string,
  timeoutMs: number,
  procName: string
): Promise<void> {
  const deadline = Date.now() + timeoutMs;
  let lastErr: unknown;
  while (Date.now() < deadline) {
    try {
      const resp = await fetch(url);
      if (resp.ok) {
        return;
      }
      lastErr = new Error(`HTTP ${resp.status} from ${url}`);
    } catch (err) {
      lastErr = err;
    }
    await new Promise((resolve) => setTimeout(resolve, 300));
  }
  throw new Error(
    `${procName} did not become ready at ${url} within ${timeoutMs}ms (${String(lastErr)})`
  );
}

function killProcessTree(proc: ChildProcess | undefined): void {
  if (!proc || proc.pid === undefined) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/PID", String(proc.pid), "/T", "/F"], {
      stdio: "ignore",
    });
  } else {
    try {
      proc.kill("SIGKILL");
    } catch {
      // ignore if already exited
    }
  }
}

interface FfprobeStreamSummary {
  codec_name: string;
  width: number;
  height: number;
  fps: number;
  frames: number;
  duration_sec: number;
  file_size_bytes: number;
}

function runFfprobe(mp4Path: string): FfprobeStreamSummary {
  const ffprobeBin = fs.existsSync(FFPROBE_EXE) ? FFPROBE_EXE : "ffprobe";
  const res = spawnSync(
    ffprobeBin,
    [
      "-v",
      "error",
      "-select_streams",
      "v:0",
      "-count_frames",
      "-show_entries",
      "stream=codec_name,width,height,r_frame_rate,nb_read_frames,duration",
      "-of",
      "json",
      mp4Path,
    ],
    { encoding: "utf-8" }
  );
  if (res.status !== 0) {
    throw new Error(`ffprobe failed for ${mp4Path}: ${res.stderr}`);
  }
  const parsed = JSON.parse(res.stdout);
  const stream = parsed.streams?.[0];
  if (!stream) {
    throw new Error(`No video stream found in ${mp4Path}`);
  }
  const [num, den] = String(stream.r_frame_rate || "0/1").split("/");
  const fps = Number(den) > 0 ? Number(num) / Number(den) : 0;
  return {
    codec_name: String(stream.codec_name),
    width: Number(stream.width),
    height: Number(stream.height),
    fps: Math.round(fps * 100) / 100,
    frames: Number(stream.nb_read_frames || 0),
    duration_sec: Math.round(Number(stream.duration || 0) * 100) / 100,
    file_size_bytes: fs.statSync(mp4Path).size,
  };
}

test.describe("Phase 6 PRD Acceptance Test (Live GPU 3-Shot Continuity)", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(
    !RUN_LIVE,
    "Set RUN_LIVE_ACCEPTANCE=1 with ComfyUI running to execute live GPU acceptance test"
  );

  let apiProc: ChildProcess | undefined;
  let webProc: ChildProcess | undefined;
  let serverLogs = "";

  test.beforeAll(async () => {
    fs.mkdirSync(ARTIFACT_DIR, { recursive: true });
    if (!fs.existsSync(CHAR_REF_PATH)) {
      throw new Error(`Character reference image missing: ${CHAR_REF_PATH}`);
    }
    if (!fs.existsSync(LOC_REF_PATH)) {
      throw new Error(`Location reference image missing: ${LOC_REF_PATH}`);
    }

    await waitForHttpReady(`${COMFY_URL}/system_stats`, 15_000, "ComfyUI");

    if (!USE_EXTERNAL_SERVERS) {
      apiProc = spawn(
        PYTHON_EXE,
        [
          "-m",
          "uvicorn",
          "app.main:app",
          "--host",
          "127.0.0.1",
          "--port",
          "8000",
        ],
        {
          cwd: API_DIR,
          env: {
            ...process.env,
            DATA_ROOT,
            COMFYUI_URL: COMFY_URL,
          },
          stdio: ["ignore", "pipe", "pipe"],
        }
      );
      apiProc.stdout?.on("data", (chunk) => {
        serverLogs += `[api] ${chunk.toString()}`;
      });
      apiProc.stderr?.on("data", (chunk) => {
        serverLogs += `[api] ${chunk.toString()}`;
      });

      webProc = spawn(
        process.execPath,
        [NEXT_BIN, "start", "-p", "3000", "-H", "127.0.0.1"],
        {
          cwd: WEB_DIR,
          env: {
            ...process.env,
            NEXT_PUBLIC_API_URL: API_URL,
          },
          stdio: ["ignore", "pipe", "pipe"],
        }
      );
      webProc.stdout?.on("data", (chunk) => {
        serverLogs += `[web] ${chunk.toString()}`;
      });
      webProc.stderr?.on("data", (chunk) => {
        serverLogs += `[web] ${chunk.toString()}`;
      });
    }

    try {
      await waitForHttpReady(`${API_URL}/health`, 30_000, "FastAPI");
      await waitForHttpReady(`${WEB_URL}/`, 30_000, "Next.js");
    } catch (err) {
      throw new Error(
        `${err instanceof Error ? err.message : String(err)}\n${serverLogs}`
      );
    }
  });

  test.afterAll(async () => {
    if (!USE_EXTERNAL_SERVERS) {
      killProcessTree(webProc);
      killProcessTree(apiProc);
    }
  });

  test("1 Character + 1 Location + 3-shot storyboard -> Stage 1 -> Stage 2 -> Stage 3 1080p export", async ({
    browser,
  }) => {
    test.setTimeout(90 * 60 * 1000);

    const context = await browser.newContext({
      viewport: { width: 1280, height: 900 },
      colorScheme: "dark",
    });
    const page = await context.newPage();

    const metrics: {
      stage1_sec: Record<string, number>;
      stage2_sec: Record<string, number>;
      stage3_sec: number;
      clips_probe: Record<string, FfprobeStreamSummary>;
      export_probe: FfprobeStreamSummary | null;
      project_id: string;
      export_output_path: string;
    } = {
      stage1_sec: {},
      stage2_sec: {},
      stage3_sec: 0,
      clips_probe: {},
      export_probe: null,
      project_id: "",
      export_output_path: "",
    };

    try {
      // 1. Verify full healthy stack on Home / and create Project
      await page.goto("/");
      await expect(
        page.getByRole("heading", { name: "Studio Projects" })
      ).toBeVisible();

      const healthResp = await page.request.get(`${API_URL}/health`);
      expect(healthResp.ok()).toBe(true);
      const healthJson = await healthResp.json();
      expect(healthJson).toEqual({
        status: "ok",
        sqlite: true,
        comfyui: true,
        ffmpeg: true,
      });

      await expect(
        page.getByText(/Studio running in degraded mode/i)
      ).toHaveCount(0);

      const suffix = Date.now().toString().slice(-6);
      const projectName = `Midnight Diner Continuity ${suffix}`;
      const characterName = `Maya Lin ${suffix}`;
      const locationName = `Retro Diner ${suffix}`;

      await page.getByRole("button", { name: "New Project", exact: true }).click();
      await page.locator("#project-name").fill(projectName);
      await page
        .locator("#project-description")
        .fill("Phase 6 PRD 3-shot continuity benchmark on RX 7600 XT.");
      await page
        .getByRole("button", { name: "Create Project", exact: true })
        .click();

      const projectCard = page
        .locator("article")
        .filter({ hasText: projectName });
      await expect(projectCard).toBeVisible();
      await page.screenshot({
        path: path.join(ARTIFACT_DIR, "p6-home.png"),
      });

      await projectCard
        .getByRole("link", { name: "Storyboard", exact: true })
        .click();
      await page.waitForURL(/\/projects\/[0-9a-f-]+$/);
      const projectId = page.url().split("/").pop()!;
      metrics.project_id = projectId;

      // 2. Create Character on /characters
      await page.getByRole("link", { name: "Characters", exact: true }).click();
      await page.waitForURL(/\/characters$/);
      await expect(
        page.getByRole("heading", { name: "Character Bank" })
      ).toBeVisible();

      await page.locator("#character-name").fill(characterName);
      await page
        .locator("#character-prompt-tokens")
        .fill(
          "young East Asian woman with short black bob hair wearing a red leather jacket"
        );
      await page.locator("#character-images").setInputFiles(CHAR_REF_PATH);
      await page
        .getByRole("button", { name: "Create Character", exact: true })
        .click();

      const charImg = page.locator(`img[alt="${characterName} reference 1"]`);
      await expect(charImg).toBeVisible();
      await expect
        .poll(async () =>
          charImg.evaluate(
            (el) =>
              (el as HTMLImageElement).complete &&
              (el as HTMLImageElement).naturalWidth > 0
          )
        )
        .toBe(true);
      await page.screenshot({
        path: path.join(ARTIFACT_DIR, "p6-characters.png"),
      });

      // 3. Create Location on /locations
      await page.getByRole("link", { name: "Locations", exact: true }).click();
      await page.waitForURL(/\/locations$/);
      await expect(
        page.getByRole("heading", { name: "Location Anchors" })
      ).toBeVisible();

      await page.locator("#location-name").fill(locationName);
      await page
        .locator("#location-prompt-tokens")
        .fill(
          "retro diner interior at night, teal corrugated walls, red vinyl booth seats, warm amber pendant lamps"
        );
      await page.locator("#location-anchor-image").setInputFiles(LOC_REF_PATH);
      await page
        .getByRole("button", { name: "Create Location", exact: true })
        .click();

      const locImg = page.locator(`img[alt="${locationName} anchor"]`);
      await expect(locImg).toBeVisible();
      await expect
        .poll(async () =>
          locImg.evaluate(
            (el) =>
              (el as HTMLImageElement).complete &&
              (el as HTMLImageElement).naturalWidth > 0
          )
        )
        .toBe(true);
      await page.screenshot({
        path: path.join(ARTIFACT_DIR, "p6-locations.png"),
      });

      // 4. Return to Storyboard and add 3 shots (different angles & actions)
      await page.goto(`/projects/${projectId}`);
      await expect(
        page.getByRole("heading", { name: projectName })
      ).toBeVisible();

      const shotSpecs = [
        {
          label: "Shot 1",
          prompt:
            "cinematic medium wide shot of young East Asian woman with short black bob hair in a red leather jacket seated at the table in a red vinyl booth inside a cozy retro teal-wall diner at night, warm amber pendant lamps overhead, looking thoughtfully to the side, 35mm film still",
          negative:
            "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime",
          camera: "pan_left",
          seed: "6101",
        },
        {
          label: "Shot 2",
          prompt:
            "cinematic medium close-up shot of the young East Asian woman with short black bob hair in a red leather jacket leaning slightly forward across the diner table, warm amber pendant lamp glow, teal wall and red vinyl booth behind her, subtle confident smile, 35mm film still",
          negative:
            "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime",
          camera: "dolly_in",
          seed: "6102",
        },
        {
          label: "Shot 3",
          prompt:
            "cinematic medium shot from across the diner aisle of the young East Asian woman with short black bob hair in a red leather jacket standing beside the red vinyl booth, teal corrugated diner walls and warm amber pendant lamps in background, turning toward camera, 35mm film still",
          negative:
            "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime",
          camera: "orbit_subtle",
          seed: "6103",
        },
      ];

      for (const spec of shotSpecs) {
        await page.locator("#new-shot-prompt").fill(spec.prompt);
        await page.locator("#new-shot-negative-prompt").fill(spec.negative);
        await page
          .locator("#new-shot-character")
          .selectOption({ label: characterName });
        await page
          .locator("#new-shot-location")
          .selectOption({ label: locationName });
        await page.locator("#new-shot-camera").selectOption(spec.camera);
        await page.locator("#new-shot-duration").selectOption("3");
        await page.locator("#new-shot-seed").fill(spec.seed);
        await page.getByRole("button", { name: "Add Shot", exact: true }).click();
        await expect(
          page.locator(`article[aria-label="${spec.label}"]`)
        ).toBeVisible();
      }

      // 5. Stage 1: Generate and approve keyframes for all 3 shots
      for (const spec of shotSpecs) {
        const card = page.locator(`article[aria-label="${spec.label}"]`);
        const t0 = Date.now();
        await card
          .getByRole("button", { name: "Generate Keyframe", exact: true })
          .click();

        const approveBtn = card.getByRole("button", {
          name: "Approve Keyframe",
          exact: true,
        });
        await expect(approveBtn).toBeVisible({ timeout: 180_000 });
        metrics.stage1_sec[spec.label] =
          Math.round(((Date.now() - t0) / 1000) * 100) / 100;

        const kfImg = card.locator(`img[alt="${spec.label} start frame"]`);
        await expect(kfImg).toBeVisible();
        await expect
          .poll(async () =>
            kfImg.evaluate(
              (el) =>
                (el as HTMLImageElement).complete &&
                (el as HTMLImageElement).naturalWidth === 1024 &&
                (el as HTMLImageElement).naturalHeight === 576
            )
          )
          .toBe(true);

        await approveBtn.click();
        await expect(card.getByText("Approved", { exact: true })).toBeVisible();
        await expect(
          card.getByRole("button", { name: "Animate", exact: true })
        ).toBeEnabled();
      }

      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(ARTIFACT_DIR, "p6-storyboard-keyframes.png"),
        fullPage: true,
      });

      // 6. Stage 2: Animate all 3 approved shots sequentially at 640x360
      for (const spec of shotSpecs) {
        const card = page.locator(`article[aria-label="${spec.label}"]`);
        await card
          .getByRole("button", { name: /640x360/i })
          .click();

        const t0 = Date.now();
        await card.getByRole("button", { name: "Animate", exact: true }).click();

        const videoEl = card.locator(
          `video[aria-label="${spec.label} video preview"]`
        );
        await expect(videoEl).toBeVisible({ timeout: 30 * 60 * 1000 });
        await expect(card.getByText("Animated", { exact: true })).toBeVisible();
        metrics.stage2_sec[spec.label] =
          Math.round(((Date.now() - t0) / 1000) * 100) / 100;

        await expect
          .poll(
            async () =>
              videoEl.evaluate((el) => {
                const v = el as HTMLVideoElement;
                return v.readyState >= 1 && v.videoWidth === 640 && v.videoHeight === 360;
              }),
            { timeout: 30_000 }
          )
          .toBe(true);
      }

      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(ARTIFACT_DIR, "p6-storyboard-animated.png"),
        fullPage: true,
      });

      // Probe all 3 Stage 2 clips via ffprobe
      const projectResp = await page.request.get(
        `${API_URL}/api/projects/${projectId}`
      );
      expect(projectResp.ok()).toBe(true);
      const projectData = await projectResp.json();
      expect(projectData.shots).toHaveLength(3);
      for (let i = 0; i < projectData.shots.length; i += 1) {
        const s = projectData.shots[i];
        expect(s.status).toBe("animated");
        const clipFullPath = path.join(DATA_ROOT, "media", s.base_clip_path);
        expect(fs.existsSync(clipFullPath)).toBe(true);
        const probe = runFfprobe(clipFullPath);
        expect(probe.width).toBe(640);
        expect(probe.height).toBe(360);
        expect(probe.frames).toBe(49);
        expect(Math.abs(probe.fps - 16)).toBeLessThan(0.2);
        metrics.clips_probe[`Shot ${i + 1}`] = probe;
      }

      // 7. Stage 3: Navigate to Timeline & Export -> Export 1080p Film
      await page
        .getByRole("link", { name: "Timeline & Export", exact: true })
        .click();
      await page.waitForURL(new RegExp(`/projects/${projectId}/timeline$`));

      const timelineCards = page.getByTestId("timeline-shot-card");
      await expect(timelineCards).toHaveCount(3);

      const exportBtn = page.getByRole("button", {
        name: "Export 1080p Film",
        exact: true,
      });
      await expect(exportBtn).toBeEnabled();

      const tExportStart = Date.now();
      await exportBtn.click();

      const exportCard = page.getByTestId("export-card").first();
      await expect(exportCard).toBeVisible({ timeout: 5 * 60 * 1000 });
      metrics.stage3_sec =
        Math.round(((Date.now() - tExportStart) / 1000) * 100) / 100;

      await expect(exportCard).toContainText("1920x1080");
      await expect(exportCard).toContainText("24 fps");
      await expect(exportCard).toContainText("3 shots");

      const exportVideo = exportCard.locator("video");
      await expect
        .poll(
          async () =>
            exportVideo.evaluate((el) => {
              const v = el as HTMLVideoElement;
              return (
                v.readyState >= 1 &&
                v.videoWidth === 1920 &&
                v.videoHeight === 1080
              );
            }),
          { timeout: 30_000 }
        )
        .toBe(true);

      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(ARTIFACT_DIR, "p6-timeline-exported.png"),
        fullPage: true,
      });

      // Verify export via API + ffprobe + empty temp/
      const exportsResp = await page.request.get(
        `${API_URL}/api/projects/${projectId}/exports`
      );
      expect(exportsResp.ok()).toBe(true);
      const exportsList = await exportsResp.json();
      expect(exportsList.length).toBeGreaterThanOrEqual(1);
      const latestExport = exportsList[0];
      metrics.export_output_path = latestExport.output_path;

      const exportFullPath = path.join(
        DATA_ROOT,
        "media",
        latestExport.output_path
      );
      expect(fs.existsSync(exportFullPath)).toBe(true);
      const exportProbe = runFfprobe(exportFullPath);
      expect(exportProbe.codec_name).toBe("h264");
      expect(exportProbe.width).toBe(1920);
      expect(exportProbe.height).toBe(1080);
      expect(Math.abs(exportProbe.fps - 24)).toBeLessThan(0.2);
      expect(exportProbe.frames).toBeGreaterThanOrEqual(180);
      metrics.export_probe = exportProbe;

      // Verify DATA_ROOT/temp is empty after Stage 3 export
      const tempDir = path.join(DATA_ROOT, "temp");
      if (fs.existsSync(tempDir)) {
        expect(fs.readdirSync(tempDir)).toEqual([]);
      }

      fs.writeFileSync(
        path.join(ARTIFACT_DIR, "phase6_acceptance_metrics.json"),
        JSON.stringify(metrics, null, 2),
        "utf-8"
      );
    } finally {
      await context.close();
    }
  });
});
