# Model Strategy

## Current Verified Baseline
| Model | Format | Size | SHA-256 | Supported Classes |
| --- | --- | --- | --- | --- |
| `yolo11n` | ONNX FP32 | 10.24 MB | `7BD4763B...49AA224` | COCO-80 |
| `yolo11n` | ONNX INT8 | 3.09 MB | `9060B3B4...D4D17F58` | COCO-80 |

Full hashes and sources are tracked in `models/registry.json`.

## Honest Limitation Statement
Pretrained COCO-80 models **DO** detect:
- `person`, `backpack`, `handbag`, `suitcase`, `bottle`, `cup`, `cell phone`, `laptop`, `chair`, `bench`, `dining table`, `knife`, `scissors`.

Pretrained COCO-80 models **DO NOT** detect custom pharmacy classes:
- Medicine boxes, blister packs, medicine packets, cash drawers, visible currency, receipts, or shopping baskets (unless custom fine-tuned).

The system never claims support for classes not present in the loaded model's class map.

## Inference Engine & Hardware Compatibility
- **Current Runtime:** ONNX Runtime (`ORT_ENABLE_ALL`, `intra_op_num_threads=4`, `inter_op_num_threads=1` on CPU).
- **Hardware Detection:** `backend/services/model_manager.py` automatically detects Hailo-8L, CUDA, CoreML, TFLite, x86_64 CPU (prefers FP32), and ARM64 CPU (prefers INT8).
- **Planned Optimization Path (separate virtual environment):**
  - Evaluate **YOLOX-Nano** (Apache-2.0) and **NanoDet-Plus** (Apache-2.0) against `yolo11n.onnx`.
  - Use **OpenVINO** + **NNCF INT8** quantization on Intel x86_64 CPUs (especially Intel Core i5-7300U / HD 620).
  - Keep training (`PyTorch`) and optimization (`OpenVINO`/`NNCF`) in isolated virtual environments so the production runtime stays lightweight.
