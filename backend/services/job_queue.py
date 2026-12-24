"""
SQLite-backed video processing job queue.

Runs a single daemon worker thread that processes video tasks sequentially.
Uses the existing video_tasks table for state, adding progress tracking.
Crash-resilient: on startup, any 'processing' tasks are reset to 'pending'.
"""

import os
import cv2
import time
import json
import shutil
import sqlite3
import subprocess
import threading
from datetime import datetime
from typing import Optional
from services.analytics_engine import AnalyticsEngine
from services.duckdb_client import client as db_client
from services.event_engine import event_engine, RetailEvent
from config import settings

CACHE_DIR = "data/videos"
os.makedirs(CACHE_DIR, exist_ok=True)
FFMPEG_TRANSCODE_TIMEOUT_SECONDS = int(os.getenv("FFMPEG_TRANSCODE_TIMEOUT_SECONDS", "900"))
H264_TMP_SUFFIX = ".h264.tmp.mp4"


def _browser_playable_temp_path(output_path: str) -> str:
    """Return the temporary path used while transcoding browser-playable MP4s."""
    return f"{output_path}{H264_TMP_SUFFIX}"


def _remove_files(paths) -> None:
    """Best-effort cleanup for transient video files."""
    for path in paths:
        if not path or not os.path.exists(path):
            continue
        try:
            os.remove(path)
        except OSError as exc:
            print(f"[JobQueue] Could not remove temporary file {path}: {exc}")


def _make_browser_playable_mp4(source_path: str, output_path: str) -> None:
    """Transcode OpenCV output to H.264 MP4 for browser video players."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg is required to create browser-playable result videos")

    tmp_output_path = _browser_playable_temp_path(output_path)
    command = [
        ffmpeg,
        "-y",
        "-loglevel",
        "error",
        "-i",
        source_path,
        "-an",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "23",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        tmp_output_path,
    ]

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=FFMPEG_TRANSCODE_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired as exc:
        _remove_files((tmp_output_path,))
        raise RuntimeError(
            "Timed out while creating browser-playable result video "
            f"after {FFMPEG_TRANSCODE_TIMEOUT_SECONDS} seconds"
        ) from exc

    if result.returncode != 0:
        _remove_files((tmp_output_path,))
        detail = (result.stderr or result.stdout or "ffmpeg returned a non-zero exit code").strip()
        raise RuntimeError(f"Failed to create browser-playable result video: {detail}")

    os.replace(tmp_output_path, output_path)


def _dict_factory(cursor, row):
    """Convert sqlite rows into dictionaries keyed by column name."""
    return {col[0]: row[i] for i, col in enumerate(cursor.description)}


class VideoJobQueue:
    def __init__(self):
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._current_task_id: Optional[str] = None
        self._cancelled_tasks: set[str] = set()
        self._cancel_lock = threading.Lock()
        self._db_path = settings.database_path

    # ── Lifecycle ────────────────────────────────────────────

    def start(self):
        if self._running:
            return
        self._running = True
        self._recover_stale_tasks()
        self._thread = threading.Thread(target=self._worker_loop, daemon=True)
        self._thread.start()
        print("[JobQueue] Worker started.")

    def stop(self):
        self._running = False
        if self._thread:
            self._thread.join(timeout=5)
        print("[JobQueue] Worker stopped.")

    # ── Public API ───────────────────────────────────────────

    def get_queue_status(self) -> dict:
        conn = self._get_conn()
        try:
            processing = None
            if self._current_task_id:
                row = conn.execute(
                    "SELECT id, filename, progress FROM video_tasks WHERE id = ?",
                    (self._current_task_id,),
                ).fetchone()
                if row:
                    processing = {
                        "task_id": row["id"],
                        "filename": row["filename"],
                        "progress": row["progress"],
                    }

            pending_rows = conn.execute(
                "SELECT id, filename FROM video_tasks WHERE status = 'pending' ORDER BY created_at ASC"
            ).fetchall()
            pending = [{"task_id": r["id"], "filename": r["filename"]} for r in pending_rows]

            return {
                "queue_length": len(pending) + (1 if processing else 0),
                "processing": processing,
                "pending": pending,
            }
        finally:
            conn.close()

    def _is_cancelled(self, task_id: str) -> bool:
        with self._cancel_lock:
            return task_id in self._cancelled_tasks

    def _clear_cancelled(self, task_id: str) -> None:
        with self._cancel_lock:
            self._cancelled_tasks.discard(task_id)

    def _mark_cancelled(self, task_id: str, reason: str = "Stopped by user") -> None:
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE video_tasks SET status = 'cancelled', error_message = ? WHERE id = ?",
                (reason, task_id),
            )
            conn.commit()
        finally:
            conn.close()
            if self._current_task_id == task_id:
                self._current_task_id = None
            self._clear_cancelled(task_id)

    def cancel_task(self, task_id: str) -> dict:
        """Request stopping a currently processing or pending video task."""
        if self._current_task_id == task_id:
            with self._cancel_lock:
                self._cancelled_tasks.add(task_id)
            return {"status": "stopping", "task_id": task_id, "message": "Stop requested for active video task."}

        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT id, status FROM video_tasks WHERE id = ?",
                (task_id,),
            ).fetchone()
            if not row:
                return {"status": "not_found", "task_id": task_id}
            if row["status"] == "pending":
                conn.execute(
                    "UPDATE video_tasks SET status = 'cancelled', error_message = ? WHERE id = ?",
                    ("Stopped by user", task_id),
                )
                conn.commit()
                return {"status": "cancelled", "task_id": task_id, "message": "Pending task cancelled."}
            if row["status"] == "processing":
                with self._cancel_lock:
                    self._cancelled_tasks.add(task_id)
                conn.execute(
                    "UPDATE video_tasks SET status = 'cancelled', error_message = ? WHERE id = ?",
                    ("Stopped by user", task_id),
                )
                conn.commit()
                return {"status": "cancelled", "task_id": task_id, "message": "Task marked as stopped."}
            return {"status": row["status"], "task_id": task_id, "message": f"Task is already {row['status']}."}
        finally:
            conn.close()

    # ── Internal ─────────────────────────────────────────────

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._db_path)
        conn.row_factory = _dict_factory
        return conn

    def _recover_stale_tasks(self):
        conn = self._get_conn()
        try:
            cursor = conn.execute(
                "UPDATE video_tasks SET status = 'pending', progress = 0 WHERE status = 'processing'"
            )
            if cursor.rowcount > 0:
                print(f"[JobQueue] Recovered {cursor.rowcount} stale task(s).")
            conn.commit()
        finally:
            conn.close()

    def _worker_loop(self):
        while self._running:
            task = self._fetch_next_task()
            if task:
                self._process_task(task)
            else:
                time.sleep(2)

    def _fetch_next_task(self) -> Optional[dict]:
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT * FROM video_tasks WHERE status = 'pending' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None

            conn.execute(
                "UPDATE video_tasks SET status = 'processing', progress = 0 WHERE id = ?",
                (row["id"],),
            )
            conn.commit()
            self._current_task_id = row["id"]
            return row
        finally:
            conn.close()

    def _update_progress(self, task_id: str, progress: int):
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE video_tasks SET progress = ? WHERE id = ?",
                (min(progress, 100), task_id),
            )
            conn.commit()
        finally:
            conn.close()

    def _complete_task(self, task_id: str, duration_str: str, total_count: int, zone_counts: dict):
        conn = self._get_conn()
        try:
            conn.execute(
                """
                UPDATE video_tasks
                SET status = 'completed',
                    progress = 100,
                    completed_at = datetime('now'),
                    duration = ?,
                    format = 'mp4',
                    total_count = ?,
                    zone_counts = ?
                WHERE id = ?
                """,
                (duration_str, total_count, json.dumps(zone_counts), task_id),
            )
            conn.commit()
        finally:
            conn.close()
            self._current_task_id = None

    def _fail_task(self, task_id: str, error_msg: str):
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE video_tasks SET status = 'failed', error_message = ? WHERE id = ?",
                (error_msg, task_id),
            )
            conn.commit()
        finally:
            conn.close()
            self._current_task_id = None

    def _process_task(self, task: dict):
        """Run a queued video task and persist its processed output."""
        task_id = task["id"]
        input_path = os.path.join(CACHE_DIR, f"input_{task_id}.mp4")
        output_path = os.path.join(CACHE_DIR, f"output_{task_id}.mp4")
        raw_output_path = os.path.join(CACHE_DIR, f"output_{task_id}.raw.mp4")
        model_name = task.get("model_name") or "yolo11n"
        temp_output_path = _browser_playable_temp_path(output_path)
        _remove_files((output_path, raw_output_path, temp_output_path))

        zones_raw = task.get("zones") or "[]"
        zones = json.loads(zones_raw) if isinstance(zones_raw, str) else zones_raw

        classes_raw = task.get("classes") or "[]"
        full_frame_classes = json.loads(classes_raw) if isinstance(classes_raw, str) else classes_raw

        target_fps = task.get("fps") or 12
        conf_threshold = task.get("confidence_threshold") or 0.15

        print(f"[JobQueue] Processing task {task_id} ({task.get('filename', '?')})")

        cap = None
        out = None
        try:
            engine = AnalyticsEngine(
                model_name=model_name,
                zones=zones,
                full_frame_classes=full_frame_classes,
                mode="batch",
                camera_id=task_id,
                conf_threshold=conf_threshold
            )

            cap = cv2.VideoCapture(input_path)
            if not cap.isOpened():
                self._fail_task(task_id, f"Cannot open video file: {input_path}")
                return

            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            fps = cap.get(cv2.CAP_PROP_FPS)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
            duration_sec = total_frames / fps if fps > 0 else 0
            duration_str = time.strftime("%H:%M:%S", time.gmtime(duration_sec))

            cap.set(cv2.CAP_PROP_POS_FRAMES, total_frames // 2)
            ret, thumb_frame = cap.read()
            if ret:
                thumb_path = os.path.join(CACHE_DIR, f"thumbnail_{task_id}.jpg")
                cv2.imwrite(thumb_path, thumb_frame)
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)

            new_fps = min(fps, target_fps)
            skip_interval = max(1, int(fps / new_fps))

            fourcc = cv2.VideoWriter_fourcc(*"mp4v")
            out = cv2.VideoWriter(raw_output_path, fourcc, new_fps, (width, height))
            if not out.isOpened():
                self._fail_task(task_id, "Cannot open output video writer")
                cap.release()
                _remove_files((raw_output_path, temp_output_path))
                return

            analytical_data = {
                "task_id": task_id,
                "filename": task.get("filename", "unknown"),
                "model_name": model_name,
                "fps": new_fps,
                "zones": zones,
                "frames": [],
            }

            frame_count = 0
            frames_to_process = total_frames // skip_interval if skip_interval > 0 else total_frames
            processed_frames = 0
            start_time = time.time()
            last_progress_update = 0
            last_ts = 0.0
            result = None

            zone_events_buffer = []
            line_events_buffer = []
            track_events_buffer = []
            queue_samples_buffer = []

            # Comprehensive video report accumulators
            total_entries = 0
            total_exits = 0
            unique_track_ids: set[int] = set()
            max_occupancy = 0
            dwell_times: list[float] = []
            max_queue_length = 0
            restricted_area_events: list[dict] = []
            event_log: list[dict] = []
            heatmap_w, heatmap_h = 16, 12
            heatmap_grid = [[0 for _ in range(heatmap_w)] for _ in range(heatmap_h)]
            zone_name_map = {z.zone_id: (z.zone_name or z.zone_id) for z in engine.parsed_zones}
            cam_label = task.get("name") or task.get("filename") or task_id
            from datetime import timezone as _tz

            def _fmt_vid_time(sec: float) -> str:
                return time.strftime("%H:%M:%S", time.gmtime(max(0.0, sec)))

            while cap.isOpened() and self._running:
                if self._is_cancelled(task_id):
                    break
                success, frame = cap.read()
                if not success:
                    break

                frame_count += 1
                if frame_count % skip_interval != 0:
                    continue

                processed_frames += 1
                timestamp = frame_count / fps if fps > 0 else processed_frames / max(new_fps, 1)
                last_ts = timestamp
                result = engine.process_frame(frame, current_time=timestamp)
                engine.draw_annotations(frame, result)
                out.write(frame)

                # Track summary stats
                max_occupancy = max(max_occupancy, len(result.boxes))
                for b in result.boxes:
                    tid = b.get("id")
                    if tid is not None:
                        unique_track_ids.add(int(tid))
                    if width > 0 and height > 0:
                        cx = (b["x"] + b["w"] / 2.0) / float(width)
                        cy = (b["y"] + b["h"]) / float(height)
                        gx = min(heatmap_w - 1, max(0, int(cx * heatmap_w)))
                        gy = min(heatmap_h - 1, max(0, int(cy * heatmap_h)))
                        heatmap_grid[gy][gx] += 1

                # Buffer telemetry for DuckDB (UTC naive timestamps)
                for ze in result.zone_events:
                    dt_utc = datetime.fromtimestamp(ze["timestamp"], tz=_tz.utc).replace(tzinfo=None)
                    zone_events_buffer.append(
                        (dt_utc, task_id, ze["zone_id"], ze["event_type"], ze["track_id"], ze["dwell_time"])
                    )
                    zname = ze.get("zone_name") or zone_name_map.get(ze["zone_id"], ze["zone_id"])
                    if ze["event_type"] == "enter":
                        event_log.append({
                            "time": _fmt_vid_time(ze["timestamp"]),
                            "video_seconds": round(float(ze["timestamp"]), 2),
                            "camera": cam_label,
                            "event": "Zone visit",
                            "details": f"{zname}, Track {ze['track_id']}",
                        })
                        try:
                            event_engine.record_event_sync(
                                RetailEvent(
                                    event_type="visit_started",
                                    camera_id=task_id,
                                    zone_id=ze["zone_id"],
                                    track_id=str(ze["track_id"]),
                                    timestamp=start_time + float(ze["timestamp"]),
                                    fact_level="verified_fact",
                                    confidence=0.85,
                                    details={"source": "uploaded_video", "video_seconds": round(float(ze["timestamp"]), 2), "zone_name": zname},
                                ),
                                cooldown_seconds=2.0,
                            )
                        except Exception:
                            pass
                    elif ze["event_type"] == "exit":
                        dwell = float(ze["dwell_time"] or 0.0)
                        if dwell > 0:
                            dwell_times.append(dwell)
                        event_log.append({
                            "time": _fmt_vid_time(ze["timestamp"]),
                            "video_seconds": round(float(ze["timestamp"]), 2),
                            "camera": cam_label,
                            "event": "Dwell time",
                            "details": f"{zname}, {dwell:.0f} seconds (Track {ze['track_id']})",
                        })
                        try:
                            event_engine.record_event_sync(
                                RetailEvent(
                                    event_type="visit_completed",
                                    camera_id=task_id,
                                    zone_id=ze["zone_id"],
                                    track_id=str(ze["track_id"]),
                                    timestamp=start_time + float(ze["timestamp"]),
                                    fact_level="verified_fact",
                                    confidence=0.85,
                                    details={"source": "uploaded_video", "dwell_time_s": round(dwell, 2), "zone_name": zname},
                                ),
                                cooldown_seconds=2.0,
                            )
                        except Exception:
                            pass

                for le in result.line_events:
                    dt_utc = datetime.fromtimestamp(le["timestamp"], tz=_tz.utc).replace(tzinfo=None)
                    line_events_buffer.append(
                        (dt_utc, task_id, le["line_id"], le["direction"], le["track_id"])
                    )
                    lname = le.get("line_name") or zone_name_map.get(le["line_id"], le["line_id"])
                    direction = le["direction"]
                    if direction == "in":
                        total_entries += 1
                        ev_name = "Entry"
                    elif direction == "out":
                        total_exits += 1
                        ev_name = "Exit"
                    else:
                        ev_name = "Line cross"
                    event_log.append({
                        "time": _fmt_vid_time(le["timestamp"]),
                        "video_seconds": round(float(le["timestamp"]), 2),
                        "camera": cam_label,
                        "event": ev_name,
                        "details": f"Track {le['track_id']} ({lname})",
                    })

                for qs in result.queue_samples:
                    dt_utc = datetime.fromtimestamp(qs["timestamp"], tz=_tz.utc).replace(tzinfo=None)
                    qlen = int(qs["queue_length"])
                    max_queue_length = max(max_queue_length, qlen)
                    queue_samples_buffer.append(
                        (dt_utc, task_id, qs["zone_id"], qlen, float(qs["avg_wait_seconds"]))
                    )
                    zname = zone_name_map.get(qs["zone_id"], qs["zone_id"])
                    event_log.append({
                        "time": _fmt_vid_time(qs["timestamp"]),
                        "video_seconds": round(float(qs["timestamp"]), 2),
                        "camera": cam_label,
                        "event": "Queue length",
                        "details": f"{qlen} people ({zname})",
                    })

                for alert in result.alerts:
                    if alert.get("type") == "restricted_area":
                        zname = alert.get("zone_name") or zone_name_map.get(alert.get("zone_id"), alert.get("zone_id"))
                        tid = alert.get("track_id", "?")
                        ra = {
                            "time": _fmt_vid_time(alert.get("timestamp", timestamp)),
                            "video_seconds": round(float(alert.get("timestamp", timestamp)), 2),
                            "camera": cam_label,
                            "event": "Restricted entry",
                            "details": f"Track {tid}, {zname}",
                        }
                        restricted_area_events.append(ra)
                        event_log.append(ra)

                for te in result.track_events:
                    dt_utc = datetime.fromtimestamp(te["timestamp"], tz=_tz.utc).replace(tzinfo=None)
                    track_events_buffer.append(
                        (dt_utc, task_id, te["track_id"], te["class_id"], te["x"], te["y"])
                    )

                if len(track_events_buffer) > 5000:
                    db_client.insert_zone_events(zone_events_buffer)
                    db_client.insert_line_events(line_events_buffer)
                    db_client.insert_object_tracks(track_events_buffer)
                    db_client.insert_queue_samples(queue_samples_buffer)
                    zone_events_buffer.clear()
                    line_events_buffer.clear()
                    track_events_buffer.clear()
                    queue_samples_buffer.clear()

                # Store per-frame data for JSON
                analytical_data["frames"].append(
                    {
                        "timestamp": round(timestamp, 2),
                        "boxes": result.boxes,
                        "current_total_count": result.total_count,
                        "current_zone_counts": result.zone_counts,
                    }
                )

                progress = int((processed_frames / max(frames_to_process, 1)) * 100)
                if progress - last_progress_update >= 2 or processed_frames % 30 == 0:
                    self._update_progress(task_id, progress)
                    last_progress_update = progress

            cap.release()
            out.release()

            if self._is_cancelled(task_id):
                print(f"[JobQueue] Task {task_id} stopped by user.")
                _remove_files((raw_output_path, temp_output_path, output_path))
                self._mark_cancelled(task_id)
                return

            _make_browser_playable_mp4(raw_output_path, output_path)
            if os.path.exists(raw_output_path):
                os.remove(raw_output_path)

            # Finalize any active zone visits at end of video
            for ze in engine.finalize_active_visits(last_ts):
                dt_utc = datetime.fromtimestamp(ze["timestamp"], tz=_tz.utc).replace(tzinfo=None)
                zone_events_buffer.append(
                    (dt_utc, task_id, ze["zone_id"], ze["event_type"], ze["track_id"], ze["dwell_time"])
                )
                dwell = float(ze["dwell_time"] or 0.0)
                if dwell > 0:
                    dwell_times.append(dwell)
                zname = zone_name_map.get(ze["zone_id"], ze["zone_id"])
                event_log.append({
                    "time": _fmt_vid_time(ze["timestamp"]),
                    "video_seconds": round(float(ze["timestamp"]), 2),
                    "camera": cam_label,
                    "event": "Dwell time",
                    "details": f"{zname}, {dwell:.0f} seconds (Track {ze['track_id']})",
                })

            db_client.insert_zone_events(zone_events_buffer)
            db_client.insert_line_events(line_events_buffer)
            db_client.insert_object_tracks(track_events_buffer)
            db_client.insert_queue_samples(queue_samples_buffer)

            elapsed = time.time() - start_time
            avg_dwell = round(sum(dwell_times) / len(dwell_times), 2) if dwell_times else 0.0
            proc_fps = round(processed_frames / max(elapsed, 0.001), 2)

            analytical_data["summary"] = {
                "total_entries": total_entries,
                "total_exits": total_exits,
                "unique_tracks": len(unique_track_ids),
                "max_occupancy": max_occupancy,
                "avg_dwell_time_seconds": avg_dwell,
                "max_queue_length": max_queue_length,
                "restricted_area_events_count": len(restricted_area_events),
                "processing_time_seconds": round(elapsed, 2),
                "processing_fps": proc_fps,
                "processed_frames": processed_frames,
                "duration_seconds": round(duration_sec, 2),
            }
            analytical_data["restricted_area_events"] = restricted_area_events
            analytical_data["heatmap"] = {
                "width": heatmap_w,
                "height": heatmap_h,
                "grid": heatmap_grid,
            }
            analytical_data["event_log"] = event_log

            if not self._running:
                print(f"[JobQueue] Task {task_id} interrupted by shutdown.")
                conn = self._get_conn()
                try:
                    conn.execute(
                        "UPDATE video_tasks SET status = 'pending', progress = 0 WHERE id = ?",
                        (task_id,),
                    )
                    conn.commit()
                finally:
                    conn.close()
                    self._current_task_id = None
                return

            data_path = os.path.join(CACHE_DIR, f"data_{task_id}.json")
            with open(data_path, "w") as f:
                json.dump(analytical_data, f)

            if os.path.exists(input_path):
                os.remove(input_path)

            elapsed = time.time() - start_time
            print(f"[JobQueue] Task {task_id} completed in {elapsed:.1f}s")

            final_count = result.total_count if result else 0
            final_zone_counts = result.zone_counts if result else {}
            self._complete_task(task_id, duration_str, final_count, final_zone_counts)

        except Exception as e:
            if cap is not None:
                cap.release()
            if out is not None:
                out.release()
            if self._is_cancelled(task_id):
                _remove_files((raw_output_path, temp_output_path, output_path))
                self._mark_cancelled(task_id)
                return
            print(f"[JobQueue] Task {task_id} failed: {e}")
            self._fail_task(task_id, str(e))
            _remove_files((raw_output_path, temp_output_path))


job_queue = VideoJobQueue()
