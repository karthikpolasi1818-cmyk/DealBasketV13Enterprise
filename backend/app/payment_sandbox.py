"""Isolated Razorpay TEST order flow, not customer checkout or a money movement feature."""
import hashlib,hmac,json,os,secrets
import httpx
from fastapi import APIRouter,Depends,Request
from pydantic import BaseModel,Field
from .db import db,now,one,many
from .main import role,error
from .hardening import rate_limit
router=APIRouter(prefix="/api/payments/sandbox")
def config():
    key=os.getenv("DEALBASKET_RAZORPAY_TEST_KEY","")
    secret=os.getenv("DEALBASKET_RAZORPAY_TEST_SECRET","")
    webhook=os.getenv("DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET","")
    if os.getenv("DEALBASKET_ENV")=="production" or not key.startswith("rzp_test_") or not secret or not webhook:error(503,"Sandbox gateway disabled. Test credentials and webhook secret required; never use live keys.")
    return key,secret,webhook
class SandboxOrder(BaseModel):
    amount_paise:int=Field(strict=True,ge=100,le=100000)
@router.post("/orders")
def create(b:SandboxOrder,u=Depends(role("admin"))):
    key,secret,_=config()
    rate_limit("payment-test",u["id"],5,60)
    receipt="dbtest_"+secrets.token_hex(12)
    try:
        r=httpx.post("https://api.razorpay.com/v1/orders",auth=(key,secret),json={"amount":b.amount_paise,"currency":"INR","receipt":receipt},timeout=10,follow_redirects=False)
        r.raise_for_status();data=r.json()
        pid=data["id"]
        if not isinstance(pid,str) or not pid.startswith("order_") or data["amount"]!=b.amount_paise or data["currency"]!="INR" or data["status"]!="created":raise ValueError()
    except (httpx.HTTPError,KeyError,ValueError,TypeError):error(502,"Test order creation could not be confirmed; check gateway dashboard before retrying.")
    with db(True) as c:
        c.execute("INSERT INTO sandbox_payment_orders VALUES(?,?,?,?,?,?,?,NULL)",(receipt,u["id"],pid,b.amount_paise,"INR","CREATED",now()))
    return {"test_only":True,"key_id":key,"provider_order_id":pid,"amount":b.amount_paise,"currency":"INR"}
@router.get("/orders")
def list_orders(u=Depends(role("admin"))):
    config()
    with db() as c:return many(c,"SELECT * FROM sandbox_payment_orders ORDER BY created DESC LIMIT 50")
@router.post("/webhook")
async def webhook(request:Request):
    _,_,secret=config()
    raw=bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw)>256000:error(413,"Payload too large.")
    signed=request.headers.get("X-Razorpay-Signature","")
    if not hmac.compare_digest(hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest(),signed):error(401,"Invalid webhook signature.")
    event_id=request.headers.get("X-Razorpay-Event-Id","")
    if not event_id or len(event_id)>200:error(422,"Event ID required.")
    try:
        event=json.loads(raw)
        if event["event"]!="payment.captured":return {"ignored":True}
        payment=event["payload"]["payment"]["entity"]
        pid=payment["id"];oid=payment["order_id"];amount=payment["amount"]
        if not isinstance(pid,str) or not pid.startswith("pay_") or payment["status"]!="captured" or payment["currency"]!="INR" or type(amount)!=int:raise ValueError()
    except (KeyError,ValueError,TypeError):error(422,"Malformed captured payment.")
    # Run blocking DB work outside the async event loop.
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(record,event_id,oid,pid,amount)
def record(event_id,oid,pid,amount):
    with db(True) as c:
        if one(c,"SELECT id FROM sandbox_payment_events WHERE id=?",(event_id,)):return {"duplicate":True}
        row=one(c,"SELECT * FROM sandbox_payment_orders WHERE provider_id=?",(oid,))
        if not row or row["amount"]!=amount:error(409,"Unknown test order or amount mismatch.")
        if row["payment_id"] and row["payment_id"]!=pid:error(409,"Conflicting payment ID.")
        if one(c,"SELECT id FROM sandbox_payment_orders WHERE payment_id=? AND provider_id<>?",(pid,oid)):error(409,"Payment ID belongs to another test order.")
        c.execute("UPDATE sandbox_payment_orders SET status='CAPTURED_TEST',payment_id=? WHERE provider_id=?",(pid,oid))
        c.execute("INSERT INTO sandbox_payment_events VALUES(?,?)",(event_id,now()))
    return {"test_only":True,"recorded":True}
