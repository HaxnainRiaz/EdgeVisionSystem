"""
Livestream router: MJPEG video stream, SSE events, diagnostics, and overlay controls.
"""

import asyncio
import json
import queue
import time
from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from services.livestream_manager import livestream_manager
from database import get_db

router = APIRouter(
    prefix="/api/livestream",
    tags=["livestream"],
)


async def _load_camera_config(camera_id: str):
    """Load camera source/zones/classes/model/fps/conf from the database."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        if not row:
            return None, None, None, "yolo11n", 15, 0.20

        cam = dict(row)
        cam_type = cam.get("type", "rtsp")
        if cam_type == "webrtc":
            source = "webrtc"
        else:
            raw_source = cam.get("device_id") or cam.get("url")
            source = int(raw_source) if isinstance(raw_source, str) and raw_source.isdigit() else raw_source
        zones = None
        classes = None
        model_name = cam.get("model_name", "yolo11n")
        fps = cam.get("fps", 15)
        conf_threshold = cam.get("confidence_threshold", 0.20)

        if cam.get("zones"):
            try:
                zones = json.loads(cam["zones"])
            except (json.JSONDecodeError, TypeError):
                pass

        if cam.get("classes"):
            try:
                classes = json.loads(cam["classes"])
            except (json.JSONDecodeError, TypeError):
                pass

        return source, zones, classes, model_name, fps, conf_threshold
    finally:
        await db.close()


@router.get("/{camera_id}/video")
async def video_feed(camera_id: str, request: Request):
    """Returns a continuous MJPEG stream using shared latest-frame encoding."""
    source, zones, classes, model_name, fps, conf_threshold = await _load_camera_config(camera_id)
    stream_ctx = livestream_manager.get_or_create_stream(
        camera_id, zones=zones, classes=classes, model_name=model_name, fps=fps, source=source, conf_threshold=conf_threshold
    )
    client_queue = stream_ctx.add_video_client()

    async def event_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    frame_bytes = await asyncio.to_thread(client_queue.get, True, 1.0)
                except queue.Empty:
                    continue
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n\r\n" + frame_bytes + b"\r\n"
                )
        finally:
            stream_ctx.remove_video_client(client_queue)

    return StreamingResponse(event_generator(), media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("/{camera_id}/events")
async def sse_events(camera_id: str, request: Request):
    """Returns a Server-Sent Events (SSE) stream of detection and analytics events."""
    source, zones, classes, model_name, fps, conf_threshold = await _load_camera_config(camera_id)
    stream_ctx = livestream_manager.get_or_create_stream(
        camera_id, zones=zones, classes=classes, model_name=model_name, fps=fps, source=source, conf_threshold=conf_threshold
    )
    client_queue = stream_ctx.add_event_client()

    async def sse_generator():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    event_json = await asyncio.to_thread(client_queue.get, True, 1.0)
                except queue.Empty:
                    yield ": keepalive\n\n"
                    continue
                yield f"data: {event_json}\n\n"
        finally:
            stream_ctx.remove_event_client(client_queue)

    return StreamingResponse(sse_generator(), media_type="text/event-stream")


@router.get("/{camera_id}/status")
async def stream_status(camera_id: str):
    """Get current stream status including uptime and analysis state."""
    with livestream_manager.lock:
        ctx = livestream_manager.active_streams.get(camera_id)

    if not ctx:
        return {"is_active": False, "started_at": None, "uptime_seconds": 0, "analysis_state": "stopped"}

    now = time.time()
    return {
        "is_active": ctx._running,
        "started_at": ctx.started_at,
        "uptime_seconds": round(now - ctx.started_at),
        "analysis_state": ctx.analysis_state,
    }


@router.get("/{camera_id}/diagnostics")
async def stream_diagnostics(camera_id: str):
    """Return lightweight pipeline diagnostics for troubleshooting and monitoring."""
    with livestream_manager.lock:
        ctx = livestream_manager.active_streams.get(camera_id)

    if not ctx:
        return {
            "is_active": False,
            "analysis_state": "stopped",
            "frames_received": 0,
            "frames_analyzed": 0,
            "frames_skipped": 0,
            "total_detections": 0,
            "active_tracks": 0,
            "events_generated": 0,
            "events_persisted": 0,
            "db_status": "idle",
            "health_state": "offline",
        }

    return {
        "is_active": ctx._running,
        "analysis_state": ctx.analysis_state,
        **ctx.diagnostics,
    }


class OverlayToggle(BaseModel):
    show_overlays: bool


@router.post("/{camera_id}/overlays")
async def toggle_overlays(camera_id: str, body: OverlayToggle):
    """Enable or disable bounding-box and zone overlays on the preview stream."""
    with livestream_manager.lock:
        ctx = livestream_manager.active_streams.get(camera_id)
    if ctx:
        ctx.show_overlays = body.show_overlays
    return {"camera_id": camera_id, "show_overlays": body.show_overlays}


@router.get("/{camera_id}/recent-events")
async def recent_events(camera_id: str, limit: int = 50):
    """Get recent detection events from the server-side ring buffer."""
    limit = min(max(limit, 1), 200)
    with livestream_manager.lock:
        ctx = livestream_manager.active_streams.get(camera_id)

    if not ctx:
        return {"events": []}

    events = list(ctx.recent_events)[-limit:]
    events.reverse()
    return {"events": events}
