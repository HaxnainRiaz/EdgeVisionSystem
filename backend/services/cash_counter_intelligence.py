"""
Temporal Cash-Counter Intelligence Engine.

Tracks:
- Counter occupancy and idle/unattended duration.
- Cash drawer open/close events with configurable POS correlation windows.
- Unmatched drawer activity flagged as 'needs_review' (NEVER accuses theft,
  NEVER invents banknote denominations or exact cash amounts from video alone).
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Optional

from services.event_engine import RetailEvent, event_engine


@dataclass
class CounterState:
    camera_id: str
    zone_id: str
    occupied: bool = False
    last_occupied_ts: float = 0.0
    drawer_open: bool = False
    drawer_opened_at: Optional[float] = None
    unattended_alerted: bool = False


class CashCounterEngine:
    """Stateful counter occupancy and cash-drawer event coordinator."""

    def __init__(
        self,
        unattended_threshold_seconds: float = 30.0,
        pos_correlation_window_seconds: float = 90.0,
    ):
        self._lock = threading.Lock()
        self.unattended_threshold_seconds = unattended_threshold_seconds
        self.pos_correlation_window_seconds = pos_correlation_window_seconds
        self._counters: dict[tuple[str, str], CounterState] = {}

    def _get(self, camera_id: str, zone_id: str, now: float) -> CounterState:
        key = (camera_id, zone_id)
        if key not in self._counters:
            self._counters[key] = CounterState(camera_id=camera_id, zone_id=zone_id, last_occupied_ts=now)
        return self._counters[key]

    def update_occupancy(
        self,
        camera_id: str,
        zone_id: str,
        staff_present: bool,
        timestamp: Optional[float] = None,
        persist: bool = True,
    ) -> Optional[RetailEvent]:
        ts = time.time() if timestamp is None else float(timestamp)
        ev_type: Optional[str] = None
        fact_level = "verified_fact"
        details: dict = {}

        with self._lock:
            st = self._get(camera_id, zone_id, ts)
            if staff_present:
                if not st.occupied:
                    ev_type = "counter_occupied"
                st.occupied = True
                st.last_occupied_ts = ts
                st.unattended_alerted = False
            else:
                if st.occupied:
                    st.occupied = False
                    ev_type = "counter_idle"
                else:
                    idle_s = ts - st.last_occupied_ts
                    if st.drawer_open and idle_s >= self.unattended_threshold_seconds and not st.unattended_alerted:
                        st.unattended_alerted = True
                        ev_type = "unattended_cash_drawer"
                        fact_level = "needs_review"
                        details = {"unattended_seconds": round(idle_s, 1)}
                    elif not st.drawer_open and idle_s >= self.unattended_threshold_seconds and not st.unattended_alerted:
                        st.unattended_alerted = True
                        ev_type = "counter_unattended"
                        fact_level = "inferred_activity"
                        details = {"unattended_seconds": round(idle_s, 1)}

        if not ev_type:
            return None

        ev = RetailEvent(
            event_type=ev_type,
            camera_id=camera_id,
            zone_id=zone_id,
            timestamp=ts,
            fact_level=fact_level,
            confidence=0.82,
            uncertainty="Human review recommended" if fact_level == "needs_review" else None,
            details=details,
        )
        if persist:
            event_engine.record_event_sync(ev, cooldown_seconds=5.0)
        return ev

    def record_drawer_state(
        self,
        camera_id: str,
        zone_id: str,
        opened: bool,
        matched_transaction_id: Optional[str] = None,
        timestamp: Optional[float] = None,
        source: str = "pos_signal",
        persist: bool = True,
    ) -> list[RetailEvent]:
        """Record a cash drawer open/close event and optionally flag unmatched openings."""
        ts = time.time() if timestamp is None else float(timestamp)
        events: list[RetailEvent] = []

        with self._lock:
            st = self._get(camera_id, zone_id, ts)
            st.drawer_open = opened
            if opened:
                st.drawer_opened_at = ts
            else:
                st.drawer_opened_at = None
                st.unattended_alerted = False

        ev_main = RetailEvent(
            event_type="cash_drawer_opened" if opened else "cash_drawer_closed",
            camera_id=camera_id,
            zone_id=zone_id,
            timestamp=ts,
            fact_level="verified_fact" if source in ("pos_signal", "hardware_sensor") else "inferred_activity",
            confidence=0.95 if source in ("pos_signal", "hardware_sensor") else 0.72,
            transaction_id=matched_transaction_id,
            details={"source": source},
        )
        if persist:
            event_engine.record_event_sync(ev_main, cooldown_seconds=1.0)
        events.append(ev_main)

        if opened and not matched_transaction_id:
            ev_unmatched = RetailEvent(
                event_type="transaction_unmatched",
                camera_id=camera_id,
                zone_id=zone_id,
                timestamp=ts,
                fact_level="needs_review",
                confidence=0.80,
                uncertainty="Drawer opened without an associated POS transaction inside the correlation window; review required (not an accusation).",
                details={"source": source, "window_seconds": self.pos_correlation_window_seconds},
            )
            if persist:
                event_engine.record_event_sync(ev_unmatched, cooldown_seconds=5.0)
            events.append(ev_unmatched)

        return events

    def summary(self) -> dict:
        with self._lock:
            return {
                "tracked_counters": len(self._counters),
                "open_drawers": sum(1 for c in self._counters.values() if c.drawer_open),
                "unattended_counters": sum(1 for c in self._counters.values() if not c.occupied),
            }


cash_counter_engine = CashCounterEngine()
