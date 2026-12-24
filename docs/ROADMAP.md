# Development Roadmap

| Phase | Milestone | Status |
| --- | --- | --- |
| 1 | Audit environment and existing repository | Completed |
| 2 | Verify/install dependencies and baseline models | Completed (existing `.venv`, Node 26, FFmpeg 9.1, `yolo11n.onnx`, `yolo11n_int8.onnx`) |
| 3 | Repository structure, architecture docs, config profiles | Completed |
| 4 | Baseline model registry (SHA-256) & inference benchmark | Completed / Re-verified |
| 5 | Webcam and uploaded-video processing | Existing & Verified |
| 6 | Tracking, counting, zones, and homography calibration | Existing & Verified |
| 7 | Temporal event engine and SQLite WAL persistence | Completed (new `event_engine.py`) |
| 8 | Dashboard UI | Existing SvelteKit 5 dashboard preserved |
| 9 | RTSP and multi-camera management | Existing & Verified |
| 10 | Mobile camera QR pairing fixes (IP sorting, virtual adapter filter, HTTPS/firewall warnings, permission errors) | Completed |
| 11 | Dataset acquisition & synthetic pharmacy data generation scripts | Completed (scaffolded & runnable locally) |
| 12 | POS integration interfaces, CSV import, mock simulator, CCTV-only vs CCTV+POS correlation | Completed (`pos_service.py`, `routers/pos.py`) |
| 13 | Performance optimization (OpenVINO/NNCF/YOLOX-Nano/NanoDet-Plus benchmarks) | Documented; optional future venvs |
| 14 | Full integration, regression, offline, and sustained-operation testing | Ongoing |
