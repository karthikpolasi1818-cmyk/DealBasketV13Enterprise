"""Connected marketplace workflows. Local pilot; no real gateway or logistics provider."""
import csv, io, json, os, secrets, hashlib, hmac, smtplib, ssl
from email.message import EmailMessage
from typing import Literal
from urllib.parse import urlsplit
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from .db import *
from .main import role, current, session, SECRET, error, serviceable, locate, PRODUCT_SQL, SELLABLE, ACTIVE, accessible, assign
from .partner_admin import upsert_catalog
from .maps_provider import SHOP_GROUPS
router=APIRouter(prefix="/api")

class Apply(BaseModel):
    kind:Literal["vendor","delivery"]
    name:str=Field(min_length=2,max_length=100)
    email:str=Field(min_length=5,max_length=150)
    password:str=Field(min_length=12,max_length=128)
    store_name:str=Field(default="",max_length=150)
    shop_group:str=Field(default="general",max_length=30)
    address:str=Field(default="",max_length=300)
    place_id:str=Field(default="",max_length=250)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    radius:float=Field(default=5,ge=.1,le=15)
    fee:int=Field(default=0,ge=0,le=100000)
    minimum:int=Field(default=0,ge=0,le=1000000)
    authorized:bool=False
    phone:str=Field(default="",max_length=25)
    vehicle:str=Field(default="",max_length=80)

@router.post("/platform/apply",status_code=201)
def apply(body:Apply,request:Request):
    from .hardening import rate_limit
    rate_limit("partner-application",request.client.host if request.client else "local",12,60)
    if body.phone and not __import__("re").fullmatch(r"\+?[0-9]{10,15}",body.phone.strip()):error(422,"Enter a valid contact phone.")
    email=body.email.strip().lower()
    if body.kind=="vendor" and body.shop_group not in SHOP_GROUPS:error(422,"Choose a supported shop category.")
    if "@" not in email or not body.name.strip(): error(422,"Valid name and email required.")
    if body.kind=="vendor" and (not body.authorized or not body.store_name.strip() or not body.address.strip() or (REAL_MODE and not body.place_id.strip())): error(422,"Retailer authorization, name, address and real Place ID are required.")
    with db(True) as c:
        if one(c,"SELECT id FROM users WHERE email=?",(email,)): error(409,"Email already registered. Use a separate partner account or contact the operator.")
        aid=uid("app"); user=uid("u")
        c.execute("INSERT INTO users(id,email,name,role,password,active) VALUES(?,?,?,?,?,0)",(user,email,body.name.strip(),body.kind,password_hash(body.password)))
        payload=body.model_dump(exclude={"password","email","name","kind"})
        c.execute("INSERT INTO partner_applications(id,user_id,kind,payload,status,created) VALUES(?,?,?,?,?,?)",(aid,user,body.kind,json.dumps(payload),"PENDING",now()))
        return {"id":aid,"status":"PENDING"}

@router.get("/platform/applications")
def applications(u=Depends(role("admin"))):
    with db() as c:
        rows=many(c,"SELECT a.*,u.email,u.name FROM partner_applications a JOIN users u ON u.id=a.user_id ORDER BY a.created DESC LIMIT 200")
    for r in rows:r["payload"]=json.loads(r["payload"])
    return rows

class Review(BaseModel):
    approve:bool
    verified:bool=False
    note:str=Field(default="",max_length=500)
@router.post("/platform/applications/{aid}/review")
def review(aid:str,body:Review,u=Depends(role("admin"))):
    if body.approve and not body.verified: error(422,"Manually verify identity and authorization before approval.")
    with db(True) as c:
        a=one(c,"SELECT * FROM partner_applications WHERE id=?",(aid,))
        if not a: error(404,"Application not found.")
        if a["status"]!="PENDING": error(409,"Already reviewed.")
        d=json.loads(a["payload"]); user=a["user_id"]
        if body.approve:
            if a["kind"]=="vendor":
                pid=d["place_id"].strip() if REAL_MODE else "demo-"+aid
                if one(c,"SELECT store_id FROM partner_stores WHERE place_id=?",(pid,)): error(409,"Place ID already registered.")
                sid=uid("store")
                c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(sid,user,d["store_name"],d["address"],d["lat"],d["lon"],d["radius"],d["fee"],d["minimum"],0,0,0 if LAUNCH_MODE else 1,1))
                c.execute("INSERT INTO partner_stores VALUES(?,?,1,?)",(sid,pid,now()))
                c.execute("INSERT INTO store_profiles VALUES(?,?)",(sid,d.get("shop_group","general")))
                if LAUNCH_MODE:c.execute("INSERT INTO launch_stores(store_id,enabled,prep_minutes) VALUES(?,0,5)",(sid,))
            else:
                c.execute("INSERT INTO rider_state VALUES(?,0,?,?)",(user,d["lat"],d["lon"]))
            c.execute("UPDATE users SET active=1 WHERE id=?",(user,))
        state="APPROVED" if body.approve else "REJECTED"
        c.execute("UPDATE partner_applications SET status=?,decision=?,reviewed=?,reviewer=? WHERE id=?",(state,body.note,now(),u["id"],aid));audit(c,u["id"],"application:"+state,aid)
        return {"status":state}

@router.get("/platform/vendor")
def vendor(u=Depends(role("vendor"))):
    with db() as c:
        stores=many(c,"SELECT s.*,ps.active partner_active,coalesce(sp.shop_group,'general') shop_group FROM stores s LEFT JOIN partner_stores ps ON ps.store_id=s.id LEFT JOIN store_profiles sp ON sp.store_id=s.id WHERE vendor_id=?",(u["id"],))
        totals=one(c,"SELECT count(*) orders,coalesce(sum(CASE WHEN o.status='DELIVERED' THEN o.subtotal ELSE 0 END),0) delivered_sales_paise FROM orders o JOIN stores s ON s.id=o.store_id WHERE s.vendor_id=?",(u["id"],))
        return {"stores":stores,"summary":totals}

class StoreSettings(BaseModel):
    shop_group:str|None=Field(default=None,max_length=30)
    open:bool
    radius:float=Field(ge=.1,le=15)
    fee:int=Field(ge=0,le=100000)
    minimum:int=Field(ge=0,le=1000000)
@router.put("/platform/vendor/stores/{sid}")
def settings(sid:str,b:StoreSettings,u=Depends(role("vendor"))):
    if b.shop_group is not None and b.shop_group not in SHOP_GROUPS:error(422,"Invalid shop category.")
    with db(True) as c:
        s=one(c,"SELECT s.*,ps.active partner_active FROM stores s LEFT JOIN partner_stores ps ON ps.store_id=s.id WHERE s.id=? AND vendor_id=?",(sid,u["id"]))
        if not s or (REAL_MODE and s["partner_active"]!=1):error(404,"Active owned store not found.")
        c.execute("UPDATE stores SET open=?,service_radius=?,fee=?,minimum=? WHERE id=?",(int(b.open),b.radius,b.fee,b.minimum,sid));audit(c,u["id"],"store_settings",sid)
        if b.shop_group is not None:c.execute("INSERT INTO store_profiles VALUES(?,?) ON CONFLICT(store_id) DO UPDATE SET shop_group=excluded.shop_group",(sid,b.shop_group))
    return {"ok":True}

class Catalog(BaseModel):
    csv:str=Field(min_length=1,max_length=1500000)
    snapshot:bool=False
@router.post("/platform/vendor/stores/{sid}/catalog")
def catalog(sid:str,b:Catalog,u=Depends(role("vendor"))):
    try:
        rows=list(csv.DictReader(io.StringIO(b.csv.lstrip("\ufeff"))))
        if len(rows)>5000:error(422,"Upload at most 5000 SKUs per file.")
        count=upsert_catalog(sid,rows,owner_id=u["id"],snapshot=b.snapshot)
    except (ValueError,TypeError,KeyError,csv.Error) as exc:error(422,"Catalog rejected: "+str(exc))
    return {"updated":count,"snapshot":b.snapshot}

class SKU(BaseModel):
    sku:str=Field(min_length=1,max_length=120)
    name:str=Field(min_length=1,max_length=200)
    brand:str=Field(min_length=1,max_length=120)
    pack:str=Field(min_length=1,max_length=80)
    category:str=Field(min_length=1,max_length=120)
    mrp_paise:int=Field(gt=0,le=100000000)
    price_paise:int=Field(gt=0,le=100000000)
    stock:int=Field(ge=0,le=99999)
    image_url:str=Field(default="",max_length=2000)
    description:str=Field(default="",max_length=1000)
    offer_start:int|None=None
    offer_end:int|None=None
@router.put("/platform/vendor/stores/{sid}/sku")
def sku(sid:str,b:SKU,u=Depends(role("vendor"))):
    try:count=upsert_catalog(sid,[b.model_dump()],owner_id=u["id"],snapshot=False)
    except (ValueError,TypeError,KeyError) as exc:error(422,"SKU rejected: "+str(exc))
    return {"updated":count}

class RiderState(BaseModel):
    available:bool
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
@router.put("/platform/rider/state")
def rider_state(b:RiderState,u=Depends(role("delivery"))):
    with db(True) as c:
        c.execute("INSERT INTO rider_state VALUES(?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET available=excluded.available,lat=excluded.lat,lon=excluded.lon",(u["id"],int(b.available),b.lat,b.lon))
        if LAUNCH_MODE:c.execute("INSERT INTO launch_rider_gps VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET updated=excluded.updated",(u["id"],now() if b.available else 0))
        audit(c,u["id"],"rider_availability",str(b.available))
    return {"ok":True}

@router.get("/platform/rider")
def rider(u=Depends(role("delivery"))):
    with db() as c:
        state=one(c,"SELECT * FROM rider_state WHERE user_id=?",(u["id"],))
        if not state:error(409,"Rider not enrolled.")
        jobs=[]
        if state["available"]:
            for o in many(c,"SELECT o.id,o.store_id,s.name store_name,s.area,s.lat,s.lon FROM orders o JOIN stores s ON s.id=o.store_id WHERE o.rider_id IS NULL AND o.status='READY'"):
                km=distance(state["lat"],state["lon"],o["lat"],o["lon"])
                if km<=15:jobs.append({**o,"distance":round(km,2)})
        totals=one(c,"SELECT count(*) delivered,coalesce(sum(delivery_fee),0) delivery_fee_total_paise FROM orders WHERE rider_id=? AND status='DELIVERED'",(u["id"],))
        return {"state":state,"jobs":sorted(jobs,key=lambda x:x["distance"]),"summary":totals}

@router.post("/platform/rider/jobs/{oid}/claim")
def claim(oid:str,u=Depends(role("delivery"))):
    if LAUNCH_MODE:error(409,"Launch orders use reserved rider assignment. Contact dispatcher for exceptions.")
    with db(True) as c:
        r=one(c,"SELECT * FROM rider_state WHERE user_id=? AND available=1",(u["id"],))
        o=one(c,"SELECT o.*,s.lat pickup_lat,s.lon pickup_lon FROM orders o JOIN stores s ON s.id=o.store_id WHERE o.id=? AND o.status='READY' AND o.rider_id IS NULL",(oid,))
        if not r or not o or distance(r["lat"],r["lon"],o["pickup_lat"],o["pickup_lon"])>15:error(409,"Job unavailable or out of range.")
        if one(c,"SELECT count(*) n FROM orders WHERE rider_id=? AND status NOT IN ('DELIVERED','CANCELLED')",(u["id"],))["n"]>=3:error(409,"Complete existing jobs first.")
        c.execute("UPDATE orders SET rider_id=? WHERE id=?",(u["id"],oid));audit(c,u["id"],"claim",oid)
    return {"ok":True}

@router.get("/platform/dispatch")
def dispatch(u=Depends(role("admin"))):
    with db() as c:
        return {"unassigned":many(c,"SELECT o.id,o.status,s.name store_name FROM orders o JOIN stores s ON s.id=o.store_id WHERE rider_id IS NULL AND o.status NOT IN ('DELIVERED','CANCELLED')"),
                "riders":many(c,"SELECT u.id,u.name,r.available,(SELECT count(*) FROM orders o WHERE o.rider_id=u.id AND o.status NOT IN ('DELIVERED','CANCELLED')) workload FROM rider_state r JOIN users u ON u.id=r.user_id WHERE u.active=1")}
class Assign(BaseModel):rider_id:str
@router.post("/platform/dispatch/{oid}")
def dispatch_assign(oid:str,b:Assign,u=Depends(role("admin"))):
    if LAUNCH_MODE:error(409,"Manual reassignment disabled in launch mode. Cancel before pickup if needed.")
    with db(True) as c:
        o=one(c,"SELECT * FROM orders WHERE id=?",(oid,))
        r=one(c,"SELECT r.* FROM rider_state r JOIN users u ON u.id=r.user_id WHERE r.user_id=? AND available=1 AND active=1",(b.rider_id,))
        if not o or o["status"] not in ("PLACED","CONFIRMED","PICKING","PACKED","READY") or not r:error(409,"Order or rider unavailable.")
        if one(c,"SELECT count(*) n FROM orders WHERE rider_id=? AND id!=? AND status NOT IN ('DELIVERED','CANCELLED')",(b.rider_id,oid))["n"]>=3:error(409,"Rider already at capacity.")
        c.execute("UPDATE orders SET rider_id=? WHERE id=?",(b.rider_id,oid));audit(c,u["id"],"assign",oid)
    return {"ok":True}

class ReturnBody(BaseModel):reason:str=Field(min_length=5,max_length=1000)
@router.post("/platform/returns/{oid}")
def request_return(oid:str,b:ReturnBody,u=Depends(role("customer"))):
    with db(True) as c:
        o=accessible(c,u,oid)
        delivered=one(c,"SELECT max(created) t FROM order_history WHERE order_id=? AND status='DELIVERED'",(oid,))
        if o["status"]!="DELIVERED" or not delivered["t"] or delivered["t"]<now()-7*86400:error(409,"Return request window is seven days after delivery in this pilot.")
        if one(c,"SELECT order_id FROM return_requests WHERE order_id=?",(oid,)):error(409,"Request already exists.")
        c.execute("INSERT INTO return_requests VALUES(?,?,?,'',?,?)",(oid,b.reason,"PENDING",now(),now()));audit(c,u["id"],"return_requested",oid)
    return {"status":"PENDING"}

@router.get("/platform/returns")
def returns(u=Depends(role("admin"))):
    with db() as c:return many(c,"SELECT r.*,o.total,s.name store_name FROM return_requests r JOIN orders o ON o.id=r.order_id JOIN stores s ON s.id=o.store_id ORDER BY r.created DESC LIMIT 200")
@router.post("/platform/returns/{oid}/review")
def return_review(oid:str,b:Review,u=Depends(role("admin"))):
    with db(True) as c:
        r=one(c,"SELECT * FROM return_requests WHERE order_id=?",(oid,));o=accessible(c,u,oid)
        if not r or r["status"]!="PENDING":error(409,"No pending return.")
        if b.approve and not b.verified:error(422,"Confirm physical return/eligibility first.")
        if b.approve:
            p=one(c,"SELECT p.*,po.payment_method FROM payments p JOIN parent_orders po ON po.id=p.parent_id WHERE p.parent_id=?",(o["parent_id"],))
            state="APPROVED_SIMULATED_REFUND" if p["payment_method"]=="SIMULATED" else "APPROVED_MANUAL_CASH_REFUND"
            if one(c,"SELECT id FROM refunds WHERE order_id=?",(oid,)):error(409,"Refund already exists.")
            if p["payment_method"]=="SIMULATED":
                c.execute("UPDATE payments SET refunded=refunded+? WHERE parent_id=?",(o["total"],o["parent_id"]))
                c.execute("INSERT INTO refunds VALUES(?,?,?,?,?)",(uid("rf"),oid,o["total"],"SIMULATED_REFUNDED",now()))
            else:c.execute("INSERT INTO refunds VALUES(?,?,?,?,?)",(uid("rf"),oid,0,"MANUAL_REFUND_REQUIRED",now()))
        else:state="REJECTED"
        c.execute("UPDATE return_requests SET status=?,decision=?,updated=? WHERE order_id=?",(state,b.note,now(),oid));audit(c,u["id"],"return:"+state,oid)
        return {"status":state}

@router.get("/platform/recommendations")
def recs(lat:float=Query(ge=-90,le=90),lon:float=Query(ge=-180,le=180),radius:float=Query(5,ge=.1,le=15),u=Depends(role("customer"))):
    with db() as c:
        cats=many(c,"SELECT p.category_id,count(*) n FROM order_items i JOIN orders o ON o.id=i.order_id JOIN listings l ON l.id=i.listing_id JOIN products p ON p.id=l.product_id WHERE o.user_id=? AND o.status='DELIVERED' GROUP BY p.category_id ORDER BY n DESC LIMIT 3",(u["id"],))
        if not cats:return []
        weights={x["category_id"]:x["n"] for x in cats}
        rows=many(c,PRODUCT_SQL+" WHERE "+SELLABLE+" AND s.verified=1 AND s.open=1",(now(),now()))
        rows=[locate(p,lat,lon) for p in rows if p["category_id"] in weights and serviceable(p,lat,lon,radius)]
        found=set();result=[]
        for p in sorted(rows,key=lambda p:(-weights[p["category_id"]],p["distance"],p["price"])):
            k=(p["name"],p["brand"])
            if k not in found:result.append(p);found.add(k)
            if len(result)>=8:break
        return result

# Passwordless email OTP for existing active customers. Demo code is explicitly local only.
class CodeRequest(BaseModel):email:str=Field(min_length=5,max_length=150)
class CodeVerify(BaseModel):
    challenge:str=Field(min_length=8,max_length=100)
    code:str=Field(pattern=r"^\d{6}$")
def digest_code(challenge,code):return hmac.new(SECRET.encode(),(challenge+":"+code).encode(),hashlib.sha256).hexdigest()
def smtp_send(email,code):
    host=os.getenv("DEALBASKET_SMTP_HOST");sender=os.getenv("DEALBASKET_SMTP_FROM")
    if not host or not sender:error(503,"Email OTP provider not configured. Use password sign-in.")
    msg=EmailMessage();msg["From"]=sender;msg["To"]=email;msg["Subject"]="DealBasket sign-in code";msg.set_content("Your DealBasket code is "+code+". Expires in five minutes. If not requested, ignore this email.")
    with smtplib.SMTP(host,int(os.getenv("DEALBASKET_SMTP_PORT","587")),timeout=10) as server:
        server.starttls(context=ssl.create_default_context())
        if os.getenv("DEALBASKET_SMTP_USER"):server.login(os.environ["DEALBASKET_SMTP_USER"],os.environ["DEALBASKET_SMTP_PASSWORD"])
        server.send_message(msg)
@router.post("/platform/otp/request")
def request_code(b:CodeRequest,request:Request):
    from .hardening import rate_limit
    rate_limit("email-code-ip",request.client.host if request.client else "local",15,900)
    rate_limit("email-code",b.email.strip().lower(),3,900)
    if REAL_MODE and not (os.getenv("DEALBASKET_SMTP_HOST") and os.getenv("DEALBASKET_SMTP_FROM")):error(503,"Email OTP provider not configured. Use password sign-in.")
    if not REAL_MODE and request.client and request.client.host not in ("127.0.0.1","::1","testclient"):error(403,"Local demo OTP only.")
    challenge=uid("otp");code=f"{secrets.randbelow(1000000):06}"
    with db(True) as c:
        u=one(c,"SELECT id,email FROM users WHERE email=? AND active=1 AND role='customer'",(b.email.strip().lower(),))
        if not u:return {"challenge":challenge,"message":"If the customer account exists, check your email for a code."}
        if one(c,"SELECT count(*) n FROM login_codes WHERE user_id=? AND created>?",(u["id"],now()-900))["n"]>=3:error(429,"Too many codes. Try later.")
        c.execute("UPDATE login_codes SET consumed=1 WHERE user_id=?",(u["id"],))
        c.execute("INSERT INTO login_codes(id,user_id,digest,expires,created) VALUES(?,?,?,?,?)",(challenge,u["id"],digest_code(challenge,code),now()+300,now()))
    if REAL_MODE:
        try:smtp_send(u["email"],code)
        except (OSError,smtplib.SMTPException,KeyError,ValueError):
            with db(True) as c:c.execute("UPDATE login_codes SET consumed=1 WHERE id=?",(challenge,))
            error(503,"Email delivery unavailable.")
    return {"challenge":challenge,"message":"If the customer account exists, check your email for a code." if REAL_MODE else "Local demo code (no email was sent).",**({} if REAL_MODE else {"demo_code":code})}
@router.post("/platform/otp/verify")
def verify_code(b:CodeVerify):
    from .hardening import rate_limit
    rate_limit("email-verify",b.challenge,5,300)
    result=None
    with db(True) as c:
        r=one(c,"SELECT * FROM login_codes WHERE id=? AND consumed=0 AND expires>? AND attempts<5",(b.challenge,now()))
        if r:
            c.execute("UPDATE login_codes SET attempts=attempts+1 WHERE id=?",(b.challenge,))
            if secrets.compare_digest(r["digest"],digest_code(b.challenge,b.code)):
                u=one(c,"SELECT * FROM users WHERE id=? AND active=1 AND role='customer'",(r["user_id"],))
                if u:
                    c.execute("UPDATE login_codes SET consumed=1 WHERE id=?",(b.challenge,));result=session(c,u)
    if not result:error(401,"Incorrect, expired or used code.")
    return result
