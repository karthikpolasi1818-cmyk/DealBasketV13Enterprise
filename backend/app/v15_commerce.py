"""Additive, private-pilot commerce tools. Real-money payments intentionally disabled."""
import hashlib,hmac,json,os,secrets
from urllib.parse import urlparse
from contextlib import asynccontextmanager
import httpx
from fastapi import APIRouter,Depends,HTTPException,Request
from fastapi.responses import JSONResponse,RedirectResponse
from pydantic import BaseModel,Field
from starlette.concurrency import run_in_threadpool
from .main import role,current,accessible,rate_limit,error,redact
from .db import db,one,many,now,uid,audit,history,REAL_MODE,LAUNCH_MODE,POSTGRES
from . import launch

router=APIRouter(prefix="/api/v15",tags=["V15 private commerce"])
SCHEMA="""
CREATE TABLE IF NOT EXISTS v15_rider_offers(order_id TEXT NOT NULL REFERENCES orders(id),rider_id TEXT NOT NULL REFERENCES users(id),state TEXT NOT NULL,created INTEGER NOT NULL,updated INTEGER NOT NULL,PRIMARY KEY(order_id,rider_id));
CREATE TABLE IF NOT EXISTS v15_rider_earnings(order_id TEXT PRIMARY KEY REFERENCES orders(id),rider_id TEXT NOT NULL REFERENCES users(id),amount INTEGER NOT NULL CHECK(amount>=0),reference TEXT UNIQUE NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v15_test_qr(id TEXT PRIMARY KEY,provider_id TEXT UNIQUE,amount INTEGER NOT NULL,state TEXT NOT NULL,image_url TEXT,expires INTEGER NOT NULL,payment_id TEXT UNIQUE,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v15_test_events(id TEXT PRIMARY KEY,received INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v15_test_refunds(id TEXT PRIMARY KEY,qr_id TEXT NOT NULL REFERENCES v15_test_qr(id),provider_id TEXT UNIQUE,amount INTEGER NOT NULL,state TEXT NOT NULL,created INTEGER NOT NULL);
"""
PRE=("PLACED","CONFIRMED","PICKING","PACKED","READY")
def ensure(c): c.executescript(SCHEMA)
# Schema creation takes place as separate transaction; SQLite executescript commits.
def initialize():
    with db(True) as c:ensure(c)

def app_guard_path(path,method):
    # V14 transcript contains unverified unsigned callbacks and unauthenticated actor routes.
    # Preserve files and rows; quarantine legacy store/rider APIs, not V13 authenticated APIs.
    return path.startswith(("/api/store/","/api/rider/")) or path in ("/api/store","/api/rider")
async def legacy_guard(request,call_next):
    if app_guard_path(request.url.path,request.method):
        return JSONResponse({"detail":"Legacy V14 API quarantined pending source/security review. Use the authenticated V13/V15 portals."},status_code=423)
    # Old bookmarks open the authenticated replacement pages; original files remain on disk.
    if request.method in ("GET","HEAD"):
        if request.url.path in ("/store.html","/onboard.html"):
            return RedirectResponse("/",status_code=307,headers={"Cache-Control":"no-store"})
        if request.url.path in ("/merchant.html","/rider.html","/admin.html","/pay.html","/track.html"):
            return RedirectResponse("/v15.html",status_code=307,headers={"Cache-Control":"no-store"})
    return await call_next(request)

@router.get("/status")
def feature_status():
    return {"version":"15-pilot","revision":"15.1-reviewed-v14","live_payments":False,"test_qr_configured":configured(),"legacy_v14_api":"quarantined","checkout":"COD via core","settlement":"manual accounting","scope":"private pilot only"}

# Legacy V14 had independent order, inventory and payment tables. Counts are
# read-only and access-controlled. Never interpret legacy claimed payments as verified.
LEGACY_TABLES=("dark_stores_v14","store_products_v14","store_orders_v14","merchant_kyc_v14",
    "seller_onboarding_v14","rider_applications_v14","rider_earnings_v14","payment_ledger_v14",
    "payout_accounts_v14","route_transfers_v14","support_tickets_v14","purchase_orders_v14")
@router.get("/admin/legacy-review")
def legacy_review(u=Depends(role("admin"))):
    rate_limit("v15-legacy-review",u["id"],10,60)
    with db() as c:
        if POSTGRES:
            tables={r["table_name"] for r in many(c,"SELECT table_name FROM information_schema.tables WHERE table_schema=current_schema()")}
        else:
            tables={r["name"] for r in many(c,"SELECT name FROM sqlite_master WHERE type='table'")}
        counts={t:one(c,"SELECT count(*) n FROM "+t)["n"] if t in tables else None for t in LEGACY_TABLES}
        statuses=many(c,"SELECT status,count(*) n FROM store_orders_v14 GROUP BY status ORDER BY status") if "store_orders_v14" in tables else []
    return {"legacy_tables":counts,"order_status_counts_unverified":statuses,"migrated":False,
        "note":"Legacy records preserved, excluded from live ordering. Verify ownership, stock, real payments and open orders before manual migration or fulfillment."}

def config():
    k=os.getenv("DEALBASKET_RAZORPAY_TEST_KEY","");s=os.getenv("DEALBASKET_RAZORPAY_TEST_SECRET","");w=os.getenv("DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET","")
    if os.getenv("DEALBASKET_ENV")=="production" or not k.startswith("rzp_test_") or len(s)<8 or len(w)<16 or w.lower() in ("change_me","replace_with_secret","your_webhook_secret"):error(503,"Test Razorpay keys and strong webhook secret required. Live payments disabled.")
    return k,s,w
def configured():
    try:config();return True
    except HTTPException:return False
def gateway(method,path,body=None):
    k,s,_=config()
    try:
        r=httpx.request(method,"https://api.razorpay.com/v1/"+path,auth=(k,s),json=body,timeout=15,follow_redirects=False)
        r.raise_for_status();v=r.json()
        if not isinstance(v,dict):raise ValueError()
        return v
    except (httpx.HTTPError,ValueError):error(502,"Gateway result uncertain. Reconcile in test dashboard before retrying.")
def provider_id(value,prefix):
    if not isinstance(value,str) or not value.startswith(prefix) or len(value)>100 or not value.replace("_","").isalnum():error(502,"Invalid provider identifier.")
    return value
def signed(raw,signature,secret):
    return bool(secret and signature and hmac.compare_digest(hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest(),signature))
def valid_payment(p,amount):
    return type(p.get("amount")) is int and p.get("amount")==amount and p.get("currency")=="INR" and p.get("status")=="captured" and p.get("method")=="upi"
def safe_image(value):
    if not isinstance(value,str):error(502,"Invalid QR image.")
    p=urlparse(value)
    # Razorpay may use its short URL image delivery host.
    if p.scheme!="https" or p.hostname not in ("rzp.io","razorpay.com","cdn.razorpay.com","api.razorpay.com") or p.username or p.password or p.port not in (None,443):error(502,"Unexpected gateway image host; review in test dashboard.")
    return value
class QRBody(BaseModel):
    amount_paise:int=Field(strict=True,ge=100,le=100000)
@router.post("/test/qr")
def create_qr(b:QRBody,u=Depends(role("admin"))):
    config();rate_limit("v15-qr",u["id"],5,60)
    initialize();ref=uid("qrtest_");expires=now()+600
    # Persist attempt before external call; never retry ambiguous POST automatically.
    with db(True) as c:c.execute("INSERT INTO v15_test_qr VALUES(?,NULL,?,'CREATING',NULL,?,NULL,?)",(ref,b.amount_paise,expires,now()))
    v=gateway("POST","payments/qr_codes",{"type":"upi_qr","name":"DealBasket TEST","usage":"single_use","fixed_amount":True,"payment_amount":b.amount_paise,"close_by":expires,"description":"Sandbox only "+ref,"notes":{"db_test_ref":ref}})
    pid=provider_id(v.get("id"),"qr_")
    if v.get("payment_amount")!=b.amount_paise or v.get("fixed_amount") is not True or v.get("usage")!="single_use":error(502,"Gateway QR mismatch; reconcile attempt.")
    image=safe_image(v.get("image_url"))
    with db(True) as c:c.execute("UPDATE v15_test_qr SET provider_id=?,state='OPEN',image_url=? WHERE id=?",(pid,image,ref))
    return {"id":ref,"state":"OPEN","image_url":image,"amount":b.amount_paise,"test_only":True,"expires":expires}
@router.get("/test/qr")
def list_qr(u=Depends(role("admin"))):
    initialize()
    with db() as c:return many(c,"SELECT * FROM v15_test_qr ORDER BY created DESC LIMIT 50")
def reconcile(ref,event_id=None,expected_payment=None):
    initialize()
    with db() as c:q=one(c,"SELECT * FROM v15_test_qr WHERE id=?",(ref,))
    if not q or not q["provider_id"]:error(404,"Test QR not available.")
    qr=provider_id(q["provider_id"],"qr_")
    rows=gateway("GET","payments/qr_codes/"+qr+"/payments").get("items")
    if not isinstance(rows,list):error(502,"Malformed gateway response.")
    matches=[p for p in rows if isinstance(p,dict) and valid_payment(p,q["amount"])]
    if expected_payment:matches=[p for p in matches if p.get("id")==expected_payment]
    if not matches:return {"test_only":True,"state":q["state"],"captured":False}
    if len(matches)!=1:error(409,"Multiple captured payments; review dashboard.")
    pid=provider_id(matches[0].get("id"),"pay_")
    with db(True) as c:
        current_q=one(c,"SELECT * FROM v15_test_qr WHERE id=?",(ref,))
        if event_id and one(c,"SELECT id FROM v15_test_events WHERE id=?",(event_id,)):return {"duplicate":True,"test_only":True}
        if current_q["payment_id"] and current_q["payment_id"]!=pid:error(409,"Conflicting payment.")
        if one(c,"SELECT id FROM v15_test_qr WHERE payment_id=? AND id<>?",(pid,ref)):error(409,"Payment already recorded.")
        if current_q["state"] not in ("REFUNDED_TEST","PART_REFUNDED_TEST"):c.execute("UPDATE v15_test_qr SET state='CAPTURED_TEST',payment_id=? WHERE id=?",(pid,ref))
        if event_id:c.execute("INSERT INTO v15_test_events VALUES(?,?)",(event_id,now()))
    return {"test_only":True,"captured":True,"payment_id":pid}
@router.post("/test/qr/{ref}/reconcile")
def reconcile_admin(ref:str,u=Depends(role("admin"))):
    rate_limit("v15-reconcile",u["id"],20,60);return reconcile(ref)
@router.post("/test/webhook")
async def webhook(req:Request):
    _,_,secret=config();raw=bytearray()
    async for chunk in req.stream():
        raw.extend(chunk)
        if len(raw)>256000:error(413,"Payload too large.")
    if not signed(raw,req.headers.get("X-Razorpay-Signature",""),secret):error(401,"Invalid signature.")
    eid=req.headers.get("X-Razorpay-Event-Id","")
    if not eid or len(eid)>200:error(422,"Event ID required.")
    try:
        v=json.loads(raw)
        if v["event"]!="qr_code.credited":return {"ignored":True}
        qr=provider_id(v["payload"]["qr_code"]["entity"]["id"],"qr_")
        pay=provider_id(v["payload"]["payment"]["entity"]["id"],"pay_")
    except (ValueError,KeyError,TypeError):error(422,"Invalid QR event.")
    def work():
        initialize()
        with db() as c:q=one(c,"SELECT id FROM v15_test_qr WHERE provider_id=?",(qr,))
        if not q:error(404,"Unknown sandbox QR.")
        result=reconcile(q["id"],eid,pay)
        if not result.get("captured") and not result.get("duplicate"):error(409,"Captured payment not yet verified.")
        return result
    return await run_in_threadpool(work)
class RefundBody(BaseModel):amount_paise:int=Field(strict=True,ge=1,le=100000)
@router.post("/test/qr/{ref}/refund")
def refund(ref:str,b:RefundBody,u=Depends(role("admin"))):
    config();rate_limit("v15-refund",u["id"],5,60);initialize();rid=uid("rtest_")
    with db(True) as c:
        q=one(c,"SELECT * FROM v15_test_qr WHERE id=?",(ref,))
        if not q or not q["payment_id"]:error(409,"No verified test capture.")
        used=one(c,"SELECT coalesce(sum(amount),0) n FROM v15_test_refunds WHERE qr_id=? AND state<>'FAILED_TEST'",(ref,))["n"]
        if used+b.amount_paise>q["amount"]:error(409,"Refund exceeds unrefunded amount.")
        c.execute("INSERT INTO v15_test_refunds VALUES(?,?,NULL,?,'REQUESTING',?)",(rid,ref,b.amount_paise,now()))
    v=gateway("POST","payments/"+provider_id(q["payment_id"],"pay_")+"/refund",{"amount":b.amount_paise,"notes":{"db_test_refund":rid}})
    return record_refund(rid,v)
def record_refund(rid,v):
    pid=provider_id(v.get("id"),"rfnd_")
    with db(True) as c:
        r=one(c,"SELECT r.*,q.payment_id,q.amount captured FROM v15_test_refunds r JOIN v15_test_qr q ON q.id=r.qr_id WHERE r.id=?",(rid,))
        if not r or v.get("payment_id")!=r["payment_id"] or v.get("amount")!=r["amount"] or (r["provider_id"] and r["provider_id"]!=pid):error(409,"Refund mismatch.")
        state={"processed":"PROCESSED_TEST","failed":"FAILED_TEST","pending":"PENDING_TEST"}.get(v.get("status"))
        if not state:error(502,"Unknown refund status.")
        if r["state"] in ("PROCESSED_TEST","FAILED_TEST") and r["state"]!=state:error(409,"Refund state conflict.")
        c.execute("UPDATE v15_test_refunds SET provider_id=?,state=? WHERE id=?",(pid,state,rid))
        total=one(c,"SELECT coalesce(sum(amount),0) n FROM v15_test_refunds WHERE qr_id=? AND state='PROCESSED_TEST'",(r["qr_id"],))["n"]
        if total:c.execute("UPDATE v15_test_qr SET state=? WHERE id=?",("REFUNDED_TEST" if total==r["captured"] else "PART_REFUNDED_TEST",r["qr_id"]))
    return {"id":rid,"provider_id":pid,"state":state,"test_only":True}
@router.get("/test/refunds")
def list_refunds(u=Depends(role("admin"))):
    initialize()
    with db() as c:return many(c,"SELECT * FROM v15_test_refunds ORDER BY created DESC LIMIT 100")
@router.post("/test/refunds/{rid}/reconcile")
def refund_reconcile(rid:str,u=Depends(role("admin"))):
    rate_limit("v15-refund-query",u["id"],20,60);initialize()
    with db() as c:r=one(c,"SELECT * FROM v15_test_refunds WHERE id=?",(rid,))
    if not r or not r["provider_id"]:error(409,"No provider refund ID. Manually reconcile ambiguous request; do not retry.")
    return record_refund(rid,gateway("GET","refunds/"+provider_id(r["provider_id"],"rfnd_")))

class Response(BaseModel):accept:bool
@router.get("/rider/offers")
def offers(u=Depends(role("delivery"))):
    initialize()
    with db() as c:return many(c,"SELECT o.id,o.status,o.total,o.delivery_fee,s.name store_name,coalesce(v.state,'PENDING') response FROM orders o JOIN stores s ON s.id=o.store_id LEFT JOIN v15_rider_offers v ON v.order_id=o.id AND v.rider_id=o.rider_id WHERE o.rider_id=? AND o.status NOT IN ('DELIVERED','CANCELLED') ORDER BY o.created DESC",(u["id"],))
def reassign(c,o,excluded):
    st=one(c,"SELECT * FROM stores WHERE id=?",(o["store_id"],))
    z=launch.zone(c)
    if not st or not launch.in_zone(z,o["lat"],o["lon"]):return None
    skip={r["rider_id"] for r in many(c,"SELECT rider_id FROM v15_rider_offers WHERE order_id=? AND state='REJECTED'",(o["id"],))}|set(excluded)
    choices=launch.rider_candidates(c,st,z,skip)
    rider=choices[0]["user_id"] if choices else None
    c.execute("UPDATE orders SET rider_id=? WHERE id=?",(rider,o["id"]))
    # Remove last rider's precise location when assignment changes.
    c.execute("DELETE FROM tracking WHERE order_id=?",(o["id"],))
    c.execute("DELETE FROM tracking_sources WHERE order_id=?",(o["id"],))
    if rider:
        c.execute("INSERT INTO v15_rider_offers VALUES(?,?,'PENDING',?,?) ON CONFLICT(order_id,rider_id) DO UPDATE SET state='PENDING',updated=excluded.updated",(o["id"],rider,now(),now()))
    return rider
@router.post("/rider/offers/{oid}")
def respond(oid:str,b:Response,u=Depends(role("delivery"))):
    if not LAUNCH_MODE:error(409,"Real pilot only.")
    initialize()
    with db(True) as c:
        o=accessible(c,u,oid)
        if o["status"] not in PRE:error(409,"Cannot change assignment after pickup.")
        prev=one(c,"SELECT state FROM v15_rider_offers WHERE order_id=? AND rider_id=?",(oid,u["id"]))
        if prev and prev["state"]=="ACCEPTED" and not b.accept:error(409,"Accepted order requires dispatcher assistance.")
        state="ACCEPTED" if b.accept else "REJECTED"
        c.execute("INSERT INTO v15_rider_offers VALUES(?,?,?,?,?) ON CONFLICT(order_id,rider_id) DO UPDATE SET state=excluded.state,updated=excluded.updated",(oid,u["id"],state,now(),now()))
        replacement=None
        if not b.accept:
            c.execute("UPDATE orders SET rider_id=NULL WHERE id=?",(oid,))
            replacement=reassign(c,o,{u["id"]})
        audit(c,u["id"],"v15_rider_"+state.lower(),oid)
    return {"accepted":b.accept,"reassigned":bool(replacement),"eta_needs_review":not b.accept}
@router.post("/dispatch/{oid}")
def dispatch(oid:str,u=Depends(role("admin"))):
    if not LAUNCH_MODE:error(409,"Real pilot only.")
    initialize()
    with db(True) as c:
        o=one(c,"SELECT * FROM orders WHERE id=?",(oid,))
        if not o or o["status"] not in PRE or o["rider_id"]:error(409,"Only unassigned orders before pickup.")
        rider=reassign(c,o,set());audit(c,u["id"],"v15_dispatch",oid)
    return {"assigned":bool(rider),"eta_needs_review":True}
def require_acceptance(c,oid,rider_id):
    r=one(c,"SELECT state FROM v15_rider_offers WHERE order_id=? AND rider_id=?",(oid,rider_id))
    if not r or r["state"]!="ACCEPTED":error(409,"Accept this delivery in V15 before confirming pickup.")
class Earning(BaseModel):
    amount_paise:int=Field(strict=True,ge=0,le=1000000)
    external_reference:str=Field(min_length=3,max_length=150)
    confirmed_external_payment:bool
@router.post("/admin/rider-earnings/{oid}")
def earning(oid:str,b:Earning,u=Depends(role("admin"))):
    if not b.confirmed_external_payment:error(422,"Confirm actual external payment.")
    initialize()
    with db(True) as c:
        o=one(c,"SELECT o.*,ml.cash_verified_at FROM orders o JOIN merchant_ledger ml ON ml.order_id=o.id WHERE o.id=?",(oid,))
        if not o or o["status"]!="DELIVERED" or not o["rider_id"] or not o["cash_verified_at"]:error(409,"Delivered and reconciled order required.")
        if one(c,"SELECT order_id FROM return_requests WHERE order_id=? AND status<>'REJECTED'",(oid,)):error(409,"Resolve the return before rider payout recording.")
        if one(c,"SELECT order_id FROM v15_rider_earnings WHERE order_id=? OR reference=?",(oid,b.external_reference.strip())):error(409,"Payout already recorded.")
        c.execute("INSERT INTO v15_rider_earnings VALUES(?,?,?,?,?)",(oid,o["rider_id"],b.amount_paise,b.external_reference.strip(),now()));audit(c,u["id"],"rider_external_payout_record",oid)
    return {"recorded":True,"transferred_by_app":False}
@router.get("/rider-earnings")
def earnings(u=Depends(role("admin","delivery"))):
    initialize()
    with db() as c:return many(c,"SELECT * FROM v15_rider_earnings"+(" WHERE rider_id=?" if u["role"]=="delivery" else "")+" ORDER BY created DESC LIMIT 200",(u["id"],) if u["role"]=="delivery" else ())
@router.get("/notifications")
def notifications(u=Depends(current)):
    # Pull-based inbox from immutable scoped order history; no external SMS/push claims.
    with db() as c:
        if u["role"]=="customer":where="o.user_id=?"
        elif u["role"]=="vendor":where="s.vendor_id=?"
        elif u["role"]=="delivery":where="o.rider_id=?"
        else:where="1=1"
        args=() if u["role"]=="admin" else (u["id"],)
        return many(c,"SELECT h.id,h.order_id,h.status,h.created FROM order_history h JOIN orders o ON o.id=h.order_id JOIN stores s ON s.id=o.store_id WHERE "+where+" ORDER BY h.id DESC LIMIT 50",args)

def install(app):
    original=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(app):
        from .hardening import public_candidate_guard
        public_candidate_guard()
        async with original(app):
            initialize()
            yield
    app.router.lifespan_context=lifespan
    app.include_router(router)
    app.middleware("http")(legacy_guard)
