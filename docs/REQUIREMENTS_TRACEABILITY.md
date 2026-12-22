# Requirements Traceability Matrix

| ID | Requirement | Implementation | Relevant Files | Status |
| --- | --- | --- | --- | --- |
| REQ-01 | Decoupled capture, preview & AI FPS | 3-thread `StreamContext` + 1-slot latest-frame buffer | `backend/services/livestream_manager.py` | Fully implemented & verified |
| REQ-02 | CPU-optimized YOLO ONNX inference | `onnx_fp32` preferred on x86_64 (`94 ms` p50), `ORT_ENABLE_ALL`, `intra_op=4` | `backend/services/onnx_detector.py`, `model_manager.py` | Fully implemented & verified |
| REQ-03 | Intelligent Performance Manager | `low_resource`, `balanced`, `high_accuracy` presets + CPU/RAM hysteresis | `backend/services/performance_manager.py`, `routers/system.py` | Fully implemented & verified |
| REQ-04 | Person detection & ByteTrack tracking | `OnnxDetector` + `sv.ByteTrack`, independent per-camera state | `backend/services/analytics_engine.py` | Fully implemented & verified |
| REQ-05 | Entry/exit counting & zones | Bottom-center `(cx, y2)` geometry, 1.5s line cooldown, 2s/1s min dwell | `backend/services/analytics_engine.py` | Fully implemented & verified |
| REQ-06 | Queue & restricted-area monitoring | 5s queue sampling, threshold alert, restricted cooldown + JPEG snapshot | `backend/services/analytics_engine.py`, `routers/reports.py` | Fully implemented & verified |
| REQ-07 | Camera health monitoring | Lightweight 64x48 stats (online, stale, frozen, blocked, low visibility) | `backend/services/camera_health.py` | Fully implemented & verified |
| REQ-08 | Daily reports & pharmacy profile | `/api/reports/daily`, `/api/reports/alerts`, `/api/reports/pharmacy-profile` | `backend/routers/reports.py`, `src/routes/(app)/analytics/+page.svelte` | Fully implemented & verified |
| REQ-09 | QR wireless mobile camera (WebRTC) | Single-use 5m token, QR PNG, `aiortc` WebSocket, `/mobile-camera/[token]` | `backend/routers/pairing.py`, `src/routes/mobile-camera/[token]/+page.svelte` | Implemented; requires physical phone on LAN for live E2E |
| REQ-10 | Local Windows startup & shutdown | `start-local.bat`, `stop-local.bat`, `start.bat`, `stop.bat` | Root `.bat` files | Fully implemented & verified |

