"""Comprehensive E2E mock pharmacy retail intelligence workflow tests."""

import os
import sys
import pytest
import pytest_asyncio
import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config import settings
from database import init_db, seed_demo_user
from main import app
from services.product_intelligence import ProductActivityEngine
from services.cash_counter_intelligence import CashCounterEngine


def test_product_lifecycle_removed_returned_relocated_restocked():
    eng = ProductActivityEngine(return_window_seconds=45.0)

    # Restocking: enters shelf with no prior removal
    e0 = eng.process_zone_transition("cam-1", "obj-1", "medicine_box", "shelf-A", "shelf", "enter", timestamp=10.0, persist=False)
    assert e0 is not None and e0.event_type == "restocking_activity"

    # Removal: leaves shelf
    e1 = eng.process_zone_transition("cam-1", "obj-1", "medicine_box", "shelf-A", "shelf", "exit", timestamp=20.0, persist=False)
    assert e1 is not None and e1.event_type == "product_removed"

    # Returned to same shelf within window
    e2 = eng.process_zone_transition("cam-1", "obj-1", "medicine_box", "shelf-A", "shelf", "enter", timestamp=35.0, persist=False)
    assert e2 is not None and e2.event_type == "product_returned"

    # Removed again then relocated to shelf-B
    eng.process_zone_transition("cam-1", "obj-1", "medicine_box", "shelf-A", "shelf", "exit", timestamp=50.0, persist=False)
    e3 = eng.process_zone_transition("cam-1", "obj-1", "medicine_box", "shelf-B", "shelf", "enter", timestamp=60.0, persist=False)
    assert e3 is not None and e3.event_type == "product_relocated"
    assert e3.details["from_zone_id"] == "shelf-A"

    # Occluded low-confidence transition flags uncertainty and needs_review
    e4 = eng.process_zone_transition(
        "cam-1", "obj-2", "bottle", "shelf-A", "shelf", "exit",
        confidence=0.40, occluded=True, timestamp=70.0, persist=False,
    )
    assert e4 is not None
    assert e4.fact_level == "needs_review"
    assert e4.uncertainty is not None


def test_cash_counter_unattended_and_unmatched_drawer():
    ce = CashCounterEngine(unattended_threshold_seconds=20.0)

    occ = ce.update_occupancy("cam-pos", "counter-1", staff_present=True, timestamp=100.0, persist=False)
    assert occ is not None and occ.event_type == "counter_occupied"

    # Drawer opened WITHOUT POS transaction -> emits drawer_opened + transaction_unmatched (needs_review)
    evs = ce.record_drawer_state("cam-pos", "counter-1", opened=True, matched_transaction_id=None, timestamp=105.0, persist=False)
    assert [e.event_type for e in evs] == ["cash_drawer_opened", "transaction_unmatched"]
    assert evs[1].fact_level == "needs_review"

    # Staff leaves counter
    idle = ce.update_occupancy("cam-pos", "counter-1", staff_present=False, timestamp=110.0, persist=False)
    assert idle is not None and idle.event_type == "counter_idle"

    # Counter remains empty past threshold while drawer is OPEN -> unattended_cash_drawer
    alert = ce.update_occupancy("cam-pos", "counter-1", staff_present=False, timestamp=130.0, persist=False)
    assert alert is not None and alert.event_type == "unattended_cash_drawer"
    assert alert.fact_level == "needs_review"

    # Drawer closed cleanly
    closed = ce.record_drawer_state("cam-pos", "counter-1", opened=False, timestamp=135.0, persist=False)
    assert [e.event_type for e in closed] == ["cash_drawer_closed"]


@pytest_asyncio.fixture
async def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "intel_test.db"))
    await init_db()
    await seed_demo_user()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/auth/login",
            json={"email": "demo@edgevision.local", "password": "DemoUser123!"},
        )
        assert login.status_code == 200
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        yield client


@pytest.mark.asyncio
async def test_intelligence_api_end_to_end(api_client):
    r1 = await api_client.post(
        "/api/pos/product/transition",
        json={
            "camera_id": "cam-shelf-1",
            "track_id": "t9",
            "object_label": "bottle",
            "zone_id": "shelf-otc",
            "zone_role": "shelf",
            "event_type": "exit",
            "confidence": 0.82,
        },
    )
    assert r1.status_code == 200
    assert r1.json()["event"]["event_type"] == "product_removed"

    r2 = await api_client.post(
        "/api/pos/cash-counter/drawer",
        json={
            "camera_id": "cam-pos-1",
            "zone_id": "counter-main",
            "opened": True,
            "matched_transaction_id": None,
        },
    )
    assert r2.status_code == 200
    assert r2.json()["emitted"] == 2

    summ = await api_client.get("/api/pos/intelligence/summary")
    assert summ.status_code == 200
    assert summ.json()["product_activity"]["tracked_objects"] >= 1
    assert summ.json()["cash_counter"]["open_drawers"] >= 1
