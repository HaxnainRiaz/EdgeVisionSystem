"""
POS Integration Service & Mock Pharmacy POS Simulator.

Supports:
- CCTV-only mode (no POS records available; purchase outcomes clearly labeled 'unknown').
- CCTV+POS mode (correlates observed checkout/counter events with recorded POS transactions).
- Safe CSV transaction import.
- Local mock transaction simulator clearly marked with source='mock_simulator'.

Never invents payment amounts or purchase confirmations from video alone.
"""

from __future__ import annotations

import csv
import io
import json
import random
import time
import uuid
from typing import Optional

from database import get_db


async def get_operating_mode() -> dict:
    """Report whether the system currently has POS data (cctv_plus_pos vs cctv_only)."""
    db = await get_db()
    try:
        row = await (await db.execute("SELECT COUNT(*) FROM pos_transactions")).fetchone()
        count = int(row[0]) if row else 0
    finally:
        await db.close()
    return {
        "mode": "cctv_plus_pos" if count > 0 else "cctv_only",
        "transaction_count": count,
        "analytics_note": (
            "POS records present; checkout correlation active."
            if count > 0
            else "CCTV-only mode: purchase outcomes are estimated/unknown until POS records are imported."
        ),
    }


async def insert_transaction(tx: dict) -> dict:
    """Insert or replace a single POS transaction record."""
    tx_id = str(tx.get("transaction_id") or f"tx_{uuid.uuid4().hex[:10]}")
    ts = float(tx.get("timestamp") or time.time())
    record = {
        "transaction_id": tx_id,
        "timestamp": ts,
        "register_id": tx.get("register_id"),
        "camera_id": tx.get("camera_id"),
        "amount": float(tx["amount"]) if tx.get("amount") not in (None, "") else None,
        "currency": str(tx.get("currency") or "USD"),
        "item_count": int(tx["item_count"]) if tx.get("item_count") not in (None, "") else None,
        "payment_type": tx.get("payment_type"),
        "drawer_opened": 1 if tx.get("drawer_opened") else 0,
        "is_refund": 1 if tx.get("is_refund") else 0,
        "source": str(tx.get("source") or "pos_api"),
        "barcode_refs": json.dumps(tx.get("barcode_refs")) if isinstance(tx.get("barcode_refs"), (list, dict)) else tx.get("barcode_refs"),
        "notes": tx.get("notes"),
    }

    db = await get_db()
    try:
        await db.execute(
            """INSERT OR REPLACE INTO pos_transactions (
                transaction_id, timestamp, register_id, camera_id, amount, currency,
                item_count, payment_type, drawer_opened, is_refund, source, barcode_refs, notes
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                record["transaction_id"],
                record["timestamp"],
                record["register_id"],
                record["camera_id"],
                record["amount"],
                record["currency"],
                record["item_count"],
                record["payment_type"],
                record["drawer_opened"],
                record["is_refund"],
                record["source"],
                record["barcode_refs"],
                record["notes"],
            ),
        )
        await db.commit()
    finally:
        await db.close()
    return record


async def import_transactions_csv(csv_text: str) -> dict:
    """Parse and import POS transactions from CSV text."""
    reader = csv.DictReader(io.StringIO(csv_text))
    imported = 0
    errors: list[str] = []
    for idx, row in enumerate(reader, start=1):
        try:
            raw_ts = row.get("timestamp")
            ts = float(raw_ts) if raw_ts not in (None, "") else time.time()
            await insert_transaction(
                {
                    "transaction_id": row.get("transaction_id") or None,
                    "timestamp": ts,
                    "register_id": row.get("register_id"),
                    "camera_id": row.get("camera_id"),
                    "amount": row.get("amount"),
                    "currency": row.get("currency") or "USD",
                    "item_count": row.get("item_count"),
                    "payment_type": row.get("payment_type"),
                    "drawer_opened": str(row.get("drawer_opened", "")).lower() in ("1", "true", "yes"),
                    "is_refund": str(row.get("is_refund", "")).lower() in ("1", "true", "yes"),
                    "source": "csv_import",
                    "barcode_refs": row.get("barcode_refs"),
                    "notes": row.get("notes"),
                }
            )
            imported += 1
        except Exception as exc:
            errors.append(f"Row {idx}: {exc}")
    return {"imported": imported, "errors": errors}


async def generate_mock_transactions(
    count: int = 5,
    camera_id: str = "cam-counter-1",
    register_id: str = "POS-1",
) -> list[dict]:
    """Generate clearly labeled mock pharmacy transactions for local testing."""
    count = min(max(count, 1), 100)
    now = time.time()
    rng = random.Random()
    results = []
    for i in range(count):
        payment = rng.choice(["cash", "card", "mobile"])
        tx = await insert_transaction(
            {
                "transaction_id": f"mock_{uuid.uuid4().hex[:8]}",
                "timestamp": now - i * rng.randint(45, 300),
                "register_id": register_id,
                "camera_id": camera_id,
                "amount": round(rng.uniform(3.50, 85.00), 2),
                "currency": "USD",
                "item_count": rng.randint(1, 6),
                "payment_type": payment,
                "drawer_opened": payment == "cash",
                "is_refund": False,
                "source": "mock_simulator",
                "notes": "Synthetic mock POS transaction for local testing only",
            }
        )
        results.append(tx)
    return results


async def list_transactions(
    camera_id: Optional[str] = None,
    start_ts: Optional[float] = None,
    end_ts: Optional[float] = None,
    limit: int = 100,
) -> list[dict]:
    clauses: list[str] = []
    params: list = []
    if camera_id:
        clauses.append("camera_id = ?")
        params.append(camera_id)
    if start_ts is not None:
        clauses.append("timestamp >= ?")
        params.append(start_ts)
    if end_ts is not None:
        clauses.append("timestamp <= ?")
        params.append(end_ts)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM pos_transactions {where} ORDER BY timestamp DESC LIMIT ?"
    params.append(min(max(limit, 1), 500))

    db = await get_db()
    try:
        rows = await (await db.execute(sql, params)).fetchall()
        return [dict(r) for r in rows]
    finally:
        await db.close()


async def correlate_events_with_pos(window_seconds: float = 90.0) -> dict:
    """
    Correlate checkout/cash-drawer retail events with recorded POS transactions
    using a configurable timestamp window. Never accuses theft automatically.
    """
    db = await get_db()
    try:
        tx_rows = await (
            await db.execute(
                "SELECT transaction_id, timestamp, camera_id, amount, currency, drawer_opened, is_refund, source "
                "FROM pos_transactions ORDER BY timestamp DESC LIMIT 500"
            )
        ).fetchall()
        ev_rows = await (
            await db.execute(
                "SELECT event_id, timestamp, camera_id, event_type, transaction_id, review_status "
                "FROM retail_events WHERE event_type IN ('checkout_interaction', 'cash_drawer_opened', 'visible_cash_movement') "
                "ORDER BY timestamp DESC LIMIT 500"
            )
        ).fetchall()
    finally:
        await db.close()

    txs = [dict(r) for r in tx_rows]
    events = [dict(r) for r in ev_rows]

    if not txs:
        return {
            "mode": "cctv_only",
            "matched_events": 0,
            "unmatched_events": 0,
            "unknown_outcome_events": len(events),
            "unmatched_transactions": 0,
            "note": "No POS records available. Purchase outcomes remain 'unknown' in CCTV-only mode.",
            "matches": [],
        }

    used_tx_ids: set[str] = set()
    matches = []
    unmatched_events = 0

    for ev in events:
        best_tx = None
        best_dt = window_seconds + 1.0
        for tx in txs:
            if tx["transaction_id"] in used_tx_ids:
                continue
            if tx.get("camera_id") and ev.get("camera_id") and tx["camera_id"] != ev["camera_id"]:
                continue
            dt = abs(float(ev["timestamp"]) - float(tx["timestamp"]))
            if dt <= window_seconds and dt < best_dt:
                best_dt = dt
                best_tx = tx

        if best_tx is not None:
            used_tx_ids.add(best_tx["transaction_id"])
            matches.append(
                {
                    "event_id": ev["event_id"],
                    "transaction_id": best_tx["transaction_id"],
                    "time_delta_seconds": round(best_dt, 2),
                    "classification": "transaction_matched",
                }
            )
        else:
            unmatched_events += 1

    return {
        "mode": "cctv_plus_pos",
        "window_seconds": window_seconds,
        "matched_events": len(matches),
        "unmatched_events": unmatched_events,
        "unknown_outcome_events": 0,
        "unmatched_transactions": len(txs) - len(used_tx_ids),
        "note": "Unmatched events require human review and do not represent accusations.",
        "matches": matches,
    }
