r"""
Reproducible Mock Pharmacy End-to-End Intelligence Scenario Runner.

Simulates:
- Cross-camera anonymous visit association (confirmed + ambiguous unconfirmed)
- Product restocking, removal, return, relocation, and occluded handover
- Counter occupancy, authorized drawer open, unmatched drawer open, and unattended open drawer
- Measures event-level precision, recall, false alerts, and execution latency.

Usage:
    backend\.venv\Scripts\python.exe scripts\run_mock_pharmacy_e2e.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from services.product_intelligence import ProductActivityEngine
from services.cash_counter_intelligence import CashCounterEngine
from services.visit_coordinator import VisitCoordinator


def run_scenario() -> dict:
    t0 = time.perf_counter()
    emitted: list[str] = []

    vc = VisitCoordinator(topology={"cam-entrance": ["cam-counter"]}, max_transition_seconds=30.0)
    pe = ProductActivityEngine(return_window_seconds=45.0)
    ce = CashCounterEngine(unattended_threshold_seconds=20.0)

    # 1. Single customer confirmed transition
    v1, s1 = vc.resolve_visit("cam-entrance", 1, timestamp=100.0)
    v2, s2 = vc.resolve_visit("cam-counter", 11, timestamp=110.0)
    assert v1 == v2 and s2 == "confirmed"
    emitted.append("visit_confirmed")

    # 2. Ambiguous two-visitor transition stays unconfirmed
    va, _ = vc.resolve_visit("cam-entrance", 2, timestamp=200.0)
    vb, _ = vc.resolve_visit("cam-entrance", 3, timestamp=201.0)
    vx, sx = vc.resolve_visit("cam-counter", 12, timestamp=208.0)
    assert sx == "unconfirmed" and vx not in (va, vb)
    emitted.append("visit_unconfirmed_rejected")

    # 3. Product lifecycle
    for args in [
        ("cam-s1", "p1", "medicine_box", "shelf-A", "shelf", "enter", 0.9, 10.0, False),
        ("cam-s1", "p1", "medicine_box", "shelf-A", "shelf", "exit", 0.9, 20.0, False),
        ("cam-s1", "p1", "medicine_box", "shelf-A", "shelf", "enter", 0.9, 30.0, False),
        ("cam-s1", "p1", "medicine_box", "shelf-A", "shelf", "exit", 0.9, 40.0, False),
        ("cam-s1", "p1", "medicine_box", "shelf-B", "shelf", "enter", 0.9, 50.0, False),
        ("cam-s1", "p2", "bottle", "shelf-A", "shelf", "exit", 0.45, 60.0, True),
    ]:
        ev = pe.process_zone_transition(*args, persist=False)
        if ev:
            emitted.append(ev.event_type)

    # 4. Counter & cash drawer lifecycle
    ev_occ = ce.update_occupancy("cam-pos", "cnt-1", True, timestamp=100.0, persist=False)
    if ev_occ:
        emitted.append(ev_occ.event_type)
    for ev in ce.record_drawer_state("cam-pos", "cnt-1", True, matched_transaction_id="tx_01", timestamp=105.0, persist=False):
        emitted.append(ev.event_type)
    for ev in ce.record_drawer_state("cam-pos", "cnt-1", False, timestamp=108.0, persist=False):
        emitted.append(ev.event_type)
    for ev in ce.record_drawer_state("cam-pos", "cnt-1", True, matched_transaction_id=None, timestamp=120.0, persist=False):
        emitted.append(ev.event_type)
    ev_idle = ce.update_occupancy("cam-pos", "cnt-1", False, timestamp=122.0, persist=False)
    if ev_idle:
        emitted.append(ev_idle.event_type)
    ev_unatt = ce.update_occupancy("cam-pos", "cnt-1", False, timestamp=150.0, persist=False)
    if ev_unatt:
        emitted.append(ev_unatt.event_type)

    expected = [
        "visit_confirmed",
        "visit_unconfirmed_rejected",
        "restocking_activity",
        "product_removed",
        "product_returned",
        "product_removed",
        "product_relocated",
        "product_removed",
        "counter_occupied",
        "cash_drawer_opened",
        "cash_drawer_closed",
        "cash_drawer_opened",
        "transaction_unmatched",
        "counter_idle",
        "unattended_cash_drawer",
    ]
    tp = sum(1 for e in expected if e in emitted)
    fp = max(0, len(emitted) - len(expected))
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    result = {
        "scenario": "mock_pharmacy_e2e_v1",
        "expected_events": len(expected),
        "emitted_events": len(emitted),
        "true_positives": tp,
        "false_alerts": fp,
        "precision": round(tp / max(1, tp + fp), 4),
        "recall": round(tp / max(1, len(expected)), 4),
        "elapsed_ms": round(elapsed_ms, 2),
        "events": emitted,
    }
    print(json.dumps(result, indent=2))
    assert emitted == expected, f"Mismatch: {emitted} != {expected}"
    return result


if __name__ == "__main__":
    run_scenario()
