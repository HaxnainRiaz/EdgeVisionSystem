"""
Synthetic Pharmacy & Retail Image Generator (COCO Bounding-Box Format).

Generates reproducible synthetic scenes with up to 10 retail/pharmacy classes:
1. medicine_box        6. shopping_basket
2. blister_pack        7. product_package
3. medicine_bottle     8. receipt
4. medicine_packet     9. cash_drawer
5. shopping_bag       10. visible_currency

Supports:
- Configurable count (hundreds or thousands of images)
- Negative (background-only) examples via --negatives
- CCTV augmentations: brightness/contrast jitter, Gaussian blur, partial occlusion, JPEG compression
- SHA-256 duplicate tracking in metadata

Usage:
    python scripts/generate_synthetic_pharmacy.py --out data/synthetic_pharmacy --count 200 --negatives 20 --seed 42
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from pathlib import Path

import cv2
import numpy as np

CATEGORIES = [
    {"id": 1, "name": "medicine_box"},
    {"id": 2, "name": "blister_pack"},
    {"id": 3, "name": "medicine_bottle"},
    {"id": 4, "name": "medicine_packet"},
    {"id": 5, "name": "shopping_bag"},
    {"id": 6, "name": "shopping_basket"},
    {"id": 7, "name": "product_package"},
    {"id": 8, "name": "receipt"},
    {"id": 9, "name": "cash_drawer"},
    {"id": 10, "name": "visible_currency"},
]


def _draw_object(img: np.ndarray, cat_id: int, rng: random.Random) -> list[int]:
    h, w = img.shape[:2]
    if cat_id in (1, 4, 7):  # medicine_box / medicine_packet / product_package
        bw, bh = rng.randint(36, 105), rng.randint(26, 78)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(35, h - bh - 8)
        base = (rng.randint(140, 245), rng.randint(140, 245), rng.randint(140, 245))
        cv2.rectangle(img, (x, y), (x + bw, y + bh), base, -1)
        stripe = (rng.randint(20, 200), rng.randint(30, 210), rng.randint(30, 220))
        cv2.rectangle(img, (x, y), (x + bw, y + max(8, bh // 3)), stripe, -1)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (45, 45, 45), 1)
    elif cat_id == 2:  # blister_pack
        bw, bh = rng.randint(44, 96), rng.randint(24, 52)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(35, h - bh - 8)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (205, 205, 215), -1)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (105, 105, 115), 1)
        cols = rng.randint(3, 5)
        for r in range(2):
            for c in range(cols):
                cx = x + int((c + 0.5) * bw / cols)
                cy = y + int((r + 0.5) * bh / 2)
                cv2.circle(img, (cx, cy), max(3, min(bw // (cols * 3), bh // 6)), (242, 242, 252), -1)
    elif cat_id == 3:  # medicine_bottle
        bw, bh = rng.randint(22, 52), rng.randint(52, 112)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(35, h - bh - 8)
        body = (rng.randint(40, 210), rng.randint(80, 230), rng.randint(110, 245))
        cv2.rectangle(img, (x + bw // 4, y), (x + 3 * bw // 4, y + bh // 5), (240, 240, 240), -1)
        cv2.rectangle(img, (x, y + bh // 5), (x + bw, y + bh), body, -1)
        cv2.rectangle(img, (x + 2, y + bh // 2), (x + bw - 2, y + bh - bh // 6), (245, 245, 245), -1)
    elif cat_id == 5:  # shopping_bag
        bw, bh = rng.randint(52, 112), rng.randint(58, 118)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(35, h - bh - 8)
        col = (rng.randint(40, 180), rng.randint(40, 150), rng.randint(40, 170))
        cv2.rectangle(img, (x, y + bh // 5), (x + bw, y + bh), col, -1)
        cv2.ellipse(img, (x + bw // 2, y + bh // 5), (bw // 4, bh // 5), 0, 180, 360, col, 3)
    elif cat_id == 6:  # shopping_basket
        bw, bh = rng.randint(75, 140), rng.randint(45, 85)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(h // 3, h - bh - 8)
        col = (rng.randint(30, 190), rng.randint(30, 190), rng.randint(120, 240))
        cv2.rectangle(img, (x, y + bh // 4), (x + bw, y + bh), col, -1)
        cv2.line(img, (x + 8, y + bh // 4), (x + bw - 8, y), (40, 40, 40), 3)
    elif cat_id == 8:  # receipt
        bw, bh = rng.randint(24, 48), rng.randint(44, 84)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(35, h - bh - 8)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (242, 242, 238), -1)
        for ly in range(y + 8, y + bh - 6, 8):
            cv2.line(img, (x + 4, ly), (x + bw - 6, ly), (130, 130, 130), 1)
    elif cat_id == 9:  # cash_drawer
        bw, bh = rng.randint(90, 165), rng.randint(44, 80)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(h // 2, h - bh - 8)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (65, 65, 72), -1)
        cv2.rectangle(img, (x + 4, y + 6), (x + bw - 4, y + bh - 6), (45, 45, 50), 2)
        cv2.circle(img, (x + bw // 2, y + bh // 2), 4, (190, 190, 190), -1)
    else:  # visible_currency
        bw, bh = rng.randint(38, 72), rng.randint(18, 34)
        x = rng.randint(8, w - bw - 8)
        y = rng.randint(h // 2, h - bh - 8)
        cv2.rectangle(img, (x, y), (x + bw, y + bh), (110, 175, 115), -1)
        cv2.rectangle(img, (x + 3, y + 3), (x + bw - 3, y + bh - 3), (70, 125, 75), 1)
    return [x, y, bw, bh]


def _apply_cctv_aug(img: np.ndarray, rng: random.Random) -> np.ndarray:
    alpha = rng.uniform(0.72, 1.28)
    beta = rng.uniform(-24, 24)
    out = np.clip(img.astype(np.float32) * alpha + beta, 0, 255).astype(np.uint8)
    if rng.random() < 0.35:
        out = cv2.GaussianBlur(out, (3, 3), rng.uniform(0.4, 1.1))
    if rng.random() < 0.25:
        h, w = out.shape[:2]
        ow, oh = rng.randint(18, 48), rng.randint(18, 48)
        ox, oy = rng.randint(0, w - ow), rng.randint(0, h - oh)
        cv2.rectangle(out, (ox, oy), (ox + ow, oy + oh), (70, 70, 75), -1)
    if rng.random() < 0.6:
        q = rng.randint(45, 85)
        _, enc = cv2.imencode(".jpg", out, [cv2.IMWRITE_JPEG_QUALITY, q])
        out = cv2.imdecode(enc, cv2.IMREAD_COLOR)
    return out


def generate(
    out_dir: Path,
    count: int = 50,
    negatives: int = 5,
    seed: int = 42,
    width: int = 640,
    height: int = 480,
) -> Path:
    rng = random.Random(seed)
    images_dir = out_dir / "images"
    images_dir.mkdir(parents=True, exist_ok=True)

    coco = {
        "info": {
            "description": "Synthetic Pharmacy & Retail Dataset (Edge Vision, 10 classes + negatives)",
            "synthetic": True,
            "license": "CC0-1.0 (generated locally)",
        },
        "licenses": [{"id": 1, "name": "CC0-1.0"}],
        "categories": CATEGORIES,
        "images": [],
        "annotations": [],
    }

    ann_id = 1
    img_id = 1
    hashes: set[str] = set()
    duplicates_skipped = 0

    total = count + negatives
    for idx in range(total):
        is_neg = idx >= count
        bg = rng.randint(135, 230)
        img = np.full((height, width, 3), (bg, max(0, bg - 6), max(0, bg - 12)), dtype=np.uint8)
        cv2.rectangle(img, (0, int(height * 0.62)), (width, height), (140, 145, 150), -1)
        for sy in (int(height * 0.25), int(height * 0.45)):
            cv2.line(img, (0, sy), (width, sy), (120, 120, 125), 3)

        anns_here = []
        if not is_neg:
            for _ in range(rng.randint(2, 6)):
                cat_id = rng.choice([c["id"] for c in CATEGORIES])
                bbox = _draw_object(img, cat_id, rng)
                anns_here.append({
                    "category_id": cat_id,
                    "bbox": bbox,
                    "area": bbox[2] * bbox[3],
                    "iscrowd": 0,
                })

        img = _apply_cctv_aug(img, rng)
        ok, enc = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            continue
        raw = enc.tobytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest in hashes:
            duplicates_skipped += 1
            continue
        hashes.add(digest)

        prefix = "neg" if is_neg else "pos"
        fname = f"synth_pharmacy_{prefix}_{img_id:05d}.jpg"
        (images_dir / fname).write_bytes(raw)
        coco["images"].append({
            "id": img_id,
            "file_name": fname,
            "width": width,
            "height": height,
            "is_negative": is_neg,
            "sha256": digest,
        })
        for a in anns_here:
            a["id"] = ann_id
            a["image_id"] = img_id
            coco["annotations"].append(a)
            ann_id += 1
        img_id += 1

    coco["info"]["duplicates_skipped"] = duplicates_skipped
    ann_path = out_dir / "annotations_coco.json"
    ann_path.write_text(json.dumps(coco, indent=2), encoding="utf-8")
    print(f"Generated {len(coco['images'])} images ({count} pos + {negatives} neg req), {len(coco['annotations'])} annotations, {duplicates_skipped} duplicates skipped -> {out_dir}")
    return ann_path


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic pharmacy/retail COCO dataset.")
    parser.add_argument("--out", type=Path, default=Path("data/synthetic_pharmacy"))
    parser.add_argument("--count", type=int, default=20)
    parser.add_argument("--negatives", type=int, default=4)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    generate(args.out, count=args.count, negatives=args.negatives, seed=args.seed)


if __name__ == "__main__":
    main()
