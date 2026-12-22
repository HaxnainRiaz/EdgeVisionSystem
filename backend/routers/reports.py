"""
Store Reports, Alerts Review, and Pharmacy Monitoring Profile router.
"""

import csv
import io
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from config import settings
from services.duckdb_client import client as db_client
from services.livestream_manager import ALERTS_DIR

router = APIRouter(prefix="/api/reports", tags=["Reports"])

PHARMACY_PROFILE = {
    "name": "Small Pharmacy Monitoring Profile",
    "description": "Reusable store layout for entrance counting, counter queue monitoring, waiting bench dwell, aisle visits, and restricted back-room alerts.",
    "recommended_preset": "balanced",
    "zones": [
        {
            "id": "entrance_line",
            "type": "line",
            "role": "entrance",
            "direction": "both",
            "color": "#22c55e",
            "classes": ["person"],
            "points": [{"x": 0.15, "y": 0.8}, {"x": 0.85, "y": 0.8}],
        },
        {
            "id": "counter_queue",
            "type": "polygon",
            "role": "queue",
            "color": "#f59e0b",
            "classes": ["person"],
            "min_dwell_seconds": 2.0,
            "queue_alert_threshold": 5,
            "queue_alert_duration": 180.0,
            "capacity": 12,
            "points": [
                {"x": 0.55, "y": 0.2},
                {"x": 0.92, "y": 0.2},
                {"x": 0.92, "y": 0.65},
                {"x": 0.55, "y": 0.65},
            ],
        },
        {
            "id": "waiting_bench",
            "type": "polygon",
            "role": "waiting_bench",
            "color": "#3b82f6",
            "classes": ["person"],
            "min_dwell_seconds": 2.0,
            "capacity": 6,
            "points": [
                {"x": 0.08, "y": 0.45},
                {"x": 0.38, "y": 0.45},
                {"x": 0.38, "y": 0.72},
                {"x": 0.08, "y": 0.72},
            ],
        },
        {
            "id": "aisle_1",
            "type": "polygon",
            "role": "aisle",
            "color": "#a855f7",
            "classes": ["person"],
            "min_dwell_seconds": 2.0,
            "capacity": 15,
            "points": [
                {"x": 0.15, "y": 0.12},
                {"x": 0.5, "y": 0.12},
                {"x": 0.5, "y": 0.42},
                {"x": 0.15, "y": 0.42},
            ],
        },
        {
            "id": "backroom_restricted",
            "type": "polygon",
            "role": "restricted",
            "color": "#ef4444",
            "classes": ["person"],
            "min_dwell_seconds": 1.0,
            "capacity": 2,
            "points": [
                {"x": 0.75, "y": 0.05},
                {"x": 0.95, "y": 0.05},
                {"x": 0.95, "y": 0.18},
                {"x": 0.75, "y": 0.18},
            ],
        },
    ],
}


def _to_naive_utc(dt: Optional[datetime], default_delta: timedelta = timedelta(0)) -> datetime:
    if dt is None:
        return (datetime.now(timezone.utc) + default_delta).replace(tzinfo=None)
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


@router.get("/pharmacy-profile")
def get_pharmacy_profile():
    """Return the reusable pharmacy calibration preset."""
    return PHARMACY_PROFILE


@router.get("/daily")
def get_daily_report(
    date: Optional[str] = Query(None, description="YYYY-MM-DD (UTC); defaults to today"),
    camera_id: Optional[str] = None,
    format: str = Query("json", description="json or csv"),
):
    """Generate an end-of-day store monitoring report from persisted DuckDB and SQLite data."""
    if date:
        try:
            day_start = datetime.strptime(date, "%Y-%m-%d")
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid date format; expected YYYY-MM-DD")
    else:
        day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    day_end = day_start + timedelta(days=1)

    cam_filter = " AND camera_id = ?" if camera_id else ""
    params = [day_start, day_end] + ([camera_id] if camera_id else [])

    with db_client.lock:
        line_rows = db_client.conn.execute(
            f"""
            SELECT direction, COUNT(*) as cnt
            FROM line_events
            WHERE timestamp >= ? AND timestamp < ? {cam_filter}
            GROUP BY direction
            """,
            params,
        ).fetchall()

        hourly_rows = db_client.conn.execute(
            f"""
            SELECT EXTRACT(HOUR FROM timestamp)::INTEGER as hr,
                   SUM(CASE WHEN direction = 'in' THEN 1 ELSE 0 END) as entries,
                   SUM(CASE WHEN direction = 'out' THEN 1 ELSE 0 END) as exits
            FROM line_events
            WHERE timestamp >= ? AND timestamp < ? {cam_filter}
            GROUP BY hr ORDER BY hr
            """,
            params,
        ).fetchall()

        zone_rows = db_client.conn.execute(
            f"""
            SELECT zone_id,
                   COUNT(DISTINCT CASE WHEN event_type = 'enter' THEN track_id END) as visits,
                   COALESCE(AVG(CASE WHEN event_type = 'exit' THEN dwell_time END), 0) as avg_dwell,
                   COALESCE(MIN(CASE WHEN event_type = 'exit' THEN dwell_time END), 0) as min_dwell,
                   COALESCE(MAX(CASE WHEN event_type = 'exit' THEN dwell_time END), 0) as max_dwell
            FROM zone_events
            WHERE timestamp >= ? AND timestamp < ? {cam_filter}
            GROUP BY zone_id
            """,
            params,
        ).fetchall()

        queue_row = db_client.conn.execute(
            f"""
            SELECT COALESCE(AVG(queue_length), 0),
                   COALESCE(MAX(queue_length), 0),
                   COALESCE(AVG(avg_wait_seconds), 0)
            FROM queue_samples
            WHERE timestamp >= ? AND timestamp < ? {cam_filter}
            """,
            params,
        ).fetchone()

    entries = sum(r[1] for r in line_rows if r[0] == "in")
    exits = sum(r[1] for r in line_rows if r[0] == "out")
    hourly_map = {h: {"hour": h, "entries": 0, "exits": 0} for h in range(24)}
    for hr, en, ex in hourly_rows:
        hourly_map[int(hr)] = {"hour": int(hr), "entries": int(en or 0), "exits": int(ex or 0)}
    hourly_footfall = list(hourly_map.values())
    busiest = max(hourly_footfall, key=lambda x: x["entries"])

    zone_stats = [
        {
            "zone_id": r[0],
            "visits": int(r[1] or 0),
            "avg_dwell_seconds": round(float(r[2] or 0), 2),
            "min_dwell_seconds": round(float(r[3] or 0), 2),
            "max_dwell_seconds": round(float(r[4] or 0), 2),
        }
        for r in zone_rows
    ]
    most_visited = max(zone_stats, key=lambda z: z["visits"])["zone_id"] if zone_stats else None
    least_visited = min(zone_stats, key=lambda z: z["visits"])["zone_id"] if zone_stats else None

    # Alerts & health from SQLite
    start_ts = day_start.replace(tzinfo=timezone.utc).timestamp()
    end_ts = day_end.replace(tzinfo=timezone.utc).timestamp()
    conn = sqlite3.connect(settings.database_path)
    try:
        alert_q = "SELECT alert_type, status, COUNT(*) FROM alerts WHERE timestamp >= ? AND timestamp < ?"
        alert_p = [start_ts, end_ts]
        if camera_id:
            alert_q += " AND camera_id = ?"
            alert_p.append(camera_id)
        alert_q += " GROUP BY alert_type, status"
        alert_summary = [
            {"type": r[0], "status": r[1], "count": r[2]}
            for r in conn.execute(alert_q, alert_p).fetchall()
        ]

        health_q = "SELECT status, COUNT(*) FROM camera_health_events WHERE timestamp >= ? AND timestamp < ?"
        health_p = [start_ts, end_ts]
        if camera_id:
            health_q += " AND camera_id = ?"
            health_p.append(camera_id)
        health_q += " GROUP BY status"
        health_summary = {r[0]: r[1] for r in conn.execute(health_q, health_p).fetchall()}
    finally:
        conn.close()

    report = {
        "report_date": day_start.strftime("%Y-%m-%d"),
        "camera_id": camera_id or "all",
        "total_entries": entries,
        "total_exits": exits,
        "busiest_hour": busiest["hour"],
        "busiest_hour_entries": busiest["entries"],
        "hourly_footfall": hourly_footfall,
        "queue_summary": {
            "avg_queue_length": round(float(queue_row[0] or 0), 2) if queue_row else 0.0,
            "longest_queue": int(queue_row[1] or 0) if queue_row else 0,
            "avg_wait_seconds": round(float(queue_row[2] or 0), 2) if queue_row else 0.0,
        },
        "zone_stats": zone_stats,
        "most_visited_zone": most_visited,
        "least_visited_zone": least_visited,
        "alerts_summary": alert_summary,
        "camera_health_summary": health_summary,
        "accuracy_notes": "Counts reflect confirmed temporary track crossings/visits; multi-camera totals are not deduplicated across views.",
    }

    if format.lower() == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["metric", "value"])
        writer.writerow(["report_date", report["report_date"]])
        writer.writerow(["total_entries", entries])
        writer.writerow(["total_exits", exits])
        writer.writerow(["busiest_hour", busiest["hour"]])
        writer.writerow(["avg_queue_length", report["queue_summary"]["avg_queue_length"]])
        writer.writerow(["longest_queue", report["queue_summary"]["longest_queue"]])
        for z in zone_stats:
            writer.writerow([f"zone:{z['zone_id']}:visits", z["visits"]])
            writer.writerow([f"zone:{z['zone_id']}:avg_dwell_s", z["avg_dwell_seconds"]])
        out.seek(0)
        return StreamingResponse(
            iter([out.getvalue()]),
            media_type="text/csv",
            headers={"Content-Disposition": f"attachment; filename=daily_report_{report['report_date']}.csv"},
        )

    return report


@router.get("/event-log")
def get_structured_event_log(camera_id: Optional[str] = None, limit: int = 100):
    """Return structured event log rows matching the PDF format: Time | Camera | Event | Detail."""
    conn = sqlite3.connect(settings.database_path)
    conn.row_factory = sqlite3.Row
    try:
        q = (
            "SELECT e.timestamp, COALESCE(c.name, e.camera_id) as camera, e.type as event, "
            "e.message as detail, e.zone, e.camera_id "
            "FROM livestream_events e LEFT JOIN cameras c ON c.id = e.camera_id"
        )
        p: list = []
        if camera_id:
            q += " WHERE e.camera_id = ?"
            p.append(camera_id)
        q += " ORDER BY e.timestamp DESC LIMIT ?"
        p.append(min(max(limit, 1), 500))
        rows = []
        for r in conn.execute(q, p).fetchall():
            ts = float(r["timestamp"])
            rows.append({
                "time": datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
                "camera": r["camera"],
                "event": r["event"],
                "detail": r["detail"],
                "zone": r["zone"],
            })
        return {"events": rows}
    finally:
        conn.close()


@router.get("/alerts")
def list_alerts(camera_id: Optional[str] = None, status: Optional[str] = None, limit: int = 100):
    """List persisted alerts (restricted area, queue threshold, camera health)."""
    conn = sqlite3.connect(settings.database_path)
    conn.row_factory = sqlite3.Row
    try:
        q = "SELECT * FROM alerts WHERE 1=1"
        p: list = []
        if camera_id:
            q += " AND camera_id = ?"
            p.append(camera_id)
        if status:
            q += " AND status = ?"
            p.append(status)
        q += " ORDER BY timestamp DESC LIMIT ?"
        p.append(min(max(limit, 1), 500))
        rows = [dict(r) for r in conn.execute(q, p).fetchall()]
        return {"alerts": rows}
    finally:
        conn.close()


class AlertReview(BaseModel):
    status: str = "acknowledged"
    reviewed_by: Optional[str] = None


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge_alert(alert_id: int, body: AlertReview):
    """Mark an alert as acknowledged or reviewed."""
    if body.status not in ("open", "acknowledged", "reviewed", "dismissed"):
        raise HTTPException(status_code=400, detail="Invalid alert status")
    conn = sqlite3.connect(settings.database_path)
    try:
        cur = conn.execute(
            "UPDATE alerts SET status = ?, reviewed_by = ?, reviewed_at = datetime('now') WHERE id = ?",
            (body.status, body.reviewed_by or "admin", alert_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Alert not found")
        return {"status": "ok", "alert_id": alert_id, "new_status": body.status}
    finally:
        conn.close()


@router.get("/alerts/{alert_id}/snapshot")
def get_alert_snapshot(alert_id: int):
    """Serve the saved JPEG snapshot for an alert if available."""
    conn = sqlite3.connect(settings.database_path)
    try:
        row = conn.execute("SELECT snapshot_path FROM alerts WHERE id = ?", (alert_id,)).fetchone()
        if not row or not row[0]:
            raise HTTPException(status_code=404, detail="Snapshot not found")
        path = os.path.join(ALERTS_DIR, row[0])
        if not os.path.exists(path):
            raise HTTPException(status_code=404, detail="Snapshot file missing")
        return FileResponse(path, media_type="image/jpeg")
    finally:
        conn.close()

