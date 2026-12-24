# Dataset Strategy (Pharmacy & Retail)

No custom pharmacy dataset is currently included in this repository. No custom model has been trained or validated yet.

## Supported Data Acquisition Workflow
1. **Public Dataset Subsets (Licensed Only):**
   - **COCO** (CC BY 4.0 annotations): `person`, `backpack`, `handbag`, `suitcase`, `bottle`, `cup`, `cell phone`.
   - **Open Images** (CC BY 4.0 / verify per image): supplementary retail bags, bottles, boxes.
   - **SKU-110K**: research-only evaluation within its licensing restrictions.
2. **Synthetic Pharmacy & Retail Data Generation (`scripts/generate_synthetic_pharmacy.py`):**
   - Generates configurable counts (hundreds or thousands) across **10 classes**: `medicine_box`, `blister_pack`, `medicine_bottle`, `medicine_packet`, `shopping_bag`, `shopping_basket`, `product_package`, `receipt`, `cash_drawer`, `visible_currency`.
   - Supports background-only **negative examples** (`--negatives`), SHA-256 duplicate removal, lighting/contrast jitter, Gaussian blur, partial occlusion, and JPEG compression artifacts.
3. **Mock Recording Frame Extraction (`scripts/extract_frames.py`):**
   - Extracts frames at configurable FPS from consent-based mock pharmacy recordings with `extraction_manifest.json`.
4. **Manifest & Validation (`scripts/prepare_dataset_manifest.py`):**
   - Validates COCO JSON annotations, tracks dataset sources/licenses, checks image dimensions/presence, and performs deterministic train/val/test splits.
5. **Custom Fine-Tuning Workflow (`configs/train_pharmacy_yolox_nano.yaml`):**
   - Prepared configuration for GPU execution in an isolated `.venv-train` with PyTorch (checkpointing, early stopping, CCTV augmentations, ONNX/OpenVINO/NNCF INT8 export targets).
   - **Status:** Prepared only — NO custom model has been trained or evaluated yet.
