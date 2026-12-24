"""Tests for Temporal Event Engine, POS Integration, and QR pairing diagnostics."""

import os
import sys
import time
import pytest
import pytest_asyncio
import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from config import settings
from database import init_db, seed_demo_user
from main import app
from services.event_engine import TemporalEventEngine, RetailEvent


def test_event_engine_cooldown_deduplication():
    engine = TemporalEventEngine(default_cooldown_seconds=10.0)
    ev1 = RetailEvent(event_type="restricted_zone_entry", camera_id="cam-1", zone_id="z1", track_id="t1", timestamp=100.0)
    ev2 = RetailEvent(event_type="restricted_zone_entry", camera_id="cam-1", zone_id="z1", track_id="t1", timestamp=105.0)
    ev3 = RetailEvent(event_type="restricted_zone_entry", camera_id="cam-1", zone_id="z1", track_id="t1", timestamp=115.0)

    assert engine.should_emit(ev1) is True
    assert engine.should_emit(ev2) is False  # inside 10s cooldown
    assert engine.should_emit(ev3) is True   # after cooldown expires


def test_event_engine_rejects_invalid_event_type():
    engine = TemporalEventEngine()
    bad = RetailEvent(event_type="theft_confirmed", camera_id="cam-1")
    with pytest.raises(ValueError):
        engine.should_emit(bad)


@pytest_asyncio.fixture
async def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "pos_events_test.db"))
    await init_db()
    await seed_demo_user()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        login = await client.post(
            "/api/auth/login",
            json={"email": "demo@edgevision.local", "password": "DemoUser123!"},
        )
        assert login.status_code == 200
        token = login.json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        yield client


@pytest.mark.asyncio
async def test_cctv_only_mode_and_pos_correlation(api_client):
    # Initially CCTV-only mode
    mode = await api_client.get("/api/pos/mode")
    assert mode.status_code == 200
    assert mode.json()["mode"] == "cctv_only"

    now = time.time()
    # Emit checkout interaction event
    ev_res = await api_client.post(
        "/api/pos/events",
        json={
            "event_type": "checkout_interaction",
            "camera_id": "cam-counter-1",
            "zone_id": "counter",
            "track_id": "t42",
            "fact_level": "inferred_activity",
            "confidence": 0.78,
            "uncertainty": "No POS record yet",
        },
    )
    assert ev_res.status_code == 200
    assert ev_res.json()["emitted"] is True
    event_id = ev_res.json()["event"]["event_id"]

    # Duplicate inside cooldown is suppressed
    dup = await api_client.post(
        "/api/pos/events",
        json={
            "event_type": "checkout_interaction",
            "camera_id": "cam-counter-1",
            "zone_id": "counter",
            "track_id": "t42",
            "fact_level": "inferred_activity",
            "confidence": 0.78,
        },
    )
    assert dup.status_code == 200
    assert dup.json()["emitted"] is False

    # Reconciliation before POS reports unknown outcomes
    rec0 = await api_client.get("/api/pos/reconciliation")
    assert rec0.status_code == 200
    assert rec0.json()["mode"] == "cctv_only"
    assert rec0.json()["unknown_outcome_events"] == 1

    # Add matching POS transaction
    tx_res = await api_client.post(
        "/api/pos/transactions",
        json={
            "transaction_id": "tx_1001",
            "timestamp": now + 10.0,
            "camera_id": "cam-counter-1",
            "amount": 19.50,
            "payment_type": "cash",
            "drawer_opened": True,
        },
    )
    assert tx_res.status_code == 200

    # Now mode is cctv_plus_pos and event correlates
    rec1 = await api_client.get("/api/pos/reconciliation?window_seconds=60")
    assert rec1.status_code == 200
    assert rec1.json()["mode"] == "cctv_plus_pos"
    assert rec1.json()["matched_events"] == 1

    # Human review workflow
    rev = await api_client.patch(
        f"/api/pos/events/{event_id}/review",
        json={"review_status": "confirmed"},
    )
    assert rev.status_code == 200
    assert rev.json()["review_status"] == "confirmed"


@pytest.mark.asyncio
async def test_pairing_diagnostics_endpoint(api_client):
    res = await api_client.get("/api/pairing/diagnostics")
    assert res.status_code == 200
    data = res.json()
    assert "preferred_ip" in data
    assert "candidates" in data
    assert "warnings" in data
    assert 5173 in data["firewall_ports"]
    assert 8000 in data["firewall_ports"]
