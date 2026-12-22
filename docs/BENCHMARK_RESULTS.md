# Performance Optimization & Benchmark Results

## Hardware Measured
- **OS:** Windows 10/11 64-bit
- **Machine measured on:** 6 physical / 12 logical cores, 23.61 GB RAM, CPU-only (`AzureExecutionProvider`, `CPUExecutionProvider`)
- **Note:** Target deployment hardware (Intel Core i5-7300U, 8 GB RAM) has 2 cores / 4 threads; `PerformanceManager` defaults to `balanced` (`640x480`, 15 preview FPS, 5 detect FPS, JPEG q=65) and `low_resource` (`640x360`, 10 preview FPS, 4 detect FPS, JPEG q=55) to keep total CPU below 75%.

## Before vs. After Measurements (Real Measured Numbers)

| Metric | Before | After | Improvement |
| --- | --- | --- | --- |
| **YOLO11n Model Selection (x86_64 CPU)** | `yolo11n_int8.onnx` (`p50 = 126.5 ms`, `7.92 FPS` max) | `yolo11n.onnx` FP32 (`p50 = 94.0 ms`, `8.99 FPS` max) | **25.7% lower p50 latency** |
| **ONNX Threading (`yolo11n_int8`, 640x640)** | Default (`intra_op=1` equivalent `272.2 ms`) | `ORT_ENABLE_ALL`, `intra_op=4, inter_op=1` (`126.5 ms` INT8 / `94.0 ms` FP32) | **2.15x–2.89x faster** |
| **JPEG Preview Encoding** | `1280x720 q=85` (`7.76 ms`) on every frame even with 0 viewers | `640x480 q=65` (`2.27 ms`) shared across viewers, **0 ms** when 0 viewers | **70.7% faster encode; 100% saved when idle** |
| **Preview Queue Lag** | `asyncio.Queue(maxsize=30)` (up to 30 stale frames queued) | `queue.Queue(maxsize=2)` dropping oldest frame | **Bounded < 2 frames** |
| **AI Inference Budget (Balanced Preset)** | 24 FPS requested × 126.5 ms = `3.04 s/s` (304% CPU saturation) | 5 FPS × 94.0 ms = `0.47 s/s` (**47% of 1 core**) | **84.5% reduction in AI CPU budget** |

