import { expect, test } from "@playwright/test";
import type { ChildProcess } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { API_URL, createValidPngBuffer, expectImageLoaded, killProcessTree, saveFullScreenshot, startStudioServers } from "./e2eHelpers";

const SCREENSHOT_DIR = process.env.E2E_SCREENSHOT_DIR || "C:\\Users\\dylan\\.gemini\\antigravity\\brain\\b9ee3ef9-30ab-410c-889a-007060fba92d";

test.describe("Phase 5 Studio Web UI E2E against live FastAPI", () => {
  test.describe.configure({ mode: "serial" });
  let tempDataRoot = "";
  let apiProc: ChildProcess | undefined;
  let webProc: ChildProcess | undefined;

  test.beforeAll(async () => {
    fs.mkdirSync(SCREENSHOT_DIR, { recursive: true });
    tempDataRoot = fs.mkdtempSync(path.join(os.tmpdir(), "higgs-e2e-data-"));
    ({ apiProc, webProc } = await startStudioServers(tempDataRoot, "http://127.0.0.1:8188"));
  });

  test.afterAll(async () => {
    try { killProcessTree(webProc); killProcessTree(apiProc); } finally {
      if (tempDataRoot) for (let i = 0; i < 5; i += 1) { try { fs.rmSync(tempDataRoot, { recursive: true, force: true }); break; } catch { await new Promise((r) => setTimeout(r, 150)); } }
    }
  });

  test("full studio flow across Home, Characters, Locations, Storyboard, and Timeline", async ({ browser }) => {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, colorScheme: "dark" });
    const page = await context.newPage();

    try {
      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Studio Projects" })).toBeVisible();
      const healthResp = await page.request.get(`${API_URL}/health`);
      expect(healthResp.ok()).toBe(true);
      expect((await healthResp.json()).sqlite).toBe(true);

      await expect(page.getByText("API", { exact: true })).toBeVisible();
      await expect(page.getByText("SQLite", { exact: true })).toBeVisible();
      await expect(page.getByText(/Studio running in degraded mode: ComfyUI offline/i)).toBeVisible();
      await expect(page.getByText(/Backend API is offline or unreachable/i)).toHaveCount(0);

      await page.getByRole("button", { name: "New Project", exact: true }).click();
      await page.locator("#project-name").fill("Neon Diner Noir");
      await page.locator("#project-description").fill("Rain-slicked midnight diner continuity sequence.");
      await page.getByRole("button", { name: "Create Project", exact: true }).click();

      const projectCard = page.locator("article").filter({ hasText: "Neon Diner Noir" });
      await expect(projectCard).toBeVisible();
      await saveFullScreenshot(page, path.join(SCREENSHOT_DIR, "e2e-home.png"));

      await projectCard.getByRole("link", { name: "Storyboard", exact: true }).click();
      await page.waitForURL(/\/projects\/[0-9a-f-]+$/);
      const projectId = page.url().split("/").pop()!;

      await page.getByRole("link", { name: "Characters", exact: true }).click();
      await page.waitForURL(/\/characters$/);
      await expect(page.getByRole("heading", { name: "Character Bank" })).toBeVisible();

      for (const [name, tokens, file, rgb] of [
        ["Maya Chen", "woman in yellow rain jacket, dark bob haircut", "maya_ref.png", [220, 120, 40] as [number, number, number]],
        ["Temp Extra", "man in trench coat, fedora", "extra_ref.png", [60, 150, 210] as [number, number, number]],
      ] as const) {
        await page.locator("#character-name").fill(name);
        await page.locator("#character-prompt-tokens").fill(tokens);
        await page.locator("#character-images").setInputFiles({ name: file, mimeType: "image/png", buffer: createValidPngBuffer(96, 96, rgb) });
        await page.getByRole("button", { name: "Create Character", exact: true }).click();
        await expectImageLoaded(page.locator(`img[alt="${name} reference 1"]`));
      }

      await saveFullScreenshot(page, path.join(SCREENSHOT_DIR, "e2e-characters.png"));
      await page.getByRole("button", { name: "Delete character Temp Extra", exact: true }).click();
      await expect(page.getByText("Temp Extra")).toHaveCount(0);
      await page.reload();
      await expect(page.locator('img[alt="Maya Chen reference 1"]')).toBeVisible();
      await expect(page.getByText("Temp Extra")).toHaveCount(0);

      await page.getByRole("link", { name: "Locations", exact: true }).click();
      await page.waitForURL(/\/locations$/);
      await expect(page.getByRole("heading", { name: "Location Anchors" })).toBeVisible();

      for (const [name, tokens, file, rgb] of [
        ["Rainy Neon Diner", "retro midnight diner, wet window reflections, neon sign glow", "diner_anchor.png", [25, 90, 110] as [number, number, number]],
        ["Temp Alley", "narrow brick alleyway, sodium streetlamp", "alley_anchor.png", [130, 50, 90] as [number, number, number]],
      ] as const) {
        await page.locator("#location-name").fill(name);
        await page.locator("#location-prompt-tokens").fill(tokens);
        await page.locator("#location-anchor-image").setInputFiles({ name: file, mimeType: "image/png", buffer: createValidPngBuffer(96, 96, rgb) });
        await page.getByRole("button", { name: "Create Location", exact: true }).click();
        await expectImageLoaded(page.locator(`img[alt="${name} anchor"]`));
      }

      await expect(page.getByText(/Studio running in degraded mode: ComfyUI offline/i)).toBeVisible();
      await saveFullScreenshot(page, path.join(SCREENSHOT_DIR, "e2e-locations.png"));
      await page.getByRole("button", { name: "Delete location Temp Alley", exact: true }).click();
      await expect(page.getByText("Temp Alley")).toHaveCount(0);
      await page.reload();
      await expect(page.locator('img[alt="Rainy Neon Diner anchor"]')).toBeVisible();
      await expect(page.getByText("Temp Alley")).toHaveCount(0);

      await page.goto(`/projects/${projectId}`);
      await expect(page.getByRole("heading", { name: "Neon Diner Noir" })).toBeVisible();
      await page.locator("#new-shot-prompt").fill("Medium shot of Maya Chen seated at the corner diner booth");
      await page.locator("#new-shot-negative-prompt").fill("blurry, watermark, distorted hands");
      await page.locator("#new-shot-character").selectOption({ label: "Maya Chen" });
      await page.locator("#new-shot-location").selectOption({ label: "Rainy Neon Diner" });
      await page.locator("#new-shot-camera").selectOption("dolly_in");
      await page.getByRole("button", { name: "Add Shot", exact: true }).click();

      const shot1 = page.locator('article[aria-label="Shot 1"]');
      await expect(shot1).toBeVisible();
      await expect(shot1.getByText("Draft", { exact: true })).toBeVisible();
      await expect(shot1.getByRole("button", { name: "Animate", exact: true })).toBeDisabled();

      await shot1.getByLabel("Prompt", { exact: true }).fill("Close-up of Maya Chen looking out the rain-streaked diner window");
      const shot1Save = shot1.getByRole("button", { name: "Save Changes", exact: true });
      await expect(shot1Save).toBeEnabled();
      await shot1Save.click();
      await expect(shot1Save).toBeDisabled();

      await shot1.getByRole("button", { name: "Duplicate shot", exact: true }).click();
      const shot2 = page.locator('article[aria-label="Shot 2"]');
      await expect(shot2).toBeVisible();
      await expect(shot2.getByRole("button", { name: "Animate", exact: true })).toBeDisabled();

      await shot2.getByLabel("Prompt", { exact: true }).fill("Wide establishing shot of the glowing neon diner counter");
      const shot2Save = shot2.getByRole("button", { name: "Save Changes", exact: true });
      await shot2Save.click();
      await expect(shot2Save).toBeDisabled();

      await shot2.getByRole("button", { name: "Move shot up", exact: true }).click();
      await expect(shot1.getByLabel("Prompt", { exact: true })).toHaveValue("Wide establishing shot of the glowing neon diner counter");
      await expect(shot2.getByLabel("Prompt", { exact: true })).toHaveValue("Close-up of Maya Chen looking out the rain-streaked diner window");

      await expect(page.getByText(/Studio running in degraded mode: ComfyUI offline/i)).toBeVisible();
      await saveFullScreenshot(page, path.join(SCREENSHOT_DIR, "e2e-storyboard.png"));

      await page.getByRole("link", { name: "Timeline & Export", exact: true }).click();
      await page.waitForURL(new RegExp(`/projects/${projectId}/timeline$`));
      const timelineCards = page.getByTestId("timeline-shot-card");
      await expect(timelineCards).toHaveCount(2);
      await expect(timelineCards.nth(0)).toContainText("Wide establishing shot of the glowing neon diner counter");
      await expect(timelineCards.nth(1)).toContainText("Close-up of Maya Chen looking out the rain-streaked diner window");
      await expect(page.getByRole("button", { name: "Export 1080p Film", exact: true })).toBeDisabled();
      await expect(page.getByText(/Studio running in degraded mode: ComfyUI offline/i)).toBeVisible();
      await saveFullScreenshot(page, path.join(SCREENSHOT_DIR, "e2e-timeline.png"));
    } finally {
      await context.close();
    }
  });
});
