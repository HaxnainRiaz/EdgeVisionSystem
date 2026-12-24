r"""
Visualize COCO bounding boxes on sample images and emit a Dataset Quality Report.

Usage:
    backend\.venv\Scripts\python.exe scripts\visualize_coco_annotations.py --coco backend\data\synthetic_sample\annotations_coco.json --images backend\data\synthetic_sample\images --out backend\data\synthetic_sample\qa --samples 6
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import cv2


def generate_qa_report(coco_path: Path, images_dir: Path, out_dir: Path, max_samples: int = 6) -> dict:
    data = json.loads(coco_path.read_text(encoding="utf-8"))
    images = data.get("images", [])
    annotations = data.get("annotations", [])
    categories = {c["id"]: c["name"] for c in data.get("categories", [])}

    out_dir.mkdir(parents=True, exist_ok=True)
    by_img: dict[int, list[dict]] = {}
    cat_counts: Counter[str] = Counter()
    areas: list[float] = []

    for ann in annotations:
        by_img.setdefault(ann["image_id"], []).append(ann)
        cat_counts[categories.get(ann["category_id"], str(ann["category_id"]))] += 1
        areas.append(float(ann.get("area", ann["bbox"][2] * ann["bbox"][3])))

    rendered = 0
    for im in images[:max_samples]:
        src = images_dir / im["file_name"]
        if not src.exists():
            continue
        frame = cv2.imread(str(src))
        if frame is None:
            continue
        for ann in by_img.get(im["id"], []):
            x, y, w, h = [int(v) for v in ann["bbox"]]
            label = categories.get(ann["category_id"], str(ann["category_id"]))
            cv2.rectangle(frame, (x, y), (x + w, y + h), (40, 210, 60), 2)
            cv2.putText(frame, label, (x, max(14, y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (40, 210, 60), 1, cv2.LINE_AA)
        cv2.imwrite(str(out_dir / f"qa_{im['file_name']}"), frame)
        rendered += 1

    negatives = sum(1 for im in images if im.get("is_negative"))
    report = {
        "total_images": len(images),
        "positive_images": len(images) - negatives,
        "negative_images": negatives,
        "total_annotations": len(annotations),
        "duplicates_skipped": data.get("info", {}).get("duplicates_skipped", 0),
        "class_distribution": dict(cat_counts.most_common()),
        "avg_bbox_area_px": round(sum(areas) / len(areas), 1) if areas else 0.0,
        "min_bbox_area_px": round(min(areas), 1) if areas else 0.0,
        "max_bbox_area_px": round(max(areas), 1) if areas else 0.0,
        "qa_images_rendered": rendered,
    }
    report_path = out_dir / "dataset_quality_report.json"
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Dataset QA report written to {report_path} ({rendered} visual samples rendered)")
    return report


def main():
    parser = argparse.ArgumentParser(description="Render COCO annotation previews and dataset quality report.")
    parser.add_argument("--coco", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/qa"))
    parser.add_argument("--samples", type=int, default=6)
    args = parser.parse_args()
    generate_qa_report(args.coco, args.images, args.out, max_samples=args.samples)


if __name__ == "__main__":
    main()
