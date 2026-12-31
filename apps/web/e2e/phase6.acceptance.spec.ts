import { expect, test } from "@playwright/test";
import type { ChildProcess } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { API_URL, WEB_URL, expectImageLoaded, expectVideoReady, killProcessTree, runFfprobe, saveFullScreenshot, startStudioServers, waitForHttpReady, type FfprobeStreamSummary } from "./e2eHelpers";

const DATA_ROOT = process.env.DATA_ROOT || "C:\\Higgs_clone_data";
const CHAR_REF_PATH = process.env.E2E_CHAR_REF || path.join(DATA_ROOT, "comfyui", "input", "t04_test_char.png");
const LOC_REF_PATH = process.env.E2E_LOC_REF || path.join(DATA_ROOT, "comfyui", "input", "t04_test_loc.png");
const ARTIFACT_DIR = process.env.E2E_ARTIFACT_DIR || "C:\\Users\\dylan\\.gemini\\antigravity\\brain\\eba9fe32-beb5-4d29-aa5d-ac9fb397d84f";
const COMFY_URL = process.env.COMFYUI_URL || "http://127.0.0.1:8188";
const RUN_LIVE = process.env.RUN_LIVE_ACCEPTANCE === "1";
const USE_EXTERNAL_SERVERS = process.env.E2E_USE_EXTERNAL_SERVERS === "1";

test.describe("Phase 6 PRD Acceptance Test (Live GPU 3-Shot Continuity)", () => {
  test.describe.configure({ mode: "serial" });
  test.skip(!RUN_LIVE, "Set RUN_LIVE_ACCEPTANCE=1 with ComfyUI running to execute live GPU acceptance test");
  let apiProc: ChildProcess | undefined;
  let webProc: ChildProcess | undefined;

  test.beforeAll(async () => {
    fs.mkdirSync(ARTIFACT_DIR, { recursive: true });
    if (!fs.existsSync(CHAR_REF_PATH)) throw new Error(`Character reference image missing: ${CHAR_REF_PATH}`);
    if (!fs.existsSync(LOC_REF_PATH)) throw new Error(`Location reference image missing: ${LOC_REF_PATH}`);
    await waitForHttpReady(`${COMFY_URL}/system_stats`, 15_000, "ComfyUI");
    if (!USE_EXTERNAL_SERVERS) ({ apiProc, webProc } = await startStudioServers(DATA_ROOT, COMFY_URL));
    else {
      await waitForHttpReady(`${API_URL}/health`, 30_000, "FastAPI");
      await waitForHttpReady(`${WEB_URL}/`, 30_000, "Next.js");
    }
  });

  test.afterAll(async () => { if (!USE_EXTERNAL_SERVERS) { killProcessTree(webProc); killProcessTree(apiProc); } });

  test("1 Character + 1 Location + 3-shot storyboard -> Stage 1 -> Stage 2 -> Stage 3 1080p export", async ({ browser }) => {
    test.setTimeout(90 * 60 * 1000);
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, colorScheme: "dark" });
    const page = await context.newPage();
    const metrics: {
      stage1_sec: Record<string, number>; stage2_sec: Record<string, number>; stage3_sec: number;
      clips_probe: Record<string, FfprobeStreamSummary>; export_probe: FfprobeStreamSummary | null;
      project_id: string; export_output_path: string;
    } = { stage1_sec: {}, stage2_sec: {}, stage3_sec: 0, clips_probe: {}, export_probe: null, project_id: "", export_output_path: "" };

    try {
      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Studio Projects" })).toBeVisible();
      const healthResp = await page.request.get(`${API_URL}/health`);
      expect(healthResp.ok()).toBe(true);
      expect(await healthResp.json()).toEqual({ status: "ok", sqlite: true, comfyui: true, ffmpeg: true });
      await expect(page.getByText(/Studio running in degraded mode/i)).toHaveCount(0);

      const suffix = Date.now().toString().slice(-6);
      const [projectName, characterName, locationName] = [`Midnight Diner Continuity ${suffix}`, `Maya Lin ${suffix}`, `Retro Diner ${suffix}`];

      await page.getByRole("button", { name: "New Project", exact: true }).click();
      await page.locator("#project-name").fill(projectName);
      await page.locator("#project-description").fill("Phase 6 PRD 3-shot continuity benchmark on RX 7600 XT.");
      await page.getByRole("button", { name: "Create Project", exact: true }).click();

      const projectCard = page.locator("article").filter({ hasText: projectName });
      await expect(projectCard).toBeVisible();
      await saveFullScreenshot(page, path.join(ARTIFACT_DIR, "p6-home.png"));

      await projectCard.getByRole("link", { name: "Storyboard", exact: true }).click();
      await page.waitForURL(/\/projects\/[0-9a-f-]+$/);
      const projectId = page.url().split("/").pop()!;
      metrics.project_id = projectId;

      await page.getByRole("link", { name: "Characters", exact: true }).click();
      await page.waitForURL(/\/characters$/);
      await expect(page.getByRole("heading", { name: "Character Bank" })).toBeVisible();
      await page.locator("#character-name").fill(characterName);
      await page.locator("#character-prompt-tokens").fill("young East Asian woman with short black bob hair wearing a red leather jacket");
      await page.locator("#character-images").setInputFiles(CHAR_REF_PATH);
      await page.getByRole("button", { name: "Create Character", exact: true }).click();
      await expectImageLoaded(page.locator(`img[alt="${characterName} reference 1"]`));
      await saveFullScreenshot(page, path.join(ARTIFACT_DIR, "p6-characters.png"));

      await page.getByRole("link", { name: "Locations", exact: true }).click();
      await page.waitForURL(/\/locations$/);
      await expect(page.getByRole("heading", { name: "Location Anchors" })).toBeVisible();
      await page.locator("#location-name").fill(locationName);
      await page.locator("#location-prompt-tokens").fill("retro diner interior at night, teal corrugated walls, red vinyl booth seats, warm amber pendant lamps");
      await page.locator("#location-anchor-image").setInputFiles(LOC_REF_PATH);
      await page.getByRole("button", { name: "Create Location", exact: true }).click();
      await expectImageLoaded(page.locator(`img[alt="${locationName} anchor"]`));
      await saveFullScreenshot(page, path.join(ARTIFACT_DIR, "p6-locations.png"));

      await page.goto(`/projects/${projectId}`);
      await expect(page.getByRole("heading", { name: projectName })).toBeVisible();
      const neg = "blurry, deformed, extra limbs, watermark, text, low quality, cartoon, anime";
      const shotSpecs = [
        { label: "Shot 1", prompt: "cinematic medium wide shot of young East Asian woman with short black bob hair in a red leather jacket seated at the table in a red vinyl booth inside a cozy retro teal-wall diner at night, warm amber pendant lamps overhead, looking thoughtfully to the side, 35mm film still", camera: "pan_left", seed: "6101" },
        { label: "Shot 2", prompt: "cinematic medium close-up shot of the young East Asian woman with short black bob hair in a red leather jacket leaning slightly forward across the diner table, warm amber pendant lamp glow, teal wall and red vinyl booth behind her, subtle confident smile, 35mm film still", camera: "dolly_in", seed: "6102" },
        { label: "Shot 3", prompt: "cinematic medium shot from across the diner aisle of the young East Asian woman with short black bob hair in a red leather jacket standing beside the red vinyl booth, teal corrugated diner walls and warm amber pendant lamps in background, turning toward camera, 35mm film still", camera: "orbit_subtle", seed: "6103" },
      ];

      for (const spec of shotSpecs) {
        await page.locator("#new-shot-prompt").fill(spec.prompt);
        await page.locator("#new-shot-negative-prompt").fill(neg);
        await page.locator("#new-shot-character").selectOption({ label: characterName });
        await page.locator("#new-shot-location").selectOption({ label: locationName });
        await page.locator("#new-shot-camera").selectOption(spec.camera);
        await page.locator("#new-shot-duration").selectOption("3");
        await page.locator("#new-shot-seed").fill(spec.seed);
        await page.getByRole("button", { name: "Add Shot", exact: true }).click();
        await expect(page.locator(`article[aria-label="${spec.label}"]`)).toBeVisible();
      }

      for (const spec of shotSpecs) {
        const card = page.locator(`article[aria-label="${spec.label}"]`);
        const t0 = Date.now();
        await card.getByRole("button", { name: "Generate Keyframe", exact: true }).click();
        const approveBtn = card.getByRole("button", { name: "Approve Keyframe", exact: true });
        await expect(approveBtn).toBeVisible({ timeout: 180_000 });
        metrics.stage1_sec[spec.label] = Math.round(((Date.now() - t0) / 1000) * 100) / 100;
        await expectImageLoaded(card.locator(`img[alt="${spec.label} start frame"]`), 1024, 576);
        await approveBtn.click();
        await expect(card.getByText("Approved", { exact: true })).toBeVisible();
        await expect(card.getByRole("button", { name: "Animate", exact: true })).toBeEnabled();
      }
      await saveFullScreenshot(page, path.join(ARTIFACT_DIR, "p6-storyboard-keyframes.png"), true);

      for (const spec of shotSpecs) {
        const card = page.locator(`article[aria-label="${spec.label}"]`);
        await card.getByRole("button", { name: /640x360/i }).click();
        const t0 = Date.now();
        await card.getByRole("button", { name: "Animate", exact: true }).click();
        const videoEl = card.locator(`video[aria-label="${spec.label} video preview"]`);
        await expect(videoEl).toBeVisible({ timeout: 30 * 60 * 1000 });
        await expect(card.getByText("Animated", { exact: true })).toBeVisible();
        metrics.stage2_sec[spec.label] = Math.round(((Date.now() - t0) / 1000) * 100) / 100;
        await expectVideoReady(videoEl, 640, 360);
      }
      await saveFullScreenshot(page, path.join(ARTIFACT_DIR, "p6-storyboard-animated.png"), true);

      const projectResp = await page.request.get(`${API_URL}/api/projects/${projectId}`);
      expect(projectResp.ok()).toBe(true);
      const projectData = await projectResp.json();
      expect(projectData.shots).toHaveLength(3);
      projectData.shots.forEach((s: { status: string; base_clip_path: string }, i: number) => {
        expect(s.status).toBe("animated");
        const clipPath = path.join(DATA_ROOT, "media", s.base_clip_path);
        expect(fs.existsSync(clipPath)).toBe(true);
        const probe = runFfprobe(clipPath);
        expect(probe.width).toBe(640);
        expect(probe.height).toBe(360);
        expect(probe.frames).toBe(49);
        expect(Math.abs(probe.fps - 16)).toBeLessThan(0.2);
        metrics.clips_probe[`Shot ${i + 1}`] = probe;
      });

      await page.getByRole("link", { name: "Timeline & Export", exact: true }).click();
      await page.waitForURL(new RegExp(`/projects/${projectId}/timeline$`));
      await expect(page.getByTestId("timeline-shot-card")).toHaveCount(3);
      const exportBtn = page.getByRole("button", { name: "Export 1080p Film", exact: true });
      await expect(exportBtn).toBeEnabled();

      const tExportStart = Date.now();
      await exportBtn.click();
      const exportCard = page.getByTestId("export-card").first();
      await expect(exportCard).toBeVisible({ timeout: 5 * 60 * 1000 });
      metrics.stage3_sec = Math.round(((Date.now() - tExportStart) / 1000) * 100) / 100;

      await expect(exportCard).toContainText("1920x1080");
      await expect(exportCard).toContainText("24 fps");
      await expect(exportCard).toContainText("3 shots");
      await expectVideoReady(exportCard.locator("video"), 1920, 1080);
      await saveFullScreenshot(page, path.join(ARTIFACT_DIR, "p6-timeline-exported.png"), true);

      const exportsResp = await page.request.get(`${API_URL}/api/projects/${projectId}/exports`);
      expect(exportsResp.ok()).toBe(true);
      const latestExport = (await exportsResp.json())[0];
      metrics.export_output_path = latestExport.output_path;
      const exportPath = path.join(DATA_ROOT, "media", latestExport.output_path);
      expect(fs.existsSync(exportPath)).toBe(true);

      const exportProbe = runFfprobe(exportPath);
      expect(exportProbe.codec_name).toBe("h264");
      expect(exportProbe.width).toBe(1920);
      expect(exportProbe.height).toBe(1080);
      expect(Math.abs(exportProbe.fps - 24)).toBeLessThan(0.2);
      expect(exportProbe.frames).toBeGreaterThanOrEqual(180);
      metrics.export_probe = exportProbe;

      const tempDir = path.join(DATA_ROOT, "temp");
      if (fs.existsSync(tempDir)) expect(fs.readdirSync(tempDir)).toEqual([]);
      fs.writeFileSync(path.join(ARTIFACT_DIR, "phase6_acceptance_metrics.json"), JSON.stringify(metrics, null, 2), "utf-8");
    } finally {
      await context.close();
    }
  });
});
