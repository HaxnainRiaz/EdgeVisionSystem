# Locus Vision — Local Windows Setup Guide

This guide covers running **Locus Vision** natively on Windows 10/11 without Docker, cloud services, or an NVIDIA GPU.

---

## System Prerequisites

| Tool | Purpose | Notes |
| --- | --- | --- |
| **Python 3.12** | FastAPI backend, ONNX Runtime, OpenCV, DuckDB | Installed to `%LOCALAPPDATA%\Programs\Python\Python312` |
| **Node.js (>= 22)** | SvelteKit 5 / Vite frontend | Already installed (`v26.x`) |
| **pnpm (10.x)** | Frontend package manager | Installed globally via `npm install -g pnpm@10.28.2` |
| **FFmpeg** | RTSP decoding & H.264 MP4 browser transcoding | Installed via `winget install Gyan.FFmpeg` |

---

## Local URLs

- **Frontend (SvelteKit UI):** http://localhost:5173
- **First-Time Setup:** http://localhost:5173/get-started
- **Login:** http://localhost:5173/login
- **Backend API:** http://127.0.0.1:8000
- **Interactive API Docs (Swagger):** http://127.0.0.1:8000/api/docs
- **Health Check:** http://127.0.0.1:8000/api/health
- **Prometheus Metrics:** http://127.0.0.1:8000/api/metrics

---

## Quick Start & Stop

### Start the Application
Double-click or run from the repository root:
```bat
start-local.bat
```
This opens two terminal windows (`LocusVision Backend` on port `8000` and `LocusVision Frontend` on port `5173`), automatically adds FFmpeg to `PATH` if needed, ensures `backend\data\` directories exist, and starts both servers.

### Stop the Application
Double-click or run from the repository root:
```bat
stop-local.bat
```
This cleanly terminates both the backend and frontend processes on ports `8000` and `5173`.

---

## Manual Installation (From Scratch)

1. **Install Frontend Dependencies:**
   ```bat
   pnpm.cmd install
   ```

2. **Create Python Virtual Environment & Install Backend Dependencies:**
   ```bat
   cd backend
   "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -m venv .venv
   .venv\Scripts\pip.exe install --upgrade pip
   .venv\Scripts\pip.exe install -r requirements-dev.txt
   ```

3. **Download a Lightweight YOLO ONNX Model (CPU):**
   Place `yolo11n_int8.onnx` (or `yolo11n.onnx`) in `backend\data\models\`:
   ```bat
   backend\.venv\Scripts\python.exe -c "import httpx, os; os.makedirs('backend/data/models', exist_ok=True); r = httpx.get('https://github.com/kongesque/locus-vision/releases/download/models-v1/yolo11n_int8.onnx', follow_redirects=True, timeout=120); r.raise_for_status(); open('backend/data/models/yolo11n_int8.onnx', 'wb').write(r.content)"
   ```
   Additional models can be downloaded or uploaded later from **Settings > Models** in the UI.

4. **Initialize Data Directory:**
   Ensure `backend\data\coco_classes.json` is seeded from `backend\coco_classes.json` (handled automatically by `start-local.bat`).

5. **Run Servers Manually:**
   - **Backend** (run from `backend\` so relative `data/` paths resolve to `backend\data\`):
     ```bat
     cd backend
     .venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
     ```
   - **Frontend** (run from repository root):
     ```bat
     pnpm.cmd run dev:frontend -- --host 127.0.0.1 --port 5173
     ```

---

## Database & Storage Locations

All persistent data is stored locally under `backend\data\`:

| Path | Description |
| --- | --- |
| `backend\data\locusvision.db` | **SQLite** database (users, sessions, app settings, cameras, video tasks, livestream events). Auto-initialized and migrated on backend startup. |
| `backend\data\locus_active.duckdb` | **DuckDB** analytics database (`zone_events`, `line_events`, `object_tracks`, `hourly_zone_stats`). |
| `backend\data\archives\` | Monthly **Parquet** archives exported by the background archiver. |
| `backend\data\models\` | Downloaded or uploaded `.onnx` / `.tflite` YOLO models (includes `yolo11n_int8.onnx`). |
| `backend\data\videos\` | Uploaded and processed H.264 MP4 videos and thumbnails. |
| `backend\data\.jwt-secret` | Auto-generated persistent JWT signing key (when `LOCUS_JWT_SECRET` is not set). |
| `backend\data\coco_classes.json` | COCO class label mapping. |

---

## Configuration Files

- **`.env`** (repository root): Sets `ORIGIN=http://localhost:5173`, `LOCUS_API_URL=http://127.0.0.1:8000`, and `LOCUS_CORS_ORIGINS`.
- **`backend\.env`**: Sets `LOCUS_CORS_ORIGINS` for the FastAPI backend.

---

## Running Automated Tests

- **Backend (`pytest`):**
  ```bat
  cd backend
  .venv\Scripts\pytest.exe -v
  ```
- **Frontend (`vitest` & `svelte-check`):**
  ```bat
  pnpm.cmd test
  pnpm.cmd check
  ```

---

## CPU Optimization (Intel Core i5-7300U / 8 GB RAM)

- Uses **`yolo11n_int8.onnx`** (~3.1 MB) with **ONNX Runtime CPUExecutionProvider**.
- `backend\services\onnx_detector.py` configures `SessionOptions` with `ORT_ENABLE_ALL`, `inter_op_num_threads=1`, and `intra_op_num_threads=min(4, cpu_count)` to avoid thread contention on dual-core CPUs.
- For smoother live webcam/video analytics on CPU, keep camera **FPS** at `5–12` and resolution at `640x480` or `1280x720`.

---

## Troubleshooting

1. **`npm` or `pnpm` blocked by PowerShell Execution Policy:**
   Use `npm.cmd` and `pnpm.cmd` instead of `npm` / `pnpm` in PowerShell, or use `cmd.exe` / `start-local.bat`.
2. **`python` opens Microsoft Store or fails with "cannot be accessed by the system":**
   Use `"%LOCALAPPDATA%\Programs\Python\Python312\python.exe"` or `backend\.venv\Scripts\python.exe` directly.
3. **Vite crashes with `EBUSY: resource busy or locked, watch '...locus_active.duckdb'`:**
   Already fixed in `vite.config.ts` by adding `server.watch.ignored: ['**/backend/**']`.
4. **FFmpeg not found during video transcoding:**
   `start-local.bat` automatically adds the winget `Gyan.FFmpeg` `bin` folder to `PATH`. If running manually, open a new terminal after installing FFmpeg or add its `bin` folder to `PATH`.
5. **Resetting the admin account:**
   Stop the servers (`stop-local.bat`), delete `backend\data\locusvision.db`, and restart (`start-local.bat`) to re-run `/get-started`.
