"""DealBasket V14 Delivery Partner & Logistics Router."""
import datetime
import uuid
from typing import Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from .db import db, many, now

router = APIRouter(prefix="/api/rider", tags=["Delivery Partners"])

RIDER_SCHEMA = """
CREATE TABLE IF NOT EXISTS rider_applications_v14 (
    id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL,
    vehicle_type TEXT NOT NULL,
    vehicle_number TEXT NOT NULL,
    license_ref TEXT NOT NULL DEFAULT '',
    kyc_ref TEXT NOT NULL DEFAULT '',
    bank_account_ref TEXT NOT NULL DEFAULT '',
    bank_ifsc TEXT NOT NULL DEFAULT '',
    preferred_zone TEXT NOT NULL DEFAULT 'default',
    status TEXT NOT NULL DEFAULT 'pending',
    is_online INTEGER NOT NULL DEFAULT 0,
    last_lat REAL,
    last_lng REAL,
    last_ping_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rider_earnings_v14 (
    id TEXT PRIMARY KEY,
    rider_id TEXT NOT NULL,
    order_id TEXT NOT NULL,
    base_payout INTEGER NOT NULL DEFAULT 25,
    distance_incentive INTEGER NOT NULL DEFAULT 10,
    peak_incentive INTEGER NOT NULL DEFAULT 15,
    total_payout INTEGER NOT NULL DEFAULT 50,
    status TEXT NOT NULL DEFAULT 'accrued',
    created_at TEXT NOT NULL
);
"""

def ensure_rider_tables():
    with db() as c:
        for stmt in RIDER_SCHEMA.split(";"):
            s = stmt.strip()
            if s:
                c.execute(s)

class RiderRegisterReq(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    phone: str = Field(..., min_length=8, max_length=20)
    email: str = Field(..., min_length=5, max_length=120)
    vehicle_type: str = Field(..., pattern="^(bike|scooter|ev|bicycle)$")
    vehicle_number: str = Field(..., min_length=2, max_length=32)
    license_ref: str = ""
    kyc_ref: str = ""
    bank_account_ref: str = ""
    bank_ifsc: str = ""
    preferred_zone: str = "any"

class RiderStatusReq(BaseModel):
    rider_id: str
    is_online: bool
    lat: Optional[float] = None
    lng: Optional[float] = None

class OrderActionReq(BaseModel):
    rider_id: str
    otp: Optional[str] = None

@router.post("/register")
def register_rider(body: RiderRegisterReq):
    ensure_rider_tables()
    rider_id = "RDR-" + uuid.uuid4().hex[:10].upper()
    ts = now()
    with db() as c:
        existing = c.execute("SELECT id FROM rider_applications_v14 WHERE phone = ?", (body.phone.strip(),)).fetchone()
        if existing:
            raise HTTPException(status_code=409, detail="A delivery partner application with this phone already exists.")
        c.execute(
            """INSERT INTO rider_applications_v14
               (id, full_name, phone, email, vehicle_type, vehicle_number, license_ref, kyc_ref,
                bank_account_ref, bank_ifsc, preferred_zone, status, is_online, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?)""",
            (
                rider_id, body.full_name.strip(), body.phone.strip(), body.email.strip().lower(),
                body.vehicle_type, body.vehicle_number.strip().upper(),
                body.license_ref.strip(), body.kyc_ref.strip(),
                body.bank_account_ref.strip(), body.bank_ifsc.strip().upper(),
                body.preferred_zone.strip(), ts
            )
        )
    return {
        "rider_id": rider_id,
        "status": "pending",
        "message": "Application submitted. Pending DealBasket admin verification."
    }

@router.get("/admin/applications")
def list_applications(status: Optional[str] = None):
    ensure_rider_tables()
    with db() as c:
        if status:
            rows = many(c, "SELECT * FROM rider_applications_v14 WHERE status = ? ORDER BY created_at DESC", (status,))
        else:
            rows = many(c, "SELECT * FROM rider_applications_v14 ORDER BY created_at DESC")
    return {"applications": rows}

@router.post("/admin/applications/{rider_id}/approve")
def approve_rider(rider_id: str):
    ensure_rider_tables()
    with db() as c:
        row = c.execute("SELECT id FROM rider_applications_v14 WHERE id = ?", (rider_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Rider application not found.")
        c.execute("UPDATE rider_applications_v14 SET status = 'approved' WHERE id = ?", (rider_id,))
    return {"rider_id": rider_id, "status": "approved", "message": "Delivery partner approved and activated."}

@router.post("/admin/applications/{rider_id}/reject")
def reject_rider(rider_id: str):
    ensure_rider_tables()
    with db() as c:
        c.execute("UPDATE rider_applications_v14 SET status = 'rejected', is_online = 0 WHERE id = ?", (rider_id,))
    return {"rider_id": rider_id, "status": "rejected"}

@router.post("/status")
def update_rider_status(body: RiderStatusReq):
    ensure_rider_tables()
    ts = now()
    with db() as c:
        rider = c.execute("SELECT id, status FROM rider_applications_v14 WHERE id = ?", (body.rider_id,)).fetchone()
        if not rider:
            raise HTTPException(status_code=404, detail="Rider not found.")
        if rider["status"] != "approved":
            raise HTTPException(status_code=403, detail="Rider account is not yet approved by admin.")
        c.execute(
            "UPDATE rider_applications_v14 SET is_online = ?, last_lat = ?, last_lng = ?, last_ping_at = ? WHERE id = ?",
            (1 if body.is_online else 0, body.lat, body.lng, ts, body.rider_id)
        )
    return {"rider_id": body.rider_id, "is_online": body.is_online, "last_ping_at": ts}

@router.get("/earnings/{rider_id}")
def get_rider_earnings(rider_id: str):
    ensure_rider_tables()
    with db() as c:
        rows = many(c, "SELECT * FROM rider_earnings_v14 WHERE rider_id = ? ORDER BY created_at DESC", (rider_id,))
    total = sum(int(r.get("total_payout", 0)) for r in rows)
    return {
        "rider_id": rider_id,
        "completed_deliveries": len(rows),
        "total_earnings_inr": total,
        "ledger": rows
    }

@router.post("/orders/{order_id}/complete-payout")
def record_delivery_payout(order_id: str, body: OrderActionReq):
    ensure_rider_tables()
    base = 25
    distance = 10
    peak = 15 if datetime.datetime.now().hour in (8, 9, 12, 13, 19, 20, 21) else 0
    total = base + distance + peak
    eid = "ERN-" + uuid.uuid4().hex[:10].upper()
    with db() as c:
        rider = c.execute("SELECT id, status FROM rider_applications_v14 WHERE id = ?", (body.rider_id,)).fetchone()
        if not rider or rider["status"] != "approved":
            raise HTTPException(status_code=403, detail="Approved rider required.")
        c.execute(
            """INSERT INTO rider_earnings_v14
               (id, rider_id, order_id, base_payout, distance_incentive, peak_incentive, total_payout, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'accrued', ?)""",
            (eid, body.rider_id, order_id, base, distance, peak, total, now())
        )
    return {
        "earning_id": eid,
        "order_id": order_id,
        "base_payout": base,
        "distance_incentive": distance,
        "peak_incentive": peak,
        "total_payout": total,
        "status": "accrued"
    }
