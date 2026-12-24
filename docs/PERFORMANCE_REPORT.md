# Performance Report

## Measured Host Environment (2026-12-24)
- **OS:** Windows 11 64-bit (`10.0.26300`)
- **CPU:** Intel64 Family 6 Model 166 Stepping 0 (12 logical CPUs)
- **Free Disk (C:):** 48.25 GB / 209.81 GB
- **Runtime:** Python 3.12.10, ONNX Runtime 1.32.0 (`CPUExecutionProvider`, `ORT_ENABLE_ALL`, `intra_op=4`, `inter_op=1`)
- **Target Deployment Hardware Profile:** `low_end` in `config/profiles.json` targets Intel Core i5-7300U (2C/4T), 8 GB RAM, Intel HD Graphics 620, Windows 10 64-bit.

## Measured ONNX Runtime Inference Benchmark (640×640, 3 warmup, 15 timed runs)

| Model | Size | Avg Latency | p50 Latency | p95 Latency | Max Throughput | Process RSS |
| --- | --- | --- | --- | --- | --- | --- |
| `yolo11n.onnx` (FP32) | 10.24 MB | **36.6 ms** | **36.0 ms** | **40.4 ms** | **27.31 FPS** | **154.3 MB** |
| `yolo11n_int8.onnx` (INT8 QDQ) | 3.09 MB | 95.0 ms | 91.3 ms | 138.9 ms | 10.52 FPS | 167.3 MB |

*Finding:* On x86_64 CPU, `yolo11n.onnx` (FP32) is **2.54× faster** at p50 and uses slightly less RSS than `yolo11n_int8.onnx` (QDQ), confirming the hardware-aware selection in `backend/services/model_manager.py`.

## Measured CPU Thread-Count Sweep (640×640, 2 warmup, 10 timed runs)

| Model | Threads | Avg Latency | p50 Latency | Throughput |
| --- | --- | --- | --- | --- |
| `yolo11n.onnx` (FP32) | 1 | 105.7 ms | 103.8 ms | 9.46 FPS |
| `yolo11n.onnx` (FP32) | 2 | 72.1 ms | 70.1 ms | 13.87 FPS |
| `yolo11n.onnx` (FP32) | **4** | **52.6 ms** | **52.9 ms** | **19.00 FPS** |
| `yolo11n.onnx` (FP32) | 6 | 56.4 ms | 58.7 ms | 17.74 FPS |
| `yolo11n_int8.onnx` (INT8 QDQ) | 1 | 175.5 ms | 177.9 ms | 5.70 FPS |
| `yolo11n_int8.onnx` (INT8 QDQ) | 2 | 139.8 ms | 135.1 ms | 7.15 FPS |
| `yolo11n_int8.onnx` (INT8 QDQ) | 4 | 119.0 ms | 120.2 ms | 8.41 FPS |
| `yolo11n_int8.onnx` (INT8 QDQ) | 6 | 171.0 ms | 161.6 ms | 5.85 FPS |

*Note:* 4 intra-op threads is optimal for both models on this host; 6 threads regresses due to contention. OpenVINO, YOLOX-Nano, and NanoDet-Plus downloads require network access and remain pending in an isolated `.venv-opt` environment.

## Optimization Note for Target i5-7300U (8 GB RAM)
- Use the `low_end` (`low_resource`) profile: 640×360 capture, 10 preview FPS, 4 detect FPS, `intra_op_threads=2`, motion-triggered inference, and 1-slot frame buffers to leave CPU/RAM headroom for pharmacy billing software.
- Note: The numbers above were measured on the 12-thread development host; expect higher latencies on a 2C/4T i5-7300U until directly measured on that machine.
