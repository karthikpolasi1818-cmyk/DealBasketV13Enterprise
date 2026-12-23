"""Operational Hyderabad pilot gates. No live order without partner inventory and a fresh route quote."""
import math, json, hashlib
from .db import *
from . import maps_provider
from fastapi import HTTPException
STOCK_TTL=1800
GPS_TTL=90
QUOTE_TTL=60
TARGET=15
MAX_STORES=3
def fail(msg,code=409):raise HTTPException(code,msg)
def zone(c):
    return one(c,"SELECT * FROM launch_zone WHERE id=1")
def in_zone(z,lat,lon):
    return bool(z and z["enabled"] and distance(z["lat"],z["lon"],lat,lon)<=z["radius"])
def shop_ok(c,sid,lat,lon):
    z=zone(c)
    if not in_zone(z,lat,lon):return False
    row=one(c,"SELECT ls.*,s.lat,s.lon FROM launch_stores ls JOIN stores s ON s.id=ls.store_id JOIN merchant_terms mt ON mt.store_id=ls.store_id AND mt.accepted=1 WHERE ls.store_id=?",(sid,))
    return bool(row and row["enabled"] and row["stock_updated"]>=now()-STOCK_TTL and in_zone(z,row["lat"],row["lon"]))
def stock_revision(c,sid):
    c.execute("UPDATE launch_stores SET revision=revision+1 WHERE store_id=?",(sid,))
def fingerprint(selected):
    return hashlib.sha256(json.dumps([{
        "destination":d.model_dump(),"fee":s["fee"],"total":s["total"],
        "items":sorted([(x["id"],x["quantity"],x["price"],x["mrp"]) for x in s["items"]])
    } for s,d,_,_ in sorted(selected,key=lambda row:row[0]["store_id"])],sort_keys=True).encode()).hexdigest()
def rider_candidates(c,st,z,used):
    rows=many(c,"SELECT r.*,g.updated FROM rider_state r JOIN launch_rider_gps g ON g.user_id=r.user_id JOIN users u ON u.id=r.user_id WHERE r.available=1 AND u.active=1 AND u.role='delivery' AND g.updated>=? AND NOT EXISTS (SELECT 1 FROM orders o WHERE o.rider_id=r.user_id AND o.status NOT IN ('DELIVERED','CANCELLED'))",(now()-GPS_TTL,))
    return sorted([r for r in rows if r["user_id"] not in used and in_zone(z,r["lat"],r["lon"]) and distance(r["lat"],r["lon"],st["lat"],st["lon"])<=2],key=lambda r:distance(r["lat"],r["lon"],st["lat"],st["lon"]))
def candidates(c,selected):
    z=zone(c);used=set();plans=[]
    for s,d,st,_ in selected:
        if d.slot!="ASAP" or d.substitution:fail("Launch deliveries require ASAP and no substitutions.")
        if not shop_ok(c,st["id"],d.lat,d.lon):fail("Store is outside the active launch zone or its inventory is stale.")
        riders=rider_candidates(c,st,z,used)
        if not riders:fail("No fresh, free nearby rider for "+st["name"]+". Try again later.")
        r=riders[0];used.add(r["user_id"])
        cfg=one(c,"SELECT * FROM launch_stores WHERE store_id=?",(st["id"],))
        plans.append({"store_id":st["id"],"store_name":st["name"],"rider_id":r["user_id"],"rider_lat":r["lat"],"rider_lon":r["lon"],"pickup":[st["lat"],st["lon"]],"dropoff":[d.lat,d.lon],"prep":cfg["prep_minutes"],"revision":cfg["revision"],"total":s["total"]})
    return plans
def route_plans(plans):
    for p in plans:
        try:
            # Actual traffic-aware route API estimates. Prep and rider travel may happen in parallel.
            pickup=maps_provider.route_seconds((p["rider_lat"],p["rider_lon"]),p["pickup"])
            dropoff=maps_provider.route_seconds(p["pickup"],p["dropoff"])
        except maps_provider.MapsUnavailable:
            fail("Live road estimate unavailable. Orders are paused rather than showing a guessed ETA.",503)
        p["eta"]=math.ceil(max(p["prep"]*60,pickup)/60+dropoff/60+3)
        if p["eta"]>TARGET:fail(p["store_name"]+" cannot meet the 15-minute target now. Please try later.")
    return plans
def verify_quote(c,user,quote_id,selected):
    q=one(c,"SELECT * FROM launch_quotes WHERE id=? AND user_id=? AND expires>=?",(quote_id,user,now()))
    if not q:fail("Delivery quote missing or expired. Check availability again.")
    payload=json.loads(q["payload"])
    if fingerprint(selected)!=payload["fingerprint"]:fail("Cart, price or address changed. Request a new quote.")
    z=zone(c);plans={p["store_id"]:p for p in payload["plans"]}
    used=set()
    for s,d,st,_ in selected:
        p=plans.get(st["id"])
        if not p or not shop_ok(c,st["id"],d.lat,d.lon):fail("Store no longer available.")
        cfg=one(c,"SELECT * FROM launch_stores WHERE store_id=?",(st["id"],))
        if cfg["revision"]!=p["revision"] or cfg["prep_minutes"]!=p["prep"]:fail("Inventory or preparation settings changed. Request another quote.")
        r=next((x for x in rider_candidates(c,st,z,used) if x["user_id"]==p["rider_id"]),None)
        if not r or distance(r["lat"],r["lon"],p["rider_lat"],p["rider_lon"])>.1:fail("Rider became unavailable or moved. Request another quote.")
        used.add(p["rider_id"])
    c.execute("DELETE FROM launch_quotes WHERE id=?",(quote_id,))
    return plans
