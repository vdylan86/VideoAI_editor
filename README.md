# VideoAI Editor (`Higgs_clone`)

A local-first AI video creation studio focused on **character and background continuity** across multi-shot scenes. It wraps a headless **ComfyUI** backend behind a **FastAPI** orchestrator and a **Next.js** storyboard/timeline web UI.

## Architecture (3-Stage Pipeline)

1. **Stage 1 — Storyboard Artist (Keyframes & Continuity Lock):** Generates approved **Start Frame** (and optional **End Frame**) still images using SDXL (`Juggernaut-XL v9`) + IP-Adapter FaceID Plus v2 (character identity) + IP-Adapter Plus (scene/background anchor).
2. **Stage 2 — The Animator (Image-to-Video):** Animates approved Stage 1 keyframes using **Wan 2.2 I2V A14B (GGUF `Q4_K_M`)** + 4-step Lightning LoRAs, supporting single-keyframe I2V and First-Frame/Last-Frame (`FLF2V`) bridging.
3. **Stage 3 — The Film Editor (Post-Processing & Export):** Interpolates frames (`rife-ncnn-vulkan`), upscales (`realesrgan-ncnn-vulkan`), and stitches shots into a final `.mp4` (`ffmpeg`).

---

## Prerequisites

- **OS:** Windows 10/11 (PowerShell 5.1+)
- **Hardware Target:** 16 GB+ VRAM GPU (built for AMD Radeon RX 7600 XT with ComfyUI Windows ROCm) and 32–48 GB system RAM
- **Git**
- **Anaconda or Miniconda** (for the Python `3.11+` Conda environment, named `Higgs` by default)
- **Node.js** (v20+ / v22 recommended, with `npm`)
- **FFmpeg & FFprobe** available on your system `PATH` (required by the API `/health` check and Stage 3 exports)
- **ComfyUI** installed locally at `<DATA_ROOT>\comfyui` (default: `C:\Higgs_clone_data\comfyui`)
- *(Optional for Stage 3 interpolation/upscaling)*:
  - `C:\Higgs_clone_data\tools\rife-ncnn-vulkan\rife-ncnn-vulkan.exe`
  - `C:\Higgs_clone_data\tools\realesrgan-ncnn-vulkan\realesrgan-ncnn-vulkan.exe`

---

## 1. Download the Repository

```powershell
git clone https://github.com/vdylan86/VideoAI_editor.git
cd VideoAI_editor
```

---

## 2. Configure Environment Variables

Copy `.env.example` to `.env` in the repository root and adjust paths/ports if needed:

```powershell
Copy-Item .env.example .env
```

Default `.env` values:

```ini
DATA_ROOT=C:\Higgs_clone_data
COMFYUI_URL=http://127.0.0.1:8188
API_PORT=8000
```

- `DATA_ROOT`: External folder where ComfyUI, consolidated model weights, the SQLite database (`db/higgs_clone.db`), generated media, and temp files are stored. Keeping this outside the repo prevents accidental commits of large binaries.
- `COMFYUI_URL`: URL of the headless ComfyUI server.
- `API_PORT`: Port for the FastAPI orchestrator.

---

## 3. Install Dependencies

### Backend (FastAPI Orchestrator)

Create and activate a Conda environment named `Higgs` (the launcher scripts look for `Higgs` by default), then install the API package and `requests`:

```powershell
conda create -n Higgs python=3.11 -y
conda activate Higgs
pip install requests
cd apps\api
pip install -e ".[dev]"
cd ..\..
```

### Local MCP Server (Antigravity Director)

Install the MCP server package into the same `Higgs` Conda environment:

```powershell
conda activate Higgs
cd apps\mcp
pip install -e ".[dev]"
cd ..\..
```

### Frontend (Next.js Web UI)

```powershell
cd apps\web
npm install
cd ..\..
```

---

## 4. Set Up ComfyUI & Download Model Weights

1. Ensure your ComfyUI installation is located at `<DATA_ROOT>\comfyui` (so `C:\Higgs_clone_data\comfyui\main.py` exists) and uses the same `Higgs` Conda environment (with GGUF and IP-Adapter custom nodes installed).
2. Download all consolidated Stage 1 and Stage 2 model weights directly into `C:\Higgs_clone_data\models\`:

```powershell
conda activate Higgs
python scripts\download_models.py
```

This script downloads (with resume support and size verification):
- **Stage 1:** `Juggernaut-XL_v9_RunDiffusionPhoto_v2.safetensors`, `ip-adapter-faceid-plusv2_sdxl.bin` (+ LoRA), `ip-adapter-plus_sdxl_vit-h.safetensors`, `CLIP-ViT-H-14-laion2B-s32B-b79K.safetensors`, and InsightFace `buffalo_l`
- **Stage 2:** `Wan2.2-I2V-A14B-HighNoise-Q4_K_M.gguf`, `Wan2.2-I2V-A14B-LowNoise-Q4_K_M.gguf`, Wan 2.2 4-step Lightning LoRAs (high/low noise), `umt5_xxl_fp8_e4m3fn_scaled.safetensors`, and `wan_2.1_vae.safetensors`

---

## 5. Start the Studio

### Option A: All-in-One Launcher (Recommended)

From the repository root in PowerShell:

```powershell
.\scripts\start_dev.ps1
```

This starts **ComfyUI** (`127.0.0.1:8188`), **FastAPI** (`127.0.0.1:8000`), and **Next.js** (`127.0.0.1:3000`), verifies each service's health endpoint, and streams logs to `%TEMP%\higgs_clone_dev`.

Useful launcher flags:
- `.\scripts\start_dev.ps1 -Detached` — Run all services in the background and return to your terminal.
- `.\scripts\start_dev.ps1 -Stop` — Stop background services started with `-Detached`.
- `.\scripts\start_dev.ps1 -SkipComfy` — Start only FastAPI and Next.js (if ComfyUI is already running or you are only browsing/testing the UI).
- `.\scripts\start_dev.ps1 -CondaEnv MyEnv -DataRoot D:\HiggsData` — Override the Conda environment name or `DATA_ROOT`.
- `.\scripts\start_dev.ps1 -ProdWeb` — Serve a production Next.js build (`npm run build` required first).

### Option B: Start Services Manually (3 Terminals)

1. **Terminal 1 — ComfyUI:**
   ```powershell
   .\scripts\start_comfy.ps1
   ```
2. **Terminal 2 — FastAPI:**
   ```powershell
   conda activate Higgs
   cd apps\api
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
3. **Terminal 3 — Next.js:**
   ```powershell
   cd apps\web
   npm run dev
   ```

Once running, open **http://127.0.0.1:3000** in your browser.
You can verify backend health at **http://127.0.0.1:8000/health**.

---

## 6. How to Use the Application

1. **Characters (`/characters`):** Create character profiles and upload reference images so Stage 1 locks facial identity and wardrobe across shots.
2. **Locations (`/locations`):** Create location profiles and upload scene anchor images to keep backgrounds, lighting, and room layouts consistent across cuts.
3. **Projects & Storyboard (`/` → `/projects/[id]`):**
   - Create a new project.
   - Add shots with scene/camera prompts, select the active Characters and Location, and run **Stage 1** to generate **Start Frame** (and optional **End Frame**) keyframes.
   - Review and approve the generated keyframes before spending GPU time on video.
   - Run **Stage 2** to animate each approved shot into a video clip (automatically using First-Last-Frame bridging when both Start and End frames are set).
4. **Timeline & Export (`/projects/[id]/timeline`):**
   - Arrange your shot clips in order on the timeline.
   - Choose export settings (e.g., `24` or `30` FPS, `1920x1080` resolution) and trigger **Export** to run Stage 3 post-processing and download the final `.mp4`.

---

## 7. Antigravity Director & Local MCP Server (Phase 7)

You can also direct stories conversationally from **Antigravity** using the local stdio MCP server (`apps/mcp/server.py`) and the one-shot storyboard import endpoint (`POST /api/projects/import-storyboard`).

1. **Register the MCP Server** in `%USERPROFILE%\.gemini\config\mcp_config.json` (adjusting paths to match your workstation):
   ```json
   {
     "mcpServers": {
       "higgs_clone": {
         "command": "C:\\Users\\<you>\\anaconda3\\envs\\Higgs\\python.exe",
         "args": [
           "C:\\path\\to\\VideoAI_editor\\apps\\mcp\\server.py"
         ],
         "env": {
           "HIGGS_API_URL": "http://127.0.0.1:8000"
         }
       }
     }
   }
   ```
2. **Start the backend services** (`.\scripts\start_dev.ps1 -Detached`) and open a fresh Antigravity session (or reload MCP servers).
3. **Available MCP Tools:**
   - **Health & Lookup:** `get_health`, `list_projects`, `get_project`, `list_characters`, `list_locations`, `list_exports`
   - **Creation & Import:** `create_project`, `create_character`, `create_location`, `add_shot`, `import_storyboard`
   - **Pipeline & Export:** `generate_keyframe`, `approve_keyframe`, `animate_shot`, `get_job_status`, `export_film`

---

## 8. Testing & Maintenance

- **Backend unit tests:**
  ```powershell
  conda activate Higgs
  cd apps\api
  pytest -m "not live_comfyui"
  ```
- **MCP server tests:**
  ```powershell
  conda activate Higgs
  cd apps\mcp
  pytest
  ```
- **Frontend unit tests:**
  ```powershell
  cd apps\web
  npm test
  ```
- **Frontend end-to-end tests (Playwright):**
  ```powershell
  cd apps\web
  npm run test:e2e
  ```
- **Storage audit & temp cleanup:**
  ```powershell
  python scripts\audit_storage.py
  python scripts\cleanup_temp.py
  ```

---

## Repository Structure

```text
├── apps/
│   ├── api/          # FastAPI orchestrator, SQLite models, job queue, Stage 1-3 runners
│   ├── mcp/          # Local stdio MCP server for Antigravity Director (Phase 7)
│   └── web/          # Next.js (React) storyboard, character/location bank, timeline UI
├── workflows/        # Parameterized ComfyUI API JSON templates (Stage 1 & Stage 2)
├── scripts/          # Dev launchers, model downloader, storage audit/cleanup, verification
├── docs/             # PRD, TDD, and task breakdown
├── .env.example      # Local environment template
└── handoff.md        # Architecture & hardware context
```
