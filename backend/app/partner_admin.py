"""Operator-only onboarding and full inventory snapshot import.
Only register stores after signed/explicit retailer authorization; GPS discovery is not authorization.
All coordinates/address/catalog must be supplied by the authorized retailer.
"""
import argparse,csv,getpass,hashlib
from contextlib import nullcontext
from pathlib import Path
from urllib.parse import urlsplit
from .db import *
from .maps_provider import SHOP_GROUPS

def require_real():
    if not REAL_MODE:
        raise ValueError("Set DEALBASKET_STORE_MODE=real before operating on the partner database.")
    init()

def onboard(*,place_id,name,address,lat,lon,radius,fee,minimum,email,password,shop_group="general"):
    if not (place_id.strip() and name.strip() and address.strip() and -90<=lat<=90 and -180<=lon<=180 and .1<=radius<=15 and fee>=0 and minimum>=0 and "@" in email and len(password)>=12):
        raise ValueError("Invalid partner fields, radius, fees, coordinates or password (12+ characters).")
    if shop_group not in SHOP_GROUPS:raise ValueError("Unknown shop category.")
    with db(True) as c:
        if one(c,"SELECT store_id FROM partner_stores WHERE place_id=?",(place_id,)): raise ValueError("This Place ID is already registered.")
        vendor=uid("v");store=uid("partner")
        c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(vendor,email.strip().lower(),name+" owner","vendor",password_hash(password)))
        c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(store,vendor,name.strip(),address.strip(),lat,lon,radius,fee,minimum,0,0,1,1))
        c.execute("INSERT INTO partner_stores VALUES(?,?,?,?)",(store,place_id.strip(),1,now()))
        c.execute("INSERT INTO store_profiles VALUES(?,?)",(store,shop_group))
        return store

def import_catalog(store,csv_path):
    """Upsert the store's actual in-stock and out-of-stock SKUs; hide missing rows in a complete snapshot."""
    with open(csv_path,encoding="utf-8-sig",newline="") as f: rows=list(csv.DictReader(f))
    return upsert_catalog(store,rows,snapshot=True)

def upsert_catalog(store,rows,owner_id=None,snapshot=False,conn=None):
    required={"sku","name","brand","pack","category","mrp_paise","price_paise","stock","image_url"}
    if not rows or len(rows)>100000 or not required.issubset(rows[0]): raise ValueError("CSV must contain inventory rows and all template headers.")
    seen=set()
    if LAUNCH_MODE and conn is None: raise ValueError("Use the launch stock sync endpoint for live inventory.")
    with (nullcontext(conn) if conn is not None else db(True)) as c:
        st=one(c,"SELECT s.*,ps.active partner_active FROM stores s LEFT JOIN partner_stores ps ON ps.store_id=s.id WHERE s.id=?",(store,))
        if not st or not st["verified"] or (REAL_MODE and st["partner_active"]!=1) or (owner_id and st["vendor_id"]!=owner_id): raise ValueError("Store is not an authorized active partner owned by this account.")
        if snapshot: c.execute("UPDATE listings SET visible=0 WHERE store_id=?",(store,))
        for row in rows:
            sku,name,brand,pack,category=[row[k].strip() for k in ("sku","name","brand","pack","category")]
            if not all((sku,name,brand,pack,category)) or sku in seen or any(len(k)>300 for k in (sku,name,brand,pack,category)): raise ValueError("Invalid or duplicate SKU or name.")
            seen.add(sku)
            mrp,price,stock=[int(row[k]) for k in ("mrp_paise","price_paise","stock")]
            if not(0<price<=mrp<=100000000 and 0<=stock<=99999): raise ValueError("Invalid prices or stock.")
            url=row["image_url"].strip()
            if url:
                u=urlsplit(url)
                if u.scheme!="https" or not u.hostname or u.username or u.password or len(url)>2000: raise ValueError("Use an authorized HTTPS image URL or leave it blank.")
            begin=int(row.get("offer_start") or now())
            # If seller discounts are not explicitly time-limited, validity lasts 24h until the next feed.
            end=int(row.get("offer_end") or (begin+86400))
            if end<=begin: raise ValueError("Invalid promotion period.")
            c.execute("INSERT OR IGNORE INTO categories(name,icon) VALUES(?,?)",(category,""))
            cat=one(c,"SELECT id FROM categories WHERE name=?",(category,))["id"]
            pid="sku"+hashlib.sha256((store+"\0"+sku).encode()).hexdigest()[:30]
            lid="listing"+pid
            # A retailer can reuse a SKU for a different pack. Drop its verified link
            # atomically when the identity changes; an admin must verify the new item.
            prior=one(c,"SELECT name,brand,pack FROM products WHERE id=?",(pid,))
            if prior and (prior["name"],prior["brand"],prior["pack"])!=(name,brand,pack):
                c.execute("DELETE FROM v26_catalogue_links WHERE product_id=?",(pid,))
            c.execute("INSERT INTO products(id,category_id,name,brand,pack,description) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET category_id=excluded.category_id,name=excluded.name,brand=excluded.brand,pack=excluded.pack,description=excluded.description",(pid,cat,name,brand,pack,row.get("description") or name))
            c.execute("INSERT INTO partner_products VALUES(?,?,?,?) ON CONFLICT(store_id,sku) DO UPDATE SET image_url=excluded.image_url",(store,sku,pid,url))
            c.execute("INSERT INTO listings(id,store_id,product_id,mrp,price,stock,offer_start,offer_end,visible,offer_kind,pack_units) VALUES(?,?,?,?,?,?,?,?,1,'PERCENTAGE',1) ON CONFLICT(id) DO UPDATE SET mrp=excluded.mrp,price=excluded.price,stock=excluded.stock,offer_start=excluded.offer_start,offer_end=excluded.offer_end,visible=1",(lid,store,pid,mrp,price,stock,begin,end))
    return len(rows)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="cmd",required=True)
    p=sub.add_parser("onboard");p.add_argument("--authorized",action="store_true");p.add_argument("--place-id",required=True);p.add_argument("--name",required=True);p.add_argument("--address",required=True);p.add_argument("--lat",required=True,type=float);p.add_argument("--lon",required=True,type=float);p.add_argument("--radius",type=float,default=5);p.add_argument("--fee",type=int,default=0,help="paise");p.add_argument("--minimum",type=int,default=0,help="paise");p.add_argument("--email",required=True);p.add_argument("--shop-group",choices=list(SHOP_GROUPS),default="general")
    p=sub.add_parser("catalog");p.add_argument("--store-id",required=True);p.add_argument("--csv",required=True)
    p=sub.add_parser("disable");p.add_argument("--store-id",required=True)
    sub.add_parser("list")
    p=sub.add_parser("admin");p.add_argument("--email",required=True)
    p=sub.add_parser("rider");p.add_argument("--name",required=True);p.add_argument("--email",required=True);p.add_argument("--lat",required=True,type=float);p.add_argument("--lon",required=True,type=float)
    a=ap.parse_args()
    require_real()
    if a.cmd=="onboard":
        if not a.authorized: ap.error("Confirm retailer authorization with --authorized only after you obtain it.")
        password=getpass.getpass("Partner password (12+ characters): ")
        args=vars(a).copy()
        for k in ("cmd","authorized"): args.pop(k)
        print("Registered partner store ID:",onboard(**args,password=password))
    elif a.cmd=="catalog": print("Imported SKUs:",import_catalog(a.store_id,a.csv))
    elif a.cmd=="disable":
        with db(True) as c: c.execute("UPDATE partner_stores SET active=0 WHERE store_id=?",(a.store_id,))
        print("Partner disabled.")
    elif a.cmd=="list":
        with db() as c:
            for r in many(c,"SELECT s.id,s.name,ps.place_id,ps.active FROM stores s JOIN partner_stores ps ON ps.store_id=s.id"): print(r)
    else:
        password=getpass.getpass("Password (12+ characters): ")
        if len(password)<12 or "@" not in a.email: ap.error("Use a valid email and strong password.")
        role="admin" if a.cmd=="admin" else "delivery"
        user=uid("u")
        with db(True) as c:
            c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(user,a.email.lower(),getattr(a,"name","Administrator"),role,password_hash(password)))
            if role=="delivery":
                if not (-90<=a.lat<=90 and -180<=a.lon<=180): raise ValueError("Invalid coordinates.")
                c.execute("INSERT INTO rider_state VALUES(?,?,?,?)",(user,1,a.lat,a.lon))
        print("Account created:",a.email)
if __name__=="__main__": main()
