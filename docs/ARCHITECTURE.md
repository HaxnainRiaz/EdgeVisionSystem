# Architecture — Edge Vision Retail Intelligence & Loss Prevention System

## Architectural Decision Summary
This repository (`locus-vision`) already contains a working, tested modular monolith built with:
- **Backend:** FastAPI + Uvicorn, Python 3.12 (`backend/main.py`)
- **Frontend:** SvelteKit 5 + Svelte 5 + TypeScript + Tailwind CSS 4 + shadcn-svelte (`src/routes/`)
  - *Decision:* Preserve the existing working SvelteKit 5 frontend rather than rewriting it to React, respecting the requirement not to blindly rewrite working code.
- **Operational DB:** SQLite with WAL mode (`aiosqlite`, `backend/data/locusvision.db`)
- **Analytics DB:** DuckDB (`backend/data/locus_active.duckdb`) + monthly Parquet archives (`backend/data/archives/`)
- **AI Inference:** ONNX Runtime (`backend/services/onnx_detector.py`) with hardware-aware model selection (`backend/services/model_manager.py`) and shared cached detector instances across cameras
- **Tracking:** ByteTrack via `supervision` (`backend/services/analytics_engine.py`) with camera-local non-biometric occlusion reassociation
- **Live Streaming & Mobile Pairing:** RTSP/USB/ONVIF via OpenCV/FFmpeg, WebRTC mobile camera pairing via `aiortc` + `qrcode` (`backend/routers/pairing.py`)

## Modular Components
1. **Video Ingestion Engine** (`backend/services/video_capture.py`, `backend/services/livestream_manager.py`): 3-thread decoupled architecture (capture, on-demand shared JPEG preview, rate-limited AI inference) with 1-slot latest-frame buffer.
2. **Shared AI Inference Engine** (`backend/services/onnx_detector.py`, `backend/services/model_manager.py`): Detector instances cached by `(model_name, conf_threshold)` and shared across cameras; supports CUDA, CoreML, Hailo-8L, TFLite, and x86_64/ARM64 CPU.
3. **Hardware-Aware Performance Manager** (`backend/services/performance_manager.py`, `config/profiles.json`): Hysteresis-based CPU/RAM throttling with `low_end` (`low_resource`), `balanced`, `high_performance` (`high_accuracy`), and `edge_device` profiles.
4. **Object Tracking & Spatial Analytics** (`backend/services/analytics_engine.py`, `backend/services/distance_calibration.py`): Bottom-center `(cx, y2)` line crossing with cooldown, polygon zones, dwell time, queue length/wait sampling, restricted-area alerts with snapshots, and optional planar homography calibration in meters. Uncalibrated pixel distances are explicitly labeled as `px`.
5. **Temporal Event Engine** (`backend/services/event_engine.py`): Deduplicated, cooldown-gated, reviewable retail & loss prevention events with confidence, uncertainty, evidence metadata, and explicit distinction between verified facts and inferred activities.
6. **POS Integration & Mock Simulator** (`backend/services/pos_service.py`, `backend/routers/pos.py`): CSV transaction import, local REST ingestion, read-only SQLite-backed store, mock pharmacy POS simulator, and timestamp-based correlation distinguishing CCTV-only vs CCTV+POS modes.
7. **Camera Health Monitor** (`backend/services/camera_health.py`): Lightweight 64×48 grayscale checks for online, stale, frozen, blocked, and low-visibility feeds.
8. **Offline Security & Privacy**: Local JWT + Argon2id auth, RBAC (`admin`/`viewer`), audit logs, zero facial recognition, zero permanent biometric identifiers, and zero cloud dependency at runtime.
