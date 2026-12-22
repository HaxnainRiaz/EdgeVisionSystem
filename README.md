# Edge Vision Store Monitoring System

![Edge Vision Store Monitoring System](./banner.png)

**Edge Vision Store Monitoring System** is a self-hosted, real-time video analytics platform for retail stores, edge devices, and local CCTV/webcam deployments. It performs real-time **people counting, object detection, multi-object tracking, zone occupancy, line-crossing analytics, dwell-time analysis, and spatial heatmaps** using YOLO + ONNX Runtime — with zero cloud dependency.

---

## Features

### Real-Time Monitoring & Store Analytics
- **Object Detection & Multi-Object Tracking** — YOLO models (v5–v11) via ONNX Runtime + ByteTrack across concurrent camera streams.
- **Entry & Exit Counting** — Directional line crossing (`A→B`, `B→A`, or both) for store entrances and aisles.
- **Zone Configuration & Dwell-Time Analysis** — Draw polygon zones on a live preview canvas, track occupancy, measure dwell time, and trigger capacity alerts.
- **Live Streams & Activity Feed** — MJPEG video with bounding-box overlays, real-time spatial heatmaps, and Server-Sent Events (SSE) activity feeds.

### Camera & Video Management
- **Flexible Camera Sources** — USB webcams, built-in laptop cameras, RTSP streams, ONVIF auto-discovery, and V4L2 hardware decoding (Linux/Raspberry Pi).
- **Batch Video Processing** — Upload recorded footage for offline analysis with a crash-resilient SQLite job queue, progress tracking, and H.264 MP4 result playback.

### Intelligence, Insights & Admin
- **Historical Analytics** — Peak hours analysis, hourly crowd aggregations, spatial heatmaps, and CSV/JSON export.
- **Model Library** — Hardware-aware model management (ONNX INT8/FP16/FP32, TFLite, Hailo-8L, CUDA, CoreML) with one-click download or custom `.onnx`/`.tflite`/`.pt` upload.
- **Multi-User Auth & Admin Dashboard** — JWT + Argon2id authentication, role-based access (`admin`/`viewer`), session management, rate-limited login, and user management.
- **System Monitoring** — Per-camera FPS breakdown (`input`, `process`, `detect`, `skipped`), detector latency percentiles (`p50`/`p90`/`p99`), CPU/memory/storage charts, and Prometheus `/api/metrics`.

---

## Tech Stack

| Layer | Technology |
| --- | --- |
| **Frontend** | SvelteKit 5, Svelte 5, TypeScript, Tailwind CSS 4, shadcn-svelte |
| **Backend** | FastAPI, Python 3.11–3.12, Uvicorn |
| **Databases** | SQLite / `aiosqlite` (operational) + DuckDB / Parquet (analytics) |
| **AI / Vision** | ONNX Runtime, TFLite (`ai-edge-litert`), YOLO (v5–v11), ByteTrack (`supervision`), OpenCV, FFmpeg |
| **Auth** | JWT (access + refresh tokens), Argon2id |

---

## Demo Account

A built-in demo administrator account is automatically seeded on backend startup and displayed directly below the login form:

- **Email:** `demo@edgevision.local`
- **Password:** `DemoUser123!`
- **Role:** `admin`

> You can also click **"Use demo credentials"** on the login page to auto-fill the form, or create additional accounts from **Settings > Admin**.

---

## Prerequisites

Install the following tools before setting up the project:

1. **Python 3.11 or 3.12** (recommended: Python 3.12)
   - Windows: `winget install --id Python.Python.3.12 -e`
2. **Node.js (>= 22)** and **pnpm (10.x)**
   - Install pnpm: `npm install -g pnpm@10.28.2`
3. **FFmpeg** (required for RTSP streams and H.264 MP4 browser video transcoding)
   - Windows: `winget install --id Gyan.FFmpeg -e`
   - Linux (Debian/Ubuntu): `sudo apt install ffmpeg`
   - macOS: `brew install ffmpeg`

---

## Installation & Configuration

### 1. Clone the Repository
```sh
git clone https://github.com/<your-username>/<your-repo>.git
cd <your-repo>
```

### 2. Install Frontend Dependencies
```sh
pnpm install
```

### 3. Create Python Virtual Environment & Install Backend Dependencies
**Windows (PowerShell / CMD):**
```bat
cd backend
python -m venv .venv
.venv\Scripts\pip.exe install --upgrade pip
.venv\Scripts\pip.exe install -r requirements-dev.txt
cd ..
```

**Linux / macOS:**
```sh
cd backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements-dev.txt
cd ..
```

### 4. Download a Lightweight YOLO ONNX Model (CPU)
Download `yolo11n_int8.onnx` (~3.1 MB, optimized for CPU inference) into `backend/data/models/`:

**Windows (PowerShell):**
```powershell
New-Item -ItemType Directory -Force -Path backend\data\models, backend\data\videos, backend\data\archives, backend\data\logs | Out-Null
Copy-Item backend\coco_classes.json backend\data\coco_classes.json -Force
backend\.venv\Scripts\python.exe -c "import httpx; r = httpx.get('https://github.com/kongesque/locus-vision/releases/download/models-v1/yolo11n_int8.onnx', follow_redirects=True, timeout=120); r.raise_for_status(); open('backend/data/models/yolo11n_int8.onnx', 'wb').write(r.content)"
```

**Linux / macOS:**
```sh
mkdir -p backend/data/models backend/data/videos backend/data/archives backend/data/logs
cp backend/coco_classes.json backend/data/coco_classes.json
backend/.venv/bin/python -c "import httpx; r = httpx.get('https://github.com/kongesque/locus-vision/releases/download/models-v1/yolo11n_int8.onnx', follow_redirects=True, timeout=120); r.raise_for_status(); open('backend/data/models/yolo11n_int8.onnx', 'wb').write(r.content)"
```

### 5. Configure Environment Variables
Create `.env` in the repository root (see `.env.example`):
```env
ORIGIN=http://localhost:5173
LOCUS_API_URL=http://127.0.0.1:8000
LOCUS_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:4173","http://localhost:3000"]
```

Create `backend/.env`:
```env
LOCUS_CORS_ORIGINS=["http://localhost:5173","http://127.0.0.1:5173","http://localhost:4173","http://localhost:3000"]
```
> A JWT secret is auto-generated on first run and stored in `backend/data/.jwt-secret` unless `LOCUS_JWT_SECRET` is explicitly set.

---

## How to Run

### Windows (One-Click Batch Scripts)
- **Start both backend and frontend:**
  ```bat
  start-local.bat
  ```
- **Stop both servers:**
  ```bat
  stop-local.bat
  ```

### Manual Startup (Windows / Linux / macOS)
Run the backend from inside `backend/` (so relative `data/` paths resolve to `backend/data/`):
```sh
# Terminal 1: Backend (port 8000)
cd backend
.venv/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
# (On Linux/macOS: .venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000)
```

```sh
# Terminal 2: Frontend (port 5173)
pnpm run dev:frontend -- --host 127.0.0.1 --port 5173
```

### Access URLs
- **Web Dashboard:** http://localhost:5173
- **Login Page (with Demo Account):** http://localhost:5173/login
- **Backend API:** http://127.0.0.1:8000
- **Swagger API Docs:** http://127.0.0.1:8000/api/docs
- **Health Check:** http://127.0.0.1:8000/api/health
- **Prometheus Metrics:** http://127.0.0.1:8000/api/metrics

### Optional: Docker
```sh
docker compose up --build
```
Then open http://localhost:3000.

---

## Database & Persistent Storage

All persistent data is stored locally under `backend/data/`:
- `backend/data/locusvision.db` — SQLite operational database (users, sessions, app settings, cameras, video tasks, livestream events)
- `backend/data/locus_active.duckdb` — DuckDB analytics database (`zone_events`, `line_events`, `object_tracks`, `hourly_zone_stats`)
- `backend/data/archives/` — Monthly Parquet exports
- `backend/data/models/` — YOLO ONNX / TFLite model files
- `backend/data/videos/` — Uploaded and processed MP4 videos and thumbnails

---

## Running Automated Tests

- **Backend (`pytest`):**
  ```sh
  cd backend
  .venv/Scripts/pytest.exe -v   # or .venv/bin/pytest -v on Linux/macOS
  ```
- **Frontend (`vitest` & `svelte-check`):**
  ```sh
  pnpm test
  pnpm check
  ```

---

## License

[MIT License](LICENSE)
