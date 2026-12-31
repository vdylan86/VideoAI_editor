import { expect, test } from "@playwright/test";
import { spawn, spawnSync, type ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import zlib from "node:zlib";

const ROOT_DIR = path.resolve(__dirname, "..", "..", "..");
const API_DIR = path.join(ROOT_DIR, "apps", "api");
const WEB_DIR = path.join(ROOT_DIR, "apps", "web");

const PYTHON_EXE =
  process.env.HIGGS_PYTHON_EXE ||
  "C:\\Users\\dylan\\anaconda3\\envs\\Higgs\\python.exe";
const NEXT_BIN = path.join(WEB_DIR, "node_modules", "next", "dist", "bin", "next");

const SCREENSHOT_DIR =
  process.env.E2E_SCREENSHOT_DIR ||
  "C:\\Users\\dylan\\.gemini\\antigravity\\brain\\b9ee3ef9-30ab-410c-889a-007060fba92d";

const API_URL = "http://127.0.0.1:8000";
const WEB_URL = "http://127.0.0.1:3000";

function crc32(buf: Buffer): number {
  let crc = 0xffffffff;
  for (let i = 0; i < buf.length; i += 1) {
    crc ^= buf[i];
    for (let j = 0; j < 8; j += 1) {
      const mask = -(crc & 1);
      crc = (crc >>> 1) ^ (0xedb88320 & mask);
    }
  }
  return (crc ^ 0xffffffff) >>> 0;
}

function pngChunk(type: string, data: Buffer): Buffer {
  const typeBuf = Buffer.from(type, "ascii");
  const lenBuf = Buffer.alloc(4);
  lenBuf.writeUInt32BE(data.length, 0);
  const crcInput = Buffer.concat([typeBuf, data]);
  const crcBuf = Buffer.alloc(4);
  crcBuf.writeUInt32BE(crc32(crcInput), 0);
  return Buffer.concat([lenBuf, typeBuf, data, crcBuf]);
}

function createValidPngBuffer(
  width: number,
  height: number,
  rgb: [number, number, number]
): Buffer {
  const signature = Buffer.from([137, 80, 78, 71, 13, 10, 26, 10]);

  const ihdr = Buffer.alloc(13);
  ihdr.writeUInt32BE(width, 0);
  ihdr.writeUInt32BE(height, 4);
  ihdr[8] = 8; // bit depth
  ihdr[9] = 2; // RGB color type
  ihdr[10] = 0; // compression
  ihdr[11] = 0; // filter
  ihdr[12] = 0; // interlace

  const stride = 1 + width * 3;
  const raw = Buffer.alloc(stride * height);
  for (let y = 0; y < height; y += 1) {
    const rowStart = y * stride;
    raw[rowStart] = 0; // filter type None
    for (let x = 0; x < width; x += 1) {
      const px = rowStart + 1 + x * 3;
      raw[px] = rgb[0];
      raw[px + 1] = rgb[1];
      raw[px + 2] = rgb[2];
    }
  }

  const compressed = zlib.deflateSync(raw);
  return Buffer.concat([
    signature,
    pngChunk("IHDR", ihdr),
    pngChunk("IDAT", compressed),
    pngChunk("IEND", Buffer.alloc(0)),
  ]);
}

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
    await new Promise((resolve) => setTimeout(resolve, 250));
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

async function removeDirWithRetry(dirPath: string): Promise<void> {
  for (let attempt = 0; attempt < 5; attempt += 1) {
    try {
      fs.rmSync(dirPath, { recursive: true, force: true });
      return;
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 150));
    }
  }
}

test.describe("Phase 5 Studio Web UI E2E against live FastAPI", () => {
  test.describe.configure({ mode: "serial" });

  let tempDataRoot = "";
  let apiProc: ChildProcess | undefined;
  let webProc: ChildProcess | undefined;
  let serverLogs = "";

  test.beforeAll(async () => {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
    tempDataRoot = fs.mkdtempSync(path.join(os.tmpdir(), "higgs-e2e-data-"));

    apiProc = spawn(
      PYTHON_EXE,
      ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "8000"],
      {
        cwd: API_DIR,
        env: {
          ...process.env,
          DATA_ROOT: tempDataRoot,
          COMFYUI_URL: "http://127.0.0.1:8188",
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
    try {
      killProcessTree(webProc);
      killProcessTree(apiProc);
    } finally {
      if (tempDataRoot) {
        await removeDirWithRetry(tempDataRoot);
      }
    }
  });

  test("full studio flow across Home, Characters, Locations, Storyboard, and Timeline", async ({
    browser,
  }) => {
    const context = await browser.newContext({
      viewport: { width: 1280, height: 800 },
      colorScheme: "dark",
    });
    const page = await context.newPage();

    try {
      // a) Home / — live HealthStatusBanner + create Project
      await page.goto("/");
      await expect(
        page.getByRole("heading", { name: "Studio Projects" })
      ).toBeVisible();

      const healthResp = await page.request.get(`${API_URL}/health`);
      expect(healthResp.ok()).toBe(true);
      const healthJson = await healthResp.json();
      expect(healthJson.sqlite).toBe(true);

      await expect(page.getByText("API", { exact: true })).toBeVisible();
      await expect(page.getByText("SQLite", { exact: true })).toBeVisible();
      await expect(
        page.getByText(/Studio running in degraded mode: ComfyUI offline/i)
      ).toBeVisible();
      await expect(
        page.getByText(/Backend API is offline or unreachable/i)
      ).toHaveCount(0);

      await page.getByRole("button", { name: "New Project", exact: true }).click();
      await page.locator("#project-name").fill("Neon Diner Noir");
      await page
        .locator("#project-description")
        .fill("Rain-slicked midnight diner continuity sequence.");
      await page
        .getByRole("button", { name: "Create Project", exact: true })
        .click();

      const projectCard = page
        .locator("article")
        .filter({ hasText: "Neon Diner Noir" });
      await expect(projectCard).toBeVisible();

      await page.screenshot({
        path: path.join(SCREENSHOT_DIR, "e2e-home.png"),
      });

      // Capture project ID by opening Storyboard
      await projectCard
        .getByRole("link", { name: "Storyboard", exact: true })
        .click();
      await page.waitForURL(/\/projects\/[0-9a-f-]+$/);
      const projectUrl = page.url();
      const projectId = projectUrl.split("/").pop()!;

      // b) /characters — upload PNG, verify img naturalWidth > 0, delete second Character
      await page.getByRole("link", { name: "Characters", exact: true }).click();
      await page.waitForURL(/\/characters$/);
      await expect(
        page.getByRole("heading", { name: "Character Bank" })
      ).toBeVisible();

      const charPng1 = createValidPngBuffer(96, 96, [220, 120, 40]);
      const charPng2 = createValidPngBuffer(96, 96, [60, 150, 210]);

      await page.locator("#character-name").fill("Maya Chen");
      await page
        .locator("#character-prompt-tokens")
        .fill("woman in yellow rain jacket, dark bob haircut");
      await page.locator("#character-images").setInputFiles({
        name: "maya_ref.png",
        mimeType: "image/png",
        buffer: charPng1,
      });
      await page
        .getByRole("button", { name: "Create Character", exact: true })
        .click();

      const mayaImg = page.locator('img[alt="Maya Chen reference 1"]');
      await expect(mayaImg).toBeVisible();
      await expect
        .poll(async () =>
          mayaImg.evaluate(
            (el) => (el as HTMLImageElement).complete && (el as HTMLImageElement).naturalWidth > 0
          )
        )
        .toBe(true);

      await page.locator("#character-name").fill("Temp Extra");
      await page
        .locator("#character-prompt-tokens")
        .fill("man in trench coat, fedora");
      await page.locator("#character-images").setInputFiles({
        name: "extra_ref.png",
        mimeType: "image/png",
        buffer: charPng2,
      });
      await page
        .getByRole("button", { name: "Create Character", exact: true })
        .click();

      const extraImg = page.locator('img[alt="Temp Extra reference 1"]');
      await expect(extraImg).toBeVisible();
      await expect
        .poll(async () =>
          extraImg.evaluate(
            (el) => (el as HTMLImageElement).complete && (el as HTMLImageElement).naturalWidth > 0
          )
        )
        .toBe(true);

      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(SCREENSHOT_DIR, "e2e-characters.png"),
      });

      await page
        .getByRole("button", { name: "Delete character Temp Extra", exact: true })
        .click();
      await expect(page.getByText("Temp Extra")).toHaveCount(0);
      await page.reload();
      await expect(page.locator('img[alt="Maya Chen reference 1"]')).toBeVisible();
      await expect(page.getByText("Temp Extra")).toHaveCount(0);

      // c) /locations — upload PNG, verify img naturalWidth > 0, delete second Location
      await page.getByRole("link", { name: "Locations", exact: true }).click();
      await page.waitForURL(/\/locations$/);
      await expect(
        page.getByRole("heading", { name: "Location Anchors" })
      ).toBeVisible();

      const locPng1 = createValidPngBuffer(96, 96, [25, 90, 110]);
      const locPng2 = createValidPngBuffer(96, 96, [130, 50, 90]);

      await page.locator("#location-name").fill("Rainy Neon Diner");
      await page
        .locator("#location-prompt-tokens")
        .fill("retro midnight diner, wet window reflections, neon sign glow");
      await page.locator("#location-anchor-image").setInputFiles({
        name: "diner_anchor.png",
        mimeType: "image/png",
        buffer: locPng1,
      });
      await page
        .getByRole("button", { name: "Create Location", exact: true })
        .click();

      const dinerImg = page.locator('img[alt="Rainy Neon Diner anchor"]');
      await expect(dinerImg).toBeVisible();
      await expect
        .poll(async () =>
          dinerImg.evaluate(
            (el) => (el as HTMLImageElement).complete && (el as HTMLImageElement).naturalWidth > 0
          )
        )
        .toBe(true);

      await page.locator("#location-name").fill("Temp Alley");
      await page
        .locator("#location-prompt-tokens")
        .fill("narrow brick alleyway, sodium streetlamp");
      await page.locator("#location-anchor-image").setInputFiles({
        name: "alley_anchor.png",
        mimeType: "image/png",
        buffer: locPng2,
      });
      await page
        .getByRole("button", { name: "Create Location", exact: true })
        .click();

      const alleyImg = page.locator('img[alt="Temp Alley anchor"]');
      await expect(alleyImg).toBeVisible();
      await expect
        .poll(async () =>
          alleyImg.evaluate(
            (el) => (el as HTMLImageElement).complete && (el as HTMLImageElement).naturalWidth > 0
          )
        )
        .toBe(true);

      await expect(
        page.getByText(/Studio running in degraded mode: ComfyUI offline/i)
      ).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(SCREENSHOT_DIR, "e2e-locations.png"),
      });

      await page
        .getByRole("button", { name: "Delete location Temp Alley", exact: true })
        .click();
      await expect(page.getByText("Temp Alley")).toHaveCount(0);
      await page.reload();
      await expect(
        page.locator('img[alt="Rainy Neon Diner anchor"]')
      ).toBeVisible();
      await expect(page.getByText("Temp Alley")).toHaveCount(0);

      // d) /projects/[id] — add Shot linked to Character & Location, verify Animate disabled in draft, edit/duplicate/reorder
      await page.goto(`/projects/${projectId}`);
      await expect(
        page.getByRole("heading", { name: "Neon Diner Noir" })
      ).toBeVisible();

      await page
        .locator("#new-shot-prompt")
        .fill("Medium shot of Maya Chen seated at the corner diner booth");
      await page
        .locator("#new-shot-negative-prompt")
        .fill("blurry, watermark, distorted hands");
      await page
        .locator("#new-shot-character")
        .selectOption({ label: "Maya Chen" });
      await page
        .locator("#new-shot-location")
        .selectOption({ label: "Rainy Neon Diner" });
      await page.locator("#new-shot-camera").selectOption("dolly_in");
      await page.getByRole("button", { name: "Add Shot", exact: true }).click();

      const shot1 = page.locator('article[aria-label="Shot 1"]');
      await expect(shot1).toBeVisible();
      await expect(shot1.getByText("Draft", { exact: true })).toBeVisible();
      await expect(
        shot1.getByRole("button", { name: "Animate", exact: true })
      ).toBeDisabled();

      // Edit shot 1
      await shot1
        .getByLabel("Prompt", { exact: true })
        .fill("Close-up of Maya Chen looking out the rain-streaked diner window");
      const shot1Save = shot1.getByRole("button", {
        name: "Save Changes",
        exact: true,
      });
      await expect(shot1Save).toBeEnabled();
      await shot1Save.click();
      await expect(shot1Save).toBeDisabled();

      // Duplicate shot 1 -> Shot 2
      await shot1
        .getByRole("button", { name: "Duplicate shot", exact: true })
        .click();
      const shot2 = page.locator('article[aria-label="Shot 2"]');
      await expect(shot2).toBeVisible();
      await expect(
        shot2.getByRole("button", { name: "Animate", exact: true })
      ).toBeDisabled();

      // Edit shot 2 so order swap is unambiguously verifiable
      await shot2
        .getByLabel("Prompt", { exact: true })
        .fill("Wide establishing shot of the glowing neon diner counter");
      const shot2Save = shot2.getByRole("button", {
        name: "Save Changes",
        exact: true,
      });
      await shot2Save.click();
      await expect(shot2Save).toBeDisabled();

      // Reorder: move Shot 2 up so it becomes Shot 1
      await shot2
        .getByRole("button", { name: "Move shot up", exact: true })
        .click();
      await expect(shot1.getByLabel("Prompt", { exact: true })).toHaveValue(
        "Wide establishing shot of the glowing neon diner counter"
      );
      await expect(shot2.getByLabel("Prompt", { exact: true })).toHaveValue(
        "Close-up of Maya Chen looking out the rain-streaked diner window"
      );

      await expect(
        page.getByText(/Studio running in degraded mode: ComfyUI offline/i)
      ).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(SCREENSHOT_DIR, "e2e-storyboard.png"),
      });

      // e) /projects/[id]/timeline — ordered shot strip + Export 1080p Film disabled when 0 animated shots exist
      await page
        .getByRole("link", { name: "Timeline & Export", exact: true })
        .click();
      await page.waitForURL(new RegExp(`/projects/${projectId}/timeline$`));

      const timelineCards = page.getByTestId("timeline-shot-card");
      await expect(timelineCards).toHaveCount(2);
      await expect(timelineCards.nth(0)).toContainText(
        "Wide establishing shot of the glowing neon diner counter"
      );
      await expect(timelineCards.nth(1)).toContainText(
        "Close-up of Maya Chen looking out the rain-streaked diner window"
      );

      await expect(
        page.getByRole("button", { name: "Export 1080p Film", exact: true })
      ).toBeDisabled();

      await expect(
        page.getByText(/Studio running in degraded mode: ComfyUI offline/i)
      ).toBeVisible();
      await page.evaluate(() => window.scrollTo(0, 0));
      await page.screenshot({
        path: path.join(SCREENSHOT_DIR, "e2e-timeline.png"),
      });
    } finally {
      await context.close();
    }
  });
});
