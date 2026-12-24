# Requirements Traceability Matrix

| ID | Requirement | Implementation | Relevant Files | Status |
| --- | --- | --- | --- | --- |
| REQ-01 | Decoupled capture, preview & AI FPS | 3-thread `StreamContext` + 1-slot latest-frame buffer | `backend/services/livestream_manager.py` | Implemented and tested |
| REQ-02 | CPU-optimized YOLO ONNX inference | `onnx_fp32` preferred on x86_64, `ORT_ENABLE_ALL`, `intra_op=4` (optimal per sweep) | `backend/services/onnx_detector.py`, `model_manager.py` | Implemented and tested |
| REQ-03 | Hardware-aware performance profiles | `low_resource`/`low_end`, `balanced`, `high_accuracy`/`high_performance`, `edge_device` | `backend/services/performance_manager.py`, `config/profiles.json` | Implemented and tested |
| REQ-04 | Person detection & ByteTrack tracking | `OnnxDetector` + `sv.ByteTrack`, non-biometric occlusion reassociation | `backend/services/analytics_engine.py` | Implemented and tested |
| REQ-05 | Cross-camera anonymous visit association | Separate `track_id` & `visit_id`, topology + timestamp window, ambiguous kept `unconfirmed` | `backend/services/visit_coordinator.py` | Implemented and tested |
| REQ-06 | Temporal event engine wired to live & uploaded video | `record_event_sync()` wired into `StreamContext` & `VideoJobQueue`, cooldown deduplication, human review | `backend/services/event_engine.py`, `livestream_manager.py`, `job_queue.py` | Implemented and tested |
| REQ-07 | POS integration, CSV import, simulator & correlation | CCTV-only vs CCTV+POS mode, CSV import, REST ingest, mock simulator, `/pos` dashboard page | `backend/services/pos_service.py`, `routers/pos.py`, `src/routes/(app)/pos/+page.svelte` | Implemented and tested |
| REQ-08 | Entry/exit counting, zones, queue & calibration | Bottom-center `(cx, y2)`, cooldown, queue sampling, restricted snapshots, homography meters | `backend/services/analytics_engine.py`, `distance_calibration.py` | Implemented and tested |
| REQ-09 | Camera health monitoring | Lightweight 64×48 grayscale stats (online, stale, frozen, blocked, low visibility) | `backend/services/camera_health.py` | Implemented and tested |
| REQ-10 | QR wireless mobile camera (WebRTC + local HTTPS cert) | Smart LAN IP filter, virtual adapter deprioritization, `/diagnostics`, `generate_local_https_cert.py` | `backend/routers/pairing.py`, `src/routes/(app)/pairing/+page.svelte`, `scripts/generate_local_https_cert.py` | Implemented but awaiting validation (requires physical phone) |
| REQ-11 | Synthetic pharmacy dataset, frame extraction & validator | 10-class COCO generator with negatives & SHA-256 dedup, `extract_frames.py`, split validator | `scripts/generate_synthetic_pharmacy.py`, `extract_frames.py`, `prepare_dataset_manifest.py` | Implemented and tested |
| REQ-12 | Product activity intelligence | Temporal state machine (`product_removed`, `product_returned`, `product_relocated`, `product_handover`, `restocking_activity`), uncertainty flags | `backend/services/product_intelligence.py`, `routers/pos.py` | Implemented and tested |
| REQ-13 | Cash-counter intelligence | Counter occupancy, unattended alerts, drawer open/close, unmatched drawer alerts (`needs_review`, never accuses theft) | `backend/services/cash_counter_intelligence.py`, `routers/pos.py` | Implemented and tested |
| REQ-14 | OpenVINO, NNCF, YOLOX-Nano, NanoDet-Plus benchmarks | Planned in isolated `.venv-opt` | `docs/MODEL_STRATEGY.md` | Blocked (no network access inside sandbox for PyPI/model downloads) |
| REQ-15 | Custom pharmacy model fine-tuning | Training config prepared (`configs/train_pharmacy_yolox_nano.yaml`); not trained yet | `configs/train_pharmacy_yolox_nano.yaml`, `docs/DATASET_STRATEGY.md` | Pending (requires real dataset & GPU training env) |
| REQ-16 | Local Windows setup, startup & shutdown | `setup.ps1`, `start-local.bat`, `stop-local.bat`, `start.bat`, `stop.bat` | Root scripts | Implemented and tested |
