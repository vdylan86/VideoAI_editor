# Higgs_clone — Product Requirements Document (PRD)

> **Version:** 1.0 (Initial Planning Baseline)  
> **Target Environment:** Local Windows 11 Workstation (Ryzen 7 5700X, 48 GB RAM, AMD RX 7600 XT 16 GB VRAM, ~309 GB free SSD)  
> **Related Docs:** [Technical Design Document](./TDD.md) | [Task List](./TASKS.md)

---

## 1. Executive Summary & Vision

**Higgs_clone** is a local-first AI video creation studio inspired by Higgsfield AI, purpose-built for **character continuity**, **background/location continuity**, and **simple, controllable camera motion** on consumer AMD hardware.

Rather than attempting a 1:1 clone of Higgsfield's 60+ proprietary cloud motion presets (FPV dives, Snorricam, etc.), Higgs_clone solves the hardest problem in local AI filmmaking: **keeping the same character and the same room looking identical across multiple cuts and camera angles**, while hiding ComfyUI node-graph complexity behind a clean web studio UI.

---

## 2. Core Priorities (Ranked)

1. **Character Continuity (P0 — Highest):** Characters generated from 1–5 reference images must retain consistent facial identity, hair, and outfit across multiple shots and scenes without identity drift or morphing.
2. **Background & Location Continuity (P0 — Highest):** Locations, room geometry, props, and lighting must remain consistent across cuts and camera angles within a scene.
3. **Smooth Animation & Simple Camera Control (P1):** Natural, artifact-free motion with simple camera movements (static, pan left/right, tilt up/down, subtle dolly/orbit).
4. **Local Execution & Storage Hygiene (P1):** Runs 100% locally on the user's Windows 11 PC with a lean single-model-family footprint (~45–65 GB total) and automatic cleanup of failed/intermediate renders.

---

## 3. Target Hardware & Constraints

| Component | Specification | Design Implication |
| :--- | :--- | :--- |
| **OS** | Windows 11 (Local storage, OneDrive unactivated) | Native Windows runtime preferred; isolated Python venvs (`3.11`/`3.12`). |
| **CPU** | AMD Ryzen 7 5700X (8-Core, 3.40 GHz) | Sufficient for orchestration, FFmpeg, and preprocessing. |
| **System RAM** | 48.0 GB | Key asset for sequential model layer & text-encoder offloading. |
| **GPU** | AMD Radeon RX 7600 XT (16 GB VRAM, RDNA 3 / `gfx1102`) | 16 GB clears OOM for quantized GGUF models; 128-bit bus (~288 GB/s) makes step count & base resolution the main latency levers. |
| **Free Storage** | ~309 GB free on internal SSD | Maintain lean ~45–65 GB footprint; output `.mp4` directly (no raw PNG sequences). |

---

## 4. Core User Workflow (3-Stage Decoupled Pipeline)

Generating character identity, room layout, and 80+ video frames simultaneously from text alone is slow and prone to drift on a 16 GB GPU. Higgs_clone **decouples continuity from motion** via a two-gate user workflow:

1. **Setup Assets:** User creates **Characters** (reference photos + traits) and **Locations** (scene anchor image + lighting/atmosphere notes).
2. **Build Storyboard (Stage 1 — Storyboard Artist):** For each shot, user picks Character(s), Location, Shot Prompt, and Camera Movement, then generates **Start Frame** (and optional **End Frame**) still images (~15–30s each).
3. **Approve Keyframe Gate:** User inspects and iterates on the still keyframes until character & background continuity are locked—**before** committing GPU minutes to video.
4. **Animate Shot (Stage 2 — The Animator):** Approved keyframe(s) are animated via **Wan 2.2 I2V (GGUF)** + **Lightning LoRA** (4–8 steps) at modest base resolution (`640x360` or `832x480` @ ~16 fps).
5. **Post-Process & Stitch (Stage 3 — The Film Editor):** Approved shots are interpolated (**RIFE** → 24/30 fps), upscaled (**Real-ESRGAN** → 1080p), color-matched, and stitched into a single continuous `.mp4` via **FFmpeg**.

---

## 5. Functional Requirements

### FR-1: Project & Workspace Management
- Users can create, open, and delete **Projects** (each project groups its own storyboard shots and final exports, while optionally reusing global Characters and Locations).
- All project metadata persists locally in SQLite.

### FR-2: Character Bank
- Users can create a **Character** with:
  - Name and description/outfit prompt tokens.
  - 1 to 5 reference images (portrait + optional full-body/outfit shots).
  - Default identity-lock strength slider (e.g., `0.5`–`1.0`).
- Characters can be reused across any shot or project.

### FR-3: Location / Scene Anchor Bank
- Users can create a **Location** with:
  - Name, lighting/mood description, and 1 primary **Scene Anchor** reference image (uploaded or generated).
  - Optional secondary angle reference images.
- Locations lock background architecture, color palette, and lighting across cuts.

### FR-4: Storyboard & Shot Editor
- Users can add, reorder, duplicate, and delete **Shots** in a project storyboard.
- Each Shot configures:
  - Shot prompt (action, framing, expression).
  - Negative prompt (optional, with sensible defaults).
  - Linked Character(s) (0, 1, or 2) and linked Location (0 or 1).
  - Camera preset: `static`, `pan_left`, `pan_right`, `tilt_up`, `tilt_down`, `dolly_in`, `dolly_out`, `orbit_subtle`.
  - Duration / frame count preset (e.g., `3s` / ~49 frames or `5s` / ~81 frames at 16 fps).
  - Seed (fixed or randomized for reproducibility).

### FR-5: Keyframe Generation & Approval Gate (Stage 1)
- Users trigger **Generate Keyframe** for a shot to produce the **Start Frame** (and optionally an **End Frame** when using Start+End frame bridging for pans/rotations).
- Users can regenerate with adjusted seed/prompt/weights until satisfied, then click **Approve Keyframe** to unlock Stage 2 animation.

### FR-6: Video Animation (Stage 2)
- Users trigger **Animate Shot** on an approved keyframe.
- System runs Wan 2.2 I2V GGUF + Lightning LoRA and produces a preview `.mp4` clip.
- Users can preview the clip inline in the storyboard and either accept it or tweak motion/seed and re-run.

### FR-7: Sequence Timeline & Final Export (Stage 3)
- Users view all animated shots in sequence order, toggle inclusion, and trigger **Export Final Film**.
- System runs Stage 3 pipeline:
  - RIFE frame interpolation (16 fps → 24/30 fps).
  - Real-ESRGAN upscaling to 1080p HD.
  - FFmpeg color/exposure normalization across cuts and concatenation into a single `.mp4`.

### FR-8: Single-GPU Job Queue & Progress
- Jobs are queued FIFO (never running two heavy diffusion models concurrently on the 16 GB GPU).
- UI displays real-time job status (`queued`, `running`, `completed`, `failed`), current step/percentage, and allows cancelling queued jobs or retrying failed ones.

### FR-9: Antigravity Director & Local MCP Hookup (Phase 7)
- `Higgs_clone` exposes its project, character, location, storyboard, keyframe, animation, and export actions over a **local MCP server** (and a `POST /api/projects/import-storyboard` JSON endpoint).
- Users can direct stories in natural language inside **Antigravity** (Helium or Hydrogen), letting the agent build shots, trigger Stage 1/2/3 renders, and return keyframes/exports for review without manual UI clicking.

### FR-10: ChatGPT Integration (Phase 8 — Brainstorming / In Progress)
- *Deferred / Brainstorming:* Future optional support for external ChatGPT workflows (e.g., Storyboard JSON bridge or Custom GPT Actions if plan access permits).

---

## 6. Non-Functional Requirements

- **NFR-1 (VRAM Safety):** Peak VRAM must stay within 16 GB via GGUF quantization (`Q4_K_M`/`Q5_K_M`) and sequential RAM offloading to the 48 GB system RAM.
- **NFR-2 (Storage Hygiene):** Total model + runtime footprint should remain within ~45–65 GB. No raw PNG frame sequences saved to disk; failed draft renders are auto-purged.
- **NFR-3 (Single-Model Discipline):** One primary Stage 1 image backbone (SDXL + IP-Adapter) and one primary Stage 2 video model (Wan 2.2 I2V GGUF).
- **NFR-4 (Offline/Local Operation):** After initial model/package download, 100% of generation, storage, and export runs offline with zero external API calls.

---

## 7. Non-Goals (Out of Scope for v1)

- 60+ complex 3D camera rigs (FPV dives, Snorricam, bullet-time).
- Dialogue lip-sync, TTS voiceover, or AI music generation.
- Cloud deployment, multi-user authentication, or remote GPU workers.
- Multi-model switching UI (e.g., running Hunyuan + LTX + CogVideoX side-by-side).

---

## 8. Acceptance Criteria (v1 Complete)

1. A user can create 1 Character (from a reference photo) and 1 Location (from a room reference photo).
2. A user can create a 3-shot storyboard featuring that Character in that Location from 3 different angles/actions, approve all 3 Stage 1 keyframes, and verify visual consistency of face, outfit, and room.
3. All 3 shots animate cleanly via Stage 2 (Wan 2.2 I2V GGUF) without OOM errors on the RX 7600 XT.
4. Stage 3 exports a single stitched 1080p, 24/30 fps `.mp4` combining all 3 shots with smooth motion and consistent color grading.
