"""CRUD router for camera management."""

import uuid
import asyncio
import threading
import cv2
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from typing import List
from database import get_db, get_app_setting
from models import CameraCreate, CameraUpdate, CameraResponse
from services.discovery_service import discovery_service
from services.livestream_manager import livestream_manager

router = APIRouter(
    prefix="/api/cameras",
    tags=["cameras"],
    responses={404: {"description": "Not found"}},
)


@router.get("/monitoring-modes")
async def get_monitoring_modes():
    """List supported monitoring modes and honest COCO class capabilities."""
    return {
        "modes": [
            {"id": "people_analytics", "label": "People Analytics (Default)", "classes": ["person"]},
            {"id": "general_objects", "label": "General Object Monitoring", "classes": ["person", "chair", "couch", "dining table", "bench", "backpack", "handbag", "suitcase", "bottle", "laptop", "cell phone", "car", "bicycle", "motorcycle", "bus", "truck"]},
            {"id": "safety_monitoring", "label": "Safety Monitoring (Knife / Scissors)", "classes": ["person", "knife", "scissors"]},
            {"id": "combined", "label": "Combined Monitoring (All COCO 80)", "classes": ["all"]},
        ],
        "notes": "Pretrained YOLO11n supports COCO 80 classes (including knife and scissors). Firearms/guns are NOT included in COCO 80 and require a specialized custom-trained model.",
    }


@router.get("/{camera_id}/calibration")
async def get_camera_calibration(camera_id: str):
    """Get ground-plane distance calibration for a camera."""
    import json as _json
    from services.distance_calibration import DistanceCalibrator
    db = await get_db()
    try:
        cursor = await db.execute("SELECT calibration_json FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera not found")
        raw = row[0]
        if not raw:
            return DistanceCalibrator().to_dict()
        return DistanceCalibrator(_json.loads(raw)).to_dict()
    finally:
        await db.close()


@router.post("/{camera_id}/calibration")
async def set_camera_calibration(camera_id: str, payload: dict):
    """Save and validate perspective-aware ground-plane calibration (>= 4 reference points)."""
    import json as _json
    from services.distance_calibration import DistanceCalibrator
    cal = DistanceCalibrator()
    if not cal.load(payload):
        raise HTTPException(status_code=400, detail="Provide at least 4 valid non-collinear reference points (img_x, img_y, world_x, world_y).")

    cal_json = _json.dumps(payload)
    db = await get_db()
    try:
        cur = await db.execute(
            "UPDATE cameras SET calibration_json = ?, updated_at = datetime('now') WHERE id = ?",
            (cal_json, camera_id),
        )
        await db.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Camera not found")
    finally:
        await db.close()

    with livestream_manager.lock:
        ctx = livestream_manager.active_streams.get(camera_id)
    if ctx:
        ctx.engine.calibrator.load(payload)

    return cal.to_dict()


@router.get("/discover")
async def discover_cameras():
    """Discover local and network cameras."""
    return await discovery_service.discover_all()


@router.get("/snapshot")
async def camera_snapshot(source: str):
    """Capture a single JPEG frame from a camera source for preview."""
    import cv2
    from fastapi.responses import Response

    try:
        # Try as integer index first (local camera)
        src = int(source) if source.isdigit() else source
        cap = cv2.VideoCapture(src)
        if not cap.isOpened():
            raise HTTPException(status_code=404, detail="Could not open camera")

        ret, frame = cap.read()
        cap.release()

        if not ret:
            raise HTTPException(status_code=500, detail="Failed to capture frame")

        _, buffer = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        return Response(content=buffer.tobytes(), media_type="image/jpeg")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid source")


@router.get("/preview")
async def camera_preview(source: str, request: Request):
    """MJPEG stream from a raw source URL/index for pre-creation preview."""
    src = int(source) if source.isdigit() else source

    frame_queue: asyncio.Queue = asyncio.Queue(maxsize=4)
    loop = asyncio.get_event_loop()
    stop_event = threading.Event()

    def capture_loop():
        import time
        cap = cv2.VideoCapture(src)
        if not cap.isOpened():
            stop_event.set()
            return
        try:
            while not stop_event.is_set():
                t0 = time.time()
                ret, frame = cap.read()
                if not ret:
                    break
                h, w = frame.shape[:2]
                if w > 640:
                    frame = cv2.resize(frame, (640, max(1, int(h * (640 / w)))), interpolation=cv2.INTER_AREA)
                _, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 65])
                if not frame_queue.full():
                    asyncio.run_coroutine_threadsafe(frame_queue.put(buf.tobytes()), loop)
                sleep_s = (1.0 / 12.0) - (time.time() - t0)
                if sleep_s > 0:
                    time.sleep(sleep_s)
        finally:
            cap.release()

    t = threading.Thread(target=capture_loop, daemon=True)
    t.start()

    async def generate():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    frame_bytes = await asyncio.wait_for(frame_queue.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    break
                yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        finally:
            stop_event.set()

    return StreamingResponse(generate(), media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("/{camera_id}/preview-stream")
async def camera_preview_stream(camera_id: str, request: Request):
    """Raw MJPEG stream for the create/configure page — no inference, just raw frames."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT type, url, device_id FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera not found")
        cam = dict(row)
    finally:
        await db.close()

    src = cam.get("device_id") or cam.get("url")
    if src is None:
        raise HTTPException(status_code=400, detail="Camera has no source configured")
    src = int(src) if isinstance(src, str) and src.isdigit() else src

    frame_queue: asyncio.Queue = asyncio.Queue(maxsize=4)
    loop = asyncio.get_event_loop()
    stop_event = threading.Event()

    def capture_loop():
        import time
        cap = cv2.VideoCapture(src)
        if not cap.isOpened():
            stop_event.set()
            return
        try:
            while not stop_event.is_set():
                t0 = time.time()
                ret, frame = cap.read()
                if not ret:
                    break
                h, w = frame.shape[:2]
                if w > 640:
                    frame = cv2.resize(frame, (640, max(1, int(h * (640 / w)))), interpolation=cv2.INTER_AREA)
                _, buf = cv2.imencode('.jpg', frame, [int(cv2.IMWRITE_JPEG_QUALITY), 65])
                if not frame_queue.full():
                    asyncio.run_coroutine_threadsafe(frame_queue.put(buf.tobytes()), loop)
                sleep_s = (1.0 / 12.0) - (time.time() - t0)
                if sleep_s > 0:
                    time.sleep(sleep_s)
        finally:
            cap.release()

    t = threading.Thread(target=capture_loop, daemon=True)
    t.start()

    async def generate():
        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    frame_bytes = await asyncio.wait_for(frame_queue.get(), timeout=5.0)
                except asyncio.TimeoutError:
                    break
                yield (b'--frame\r\nContent-Type: image/jpeg\r\n\r\n' + frame_bytes + b'\r\n')
        finally:
            stop_event.set()

    return StreamingResponse(generate(), media_type="multipart/x-mixed-replace; boundary=frame")


@router.get("", response_model=List[CameraResponse])
async def list_cameras():
    """List all cameras."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM cameras ORDER BY created_at DESC")
        rows = await cursor.fetchall()
        return [CameraResponse(**dict(row)) for row in rows]
    finally:
        await db.close()


@router.get("/{camera_id}", response_model=CameraResponse)
async def get_camera(camera_id: str):
    """Get a single camera by ID."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera not found")
        return CameraResponse(**dict(row))
    finally:
        await db.close()


@router.post("", response_model=CameraResponse)
async def create_camera(camera: CameraCreate):
    """Create a new camera."""
    camera_id = camera.id or str(uuid.uuid4())
    model_name = camera.model_name or await get_app_setting("default_model", "yolo11n")
    db = await get_db()
    try:
        await db.execute(
            """INSERT INTO cameras (id, name, type, url, device_id, model_name, fps, zones, classes, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                camera_id,
                camera.name,
                camera.type,
                camera.url,
                camera.device_id,
                model_name,
                camera.fps,
                camera.zones,
                camera.classes,
                'draft',
            ),
        )
        await db.commit()

        cursor = await db.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        return CameraResponse(**dict(row))
    finally:
        await db.close()


@router.put("/{camera_id}", response_model=CameraResponse)
async def update_camera(camera_id: str, update: CameraUpdate):
    """Update a camera's configuration."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera not found")

        # Build dynamic SET clause for non-None fields
        existing = dict(row)
        updates = update.model_dump(exclude_none=True)
        if not updates:
            return CameraResponse(**existing)

        set_clause = ", ".join(f"{k} = ?" for k in updates)
        set_clause += ", updated_at = datetime('now')"
        values = list(updates.values()) + [camera_id]

        await db.execute(
            f"UPDATE cameras SET {set_clause} WHERE id = ?",
            values,
        )
        await db.commit()

        cursor = await db.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        updated_cam = dict(row)

        # Hot-reload active stream configuration if running
        import json as _json
        parsed_zones = None
        parsed_classes = None
        if updated_cam.get("zones"):
            try:
                parsed_zones = _json.loads(updated_cam["zones"])
            except Exception:
                pass
        if updated_cam.get("classes"):
            try:
                parsed_classes = _json.loads(updated_cam["classes"])
            except Exception:
                pass
        livestream_manager.update_stream_config(
            camera_id,
            zones=parsed_zones,
            classes=parsed_classes,
            fps=updated_cam.get("fps"),
            conf_threshold=updated_cam.get("confidence_threshold"),
        )

        return CameraResponse(**updated_cam)
    finally:
        await db.close()


@router.delete("/{camera_id}")
async def delete_camera(camera_id: str):
    """Delete a camera."""
    db = await get_db()
    try:
        cursor = await db.execute("SELECT * FROM cameras WHERE id = ?", (camera_id,))
        row = await cursor.fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Camera not found")

        await db.execute("DELETE FROM cameras WHERE id = ?", (camera_id,))
        await db.commit()
    finally:
        await db.close()

    # Stop the livestream process and purge metrics so the UI syncs immediately
    livestream_manager.stop_stream(camera_id)

    return JSONResponse({"message": "Camera deleted"})
