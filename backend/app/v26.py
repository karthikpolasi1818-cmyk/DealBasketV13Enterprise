"""V26 additive operations and verified catalogue identity, without payment activation."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from .db import db, one, many, audit, now, POSTGRES, LAUNCH_MODE
from .main import role

router = APIRouter(prefix="/api/v26", tags=["V26 commercial operations"])
def valid_gtin(value):
    return len(value) in (8, 12, 13, 14) and value.isascii() and value.isdigit() and sum(int(n) * (3 if i % 2 else 1) for i, n in enumerate(reversed(value))) % 10 == 0

class CatalogueLink(BaseModel):
    gtin: str = Field(min_length=8, max_length=14)
    name: str = Field(min_length=1,max_length=200)
    brand: str = Field(min_length=1,max_length=200)
    pack: str = Field(min_length=1,max_length=100)
    verified: bool

@router.put("/admin/catalogue/{product_id}")
def catalogue_link(product_id: str, body: CatalogueLink, u=Depends(role("admin"))):
    if not body.verified or not valid_gtin(body.gtin):
        raise HTTPException(422, "Verify the actual packaged product and GTIN checksum.")
    # Canonical GTIN-14: equivalent GTIN lengths map to the same master.
    gtin = body.gtin.zfill(14)
    identity = tuple(x.strip() for x in (body.name, body.brand, body.pack))
    if not all(identity):
        raise HTTPException(422,"Nonempty identity required.")
    with db(True) as c:
        if not one(c,"SELECT id FROM products WHERE id=?",(product_id,)):
            raise HTTPException(404,"Unknown product.")
        master=one(c,"SELECT * FROM v26_catalogue WHERE gtin=?",(gtin,))
        if master and tuple(master[k] for k in ("name","brand","pack")) != identity:
            raise HTTPException(409,"GTIN already has a different verified identity.")
        c.execute("INSERT OR IGNORE INTO v26_catalogue VALUES(?,?,?,?,?)",(gtin,*identity,now()))
        c.execute("INSERT INTO v26_catalogue_links VALUES(?,?) ON CONFLICT(product_id) DO UPDATE SET gtin=excluded.gtin",(product_id,gtin))
        audit(c,u["id"],"v26_catalogue_link",product_id)
    return {"gtin":gtin,"product_id":product_id}

@router.get("/admin/catalogue")
def catalogue(q: str=Query("",max_length=100), offset:int=Query(0,ge=0),limit:int=Query(50,ge=1,le=200),u=Depends(role("admin"))):
    with db() as c:
        return many(c,"SELECT p.id,p.name,p.brand,p.pack,m.gtin FROM products p LEFT JOIN v26_catalogue_links m ON m.product_id=p.id WHERE lower(p.name) LIKE ? ORDER BY p.name,p.id LIMIT ? OFFSET ?",("%"+q.lower()+"%",limit,offset))

@router.get("/release")
def release():
    from .v17 import ordering_paused
    return {"source_release":"26.0.0-dev","database":"PostgreSQL/PostGIS" if POSTGRES else "SQLite","launch_mode":LAUNCH_MODE,"ordering_paused":ordering_paused(),"live_payments":False,"public_launch_approved":False}

@router.get("/admin/analytics")
def analytics(days:int=Query(30,ge=1,le=365),u=Depends(role("admin"))):
    cutoff=now()-days*86400
    with db() as c:
        summary=one(c,"""SELECT count(*) orders,coalesce(sum(CASE WHEN status='DELIVERED' THEN total ELSE 0 END),0) delivered_gmv_paise,
            coalesce(sum(CASE WHEN status='DELIVERED' THEN 1 ELSE 0 END),0) delivered,
            coalesce(sum(CASE WHEN status='CANCELLED' THEN 1 ELSE 0 END),0) cancelled FROM orders WHERE created>=?""",(cutoff,))
        states=many(c,"SELECT status,count(*) count FROM orders WHERE created>=? GROUP BY status ORDER BY status",(cutoff,))
        inventory=one(c,"SELECT count(*) listings,coalesce(sum(CASE WHEN visible=1 AND stock<=5 THEN 1 ELSE 0 END),0) low_stock FROM listings")
        ledger=one(c,"""SELECT coalesce(sum(CASE WHEN o.status='DELIVERED' AND m.cash_verified_at IS NOT NULL THEN o.total ELSE 0 END),0) reconciled_cash_paise,
          coalesce(sum(CASE WHEN o.status='DELIVERED' AND m.payout_at IS NOT NULL THEN m.merchant_due ELSE 0 END),0) merchant_payout_recorded_paise
          FROM merchant_ledger m JOIN orders o ON o.id=m.order_id WHERE o.created>=?""",(cutoff,))
        rider=one(c,"SELECT coalesce(sum(e.amount),0) rider_payout_recorded_paise FROM v15_rider_earnings e JOIN orders o ON o.id=e.order_id WHERE o.created>=?",(cutoff,))
        return {"window_days":days,"orders":summary,"order_states":states,"inventory":inventory,"ledger":{**ledger,**rider},"note":"Recorded transactions only; GMV is not revenue. Payout records do not initiate transfers."}

def dispatch_waiting(c, limit=10):
    """Try existing unassigned pre-pickup orders using the existing eligibility rules."""
    from .v15_commerce import reassign
    from .v17 import ordering_paused
    if not LAUNCH_MODE or ordering_paused():
        return 0
    count=0
    for o in many(c,"SELECT * FROM orders WHERE rider_id IS NULL AND status IN ('PLACED','CONFIRMED','PICKING','PACKED','READY') ORDER BY created,id LIMIT ?",(limit,)):
        if reassign(c,o,set()):
            audit(c,"system","v26_auto_dispatch",o["id"])
            count+=1
    return count

def install(app):
    app.include_router(router)
