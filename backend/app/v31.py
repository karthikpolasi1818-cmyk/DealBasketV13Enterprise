"""Additive V31 candidate: private shopping sync, branch diagnostics and release checks."""
import json
from contextlib import asynccontextmanager
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator
from .db import db, one, many, now, POSTGRES, LAUNCH_MODE
from .main import role
from .v21 import owned, scope, token
from .hardening import rate_limit, redis_ready
from . import launch, maps_provider, v17, v15_commerce
from .v26 import valid_gtin

router = APIRouter(prefix="/api/v31", tags=["V31 candidate"])
SCHEMA = """CREATE TABLE IF NOT EXISTS v31_shopping_preferences(
  user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, revision INTEGER NOT NULL,
  payload TEXT NOT NULL, updated INTEGER NOT NULL);"""

class SavedAddress(BaseModel):
    label: str = Field(min_length=1, max_length=40)
    address: str = Field(min_length=4, max_length=500)
    lat: float = Field(ge=-90, le=90, allow_inf_nan=False)
    lon: float = Field(ge=-180, le=180, allow_inf_nan=False)

    @field_validator("label", "address")
    @classmethod
    def trim(cls, v, info):
        v = v.strip()
        if len(v) < (4 if info.field_name == "address" else 1):
            raise ValueError("Enter a nonempty label and address")
        return v

class SavedShopping(BaseModel):
    revision: int = Field(ge=0, strict=True)
    addresses: list[SavedAddress] = Field(max_length=10)
    favourites: list[str] = Field(max_length=200)

    @field_validator("favourites")
    @classmethod
    def valid_ids(cls, ids):
        if any(not x.strip() or len(x) > 256 for x in ids) or len(set(ids)) != len(ids):
            raise ValueError("Invalid or duplicate listing IDs")
        return ids

def saved(c, user_id):
    row = one(c, "SELECT revision,payload,updated FROM v31_shopping_preferences WHERE user_id=?", (user_id,))
    return {"revision": row["revision"], **json.loads(row["payload"]), "updated": row["updated"]} if row else {"revision": 0, "addresses": [], "favourites": [], "updated": None}

@router.get("/customer/shopping")
def read_shopping(u=Depends(role("customer"))):
    with db() as c:
        return saved(c, u["id"])

@router.put("/customer/shopping")
def write_shopping(b: SavedShopping, u=Depends(role("customer"))):
    rate_limit("v31-shopping", u["id"], 20, 60)
    if len({a.label.casefold() for a in b.addresses}) != len(b.addresses):
        raise HTTPException(422, "Address labels must be unique.")
    with db(True) as c:
        current = saved(c, u["id"])
        if current["revision"] != b.revision:
            raise HTTPException(409, "Cloud preferences changed. Reload before replacing your snapshot.")
        for lid in b.favourites:
            if not one(c, "SELECT id FROM listings WHERE id=?", (lid,)):
                raise HTTPException(422, "One saved listing no longer exists. Remove it and retry.")
        payload = json.dumps(b.model_dump(exclude={"revision"}), separators=(",", ":"), ensure_ascii=False)
        revision = b.revision + 1
        c.execute("INSERT INTO v31_shopping_preferences VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET revision=excluded.revision,payload=excluded.payload,updated=excluded.updated", (u["id"], revision, payload, now()))
        return saved(c, u["id"])

def inventory_summary(c, sid):
    row = one(c, "SELECT count(*) listings,COALESCE(sum(CASE WHEN visible=1 AND stock=0 THEN 1 ELSE 0 END),0) out_of_stock,COALESCE(sum(CASE WHEN visible=1 AND stock BETWEEN 1 AND 5 THEN 1 ELSE 0 END),0) low_stock,COALESCE(sum(CASE WHEN visible=0 THEN 1 ELSE 0 END),0) hidden FROM listings WHERE store_id=?", (sid,))
    state = one(c, "SELECT enabled,revision,stock_updated FROM launch_stores WHERE store_id=?", (sid,))
    pos = one(c, "SELECT last_sync FROM pos_credentials WHERE store_id=?", (sid,))
    ts = state["stock_updated"] if state else 0
    return {**row, "revision": state["revision"] if state else None, "last_snapshot": ts or None,
            "snapshot_age_seconds": max(0, now()-ts) if ts else None, "snapshot_stale": not ts or ts < now()-launch.STOCK_TTL,
            "enabled": bool(state and state["enabled"]), "pos_registered": bool(pos), "last_pos_sync": pos["last_sync"] if pos else None}

@router.get("/merchant/branches/{sid}/inventory-health")
def merchant_inventory(sid: str, u=Depends(role("vendor"))):
    with db() as c:
        owned(c, sid, u["id"])
        return inventory_summary(c, sid)

@router.get("/store/{sid}/inventory-health")
def store_inventory(sid: str, t=Depends(token)):
    with db() as c:
        scope(c, t, sid)
        return inventory_summary(c, sid)

def barcode_rows(c, sid, value):
    if not valid_gtin(value):
        raise HTTPException(422, "Enter a valid GTIN checksum.")
    return many(c, """SELECT p.name,p.brand,p.pack,l.id listing_id,l.stock,l.visible,l.price,l.mrp
        FROM listings l JOIN products p ON p.id=l.product_id
        JOIN v26_catalogue_links g ON g.product_id=p.id
        WHERE l.store_id=? AND g.gtin=? ORDER BY l.id LIMIT 100""", (sid, value.zfill(14)))

@router.get("/merchant/branches/{sid}/barcode")
def merchant_barcode(sid: str, gtin: str=Query(min_length=8,max_length=14), u=Depends(role("vendor"))):
    with db() as c:
        owned(c, sid, u["id"])
        return barcode_rows(c, sid, gtin)

@router.get("/store/{sid}/barcode")
def store_barcode(sid: str, gtin: str=Query(min_length=8,max_length=14), t=Depends(token)):
    with db() as c:
        scope(c, t, sid)
        return barcode_rows(c, sid, gtin)

@router.get("/release")
def release():
    return {"source_release": "31.0.0-candidate", "ordering_paused": v17.ordering_paused(),
            "live_payments": False, "public_launch_approved": False}

@router.get("/admin/readiness")
def readiness(u=Depends(role("admin"))):
    with db() as c:
        stale = one(c,"SELECT count(*) n FROM launch_stores WHERE enabled=1 AND stock_updated<?",(now()-launch.STOCK_TTL,))["n"]
        support = one(c,"SELECT count(*) n FROM v17_tickets WHERE status='OPEN'")["n"]
        cash = one(c,"SELECT count(*) n FROM merchant_ledger m JOIN orders o ON o.id=m.order_id WHERE o.status='DELIVERED' AND m.cash_verified_at IS NULL")["n"]
        c.execute("SELECT 1")
    sandbox = v15_commerce.configured()
    return {**release(), "postgres": POSTGRES, "redis_ready": redis_ready(), "launch_mode": LAUNCH_MODE,
            "maps_credentials_present": maps_provider.enabled(), "fcm_credentials_present": v17.fcm_enabled(),
            "razorpay_test_credentials_present": bool(sandbox), "provider_delivery_verified": False,
            "stale_enabled_branches": stale, "open_support_tickets": support, "cash_reconciliation_required": cash,
            "note": "Credential presence does not verify provider, payment, billing or store readiness."}

def install(app):
    previous = app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(a):
        async with previous(a):
            with db(True) as c:
                c.executescript(SCHEMA)
            yield
    app.router.lifespan_context = lifespan
    app.include_router(router)
