"""
Multi-Camera Anonymous Visit Coordinator (Non-Biometric).

Maintains separate identifiers for:
- camera_id: physical camera source
- track_id: camera-local ByteTrack ID
- visit_id: temporary anonymous store visit identifier

Associates tracks across cameras ONLY using:
- synchronized timestamps
- configured camera topology transitions (e.g., cam-entrance -> cam-counter)
- temporal continuity bounds

When multiple candidate visits match within the transition window, the
association is explicitly kept UNCONFIRMED (`confirmed=False`, `status='unconfirmed'`).
No facial recognition or permanent biometric identifiers are ever used.
"""

from __future__ import annotations

import threading
import time
import uuid
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class AnonymousVisit:
    visit_id: str
    started_at: float
    last_seen_at: float
    last_camera_id: str
    last_zone_id: Optional[str] = None
    camera_tracks: dict[str, list[int]] = field(default_factory=dict)
    confirmed_links: bool = True
    association_status: str = "local_only"  # local_only | confirmed | unconfirmed


class VisitCoordinator:
    """Thread-safe cross-camera anonymous visit associator."""

    def __init__(self, topology: Optional[dict[str, list[str]]] = None, max_transition_seconds: float = 45.0):
        self._lock = threading.Lock()
        # topology: {from_camera_id: [reachable_next_camera_ids]}
        self.topology: dict[str, list[str]] = topology or {}
        self.max_transition_seconds = max_transition_seconds
        self._visits: dict[str, AnonymousVisit] = {}
        self._local_to_visit: dict[tuple[str, int], str] = {}

    def set_topology(self, topology: dict[str, list[str]]) -> None:
        with self._lock:
            self.topology = dict(topology)

    def resolve_visit(
        self,
        camera_id: str,
        track_id: int,
        timestamp: Optional[float] = None,
        zone_id: Optional[str] = None,
    ) -> tuple[str, str]:
        """
        Return (visit_id, association_status) for a camera-local track.
        Never forces an ambiguous cross-camera merge.
        """
        now = time.time() if timestamp is None else float(timestamp)
        key = (camera_id, int(track_id))

        with self._lock:
            if key in self._local_to_visit:
                vid = self._local_to_visit[key]
                visit = self._visits.get(vid)
                if visit is not None:
                    visit.last_seen_at = now
                    visit.last_camera_id = camera_id
                    if zone_id:
                        visit.last_zone_id = zone_id
                    return vid, visit.association_status

            # Search recent visits on upstream cameras allowed by topology
            candidates: list[AnonymousVisit] = []
            for visit in self._visits.values():
                if visit.last_camera_id == camera_id:
                    continue
                dt = now - visit.last_seen_at
                if not (0.0 <= dt <= self.max_transition_seconds):
                    continue
                allowed_next = self.topology.get(visit.last_camera_id, [])
                if camera_id in allowed_next:
                    candidates.append(visit)

            if len(candidates) == 1:
                visit = candidates[0]
                visit.last_seen_at = now
                visit.last_camera_id = camera_id
                visit.last_zone_id = zone_id
                visit.camera_tracks.setdefault(camera_id, []).append(int(track_id))
                visit.confirmed_links = True
                visit.association_status = "confirmed"
                self._local_to_visit[key] = visit.visit_id
                return visit.visit_id, "confirmed"

            # Zero or ambiguous (>1) candidates: create a new anonymous visit ID
            vid = f"visit_{uuid.uuid4().hex[:10]}"
            status = "unconfirmed" if len(candidates) > 1 else "local_only"
            self._visits[vid] = AnonymousVisit(
                visit_id=vid,
                started_at=now,
                last_seen_at=now,
                last_camera_id=camera_id,
                last_zone_id=zone_id,
                camera_tracks={camera_id: [int(track_id)]},
                confirmed_links=(len(candidates) == 0),
                association_status=status,
            )
            self._local_to_visit[key] = vid
            return vid, status

    def prune_expired(self, now: Optional[float] = None, max_idle_seconds: float = 600.0) -> int:
        ts = time.time() if now is None else float(now)
        with self._lock:
            expired = [vid for vid, v in self._visits.items() if ts - v.last_seen_at > max_idle_seconds]
            for vid in expired:
                self._visits.pop(vid, None)
            self._local_to_visit = {k: v for k, v in self._local_to_visit.items() if v not in expired}
            return len(expired)


visit_coordinator = VisitCoordinator()
