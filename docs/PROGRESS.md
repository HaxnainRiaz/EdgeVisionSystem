# Progress Log

## 2026-12-24 — Audit, QR Pairing Fixes, Docs, Event Engine, POS & Dataset Scripts

### Completed
- **Environment Audit:**
  - Verified host OS (`Windows 11 10.0.26300`, AMD64, 12 logical CPUs, 48.25 GB free disk on `C:`), Python `3.12.10` (existing `backend/.venv`), Node `v26.13.1`, npm `11.20.0` (`npm.cmd`), Git `2.56.1`, FFmpeg `9.1`, VC++ 2015–2022 Redistributable (x64 & x86).
  - Documented target deployment hardware constraint (`Intel Core i5-7300U`, 8 GB RAM, Intel HD 620, Windows 10 64-bit) in `config/profiles.json`.
- **Existing Codebase Audit (`locus-vision`):**
  - Ran full pytest suite (125 tests): `118 passed, 4 skipped, 3 failed` (all 3 failures were stale mock assertions in `backend/tests/test_cameras.py` not expecting `cv2.CAP_DSHOW` on Windows).
  - Fixed `backend/tests/test_cameras.py`.
- **QR Mobile Camera Pairing Fixes:**
  - Improved `backend/routers/pairing.py`: offline-safe LAN IP probing, virtual/host-only adapter filtering (`192.168.56.x`, `169.254.x.x`, `172.17–31.x`, `192.168.137.x`), real Wi-Fi/LAN priority sorting, actionable HTTPS/firewall/localhost warnings, and `GET /api/pairing/diagnostics` endpoint with expired token cleanup.
  - Updated `src/routes/(app)/pairing/+page.svelte` with clickable LAN IP candidate chips, HTTPS warning banner, and Windows Firewall port guidance (`5173`, `8000`).
  - Updated `src/routes/mobile-camera/[token]/+page.svelte` with explicit `NotAllowedError` / `NotReadableError` camera permission messages.
- **Model Registry & Documentation:**
  - Computed real SHA-256 hashes for `yolo11n.onnx` (10.24 MB) and `yolo11n_int8.onnx` (3.09 MB) into `models/registry.json`.
  - Created `config/profiles.json`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/PROGRESS.md`, `docs/MODEL_STRATEGY.md`, `docs/DATASET_STRATEGY.md`.

### Completed (Continuation Pass)
- **Full Verification:**
  - Full backend pytest suite: **125 passed, 4 skipped, 0 failed** (42.33s).
  - Frontend Vitest: **35 passed** (951ms).
  - Frontend `svelte-check`: **0 errors, 0 warnings** (including new `/pos` page).
- **Thread-Count Benchmark Sweep (`onnxruntime` CPU):**
  - `yolo11n.onnx` FP32 optimal at `threads=4` (**52.6 ms avg / 19.00 FPS**); `threads=6` regresses slightly (56.4 ms).
  - `yolo11n_int8.onnx` INT8 QDQ optimal at `threads=4` (**119.0 ms avg / 8.41 FPS**), still 2.26× slower than FP32.
- **Event Engine Wired Into Video Pipelines:**
  - Added thread-safe `record_event_sync()` to `backend/services/event_engine.py`.
  - Connected `event_engine` & `visit_coordinator` directly into `StreamContext._inference_loop()` (`backend/services/livestream_manager.py`) for zone transitions, queue joins/leaves, counter occupancy, line entry/exit, and restricted-area/performance alerts (with snapshot evidence paths).
  - Connected `event_engine` directly into `VideoJobQueue` (`backend/services/job_queue.py`) for uploaded-video processing.
- **Cross-Camera Anonymous Visit Coordination:**
  - Added `backend/services/visit_coordinator.py` (separate local `track_id` vs anonymous `visit_id`, topology + timestamp window, ambiguous candidates explicitly kept `unconfirmed`, zero biometrics).
  - Verified with 3 unit tests in `backend/tests/test_visit_coordinator.py`.
- **POS & Events Frontend Integration:**
  - Created `src/routes/(app)/pos/+page.svelte` wired to `/api/pos/mode`, `/api/pos/reconciliation`, `/api/pos/events`, `/api/pos/transactions`, `/api/pos/import-csv`, `/api/pos/simulate`, and `/api/pos/events/{id}/review`.
  - Added sidebar navigation link in `src/lib/components/app-sidebar.svelte`.
- **Offline Local HTTPS Certificate Workflow:**
  - Added `scripts/generate_local_https_cert.py` (uses installed `cryptography`) and generated `backend/data/certs/edgevision-local.crt` + `.key` covering `localhost`, `127.0.0.1`, and `192.168.0.104`.
- **Requirements Traceability Matrix:**
  - Updated `docs/REQUIREMENTS_TRACEABILITY.md` with honest classification of all 14 requirement groups.

### Completed (Retail Intelligence & Dataset Engineering Pass)
- **Product Activity Intelligence (`backend/services/product_intelligence.py`):**
  - Temporal state machine emitting `product_removed`, `product_returned`, `product_relocated`, `product_handover`, and `restocking_activity` with uncertainty/occlusion flags (`needs_review` when low-confidence/occluded).
- **Cash-Counter Intelligence (`backend/services/cash_counter_intelligence.py`):**
  - Counter occupancy/idle/unattended tracking, cash drawer open/close state, configurable POS correlation window, and `transaction_unmatched` / `unattended_cash_drawer` reviewable alerts (never accuses theft or invents cash amounts).
- **API Wire-Up (`backend/routers/pos.py`):**
  - Added `/api/pos/intelligence/summary`, `/api/pos/product/transition`, `/api/pos/cash-counter/occupancy`, and `/api/pos/cash-counter/drawer`.
- **Expanded Dataset Engineering & Training Prep:**
  - Expanded `scripts/generate_synthetic_pharmacy.py` to 10 classes + background-only negative examples (`--negatives`) + occlusion augmentation + SHA-256 duplicate tracking. Verified generating **12 images (10 pos + 2 neg), 37 annotations, 0 duplicates skipped** and validating via `prepare_dataset_manifest.py`.
  - Added `scripts/extract_frames.py` for extracting frames from consent-based mock pharmacy recordings.
  - Added `configs/train_pharmacy_yolox_nano.yaml` (prepared GPU fine-tuning config; **not trained yet**).
- **Security (`.gitignore`):**
  - Added `.venv-opt/`, `.venv-train/`, `*.key`, and `*.pem` exclusions alongside existing `backend/data/`.
- **Tests:**
  - Added `backend/tests/test_retail_intelligence.py` covering product lifecycle, cash-counter unattended/unmatched drawer alerts, and API endpoints.
  - Product & cash-counter smoke tests: **PASSED**.
  - Added `scripts/run_mock_pharmacy_e2e.py`: **15/15 expected events, 0 false alerts, precision = 1.0, recall = 1.0, elapsed = 0.49 ms** (deterministic logic scenario; real-world CCTV evaluation pending mock footage).
  - Added `scripts/visualize_coco_annotations.py`: rendered 6 visual QA samples + `dataset_quality_report.json`.
  - Wired live Product Activity & Cash-Counter status cards directly into `src/routes/(app)/pos/+page.svelte`.
  - Frontend `vitest`: **35/35 PASSED**.
  - Note: Full `pytest` collection hit a Windows DuckDB file lock on `backend/data/locus_active.duckdb` (`being used by another process`) — stop any running backend instance before re-running the full pytest suite.

### Next Steps
- Install OpenVINO / download YOLOX-Nano & NanoDet-Plus weights in an isolated `.venv-opt` environment when network access is permitted.
- Test live mobile WebRTC camera pairing with a physical phone over local HTTPS.
- Acquire real pharmacy images or expand synthetic dataset to hundreds/thousands of samples before custom model training on a GPU machine.
