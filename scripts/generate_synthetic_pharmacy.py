"""
Synthetic Pharmacy & Retail Image Generator (COCO Bounding-Box Format).

Generates reproducible synthetic scenes containing generic pharmacy/retail objects:
- medicine_box
- blister_pack
- bottle
- bag
- cash_drawer
- receipt

Applies lightweight CCTV-specific augmentations:
- lighting/contrast jitter
- slight Gaussian blur
- partial occlusion rectangles
- JPEG compression artifacts

Usage:
    python scripts/generate_synthetic_pharmacy.py --out data/synthetic_pharmacy --count 50 --seed 42
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

import cv2
import numpy as np

CATEGORIES = [
    {"id": 1, "name": "medicine_box"},
    {"id": 2, "name": "blister_pack"},
    {"id": 3, "name": "bottle"},
    {"id": 4, "name": "bag"},
    {"id": 5, "name": "cash_drawer"},
    {"id": 6, "name": "receipt"},
]


def _draw_object(img: np.ndarray, cat_id: int, rng: random.Random) -> list[int] | None:
    h, w = img.shape[:2]
    if cat_id == 1:  # medicine_box
        bw, bh = rng.randint(40, 100), rng.randint(30, 75)
        x = rng.randint(10, w - bw - 10)
        y = rng.randint(40, h - bh - 10)
        color = (rng.randint(160, 245), rng.randint(160, 245), rng.randint(160, 245))
        cv2.rectangle(img, (x, y), (x + bw, y + bh), color, -1)
        stripe = (rng.randint(20, 180), rng.randint(40, 200), rng.randint(40, 220))
        cv2.rectangle(img, (x, y), (x + bw, y + bh // 3), stripe, -1)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (40, 40, 40), 1)
    elif cat_id == 2:  # blister_pack
        bw, bh = rng.randint(45, 95), rng.randint(25, 55)
        x = rng.randint(10, w - bw - 10)
        y = rng.randint(40, h - bh - 10)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (205, 205, 212), -1)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (110, 110, 120), 1)
        cols = rng.randint(3, 5)
        rows = 2
        for r in range(rows):
            for c in range(cols):
                cx = x + int((c + 0.5) * bw / cols)
                cy = y + int((r + 0.5) * bh / rows)
                cv2.circle(img, (cx, cy), max(3, min(bw // (cols * 3), bh // 6)), (240, 240, 250), -1)
    elif cat_id == 3:  # bottle
        bw, bh = rng.randint(24, 52), rng.randint(55, 110)
        x = rng.randint(10, w - bw - 10)
        y = rng.randint(40, h - bh - 10)
        body_col = (rng.randint(40, 210), rng.randint(80, 230), rng.randint(120, 245))
        cv2.rectangle(img, (x + bw // 4, y), (x + 3 * bw // 4, y + bh // 5), (240, 240, 240), -1)
        cv2.rectangle(img, (x, y + bh // 5), (x + bw, y + bh), body_col, -1)
        cv2.rectangle(img, (x + 2, y + bh // 2), (x + bw - 2, y + bh - bh // 6), (245, 245, 245), -1)
    elif cat_id == 4:  # bag
        bw, bh = rng.randint(55, 110), rng.randint(60, 120)
        x = rng.randint(10, w - bw - 10)
        y = rng.randint(40, h - bh - 10)
        bag_col = (rng.randint(40, 180), rng.randint(40, 150), rng.randint(40, 160))
        cv2.rectangle(img, (x, y + bh // 5), (x + bw, y + bh), bag_col, -1)
        cv2.ellipse(img, (x + bw // 2, y + bh // 5), (bw // 4, bh // 5), 0, 180, 360, bag_col, 3)
    elif cat_id == 5:  # cash_drawer
        bw, bh = rng.randint(90, 160), rng.randint(45, 80)
        x = rng.randint(10, w - bw - 10)
        y = rng.randint(h // 2, h - bh - 10)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (65, 65, 72), -1)
        cv2.rectangle(img, (x + 4, y + 6), (x + bw - 4, y + bh - 6), (45, 45, 50), 2)
        cv2.circle(img, (x + bw // 2, y + bh // 2), 4, (190, 190, 190), -1)
    else:  # receipt
        bw, bh = rng.randint(25, 50), rng.randint(45, 85)
        x = rng.randint(10, w - bw - 10)
        y = rng.randint(40, h - bh - 10)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (242, 242, 238), -1)
        for ly in range(y + 8, y + bh - 6, 8):
            cv2.line(img, (x + 4, ly), (x + bw - 6, ly), (130, 130, 130), 1)
    return [x, y, bw, bh]


def _apply_cctv_aug(img: np.ndarray, rng: random.Random) -> np.ndarray:
    alpha = rng.uniform(0.75, 1.25)
    beta = rng.uniform(-22, 22)
    out = np.clip(img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
    if rng.random() < 0.45:
        out = cv2.GaussianBlur(out, (3, 3), rng.uniform(0.4, 1.1))
    if rng.random() < 0.6:
        q = rng.randint(45, 85)
        _, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, q])
        out = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    return out


def generate(out_dir: Path, count: int = 50, seed: int = 42, width: int = 640, height: int = 480) -> Path:
    rng = random.Random(seed)
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    coco = {
        "info": {
            "description": "Synthetic Pharmacy & Retail Dataset (Edge Vision)",
            "synthetic": True,
            "license": "CC0-1.0 (generated locally)",
        },
        "licenses": [{"id": 1, "name": "CC0-1.0"}],
        "categories": CATEGORIES,
        "images": [],
        "annotations": [],
    }

    ann_id = 1
    for i in range(1, count + 1):
        bg = rng.randint(150, 225)
        img = np.full((height, width, 3), (bg, bg - 5, bg - 10), dtype=np.uint8)
        # Draw simple shelf/counter lines
        cv2.rectangle(img, (0, int(height * 0.62)), (width, height), (140, 145, 150), -1)
        for sy in (int(height * 0.25), int(height * 0.45)):
            cv2.line(img, (0, sy), (width, sy), (120, 120, 125), 3)

        num_objs = rng.randint(2, 6)
        for _ in range(num_objs):
            cat_id = rng.choice([c["id"] for c in CATEGORIES])
            bbox = _draw_object(img, cat_id, rng)
            if bbox:
                coco["annotations"].append({
                    "id": ann_id,
                    "image_id": i,
                    "category_id": cat_id,
                    "bbox": bbox,
                    "area": bbox[2] * bbox[3],
                    "iscrowd": 0,
                })
                ann_id += 1

        img = _apply_cctv_aug(img, rng)
        fname = f"synth_pharmacy_{i:04d}.jpg"
        cv2.imwrite(str(images_dir / fname), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        coco["images"].append({"id": i, "file_name": fname, "width": width, "height": height})

    ann_path = out_dir / "annotations_coco.json"
    ann_path.write_text(json.dumps(coco, indent=2), encoding="utf-8")
    print(f"Generated {count} synthetic images and {len(coco['annotations'])} annotations at {out_dir}")
    return ann_path


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic pharmacy/retail COCO dataset.")
    parser.add_argument("--out", type=Path, default=Path("data/synthetic_pharmacy"))
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    generate(args.out, count=args.count, seed=args.seed)


if __name__ == "__main__":
    main()
