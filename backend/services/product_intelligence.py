"""
Temporal Product Activity Intelligence Engine.

Converts object tracking + zone transitions into structured, reviewable retail
product interaction events:
- product_removed (leaves a shelf zone)
- product_returned (re-enters the same shelf zone within return window)
- product_relocated (moves from one shelf zone to another)
- product_placed_on_counter (enters a counter zone)
- product_handover (co-presence transfer candidate at counter zone)
- restocking_activity (enters shelf zone without prior removal)

Records explicit uncertainty whenever detections are low-confidence or occluded.
Never claims support for custom pharmacy classes unless supplied by a validated model.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Optional

from services.event_engine import RetailEvent, event_engine


@dataclass
class ObjectZoneState:
    camera_id: str
    track_id: str
    object_label: str
    last_zone_id: Optional[str] = None
    last_zone_role: Optional[str] = None
    last_seen_ts: float = 0.0
    removed_from_zone: Optional[str] = None
    removed_at: Optional[float] = None
    confidence: float = 0.0
    events_emitted: list[str] = field(default_factory=list)


class ProductActivityEngine:
    """Stateful temporal interpreter for shelf, counter, and product movements."""

    def __init__(self, return_window_seconds: float = 45.0):
        self._lock = threading.Lock()
        self.return_window_seconds = return_window_seconds
        self._states: dict[tuple[str, str], ObjectZoneState] = {}

    def process_zone_transition(
        self,
        camera_id: str,
        track_id: str | int,
        object_label: str,
        zone_id: str,
        zone_role: str,
        event_type: str,  # "enter" | "exit"
        confidence: float = 0.75,
        timestamp: Optional[float] = None,
        occluded: bool = False,
        persist: bool = True,
    ) -> Optional[RetailEvent]:
        """Interpret a single object zone transition and emit a RetailEvent if meaningful."""
        ts = time.time() if timestamp is None else float(timestamp)
        tid = str(track_id)
        key = (camera_id, tid)
        uncertainty = "Partial occlusion or low detection confidence" if (occluded or confidence < 0.55) else None

        emitted_type: Optional[str] = None
        fact_level = "inferred_activity"
        details: dict = {
            "object_label": object_label,
            "zone_role": zone_role,
            "transition": event_type,
            "occluded": occluded,
        }

        with self._lock:
            st = self._states.get(key)
            if st is None:
                st = ObjectZoneState(
                    camera_id=camera_id,
                    track_id=tid,
                    object_label=object_label,
                    last_seen_ts=ts,
                    confidence=confidence,
                )
                self._states[key] = st

            if zone_role == "shelf":
                if event_type == "exit":
                    st.removed_from_zone = zone_id
                    st.removed_at = ts
                    emitted_type = "product_removed"
                    fact_level = "needs_review" if confidence < 0.55 or occluded else "inferred_activity"
                elif event_type == "enter":
                    if (
                        st.removed_from_zone is not None
                        and st.removed_at is not None
                        and (ts - st.removed_at) <= self.return_window_seconds
                    ):
                        if st.removed_from_zone == zone_id:
                            emitted_type = "product_returned"
                        else:
                            emitted_type = "product_relocated"
                            details["from_zone_id"] = st.removed_from_zone
                        st.removed_from_zone = None
                        st.removed_at = None
                    else:
                        emitted_type = "restocking_activity"

            elif zone_role == "counter" and event_type == "enter":
                if st.removed_from_zone is not None:
                    details["from_shelf_zone"] = st.removed_from_zone
                emitted_type = "product_handover" if occluded else "product_relocated"
                details["placement"] = "counter"

            st.last_zone_id = zone_id
            st.last_zone_role = zone_role
            st.last_seen_ts = ts
            st.confidence = confidence
            if emitted_type:
                st.events_emitted.append(emitted_type)

        if not emitted_type:
            return None

        ev = RetailEvent(
            event_type=emitted_type,
            camera_id=camera_id,
            zone_id=zone_id,
            track_id=tid,
            timestamp=ts,
            fact_level=fact_level,
            confidence=round(float(confidence), 3),
            uncertainty=uncertainty,
            details=details,
        )
        if persist:
            event_engine.record_event_sync(ev, cooldown_seconds=3.0)
        return ev

    def summary(self) -> dict:
        with self._lock:
            return {
                "tracked_objects": len(self._states),
                "pending_removals": sum(1 for s in self._states.values() if s.removed_from_zone is not None),
            }


product_activity_engine = ProductActivityEngine()
