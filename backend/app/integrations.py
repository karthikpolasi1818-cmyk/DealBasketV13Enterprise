"""Authorized POS feed and ONDC technology-provider bridge. No protocol impersonation."""
import os, hashlib, secrets, json
from urllib.parse import urlsplit
from typing import Literal
import httpx
from pydantic import BaseModel, Field, ValidationError, model_validator
from fastapi import APIRouter, Depends, Header
from .db import db, now, one, many, audit, distance
from .main import role, error
from .launch_api import require_launch, sync_state, inventory_state, apply_snapshot, Sync, pos_owner

router=APIRouter(prefix="/api/integrations")
def digest(token): return hashlib.sha256(token.encode()).hexdigest()
def pos_digest(token: str=Header(default="",alias="X-DealBasket-POS-Key")):
    require_launch()
    if not token.startswith("dbpos_") or len(token)>120:error(401,"POS credential required.")
    return digest(token)
@router.get("/pos/stores")
def pos_stores(u=Depends(role("vendor"))):
    require_launch()
    with db() as c:
        return many(c,"SELECT s.id,s.name,l.revision,l.stock_updated,k.created credential_created,k.last_sync FROM stores s JOIN launch_stores l ON l.store_id=s.id JOIN partner_stores p ON p.store_id=s.id LEFT JOIN pos_credentials k ON k.store_id=s.id WHERE s.vendor_id=? AND p.active=1 AND s.verified=1",(u["id"],))
@router.post("/pos/{sid}/credential")
def rotate(sid:str,u=Depends(role("vendor"))):
    require_launch()
    token="dbpos_"+secrets.token_urlsafe(32)
    with db(True) as c:
        sync_state(c,sid,u["id"])
        c.execute("INSERT INTO pos_credentials VALUES(?,?,?,NULL) ON CONFLICT(store_id) DO UPDATE SET token_hash=excluded.token_hash,created=excluded.created,last_sync=NULL",(sid,digest(token),now()))
        audit(c,u["id"],"pos_credential_rotated",sid)
    return {"key":token,"store_id":sid,"note":"Copy once. Previous key revoked."}
@router.delete("/pos/{sid}/credential")
def revoke(sid:str,u=Depends(role("vendor"))):
    require_launch()
    with db(True) as c:
        # Owner can revoke even if operator disabled their store.
        if not one(c,"SELECT id FROM stores WHERE id=? AND vendor_id=?",(sid,u["id"])):error(404,"Store not found.")
        c.execute("DELETE FROM pos_credentials WHERE store_id=?",(sid,))
        audit(c,u["id"],"pos_credential_revoked",sid)
    return {"ok":True}
@router.get("/pos/{sid}/state")
def pos_state(sid:str,key=Depends(pos_digest)):
    with db() as c:return inventory_state(c,sid,pos_owner(c,sid,key))
@router.post("/pos/{sid}/snapshot")
def pos_snapshot(sid:str,b:Sync,key=Depends(pos_digest)):
    return apply_snapshot(sid,b,pos_hash=key)

def ondc_config():
    mode=os.getenv("DEALBASKET_ONDC_MODE","disabled").lower()
    url=os.getenv("DEALBASKET_ONDC_BRIDGE_URL","").strip()
    key=os.getenv("DEALBASKET_ONDC_BRIDGE_KEY","")
    approval=os.getenv("DEALBASKET_ONDC_APPROVAL_REF","").strip()
    try:
        u=urlsplit(url)
        valid=u.scheme=="https" and bool(u.hostname) and not (u.username or u.password or u.fragment)
    except ValueError:valid=False
    configured=mode in ("sandbox","live") and valid and bool(key) and (mode!="live" or bool(approval))
    return mode if mode in ("sandbox","live") else "disabled",configured,url,key
def integration_status():
    mode,configured,_,_=ondc_config()
    return {"pos":"authorized_inventory_push","csv":"authorized_full_snapshot","ondc_mode":mode,"ondc_bridge_configured":configured,"ondc_checkout":False,"ondc_verified_live_connection":False}
@router.get("/status")
def status(u=Depends(role("customer","admin","vendor","delivery"))):
    require_launch()
    return integration_status()
class Search(BaseModel):
    query:str=Field(min_length=2,max_length=100)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    radius:float=Field(default=5,ge=.1,le=15)
class Result(BaseModel):
    seller_id:str=Field(min_length=1,max_length=200)
    item_id:str=Field(min_length=1,max_length=200)
    seller_name:str=Field(min_length=1,max_length=200)
    name:str=Field(min_length=1,max_length=200)
    pack:str=Field(min_length=1,max_length=100)
    currency:Literal["INR"]
    price_paise:int=Field(strict=True,gt=0,le=100000000)
    mrp_paise:int|None=Field(default=None,strict=True,gt=0,le=100000000)
    available:bool=Field(strict=True)
    serviceable:bool=Field(strict=True)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    observed_at:int
    @model_validator(mode="after")
    def valid_price(self):
        if self.mrp_paise is not None and self.mrp_paise<self.price_paise:raise ValueError("MRP below price.")
        return self
class BridgeResponse(BaseModel):
    environment:Literal["sandbox","live"]
    results:list[Result]=Field(max_length=100)
def bridge_search(url,key,payload):
    # Fixed operator-configured HTTPS URL; no customer-controlled destinations, no redirect.
    with httpx.Client(timeout=12,follow_redirects=False,trust_env=False) as client:
        with client.stream("POST",url,json=payload,headers={"Authorization":"Bearer "+key,"Accept":"application/json"}) as r:
            r.raise_for_status()
            buf=bytearray()
            for chunk in r.iter_bytes():
                buf.extend(chunk)
                if len(buf)>1_000_000:raise ValueError("Oversize bridge response")
            return BridgeResponse.model_validate_json(bytes(buf))
@router.post("/ondc/search")
def ondc_search(b:Search,u=Depends(role("admin","customer"))):
    require_launch()
    mode,configured,url,key=ondc_config()
    if not configured:error(503,"ONDC bridge is not configured and authorized for this environment.")
    if mode=="sandbox" and u["role"]!="admin":error(403,"Sandbox results are limited to the operator.")
    from .hardening import rate_limit
    rate_limit("ondc",u["id"],10,60)
    q=b.query.strip()
    if len(q)<2:error(422,"Enter a product name.")
    try:
        response=bridge_search(url,key,{"environment":mode,"query":q,"lat":b.lat,"lon":b.lon,"radius_km":b.radius,"currency":"INR"})
        if response.environment!=mode:raise ValueError("Environment mismatch")
    except (httpx.HTTPError,ValidationError,ValueError):
        error(502,"ONDC bridge unavailable or returned invalid data. No fallback catalog.")
    results=[]
    for item in response.results:
        if not item.available or not item.serviceable or not now()-300<=item.observed_at<=now()+10 or distance(b.lat,b.lon,item.lat,item.lon)>b.radius:continue
        results.append({**item.model_dump(),"orderable":False,"source":"ondc_bridge","environment":mode})
    return {"environment":mode,"results":results,"orderable":False,"message":"Discovery only. Network checkout and fulfillment are not implemented."}
