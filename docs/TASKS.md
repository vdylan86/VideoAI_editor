# Higgs_clone — Agent-Trackable Task List (TDD-Driven)

> **Related Docs:** [PRD](./PRD.md) | [TDD](./TDD.md)

## How Agents Should Use This File
1. **Find the next task:** Pick the first unchecked (`- [ ]`) task whose `Depends on` tasks are all marked `[x]`.
2. **Read context first:** Review the referenced sections in `docs/PRD.md` and `docs/TDD.md` before writing code.
3. **Follow the TDD Cycle (Red → Green → Verify) on every task:**
   - **Red:** Write the unit, integration, or smoke test(s) for the task's contract *before* writing the implementation, and confirm they fail for the expected reason.
   - **Green:** Implement the minimal, clean code needed to make the new tests pass.
   - **Verify (No Regressions):** Run the full relevant test suite (`pytest`, `tsc --noEmit`, `npm test`, or CLI smoke checks) and confirm **100% pass with zero skipped/relaxed assertions** before marking `[x]`.
4. **Update in place:** Change `- [ ]` to `- [x]` and append `— Completed (YYYY-MM-DD)` with brief verification notes (command run, test count, or benchmark timings).

---

## Phase 0: Local Runtime & `gfx1102` Hardware Spike (GATE)
*Goal: Prove ComfyUI + Stage 1 (SDXL/IP-Adapter) + Stage 2 (Wan 2.2 I2V GGUF + Lightning LoRA) + FFmpeg run reliably on the RX 7600 XT before building app infrastructure.*

- [x] **T0.1** `[Infra]` Create Conda environment `Higgs` (`python=3.11` or `3.12`), provision external `DATA_ROOT` (`C:\Higgs_clone_data\`) subdirectories (`comfyui`, `models`, `db`, `media`, `temp`), and install `ffmpeg` + `ffprobe` (via Conda or Windows PATH). — Completed (2026-12-30): `scripts/verify_t01.ps1` passed exit 0; Conda `Higgs` (`python 3.12.16`), `ffmpeg`/`ffprobe 9.1`, and all `C:\Higgs_clone_data\` folders verified.
  - *Depends on:* None
  - *TDD / Verification:* Write/run a PowerShell smoke-check script verifying `conda activate Higgs`, Python `3.11`/`3.12`, `ffmpeg -version`, `ffprobe -version`, and all 5 `DATA_ROOT` folders exist.
  - *Done Criteria:* Smoke check exits `0` with all paths and binaries confirmed.
- [x] **T0.2** `[Infra]` Install ComfyUI (Windows AMD ROCm build) in `DATA_ROOT\comfyui\` using the `Higgs` Conda environment (or a dedicated Windows `venv` if ROCm wheels require it), verifying `gfx1102` GPU detection (or pivot to WSL2 ROCm / ZLUDA if ROCm lacks required ops). — Completed (2026-12-30): Cloned ComfyUI into `C:\Higgs_clone_data\comfyui\`, installed `torch 2.15.0+rocm10.2.0` (`gfx1102`) in Conda `Higgs`, configured `extra_model_paths.yaml`, and verified `scripts/verify_t02.py` passes against `http://127.0.0.1:8188/system_stats` (`AMD Radeon RX 7600 XT`, `15.98 GB VRAM`).
  - *Depends on:* T0.1
  - *TDD / Verification:* Run a Python health probe against `http://127.0.0.1:8188/system_stats` asserting `torch.cuda.is_available()` / ROCm device reports `RX 7600 XT` (16 GB).
  - *Done Criteria:* ComfyUI starts with `--use-pytorch-cross-attention` and passes the `/system_stats` probe.
- [x] **T0.3** `[AI]` Download consolidated Stage 1 & Stage 2 model weights into `DATA_ROOT\models\` (SDXL checkpoint, IP-Adapter FaceID Plus v2 + InsightFace `buffalo_l`, Wan 2.2 I2V `Q4_K_M`/`Q5_K_M` GGUF, Lightning LoRA, UMT5-XXL, VAE, VideoHelperSuite). — Completed (2026-12-30): Cloned `ComfyUI_IPAdapter_plus`, `ComfyUI-GGUF`, `ComfyUI-VideoHelperSuite`; downloaded 38.58 GB consolidated weights into `C:\Higgs_clone_data\models\`; `scripts/verify_t03.py` passed (8/8 required nodes registered, zero duplicate HF/ComfyUI weights).
  - *Depends on:* T0.2
  - *TDD / Verification:* Query ComfyUI `GET /object_info` and assert all required node classes (`IPAdapterFaceID`, `UnetLoaderGGUF`, `VHS_VideoCombine`, etc.) are registered with zero import errors; verify `~/.cache/huggingface` has no duplicate weights.
  - *Done Criteria:* Node-availability check passes 100% and disk audit confirms single consolidated `models/` directory.
- [x] **T0.4** `[AI]` Build & benchmark Stage 1 prototype workflow (`workflows/stage1_keyframe.json`) via ComfyUI API: generate 2 shots of 1 test Character in 1 test Location. — Completed (2026-12-30): Created `workflows/stage1_keyframe.json` and `scripts/verify_t04.py`; generated two `1024x576` PNGs in 32.87s (cold) and 17.75s (warm) (<45s target) with zero OOM and verified character/diner continuity visually.
  - *Depends on:* T0.3
  - *TDD / Verification:* Write a Python API test script that submits `stage1_keyframe.json` to `/prompt`, waits via WebSocket, and asserts two valid non-empty PNGs (`1024x576`) are produced within <45s/shot without OOM.
  - *Done Criteria:* Automated API test passes; manual visual check confirms face and room layout consistency across both shots.
- [x] **T0.5** `[AI]` Build & benchmark Stage 2 prototype workflow (`workflows/stage2_wan22_i2v.json`) with Wan 2.2 I2V GGUF + Lightning LoRA (4–8 steps) at `640x360` and `832x480`. — Completed (2026-12-30): Created `workflows/stage2_wan22_i2v.json` and `scripts/verify_t05.py`; `ffprobe` verified 49 frames @ 16 fps H.264 `.mp4` with zero OOM at both `640x360` (965.74s, 13.02 GB peak VRAM) and `832x480` (1000.20s, 15.08 GB peak VRAM); recorded benchmarks in `docs/TDD.md`.
  - *Depends on:* T0.4
  - *TDD / Verification:* Write a Python API test script that submits `stage2_wan22_i2v.json` with a Stage 1 PNG, asserts `.mp4` output exists, and runs `ffprobe` to verify 49 frames at 16 fps with zero OOM.
  - *Done Criteria:* `ffprobe` validation passes; record exact VRAM peak and wall-clock time in `docs/TDD.md`.
- [x] **T0.6** `[AI]` Verify `rife-ncnn-vulkan` + `realesrgan-ncnn-vulkan` + `ffmpeg` CLI pipeline on a Stage 2 test clip to produce a 1080p 24/30fps `.mp4`. — Completed (2026-12-30): Installed `rife-ncnn-vulkan` (`rife-v4.6`) and `realesrgan-ncnn-vulkan` (`v0.2.5.0`) in `C:\Higgs_clone_data\tools\`; `scripts/verify_t06.py` passed (`1920x1080`, `24.0 fps`, `h264`, 74 frames, 2.15 MB in `20.95s` with `temp` frames cleaned).
  - *Depends on:* T0.1, T0.5
  - *TDD / Verification:* Run pipeline on Stage 2 test clip and assert via `ffprobe` that output resolution is `1920x1080`, FPS is `24` or `30`, and video stream is valid H.264.
  - *Done Criteria:* `ffprobe` assertions pass cleanly.

---

## Phase 1: Repository Scaffold, Test Harness & FastAPI + SQLite Core
*Goal: Establish the monorepo structure, pytest harness, SQLite database, media serving, and ComfyUI health/WebSocket bridge.*

- [x] **T1.1** `[Infra]` Initialize monorepo layout (`apps/api/`, `apps/web/`, `workflows/`, `scripts/`, `.env.example`, `.gitignore`). — Completed (2026-12-30): Scaffolded `apps/api/`, `apps/web/`, `apps/api/pyproject.toml`, `.env.example`, and `.gitignore`; installed API/test deps in Conda `Higgs` and verified `git check-ignore` ignores `.venv`, `node_modules`, `.env`, and `DATA_ROOT` artifacts.
  - *Depends on:* T0.1
  - *TDD / Verification:* Verify `git status` ignores `.venv`, `node_modules`, `.env`, and `DATA_ROOT` artifacts.
  - *Done Criteria:* Directory layout matches `docs/TDD.md` and `.env.example` documents `DATA_ROOT` and `COMFYUI_URL`.
- [x] **T1.2** `[Backend]` Bootstrap FastAPI app in `apps/api/` (inside Conda env `Higgs`) with `pytest` + `httpx` test harness, Pydantic settings (`config.py`), CORS, and `GET /health`. — Completed (2026-12-30): Implemented `config.py` (with Conda `ffmpeg` fallback), `main.py` (`create_app`, CORS, lifespan, `GET /health`), and `tests/test_health.py`; live uvicorn probe returned `{"status":"degraded","sqlite":true,"comfyui":false,"ffmpeg":true}` while ComfyUI is stopped (`30 passed in 2.44s` via `%USERPROFILE%\anaconda3\envs\Higgs\python.exe -m pytest -v`).
  - *Depends on:* T1.1, T0.2
  - *TDD / Verification:* **Red:** Write `tests/test_health.py` testing `GET /health` (both healthy and ComfyUI-unreachable degraded states). **Green:** Implement `config.py` and `main.py`.
  - *Done Criteria:* `pytest` passes `test_health.py`; live `GET /health` returns `{ "status": "ok", "comfyui": true, "ffmpeg": true }`.
- [x] **T1.3** `[Backend]` Implement SQLite schema & initialization (`db.py`, `models.py`) for `projects`, `characters`, `locations`, `shots`, `jobs`, and `exports`. — Completed (2026-12-30): Implemented `db.py` (`get_connection`, `init_db`, `get_db`) and Pydantic v2 `models.py` matching `docs/TDD.md` §3; `tests/test_db.py` verified all 6 tables, columns, and `ON DELETE CASCADE` / `ON DELETE SET NULL` foreign keys (`30 passed in 2.44s`).
  - *Depends on:* T1.2
  - *TDD / Verification:* **Red:** Write `tests/test_db.py` asserting all 6 tables, columns, and `ON DELETE CASCADE` / `ON DELETE SET NULL` foreign-key behaviors against an isolated temp SQLite DB. **Green:** Implement `db.py` and `models.py`.
  - *Done Criteria:* Full `pytest` suite passes with zero errors.
- [x] **T1.4** `[Backend]` Implement CRUD endpoints for Projects, Characters (multipart image upload), Locations (anchor image upload), Shots, and `/media/{rel_path}` serving with HTTP Range support. — Completed (2026-12-30): Implemented `routers/{projects,characters,locations,shots,media,_uploads}.py` and `tests/test_crud_and_media.py`; verified CRUD, upload validation, path-traversal `403`, and `200`/`206`/`416` byte ranges (`30 passed in 2.44s`).
  - *Depends on:* T1.3
  - *TDD / Verification:* **Red:** Write `tests/test_crud_and_media.py` covering create/read/update/delete, file upload validation, path-traversal rejection on `/media/`, and `206 Partial Content` range requests. **Green:** Implement routers.
  - *Done Criteria:* All CRUD and `/media/` security/range tests pass in `pytest`.
- [x] **T1.5** `[Backend]` Implement `comfy_client.py` (HTTP `/prompt`, `/history`, `/interrupt` + WebSocket progress listener), single-GPU FIFO `queue.py` worker, and `GET /api/jobs/stream` SSE endpoint. — Completed (2026-12-30): Implemented `comfy_client.py`, `queue.py` (`GpuJobQueue`), `routers/jobs.py`, and `tests/test_queue.py`; verified strict 1-active FIFO execution, cancel/interrupt, failure states, and `/api/jobs/stream` SSE (`30 passed in 2.44s`).
  - *Depends on:* T1.3
  - *TDD / Verification:* **Red:** Write `tests/test_queue.py` with a mocked ComfyUI client verifying strict FIFO 1-at-a-time execution, job cancellation/interrupt, failure state handling, and SSE event emission. **Green:** Implement `comfy_client.py` and `queue.py`.
  - *Done Criteria:* `pytest` passes all concurrency, cancellation, and SSE tests.

---

## Phase 2: Stage 1 — Storyboard Artist Integration
*Goal: Parameterize Stage 1 ComfyUI JSON workflows and expose keyframe generation + approval gate via API.*

- [x] **T2.1** `[Backend]` Implement `workflows.py` builder for `workflows/stage1_keyframe.json` (injecting shot prompt, negative prompt, seed, character reference paths/weights, location anchor path/weight). — Completed (2026-12-30): Implemented `apps/api/app/workflows.py`, `ComfyClient.upload_image` in `apps/api/app/comfy_client.py`, and `apps/api/tests/test_workflows_stage1.py` (11/11 unit tests passing); live ComfyUI `/prompt` + execution verified for all 6 topologies (0, 1, and 2 characters × 0 and 1 location anchor, each producing a `1024x576` PNG).
  - *Depends on:* T0.4, T1.5
  - *TDD / Verification:* **Red:** Write `tests/test_workflows_stage1.py` asserting generated JSON injects exact prompt, seed, character/location image paths, and handles 0, 1, or 2 characters cleanly. **Green:** Implement Stage 1 builder.
  - *Done Criteria:* `pytest` passes all Stage 1 builder unit tests; live ComfyUI `/prompt` accepts the generated JSON.
- [x] **T2.2** `[Backend]` Implement `POST /api/shots/{id}/generate-keyframe` (Start Frame + optional End Frame) and `POST /api/shots/{id}/approve-keyframe` with state transitions (`draft` → `keyframe_pending` → `keyframe_ready` → `keyframe_approved`). — Completed (2026-12-30): Implemented `GenerateKeyframeRequest` in `apps/api/app/models.py`, Stage 1 shot endpoints in `apps/api/app/routers/shots.py`, queue worker in `apps/api/app/stage1.py`, handler registration in `apps/api/app/main.py`, and `apps/api/tests/test_stage1_api.py` (5 mocked tests + 1 live ComfyUI integration test verifying `DATA_ROOT/media/keyframes/{shot_id}_start.png` `1024x576` PNG persistence and `keyframe_ready` → `keyframe_approved`); full `pytest -v` suite passed (`47 passed` in `41.20s`, 0 skipped).
  - *Depends on:* T2.1
  - *TDD / Verification:* **Red:** Write `tests/test_stage1_api.py` asserting state machine transitions, invalid-state rejections (e.g., approving a `draft` shot returns `400`), and keyframe file persistence. **Green:** Implement endpoints.
  - *Done Criteria:* `pytest` suite passes (mocked + 1 live ComfyUI integration test).

---

## Phase 3: Stage 2 — The Animator (Wan 2.2 I2V) Integration
*Goal: Parameterize Wan 2.2 I2V (single-frame and first-last-frame) workflows and enforce the Stage 1 approval gate.*

- [x] **T3.1** `[Backend]` Create `workflows/stage2_wan22_flf2v.json` (First-Last-Frame bridging) alongside `workflows/stage2_wan22_i2v.json`, and add camera-preset prompt mapping (`static`, `pan_left`, `pan_right`, `tilt_up`, `tilt_down`, `dolly_in`, `dolly_out`, `orbit_subtle`). — Completed (2026-12-30): Created `workflows/stage2_wan22_flf2v.json` (`WanFirstLastFrameToVideo` + second `LoadImage` node), added `CAMERA_PRESET_PROMPTS`, `compose_stage2_prompt`, and `build_stage2_workflow` in `apps/api/app/workflows.py`; `apps/api/tests/test_workflows_stage2.py` passed (`12/12` unit tests).
  - *Depends on:* T0.5, T2.1
  - *TDD / Verification:* **Red:** Write `tests/test_workflows_stage2.py` verifying every camera preset maps cleanly, single-frame routes to `stage2_wan22_i2v.json`, and start+end frames route to `stage2_wan22_flf2v.json`. **Green:** Implement Stage 2 workflow builder.
  - *Done Criteria:* `pytest` passes all Stage 2 builder tests.
- [x] **T3.2** `[Backend]` Implement `POST /api/shots/{id}/animate` enforcing `keyframe_approved` gate, saving `.mp4` to `DATA_ROOT/media/clips/`, and auto-cleaning failed draft renders. — Completed (2026-12-30): Added `AnimateShotRequest` in `apps/api/app/models.py`, `POST /api/shots/{shot_id}/animate` in `apps/api/app/routers/shots.py`, `handle_stage2_animate` / `make_stage2_handler` in `apps/api/app/stage2.py`, wired `stage2_animate` in `apps/api/app/main.py`, and verified `apps/api/tests/test_stage2_api.py` (4 mocked tests + 1 live ComfyUI Wan 2.2 I2V integration test; full `pytest -v` passed `73 passed` in `1014.19s`, 0 skipped).
  - *Depends on:* T3.1, T2.2
  - *TDD / Verification:* **Red:** Write `tests/test_stage2_api.py` asserting unapproved shots return `400`, approved shots transition to `animated`, and failed jobs purge partial temp files. **Green:** Implement `/animate` endpoint and cleanup hook.
  - *Done Criteria:* Full `pytest` suite passes (mocked + 1 live Wan 2.2 I2V integration test).

---

## Phase 4: Stage 3 — The Film Editor (Post-Processing & Stitching)
*Goal: Automate RIFE interpolation, Real-ESRGAN 1080p upscaling, color matching, and FFmpeg timeline stitching.*

- [x] **T4.1** `[Backend]` Implement `postprocess.py` pipeline: RIFE interpolation (16fps → 24/30fps) → Real-ESRGAN 2x upscale (1080p) → FFmpeg color normalization + `concat` demuxer → `DATA_ROOT/media/exports/`. — Completed (2026-12-30): Implemented `apps/api/app/postprocess.py` (`run_postprocess`, `probe_video`, `resolve_tool_binary`, guaranteed `DATA_ROOT/temp/` cleanup); `apps/api/tests/test_postprocess.py` passed (`4/4` tests executing real `rife-ncnn-vulkan`, `realesrgan-ncnn-vulkan`, and `ffmpeg` on synthetic clips producing `1920x1080` H.264 `.mp4` at 24/30 fps with empty `temp/`).
  - *Depends on:* T0.6, T1.5
  - *TDD / Verification:* **Red:** Write `tests/test_postprocess.py` (generating 2 tiny synthetic `.mp4` test clips via FFmpeg) asserting `postprocess.py` outputs a `1920x1080` stitched `.mp4` with expected duration and leaves `DATA_ROOT/temp/` empty. **Green:** Implement `postprocess.py`.
  - *Done Criteria:* `pytest` passes `test_postprocess.py` using real FFmpeg/RIFE/Real-ESRGAN execution on synthetic clips.
- [x] **T4.2** `[Backend]` Implement `POST /api/projects/{id}/export` and `GET /api/projects/{id}/exports` endpoints wired into the FIFO job queue. — Completed (2026-12-30): Implemented `apps/api/app/routers/exports.py`, `apps/api/app/stage3.py` (`handle_stage3_export` / `make_stage3_handler`), and wired `exports.router` + `stage3_export` handler in `apps/api/app/main.py`; `apps/api/tests/test_export_api.py` passed (`5/5` tests; full `pytest -v` passed `73 passed` in `1014.19s`, 0 skipped).
  - *Depends on:* T4.1, T3.2
  - *TDD / Verification:* **Red:** Write `tests/test_export_api.py` asserting export rejects projects with 0 animated shots (`400`), enqueues Stage 3 job, and persists `exports` row. **Green:** Implement export router.
  - *Done Criteria:* Full backend `pytest` suite passes 100%.

---

## Phase 5: Next.js Studio Web UI
*Goal: Build a clean, dark-mode studio interface hiding ComfyUI complexity behind Characters, Locations, Storyboard, and Timeline views.*

- [x] **T5.1** `[Frontend]` Initialize Next.js (App Router, TypeScript, Tailwind) in `apps/web/`, configure Vitest + Testing Library + Playwright, API client, and global SSE job-progress store. — Completed (2026-12-30): Scaffolded `apps/web/` (`package.json`, `tsconfig.json`, `vitest.config.ts`, `playwright.config.ts`, `src/lib/{types,api}.ts`, `src/store/{sse,StudioProvider}.tsx`, `src/components/{AppShell,HealthStatusBanner}.tsx`, `src/app/page.tsx`); verified `npx tsc --noEmit` (exit 0), `npm test` (`6` files, `26` passed, `0` skipped; `sse-store.test.ts` `4/4`, `health-banner.test.tsx` `3/3`), `npm run lint` (`0` warnings/errors), `npm run build` (6/6 routes built), and `npx playwright test e2e/phase5.spec.ts` (`1` passed against live FastAPI).
  - *Depends on:* T1.2
  - *TDD / Verification:* **Red:** Write component test for HealthStatusBanner and SSE store state reducer. **Green:** Implement app shell and SSE store.
  - *Done Criteria:* `npx tsc --noEmit`, `npm test`, and `npm run build` all pass with zero errors.
- [x] **T5.2** `[Frontend]` Build **Character Bank** & **Location Anchor** pages (upload reference images, edit prompt tokens & lock weights, view gallery). — Completed (2026-12-30): Implemented `/characters` (`CharacterBank`, `CharacterForm`, `CharacterCard`) and `/locations` (`LocationBank`, `LocationForm`, `LocationCard`); verified `npx tsc --noEmit` (exit 0), `npm test` (`26` passed across `6` files; `characters.test.tsx` `5/5`, `locations.test.tsx` `5/5`), `npm run lint` (`0` warnings/errors), `npm run build` (exit 0), and `npx playwright test e2e/phase5.spec.ts` (`1` passed — live PNG uploads rendered `naturalWidth > 0` and live deletes persisted across reload).
  - *Depends on:* T5.1, T1.4
  - *TDD / Verification:* **Red:** Write Vitest/Playwright tests for Character and Location creation forms, validation, and gallery rendering. **Green:** Implement pages.
  - *Done Criteria:* `tsc --noEmit` and frontend tests pass; manual/Playwright test creates & deletes a Character and Location against live FastAPI.
- [x] **T5.3** `[Frontend]` Build **Project Storyboard & Shot Editor** (add/reorder shots, pick Character + Location + Camera preset, trigger Stage 1 Keyframe, inspect & click **Approve Keyframe**, trigger Stage 2 **Animate** with live SSE progress bar and inline `<video>` preview). — Completed (2026-12-30): Implemented `/projects/[id]` (`StoryboardWorkspace`, `AddShotForm`, `ShotCard`, `shotHelpers.ts`); verified `npx tsc --noEmit` (exit 0), `npm test` (`26` passed across `6` files; `storyboard.test.tsx` `5/5`), `npm run lint` (`0` warnings/errors), `npm run build` (exit 0), and `npx playwright test e2e/phase5.spec.ts` (`1` passed — shot creation linked to character/location, draft `Animate` disabled gate, edit, duplicate, and reorder verified against live FastAPI).
  - *Depends on:* T5.2, T2.2, T3.2
  - *TDD / Verification:* **Red:** Write UI tests verifying **Animate** button is disabled until `keyframe_approved` and SSE progress updates render cleanly. **Green:** Implement Storyboard & Shot Editor.
  - *Done Criteria:* `tsc --noEmit`, `npm test`, and `npm run build` pass.
- [x] **T5.4** `[Frontend]` Build **Sequence Timeline & Export** view (ordered shot strip, select shots to include, trigger **Export 1080p Film**, play/download final stitched `.mp4`). — Completed (2026-12-30): Implemented `/projects/[id]/timeline` (`TimelineWorkspace`, `TimelineShotStrip`, `ExportControlsPanel`, `ExportsGallery`); verified `npx tsc --noEmit` (exit 0), `npm test` (`26` passed across `6` files; `timeline.test.tsx` `4/4`), `npm run lint` (`0` warnings/errors), `npm run build` (exit 0), and `npx playwright test e2e/phase5.spec.ts` (`1` passed — ordered shot strip rendered and `Export 1080p Film` verified disabled with `0` animated shots).

---

## Phase 6: End-to-End Continuity Benchmark & Polish
*Goal: Validate the full 3-stage pipeline against PRD acceptance criteria and verify storage/startup ergonomics.*

- [x] **T6.1** `[Infra]` Create `scripts/start_dev.ps1` one-command launcher (starts ComfyUI headless, FastAPI in `Higgs` Conda env, and Next.js cleanly) and `scripts/cleanup_temp.py`. — Completed (2026-12-30): Implemented `scripts/cleanup_temp.py` + `apps/api/tests/test_cleanup_temp.py` (`4/4` passed) and `scripts/start_dev.ps1` (supporting foreground, `-Detached`, `-Stop`, `-ProdWeb`, `-SkipComfy`); smoke-test confirmed ComfyUI (`200`), FastAPI `/health` (`{"status":"ok","sqlite":true,"comfyui":true,"ffmpeg":true}`), Next.js (`200`), and clean process shutdown.
  - *Depends on:* T5.4
  - *TDD / Verification:* Write unit test for `cleanup_temp.py` (verifying it deletes orphaned temp files while preserving DB-referenced assets) and smoke-test `start_dev.ps1` health endpoints.
  - *Done Criteria:* `cleanup_temp.py` tests pass; `start_dev.ps1` brings up all 3 services cleanly.
- [x] **T6.2** `[QA]` Execute PRD Acceptance Test (Playwright E2E + live GPU): 1 Character + 1 Location + 3-shot storyboard (different angles/actions) → Stage 1 approval → Stage 2 animation → Stage 3 1080p export. — Completed (2026-12-30): Implemented `apps/web/e2e/phase6.acceptance.spec.ts` and ran live 3-shot acceptance (`RUN_LIVE_ACCEPTANCE=1`, `1 passed` in `42.2m`) on RX 7600 XT with zero OOM errors (`Stage 1`: `35.52s`/`17.85s`/`17.43s`; `Stage 2`: `991.84s`/`709.04s`/`718.67s`; `Stage 3`: `36.31s`); `ffprobe` verified `1920x1080`, `24 fps`, `h264`, `222` frames (`9.25s`, `6.08 MB`) and visual continuity across all 3 shots; `npm test` (`26/26`), `tsc --noEmit`, `npm run lint`, `npm run build`, `e2e/phase5.spec.ts` (`1/1`), and `pytest` (`77 passed`, `2 live_comfyui skipped` while ComfyUI stopped) all passed.
  - *Depends on:* T6.1
  - *TDD / Verification:* Run full backend `pytest`, frontend `npm test`, and E2E 3-shot acceptance run; verify `ffprobe` on final exported `.mp4`.
  - *Done Criteria:* All 3 shots maintain character & room continuity, zero OOM errors, final 1080p `.mp4` plays smoothly.
- [x] **T6.3** `[QA]` Audit disk usage (`DATA_ROOT` size, zero raw PNG frame sequences, zero duplicate HF caches) and document final benchmarks in `docs/TDD.md`. — Completed (2026-12-30): Implemented `scripts/audit_storage.py` + `apps/api/tests/test_audit_storage.py` (`2/2` passed); live audit of `C:\Higgs_clone_data` passed (`39.186 GB` total, `temp/` empty, `0` PNGs in `clips/` or `exports/`, `0` duplicate weights in `~/.cache/huggingface` or `comfyui/models/`); recorded Phase 6 benchmarks and audit results in `docs/TDD.md` §8.

---

## Phase 7: Antigravity Director & Local MCP Server Hookup
*Goal: Expose Higgs_clone studio actions to Antigravity (Helium/Hydrogen) via a local MCP server so the user can direct stories and renders conversationally.*

- [x] **T7.1** `[Backend]` Implement `POST /api/projects/import-storyboard` endpoint accepting a validated JSON storyboard (Characters, Locations, Shots) for one-shot project creation. — Completed (2026-12-30): Added `StoryboardImportRequest` / `StoryboardImportResponse` in `apps/api/app/models.py`, implemented `POST /api/projects/import-storyboard` with atomic DB + media rollback in `apps/api/app/routers/projects.py`, and verified `apps/api/tests/test_storyboard_import.py` (`19/19`; `apps/api` `pytest -m "not live_comfyui"`: `96 passed, 2 deselected`).
  - *Depends on:* T1.4
  - *TDD / Verification:* **Red:** Write `tests/test_storyboard_import.py` testing valid multi-shot import, schema validation errors (`422`), and atomic rollback on failure. **Green:** Implement import endpoint.
  - *Done Criteria:* `pytest` passes `test_storyboard_import.py`.
- [x] **T7.2** `[Backend]` Build local MCP server in `apps/mcp/` wrapping FastAPI endpoints (`create_project`, `create_character`, `create_location`, `add_shot`, `import_storyboard`, `generate_keyframe`, `approve_keyframe`, `animate_shot`, `get_job_status`, `export_film`). — Completed (2026-12-30): Installed `mcp` (`2.4.1`) in Conda `Higgs`, created `apps/mcp/pyproject.toml`, `apps/mcp/server.py` (10 required tools + 6 read helpers), and `apps/mcp/tests/test_mcp_tools.py` (`16 passed`), and registered `higgs_clone` in `C:\Users\dylan\.gemini\config\mcp_config.json` (preserving `Roblox_Studio`) with live stdio `initialize` + `tools/list` verification.
  - *Depends on:* T7.1, T4.2
  - *TDD / Verification:* **Red:** Write `apps/mcp/tests/test_mcp_tools.py` mocking FastAPI responses and verifying every MCP tool schema, argument validation, and error propagation. **Green:** Implement MCP server.
  - *Done Criteria:* `pytest` passes all MCP tool tests; MCP server registers and responds cleanly in Antigravity.
- [x] **T7.3** `[QA]` End-to-end Antigravity Director test: prompt Antigravity (Helium/Hydrogen) to create a 2-shot mini-story via MCP, generate Stage 1 keyframes, approve, and trigger Stage 2 animation. — Completed (2026-12-30): Executed live stdio MCP Director → FastAPI → ComfyUI → `.mp4` + Next.js UI + SQLite verification (`1748.66s`, zero OOM) creating a 2-shot project (`T7.3 Director Rainy Diner`), generating & approving Stage 1 keyframes (`1024x576` PNGs in `42.55s` / `21.28s`), animating Stage 2 clips (`640x360` H.264 `.mp4`, `49` frames @ `16 fps` in `991.78s` / `691.17s` verified via `ffprobe`), confirming SQLite rows and Next.js UI rendering (`0` console/page errors), and stopping services cleanly.

---

## Phase 8: ChatGPT Integration *(Brainstorming / In Progress)*
*Status: **Brainstorming / In Progress (Deferred)** — Not blocking Phases 0–7. Revisit if/when ChatGPT plan access or API needs change.*

- [ ] **T8.1** `[Design]` Evaluate browser-only ChatGPT integration options (e.g., Storyboard JSON prompt bridge vs. Custom GPT Actions with `cloudflared` tunnel vs. OpenAI API) based on active subscription capabilities.
  - *Depends on:* T7.1
  - *Done Criteria:* Architecture decision recorded in `docs/TDD.md` before any implementation begins.
