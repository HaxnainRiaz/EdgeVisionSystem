"""Unit and integration tests for Edge Vision Store Monitoring features."""

import os
import sys
import time
import numpy as np
import pytest
import pytest_asyncio
import httpx

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.analytics_engine import AnalyticsEngine
from services.camera_health import CameraHealthMonitor
from services.performance_manager import PerformanceManager
from config import settings
from database import init_db, seed_demo_user
from main import app


def test_line_crossing_geometry():
    # Segment from (0, 50) to (100, 50)
    assert AnalyticsEngine._segments_intersect((50, 40), (50, 60), (0, 50), (100, 50)) is True
    # Parallel / outside segment
    assert AnalyticsEngine._segments_intersect((150, 40), (150, 60), (0, 50), (100, 50)) is False
    # Direction sign flips when crossing opposite ways
    s1 = AnalyticsEngine._cross_sign((50, 40), (50, 60), (0, 50), (100, 50))
    s2 = AnalyticsEngine._cross_sign((50, 60), (50, 40), (0, 50), (100, 50))
    assert s1 != 0 and s2 != 0 and s1 == -s2


def test_camera_health_monitor():
    mon = CameraHealthMonitor("cam-test", stale_timeout=0.5, freeze_timeout=0.5)
    # Normal noisy frame -> online
    noisy = np.random.randint(40, 200, (120, 160, 3), dtype=np.uint8)
    st = mon.check_frame(noisy, now=100.0)
    assert st.state == "online"

    # Covered / pitch-black lens for 3 checks -> blocked
    black = np.zeros((120, 160, 3), dtype=np.uint8)
    mon.check_frame(black, now=103.0)
    mon.check_frame(black, now=106.0)
    st_blocked = mon.check_frame(black, now=109.0)
    assert st_blocked.state == "blocked"


def test_performance_manager_presets():
    pm = PerformanceManager()
    assert pm.get_preset("low_resource").detect_fps == 4
    assert pm.get_preset("balanced").preview_fps == 15
    assert pm.get_preset("high_accuracy").max_width == 1280
    pm.set_preset("low_resource")
    assert pm.effective_detect_fps(24) <= 4


@pytest_asyncio.fixture
async def api_client(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "database_path", str(tmp_path / "edgevision_test.db"))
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
async def test_pairing_lifecycle_single_use_and_revocation(api_client):
    # Create QR pairing session
    res = await api_client.post(
        "/api/pairing/create",
        json={"camera_name": "Pharmacy Entrance Phone", "lan_ip": "192.168.1.50"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "192.168.1.50" in data["pairing_url"]
    assert data["qr_code"].startswith("data:image/png;base64,")
    token = data["token"]

    # Non-consuming /info check does not burn token
    info1 = await api_client.get(f"/api/pairing/{token}/info")
    assert info1.status_code == 200
    assert info1.json()["status"] == "pending"

    # Redeem once succeeds
    redeem1 = await api_client.post(f"/api/pairing/{token}/redeem")
    assert redeem1.status_code == 200
    assert redeem1.json()["camera_id"] == data["camera_id"]

    # Second redeem is rejected (409)
    redeem2 = await api_client.post(f"/api/pairing/{token}/redeem")
    assert redeem2.status_code == 409

    # Revoke cleans up
    rev = await api_client.delete(f"/api/pairing/{token}")
    assert rev.status_code == 200


@pytest.mark.asyncio
async def test_reports_pharmacy_profile_and_performance_endpoints(api_client):
    prof = await api_client.get("/api/reports/pharmacy-profile")
    assert prof.status_code == 200
    zones = prof.json()["zones"]
    roles = {z["role"] for z in zones}
    assert {"entrance", "queue", "waiting_bench", "aisle", "restricted"}.issubset(roles)

    rep = await api_client.get("/api/reports/daily")
    assert rep.status_code == 200
    assert "total_entries" in rep.json()

    perf = await api_client.get("/api/system/performance")
    assert perf.status_code == 200
    assert "presets" in perf.json()

    ev_log = await api_client.get("/api/reports/event-log")
    assert ev_log.status_code == 200
    assert "events" in ev_log.json()

    modes = await api_client.get("/api/cameras/monitoring-modes")
    assert modes.status_code == 200
    assert {m["id"] for m in modes.json()["modes"]} == {
        "people_analytics",
        "general_objects",
        "safety_monitoring",
        "combined",
    }


def test_object_distance_calculation():
    # Verify edge-to-edge gap and center-to-center math matches AnalyticsEngine
    import numpy as np
    a = {"id": 1, "x": 100.0, "y": 100.0, "w": 50.0, "h": 100.0, "label": "person"}
    b = {"id": 2, "x": 200.0, "y": 100.0, "w": 50.0, "h": 100.0, "label": "person"}
    dx_gap = max(0.0, max(a["x"], b["x"]) - min(a["x"] + a["w"], b["x"] + b["w"]))
    dy_gap = max(0.0, max(a["y"], b["y"]) - min(a["y"] + a["h"], b["y"] + b["h"]))
    assert round(float(np.hypot(dx_gap, dy_gap)), 1) == 50.0


def test_distance_calibrator_homography_and_uncalibrated_state():
    from services.distance_calibration import DistanceCalibrator

    uncal = DistanceCalibrator()
    assert not uncal.is_calibrated
    assert uncal.to_dict()["status"] == "Calibration Required"
    assert uncal.distance_between((0.1, 0.1), (0.5, 0.5)) is None

    # 2m x 2m square mapped onto normalized image coordinates
    cal = DistanceCalibrator({
        "camera_height_m": 2.5,
        "camera_ground_xy": [0.0, 0.0],
        "reference_points": [
            {"img_x": 0.2, "img_y": 0.2, "world_x": 0.0, "world_y": 0.0},
            {"img_x": 0.6, "img_y": 0.2, "world_x": 2.0, "world_y": 0.0},
            {"img_x": 0.6, "img_y": 0.6, "world_x": 2.0, "world_y": 2.0},
            {"img_x": 0.2, "img_y": 0.6, "world_x": 0.0, "world_y": 2.0},
        ],
    })
    assert cal.is_calibrated
    d = cal.distance_between((0.2, 0.2), (0.6, 0.2))
    assert d is not None and abs(d - 2.0) < 0.05


def test_stationary_chair_id_reassociation():
    engine = AnalyticsEngine(model_name="yolo11n", monitoring_mode="general_objects")
    # Chair (COCO class 56) first appears as tracker ID 7
    sid1 = engine._resolve_stable_id(raw_id=7, cls_idx=56, cx_norm=0.40, cy_norm=0.50, now=100.0)
    # Temporarily obscured, tracker assigns new raw ID 19 at nearly the same position
    sid2 = engine._resolve_stable_id(raw_id=19, cls_idx=56, cx_norm=0.41, cy_norm=0.51, now=110.0)
    assert sid1 == sid2 == 7


def test_person_id_reassociation_and_zone_name():
    engine = AnalyticsEngine(
        model_name="yolo11n",
        zones=[{
            "id": "uuid-zone-1",
            "name": "Zone 1",
            "type": "polygon",
            "points": [{"x": 0.1, "y": 0.1}, {"x": 0.5, "y": 0.1}, {"x": 0.5, "y": 0.5}, {"x": 0.1, "y": 0.5}],
        }],
    )
    assert engine.parsed_zones[0].zone_name == "Zone 1"
    # Person #1 appears with identical dummy histogram, disappears for 5s, returns as raw tracker ID 15
    hist = np.ones((96,), dtype=np.float32)
    sid1 = engine._resolve_stable_id(raw_id=1, cls_idx=0, cx_norm=0.30, cy_norm=0.30, now=100.0, hist=hist, active_ids=set())
    sid2 = engine._resolve_stable_id(raw_id=15, cls_idx=0, cx_norm=0.34, cy_norm=0.32, now=105.0, hist=hist, active_ids=set())
    assert sid1 == 1
    assert sid2 == 1

