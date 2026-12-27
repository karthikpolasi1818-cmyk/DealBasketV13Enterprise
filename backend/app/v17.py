"""Additive V17 private-pilot API. No real-money movement or launch authorization."""
import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from .db import db, one, many, now, uid, audit, LAUNCH_MODE, POSTGRES
from .main import current, role, accessible
from .hardening import rate_limit
from . import maps_provider, v15_commerce, launch

router = APIRouter(prefix="/api/v17", tags=["V17 pilot"])
log = logging.getLogger("dealbasket.v17")
SCHEMA = """
CREATE TABLE IF NOT EXISTS v17_tickets(id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id), order_id TEXT REFERENCES orders(id), subject TEXT NOT NULL, status TEXT NOT NULL, created INTEGER NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v17_messages(id TEXT PRIMARY KEY, ticket_id TEXT NOT NULL REFERENCES v17_tickets(id), author_id TEXT NOT NULL REFERENCES users(id), body TEXT NOT NULL, created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS v17_ticket_owner ON v17_tickets(owner_id,updated);
CREATE TABLE IF NOT EXISTS v17_devices(token TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), cursor_id INTEGER NOT NULL, expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS v17_devices_owner ON v17_devices(user_id);
"""
def ordering_paused():
    return os.getenv("DEALBASKET_ENV") == "production" or os.getenv("DEALBASKET_V17_PAUSE_ORDERS", "0") == "1"

def initialize():
    with db(True) as c:
        c.executescript(SCHEMA)

def fcm_enabled():
    return os.getenv("DEALBASKET_FCM_ENABLED") == "1" and os.path.isfile(os.getenv("GOOGLE_APPLICATION_CREDENTIALS", ""))

@router.get("/status")
def status(u=Depends(current)):
    return {"version":"17-private-pilot","postgres":POSTGRES,"launch_mode":LAUNCH_MODE,
            "maps_key_present":maps_provider.enabled(),"razorpay_test_configured":v15_commerce.configured(),
            "live_payments":False,"fcm_configured":fcm_enabled(),
            "settlements":"external reconciliation only","gps":"foreground reporting",
            "release_approved":False,"ordering_paused":ordering_paused()}

class Ticket(BaseModel):
    subject: str = Field(min_length=3,max_length=100)
    body: str = Field(min_length=5,max_length=2000)
    order_id: str | None = Field(default=None,max_length=100)

class Message(BaseModel):
    body: str = Field(min_length=2,max_length=2000)

class State(BaseModel):
    closed: bool

def ticket_for(c,u,tid):
    t=one(c,"SELECT * FROM v17_tickets WHERE id=?",(tid,))
    if not t or (u["role"]!="admin" and t["owner_id"]!=u["id"]):
        raise HTTPException(404,"Ticket not found.")
    return t

@router.post("/support",status_code=201)
def create_ticket(b:Ticket,u=Depends(current)):
    rate_limit("v17-ticket",u["id"],5,3600)
    if len(b.subject.strip())<3 or len(b.body.strip())<5:raise HTTPException(422,"Enter a subject and description.")
    with db(True) as c:
        if b.order_id:accessible(c,u,b.order_id)
        tid=uid("support_"); ts=now()
        c.execute("INSERT INTO v17_tickets VALUES(?,?,?,?,'OPEN',?,?)",(tid,u["id"],b.order_id,b.subject.strip(),ts,ts))
        c.execute("INSERT INTO v17_messages VALUES(?,?,?,?,?)",(uid("msg_"),tid,u["id"],b.body.strip(),ts))
        audit(c,u["id"],"v17_support_created",tid)
    return {"id":tid,"status":"OPEN"}

@router.get("/support")
def list_tickets(u=Depends(current)):
    with db() as c:
        return many(c,"SELECT id,order_id,subject,status,created,updated FROM v17_tickets"+(" WHERE owner_id=?" if u["role"]!="admin" else "")+" ORDER BY updated DESC,id LIMIT 100",() if u["role"]=="admin" else (u["id"],))

@router.get("/support/{tid}")
def get_ticket(tid:str,u=Depends(current)):
    with db() as c:
        t=ticket_for(c,u,tid)
        return {**t,"messages":many(c,"SELECT m.id,m.body,m.created,u.role FROM v17_messages m JOIN users u ON u.id=m.author_id WHERE ticket_id=? ORDER BY m.created,m.id LIMIT 200",(tid,))}

@router.post("/support/{tid}/messages")
def reply(tid:str,b:Message,u=Depends(current)):
    rate_limit("v17-reply",u["id"],30,60)
    if len(b.body.strip())<2:raise HTTPException(422,"Enter a message.")
    with db(True) as c:
        t=ticket_for(c,u,tid)
        if t["status"]=="CLOSED":raise HTTPException(409,"Ticket is closed.")
        if one(c,"SELECT count(*) n FROM v17_messages WHERE ticket_id=?",(tid,))["n"]>=200:raise HTTPException(409,"Conversation limit reached. Open a new ticket.")
        c.execute("INSERT INTO v17_messages VALUES(?,?,?,?,?)",(uid("msg_"),tid,u["id"],b.body.strip(),now()))
        c.execute("UPDATE v17_tickets SET updated=? WHERE id=?",(now(),tid))
    return {"ok":True}

@router.put("/support/{tid}/state")
def close(tid:str,b:State,u=Depends(role("admin"))):
    with db(True) as c:
        ticket_for(c,u,tid)
        c.execute("UPDATE v17_tickets SET status=?,updated=? WHERE id=?",("CLOSED" if b.closed else "OPEN",now(),tid))
        audit(c,u["id"],"v17_support_state",tid)
    return {"ok":True}

@router.get("/admin/operations")
def operations(u=Depends(role("admin"))):
    with db() as c:
        return {"open_support":one(c,"SELECT count(*) n FROM v17_tickets WHERE status='OPEN'")["n"],
                "pending_applications":one(c,"SELECT count(*) n FROM partner_applications WHERE status='PENDING'")["n"],
                "stale_online_riders":one(c,"SELECT count(*) n FROM rider_state r LEFT JOIN launch_rider_gps g ON r.user_id=g.user_id WHERE r.available=1 AND (g.updated IS NULL OR g.updated<?)",(now()-launch.GPS_TTL,))["n"],
                "cash_reconciliation_required":one(c,"SELECT count(*) n FROM merchant_ledger m JOIN orders o ON o.id=m.order_id WHERE o.status='DELIVERED' AND m.cash_verified_at IS NULL")["n"],
                "merchant_payout_review":one(c,"SELECT count(*) n FROM merchant_ledger m JOIN orders o ON o.id=m.order_id WHERE o.status='DELIVERED' AND m.cash_verified_at IS NOT NULL AND m.payout_at IS NULL")["n"],
                "rider_payout_review":one(c,"SELECT count(*) n FROM merchant_ledger m JOIN orders o ON o.id=m.order_id LEFT JOIN v15_rider_earnings e ON e.order_id=o.id WHERE o.status='DELIVERED' AND o.rider_id IS NOT NULL AND m.cash_verified_at IS NOT NULL AND e.order_id IS NULL")["n"]}

class Heartbeat(BaseModel):
    lat:float=Field(ge=-90,le=90,allow_inf_nan=False)
    lon:float=Field(ge=-180,le=180,allow_inf_nan=False)

@router.post("/gps/heartbeat")
def heartbeat(b:Heartbeat,u=Depends(role("delivery"))):
    rate_limit("v17-gps",u["id"],12,60)
    with db(True) as c:
        state=one(c,"SELECT available FROM rider_state WHERE user_id=?",(u["id"],))
        orders=many(c,"SELECT id FROM orders WHERE rider_id=? AND status IN ('PICKED_UP','OUT_FOR_DELIVERY','ARRIVING')",(u["id"],))
        if not (state and state["available"]) and not orders:
            return {"updated_orders":0,"available":False}
        if state:c.execute("UPDATE rider_state SET lat=?,lon=? WHERE user_id=?",(b.lat,b.lon,u["id"]))
        if LAUNCH_MODE:c.execute("INSERT INTO launch_rider_gps VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET updated=excluded.updated",(u["id"],now()))
        for o in orders:
            c.execute("INSERT INTO tracking VALUES(?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET lat=excluded.lat,lon=excluded.lon,updated=excluded.updated",(o["id"],b.lat,b.lon,now()))
            c.execute("INSERT INTO tracking_sources VALUES(?,'GPS_REPORTED') ON CONFLICT(order_id) DO UPDATE SET source=excluded.source",(o["id"],))
        from .v26 import dispatch_waiting
        if state and state["available"]:
            dispatch_waiting(c)
        return {"updated_orders":len(orders),"available":bool(state and state["available"])}

class Device(BaseModel):
    token:str=Field(min_length=20,max_length=4096,pattern=r"^[A-Za-z0-9:_-]+$")

@router.put("/devices")
def register_device(b:Device,u=Depends(current)):
    if not fcm_enabled():raise HTTPException(503,"Push service not configured.")
    rate_limit("v17-device",u["id"],10,60)
    with db(True) as c:
        existing=one(c,"SELECT user_id,expires FROM v17_devices WHERE token=?",(b.token,))
        if existing and existing["expires"]>now() and existing["user_id"]!=u["id"]:raise HTTPException(409,"Device already registered to another account. Disable notifications on that account first.")
        c.execute("DELETE FROM v17_devices WHERE expires<=?",(now(),))
        if existing and existing["expires"]<=now():existing=None
        if not existing and one(c,"SELECT count(*) n FROM v17_devices WHERE user_id=?",(u["id"],))["n"]>=5:raise HTTPException(409,"Device limit reached.")
        cursor=one(c,"SELECT coalesce(max(id),0) n FROM order_history")["n"]
        c.execute("INSERT INTO v17_devices VALUES(?,?,?,?) ON CONFLICT(token) DO UPDATE SET expires=excluded.expires",(b.token,u["id"],cursor,now()+30*86400))
    return {"ok":True}

@router.post("/devices/remove")
def remove_device(b:Device,u=Depends(current)):
    with db(True) as c:c.execute("DELETE FROM v17_devices WHERE token=? AND user_id=?",(b.token,u["id"]))
    return {"ok":True}

def send_push(token):
    # Fixed generic text only: no order IDs, address, money, or OTP on lock screen.
    import google.auth
    from google.auth.transport.requests import AuthorizedSession
    creds,project=google.auth.default(scopes=["https://www.googleapis.com/auth/firebase.messaging"])
    if not project:raise RuntimeError("Firebase project not resolved.")
    with AuthorizedSession(creds) as session:
        r=session.post(f"https://fcm.googleapis.com/v1/projects/{project}/messages:send",json={"message":{"token":token,"notification":{"title":"DealBasket","body":"You have new activity. Open DealBasket to review."}}},timeout=10)
        if r.status_code==404:return False
        r.raise_for_status()
        return True

def push_once():
    # Single pilot worker. Cursor advances only after successful delivery (at-least-once).
    # A crash may duplicate generic notifications; no business state depends on push.
    with db() as c:
        devices=many(c,"SELECT d.*,u.role FROM v17_devices d JOIN users u ON u.id=d.user_id WHERE d.expires>? AND u.active=1 AND d.cursor_id<(SELECT coalesce(max(id),0) FROM order_history) ORDER BY d.cursor_id,d.token LIMIT 100",(now(),))
        latest=one(c,"SELECT coalesce(max(id),0) n FROM order_history")["n"]
    scopes={"customer":"o.user_id=?","vendor":"s.vendor_id=?","delivery":"o.rider_id=?"}
    for d in devices:
        if latest<=d["cursor_id"]:continue
        where=scopes.get(d["role"])
        with db() as c:
            args=(d["cursor_id"],latest,d["user_id"]) if where else (d["cursor_id"],latest)
            hit=one(c,"SELECT h.id FROM order_history h JOIN orders o ON o.id=h.order_id JOIN stores s ON s.id=o.store_id WHERE h.id>? AND h.id<=?"+(" AND "+where if where else "")+" LIMIT 1",args)
        try:
            keep=send_push(d["token"]) if hit else True
            with db(True) as c:
                if keep:c.execute("UPDATE v17_devices SET cursor_id=? WHERE token=? AND user_id=? AND cursor_id=?",(latest,d["token"],d["user_id"],d["cursor_id"]))
                else:c.execute("DELETE FROM v17_devices WHERE token=? AND user_id=?",(d["token"],d["user_id"]))
        except Exception:
            log.warning("FCM delivery failed; cursor retained for retry")
            continue

async def push_loop():
    while True:
        try:await asyncio.to_thread(push_once)
        except Exception:log.warning("FCM polling failed")
        await asyncio.sleep(30)

async def pause_guard(request,call_next):
    if ordering_paused() and request.method=="POST" and request.url.path.rstrip("/") in ("/api/checkout","/api/launch/quote"):
        return JSONResponse({"detail":"New ordering paused for V17 readiness checks."},status_code=423)
    return await call_next(request)

def install(app):
    from .hardening import public_candidate_guard
    public_candidate_guard()
    app.middleware("http")(pause_guard)
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(app):
        async with original(app):
            initialize()
            task=asyncio.create_task(push_loop()) if fcm_enabled() else None
            try:yield
            finally:
                if task:
                    task.cancel()
                    try:await task
                    except asyncio.CancelledError:pass
    app.router.lifespan_context=lifespan
    app.include_router(router)
