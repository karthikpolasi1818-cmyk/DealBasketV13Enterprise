"""Customer-owned, non-fulfilling Razorpay test QR checkout attempts."""
import json
from contextlib import asynccontextmanager
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from .db import db, one, now, uid
from .main import role, error, rate_limit
from . import v15_commerce as gateway

router = APIRouter(prefix="/api/v22", tags=["V22 sandbox checkout"])
SCHEMA = """
CREATE TABLE IF NOT EXISTS v22_checkout_tests(
 id TEXT PRIMARY KEY, quote_id TEXT UNIQUE NOT NULL, user_id TEXT NOT NULL REFERENCES users(id),
 amount INTEGER NOT NULL CHECK(amount>0), provider_id TEXT UNIQUE, image_url TEXT,
 state TEXT NOT NULL, expires INTEGER NOT NULL, payment_id TEXT UNIQUE);
"""
class Quote(BaseModel):
    quote_id: str = Field(min_length=3,max_length=100)

@router.get("/release")
def release():
    return {"version":"22.0.0","apps":["customer","merchant","store","delivery","admin"],
            "test_qr_configured":gateway.configured(),"live_payments":False,"public_launch_approved":False}

@router.post("/checkout/test-qr")
def create(body:Quote,u=Depends(role("customer"))):
    gateway.config()
    rate_limit("v22-test-qr",u["id"],5,60)
    with db(True) as c:
        q=one(c,"SELECT * FROM launch_quotes WHERE id=? AND user_id=?",(body.quote_id,u["id"]))
        if not q or q["expires"]<=now():error(409,"Fresh checkout quote required.")
        old=one(c,"SELECT id,amount,state,image_url,expires FROM v22_checkout_tests WHERE quote_id=?",(body.quote_id,))
        if old:
            if old["state"]=="CREATING":error(409,"Gateway attempt uncertain; review in test dashboard.")
            return {**old,"test_only":True,"fulfillment":False}
        plans=json.loads(q["payload"])["plans"]
        amount=sum(p["total"] for p in plans)
        if type(amount) is not int or not 100<=amount<=100000:error(422,"Sandbox amount must be between ₹1 and ₹1000.")
        ident=uid("qr22_"); expires=now()+600
        c.execute("INSERT INTO v22_checkout_tests(id,quote_id,user_id,amount,state,expires) VALUES(?,?,?,?,'CREATING',?)",(ident,body.quote_id,u["id"],amount,expires))
    v=gateway.gateway("POST","payments/qr_codes",{"type":"upi_qr","name":"DealBasket TEST","usage":"single_use","fixed_amount":True,"payment_amount":amount,"close_by":expires,"description":"Test only "+ident,"notes":{"db_test_ref":ident}})
    pid=gateway.provider_id(v.get("id"),"qr_")
    if v.get("payment_amount")!=amount or v.get("fixed_amount") is not True or v.get("usage")!="single_use":error(502,"Gateway QR mismatch.")
    image=gateway.safe_image(v.get("image_url"))
    with db(True) as c:c.execute("UPDATE v22_checkout_tests SET provider_id=?,image_url=?,state='OPEN' WHERE id=?",(pid,image,ident))
    return {"id":ident,"amount":amount,"state":"OPEN","image_url":image,"expires":expires,"test_only":True,"fulfillment":False}

@router.post("/checkout/test-qr/{ident}/verify")
def verify(ident:str,u=Depends(role("customer"))):
    gateway.config()
    rate_limit("v22-test-verify",u["id"],15,60)
    with db() as c:q=one(c,"SELECT * FROM v22_checkout_tests WHERE id=? AND user_id=?",(ident,u["id"]))
    if not q or not q["provider_id"]:error(404,"Test QR not available.")
    rows=gateway.gateway("GET","payments/qr_codes/"+gateway.provider_id(q["provider_id"],"qr_")+"/payments").get("items")
    if not isinstance(rows,list):error(502,"Malformed provider response.")
    matches=[p for p in rows if isinstance(p,dict) and gateway.valid_payment(p,q["amount"])]
    if len(matches)>1:error(409,"Multiple test payments; review dashboard.")
    if not matches:return {"captured":False,"test_only":True,"fulfillment":False}
    pid=gateway.provider_id(matches[0].get("id"),"pay_")
    with db(True) as c:
        current=one(c,"SELECT payment_id FROM v22_checkout_tests WHERE id=?",(ident,))
        if current["payment_id"] and current["payment_id"]!=pid:error(409,"Conflicting capture.")
        if one(c,"SELECT id FROM v22_checkout_tests WHERE payment_id=? AND id<>?",(pid,ident)):error(409,"Duplicate capture.")
        c.execute("UPDATE v22_checkout_tests SET payment_id=?,state='CAPTURED_TEST' WHERE id=?",(pid,ident))
    return {"captured":True,"test_only":True,"fulfillment":False}

def install(app):
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(a):
        async with previous(a):
            with db(True) as c:c.executescript(SCHEMA)
            yield
    app.router.lifespan_context=lifespan
    app.include_router(router)
