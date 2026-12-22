# Project Audit — Edge Vision Store Monitoring System

## Scope & Reference Note
- **Repository audited:** `c:\Users\FARXAN\OneDrive\Desktop\locus-vision`
- **Reference documents:** `README.md` (present) and `edge-vision-store-monitoring updated.pdf` (not present as a file in the workspace; requirements evaluated from the Master Prompt specification derived from it).

## Architecture Summary
- **Backend:** FastAPI + Uvicorn (`backend/main.py`), SQLite via `aiosqlite` (`backend/data/locusvision.db`), DuckDB (`backend/data/locus_active.duckdb`), ONNX Runtime + `supervision` ByteTrack (`backend/services/analytics_engine.py`, `backend/services/onnx_detector.py`).
- **Frontend:** SvelteKit 5 + Svelte 5 + Tailwind CSS 4 + shadcn-svelte (`src/routes/`).

## Key Audit Findings
1. **Streaming & CPU Bottleneck (P0):** `StreamContext._capture_loop()` previously ran `cap.read()`, `AnalyticsEngine.process_frame()`, `draw_annotations()`, and `cv2.imencode('.jpg', q=85)` sequentially in one thread at 24 FPS, causing ~100% single-core saturation and accumulated frame lag.
2. **Duplicate Camera Captures (P0):** `routers/cameras.py` preview endpoints opened unthrottled `cv2.VideoCapture` loops alongside `StreamContext`.
3. **x86_64 Model Selection (P0):** `detect_backends()` prioritized `onnx_int8` (`126.5 ms` p50) over `onnx_fp32` (`94.0 ms` p50) on x86_64 CPUs.
4. **Empty Analytics / Timezone Mismatch (P0):** `livestream_manager.py` stored local `datetime.fromtimestamp()` in DuckDB while `analytics/+page.svelte` queried in UTC (`toISOString()`), causing a 5-hour offset on UTC+5 that excluded recent events.
5. **MOG2 Motion Freeze & Center-Point Geometry (P0):** `AnalyticsEngine` skipped inference when `motion_pixels < 500` even with active stationary tracks, and used bounding-box center instead of bottom-center `(cx, y2)`.
6. **Missing Store & Pairing Modules (P1):** Queue monitoring, restricted-area alerts with snapshots, daily store reports, pharmacy profile, camera health monitoring, and QR-based WebRTC mobile camera pairing were missing.

