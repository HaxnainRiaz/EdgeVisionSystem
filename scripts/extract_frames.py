r"""
Extract frames from consent-based mock pharmacy recordings for annotation.

Usage:
    backend\.venv\Scripts\python.exe scripts\extract_frames.py --video sample.mp4 --out data/extracted --fps 1.0 --max-frames 200
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import cv2


def extract_frames(video_path: Path, out_dir: Path, target_fps: float = 1.0, max_frames: int = 200) -> dict:
    if not video_path.exists():
        raise FileNotFoundError(f"Video not found: {video_path}")

    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open video: {video_path}")

    src_fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    step = max(1, int(round(src_fps / max(target_fps, 0.1))))
    saved: list[str] = []
    idx = 0

    try:
        while len(saved) < max_frames:
            ok, frame = cap.read()
            if not ok:
                break
            if idx % step == 0:
                fname = f"{video_path.stem}_f{idx:06d}.jpg"
                cv2.imwrite(str(out_dir / fname), frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
                saved.append(fname)
            idx += 1
    finally:
        cap.release()

    meta = {
        "source_video": str(video_path),
        "source_fps": round(src_fps, 2),
        "target_fps": target_fps,
        "frames_extracted": len(saved),
        "files": saved,
    }
    (out_dir / "extraction_manifest.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    print(f"Extracted {len(saved)} frames from {video_path.name} -> {out_dir}")
    return meta


def main():
    parser = argparse.ArgumentParser(description="Extract frames from mock pharmacy video recordings.")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--out", type=Path, default=Path("data/extracted_frames"))
    parser.add_argument("--fps", type=float, default=1.0)
    parser.add_argument("--max-frames", type=int, default=200)
    args = parser.parse_args()
    extract_frames(args.video, args.out, target_fps=args.fps, max_frames=args.max_frames)


if __name__ == "__main__":
    main()
