# Higgs_clone — Project Handoff & Context

## 1. Project Goal & Priorities
Build a local-first, Higgsfield-inspired AI video creation studio (`Higgs_clone`) tailored for **scene and character continuity** rather than an exact 1:1 feature clone of Higgsfield AI.

### Core Requirements (Ranked)
1. **Character Continuity (Highest Priority):** Characters generated from reference images must maintain consistent faces, outfits, and identity across multiple shots/scenes without morphing.
2. **Background Continuity (Highest Priority):** Locations, lighting, and set details must remain consistent across cuts and angles within a scene.
3. **Animation Quality & Simple Camera Control:** Smooth, natural animation with simple camera movements (pans, tilts, basic rotations). Complex 3D camera rigs (FPV dives, Snorricam, 60+ proprietary motion presets) are **not** required.
4. **Local Execution:** Runs primarily on the user's local Windows PC, hiding node-graph complexity behind a clean web UI.

---

## 2. Target Hardware & Environment
* **OS:** Windows 11
* **CPU:** AMD Ryzen 7 5700X (8-Core, 3.40 GHz)
* **System RAM:** 48.0 GB (47.9 GB usable) — *key asset for offloading text encoders and sequential model layers.*
* **GPU:** AMD Radeon RX 7600 XT (16 GB VRAM, RDNA 3 / `gfx1102`)
  * *Constraint:* 16 GB VRAM clears OOM walls for quantized models, but the 128-bit memory bus (~288 GB/s) means diffusion step count and resolution are the primary latency bottlenecks.
* **Internal Storage:** ~309 GB free (623 GB of 932 GB used)
  * *Decision:* Keep a lean single-model footprint (~45–65 GB total for models + environment). External 1 TB Seagate SSD is available for future expansion/archiving, but not needed initially.

---

## 3. Agreed Local Architecture (3-Stage Pipeline)

Because generating character identity, room layout, and 80+ video frames simultaneously from text is slow and prone to drift on a 16 GB AMD GPU, the architecture **decouples continuity from motion**:

```text
[ Higgs_clone Web UI (Next.js / React) ]
   │  Manages Characters, Locations (Scene Anchors), and Shot Storyboards
   ▼
[ Local Orchestrator (FastAPI / Python) ]
   │  Translates UI actions into parameterized ComfyUI API JSON workflows
   ▼
[ ComfyUI Headless Backend (Windows AMD ROCm build) ]
   ├──► Stage 1: Storyboard Artist  (Keyframes + Character & Background Lock)
   ├──► Stage 2: The Animator       (Wan 2.2 I2V GGUF + Lightning LoRA)
   └──► Stage 3: The Film Editor    (RIFE + Real-ESRGAN + FFmpeg)
```

### Stage Breakdown
1. **Stage 1 — Storyboard Artist (Image Generation & Continuity Lock)**
   * Generates approved **Start Frame** (and optional **End Frame**) still images before any video rendering.
   * **Tools:** Image backbone (**Flux** or **SDXL**) + Identity Locking (**PuLID** / **IP-Adapter**) + **Background/Scene Anchor** reference images to keep rooms consistent across camera angles.
   * *Why:* Iterating on a still image takes ~15–30 seconds and guarantees character + set accuracy before committing GPU time to video.

2. **Stage 2 — The Animator (Image-to-Video / `I2V`)**
   * **Selected Video Model:** **Wan 2.2 `I2V` (GGUF quantized `Q4_K_M` or `Q5_K_M`)** paired with a **4–8 step Lightning speed LoRA**.
   * Takes the locked Stage 1 image(s) and animates motion + simple pans/rotations.
   * Supports **First-Frame / Last-Frame** bridging when Stage 1 provides both start and end angles for controlled pans/rotations.
   * Renders at modest base resolution/FPS (e.g., `640x360` or `832x480` at ~16 fps) to stay fast and within 16 GB VRAM.

3. **Stage 3 — The Film Editor (Post-Processing)**
   * **RIFE:** Frame interpolation (16 fps → smooth 24/30 fps).
   * **Real-ESRGAN:** Lightweight upscaling to 1080p HD.
   * **FFmpeg:** Stitches separate shots into a continuous `.mp4` and applies consistent color/LUT matching across cuts.

---

## 4. Key Engineering & Storage Decisions
* **Runtime:** ComfyUI Windows AMD ROCm build (`--use-pytorch-cross-attention`, sequential RAM offloading utilizing the 48 GB RAM). Avoid ZLUDA unless a specific CUDA-only node is strictly required.
* **Storage Hygiene:** Output directly to `.mp4` (avoid saving raw PNG frame sequences) and auto-clean failed draft renders. Keep model weights consolidated in one directory (avoid duplicate `~/.cache/huggingface` copies).
* **No Multi-Model Bloat:** Stick to one primary video model (**Wan 2.2 I2V GGUF**) and one primary image model for Stage 1.

---

## 5. Next Steps for the Planning Phase (New Chat)
1. **Verify Local Runtime:** Confirm ComfyUI (AMD ROCm) installation, `gfx1102` PyTorch support, and GGUF node compatibility on the RX 7600 XT.
2. **Design & Test ComfyUI API Workflows:** Build and benchmark the Stage 1 (Character + Scene Anchor) and Stage 2 (Wan 2.2 I2V GGUF + Lightning LoRA) JSON workflows directly.
3. **Architect `Higgs_clone` App:** Define the folder structure, FastAPI orchestrator endpoints, SQLite schema (Characters, Locations, Shots, Jobs), and frontend storyboard/timeline UI.
4. **Integrate Stage 3 Post-Processing:** Automate RIFE + upscaling + FFmpeg stitching as the final job step.
