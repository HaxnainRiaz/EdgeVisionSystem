"""
Wireless Camera Pairing Router: QR-based mobile browser camera connectivity via WebRTC.

Security model:
- Pairing tokens are single-use, cryptographically random, and expire after 5 minutes.
- GET /info does NOT redeem the token (prevents link previewers from burning it).
- POST /redeem atomically marks the token redeemed and returns a short-lived session_id.
- WebRTC media frames are pushed directly into LivestreamManager's StreamContext.
"""

import asyncio
import base64
import io
import json
import secrets
import socket
import sqlite3
import time
import uuid
from typing import Optional

import qrcode
from aiortc import RTCPeerConnection, RTCSessionDescription
from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel

from config import settings
from database import get_db
from routers.auth import get_current_user
from services.livestream_manager import livestream_manager

router = APIRouter(prefix="/api/pairing", tags=["Wireless Camera Pairing"])

# Active WebRTC peer connections keyed by session_id
_peer_connections: dict[str, RTCPeerConnection] = {}
_session_camera_map: dict[str, str] = {}


def detect_lan_ip() -> str:
    """Detect the laptop's local LAN IPv4 address (never returns localhost/127.0.0.1 if LAN exists)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.5)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127."):
            return ip
    except Exception:
        pass
    try:
        hostname_ip = socket.gethostbyname(socket.gethostname())
        if hostname_ip and not hostname_ip.startswith("127."):
            return hostname_ip
    except Exception:
        pass
    return "127.0.0.1"


class PairingCreateRequest(BaseModel):
    camera_name: str = "Mobile Camera"
    lan_ip: Optional[str] = None
    frontend_port: int = 5173
    use_https: bool = False
    ttl_seconds: int = 300


def detect_all_lan_ips() -> list[str]:
    """Return all candidate non-loopback IPv4 addresses (Wi-Fi/LAN preferred first)."""
    ips: list[str] = []
    primary = detect_lan_ip()
    if primary and not primary.startswith("127."):
        ips.append(primary)
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips or ["127.0.0.1"]


@router.get("/lan-ip")
async def get_lan_ip(_user=Depends(get_current_user)):
    """Return detected LAN IP and all candidate adapters for wireless mobile pairing."""
    candidates = detect_all_lan_ips()
    return {"lan_ip": candidates[0], "candidates": candidates}


@router.post("/create")
async def create_pairing_session(body: PairingCreateRequest, user=Depends(get_current_user)):
    """Generate a single-use temporary QR pairing token and URL."""
    token = secrets.token_urlsafe(24)
    session_id = str(uuid.uuid4())
    camera_id = f"mobile-{uuid.uuid4().hex[:8]}"
    now = time.time()
    ttl = min(max(body.ttl_seconds, 60), 900)
    expires_at = now + ttl

    host_ip = (body.lan_ip or "").strip() or detect_lan_ip()
    scheme = "https" if body.use_https else "http"
    pairing_url = f"{scheme}://{host_ip}:{body.frontend_port}/mobile-camera/{token}"

    db = await get_db()
    try:
        await db.execute(
            """INSERT INTO pairing_tokens (token, session_id, camera_id, camera_name, created_by, status, expires_at)
               VALUES (?, ?, ?, ?, ?, 'pending', ?)""",
            (token, session_id, camera_id, body.camera_name.strip() or "Mobile Camera", user["id"], expires_at),
        )
        await db.commit()
    finally:
        await db.close()

    # Generate QR code PNG as base64 data URI
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(pairing_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    qr_b64 = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

    return {
        "token": token,
        "session_id": session_id,
        "camera_id": camera_id,
        "camera_name": body.camera_name,
        "pairing_url": pairing_url,
        "qr_code": qr_b64,
        "expires_at": expires_at,
        "ttl_seconds": ttl,
        "lan_ip": host_ip,
    }


@router.get("/sessions")
async def list_pairing_sessions(_user=Depends(get_current_user)):
    """List recent pairing sessions and their live connection status."""
    db = await get_db()
    try:
        rows = await (
            await db.execute(
                "SELECT token, session_id, camera_id, camera_name, status, expires_at, redeemed_at, created_at "
                "FROM pairing_tokens ORDER BY created_at DESC LIMIT 20"
            )
        ).fetchall()
        sessions = []
        now = time.time()
        for r in rows:
            item = dict(r)
            if item["status"] == "pending" and item["expires_at"] < now:
                item["status"] = "expired"
            item["webrtc_connected"] = item["session_id"] in _peer_connections
            sessions.append(item)
        return {"sessions": sessions}
    finally:
        await db.close()


@router.delete("/{token}")
async def cancel_or_disconnect_pairing(token: str, _user=Depends(get_current_user)):
    """Revoke a pairing token and disconnect any active WebRTC session."""
    db = await get_db()
    try:
        row = await (await db.execute("SELECT session_id, camera_id FROM pairing_tokens WHERE token = ?", (token,))).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Pairing token not found")
        session_id, camera_id = row[0], row[1]
        await db.execute("UPDATE pairing_tokens SET status = 'revoked' WHERE token = ?", (token,))
        await db.commit()
    finally:
        await db.close()

    pc = _peer_connections.pop(session_id, None)
    if pc:
        await pc.close()
    if camera_id:
        livestream_manager.stop_stream(camera_id)
    return {"status": "revoked"}


@router.get("/{token}/info")
async def get_pairing_info(token: str):
    """Non-destructive check of a pairing token (safe for browser link prefetching)."""
    db = await get_db()
    try:
        row = await (
            await db.execute(
                "SELECT camera_name, status, expires_at FROM pairing_tokens WHERE token = ?",
                (token,),
            )
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Invalid pairing token")
        name, status, expires_at = row[0], row[1], row[2]
        if status == "pending" and expires_at < time.time():
            status = "expired"
        return {"camera_name": name, "status": status, "expires_at": expires_at}
    finally:
        await db.close()


@router.post("/{token}/redeem")
async def redeem_pairing_token(token: str):
    """Atomically redeem a single-use pairing token and register the mobile camera."""
    now = time.time()
    conn = sqlite3.connect(settings.database_path)
    try:
        conn.isolation_level = "EXCLUSIVE"
        conn.execute("BEGIN EXCLUSIVE")
        row = conn.execute(
            "SELECT session_id, camera_id, camera_name, status, expires_at FROM pairing_tokens WHERE token = ?",
            (token,),
        ).fetchone()
        if not row:
            conn.rollback()
            raise HTTPException(status_code=404, detail="Invalid pairing token")
        session_id, camera_id, camera_name, status, expires_at = row
        if status != "pending":
            conn.rollback()
            raise HTTPException(status_code=409, detail=f"Pairing token already {status}")
        if expires_at < now:
            conn.execute("UPDATE pairing_tokens SET status = 'expired' WHERE token = ?", (token,))
            conn.commit()
            raise HTTPException(status_code=410, detail="Pairing token has expired")

        conn.execute(
            "UPDATE pairing_tokens SET status = 'redeemed', redeemed_at = ? WHERE token = ?",
            (now, token),
        )
        # Register or update camera in cameras table
        conn.execute(
            """INSERT OR REPLACE INTO cameras (id, name, type, url, model_name, fps, confidence_threshold, status)
               VALUES (?, ?, 'webrtc', ?, 'yolo11n', 15, 0.25, 'active')""",
            (camera_id, camera_name, f"webrtc://{session_id}"),
        )
        conn.commit()
    finally:
        conn.close()

    _session_camera_map[session_id] = camera_id
    return {"session_id": session_id, "camera_id": camera_id, "camera_name": camera_name}


@router.websocket("/ws/{session_id}")
async def webrtc_signaling(websocket: WebSocket, session_id: str):
    """WebRTC signaling + frame ingestion into LivestreamManager."""
    # Validate redeemed session_id
    conn = sqlite3.connect(settings.database_path)
    try:
        row = conn.execute(
            "SELECT camera_id, camera_name, status FROM pairing_tokens WHERE session_id = ?",
            (session_id,),
        ).fetchone()
    finally:
        conn.close()

    if not row or row[2] not in ("redeemed", "connected"):
        await websocket.close(code=4403)
        return

    camera_id, camera_name = row[0], row[1]
    await websocket.accept()

    pc = RTCPeerConnection()
    _peer_connections[session_id] = pc

    # Load zones/classes for camera if any
    conn = sqlite3.connect(settings.database_path)
    zones = None
    classes = None
    try:
        crow = conn.execute("SELECT zones, classes, model_name, fps, confidence_threshold FROM cameras WHERE id = ?", (camera_id,)).fetchone()
        if crow:
            if crow[0]:
                zones = json.loads(crow[0])
            if crow[1]:
                classes = json.loads(crow[1])
            model_name = crow[2] or "yolo11n"
            fps = crow[3] or 15
            conf = crow[4] or 0.25
        else:
            model_name, fps, conf = "yolo11n", 15, 0.25
    finally:
        conn.close()

    stream_ctx = livestream_manager.get_or_create_stream(
        camera_id,
        zones=zones,
        classes=classes,
        model_name=model_name,
        fps=fps,
        source="webrtc",
        conf_threshold=conf,
    )

    @pc.on("track")
    def on_track(track):
        if track.kind == "video":
            async def recv_frames():
                while True:
                    try:
                        av_frame = await track.recv()
                        img = av_frame.to_ndarray(format="bgr24")
                        stream_ctx.push_external_frame(img)
                    except Exception:
                        break
            asyncio.create_task(recv_frames())

    try:
        while True:
            raw = await websocket.receive_text()
            msg = json.loads(raw)
            mtype = msg.get("type")

            if mtype == "offer":
                offer = RTCSessionDescription(sdp=msg["sdp"], type="offer")
                await pc.setRemoteDescription(offer)
                answer = await pc.createAnswer()
                await pc.setLocalDescription(answer)
                await websocket.send_text(
                    json.dumps({"type": "answer", "sdp": pc.localDescription.sdp})
                )
            elif mtype == "ping":
                await websocket.send_text(
                    json.dumps({
                        "type": "stats",
                        "active_tracks": stream_ctx.diagnostics.get("active_tracks", 0),
                        "analysis_state": stream_ctx.analysis_state,
                    })
                )
    except WebSocketDisconnect:
        pass
    finally:
        _peer_connections.pop(session_id, None)
        await pc.close()
        livestream_manager.stop_stream(camera_id)

