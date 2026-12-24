"""
Dataset Validation & Deterministic Train/Val/Test Split Manifest Generator.

Validates COCO JSON annotation files, checks referenced images exist, tracks
license/source metadata, and outputs split manifests (no heavy ML dependencies).
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


def validate_and_split(
    coco_path: Path,
    images_dir: Path,
    out_dir: Path,
    train_ratio: float = 0.7,
    val_ratio: float = 0.15,
    seed: int = 42,
) -> dict:
    data = json.loads(coco_path.read_text(encoding="utf-8"))
    images = data.get("images", [])
    annotations = data.get("annotations", [])
    categories = data.get("categories", [])

    missing_files = [im["file_name"] for im in images if not (images_dir / im["file_name"]).exists()]
    if missing_files:
        raise FileNotFoundError(f"Missing {len(missing_files)} image files, e.g. {missing_files[:3]}")

    cat_counts: dict[str, int] = {}
    cat_map = {c["id"]: c["name"] for c in categories}
    for ann in annotations:
        name = cat_map.get(ann["category_id"], str(ann["category_id"]))
        cat_counts[name] = cat_counts.get(name, 0) + 1

    rng = random.Random(seed)
    shuffled = list(images)
    rng.shuffle(shuffled)
    n = len(shuffled)
    n_train = int(n * train_ratio)
    n_val = int(n * val_ratio)

    splits = {
        "train": [im["id"] for im in shuffled[:n_train]],
        "val": [im["id"] for im in shuffled[n_train:n_train + n_val]],
        "test": [im["id"] for im in shuffled[n_train + n_val:]],
    }

    manifest = {
        "source_annotations": str(coco_path),
        "license_info": data.get("info", {}),
        "num_images": n,
        "num_annotations": len(annotations),
        "category_counts": cat_counts,
        "split_sizes": {k: len(v) for k, v in splits.items()},
        "splits": splits,
        "seed": seed,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "dataset_manifest.json"
    out_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(f"Validated {n} images, {len(annotations)} annotations -> {out_path}")
    return manifest


def main():
    parser = argparse.ArgumentParser(description="Validate COCO dataset and generate split manifest.")
    parser.add_argument("--coco", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/manifests"))
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    validate_and_split(args.coco, args.images, args.out, seed=args.seed)


if __name__ == "__main__":
    main()
