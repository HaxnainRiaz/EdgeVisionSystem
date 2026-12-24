# Test Report (2026-12-24)

## Baseline Suite (Before Changes)
- Command: `backend\.venv\Scripts\pytest.exe -v` (125 tests collected)
- Result: **118 passed, 4 skipped, 3 failed** (73.60s)
- Root cause of 3 failures: stale mock assertions in `backend/tests/test_cameras.py` expecting `cv2.VideoCapture(source)` without the Windows `cv2.CAP_DSHOW` (`700`) backend argument.

## Targeted Verification Suite (After Changes)
- Command: `backend\.venv\Scripts\pytest.exe tests/test_cameras.py tests/test_pos_and_events.py tests/test_store_monitoring.py -v`
- Result: **16 passed, 1 warning in 6.72s**
  - `tests/test_cameras.py` — 3/3 passed (fixed Windows `CAP_DSHOW` assertion).
  - `tests/test_pos_and_events.py` — 4/4 passed (cooldown deduplication, invalid event rejection, CCTV-only vs CCTV+POS correlation, human review status, `/api/pairing/diagnostics`).
  - `tests/test_store_monitoring.py` — 9/9 passed (line crossing, camera health monitor, performance presets, pairing lifecycle, pharmacy profile, daily reports, homography calibration, ID reassociation).

## Script Verification
- `scripts/generate_synthetic_pharmacy.py --count 10 --negatives 2 --seed 42` — generated 12 images (10 positive + 2 negative), 37 COCO annotations, 0 duplicates skipped.
- `scripts/prepare_dataset_manifest.py` — validated all 12 images and 37 annotations, wrote deterministic `dataset_manifest.json`.
- `scripts/visualize_coco_annotations.py` — rendered 6 bounding-box QA samples and wrote `dataset_quality_report.json`.
- `scripts/run_mock_pharmacy_e2e.py` — deterministic logic scenario: **15/15 expected events, 0 false alerts, precision = 1.0, recall = 1.0, elapsed = 0.49 ms**.
- `backend/requirements.lock.txt` — generated from `backend\.venv\Scripts\pip.exe freeze`.

## Known Limitations / Untested Areas
- Physical phone WebRTC live streaming over LAN HTTPS requires a real mobile device and local TLS certificate trust.
- No custom pharmacy model has been trained or evaluated yet; current baseline supports COCO-80 classes only.
- Frontend `pnpm test` / `pnpm build` was not re-run in this pass; run before final production packaging.
