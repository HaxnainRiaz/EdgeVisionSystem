# Dataset Strategy (Pharmacy & Retail)

No custom pharmacy dataset is currently included in this repository. No custom model has been trained or validated yet.

## Supported Data Acquisition Workflow
1. **Public Dataset Subsets (Licensed Only):**
   - **COCO** (CC BY 4.0 annotations): `person`, `backpack`, `handbag`, `suitcase`, `bottle`, `cup`, `cell phone`.
   - **Open Images** (CC BY 4.0 / verify per image): supplementary retail bags, bottles, boxes.
   - **SKU-110K**: research-only evaluation within its licensing restrictions.
2. **Synthetic Pharmacy & Retail Data Generation:**
   - `scripts/generate_synthetic_pharmacy.py` creates reproducible synthetic scenes of generic medicine boxes, blister packs, shelves, counters, bags, and drawers with exact COCO-format bounding boxes.
   - Applies CCTV-specific augmentations: brightness/contrast jitter, Gaussian blur, mild compression artifacts, perspective distortion, and partial occlusion.
3. **Manifest & Validation:**
   - `scripts/prepare_dataset_manifest.py` validates COCO JSON annotations, tracks dataset sources/licenses, checks image dimensions, and performs deterministic train/val/test splits.
4. **Custom Fine-Tuning Workflow (Separate Training Env):**
   - Use an isolated `.venv-train` with PyTorch on a GPU machine (do NOT run heavy training workloads on the i5-7300U 8 GB RAM laptop).
   - Export fine-tuned checkpoints to ONNX, record SHA-256 in `models/registry.json`, and validate on consent-based mock pharmacy recordings before deployment.
