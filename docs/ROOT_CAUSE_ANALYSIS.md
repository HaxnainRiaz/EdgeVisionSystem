# Root Cause Analysis

| Issue | Root Cause Verified in Source | Fix Implemented |
| --- | --- | --- |
| **Excessive CPU & RAM** | Synchronous `cap.read()` + YOLO + JPEG encode in one loop at 24 FPS; `VideoCapture` without resize cap; INT8 QDQ slower than FP32 on x86_64 (`126.5 ms` vs `94.0 ms`); unthrottled `/preview`. | Decoupled 3-thread architecture (capture, on-demand shared JPEG preview, rate-limited AI inference); x86_64 prefers `onnx_fp32`; `PerformanceManager` with presets & hysteresis. |
| **Slow / Lagging Stream** | `asyncio.Queue(maxsize=30)` accumulated up to 30 stale frames; `put_nowait` called from non-event-loop thread; JPEG encoded even with 0 viewers. | 1-slot latest-frame buffer; bounded `queue.Queue(maxsize=2)` per viewer dropping oldest frame; JPEG encoded once only when `len(video_clients) > 0`. |
| **Analytics Not Recorded** | DuckDB stored naive local timestamps (`datetime.fromtimestamp`) while frontend queried UTC (`toISOString()`); `db_client.conn` lacked thread lock; MOG2 skipped stationary people. | Standardized UTC timestamps in DuckDB writer & `routers/analytics.py`; added `threading.RLock()` to `DuckDBClient`; MOG2 only skips when `len(last_seen) == 0`. |
| **Missing Mobile Pairing** | No WebRTC signaling or QR token lifecycle existed. | Added `routers/pairing.py` (`qrcode` + `aiortc`), `/mobile-camera/[token]` video-only WebRTC page, and `/pairing` dashboard UI. |

