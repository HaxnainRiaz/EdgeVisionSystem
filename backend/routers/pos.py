"""POS Integration & Temporal Retail Event API Router."""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel

from routers.auth import get_current_user
from services.event_engine import event_engine, RetailEvent
from services.product_intelligence import product_activity_engine
from services.cash_counter_intelligence import cash_counter_engine
from services.pos_service import (
    correlate_events_with_pos,
    generate_mock_transactions,
    get_operating_mode,
    import_transactions_csv,
    insert_transaction,
    list_transactions,
)

router = APIRouter(prefix="/api/pos", tags=["POS & Event Intelligence"])


class TransactionIn(BaseModel):
    transaction_id: Optional[str] = None
    timestamp: Optional[float] = None
    register_id: Optional[str] = None
    camera_id: Optional[str] = None
    amount: Optional[float] = None
    currency: str = "USD"
    item_count: Optional[int] = None
    payment_type: Optional[str] = None
    drawer_opened: bool = False
    is_refund: bool = False
    source: str = "pos_api"
    notes: Optional[str] = None


class EventIn(BaseModel):
    event_type: str
    camera_id: str
    zone_id: Optional[str] = None
    track_id: Optional[str] = None
    visit_id: Optional[str] = None
    fact_level: str = "inferred_activity"
    confidence: float = 0.5
    uncertainty: Optional[str] = None
    transaction_id: Optional[str] = None
    details: dict = {}
    cooldown_seconds: Optional[float] = None


class ReviewUpdate(BaseModel):
    review_status: str


@router.get("/mode")
async def pos_mode():
    """Return whether the system is operating in CCTV-only or CCTV+POS mode."""
    return await get_operating_mode()


@router.get("/transactions")
async def get_transactions(
    camera_id: Optional[str] = None,
    start_ts: Optional[float] = None,
    end_ts: Optional[float] = None,
    limit: int = 100,
):
    return {"transactions": await list_transactions(camera_id, start_ts, end_ts, limit)}


@router.post("/transactions")
async def add_transaction(body: TransactionIn):
    tx = await insert_transaction(body.model_dump())
    return {"transaction": tx}


@router.post("/import-csv")
async def import_csv(file: UploadFile = File(...)):
    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="CSV file must be UTF-8 encoded")
    return await import_transactions_csv(text)


@router.post("/simulate")
async def simulate_pos(count: int = 5, camera_id: str = "cam-counter-1"):
    txs = await generate_mock_transactions(count=count, camera_id=camera_id)
    return {"simulated": len(txs), "transactions": txs}


@router.get("/reconciliation")
async def reconciliation(window_seconds: float = 90.0):
    return await correlate_events_with_pos(window_seconds=window_seconds)


@router.get("/events")
async def get_events(
    camera_id: Optional[str] = None,
    zone_id: Optional[str] = None,
    event_type: Optional[str] = None,
    review_status: Optional[str] = None,
    start_ts: Optional[float] = None,
    end_ts: Optional[float] = None,
    limit: int = 100,
):
    events = await event_engine.list_events(
        camera_id=camera_id,
        zone_id=zone_id,
        event_type=event_type,
        review_status=review_status,
        start_ts=start_ts,
        end_ts=end_ts,
        limit=limit,
    )
    return {"events": events}


@router.post("/events")
async def create_event(body: EventIn):
    try:
        ev = RetailEvent(
            event_type=body.event_type,
            camera_id=body.camera_id,
            zone_id=body.zone_id,
            track_id=body.track_id,
            visit_id=body.visit_id,
            fact_level=body.fact_level,
            confidence=body.confidence,
            uncertainty=body.uncertainty,
            transaction_id=body.transaction_id,
            details=body.details,
        )
        saved = await event_engine.record_event(ev, cooldown_seconds=body.cooldown_seconds)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if saved is None:
        return {"emitted": False, "reason": "Suppressed by deduplication cooldown"}
    return {"emitted": True, "event": saved.to_dict()}


@router.patch("/events/{event_id}/review")
async def review_event(event_id: str, body: ReviewUpdate, user=Depends(get_current_user)):
    try:
        ok = await event_engine.update_review_status(
            event_id=event_id,
            review_status=body.review_status,
            reviewed_by=user.get("email", "admin"),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if not ok:
        raise HTTPException(status_code=404, detail="Event not found")
    return {"event_id": event_id, "review_status": body.review_status}


class ProductTransitionIn(BaseModel):
    camera_id: str
    track_id: str
    object_label: str = "product"
    zone_id: str
    zone_role: str = "shelf"
    event_type: str  # enter | exit
    confidence: float = 0.75
    occluded: bool = False
    timestamp: Optional[float] = None


class CounterOccupancyIn(BaseModel):
    camera_id: str
    zone_id: str
    staff_present: bool
    timestamp: Optional[float] = None


class DrawerEventIn(BaseModel):
    camera_id: str
    zone_id: str
    opened: bool
    matched_transaction_id: Optional[str] = None
    source: str = "pos_signal"
    timestamp: Optional[float] = None


@router.get("/intelligence/summary")
async def intelligence_summary():
    """Return live product activity and cash-counter engine state summary."""
    return {
        "product_activity": product_activity_engine.summary(),
        "cash_counter": cash_counter_engine.summary(),
    }


@router.post("/product/transition")
async def record_product_transition(body: ProductTransitionIn):
    ev = product_activity_engine.process_zone_transition(
        camera_id=body.camera_id,
        track_id=body.track_id,
        object_label=body.object_label,
        zone_id=body.zone_id,
        zone_role=body.zone_role,
        event_type=body.event_type,
        confidence=body.confidence,
        timestamp=body.timestamp,
        occluded=body.occluded,
        persist=True,
    )
    if ev is None:
        return {"emitted": False}
    return {"emitted": True, "event": ev.to_dict()}


@router.post("/cash-counter/occupancy")
async def update_counter_occupancy(body: CounterOccupancyIn):
    ev = cash_counter_engine.update_occupancy(
        camera_id=body.camera_id,
        zone_id=body.zone_id,
        staff_present=body.staff_present,
        timestamp=body.timestamp,
        persist=True,
    )
    if ev is None:
        return {"emitted": False}
    return {"emitted": True, "event": ev.to_dict()}


@router.post("/cash-counter/drawer")
async def record_drawer_event(body: DrawerEventIn):
    evs = cash_counter_engine.record_drawer_state(
        camera_id=body.camera_id,
        zone_id=body.zone_id,
        opened=body.opened,
        matched_transaction_id=body.matched_transaction_id,
        timestamp=body.timestamp,
        source=body.source,
        persist=True,
    )
    return {"emitted": len(evs), "events": [e.to_dict() for e in evs]}
