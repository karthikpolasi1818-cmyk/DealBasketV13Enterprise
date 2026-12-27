"""Launch operator controls and authorized inventory feed. All mutations require account role."""
import csv,io
from contextlib import nullcontext
from fastapi import APIRouter,Depends,Query
from pydantic import BaseModel,Field
from .db import *
from .main import role,error
from . import launch,maps_provider
from .partner_admin import upsert_catalog
router=APIRouter(prefix="/api/launch")
def require_launch():
    if not LAUNCH_MODE:error(409,"Launch mode is disabled.")
@router.get("/status")
def status(lat:float=Query(ge=-90,le=90),lon:float=Query(ge=-180,le=180)):
    require_launch()
    with db() as c:
        z=launch.zone(c)
        covered=launch.in_zone(z,lat,lon)
        rows=many(c,"SELECT s.id FROM stores s JOIN partner_stores ps ON ps.store_id=s.id WHERE ps.active=1 AND s.open=1 AND s.verified=1")
        ready=sum(launch.shop_ok(c,r["id"],lat,lon) for r in rows) if covered else 0
        return {"zone":z["name"] if z else None,"enabled":bool(z and z["enabled"]),"covered":covered,"ready_stores":ready,"target_minutes":15,"payment":"COD","routing_configured":maps_provider.enabled()}
class Zone(BaseModel):
    name:str=Field(min_length=2,max_length=100)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    radius:float=Field(ge=.2,le=3)
    enabled:bool=False
    confirmed:bool=False
@router.put("/admin/zone")
def update_zone(b:Zone,u=Depends(role("admin"))):
    require_launch()
    # Launch initially constrained to Hyderabad. Expand only through explicitly reviewed new release.
    if distance(b.lat,b.lon,17.385,78.4867)>30:error(422,"Launch zone must be in the Hyderabad area.")
    if b.enabled and not b.confirmed:error(422,"Confirm retailer arrangements, delivery staffing and operational readiness first.")
    with db(True) as c:
        c.execute("INSERT INTO launch_zone VALUES(1,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET name=excluded.name,lat=excluded.lat,lon=excluded.lon,radius=excluded.radius,enabled=excluded.enabled",(b.name,b.lat,b.lon,b.radius,int(b.enabled)))
        audit(c,u["id"],"launch_zone",str(b.enabled))
    return {"ok":True}
class StoreConfig(BaseModel):
    enabled:bool
    prep_minutes:int=Field(ge=1,le=10)
    confirmed:bool=False
@router.put("/admin/stores/{sid}")
def configure_store(sid:str,b:StoreConfig,u=Depends(role("admin"))):
    require_launch()
    with db(True) as c:
        row=one(c,"SELECT s.*,p.active FROM stores s JOIN partner_stores p ON p.store_id=s.id WHERE s.id=?",(sid,))
        z=launch.zone(c)
        if not row or not row["verified"] or not row["active"]:error(404,"Active authorized partner required.")
        if b.enabled and (not b.confirmed or not z or distance(z["lat"],z["lon"],row["lat"],row["lon"])>z["radius"]):error(422,"Confirm the retailer can pack within the specified time and is inside the zone.")
        c.execute("INSERT INTO launch_stores(store_id,enabled,prep_minutes) VALUES(?,?,?) ON CONFLICT(store_id) DO UPDATE SET enabled=excluded.enabled,prep_minutes=excluded.prep_minutes,revision=launch_stores.revision+1",(sid,int(b.enabled),b.prep_minutes))
        audit(c,u["id"],"launch_store",sid)
    return {"ok":True}
@router.get("/admin")
def operator(u=Depends(role("admin"))):
    require_launch()
    with db() as c:
        stores=many(c,"SELECT s.id,s.name,s.area,s.open,s.verified,p.active,l.enabled,l.prep_minutes,l.stock_updated,l.revision FROM stores s JOIN partner_stores p ON p.store_id=s.id LEFT JOIN launch_stores l ON l.store_id=s.id ORDER BY s.name")
        riders=one(c,"SELECT count(*) n FROM rider_state r JOIN launch_rider_gps g ON g.user_id=r.user_id JOIN users u ON u.id=r.user_id WHERE r.available=1 AND g.updated>=? AND u.active=1 AND NOT EXISTS(SELECT 1 FROM orders o WHERE o.rider_id=r.user_id AND o.status NOT IN ('DELIVERED','CANCELLED'))",(now()-launch.GPS_TTL,))["n"]
        delivered=many(c,"SELECT o.id,o.created,m.eta_minutes,min(h.created) delivered_at FROM orders o JOIN launch_order_meta m ON m.order_id=o.id JOIN order_history h ON h.order_id=o.id AND h.status='DELIVERED' WHERE o.status='DELIVERED' GROUP BY o.id,o.created,m.eta_minutes")
        n=len(delivered)
        minutes=[(r["delivered_at"]-r["created"])/60 for r in delivered]
        completed=one(c,"SELECT count(*) n FROM launch_order_meta")["n"]
        return {"zone":launch.zone(c),"stores":stores,"free_fresh_riders":riders,"metrics":{"placed_store_orders":completed,"delivered":n,"within_15_minutes":sum(x<=15 for x in minutes),"on_time_percent":round(100*sum(x<=15 for x in minutes)/n,1) if n else None,"average_minutes":round(sum(minutes)/n,1) if n else None}}
def sync_state(c,sid,user):
    st=one(c,"SELECT l.* FROM launch_stores l JOIN stores s ON s.id=l.store_id JOIN partner_stores p ON p.store_id=s.id WHERE l.store_id=? AND s.vendor_id=? AND p.active=1 AND s.verified=1",(sid,user))
    if not st:error(404,"Operator must configure this authorized partner first.")
    return st
@router.get("/vendor/{sid}/sync-state")
def vendor_sync_state(sid:str,u=Depends(role("vendor"))):
    require_launch()
    with db() as c:
        return inventory_state(c,sid,u["id"])
def inventory_state(c,sid,user):
        st=sync_state(c,sid,user)
        # Retailer must reconcile these reservations against its physical allocation before sending unreserved stock.
        reserved=many(c,"SELECT p.sku,sum(i.quantity) reserved FROM order_items i JOIN orders o ON o.id=i.order_id JOIN listings l ON l.id=i.listing_id JOIN partner_products p ON p.product_id=l.product_id WHERE o.store_id=? AND o.status IN ('PLACED','CONFIRMED','PICKING','PACKED','READY') GROUP BY p.sku",(sid,))
        return {"revision":st["revision"],"stock_updated":st["stock_updated"],"reserved":reserved,"required_stock_basis":"unreserved exclusively allocated DealBasket inventory"}
class Sync(BaseModel):
    expected_revision:int=Field(ge=0)
    observed_at:int=Field(gt=0)
    csv:str=Field(min_length=1,max_length=4_000_000)
    confirmed_unreserved:bool
@router.post("/vendor/{sid}/sync")
def vendor_sync(sid:str,b:Sync,u=Depends(role("vendor"))):
    require_launch()
    return apply_snapshot(sid,b,u["id"])
def apply_snapshot(sid,b,owner=None,pos_hash=None,conn=None,actor=None):
    if not b.confirmed_unreserved:error(422,"Only actual unreserved inventory allocated to DealBasket is accepted.")
    if not now()-300<=b.observed_at<=now()+10:error(422,"Inventory observation is too old or in the future.")
    try:
        rows=list(csv.DictReader(io.StringIO(b.csv.lstrip("\ufeff"))))
        if not rows or len(rows)>5000:raise ValueError("Provide 1–5,000 complete SKUs.")
        with (nullcontext(conn) if conn is not None else db(True)) as c:
            if pos_hash is not None:
                owner=pos_owner(c,sid,pos_hash)
            st=sync_state(c,sid,owner)
            if st["stock_updated"] and b.observed_at<st["stock_updated"]:error(409,"Snapshot is older than the last accepted observation.")
            if b.expected_revision!=st["revision"]:error(409,"Inventory revision changed. Fetch state, reconcile orders, and regenerate the feed.")
            count=upsert_catalog(sid,rows,owner_id=owner,snapshot=True,conn=c)
            c.execute("UPDATE launch_stores SET stock_updated=?,revision=launch_stores.revision+1 WHERE store_id=?",(min(now(),b.observed_at),sid))
            if pos_hash is not None:c.execute("UPDATE pos_credentials SET last_sync=? WHERE store_id=?",(now(),sid))
            audit(c,actor or owner,"pos_inventory_sync" if pos_hash is not None else "launch_inventory_sync",sid)
            return {"updated":count,"revision":st["revision"]+1,"expires_at":min(now(),b.observed_at)+launch.STOCK_TTL}
    except (ValueError,TypeError,KeyError,csv.Error) as e:error(422,"Inventory rejected: "+str(e))

# Written commercial agreement is executed outside the app. This records the reference
# and merchant acknowledgement, not a substitute for the signed contract.
class Terms(BaseModel):
    agreement_ref:str=Field(min_length=3,max_length=200)
    commission_bps:int=Field(ge=0,le=10000)
    signed_verified:bool
@router.put("/admin/merchant-terms/{sid}")
def propose_terms(sid:str,b:Terms,u=Depends(role("admin"))):
    require_launch()
    if not b.signed_verified or len(b.agreement_ref.strip())<3:error(422,"Confirm the signed commercial agreement first.")
    with db(True) as c:
        if not one(c,"SELECT s.id FROM stores s JOIN partner_stores p ON p.store_id=s.id WHERE s.id=? AND s.verified=1 AND p.active=1",(sid,)):error(404,"Authorized partner required.")
        c.execute("INSERT INTO merchant_terms VALUES(?,?,?,1,0,?,NULL) ON CONFLICT(store_id) DO UPDATE SET agreement_ref=excluded.agreement_ref,commission_bps=excluded.commission_bps,proposal_version=merchant_terms.proposal_version+1,accepted=0,proposed_by=excluded.proposed_by,accepted_at=NULL",(sid,b.agreement_ref.strip(),b.commission_bps,u["id"]))
        launch.stock_revision(c,sid);audit(c,u["id"],"merchant_terms_proposed",sid)
    return {"ok":True,"requires_merchant_acknowledgement":True}
class TermsAccept(BaseModel):
    proposal_version:int=Field(ge=1)
    confirmed:bool
@router.post("/vendor/merchant-terms/{sid}/accept")
def accept_terms(sid:str,b:TermsAccept,u=Depends(role("vendor"))):
    require_launch()
    if not b.confirmed:error(422,"Merchant must confirm the signed agreement and displayed commission.")
    with db(True) as c:
        t=one(c,"SELECT mt.* FROM merchant_terms mt JOIN stores s ON s.id=mt.store_id JOIN partner_stores p ON p.store_id=s.id WHERE mt.store_id=? AND s.vendor_id=? AND p.active=1",(sid,u["id"]))
        if not t:error(404,"Agreement not available.")
        if t["proposal_version"]!=b.proposal_version:error(409,"Agreement changed; reload and review.")
        if not t["accepted"]:
            c.execute("UPDATE merchant_terms SET accepted=1,accepted_at=? WHERE store_id=?",(now(),sid));launch.stock_revision(c,sid)
            audit(c,u["id"],"merchant_terms_accepted",sid)
    return {"ok":True}
@router.get("/merchant")
def merchant_overview(u=Depends(role("admin","vendor"))):
    require_launch()
    with db() as c:
        where="" if u["role"]=="admin" else " WHERE s.vendor_id=?"
        args=() if u["role"]=="admin" else (u["id"],)
        shops=many(c,"SELECT s.id,s.name,mt.agreement_ref,mt.commission_bps,mt.proposal_version,mt.accepted FROM stores s JOIN partner_stores p ON p.store_id=s.id LEFT JOIN merchant_terms mt ON mt.store_id=s.id"+where+" ORDER BY s.name",args)
        rows=many(c,"SELECT ml.*,o.status,s.name store_name,cc.amount collected,rr.status return_status FROM merchant_ledger ml JOIN orders o ON o.id=ml.order_id JOIN stores s ON s.id=ml.store_id LEFT JOIN cod_collections cc ON cc.order_id=o.id LEFT JOIN return_requests rr ON rr.order_id=o.id"+where+" ORDER BY o.created DESC LIMIT 200",args)
        for row in rows:
            row["settlement_state"]="PAID_RECORDED" if row["payout_at"] else "CANCELLED" if row["status"]=="CANCELLED" else "RETURN_REVIEW" if row["return_status"] and row["return_status"]!="REJECTED" else "NOT_DELIVERED" if row["status"]!="DELIVERED" else "READY_FOR_MANUAL_PAYOUT" if row["cash_verified_at"] else "CASH_RECONCILIATION_REQUIRED"
        return {"stores":shops,"orders":rows,"note":"Manual reconciliation only; no actual payment is initiated by the app."}
class CashRecord(BaseModel):
    amount:int=Field(ge=0)
    reference:str=Field(min_length=3,max_length=200)
    confirmed:bool
@router.put("/admin/merchant-ledger/{oid}/cash")
def verify_cash(oid:str,b:CashRecord,u=Depends(role("admin"))):
    require_launch()
    if not b.confirmed or len(b.reference.strip())<3:error(422,"Confirm physical cash receipt and reconciliation.")
    with db(True) as c:
        r=one(c,"SELECT ml.*,o.status,o.total,cc.amount FROM merchant_ledger ml JOIN orders o ON o.id=ml.order_id LEFT JOIN cod_collections cc ON cc.order_id=o.id WHERE ml.order_id=?",(oid,))
        if not r or r["status"]!="DELIVERED" or r["amount"] is None or b.amount!=r["amount"] or b.amount!=r["total"]:error(409,"Delivered COD order and exact reconciled amount required.")
        if r["cash_verified_at"]:error(409,"Cash already reconciled.")
        if one(c,"SELECT order_id FROM merchant_ledger WHERE cash_reference=?",(b.reference.strip(),)):error(409,"Cash reference already recorded; use a unique order-level reference.")
        c.execute("UPDATE merchant_ledger SET cash_verified_at=?,cash_reference=? WHERE order_id=?",(now(),b.reference.strip(),oid));audit(c,u["id"],"merchant_cash_reconciled",oid)
    return {"ok":True}
class PayoutRecord(BaseModel):
    amount:int=Field(ge=0)
    reference:str=Field(min_length=3,max_length=200)
    confirmed:bool
@router.put("/admin/merchant-ledger/{oid}/payout")
def record_payout(oid:str,b:PayoutRecord,u=Depends(role("admin"))):
    require_launch()
    if not b.confirmed or len(b.reference.strip())<3:error(422,"Confirm the actual merchant payment was completed externally.")
    with db(True) as c:
        r=one(c,"SELECT ml.*,o.status,rr.status return_status FROM merchant_ledger ml JOIN orders o ON o.id=ml.order_id LEFT JOIN return_requests rr ON rr.order_id=o.id WHERE ml.order_id=?",(oid,))
        if not r or r["status"]!="DELIVERED" or not r["cash_verified_at"] or r["payout_at"] or b.amount!=r["merchant_due"] or (r["return_status"] and r["return_status"]!="REJECTED"):error(409,"Reconciled delivered order without unresolved return and exact payout required.")
        if one(c,"SELECT order_id FROM merchant_ledger WHERE payout_reference=?",(b.reference.strip(),)):error(409,"Payout reference already recorded; use a unique order-level reference.")
        c.execute("UPDATE merchant_ledger SET payout_at=?,payout_reference=? WHERE order_id=?",(now(),b.reference.strip(),oid));audit(c,u["id"],"merchant_payout_recorded",oid)
    return {"ok":True,"transferred_by_app":False}

# POS credentials are one-store, inventory-only, rotating secrets. The raw token is never persisted.
def pos_owner(c,sid,token_hash):
    row=one(c,"SELECT s.vendor_id FROM pos_credentials k JOIN stores s ON s.id=k.store_id JOIN users u ON u.id=s.vendor_id JOIN partner_stores p ON p.store_id=s.id WHERE k.store_id=? AND k.token_hash=? AND u.active=1 AND u.role='vendor' AND p.active=1 AND s.verified=1",(sid,token_hash))
    if not row:error(401,"Invalid or revoked POS credential.")
    return row["vendor_id"]


# V19 Excel uses the same role, owner, revision, freshness and transaction as CSV.
from fastapi.responses import Response
from .excel_inventory import convert as excel_to_csv, template as excel_template
class ExcelSync(BaseModel):
    expected_revision:int=Field(ge=0)
    confirmed_unreserved:bool
    observed_at:int=Field(gt=0)
    workbook_b64:str=Field(min_length=1,max_length=2796204)

@router.get('/inventory-template.xlsx')
def merchant_excel_template():
    return Response(excel_template(),media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename="DealBasket-Inventory.xlsx"','Cache-Control':'no-store'})

@router.post('/vendor/{sid}/sync-excel')
def merchant_excel_sync(sid:str,b:ExcelSync,u=Depends(role('vendor'))):
    require_launch()
    from .hardening import rate_limit
    rate_limit('excel-sync',u['id'],10,60)
    if not b.confirmed_unreserved:error(422,'Confirm current unreserved allocated stock.')
    with db() as c:sync_state(c,sid,u['id'])
    try:
        data=Sync(expected_revision=b.expected_revision,observed_at=b.observed_at,confirmed_unreserved=b.confirmed_unreserved,csv=excel_to_csv(b.workbook_b64))
    except ValueError as e:error(422,'Excel rejected: '+str(e))
    return apply_snapshot(sid,data,u['id'])

# V19: preview is read-only and never reserves stock.
@router.post('/vendor/{sid}/preview-excel')
def merchant_excel_preview(sid:str,b:ExcelSync,u=Depends(role('vendor'))):
    require_launch()
    from .hardening import rate_limit
    rate_limit('excel-preview',u['id'],10,60)
    if not b.confirmed_unreserved:error(422,'Confirm current unreserved allocated stock.')
    if not now()-300<=b.observed_at<=now()+10:error(422,'Inventory observation is too old or in the future.')
    with db() as c:
        state=inventory_state(c,sid,u['id'])
        if b.expected_revision!=state['revision']:error(409,'Inventory changed; fetch the latest revision.')
        existing=one(c,"SELECT count(*) n FROM listings WHERE store_id=? AND visible=1",(sid,))['n']
    try:
        rows=list(csv.DictReader(io.StringIO(excel_to_csv(b.workbook_b64))))
    except ValueError as e:error(422,'Excel rejected: '+str(e))
    return {'rows':len(rows),'currently_visible':existing,'discounted':sum(int(r['price_paise'])<int(r['mrp_paise']) for r in rows),'out_of_stock':sum(int(r['stock'])==0 for r in rows),'revision':state['revision'],'reserved':state['reserved'],'snapshot':True}
