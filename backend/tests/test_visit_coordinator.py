"""Unit tests for non-biometric multi-camera VisitCoordinator."""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.visit_coordinator import VisitCoordinator


def test_single_candidate_cross_camera_confirmed():
    vc = VisitCoordinator(topology={"cam-entrance": ["cam-counter"]}, max_transition_seconds=30.0)
    vid1, st1 = vc.resolve_visit("cam-entrance", track_id=7, timestamp=100.0, zone_id="entrance")
    assert st1 == "local_only"

    vid2, st2 = vc.resolve_visit("cam-counter", track_id=21, timestamp=112.0, zone_id="counter")
    assert vid2 == vid1
    assert st2 == "confirmed"


def test_ambiguous_candidates_stay_unconfirmed():
    vc = VisitCoordinator(topology={"cam-entrance": ["cam-counter"]}, max_transition_seconds=30.0)
    vid1, _ = vc.resolve_visit("cam-entrance", track_id=1, timestamp=100.0)
    vid2, _ = vc.resolve_visit("cam-entrance", track_id=2, timestamp=102.0)
    assert vid1 != vid2

    # Two upstream candidates inside window -> MUST NOT force a merge
    vid3, st3 = vc.resolve_visit("cam-counter", track_id=9, timestamp=110.0)
    assert st3 == "unconfirmed"
    assert vid3 not in (vid1, vid2)


def test_expired_visit_not_linked():
    vc = VisitCoordinator(topology={"cam-entrance": ["cam-counter"]}, max_transition_seconds=10.0)
    vid1, _ = vc.resolve_visit("cam-entrance", track_id=1, timestamp=100.0)
    vid2, st2 = vc.resolve_visit("cam-counter", track_id=2, timestamp=130.0)
    assert vid2 != vid1
    assert st2 == "local_only"
