# Higgs_clone — Technical Design Document (TDD)

> **Version:** 1.0 (Initial Architecture Baseline)  
> **Target Hardware:** Windows 11 · Ryzen 7 5700X · 48 GB RAM · AMD RX 7600 XT (16 GB VRAM, `gfx1102`)  
> **Related Docs:** [Product Requirements Document](./PRD.md) | [Task List](./TASKS.md)

---

## 1. System Architecture Overview

Higgs_clone uses a **3-tier local architecture** that separates the user-facing studio UI, the stateful job/workflow orchestrator, and the headless ComfyUI GPU execution engine:

```mermaid
flowchart TB
    UI["Web Studio UI (Next.js / React)<br/>Characters · Locations · Storyboard · Timeline"]
    API["Local Orchestrator (FastAPI / Python 3.11+)<br/>REST API · SSE Progress · Workflow Parameterizer · FIFO GPU Queue"]
    DB[("SQLite DB<br/>Projects, Characters, Locations, Shots, Jobs, Assets")]
    COMFY["ComfyUI Headless Server<br/>(Windows AMD ROCm / gfx1102, 48GB RAM Offload)"]
    S1["Stage 1: Storyboard Artist<br/>SDXL + IP-Adapter FaceID + Scene Anchor"]
    S2["Stage 2: The Animator<br/>Wan 2.2 I2V GGUF + Lightning LoRA"]
    S3["Stage 3: The Film Editor<br/>RIFE + Real-ESRGAN + FFmpeg"]
    STORE["Local Data & Weights Store (DATA_ROOT)<br/>models/ · media/ · exports/ · temp/"]

    UI <-->|HTTP REST + SSE| API
    API <--> DB
    API <-->|WebSocket + /prompt JSON| COMFY
    COMFY --> S1
    S1 -->|Approved Start/End Keyframes| S2
    S2 -->|Base Clip .mp4 16fps| S3
    S3 -->|1080p 24/30fps Stitched .mp4| STORE
    COMFY <-->|Single Consolidated Model Dir| STORE
```

### Key Architectural Decisions
1. **Decoupled `DATA_ROOT`:** Source code lives in `Higgs_clone/`, while ComfyUI, consolidated model weights (~45–65 GB), SQLite DB, and media renders live in a configurable `DATA_ROOT` (defaulting to `C:\Higgs_clone_data\`, configured via `.env`). This keeps Git repositories, IDE indexing, and Next.js file watchers fast and clean.
2. **Isolated Conda Environment (`Higgs`):** The workstation's global Python is `3.14.0`, which is incompatible with current PyTorch/ROCm/ComfyUI wheels. Use a dedicated **Conda environment named `Higgs`** (`python=3.11` or `3.12`) for the project (Conda also cleanly manages native dependencies like `ffmpeg`). If a specific Windows ROCm/ComfyUI build requires a plain Windows `venv`, isolate ComfyUI in its own `venv` while keeping the orchestrator in `Higgs`.
3. **Single-GPU FIFO Queue:** Because the RX 7600 XT has 16 GB VRAM, the orchestrator enforces a strict **1-active-GPU-job** queue so Stage 1, Stage 2, and Stage 3 never contend for VRAM.

---

## 2. Repository & Data Directory Structure

### Git Repository (`Higgs_clone/`)
```text
Higgs_clone/
├── docs/
│   ├── PRD.md                 # Product requirements
│   ├── TDD.md                 # This technical design document
│   └── TASKS.md               # Agent-trackable task checklist
├── apps/
│   ├── api/                   # FastAPI orchestrator
│   ├── mcp/                   # Local MCP server wrapping FastAPI for Antigravity Director (Phase 7)
│   │   ├── server.py
│   │   └── tests/
│   │   ├── app/
│   │   │   ├── main.py        # FastAPI entrypoint, CORS, SSE endpoints
│   │   │   ├── config.py      # Pydantic settings (.env, DATA_ROOT, ComfyUI URL)
│   │   │   ├── db.py          # SQLite connection & migrations
│   │   │   ├── models.py      # SQLAlchemy / Pydantic models
│   │   │   ├── queue.py       # Single-GPU FIFO async worker
│   │   │   ├── comfy_client.py# ComfyUI HTTP + WebSocket client
│   │   │   ├── workflows.py   # Parameterized JSON workflow builder
│   │   │   ├── postprocess.py # Stage 3: RIFE, Real-ESRGAN, FFmpeg stitcher
│   │   │   └── routers/       # projects, characters, locations, shots, jobs, exports
│   │   ├── pyproject.toml
│   │   └── (runs in Conda env `Higgs`, Python 3.11/3.12)
│   └── web/                   # Next.js (App Router + TypeScript + Tailwind)
│       ├── src/
│       └── package.json
├── workflows/                 # Version-controlled ComfyUI API JSON templates
│   ├── stage1_keyframe.json
│   ├── stage2_wan22_i2v.json
│   └── stage2_wan22_flf2v.json # First-Last-Frame bridge
├── scripts/
│   ├── start_comfy.ps1        # Launches ComfyUI headless with ROCm flags
│   ├── start_dev.ps1          # Launches ComfyUI + FastAPI + Next.js
│   ├── cleanup_temp.py        # Purges orphaned/failed draft artifacts
│   └── audit_storage.py       # Audits DATA_ROOT size and storage hygiene
├── .env.example
└── handoff.md
```

### External Data Store (`DATA_ROOT`, e.g., `C:\Higgs_clone_data\`)
```text
C:\Higgs_clone_data\
├── comfyui\                   # ComfyUI installation + custom_nodes (isolated venv)
├── models\                    # Single consolidated weights directory (no HF cache dupes)
│   ├── checkpoints\           # SDXL base checkpoint
│   ├── ipadapter\             # IP-Adapter FaceID Plus v2 & Scene models
│   ├── insightface\           # Buffalo_L for FaceID
│   ├── unet\                  # Wan 2.2 I2V GGUF (Q4_K_M / Q5_K_M)
│   ├── loras\                 # Wan 2.2 Lightning 4-8 step LoRA
│   ├── text_encoders\         # UMT5-XXL quantized encoder
│   ├── vae\                   # Wan 2.1/2.2 VAE + SDXL VAE
│   └── upscale_models\        # Real-ESRGAN x2/x4 + RIFE weights
├── db\
│   └── higgs_clone.db         # SQLite database
├── media\
│   ├── characters\            # Uploaded character reference images
│   ├── locations\             # Uploaded/generated location anchor images
│   ├── keyframes\             # Stage 1 approved start/end PNGs
│   ├── clips\                 # Stage 2 base .mp4 clips
│   └── exports\               # Stage 3 final 1080p stitched .mp4 files
└── temp\                      # Transient intermediates (auto-cleaned after job)
```

---

## 3. Database Schema (SQLite)

```sql
CREATE TABLE projects (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE characters (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    prompt_tokens TEXT NOT NULL,          -- e.g., "woman in red jacket, short black hair"
    face_weight REAL DEFAULT 0.85,        -- IP-Adapter FaceID strength
    reference_paths_json TEXT NOT NULL,   -- JSON array of relative paths in media/characters/
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE locations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    prompt_tokens TEXT NOT NULL,          -- e.g., "dimly lit cyberpunk diner, neon rain"
    scene_weight REAL DEFAULT 0.65,       -- Scene anchor IP-Adapter/ControlNet strength
    anchor_image_path TEXT NOT NULL,      -- Primary scene anchor image
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE shots (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    order_index INTEGER NOT NULL,
    prompt TEXT NOT NULL,
    negative_prompt TEXT DEFAULT '',
    character_id TEXT REFERENCES characters(id) ON DELETE SET NULL,
    location_id TEXT REFERENCES locations(id) ON DELETE SET NULL,
    camera_preset TEXT DEFAULT 'static',  -- static|pan_left|pan_right|tilt_up|tilt_down|dolly_in|dolly_out|orbit_subtle
    duration_sec INTEGER DEFAULT 3,       -- 3s (~49f) or 5s (~81f)
    seed INTEGER,
    status TEXT DEFAULT 'draft',          -- draft|keyframe_pending|keyframe_ready|keyframe_approved|animating|animated|failed
    start_frame_path TEXT,
    end_frame_path TEXT,                  -- Optional for First-Last-Frame bridging
    base_clip_path TEXT,                  -- Stage 2 output .mp4
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    shot_id TEXT REFERENCES shots(id) ON DELETE CASCADE,
    project_id TEXT REFERENCES projects(id) ON DELETE CASCADE,
    stage TEXT NOT NULL,                  -- stage1_keyframe|stage2_animate|stage3_export
    status TEXT NOT NULL,                 -- queued|running|completed|failed|cancelled
    progress REAL DEFAULT 0.0,            -- 0.0 to 1.0
    comfy_prompt_id TEXT,
    error_message TEXT,
    started_at TIMESTAMP,
    completed_at TIMESTAMP,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE exports (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    output_path TEXT NOT NULL,
    shot_ids_json TEXT NOT NULL,
    resolution TEXT DEFAULT '1920x1080',
    fps INTEGER DEFAULT 24,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 4. API Contract (FastAPI)

| Method & Path | Purpose |
| :--- | :--- |
| `GET /health` | Checks API, SQLite, FFmpeg, and ComfyUI `/system_stats` reachability. |
| `GET/POST /api/projects` | List or create projects. |
| `GET/PATCH/DELETE /api/projects/{id}` | Read, update, or delete a project and its shots. |
| `GET/POST /api/characters` | List or create a character (multipart upload for 1–5 reference images). |
| `DELETE /api/characters/{id}` | Delete character and clean up reference files. |
| `GET/POST /api/locations` | List or create a location (multipart upload for scene anchor image). |
| `DELETE /api/locations/{id}` | Delete location. |
| `POST /api/projects/{id}/shots` | Create a new shot in a project. |
| `PATCH /api/shots/{id}` | Update prompt, character/location links, camera preset, seed, or order. |
| `POST /api/shots/{id}/generate-keyframe` | Enqueue Stage 1 job (generates Start Frame + optional End Frame). |
| `POST /api/shots/{id}/approve-keyframe` | Marks shot `keyframe_approved`, unlocking Stage 2. |
| `POST /api/shots/{id}/animate` | Enqueue Stage 2 Wan 2.2 I2V job (requires `keyframe_approved`). |
| `POST /api/projects/{id}/export` | Enqueue Stage 3 RIFE + Real-ESRGAN + FFmpeg stitch job. |
| `GET /api/jobs` | List active/recent jobs. |
| `POST /api/jobs/{id}/cancel` | Cancel queued job or interrupt active ComfyUI prompt. |
| `GET /api/jobs/stream` | Server-Sent Events (SSE) stream of live job progress & shot status updates. |
| `GET /media/{rel_path}` | Serves local images/videos with range-request support for HTML5 `<video>`. |

---

## 5. AI Pipeline Specification & `gfx1102` Strategy

### 5.1 ComfyUI Runtime (Windows AMD RX 7600 XT)
- **Primary Target:** ComfyUI Windows AMD ROCm build (`--use-pytorch-cross-attention`, `--listen 127.0.0.1 --port 8188`).
- **Memory Management:** Utilize the 48 GB system RAM for sequential offloading of text encoders (`UMT5-XXL`, `CLIP`) and inactive model layers so peak VRAM stays safely under 16 GB.
- **Phase 0 Fallback:** If native Windows ROCm lacks a required custom node op (e.g., `ComfyUI-GGUF` or `InsightFace` on `gfx1102`), fall back to **ComfyUI-Zluda** or **WSL2 ROCm** during Phase 0 before locking the backend runner.

### 5.2 Stage 1 — Storyboard Artist (Continuity Lock)
- **Backbone:** **SDXL** (fast iteration ~10–20s per keyframe on RX 7600 XT, mature IP-Adapter support).
- **Character Identity Lock:** `IP-Adapter FaceID Plus v2` (via `ComfyUI_IPAdapter_plus` + `InsightFace buffalo_l`) consuming the character's reference image(s).
- **Background Continuity Lock:** Secondary `IP-Adapter` (Composition / Style-Structure transfer) or `ControlNet Depth/Canny` conditioned on the Location's **Scene Anchor** image.
- **Output:** High-res still keyframe (`1024x576` 16:9 aspect ratio) saved to `media/keyframes/`. Optional **End Frame** generated with adjusted camera-angle prompt + same locks for controlled pans.

### 5.3 Stage 2 — The Animator (Wan 2.2 I2V GGUF)
- **Model:** **Wan 2.2 I2V 14B (GGUF `Q4_K_M` or `Q5_K_M`)** loaded via `ComfyUI-GGUF`.
- **Speed Optimization:** Paired with **Wan 2.2 Lightning LoRA** (4–8 inference steps) to mitigate the RX 7600 XT's 128-bit memory bus bottleneck.
- **Resolution & Frame Rate:** `640x360` or `832x480` at `16 fps` (49 frames for ~3s, 81 frames for ~5s).
- **Camera Motion Control:**
  - *Single-Frame I2V:* Injects camera motion keywords (`slow pan left`, `subtle push in`, `static tripod`) into the Wan 2.2 conditioning prompt.
  - *First-Last-Frame (FLF2V) Bridging:* When the user provides both Start Frame and End Frame from Stage 1, routes to `stage2_wan22_flf2v.json` for deterministic pans/rotations.
- **Output:** Encoded directly to `.mp4` (H.264/MP4 via `ComfyUI-VideoHelperSuite`) — **never** saving raw PNG frame sequences.

### 5.4 Stage 3 — The Film Editor (Post-Processing)
Executed sequentially by `apps/api/app/postprocess.py` after Stage 2 clips are ready:
1. **Frame Interpolation (RIFE):** Doubles 16 fps → 32 fps (or resamples to 24/30 fps) using `Practical-RIFE` / `rife-ncnn-vulkan` (Vulkan runs natively and fast on AMD RDNA 3!).
2. **Upscaling (Real-ESRGAN):** Lightweight `realesrgan-ncnn-vulkan` (or ComfyUI tile-upscale) 2x upscale to `1920x1080`.
3. **Color Matching & Stitching (FFmpeg):**
   - Applies a subtle consistent contrast/saturation/LUT normalization filter across all clips.
   - Concatenates clips via FFmpeg `concat` demuxer into `media/exports/{export_id}.mp4`.
   - Purges temporary interpolated/upscaled per-shot files in `temp/` upon success.

---

## 6. Shot Lifecycle State Machine

```mermaid
stateDiagram-v2
    [*] --> draft
    draft --> keyframe_pending: Generate Keyframe
    keyframe_pending --> keyframe_ready: Stage 1 Done
    keyframe_pending --> failed: Error
    keyframe_ready --> keyframe_pending: Regenerate
    keyframe_ready --> keyframe_approved: User Approves
    keyframe_approved --> animating: Animate Shot
    animating --> animated: Stage 2 Done
    animating --> failed: Error (Auto-clean draft)
    animated --> animating: Re-animate
    failed --> draft: Reset / Retry
```

---

## 7. Phase 0 Hardware Benchmarks (`gfx1102`)

Measured on Windows 11 · Ryzen 7 5700X · 48 GB RAM · AMD Radeon RX 7600 XT (16 GB VRAM, `gfx1102`), PyTorch `2.15.0+rocm10.2.0` (`torch.version.hip = 7.17.26434`), ComfyUI `0.50.0` (`--use-pytorch-cross-attention`):

| Stage | Workflow / Config | Resolution & Frames | Diffusion Speed | Wall-Clock Time | Peak Device VRAM (Total 15.98 GB) | Notes |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Stage 1** | `stage1_keyframe.json` (Juggernaut-XL v9 + IP-Adapter FaceID Plus v2 + IP-Adapter Plus) | `1024x576`, 24 steps (`dpmpp_2m`/`karras`) | ~1.73 it/s | `32.87s` (cold) / `17.75s` (warm) | ~6.5 GB | `InsightFace buffalo_l` on CPU; well under 45s/shot target |
| **Stage 2** | `stage2_wan22_i2v.json` (Wan 2.2 I2V A14B High/Low `Q4_K_M` + 4-step Lightning LoRAs, split @ step 2) | `640x360`, 49 frames @ 16 fps, 4 steps | ~49–50 s/it | `965.74s` (first run w/ UMT5 CPU + VAE) | `13.02 GB` (`14.68 GB` torch reserved) | Zero OOM; fits cleanly in 16 GB physical VRAM |
| **Stage 2** | `stage2_wan22_i2v.json` (same config) | `832x480`, 49 frames @ 16 fps, 4 steps | ~180–182 s/it | `1000.20s` (cached UMT5 + WanVAE) | `15.08 GB` (`18.99 GB` torch reserved w/ WDDM) | Zero OOM; ~3.6x slower per diffusion step than `640x360` |
| **Stage 3** | `rife-ncnn-vulkan` (`rife-v4.6`) + `realesrgan-ncnn-vulkan` (`realesr-animevideov3 -s 3`) + `ffmpeg` (`libx264`) | `832x480` 49f @ 16 fps → `1920x1080` 74f @ 24 fps | Vulkan NCNN | `20.95s` total | Vulkan native (low VRAM) | Clean temp frame removal; `2.15 MB` H.264 output |

**Key Phase 0 Findings:**
- Native Windows ROCm (`torch 2.15.0+rocm10.2.0` `device-gfx1102`) works cleanly without needing ZLUDA or WSL2 fallback.
- `torch.backends.cudnn.enabled = False` (set automatically by ComfyUI on `gfx11`) is **critical** for 3D convolutions in `WanVAE`: micro-benchmarking `Conv3d` (`bfloat16`) showed `0.867s` with MIOpen disabled vs `25.023s` with MIOpen enabled (~29x speedup).
- ComfyUI `0.50.0` WebSocket endpoint requires `?clientId=<uuid>` (camelCase) while `POST /prompt` expects `client_id` (snake_case), and emits `execution_success` upon prompt completion.
- `640x360` is recommended as the fast/default Stage 2 resolution (stays at `13.02 GB` peak VRAM with 3.6x faster diffusion steps than `832x480`), with `832x480` available as the high-detail option.

---

## 8. Phase 6 End-to-End Continuity Benchmark & Storage Audit

Measured via `apps/web/e2e/phase6.acceptance.spec.ts` (`RUN_LIVE_ACCEPTANCE=1`) running through the Next.js Studio UI → FastAPI orchestrator → ComfyUI (`0.50.0` ROCm `gfx1102`) → Stage 3 post-processing stack launched by `scripts/start_dev.ps1`:

### 8.1 3-Shot PRD Acceptance Run (`1 Character` + `1 Location` + `3 Shots`)
- **Scene Setup:** 1 Character (`Maya Lin`, FaceID Plus v2 weight `0.85`) + 1 Location (`Retro Diner`, IP-Adapter Plus weight `0.65`), 3 distinct camera angles/presets (`pan_left` seed `6101`, `dolly_in` seed `6102`, `orbit_subtle` seed `6103`).
- **End-to-End Wall-Clock Time:** `42.2m` total Playwright acceptance run (including UI interactions, verification assertions, and all 3 render stages).

| Pipeline Stage | Shot 1 | Shot 2 | Shot 3 | Output & Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Stage 1: Keyframe (`1024x576`, 24 steps)** | `35.52s` (cold) | `17.85s` (warm) | `17.43s` (warm) | `1024x576` PNGs; consistent face, bangs, red jacket, teal diner walls & red booths |
| **Stage 2: Animate (`640x360`, 49f @ 16 fps, 4 steps)** | `991.84s` (16m 32s, cold UMT5/GGUF) | `709.04s` (11m 49s, warm) | `718.67s` (11m 59s, warm) | H.264 `.mp4` (`250.5 KB`, `369.3 KB`, `339.2 KB`); ~48–50 s/it; zero OOM errors |
| **Stage 3: Export (`1920x1080`, 24 fps)** | — | — | — | `36.31s` total (`rife-v4.6` + `realesr-animevideov3` + `ffmpeg`); `222` frames (`9.25s`), `6.08 MB` H.264 `.mp4` |

### 8.2 Storage & Hygiene Audit (`scripts/audit_storage.py`)
Audited against `C:\Higgs_clone_data` after Stage 3 export completion:
- **Total `DATA_ROOT` footprint:** `39.186 GB` (target: `~45–65 GB`, limit `65.0 GB`):
  - `models/`: `38.584 GB` (single consolidated directory)
  - `tools/`: `0.487 GB` (`rife-ncnn-vulkan`, `realesrgan-ncnn-vulkan`)
  - `comfyui/`: `0.104 GB`
  - `media/`: `0.011 GB` (character ref, location anchor, 3 keyframes, 3 clips, 1 final 1080p export)
  - `db/`: `<0.001 GB` (`higgs_clone.db`)
  - `temp/`: `0.000 GB` (**empty** after Stage 3 export)
- **Raw PNG sequences in `clips/` or `exports/`:** `0`
- **Duplicate weights (`>50 MB`) in `~/.cache/huggingface` or `comfyui/models/`:** `0`
