import asyncio, base64, hashlib, hmac, json, os, secrets, time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from fastapi import FastAPI, Depends, HTTPException, Query, WebSocket, WebSocketDisconnect, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .db import *
from . import maps_provider, launch
from .hardening import rate_limit, redis_ready, middleware, metrics_response, enterprise_guard

SECRET=os.environ.get("DEALBASKET_SECRET") or secrets.token_hex(48)
enterprise_guard(SECRET,LAUNCH_MODE,POSTGRES)
BEARER=HTTPBearer(auto_error=False)
ACTIVE=("PLACED","CONFIRMED","PICKING","PACKED","READY","PICKED_UP","OUT_FOR_DELIVERY","ARRIVING")
OFFER="l.visible=1 AND l.stock>0 AND l.mrp>l.price AND l.offer_start<=? AND l.offer_end>? AND (l.offer_kind NOT IN ('BOGO','BUY2GET1') OR (l.offer_kind='BOGO' AND l.pack_units=2 AND 2*l.price=l.mrp) OR (l.offer_kind='BUY2GET1' AND l.pack_units=3 AND 3*l.price=2*l.mrp))"
OFFERS_ONLY=os.getenv("DEALBASKET_CATALOG","full")=="offers" and not REAL_MODE
# Keep the two time parameters compatible with transactional statements.
SELLABLE=OFFER if OFFERS_ONLY else "l.visible=1 AND l.stock>0 AND l.price>0 AND l.price<=l.mrp AND ? IS NOT NULL AND ? IS NOT NULL"
OFFER_KINDS=("PERCENTAGE","FLAT","BOGO","BUY2GET1","QUANTITY","FLASH","CLEARANCE","FESTIVAL","STORE_EXCLUSIVE")
def valid_shape(kind,units,price,mrp):
    return kind in OFFER_KINDS and (kind!="BOGO" or (units==2 and price*2==mrp)) and (kind!="BUY2GET1" or (units==3 and price*3==mrp*2))

PRODUCT_SQL="""SELECT l.*, p.name,p.brand,p.pack,p.description,p.category_id,c.name category,c.icon,
s.name store_name,s.area,s.lat,s.lon,s.fee,s.minimum,s.service_radius,s.open,s.rating,s.verified,ps.active partner_active,pp.image_url,coalesce(sp.shop_group,'general') shop_group, vl.gtin canonical_gtin
FROM listings l JOIN products p ON p.id=l.product_id JOIN categories c ON c.id=p.category_id JOIN stores s ON s.id=l.store_id LEFT JOIN partner_stores ps ON ps.store_id=s.id LEFT JOIN partner_products pp ON pp.product_id=p.id LEFT JOIN store_profiles sp ON sp.store_id=s.id LEFT JOIN v26_catalogue_links vl ON vl.product_id=p.id"""

@asynccontextmanager
async def lifespan(app):
    init()
    if os.getenv("DEALBASKET_ENV")=="production":redis_ready()
    yield
app=FastAPI(title="DealBasket Nearby Marketplace",version="22.0.0",lifespan=lifespan,docs_url=None if os.getenv("DEALBASKET_ENV")=="production" else "/docs",redoc_url=None if os.getenv("DEALBASKET_ENV")=="production" else "/redoc",openapi_url=None if os.getenv("DEALBASKET_ENV")=="production" else "/openapi.json")
app.middleware("http")(middleware)
app.add_middleware(CORSMiddleware,allow_origins=os.getenv("DEALBASKET_ORIGINS","http://localhost:3010,http://127.0.0.1:3010,http://localhost:3000,http://127.0.0.1:3000").split(","),allow_methods=["*"],allow_headers=["*"])
def error(code,msg): raise HTTPException(code,msg)
def encode(data): return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
def decode(data): return base64.urlsafe_b64decode(data+"="*(-len(data)%4))
def issue(user):
    head=encode(b'{"alg":"HS256","typ":"JWT"}')
    body=encode(json.dumps({"sub":user["id"],"iss":"dealbasket","aud":"dealbasket-api","iat":now(),"exp":now()+900},separators=(",",":")).encode())
    sig=encode(hmac.new(SECRET.encode(),f"{head}.{body}".encode(),hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"
def token_user(token):
    try:
        a,b,s=token.split(".")
        if not secrets.compare_digest(s,encode(hmac.new(SECRET.encode(),f"{a}.{b}".encode(),hashlib.sha256).digest())): raise ValueError()
        data=json.loads(decode(b))
        if json.loads(decode(a))!={"alg":"HS256","typ":"JWT"} or data.get("iss")!="dealbasket" or data.get("aud")!="dealbasket-api" or data["exp"]<=now() or data["iat"]>now()+30: raise ValueError()
        with db() as c: u=one(c,"SELECT id,email,name,role,active FROM users WHERE id=?",(data["sub"],))
        if not u or not u["active"]: raise ValueError()
        return u
    except Exception: error(401,"Invalid or expired access token.")
def current(cred:HTTPAuthorizationCredentials=Depends(BEARER)):
    if not cred: error(401,"Please sign in.")
    return token_user(cred.credentials)
def role(*roles):
    def dep(u=Depends(current)):
        if u["role"] not in roles: error(403,"Role not authorized.")
        return u
    return dep
def session(c,u):
    refresh=secrets.token_urlsafe(48)
    c.execute("INSERT INTO refresh_tokens VALUES(?,?,?)",(hashlib.sha256(refresh.encode()).hexdigest(),u["id"],now()+86400*7))
    return {"access_token":issue(u),"refresh_token":refresh,"user":{k:u[k] for k in ("id","name","email","role")}}
class Login(BaseModel):
    email:str=Field(min_length=3,max_length=150)
    password:str=Field(min_length=8,max_length=128)
class Register(Login):
    name:str=Field(min_length=2,max_length=80)
class Refresh(BaseModel):
    refresh_token:str=Field(min_length=20,max_length=300)
attempts=defaultdict(deque)
@app.get("/api/health")
def health():
    from .integrations import integration_status
    with db() as c: c.execute("SELECT 1")
    return {"status":"healthy","mode":STORE_MODE,"database":"PostgreSQL/PostGIS" if POSTGRES else "SQLite","payments":"COD only" if LAUNCH_MODE else "simulated","maps_configured":maps_provider.enabled(),"catalog":"offers" if OFFERS_ONLY else "full","ui_version":"v20-public-candidate","source_release":"26.0.0-dev","candidate_release":"31.0.0-candidate","launch_mode":LAUNCH_MODE,"redis_configured":bool(os.getenv("DEALBASKET_REDIS_URL")),"payment_sandbox_configured":bool(os.getenv("DEALBASKET_RAZORPAY_TEST_KEY","").startswith("rzp_test_") and os.getenv("DEALBASKET_RAZORPAY_TEST_SECRET") and os.getenv("DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET") and os.getenv("DEALBASKET_ENV")!="production"),**integration_status()}
@app.post("/api/auth/login")
def login(body:Login,request:Request):
    key=(request.client.host if request.client else "local",body.email.lower())
    rate_limit("login",key,10,60)
    rate_limit("login-account",body.email.strip().lower(),20,60)
    rate_limit("login-ip",key[0],60,60)
    with db(True) as c:
        u=one(c,"SELECT * FROM users WHERE email=?",(body.email.strip().lower(),))
        if not u or not u["active"] or not check_password(body.password,u["password"]): error(401,"Invalid email or password.")
        if not u["password"].startswith("600000:"):
            c.execute("UPDATE users SET password=? WHERE id=?",(password_hash(body.password),u["id"]))
        return session(c,u)
@app.post("/api/auth/register",status_code=201)
def register(body:Register,request:Request):
    rate_limit("register-ip",request.client.host if request.client else "local",10,3600)
    email=body.email.strip().lower()
    if "@" not in email: error(422,"Enter a valid email.")
    with db(True) as c:
        if one(c,"SELECT id FROM users WHERE email=?",(email,)): error(409,"Email already registered.")
        u={"id":uid("c"),"name":body.name,"email":email,"role":"customer"}
        c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(u["id"],email,body.name,"customer",password_hash(body.password)))
        return session(c,u)
@app.post("/api/auth/refresh")
def refresh(body:Refresh):
    digest=hashlib.sha256(body.refresh_token.encode()).hexdigest()
    with db(True) as c:
        u=one(c,"SELECT u.* FROM refresh_tokens r JOIN users u ON u.id=r.user_id WHERE token_hash=? AND expires>? AND active=1",(digest,now()))
        if not u: error(401,"Refresh expired.")
        c.execute("DELETE FROM refresh_tokens WHERE token_hash=?",(digest,))
        return session(c,u)
@app.post("/api/auth/logout")
def logout(body:Refresh):
    with db(True) as c: c.execute("DELETE FROM refresh_tokens WHERE token_hash=?",(hashlib.sha256(body.refresh_token.encode()).hexdigest(),))
    return {"ok":True}
@app.get("/api/me")
def me(u=Depends(current)): return u
class Address(BaseModel):
    label:str=Field(min_length=1,max_length=40)
    address:str=Field(min_length=4,max_length=300)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
@app.get("/api/addresses")
def addresses(u=Depends(role("customer"))):
    with db() as c: return many(c,"SELECT * FROM addresses WHERE user_id=?",(u["id"],))
@app.post("/api/addresses")
def save_address(body:Address,u=Depends(role("customer"))):
    with db(True) as c:
        aid=uid("a")
        c.execute("INSERT INTO addresses VALUES(?,?,?,?,?,?)",(aid,u["id"],body.label,body.address,body.lat,body.lon))
        return {"id":aid,**body.model_dump()}
@app.get("/api/categories")
def categories():
    with db() as c: return many(c,"SELECT * FROM categories")
def serviceable(p,lat,lon,radius=15,launch_allowed=None):
    # Absolute platform cap plus the store's delivery coverage and user's chosen radius.
    if LAUNCH_MODE:
        sid=p.get("store_id") or p["id"]
        if launch_allowed is None:
            with db() as c: allowed=launch.shop_ok(c,sid,lat,lon)
        else: allowed=sid in launch_allowed
        if not allowed:return False
    return bool(p["open"] and p["verified"] and (not REAL_MODE or p.get("partner_active")==1) and distance(lat,lon,p["lat"],p["lon"])<=min(15,radius,p["service_radius"]))
def quote(p,at=None):
    # Expired/invalid promotions revert to MRP, not a stale promotional price.
    if "mrp" in p and "price" in p:
        active=p["price"]<p["mrp"] and p["offer_start"]<=(now() if at is None else at)<p["offer_end"] and valid_shape(p["offer_kind"],p["pack_units"],p["price"],p["mrp"])
        p["on_offer"]=bool(active)
        if not active and not OFFERS_ONLY: p["price"]=p["mrp"]
        p["discount_pct"]=round((p["mrp"]-p["price"])*100/p["mrp"],2)
        p["savings_paise"]=p["mrp"]-p["price"]
    return p
def locate(p,lat,lon,at=None):
    quote(p,at)
    p["distance"]=round(distance(lat,lon,p["lat"],p["lon"]),2)
    p["eta"]=None if LAUNCH_MODE else int(15+p["distance"]*4)
    if "rating" in p: p["rating"]=max(0,min(5,p["rating"]))
    return p
@app.get("/api/stores")
def stores(lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=0.1,le=15)):
    with db() as c:
        rows=many(c,"SELECT s.id,s.name,s.area,s.lat,s.lon,s.service_radius,s.fee,s.minimum,s.rating,s.reviews,s.open,s.verified,ps.active partner_active,ps.place_id,coalesce(sp.shop_group,'general') shop_group, (SELECT count(*) FROM listings l WHERE l.store_id=s.id AND "+OFFER+") offers, (SELECT count(*) FROM listings l WHERE l.store_id=s.id AND "+SELLABLE+") available FROM stores s LEFT JOIN partner_stores ps ON ps.store_id=s.id LEFT JOIN store_profiles sp ON sp.store_id=s.id WHERE s.verified=1 AND s.open=1",(now(),now(),now(),now()))
    return sorted([p for p in (locate(p,lat,lon) for p in rows) if serviceable(p,lat,lon,radius) and p["available"]>0],key=lambda p:p["distance"])
class NearbyRequest(BaseModel):
    shop_type:str=Field(default="all",min_length=1,max_length=30)
    scan:bool=False
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    radius:float=Field(default=5,ge=.1,le=15)
class GeocodeRequest(BaseModel):
    address:str|None=Field(default=None,min_length=3,max_length=300)
    lat:float|None=Field(default=None,ge=-90,le=90)
    lon:float|None=Field(default=None,ge=-180,le=180)
# Prototype protection against accidental repeated billable calls; production needs distributed quotas.
maps_attempts=defaultdict(deque)
def maps_quota(request,units=1):
    client=request.client.host if request.client else "local"
    rate_limit("maps",client,30,60,units)
@app.post("/api/location/resolve")
def resolve_location(body:GeocodeRequest,request:Request):
    if not body.address and (body.lat is None or body.lon is None): error(422,"Supply an address or coordinates.")
    maps_quota(request)
    try: return {"results":maps_provider.geocode(body.address,body.lat,body.lon),"attribution":"Google Maps"}
    except maps_provider.MapsUnavailable as exc: error(503,str(exc))
@app.get("/api/location/shop-types")
def shop_types():
    return {"groups":[{"id":k,"label":v[0]} for k,v in maps_provider.SHOP_GROUPS.items()],"scan_requests":len(maps_provider.SHOP_GROUPS)}

@app.post("/api/location/shops")
@app.post("/api/location/supermarkets") # backward-compatible alias
def real_nearby(body:NearbyRequest,request:Request):
    if body.shop_type not in maps_provider.RETAIL_TYPES:error(422,"Unsupported shop type.")
    if body.scan and body.shop_type!="all":error(422,"Expanded scan is only for all shops.")
    queries=list(maps_provider.SHOP_GROUPS) if body.scan else [body.shop_type]
    maps_quota(request,len(queries))
    found={}
    failures=[]
    if body.scan:
        from concurrent.futures import ThreadPoolExecutor
        def fetch_group(group):
            try:return group,maps_provider.nearby(body.lat,body.lon,body.radius,group),None
            except maps_provider.MapsUnavailable as exc:return group,[],str(exc)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results=list(pool.map(fetch_group,queries))
    else:
        try:results=[(body.shop_type,maps_provider.nearby(body.lat,body.lon,body.radius,body.shop_type),None)]
        except maps_provider.MapsUnavailable as exc:error(503,str(exc))
    partners=stores(body.lat,body.lon,body.radius) if REAL_MODE else []
    by_place={s["place_id"]:s for s in partners if s.get("place_id")}
    for group,places,failed in results:
        if failed:failures.append(group);continue
        for item in places:
            pid=item.get("id")
            if not pid or item.get("businessStatus")=="CLOSED_PERMANENTLY":continue
            coords=item.get("location",{});lat,lon=coords.get("latitude"),coords.get("longitude")
            if lat is None or lon is None:continue
            km=distance(body.lat,body.lon,lat,lon)
            if km>body.radius:continue
            match=by_place.get(pid)
            closed=item.get("businessStatus")=="CLOSED_TEMPORARILY"
            primary=item.get("primaryType","store")
            label=maps_provider.shop_group(primary,item.get("types",[]))
            if pid in found:
                # Deduplicate provider place ID across groups.
                if group!="all" and group not in found[pid]["groups"]:found[pid]["groups"].append(group)
                continue
            found[pid]={"place_id":pid,"name":item.get("displayName",{}).get("text","Shop"),"address":item.get("formattedAddress",""),
              "distance":round(km,2),"lat":lat,"lon":lon,"shop_type":primary,"shop_group":label,"groups":[group] if group!="all" else [label],
              "business_status":item.get("businessStatus","UNKNOWN"),"partner_store_id":match["id"] if match else None,
              "orderable":bool(match and not closed),"attributions":item.get("attributions",[])}
    if len(failures)==len(queries):error(503,"No category returned results successfully. Check the Maps key, billing and APIs.")
    return {"stores":sorted(found.values(),key=lambda p:p["distance"]),"attribution":"Google Maps","max_results":20*len(queries),"request_count":len(queries),"failed_categories":failures,"shop_type":body.shop_type,"scan":body.scan}
def pack_key(row):
    # Verified GTIN takes precedence over the retailer text; bundle quantity stays distinct.
    if row.get("canonical_gtin"):
        return ("gtin",row["canonical_gtin"],int(row.get("pack_units") or 1))
    # Retailer SKUs are store-local. Never compare dissimilar brands, sizes or bundle counts.
    return tuple(" ".join(str(row.get(k,"")).casefold().split()) for k in ("name","brand","pack"))+(int(row.get("pack_units") or 1),)
def price_order(p):
    return (p["price"],p["distance"],p["id"])
def catalog_rows(lat,lon,radius,scope="all"):
    at=now()
    sql=PRODUCT_SQL+" WHERE "+SELLABLE+" AND s.verified=1 AND s.open=1"
    if scope=="supermarkets":sql+=" AND sp.shop_group='groceries'"
    params=(at,at)
    if POSTGRES:
        from .postgres import geo_predicate
        sql+=geo_predicate()
        params+=(lon,lat,radius*1000+20)
    with db() as c: rows=many(c,sql,params)
    allowed=None
    if LAUNCH_MODE:
        with db() as c: allowed={sid for sid in {p["store_id"] for p in rows} if launch.shop_ok(c,sid,lat,lon)}
    rows=[locate(p,lat,lon,at) for p in rows if serviceable(p,lat,lon,radius,allowed)]
    groups=defaultdict(dict)
    for p in rows:
        key=pack_key(p); old=groups[key].get(p["store_id"])
        if old is None or price_order(p)<price_order(old):groups[key][p["store_id"]]=p
    summary={}
    for key,per_store in groups.items():
        prices=[p["price"] for p in per_store.values()]
        summary[key]=(min(prices),max(prices),len(prices))
    for p in rows:
        lo,hi,n=summary[pack_key(p)]
        p.update(matched_store_count=n,lowest_price=lo,highest_price=hi,
            is_lowest_price=n>=2 and p["price"]==lo,
            cheaper_elsewhere_paise=max(0,p["price"]-lo),
            savings_vs_highest_paise=max(0,hi-p["price"]),comparison_scope=scope)
    return rows
def lowest_per_pack(rows):
    best={}
    for row in rows:
        key=pack_key(row)
        if key not in best or price_order(row)<price_order(best[key]):best[key]=row
    return list(best.values())
def sorted_products(rows,sort_by):
    orders={
        "name":lambda p:(p["name"].casefold(),p["price"],p["distance"],p["id"]),
        "price_asc":price_order,
        "price_desc":lambda p:(-p["price"],p["distance"],p["id"]),
        "discount":lambda p:(-p["discount_pct"],-p["savings_paise"],p["price"],p["id"]),
        "savings":lambda p:(-p["savings_paise"],-p["discount_pct"],p["price"],p["id"]),
        "distance":lambda p:(p["distance"],p["price"],p["id"]),
        "comparison_savings":lambda p:(-p["savings_vs_highest_paise"],p["price"],p["id"]),
    }
    return sorted(rows,key=orders[sort_by])

@app.get("/api/products")
def products(q:str="",store_id:str="",category:int=0,kind:str="",price_filter:Literal["all","offers","regular"]="all",
             sort_by:Literal["name","price_asc","price_desc","discount","savings","distance","comparison_savings"]="name",
             scope:Literal["all","supermarkets"]="all",lowest_only:bool=False,
             lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=0.1,le=15),
             limit:int=Query(80,ge=1,le=500),offset:int=Query(0,ge=0)):
    if kind and kind not in OFFER_KINDS:error(422,"Unknown promotion type.")
    rows=catalog_rows(lat,lon,radius,scope)
    q=" ".join(q.casefold().split())
    out=[p for p in rows if (not q or q in " ".join(p["name"].casefold().split()) or q in " ".join(p["brand"].casefold().split()))
         and (not store_id or p["store_id"]==store_id) and (not category or p["category_id"]==category)
         and (not kind or (p["offer_kind"]==kind and p["on_offer"]))
         and (price_filter=="all" or (price_filter=="offers" and p["on_offer"]) or (price_filter=="regular" and not p["on_offer"]))]
    if lowest_only:out=lowest_per_pack([p for p in out if p["is_lowest_price"]])
    return sorted_products(out,sort_by)[offset:offset+limit]

@app.get("/api/catalog/savings")
def catalog_savings(lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),
                    radius:float=Query(5,ge=.1,le=15),scope:Literal["all","supermarkets"]="supermarkets",limit:int=Query(12,ge=1,le=40)):
    rows=catalog_rows(lat,lon,radius,scope)
    lowest=lowest_per_pack([r for r in rows if r["is_lowest_price"]])
    active=[r for r in rows if r["on_offer"]]
    # Lowest effective price among active listings for each exact variant. Full offer results remain browsable.
    offers=lowest_per_pack(active)
    return {"scope":scope,"store_count":len({r["store_id"] for r in rows}),
            "compared_count":len(lowest),"offer_count":len(active),
            "lowest":sorted_products(lowest,"comparison_savings")[:limit],
            "offers":sorted_products(offers,"discount")[:limit]}

@app.get("/api/catalog/sections")
def catalog_sections(store_id:str="",lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(5,ge=.1,le=15),per_section:int=Query(10,ge=1,le=20)):
    rows=catalog_rows(lat,lon,radius)
    groups=defaultdict(list)
    for row in rows:
        if not store_id or row["store_id"]==store_id:groups[row["category_id"]].append(row)
    result=[]
    for cat,items in groups.items():
        # Preserve a diverse department preview. Within the exact product/pack, always choose the cheapest listing.
        best=lowest_per_pack(items)
        buckets={}
        for row in sorted(best,key=lambda a:(a["price"],a["distance"],a["name"],a["id"])):
            key=(row["name"].casefold(),row["brand"].casefold())
            if key not in buckets:buckets[key]=row
        preview=list(buckets.values())[:per_section]
        if preview:result.append({"id":cat,"name":preview[0]["category"],"items":preview,"total":len(items)})
    result.sort(key=lambda x:(0 if any(k in x["name"].lower() for k in ("fruit","vegetable","dairy","milk")) else 1,x["id"]))
    return result

@app.get("/api/products/{listing_id}")
def product(listing_id:str,lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=0.1,le=15),scope:Literal["all","supermarkets"]="all"):
    rows=catalog_rows(lat,lon,radius,scope)
    p=next((r for r in rows if r["id"]==listing_id),None)
    if not p:error(404,"Product no longer available nearby.")
    # Different partner-local product IDs can represent the same named brand and pack.
    comparable={}
    for row in rows:
        if pack_key(row)==pack_key(p):
            old=comparable.get(row["store_id"])
            if old is None or price_order(row)<price_order(old):comparable[row["store_id"]]=row
    return {"item":p,"comparison":sorted(comparable.values(),key=price_order),"match_basis":"Normalized product name, brand, declared pack and bundle count","scope":scope}
def cart_rows(c,user):
    return many(c,PRODUCT_SQL+" JOIN cart_items ci ON ci.listing_id=l.id WHERE ci.user_id=?",(user,)) # quantity added separately below
def carts(c,user):
    rows=many(c,PRODUCT_SQL.replace("SELECT l.*,","SELECT ci.quantity,l.*,",1)+" JOIN cart_items ci ON ci.listing_id=l.id WHERE ci.user_id=?",(user,))
    grouped={}
    for x in rows:
        s=grouped.setdefault(x["store_id"],{"store_id":x["store_id"],"store_name":x["store_name"],"fee":x["fee"],"minimum":x["minimum"],"subtotal":0,"discount":0,"items":[]})
        quote(x)
        x["eligible"]=bool(x["visible"] and x["verified"] and x["open"] and (not REAL_MODE or x.get("partner_active")==1) and x["stock"]>=x["quantity"] and 0<x["price"]<=x["mrp"] and (not OFFERS_ONLY or x["on_offer"]))
        if LAUNCH_MODE:
            meta=one(c,"SELECT enabled,stock_updated FROM launch_stores WHERE store_id=?",(x["store_id"],))
            x["eligible"]=bool(x["eligible"] and meta and meta["enabled"] and meta["stock_updated"]>=now()-launch.STOCK_TTL)
        s["items"].append(x);s["subtotal"]+=x["quantity"]*x["price"];s["discount"]+=x["quantity"]*(x["mrp"]-x["price"])
    for s in grouped.values(): s["total"]=s["subtotal"]+s["fee"]
    return list(grouped.values())
class Quantity(BaseModel): quantity:int=Field(ge=0,le=99)
@app.get("/api/cart")
def get_cart(u=Depends(role("customer"))):
    with db() as c: return carts(c,u["id"])
@app.put("/api/cart/{listing_id}")
def cart_update(listing_id:str,body:Quantity,lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=.1,le=15),u=Depends(role("customer"))):
    with db(True) as c:
        if body.quantity==0: c.execute("DELETE FROM cart_items WHERE user_id=? AND listing_id=?",(u["id"],listing_id))
        else:
            l=one(c,PRODUCT_SQL+" WHERE "+SELLABLE+" AND s.open=1 AND s.verified=1 AND l.id=?",(now(),now(),listing_id))
            if not l or body.quantity>l["stock"]: error(409,"Product or requested stock unavailable.")
            if not serviceable(l,lat,lon,radius): error(409,"This supermarket cannot deliver within your selected location and radius.")
            c.execute("INSERT INTO cart_items VALUES(?,?,?) ON CONFLICT(user_id,listing_id) DO UPDATE SET quantity=excluded.quantity",(u["id"],listing_id,body.quantity))
        return carts(c,u["id"])
@app.get("/api/wishlist")
def wishlist(lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=.1,le=15),u=Depends(role("customer"))):
    with db() as c:
        rows=many(c,PRODUCT_SQL+" JOIN wishlists w ON w.listing_id=l.id WHERE w.user_id=? AND "+SELLABLE+" AND s.open=1 AND s.verified=1 ORDER BY w.created DESC",(u["id"],now(),now()))
        return [locate(x,lat,lon) for x in rows if serviceable(x,lat,lon,radius)]
@app.put("/api/wishlist/{listing_id}")
def wish_add(listing_id:str,lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=.1,le=15),u=Depends(role("customer"))):
    with db(True) as c:
        l=one(c,PRODUCT_SQL+" WHERE "+SELLABLE+" AND s.open=1 AND s.verified=1 AND l.id=?",(now(),now(),listing_id))
        if not l or not serviceable(l,lat,lon,radius): error(404,"Offer unavailable nearby.")
        c.execute("INSERT OR IGNORE INTO wishlists VALUES(?,?,?)",(u["id"],listing_id,now()))
        return {"ok":True}
@app.delete("/api/wishlist/{listing_id}")
def wish_delete(listing_id:str,u=Depends(role("customer"))):
    with db(True) as c:
        c.execute("DELETE FROM wishlists WHERE user_id=? AND listing_id=?",(u["id"],listing_id))
        return {"ok":True}
class Destination(Address):
    store_id:str
    slot:str=Field(default="ASAP",max_length=80)
    substitution:bool=False
    radius:float=Field(default=15,ge=.1,le=15)
class Checkout(BaseModel):
    stores:list[Destination]=Field(min_length=1,max_length=20)
    method:Literal["SIMULATED","COD"]="SIMULATED"
    idempotency_key:str=Field(min_length=8,max_length=100)
    quote_id:str=Field(default="",max_length=100)
def order_view(c,oid):
    o=one(c,"SELECT o.*,s.name store_name,s.lat pickup_lat,s.lon pickup_lon,u.name rider_name FROM orders o JOIN stores s ON s.id=o.store_id LEFT JOIN users u ON u.id=o.rider_id WHERE o.id=?",(oid,))
    if not o: error(404,"Order not found.")
    o["items"]=many(c,"SELECT * FROM order_items WHERE order_id=?",(oid,))
    o["history"]=many(c,"SELECT status,created FROM order_history WHERE order_id=? ORDER BY id",(oid,))
    o["tracking"]=one(c,"SELECT * FROM tracking WHERE order_id=?",(oid,))
    o["refund"]=one(c,"SELECT * FROM refunds WHERE order_id=?",(oid,))
    o["return_request"]=one(c,"SELECT * FROM return_requests WHERE order_id=?",(oid,))
    o["payment_method"]=one(c,"SELECT payment_method FROM parent_orders WHERE id=?",(o["parent_id"],))["payment_method"]
    o["cod_collection"]=one(c,"SELECT amount,created FROM cod_collections WHERE order_id=?",(oid,))
    o["launch_estimate"]=one(c,"SELECT * FROM launch_order_meta WHERE order_id=?",(oid,))
    o["tracking_source"]=(one(c,"SELECT source FROM tracking_sources WHERE order_id=?",(oid,)) or {"source":"UNVERIFIED"})["source"]
    return o
def redact(o,u):
    if u["role"]!="customer": o.pop("otp",None)
    if u["role"]=="delivery":
        o.pop("return_request",None);o.pop("refund",None)
    return o
def assign(c,lat,lon):
    rows=many(c,"SELECT r.*, (SELECT count(*) FROM orders o WHERE o.rider_id=r.user_id AND o.status NOT IN ('DELIVERED','CANCELLED')) workload FROM rider_state r JOIN users u ON u.id=r.user_id WHERE r.available=1 AND u.active=1 AND u.role='delivery'")
    rows=[r for r in rows if r["workload"]<3 and distance(lat,lon,r["lat"],r["lon"])<=15]
    return min(rows,key=lambda r:distance(lat,lon,r["lat"],r["lon"])+4*r["workload"])["user_id"] if rows else None
def selected_carts(c,user_id,destination):
    grouped={s["store_id"]:s for s in carts(c,user_id)}
    selected=[]
    for sid,dest in destination.items():
        s=grouped.get(sid)
        if not s: error(409,"Selected cart is empty.")
        if any(not x["eligible"] for x in s["items"]): error(409,"An item is no longer available. Review your cart.")
        st=one(c,"SELECT s.*,ps.active partner_active FROM stores s LEFT JOIN partner_stores ps ON ps.store_id=s.id WHERE s.id=?",(sid,))
        km=distance(dest.lat,dest.lon,st["lat"],st["lon"])
        if not serviceable(st,dest.lat,dest.lon,dest.radius,{sid} if LAUNCH_MODE and launch.shop_ok(c,sid,dest.lat,dest.lon) else (set() if LAUNCH_MODE else None)): error(409,st["name"]+" cannot deliver to that address within the selected radius.")
        if s["subtotal"]<st["minimum"]: error(409,st["name"]+" minimum order not met.")
        selected.append((s,dest,st,km))
    return selected
class QuoteRequest(BaseModel):
    stores:list[Destination]=Field(min_length=1,max_length=3)
quote_attempts=defaultdict(deque)
@app.post("/api/launch/quote")
def launch_quote(body:QuoteRequest,u=Depends(role("customer"))):
    if not LAUNCH_MODE:error(409,"Launch mode is disabled.")
    rate_limit("route-quote",u["id"],3,60)
    destinations={d.store_id:d for d in body.stores}
    if len(destinations)!=len(body.stores):error(422,"Duplicate store.")
    with db() as c:
        selected=selected_carts(c,u["id"],destinations)
        plans=launch.candidates(c,selected)
        fingerprint=launch.fingerprint(selected)
    launch.route_plans(plans)
    quote_id=uid("quote");expires=now()+launch.QUOTE_TTL
    with db(True) as c:
        c.execute("DELETE FROM launch_quotes WHERE expires<?",(now(),))
        c.execute("INSERT INTO launch_quotes VALUES(?,?,?,?)",(quote_id,u["id"],json.dumps({"plans":plans,"fingerprint":fingerprint}),expires))
    return {"quote_id":quote_id,"expires":expires,"total":sum(p["total"] for p in plans),"stores":[{"store_id":p["store_id"],"store_name":p["store_name"],"eta_minutes":p["eta"],"total":p["total"]} for p in plans],"estimate_only":True}
@app.post("/api/checkout")
def checkout(body:Checkout,u=Depends(role("customer"))):
    destination={d.store_id:d for d in body.stores}
    if len(destination)!=len(body.stores): error(422,"Duplicate selected store.")
    request_hash=hashlib.sha256(json.dumps({"method":body.method,"stores":[destination[k].model_dump(exclude={"radius"}) for k in sorted(destination)]},sort_keys=True).encode()).hexdigest()
    with db(True) as c:
        existing=one(c,"SELECT * FROM parent_orders WHERE user_id=? AND idem=?",(u["id"],body.idempotency_key))
        if existing:
            if existing["request_hash"]!=request_hash: error(409,"Idempotency key reused with different checkout parameters.")
            return {"parent":existing,"orders":[order_view(c,o["id"]) for o in many(c,"SELECT id FROM orders WHERE parent_id=?",(existing["id"],))],"replayed":True}
        if LAUNCH_MODE and (body.method!="COD" or len(destination)>launch.MAX_STORES):error(409,"Launch checkout supports cash on delivery and at most three stores.")
        selected=selected_carts(c,u["id"],destination)
        plans=launch.verify_quote(c,u["id"],body.quote_id,selected) if LAUNCH_MODE else {}
        parent=uid("DB").upper()
        total=sum(s["total"] for s,_,_,_ in selected)
        c.execute("INSERT INTO parent_orders VALUES(?,?,?,?,?,?,?)",(parent,u["id"],total,body.method,now(),body.idempotency_key,request_hash))
        c.execute("INSERT INTO payments VALUES(?,?,?,?,?)",(uid("pay"),parent,total,"CAPTURED" if body.method=="SIMULATED" else "COD_PENDING",0))
        ids=[]
        for index,(s,d,st,km) in enumerate(selected):
            oid=parent+"-"+chr(65+index); rider=plans[st["id"]]["rider_id"] if LAUNCH_MODE else assign(c,st["lat"],st["lon"])
            eta=plans[st["id"]]["eta"] if LAUNCH_MODE else max(20,int(15+km*4))
            c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(oid,parent,st["id"],u["id"],rider,"PLACED",s["subtotal"],s["fee"],s["total"],s["discount"],d.address,d.lat,d.lon,d.slot,int(d.substitution),eta,f"{secrets.randbelow(1000000):06}",now()))
            for x in s["items"]:
                result=c.execute("UPDATE listings AS l SET stock=stock-? WHERE id=? AND stock>=? AND "+SELLABLE+"",(x["quantity"],x["id"],x["quantity"],now(),now()))
                if result.rowcount!=1: error(409,"Stock or offer changed; checkout rolled back.")
                c.execute("INSERT INTO order_items VALUES(?,?,?,?,?,?,?)",(oid,x["id"],x["name"],x["pack"],x["quantity"],x["price"],x["mrp"]))
                c.execute("DELETE FROM cart_items WHERE user_id=? AND listing_id=?",(u["id"],x["id"]))
            if LAUNCH_MODE:
                terms=one(c,"SELECT * FROM merchant_terms WHERE store_id=? AND accepted=1",(st["id"],))
                if not terms:error(409,"Merchant agreement required.")
                # Integer paise. Commission is on merchandise subtotal only; delivery is separate.
                commission=(s["subtotal"]*terms["commission_bps"]+5000)//10000
                c.execute("INSERT INTO merchant_ledger(order_id,store_id,agreement_ref,commission_bps,merchandise,commission,merchant_due,delivery_fee) VALUES(?,?,?,?,?,?,?,?)",(oid,st["id"],terms["agreement_ref"],terms["commission_bps"],s["subtotal"],commission,s["subtotal"]-commission,s["fee"]))
                launch.stock_revision(c,st["id"])
                c.execute("INSERT INTO launch_order_meta VALUES(?,?,?)",(oid,eta,now()))
            history(c,oid,"PLACED",u["id"])
            if rider and not LAUNCH_MODE: c.execute("INSERT INTO tracking VALUES(?,?,?,?)",(oid,st["lat"],st["lon"],now()))
            audit(c,u["id"],"checkout",oid);ids.append(oid)
        return {"parent":one(c,"SELECT * FROM parent_orders WHERE id=?",(parent,)),"orders":[order_view(c,i) for i in ids],"replayed":False}
def accessible(c,u,oid):
    o=order_view(c,oid)
    if u["role"]=="customer" and o["user_id"]==u["id"]: return o
    if u["role"]=="delivery" and o["rider_id"]==u["id"]: return o
    if u["role"]=="vendor" and one(c,"SELECT id FROM stores WHERE id=? AND vendor_id=?",(o["store_id"],u["id"])): return o
    if u["role"]=="admin": return o
    error(404,"Order not found.")
def scoped_orders(c,u):
    if u["role"]=="customer": rows=many(c,"SELECT id FROM orders WHERE user_id=? ORDER BY created DESC",(u["id"],))
    elif u["role"]=="vendor": rows=many(c,"SELECT o.id FROM orders o JOIN stores s ON s.id=o.store_id WHERE s.vendor_id=? ORDER BY o.created DESC",(u["id"],))
    elif u["role"]=="delivery": rows=many(c,"SELECT id FROM orders WHERE rider_id=? ORDER BY created DESC",(u["id"],))
    else: rows=many(c,"SELECT id FROM orders ORDER BY created DESC LIMIT 300")
    return [redact(order_view(c,r["id"]),u) for r in rows]
@app.get("/api/orders")
def orders(u=Depends(current)):
    with db() as c: return scoped_orders(c,u)
@app.get("/api/orders/{oid}")
def get_order(oid:str,u=Depends(current)):
    with db() as c: return redact(accessible(c,u,oid),u)
@app.post("/api/orders/{oid}/reorder")
def reorder(oid:str,lat:float=Query(17.4401,ge=-90,le=90),lon:float=Query(78.3489,ge=-180,le=180),radius:float=Query(15,ge=.1,le=15),u=Depends(role("customer"))):
    with db(True) as c:
        o=accessible(c,u,oid)
        for item in o["items"]:
            lid=item["listing_id"]
            current_qty=one(c,"SELECT quantity FROM cart_items WHERE user_id=? AND listing_id=?",(u["id"],lid))
            qty=item["quantity"]+(current_qty["quantity"] if current_qty else 0)
            l=one(c,PRODUCT_SQL+" WHERE "+SELLABLE+" AND s.open=1 AND s.verified=1 AND l.id=?",(now(),now(),lid))
            if not l or qty>min(99,l["stock"]) or not serviceable(l,lat,lon,radius): error(409,"Reorder unavailable nearby: "+item["name"]+". No items added.")
            c.execute("INSERT INTO cart_items VALUES(?,?,?) ON CONFLICT(user_id,listing_id) DO UPDATE SET quantity=excluded.quantity",(u["id"],lid,qty))
        audit(c,u["id"],"reorder",oid)
        return carts(c,u["id"])
@app.get("/api/orders/{oid}/invoice")
def invoice(oid:str,u=Depends(current)):
    from fastapi.responses import PlainTextResponse
    with db() as c:
        o=accessible(c,u,oid)
        lines=["DealBasket — COD order summary" if o["launch_estimate"] else "DealBasket — DEMO INVOICE",oid,o["store_name"],"Not a tax invoice or proof of payment." if o["launch_estimate"] else "No real payment or tax invoice.",*["%s x %s @ INR %.2f"%(x["quantity"],x["name"],x["price"]/100) for x in o["items"]],f"Delivery INR {o['delivery_fee']/100:.2f}",f"Total INR {o['total']/100:.2f}",f"Status {o['status']}"]
        return PlainTextResponse("\n".join(lines),headers={"Content-Disposition":f'attachment; filename="{oid}.txt"'})
def reconcile_cod(c,parent):
    if not LAUNCH_MODE:return
    pending=one(c,"SELECT count(*) n FROM orders WHERE parent_id=? AND status NOT IN ('DELIVERED','CANCELLED')",(parent,))["n"]
    if not pending:
        received=one(c,"SELECT coalesce(sum(cc.amount),0) amount FROM cod_collections cc JOIN orders o ON o.id=cc.order_id WHERE o.parent_id=?",(parent,))["amount"]
        c.execute("UPDATE payments SET status=? WHERE parent_id=?",("COD_RECORDED" if received else "COD_CANCELLED",parent))
def cancel_order(c,o,u):
    if o["status"]=="CANCELLED": return
    if o["status"] not in ("PLACED","CONFIRMED","PICKING","PACKED","READY"): error(409,"Cannot cancel after pickup.")
    if LAUNCH_MODE:launch.stock_revision(c,o["store_id"])
    for line in o["items"]: c.execute("UPDATE listings SET stock=stock+? WHERE id=?",(line["quantity"],line["listing_id"]))
    c.execute("UPDATE orders SET status='CANCELLED' WHERE id=?",(o["id"],))
    pay=one(c,"SELECT * FROM payments WHERE parent_id=?",(o["parent_id"],))
    status="NOT_CHARGED" if o["payment_method"]=="COD" else "SIMULATED_REFUNDED"
    if status=="SIMULATED_REFUNDED":
        c.execute("UPDATE payments SET refunded=refunded+? WHERE parent_id=?",(o["total"],o["parent_id"]))
    c.execute("INSERT INTO refunds VALUES(?,?,?,?,?)",(uid("refund"),o["id"],o["total"] if status=="SIMULATED_REFUNDED" else 0,status,now()))
    reconcile_cod(c,o["parent_id"])
    history(c,o["id"],"CANCELLED",u["id"]);audit(c,u["id"],"cancel",o["id"])
@app.post("/api/orders/{oid}/cancel")
def cancel(oid:str,u=Depends(role("customer","vendor","admin"))):
    with db(True) as c:
        o=accessible(c,u,oid);cancel_order(c,o,u)
        return redact(order_view(c,oid),u)
class Status(BaseModel):
    status:str; otp:str=""; cod_received:bool=False
status_attempts=defaultdict(deque)
@app.post("/api/orders/{oid}/status")
def status(oid:str,body:Status,u=Depends(role("vendor","delivery","admin"))):
    transitions={"PLACED":"CONFIRMED","CONFIRMED":"PICKING","PICKING":"PACKED","PACKED":"READY","READY":"PICKED_UP","PICKED_UP":"OUT_FOR_DELIVERY","OUT_FOR_DELIVERY":"ARRIVING","ARRIVING":"DELIVERED"}
    with db(True) as c:
        o=accessible(c,u,oid)
        if transitions.get(o["status"])!=body.status: error(409,"Invalid status transition.")
        if u["role"]=="vendor" and body.status not in ("CONFIRMED","PICKING","PACKED","READY"): error(403,"Delivery status reserved for riders.")
        if u["role"]=="delivery" and body.status not in ("PICKED_UP","OUT_FOR_DELIVERY","ARRIVING","DELIVERED"): error(403,"Store must prepare order.")
        if LAUNCH_MODE and body.status in ("PICKED_UP","OUT_FOR_DELIVERY","ARRIVING","DELIVERED") and u["role"]!="delivery":error(403,"Only assigned riders may report delivery progress.")
        if LAUNCH_MODE and body.status=="PICKED_UP":
            from .v15_commerce import require_acceptance
            require_acceptance(c,oid,u["id"])
        if body.status=="DELIVERED":
            rate_limit("delivery-otp",(u["id"],oid),5,300)
            if not secrets.compare_digest(o["otp"],body.otp):error(422,"Incorrect delivery OTP.")
            if LAUNCH_MODE and u["role"]!="delivery":error(403,"Only the assigned rider can confirm a launch delivery.")
            if o["payment_method"]=="COD":
                if not body.cod_received:error(422,"Confirm cash was actually collected before marking delivered.")
                c.execute("INSERT INTO cod_collections VALUES(?,?,?,?)",(oid,o["total"],u["id"],now()))
        c.execute("UPDATE orders SET status=? WHERE id=?",(body.status,oid));history(c,oid,body.status,u["id"]);audit(c,u["id"],"status:"+body.status,oid)
        if body.status=="DELIVERED":reconcile_cod(c,o["parent_id"])
        return redact(order_view(c,oid),u)
class GPS(BaseModel):
    lat:float=Field(ge=-90,le=90);lon:float=Field(ge=-180,le=180)
@app.post("/api/orders/{oid}/gps")
def gps(oid:str,body:GPS,u=Depends(role("delivery"))):
    with db(True) as c:
        o=accessible(c,u,oid)
        if o["status"] not in ACTIVE: error(409,"Order not active.")
        c.execute("INSERT INTO tracking VALUES(?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET lat=excluded.lat,lon=excluded.lon,updated=excluded.updated",(oid,body.lat,body.lon,now()))
        c.execute("UPDATE rider_state SET lat=?,lon=? WHERE user_id=?",(body.lat,body.lon,u["id"]))
        if LAUNCH_MODE:c.execute("INSERT INTO launch_rider_gps VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET updated=excluded.updated",(u["id"],now()))
        c.execute("INSERT INTO tracking_sources VALUES(?,'GPS_REPORTED') ON CONFLICT(order_id) DO UPDATE SET source=excluded.source",(oid,))
        return {"ok":True}
@app.post("/api/orders/{oid}/simulate-gps")
def demo_gps(oid:str,u=Depends(role("delivery","admin"))):
    if REAL_MODE:error(403,"Simulated GPS is disabled in real mode.")
    with db(True) as c:
        o=accessible(c,u,oid)
        if o["status"] not in ACTIVE: error(409,"Order not active.")
        tr=o["tracking"] or {"lat":o["lat"],"lon":o["lon"]}
        lat=tr["lat"]+(o["lat"]-tr["lat"])*.35;lon=tr["lon"]+(o["lon"]-tr["lon"])*.35
        c.execute("INSERT INTO tracking VALUES(?,?,?,?) ON CONFLICT(order_id) DO UPDATE SET lat=excluded.lat,lon=excluded.lon,updated=excluded.updated",(oid,lat,lon,now()))
        c.execute("INSERT INTO tracking_sources VALUES(?,'SIMULATED') ON CONFLICT(order_id) DO UPDATE SET source=excluded.source",(oid,))
        return {"lat":lat,"lon":lon,"simulated":True}
@app.websocket("/ws/orders")
async def ws(websocket:WebSocket):
    await websocket.accept()
    try:
        token=await asyncio.wait_for(websocket.receive_text(),timeout=10)
        while True:
            u=token_user(token)
            with db() as c: data=scoped_orders(c,u)
            await websocket.send_json({"orders":data})
            await asyncio.sleep(4)
    except (WebSocketDisconnect,HTTPException,asyncio.TimeoutError):
        try: await websocket.close()
        except RuntimeError: pass
@app.get("/api/vendor/inventory")
def inventory(u=Depends(role("vendor"))):
    with db() as c: return many(c,PRODUCT_SQL+" WHERE s.vendor_id=? ORDER BY p.name",(u["id"],))
class ListingChange(BaseModel):
    mrp:int=Field(gt=0,le=100000000);price:int=Field(gt=0,le=100000000);stock:int=Field(ge=0,le=99999)
    offer_end:int;offer_start:int|None=None;offer_kind:Literal["PERCENTAGE","FLAT","BOGO","BUY2GET1","QUANTITY","FLASH","CLEARANCE","FESTIVAL","STORE_EXCLUSIVE"]|None=None;visible:bool=True
@app.put("/api/vendor/inventory/{lid}")
def inventory_update(lid:str,body:ListingChange,u=Depends(role("vendor"))):
    if LAUNCH_MODE:error(409,"Use live inventory sync in launch mode.")
    if body.price>body.mrp: error(422,"Price cannot exceed MRP.")
    with db(True) as c:
        l=one(c,PRODUCT_SQL+" WHERE l.id=? AND s.vendor_id=?",(lid,u["id"]))
        if not l: error(404,"Listing not found.")
        start=body.offer_start if body.offer_start is not None else l["offer_start"]
        kind=body.offer_kind or (l["offer_kind"] if body.price<body.mrp else "PERCENTAGE")
        if body.price<body.mrp and not valid_shape(kind,l["pack_units"],body.price,body.mrp): error(422,"Offer price does not match the pack promotion.")
        if body.offer_end<=start: error(422,"Offer expiry must follow start.")
        c.execute("UPDATE listings SET mrp=?,price=?,stock=?,offer_start=?,offer_end=?,visible=?,offer_kind=? WHERE id=?",(body.mrp,body.price,body.stock,start,body.offer_end,int(body.visible),kind,lid));audit(c,u["id"],"inventory",lid)
        return {"ok":True,"customer_visible":bool(body.visible and body.stock>0 and l["verified"] and l["open"] and (not REAL_MODE or l.get("partner_active")==1) and (not OFFERS_ONLY or (body.price<body.mrp and start<=now()<body.offer_end)))}
class InventoryCSV(BaseModel):
    csv:str=Field(min_length=1,max_length=250000)
@app.post("/api/vendor/inventory/import")
def inventory_import(body:InventoryCSV,u=Depends(role("vendor"))):
    if LAUNCH_MODE:error(409,"Use live inventory sync in launch mode.")
    import csv,io
    rows=list(csv.DictReader(io.StringIO(body.csv)))
    required={"listing_id","mrp_paise","price_paise","stock","offer_start","offer_end","visible","offer_kind"}
    if not rows or len(rows)>500 or not required.issubset(rows[0]): error(422,"CSV must have 1–500 rows and all template headers.")
    with db(True) as c:
        count=0
        for row in rows:
            lid=row["listing_id"];l=one(c,PRODUCT_SQL+" WHERE l.id=? AND s.vendor_id=?",(lid,u["id"]))
            if not l: error(403,"Listing not owned by this vendor.")
            try:
                mrp,price,stock,begin,end,visible=(int(row[k]) for k in ("mrp_paise","price_paise","stock","offer_start","offer_end","visible"))
                kind=row["offer_kind"]
            except (ValueError,TypeError,KeyError): error(422,"Invalid CSV numeric value.")
            if not (0<price<=mrp<=100000000 and 0<=stock<=99999 and begin<end and visible in (0,1) and kind in OFFER_KINDS): error(422,"Invalid CSV listing.")
            if price<mrp and not valid_shape(kind,l["pack_units"],price,mrp): error(422,"Invalid pack promotion.")
            c.execute("UPDATE listings SET mrp=?,price=?,stock=?,offer_start=?,offer_end=?,visible=?,offer_kind=? WHERE id=?",(mrp,price,stock,begin,end,visible,kind,lid))
            audit(c,u["id"],"inventory_csv",lid);count+=1
        return {"updated":count}
@app.get("/api/admin/metrics")
def metrics(u=Depends(role("admin"))):
    with db() as c:
        ret={k:one(c,sql)["n"] for k,sql in {"customers":"SELECT count(*) n FROM users WHERE role='customer'","stores":"SELECT count(*) n FROM stores","riders":"SELECT count(*) n FROM rider_state","products":"SELECT count(*) n FROM products","active_offers":f"SELECT count(*) n FROM listings l WHERE l.visible=1 AND l.stock>0 AND l.mrp>l.price AND l.offer_start<={now()} AND l.offer_end>{now()}","active_orders":"SELECT count(*) n FROM orders WHERE status NOT IN ('DELIVERED','CANCELLED')","completed":"SELECT count(*) n FROM orders WHERE status='DELIVERED'","cancelled":"SELECT count(*) n FROM orders WHERE status='CANCELLED'","gmv_paise":"SELECT coalesce(sum(total),0) n FROM orders WHERE status!='CANCELLED'","refunds_paise":"SELECT coalesce(sum(amount),0) n FROM refunds"}.items()}
        return ret
@app.get("/api/admin/audit")
def logs(u=Depends(role("admin"))):
    with db() as c: return many(c,"SELECT * FROM audit ORDER BY id DESC LIMIT 200")
class ShoppingLine(BaseModel):
    product_id:str;quantity:int=Field(ge=1,le=99)
class Optimize(BaseModel):
    items:list[ShoppingLine]=Field(min_length=1,max_length=12)
    lat:float=Field(default=17.4401,ge=-90,le=90);lon:float=Field(default=78.3489,ge=-180,le=180);radius:float=Field(default=15,ge=.1,le=15)
@app.post("/api/optimize")
def optimize(body:Optimize):
    if LAUNCH_MODE:error(409,"Basket planner is paused in launch mode; live route estimates are available at checkout.")
    # Exact per-product pack matching. Each line is fulfilled by one store.
    # Dynamic programming over item subsets, with a store fee charged once.
    if len({x.product_id for x in body.items})!=len(body.items): error(422,"Merge duplicate shopping lines.")
    with db() as c:
        st=many(c,"SELECT s.*,ps.active partner_active FROM stores s LEFT JOIN partner_stores ps ON ps.store_id=s.id WHERE s.open=1 AND s.verified=1")
        st={s["id"]:locate(s,body.lat,body.lon) for s in st if serviceable(s,body.lat,body.lon,body.radius)}
        rows=many(c,PRODUCT_SQL+" WHERE "+SELLABLE,(now(),now()))
    table={(x["store_id"],x["product_id"]):quote(x) for x in rows if x["store_id"] in st}
    n=len(body.items);full=(1<<n)-1
    # dp[mask] = (total paise, tuple of (store_id, assigned mask)).
    dp={0:(0,())};snapshots=[];single=[]
    def result(plan):
        total,assignments=plan
        lines=[]
        for sid,mask in assignments:
            for j,item in enumerate(body.items):
                if mask&(1<<j):
                    x=table[(sid,item.product_id)]
                    lines.append({"listing_id":x["id"],"name":x["name"],"store":x["store_name"],"quantity":item.quantity,"price":x["price"]})
        return {"stores":[st[s]["name"] for s,_ in assignments],"lines":lines,"total":total,"eta":max(st[s]["eta"] for s,_ in assignments)}
    ordered=sorted(st,key=lambda sid:st[sid]["eta"])
    for index,sid in enumerate(ordered):
        eligible=0;prices={}
        for j,item in enumerate(body.items):
            x=table.get((sid,item.product_id))
            if x and x["stock"]>=item.quantity:
                eligible|=1<<j;prices[1<<j]=x["price"]*item.quantity
        if not eligible: continue
        opts=[];sub=eligible
        while sub:
            subtotal=sum(cost for bit,cost in prices.items() if sub&bit)
            if subtotal>=st[sid]["minimum"]:
                opts.append((sub,subtotal+st[sid]["fee"]))
            sub=(sub-1)&eligible
        prior=dp.copy()
        for mask,cost in opts:
            if mask==full: single.append(result((cost,((sid,mask),))))
            for old,(prev,plan) in prior.items():
                if old&mask: continue
                combined=old|mask;new=prev+cost
                if combined not in dp or new<dp[combined][0]:
                    dp[combined]=(new,plan+((sid,mask),))
        if full in dp: snapshots.append(result(dp[full]))
    if full not in dp: error(404,"No eligible combination.")
    cheapest=result(dp[full])
    fast=min(snapshots,key=lambda x:(x["eta"],x["total"]))
    balanced=min(snapshots,key=lambda x:(x["total"]+100*x["eta"],x["eta"]))
    return {"cheapest":cheapest,"fastest":fast,"balanced":balanced,"single_store":min(single,key=lambda x:x["total"]) if single else None,"method":"Exact whole-line subset assignment for up to 12 distinct packs; balanced adds INR 1 per ETA minute."}

from .launch_api import router as launch_router
app.include_router(launch_router)
from .integrations import router as integrations_router
app.include_router(integrations_router)
from .payment_sandbox import router as sandbox_router
app.include_router(sandbox_router)
@app.get("/api/ready")
def readiness():
    with db() as c:c.execute("SELECT 1")
    return {"ready":True,"redis":redis_ready(),"database":"postgres" if POSTGRES else "sqlite"}
@app.get("/api/admin/metrics/prometheus")
def prometheus(u=Depends(role("admin"))):return metrics_response()
from .platform import router as platform_router
app.include_router(platform_router)

# V15: legacy router retained on disk; disabled at runtime.

# V15: legacy router retained on disk; disabled at runtime.

web=Path(__file__).resolve().parents[2]/"web"/"public"
# DEALBASKET_V15_ADDON
from .v15_commerce import install as install_v15
install_v15(app)
from .v17 import install as install_v17
install_v17(app)
from .phone_auth import install as install_phone_auth
install_phone_auth(app)
from .v21 import install as install_v21
install_v21(app)
from .v22 import install as install_v22
install_v22(app)
from .partner_portals import install as install_partner_portals
install_partner_portals(app)
from .v23_settlements import install as install_v23
install_v23(app)
@app.get("/api/v20/release")
def release_status():
    from .v17 import ordering_paused
    return {"version":"20.0.0","production":os.getenv("DEALBASKET_ENV")=="production","ordering_paused":ordering_paused(),"payments":"COD only" if LAUNCH_MODE else "simulated","public_candidate":os.getenv("DEALBASKET_V20_PUBLIC_CANDIDATE")=="1"}

from .v26 import install as install_v26
install_v26(app)

from .v31 import install as install_v31
install_v31(app)

if web.exists() and os.getenv("DEALBASKET_ENV")!="production" and (os.getenv("DEALBASKET_V21_DEMO")!="1" or os.getenv("DEALBASKET_PARTNER_PORTALS")=="1"): app.mount("/",StaticFiles(directory=web,html=True),name="web")


