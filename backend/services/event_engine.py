"""
Temporal Event Engine for Edge Vision — Retail Intelligence & Loss Prevention.

Responsibilities:
- Convert raw tracking/zone/POS signals into structured, deduplicated retail events.
- Enforce per-key cooldown windows to suppress duplicate alert storms.
- Explicitly distinguish verified facts ('verified_fact'), inferred activities
  ('inferred_activity'), and reviewable alerts ('needs_review').
- Never emit automatic accusations of theft.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field, asdict
from typing import Optional

from database import get_db

VALID_EVENT_TYPES = {
    "person_entered",
    "person_exited",
    "visit_started",
    "visit_completed",
    "queue_joined",
    "queue_left",
    "counter_occupied",
    "counter_idle",
    "counter_unattended",
    "product_removed",
    "product_returned",
    "product_relocated",
    "product_handover",
    "restocking_activity",
    "checkout_interaction",
    "transaction_matched",
    "transaction_unmatched",
    "cash_drawer_opened",
    "cash_drawer_closed",
    "visible_cash_movement",
    "unattended_cash_drawer",
    "restricted_zone_entry",
    "inventory_discrepancy",
    "camera_disconnected",
    "system_performance_warning",
}

VALID_FACT_LEVELS = {"verified_fact", "inferred_activity", "needs_review"}
VALID_REVIEW_STATUSES = {"unreviewed", "confirmed", "dismissed"}


@dataclass
class RetailEvent:
    event_type: str
    camera_id: str
    timestamp: float = field(default_factory=time.time)
    event_id: str = field(default_factory=lambda: f"evt_{uuid.uuid4().hex[:12]}")
    zone_id: Optional[str] = None
    track_id: Optional[str] = None
    visit_id: Optional[str] = None
    fact_level: str = "inferred_activity"
    confidence: float = 0.0
    uncertainty: Optional[str] = None
    evidence_path: Optional[str] = None
    transaction_id: Optional[str] = None
    review_status: str = "unreviewed"
    details: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


class TemporalEventEngine:
    """Stateful cooldown-gated event emitter backed by SQLite WAL."""

    def __init__(self, default_cooldown_seconds: float = 10.0):
        self.default_cooldown_seconds = default_cooldown_seconds
        self._last_emitted: dict[tuple, float] = {}

    def _cooldown_key(self, ev: RetailEvent) -> tuple:
        return (ev.camera_id, ev.zone_id or "", ev.track_id or "", ev.event_type)

    def should_emit(self, ev: RetailEvent, cooldown_seconds: Optional[float] = None) -> bool:
        """Return False if an equivalent event was emitted inside the cooldown window."""
        if ev.event_type not in VALID_EVENT_TYPES:
            raise ValueError(f"Unsupported event_type: {ev.event_type}")
        if ev.fact_level not in VALID_FACT_LEVELS:
            raise ValueError(f"Invalid fact_level: {ev.fact_level}")

        cooldown = self.default_cooldown_seconds if cooldown_seconds is None else cooldown_seconds
        key = self._cooldown_key(ev)
        prev = self._last_emitted.get(key)
        if prev is not None and (ev.timestamp - prev) < cooldown:
            return False
        self._last_emitted[key] = ev.timestamp
        return True

    def record_event_sync(
        self,
        ev: RetailEvent,
        cooldown_seconds: Optional[float] = None,
    ) -> Optional[RetailEvent]:
        """Thread-safe synchronous event persistence for worker threads (live & video jobs)."""
        if not self.should_emit(ev, cooldown_seconds=cooldown_seconds):
            return None

        import sqlite3
        from config import settings

        conn = sqlite3.connect(settings.database_path, timeout=10.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                """INSERT INTO retail_events (
                    event_id, timestamp, camera_id, zone_id, track_id, visit_id,
                    event_type, fact_level, confidence, uncertainty, evidence_path,
                    transaction_id, review_status, details
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ev.event_id,
                    ev.timestamp,
                    ev.camera_id,
                    ev.zone_id,
                    ev.track_id,
                    ev.visit_id,
                    ev.event_type,
                    ev.fact_level,
                    float(ev.confidence),
                    ev.uncertainty,
                    ev.evidence_path,
                    ev.transaction_id,
                    ev.review_status,
                    json.dumps(ev.details or {}),
                ),
            )
            conn.commit()
        finally:
            conn.close()
        return ev

    async def record_event(
        self,
        ev: RetailEvent,
        cooldown_seconds: Optional[float] = None,
    ) -> Optional[RetailEvent]:
        """Persist event if it passes deduplication/cooldown; return None if suppressed."""
        if not self.should_emit(ev, cooldown_seconds=cooldown_seconds):
            return None

        db = await get_db()
        try:
            await db.execute(
                """INSERT INTO retail_events (
                    event_id, timestamp, camera_id, zone_id, track_id, visit_id,
                    event_type, fact_level, confidence, uncertainty, evidence_path,
                    transaction_id, review_status, details
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ev.event_id,
                    ev.timestamp,
                    ev.camera_id,
                    ev.zone_id,
                    ev.track_id,
                    ev.visit_id,
                    ev.event_type,
                    ev.fact_level,
                    float(ev.confidence),
                    ev.uncertainty,
                    ev.evidence_path,
                    ev.transaction_id,
                    ev.review_status,
                    json.dumps(ev.details or {}),
                ),
            )
            await db.commit()
        finally:
            await db.close()
        return ev

    async def list_events(
        self,
        camera_id: Optional[str] = None,
        zone_id: Optional[str] = None,
        event_type: Optional[str] = None,
        review_status: Optional[str] = None,
        start_ts: Optional[float] = None,
        end_ts: Optional[float] = None,
        limit: int = 100,
    ) -> list[dict]:
        """Query persisted retail events with optional filters."""
        clauses: list[str] = []
        params: list = []
        if camera_id:
            clauses.append("camera_id = ?")
            params.append(camera_id)
        if zone_id:
            clauses.append("zone_id = ?")
            params.append(zone_id)
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if review_status:
            clauses.append("review_status = ?")
            params.append(review_status)
        if start_ts is not None:
            clauses.append("timestamp >= ?")
            params.append(start_ts)
        if end_ts is not None:
            clauses.append("timestamp <= ?")
            params.append(end_ts)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM retail_events {where} ORDER BY timestamp DESC LIMIT ?"
        params.append(min(max(limit, 1), 500))

        db = await get_db()
        try:
            rows = await (await db.execute(sql, params)).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                if d.get("details"):
                    try:
                        d["details"] = json.loads(d["details"])
                    except Exception:
                        pass
                out.append(d)
            return out
        finally:
            await db.close()

    async def update_review_status(
        self,
        event_id: str,
        review_status: str,
        reviewed_by: str,
    ) -> bool:
        """Apply human review disposition to a retail event."""
        if review_status not in VALID_REVIEW_STATUSES:
            raise ValueError(f"Invalid review_status: {review_status}")
        db = await get_db()
        try:
            cur = await db.execute(
                """UPDATE retail_events
                   SET review_status = ?, reviewed_by = ?, reviewed_at = datetime('now')
                   WHERE event_id = ?""",
                (review_status, reviewed_by, event_id),
            )
            await db.commit()
            return cur.rowcount > 0
        finally:
            await db.close()


event_engine = TemporalEventEngine()
