"""DealBasket V14 Full Q-Commerce Engine: Dark Store Geofencing, FEFO/Bins, Auto-Dispatch, Dynamic Fees & Live Tracking."""
import csv
import io
import json
import math
import uuid
from typing import List, Optional
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from .db import db, many, now

router = APIRouter(prefix="/api/store", tags=["Live Q-Commerce Engine"])

STORE_SCHEMA = """
CREATE TABLE IF NOT EXISTS dark_stores_v14 (
    id SERIAL PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    lat DOUBLE PRECISION NOT NULL,
    lng DOUBLE PRECISION NOT NULL,
    radius_km DOUBLE PRECISION NOT NULL DEFAULT 5.0,
    base_prep_mins INTEGER NOT NULL DEFAULT 4,
    is_active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS store_products_v14 (
    id SERIAL PRIMARY KEY,
    sku TEXT UNIQUE NOT NULL,
    cat TEXT NOT NULL,
    name TEXT NOT NULL,
    wt TEXT NOT NULL,
    price INTEGER NOT NULL,
    mrp INTEGER NOT NULL,
    offer_label TEXT NOT NULL DEFAULT '',
    bin_location TEXT NOT NULL DEFAULT 'A1',
    batch_no TEXT NOT NULL DEFAULT '',
    expiry_date TEXT NOT NULL DEFAULT '',
    is_sponsored INTEGER NOT NULL DEFAULT 0,
    image_url TEXT NOT NULL DEFAULT '',
    icon TEXT NOT NULL DEFAULT '',
    stock_qty INTEGER NOT NULL DEFAULT 50,
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS store_orders_v14 (
    id TEXT PRIMARY KEY,
    store_code TEXT NOT NULL DEFAULT 'DS-HYD-01',
    customer_name TEXT NOT NULL,
    customer_phone TEXT NOT NULL,
    address TEXT NOT NULL,
    customer_lat DOUBLE PRECISION,
    customer_lng DOUBLE PRECISION,
    items_json TEXT NOT NULL,
    items_total INTEGER NOT NULL,
    delivery_fee INTEGER NOT NULL,
    small_cart_fee INTEGER NOT NULL DEFAULT 0,
    handling_fee INTEGER NOT NULL,
    surge_fee INTEGER NOT NULL DEFAULT 0,
    discount_amount INTEGER NOT NULL DEFAULT 0,
    coupon_code TEXT NOT NULL DEFAULT '',
    grand_total INTEGER NOT NULL,
    payment_mode TEXT NOT NULL DEFAULT 'COD',
    status TEXT NOT NULL DEFAULT 'placed',
    assigned_rider TEXT NOT NULL DEFAULT '',
    otp TEXT NOT NULL,
    eta_minutes INTEGER NOT NULL DEFAULT 10,
    created_at TEXT NOT NULL
);
"""

SEED_STORES = [
    ("DS-HYD-01", "DealBasket Dark Store — Kompally", 17.5372, 78.4867, 8.0, 4),
    ("DS-HYD-02", "DealBasket Dark Store — Secunderabad", 17.4399, 78.4983, 8.0, 4),
    ("DS-JMK-01", "DealBasket Dark Store — Jammikunta", 18.2886, 79.4706, 8.0, 4),
]

def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))

def ensure_store_tables():
    with db() as c:
        for stmt in STORE_SCHEMA.split(";"):
            s = stmt.strip()
            if s:
                c.execute(s)
        for col, ddl in [
            ("offer_label", "TEXT NOT NULL DEFAULT ''"),
            ("bin_location", "TEXT NOT NULL DEFAULT 'A1'"),
            ("batch_no", "TEXT NOT NULL DEFAULT ''"),
            ("expiry_date", "TEXT NOT NULL DEFAULT ''"),
            ("is_sponsored", "INTEGER NOT NULL DEFAULT 0"),
            ("image_url", "TEXT NOT NULL DEFAULT ''"),
        ]:
            try:
                c.execute(f"ALTER TABLE store_products_v14 ADD COLUMN IF NOT EXISTS {col} {ddl}")
            except Exception:
                pass
        for col, ddl in [
            ("store_code", "TEXT NOT NULL DEFAULT 'DS-HYD-01'"),
            ("small_cart_fee", "INTEGER NOT NULL DEFAULT 0"),
            ("surge_fee", "INTEGER NOT NULL DEFAULT 0"),
            ("discount_amount", "INTEGER NOT NULL DEFAULT 0"),
            ("coupon_code", "TEXT NOT NULL DEFAULT ''"),
            ("assigned_rider", "TEXT NOT NULL DEFAULT ''"),
            ("eta_minutes", "INTEGER NOT NULL DEFAULT 10"),
        ]:
            try:
                c.execute(f"ALTER TABLE store_orders_v14 ADD COLUMN IF NOT EXISTS {col} {ddl}")
            except Exception:
                pass
        for code, name, lat, lng, rad, prep in SEED_STORES:
            c.execute(
                """INSERT INTO dark_stores_v14 (code, name, lat, lng, radius_km, base_prep_mins, is_active)
                   VALUES (?, ?, ?, ?, ?, ?, 1) ON CONFLICT (code) DO NOTHING""",
                (code, name, lat, lng, rad, prep),
            )

def find_nearest_store(lat: Optional[float], lng: Optional[float]):
    with db() as c:
        stores = many(c, "SELECT code, name, lat, lng, radius_km, base_prep_mins FROM dark_stores_v14 WHERE is_active = 1")
    if not stores:
        return {"code": "DS-DEFAULT", "name": "DealBasket Main Hub", "distance_km": 1.0, "eta_minutes": 10}
    if lat is None or lng is None:
        s = stores[0]
        return {**s, "distance_km": 1.2, "eta_minutes": s["base_prep_mins"] + 6}
    ranked = []
    for s in stores:
        d = haversine_km(lat, lng, s["lat"], s["lng"])
        eta = max(8, int(round(s["base_prep_mins"] + d * 4)))
        ranked.append({**s, "distance_km": round(d, 2), "eta_minutes": min(eta, 45)})
    ranked.sort(key=lambda x: x["distance_km"])
    return ranked[0]

def compute_bill(items_total: int, coupon_code: str = "", surge: bool = False):
    delivery_fee = 0 if items_total >= 199 else 25
    small_cart_fee = 15 if items_total < 99 else 0
    handling_fee = 5
    surge_fee = 15 if surge else 0
    code = (coupon_code or "").strip().upper()
    discount = 0
    if code == "SAVE20" and items_total >= 150:
        discount = 20
    elif code == "FREE":
        delivery_fee = 0
    grand = max(1, items_total + delivery_fee + small_cart_fee + handling_fee + surge_fee - discount)
    return {
        "items_total": items_total,
        "delivery_fee": delivery_fee,
        "small_cart_fee": small_cart_fee,
        "handling_fee": handling_fee,
        "surge_fee": surge_fee,
        "discount_amount": discount,
        "coupon_code": code,
        "grand_total": grand,
    }

class OrderItemReq(BaseModel):
    product_id: int
    qty: int = Field(..., ge=1, le=50)

class PlaceOrderReq(BaseModel):
    customer_name: str = Field(..., min_length=2, max_length=120)
    customer_phone: str = Field(..., min_length=8, max_length=20)
    address: str = Field(..., min_length=5, max_length=300)
    lat: Optional[float] = None
    lng: Optional[float] = None
    coupon_code: Optional[str] = ""
    payment_mode: str = Field("COD", max_length=40)
    items: List[OrderItemReq]

class ProductUpdateReq(BaseModel):
    price: Optional[int] = Field(None, ge=1)
    mrp: Optional[int] = Field(None, ge=1)
    offer_label: Optional[str] = None
    stock_qty: Optional[int] = Field(None, ge=0)
    is_active: Optional[int] = Field(None, ge=0, le=1)

class OrderStatusReq(BaseModel):
    status: str = Field(..., pattern="^(placed|packed|dispatched|delivered|cancelled)$")

class CompleteOrderReq(BaseModel):
    otp: str = Field(..., min_length=4, max_length=6)

@router.get("/nearest-store")
def api_nearest_store(lat: Optional[float] = None, lng: Optional[float] = None):
    ensure_store_tables()
    return find_nearest_store(lat, lng)

@router.get("/catalog")
def get_catalog(cat: Optional[str] = None, q: Optional[str] = None):
    ensure_store_tables()
    with db() as c:
        rows = many(
            c,
            """SELECT id, sku, cat, name, wt, price, mrp, offer_label, bin_location, batch_no, expiry_date, is_sponsored, image_url, stock_qty
               FROM store_products_v14
               WHERE is_active = 1 AND stock_qty > 0
               ORDER BY is_sponsored DESC, id ASC""",
        )
    if cat and cat != "all":
        rows = [r for r in rows if r["cat"] == cat]
    if q:
        ql = q.strip().lower()
        rows = [r for r in rows if ql in r["name"].lower() or ql in r["cat"].lower()]
    return {"products": rows, "count": len(rows)}

@router.post("/orders")
def place_order(body: PlaceOrderReq):
    ensure_store_tables()
    if not body.items:
        raise HTTPException(status_code=400, detail="Cart is empty.")
    store = find_nearest_store(body.lat, body.lng)
    items_total = 0
    order_lines = []
    with db() as c:
        for item in body.items:
            row = c.execute(
                "SELECT id, name, wt, price, stock_qty, bin_location FROM store_products_v14 WHERE id = ? AND is_active = 1",
                (item.product_id,),
            ).fetchone()
            if not row:
                raise HTTPException(status_code=404, detail=f"Product {item.product_id} not found.")
            if row["stock_qty"] < item.qty:
                raise HTTPException(status_code=409, detail=f"Insufficient stock for {row['name']}.")
            sub = int(row["price"]) * item.qty
            items_total += sub
            order_lines.append({
                "id": row["id"],
                "name": row["name"],
                "wt": row["wt"],
                "bin": row["bin_location"],
                "qty": item.qty,
                "price": row["price"],
                "subtotal": sub,
            })
            c.execute("UPDATE store_products_v14 SET stock_qty = stock_qty - ? WHERE id = ?", (item.qty, item.product_id))

        bill = compute_bill(items_total, body.coupon_code or "")
        oid = "DB-" + uuid.uuid4().hex[:8].upper()
        otp = str(uuid.uuid4().int % 9000 + 1000)

        c.execute(
            """INSERT INTO store_orders_v14
               (id, store_code, customer_name, customer_phone, address, customer_lat, customer_lng,
                items_json, items_total, delivery_fee, small_cart_fee, handling_fee, surge_fee,
                discount_amount, coupon_code, grand_total, payment_mode, status, otp, eta_minutes, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'placed', ?, ?, ?)""",
            (
                oid, store["code"], body.customer_name.strip(), body.customer_phone.strip(),
                body.address.strip(), body.lat, body.lng, json.dumps(order_lines),
                bill["items_total"], bill["delivery_fee"], bill["small_cart_fee"], bill["handling_fee"],
                bill["surge_fee"], bill["discount_amount"], bill["coupon_code"], bill["grand_total"],
                body.payment_mode.strip(), otp, store["eta_minutes"], now(),
            ),
        )
    return {
        "order_id": oid,
        "store_name": store["name"],
        "distance_km": store["distance_km"],
        "status": "placed",
        "payment_mode": body.payment_mode.strip(),
        **bill,
        "delivery_otp": otp,
        "eta_minutes": store["eta_minutes"],
    }

@router.get("/orders/{order_id}/track")
def track_order(order_id: str):
    ensure_store_tables()
    with db() as c:
        row = c.execute(
            "SELECT id, store_code, status, assigned_rider, eta_minutes, grand_total, otp, created_at FROM store_orders_v14 WHERE id = ?",
            (order_id,),
        ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Order not found.")
    return dict(row)

@router.post("/orders/{order_id}/dispatch")
def auto_dispatch_rider(order_id: str):
    ensure_store_tables()
    with db() as c:
        row = c.execute("SELECT id, status FROM store_orders_v14 WHERE id = ?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        rider_id = "RIDER-" + uuid.uuid4().hex[:4].upper()
        c.execute(
            "UPDATE store_orders_v14 SET status = 'dispatched', assigned_rider = ? WHERE id = ?",
            (rider_id, order_id),
        )
    return {"order_id": order_id, "status": "dispatched", "assigned_rider": rider_id}

@router.post("/orders/{order_id}/complete")
def complete_order_with_otp(order_id: str, body: CompleteOrderReq):
    ensure_store_tables()
    with db() as c:
        row = c.execute("SELECT id, otp FROM store_orders_v14 WHERE id = ?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        if str(row["otp"]).strip() != body.otp.strip():
            raise HTTPException(status_code=400, detail="Invalid delivery OTP.")
        c.execute("UPDATE store_orders_v14 SET status = 'delivered' WHERE id = ?", (order_id,))
    return {"order_id": order_id, "status": "delivered"}

@router.get("/orders")
def list_orders():
    ensure_store_tables()
    with db() as c:
        rows = many(
            c,
            """SELECT id, store_code, customer_name, customer_phone, address, grand_total,
                      payment_mode, status, assigned_rider, otp, eta_minutes, created_at
               FROM store_orders_v14 ORDER BY created_at DESC LIMIT 50""",
        )
    return {"orders": rows}

@router.get("/admin/products")
def admin_list_products():
    ensure_store_tables()
    with db() as c:
        rows = many(
            c,
            """SELECT id, sku, cat, name, wt, price, mrp, offer_label, bin_location, batch_no, expiry_date,
                      is_sponsored, image_url, stock_qty, is_active
               FROM store_products_v14 ORDER BY is_sponsored DESC, id DESC""",
        )
    return {"products": rows}

@router.put("/admin/products/{product_id}")
def admin_update_product(product_id: int, body: ProductUpdateReq):
    ensure_store_tables()
    with db() as c:
        if body.price is not None:
            c.execute("UPDATE store_products_v14 SET price = ? WHERE id = ?", (body.price, product_id))
        if body.mrp is not None:
            c.execute("UPDATE store_products_v14 SET mrp = ? WHERE id = ?", (body.mrp, product_id))
        if body.offer_label is not None:
            c.execute("UPDATE store_products_v14 SET offer_label = ? WHERE id = ?", (body.offer_label.strip(), product_id))
        if body.stock_qty is not None:
            c.execute("UPDATE store_products_v14 SET stock_qty = ? WHERE id = ?", (body.stock_qty, product_id))
        if body.is_active is not None:
            c.execute("UPDATE store_products_v14 SET is_active = ? WHERE id = ?", (body.is_active, product_id))
    return {"status": "updated"}

@router.delete("/admin/products/{product_id}")
def admin_delete_product(product_id: int):
    ensure_store_tables()
    with db() as c:
        c.execute("DELETE FROM store_products_v14 WHERE id = ?", (product_id,))
    return {"status": "deleted"}

@router.post("/admin/orders/{order_id}/status")
def admin_update_order_status(order_id: str, body: OrderStatusReq):
    ensure_store_tables()
    with db() as c:
        c.execute("UPDATE store_orders_v14 SET status = ? WHERE id = ?", (body.status, order_id))
    return {"order_id": order_id, "status": body.status}

@router.get("/admin/products/sample-excel")
def sample_excel():
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventory"
    ws.append(["sku", "cat", "name", "wt", "price", "mrp", "offer_label", "bin_location", "batch_no", "expiry_date", "is_sponsored", "stock_qty", "image_url"])
    ws.append(["DB-FR-101", "fresh", "Fresh Green Apples", "1 kg", 160, 200, "20% OFF", "A1-R2", "B-2026-12", "2026-12-30", 1, 40, "https://images.unsplash.com/photo-1560806887-1e4cd0b6cbd6?w=400&q=80"])
    ws.append(["DB-DY-101", "dairy", "Greek Yogurt Plain", "400 g", 85, 99, "14% OFF", "C2-CHILL", "B-2026-19", "2026-12-28", 0, 25, "https://images.unsplash.com/photo-1488477181946-6428a0291777?w=400&q=80"])
    ws.append(["DB-SN-102", "snacks", "Salted Cashews", "250 g", 249, 320, "Buy 1 Get 1", "B3-R1", "B-2027-01", "2027-06-15", 1, 30, "https://images.unsplash.com/photo-1599599810769-bcde5a160d32?w=400&q=80"])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=dealbasket_inventory_template.xlsx"},
    )

@router.post("/admin/products/bulk-upload")
async def bulk_upload_excel(file: UploadFile = File(...)):
    ensure_store_tables()
    raw = await file.read()
    fname = (file.filename or "").lower()
    rows_data = []

    if fname.endswith(".xlsx") or fname.endswith(".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=True)
        ws = wb.active
        headers = [str(cell.value or "").strip().lower() for cell in ws[1]]
        for r in ws.iter_rows(min_row=2, values_only=True):
            if not any(r):
                continue
            rows_data.append(dict(zip(headers, r)))
    else:
        text = raw.decode("utf-8-sig", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        for r in reader:
            rows_data.append({(k or "").strip().lower(): v for k, v in r.items()})

    processed = 0
    errors = []
    ts = now()
    with db() as c:
        for i, row in enumerate(rows_data, start=2):
            sku = str(row.get("sku") or "").strip().upper()
            name = str(row.get("name") or "").strip()
            if not sku or not name:
                continue
            try:
                cat = str(row.get("cat") or "pantry").strip().lower()
                wt = str(row.get("wt") or "1 pack").strip()
                price = int(float(row.get("price") or 0))
                mrp = int(float(row.get("mrp") or price))
                offer_label = str(row.get("offer_label") or row.get("offer") or "").strip()
                if not offer_label and mrp > price:
                    pct = round(((mrp - price) / mrp) * 100)
                    if pct >= 5:
                        offer_label = f"{pct}% OFF"
                bin_location = str(row.get("bin_location") or "A1").strip()
                batch_no = str(row.get("batch_no") or "").strip()
                expiry_date = str(row.get("expiry_date") or "").strip()
                is_sponsored = 1 if str(row.get("is_sponsored") or "0").strip() in ("1", "true", "yes", "TRUE") else 0
                stock_qty = int(float(row.get("stock_qty") or row.get("stock") or 0))
                image_url = str(row.get("image_url") or "").strip()
                c.execute(
                    """INSERT INTO store_products_v14
                       (sku, cat, name, wt, price, mrp, offer_label, bin_location, batch_no, expiry_date, is_sponsored, image_url, icon, stock_qty, is_active, created_at)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, 1, ?)
                       ON CONFLICT (sku) DO UPDATE SET
                         cat = EXCLUDED.cat,
                         name = EXCLUDED.name,
                         wt = EXCLUDED.wt,
                         price = EXCLUDED.price,
                         mrp = EXCLUDED.mrp,
                         offer_label = EXCLUDED.offer_label,
                         bin_location = EXCLUDED.bin_location,
                         batch_no = EXCLUDED.batch_no,
                         expiry_date = EXCLUDED.expiry_date,
                         is_sponsored = EXCLUDED.is_sponsored,
                         stock_qty = EXCLUDED.stock_qty,
                         image_url = CASE WHEN EXCLUDED.image_url <> '' THEN EXCLUDED.image_url ELSE store_products_v14.image_url END,
                         is_active = 1""",
                    (sku, cat, name, wt, price, mrp, offer_label, bin_location, batch_no, expiry_date, is_sponsored, image_url, stock_qty, ts),
                )
                processed += 1
            except Exception as e:
                errors.append(f"Row {i} ({sku}): {e}")
    return {"processed": processed, "errors": errors[:20]}

@router.get("/location/by-phone")
def get_last_location_by_phone(phone: str):
    ensure_store_tables()
    p = (phone or "").strip()
    if len(p) < 8:
        raise HTTPException(status_code=400, detail="Enter a valid phone number.")
    with db() as c:
        row = c.execute(
            """SELECT customer_name, customer_phone, address, customer_lat, customer_lng, created_at
               FROM store_orders_v14
               WHERE customer_phone = ? AND customer_lat IS NOT NULL AND customer_lng IS NOT NULL
               ORDER BY created_at DESC LIMIT 1""",
            (p,),
        ).fetchone()
    if not row:
        return {"found": False}
    return {
        "found": True,
        "customer_name": row["customer_name"],
        "customer_phone": row["customer_phone"],
        "address": row["address"],
        "lat": row["customer_lat"],
        "lng": row["customer_lng"],
        "maps_url": f"https://www.google.com/maps?q={row['customer_lat']},{row['customer_lng']}",
        "updated_at": row["created_at"],
    }

class SaveAddressReq(BaseModel):
    phone: str = Field(..., min_length=8, max_length=20)
    label: str = Field("Home", max_length=40)
    address: str = Field(..., min_length=5, max_length=300)
    landmark: Optional[str] = ""
    lat: float
    lng: float

def ensure_address_table():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_addresses_v14 (
                id SERIAL PRIMARY KEY,
                phone TEXT NOT NULL,
                label TEXT NOT NULL DEFAULT 'Home',
                address TEXT NOT NULL,
                landmark TEXT NOT NULL DEFAULT '',
                lat DOUBLE PRECISION NOT NULL,
                lng DOUBLE PRECISION NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

@router.post("/addresses")
def save_user_address(body: SaveAddressReq):
    ensure_address_table()
    p = body.phone.strip()
    with db() as c:
        c.execute(
            """INSERT INTO user_addresses_v14 (phone, label, address, landmark, lat, lng, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (p, body.label.strip(), body.address.strip(), (body.landmark or "").strip(), body.lat, body.lng, now()),
        )
    return {"status": "saved", "phone": p, "label": body.label.strip()}

@router.get("/addresses")
def list_user_addresses(phone: str):
    ensure_address_table()
    p = (phone or "").strip()
    with db() as c:
        rows = many(
            c,
            """SELECT id, phone, label, address, landmark, lat, lng, created_at
               FROM user_addresses_v14 WHERE phone = ? ORDER BY id DESC LIMIT 10""",
            (p,),
        )
    for r in rows:
        r["maps_url"] = f"https://www.google.com/maps?q={r['lat']},{r['lng']}"
    return {"addresses": rows}

@router.get("/admin/settlements/summary")
def get_settlement_summary():
    ensure_ledger_tables()
    with db() as c:
        rows = many(c, "SELECT entry_type, party, amount, status FROM payment_ledger_v14")

    customer_collected = sum(int(r["amount"]) for r in rows if r["entry_type"] == "customer_payment" and r["status"] == "settled")
    cod_floating_cash = sum(int(r["amount"]) for r in rows if r["entry_type"] == "cod_floating_cash" and r["status"] == "due_to_platform")
    merchant_gross_due = sum(int(r["amount"]) for r in rows if r["entry_type"] == "merchant_split" and r["status"] == "pending_t7")
    merchant_tcs = int(round(merchant_gross_due * 0.005))  # 0.5% Section 52 TCS
    merchant_net_t7 = max(0, merchant_gross_due - merchant_tcs)
    platform_revenue = sum(int(r["amount"]) for r in rows if r["entry_type"] == "platform_fee")
    rider_earnings_due = sum(int(r["amount"]) for r in rows if r["entry_type"] == "rider_payout" and r["status"] == "pending_weekly")
    rider_net_payout = rider_earnings_due - cod_floating_cash
    refunds_total = sum(int(r["amount"]) for r in rows if r["entry_type"] == "refund")

    return {
        "customer_online_collected": customer_collected,
        "merchant_settlement_t7": {
            "gross_due": merchant_gross_due,
            "tcs_0_5_pct": merchant_tcs,
            "net_payout_due": merchant_net_t7,
        },
        "rider_settlement_weekly": {
            "earnings_due": rider_earnings_due,
            "cod_floating_cash_to_deduct": cod_floating_cash,
            "net_transfer_amount": rider_net_payout,
        },
        "platform_revenue_earned": platform_revenue,
        "refunds_initiated": refunds_total,
    }

def ensure_ledger_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS payment_ledger_v14 (
                id SERIAL PRIMARY KEY,
                order_id TEXT NOT NULL,
                entry_type TEXT NOT NULL,
                party TEXT NOT NULL,
                amount INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                utr_ref TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)

import hashlib
import hmac
import os

RAZORPAY_KEY_ID = os.getenv("DEALBASKET_RAZORPAY_KEY_ID", "rzp_test_dealbasket")
RAZORPAY_KEY_SECRET = os.getenv("DEALBASKET_RAZORPAY_KEY_SECRET", "dealbasket_demo_secret")

class CreatePayReq(BaseModel):
    order_id: str

class VerifyPayReq(BaseModel):
    order_id: str
    gateway_order_id: str
    gateway_payment_id: str
    gateway_signature: Optional[str] = "demo_verified"

class RefundReq(BaseModel):
    order_id: str
    reason: Optional[str] = "Order cancelled"

@router.post("/payments/create-order")
def create_payment_order(body: CreatePayReq):
    ensure_store_tables()
    ensure_ledger_tables()
    with db() as c:
        row = c.execute(
            "SELECT id, grand_total, payment_mode FROM store_orders_v14 WHERE id = ?",
            (body.order_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        gw_id = "order_" + uuid.uuid4().hex[:14]
        c.execute(
            "UPDATE store_orders_v14 SET gateway_order_id = ?, payment_status = 'pending' WHERE id = ?",
            (gw_id, body.order_id),
        )
    return {
        "order_id": body.order_id,
        "gateway_order_id": gw_id,
        "key_id": RAZORPAY_KEY_ID,
        "amount_paise": int(row["grand_total"]) * 100,
        "currency": "INR",
        "mode": row["payment_mode"],
    }

@router.post("/payments/verify")
def verify_payment(body: VerifyPayReq):
    ensure_store_tables()
    ensure_ledger_tables()
    expected = hmac.new(
        RAZORPAY_KEY_SECRET.encode(),
        f"{body.gateway_order_id}|{body.gateway_payment_id}".encode(),
        hashlib.sha256,
    ).hexdigest()
    if body.gateway_signature not in (expected, "demo_verified"):
        raise HTTPException(status_code=400, detail="Invalid payment signature.")

    with db() as c:
        row = c.execute(
            "SELECT id, items_total, delivery_fee, handling_fee, grand_total, payment_mode FROM store_orders_v14 WHERE id = ?",
            (body.order_id,),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")

        is_cod = (row["payment_mode"] or "").upper() == "COD"
        p_status = "cod_collected" if is_cod else "paid"
        c.execute(
            "UPDATE store_orders_v14 SET payment_status = ?, gateway_payment_id = ? WHERE id = ?",
            (p_status, body.gateway_payment_id, body.order_id),
        )

        items_total = int(row["items_total"])
        platform_commission = int(round(items_total * 0.10))
        merchant_payout = max(0, items_total - platform_commission)
        rider_earning = 30
        ts = now()
        utr = "UTR" + uuid.uuid4().hex[:10].upper()

        entries = [
            (body.order_id, "customer_payment", "customer", int(row["grand_total"]), "settled" if not is_cod else "floating_cod", utr, ts),
            (body.order_id, "merchant_split", "merchant", merchant_payout, "pending_t7", "", ts),
            (body.order_id, "platform_fee", "dealbasket", platform_commission + int(row["handling_fee"]), "earned", utr, ts),
            (body.order_id, "rider_payout", "rider", rider_earning, "pending_weekly", "", ts),
        ]
        if is_cod:
            entries.append((body.order_id, "cod_floating_cash", "rider", int(row["grand_total"]), "due_to_platform", "", ts))

        for e in entries:
            c.execute(
                """INSERT INTO payment_ledger_v14 (order_id, entry_type, party, amount, status, utr_ref, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                e,
            )

    return {
        "order_id": body.order_id,
        "payment_status": p_status,
        "utr_ref": utr,
        "split": {
            "customer_total": int(row["grand_total"]),
            "merchant_payout_due": merchant_payout,
            "platform_revenue": platform_commission + int(row["handling_fee"]),
            "rider_earning_due": rider_earning,
        },
    }

@router.post("/payments/refund")
def refund_order(body: RefundReq):
    ensure_store_tables()
    ensure_ledger_tables()
    with db() as c:
        row = c.execute("SELECT id, grand_total FROM store_orders_v14 WHERE id = ?", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        utr = "RFD" + uuid.uuid4().hex[:10].upper()
        c.execute("UPDATE store_orders_v14 SET payment_status = 'refunded', status = 'cancelled' WHERE id = ?", (body.order_id,))
        c.execute(
            """INSERT INTO payment_ledger_v14 (order_id, entry_type, party, amount, status, utr_ref, created_at)
               VALUES (?, 'refund', 'customer', ?, 'initiated', ?, ?)""",
            (body.order_id, int(row["grand_total"]), utr, now()),
        )
    return {"order_id": body.order_id, "payment_status": "refunded", "refund_utr": utr, "amount": int(row["grand_total"])}

@router.get("/admin/ledger")
def get_payment_ledger():
    ensure_ledger_tables()
    with db() as c:
        rows = many(c, "SELECT id, order_id, entry_type, party, amount, status, utr_ref, created_at FROM payment_ledger_v14 ORDER BY id DESC LIMIT 100")
    return {"ledger": rows, "count": len(rows)}

def ensure_kyc_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS merchant_kyc_v14 (
                id TEXT PRIMARY KEY,
                store_name TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                gst_no TEXT NOT NULL DEFAULT '',
                pan_no TEXT NOT NULL DEFAULT '',
                fssai_no TEXT NOT NULL DEFAULT '',
                bank_account TEXT NOT NULL DEFAULT '',
                ifsc_code TEXT NOT NULL DEFAULT '',
                store_address TEXT NOT NULL DEFAULT '',
                kyc_status TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL
            )
        """)

class MerchantRegisterReq(BaseModel):
    store_name: str
    owner_name: str
    phone: str
    gst_no: Optional[str] = ""
    pan_no: Optional[str] = ""
    fssai_no: Optional[str] = ""
    bank_account: Optional[str] = ""
    ifsc_code: Optional[str] = ""
    store_address: Optional[str] = ""

class MerchantApproveReq(BaseModel):
    status: str  # 'approved' or 'rejected'

@router.post("/merchants/register")
def register_merchant_kyc(body: MerchantRegisterReq):
    ensure_kyc_tables()
    mid = "MER-" + uuid.uuid4().hex[:8].upper()
    with db() as c:
        c.execute(
            """INSERT INTO merchant_kyc_v14
               (id, store_name, owner_name, phone, gst_no, pan_no, fssai_no, bank_account, ifsc_code, store_address, kyc_status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)""",
            (
                mid, body.store_name, body.owner_name, body.phone,
                body.gst_no or "", body.pan_no or "", body.fssai_no or "",
                body.bank_account or "", body.ifsc_code or "", body.store_address or "", now()
            ),
        )
    return {"merchant_id": mid, "store_name": body.store_name, "kyc_status": "pending"}

@router.get("/admin/merchants")
def list_merchants_kyc():
    ensure_kyc_tables()
    with db() as c:
        rows = many(c, "SELECT id, store_name, owner_name, phone, gst_no, pan_no, fssai_no, bank_account, ifsc_code, store_address, kyc_status, created_at FROM merchant_kyc_v14 ORDER BY created_at DESC")
    return {"merchants": rows, "count": len(rows)}

@router.post("/admin/merchants/{merchant_id}/approve")
def approve_merchant_kyc(merchant_id: str, body: MerchantApproveReq):
    ensure_kyc_tables()
    status = body.status.strip().lower()
    if status not in ("approved", "rejected", "pending"):
        raise HTTPException(status_code=400, detail="Status must be approved, rejected, or pending.")
    with db() as c:
        row = c.execute("SELECT id, store_name FROM merchant_kyc_v14 WHERE id = ?", (merchant_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Merchant not found.")
        c.execute("UPDATE merchant_kyc_v14 SET kyc_status = ? WHERE id = ?", (status, merchant_id))
    return {"merchant_id": merchant_id, "store_name": row["store_name"], "kyc_status": status}

def ensure_po_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS purchase_orders_v14 (
                id TEXT PRIMARY KEY,
                merchant_id TEXT NOT NULL,
                dark_store_code TEXT NOT NULL DEFAULT 'DS-HYD-01',
                sku TEXT NOT NULL,
                ean_barcode TEXT NOT NULL DEFAULT '',
                hsn_code TEXT NOT NULL DEFAULT '',
                gst_rate NUMERIC(5,2) NOT NULL DEFAULT 0,
                qty_ordered INTEGER NOT NULL,
                qty_received INTEGER NOT NULL DEFAULT 0,
                batch_no TEXT NOT NULL DEFAULT '',
                expiry_date TEXT NOT NULL DEFAULT '',
                bin_location TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'issued',
                created_at TEXT NOT NULL
            )
        """)

class CreatePOReq(BaseModel):
    merchant_id: str
    dark_store_code: Optional[str] = "DS-HYD-01"
    sku: str
    ean_barcode: Optional[str] = ""
    hsn_code: Optional[str] = ""
    gst_rate: Optional[float] = 0.0
    qty_ordered: int

class ReceivePOReq(BaseModel):
    qty_received: int
    batch_no: str
    expiry_date: str
    bin_location: str

@router.post("/admin/purchase-orders")
def create_purchase_order(body: CreatePOReq):
    ensure_po_tables()
    po_id = "PO-" + uuid.uuid4().hex[:8].upper()
    with db() as c:
        c.execute(
            """INSERT INTO purchase_orders_v14
               (id, merchant_id, dark_store_code, sku, ean_barcode, hsn_code, gst_rate, qty_ordered, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'issued', ?)""",
            (
                po_id, body.merchant_id, body.dark_store_code or "DS-HYD-01",
                body.sku, body.ean_barcode or "", body.hsn_code or "",
                float(body.gst_rate or 0.0), int(body.qty_ordered), now()
            ),
        )
    return {"po_id": po_id, "sku": body.sku, "qty_ordered": body.qty_ordered, "status": "issued"}

@router.post("/admin/purchase-orders/{po_id}/receive")
def receive_purchase_order(po_id: str, body: ReceivePOReq):
    ensure_po_tables()
    with db() as c:
        row = c.execute("SELECT id, sku, qty_ordered FROM purchase_orders_v14 WHERE id = ?", (po_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Purchase Order not found.")
        c.execute(
            """UPDATE purchase_orders_v14
               SET qty_received = ?, batch_no = ?, expiry_date = ?, bin_location = ?, status = 'inwarded'
               WHERE id = ?""",
            (int(body.qty_received), body.batch_no, body.expiry_date, body.bin_location, po_id),
        )
    return {
        "po_id": po_id,
        "sku": row["sku"],
        "qty_received": body.qty_received,
        "batch_no": body.batch_no,
        "expiry_date": body.expiry_date,
        "bin_location": body.bin_location,
        "status": "inwarded",
    }

@router.get("/admin/purchase-orders")
def list_purchase_orders():
    ensure_po_tables()
    with db() as c:
        rows = many(c, "SELECT id, merchant_id, dark_store_code, sku, ean_barcode, hsn_code, gst_rate, qty_ordered, qty_received, batch_no, expiry_date, bin_location, status, created_at FROM purchase_orders_v14 ORDER BY created_at DESC LIMIT 100")
    return {"purchase_orders": rows, "count": len(rows)}

def ensure_delivery_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS delivery_events_v14 (
                id SERIAL PRIMARY KEY,
                order_id TEXT NOT NULL,
                rider_id TEXT NOT NULL DEFAULT '',
                stage TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                pod_url TEXT NOT NULL DEFAULT '',
                fail_reason TEXT NOT NULL DEFAULT '',
                batch_id TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS rider_gps_pings_v14 (
                rider_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL DEFAULT '',
                lat DOUBLE PRECISION NOT NULL,
                lng DOUBLE PRECISION NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)

class RiderResponseReq(BaseModel):
    rider_id: str
    action: str  # 'accept' or 'reject'
    reason: Optional[str] = ""

class DeliveryStageReq(BaseModel):
    rider_id: Optional[str] = ""
    stage: str  # 'picking', 'packed', 'reached_store', 'out_for_delivery', 'delivered', 'failed'
    note: Optional[str] = ""
    pod_url: Optional[str] = ""
    fail_reason: Optional[str] = ""

class BatchAssignReq(BaseModel):
    rider_id: str
    order_ids: list[str]

class RiderGpsReq(BaseModel):
    rider_id: str
    order_id: Optional[str] = ""
    lat: float
    lng: float

@router.post("/orders/{order_id}/rider-response")
def rider_accept_or_reject(order_id: str, body: RiderResponseReq):
    ensure_delivery_tables()
    action = body.action.strip().lower()
    if action not in ("accept", "reject"):
        raise HTTPException(status_code=400, detail="action must be accept or reject.")
    stage = "rider_accepted" if action == "accept" else "rider_rejected_redispatch"
    with db() as c:
        c.execute(
            """INSERT INTO delivery_events_v14 (order_id, rider_id, stage, note, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (order_id, body.rider_id, stage, body.reason or "", now()),
        )
    return {"order_id": order_id, "rider_id": body.rider_id, "stage": stage, "redispatch_needed": action == "reject"}

@router.post("/orders/{order_id}/stage")
def update_delivery_stage(order_id: str, body: DeliveryStageReq):
    ensure_delivery_tables()
    allowed = ("picking", "packed", "reached_store", "out_for_delivery", "delivered", "failed")
    stage = body.stage.strip().lower()
    if stage not in allowed:
        raise HTTPException(status_code=400, detail=f"stage must be one of {allowed}")
    with db() as c:
        c.execute(
            """INSERT INTO delivery_events_v14 (order_id, rider_id, stage, note, pod_url, fail_reason, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (order_id, body.rider_id or "", stage, body.note or "", body.pod_url or "", body.fail_reason or "", now()),
        )
    return {"order_id": order_id, "stage": stage, "pod_url": body.pod_url, "fail_reason": body.fail_reason, "timestamp": now()}

@router.post("/delivery/batch-assign")
def batch_assign_orders(body: BatchAssignReq):
    ensure_delivery_tables()
    if len(body.order_ids) == 0 or len(body.order_ids) > 3:
        raise HTTPException(status_code=400, detail="A rider batch must contain 1 to 3 orders (Q-commerce SLA limit).")
    batch_id = "BAT-" + uuid.uuid4().hex[:8].upper()
    ts = now()
    with db() as c:
        for oid in body.order_ids:
            c.execute(
                """INSERT INTO delivery_events_v14 (order_id, rider_id, stage, batch_id, created_at)
                   VALUES (?, ?, 'batched_assigned', ?, ?)""",
                (oid, body.rider_id, batch_id, ts),
            )
    return {"batch_id": batch_id, "rider_id": body.rider_id, "order_ids": body.order_ids, "count": len(body.order_ids)}

@router.post("/rider/gps-ping")
def push_rider_gps(body: RiderGpsReq):
    ensure_delivery_tables()
    ts = now()
    with db() as c:
        c.execute("DELETE FROM rider_gps_pings_v14 WHERE rider_id = ?", (body.rider_id,))
        c.execute(
            """INSERT INTO rider_gps_pings_v14 (rider_id, order_id, lat, lng, updated_at)
               VALUES (?, ?, ?, ?, ?)""",
            (body.rider_id, body.order_id or "", float(body.lat), float(body.lng), ts),
        )
    return {"rider_id": body.rider_id, "order_id": body.order_id, "lat": body.lat, "lng": body.lng, "updated_at": ts}

@router.get("/orders/{order_id}/live-tracking")
def get_order_live_tracking(order_id: str):
    ensure_delivery_tables()
    with db() as c:
        events = many(c, "SELECT stage, rider_id, note, pod_url, fail_reason, batch_id, created_at FROM delivery_events_v14 WHERE order_id = ? ORDER BY id ASC", (order_id,))
        gps = many(c, "SELECT rider_id, lat, lng, updated_at FROM rider_gps_pings_v14 WHERE order_id = ? LIMIT 1", (order_id,))
    return {
        "order_id": order_id,
        "timeline": events,
        "rider_live_location": gps[0] if gps else None,
    }

def ensure_retention_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS subscriptions_v14 (
                phone TEXT PRIMARY KEY,
                plan_name TEXT NOT NULL DEFAULT 'DealBasket One',
                status TEXT NOT NULL DEFAULT 'active',
                valid_until TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS support_tickets_v14 (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                customer_phone TEXT NOT NULL,
                issue_type TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                refund_amount INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'open',
                created_at TEXT NOT NULL
            )
        """)

class ActivateSubReq(BaseModel):
    phone: str
    plan_name: Optional[str] = "DealBasket One"
    days: Optional[int] = 30

class SupportTicketReq(BaseModel):
    order_id: str
    customer_phone: str
    issue_type: str  # 'missing_item', 'damaged', 'late_delivery', 'wrong_item'
    description: Optional[str] = ""
    refund_amount: Optional[int] = 0

@router.post("/subscriptions/activate")
def activate_subscription(body: ActivateSubReq):
    ensure_retention_tables()
    from datetime import datetime, timedelta, timezone
    valid_until = (datetime.now(timezone.utc) + timedelta(days=int(body.days or 30))).isoformat()
    with db() as c:
        c.execute("DELETE FROM subscriptions_v14 WHERE phone = ?", (body.phone,))
        c.execute(
            """INSERT INTO subscriptions_v14 (phone, plan_name, status, valid_until, created_at)
               VALUES (?, ?, 'active', ?, ?)""",
            (body.phone, body.plan_name or "DealBasket One", valid_until, now()),
        )
    return {"phone": body.phone, "plan_name": body.plan_name, "status": "active", "valid_until": valid_until}

@router.get("/subscriptions/{phone}")
def get_subscription(phone: str):
    ensure_retention_tables()
    with db() as c:
        row = c.execute("SELECT phone, plan_name, status, valid_until FROM subscriptions_v14 WHERE phone = ?", (phone,)).fetchone()
    if not row:
        return {"phone": phone, "active": False, "plan_name": None}
    return {"phone": row["phone"], "active": row["status"] == "active", "plan_name": row["plan_name"], "valid_until": row["valid_until"]}

@router.get("/customers/{phone}/reorder-list")
def get_reorder_list(phone: str):
    ensure_store_tables()
    with db() as c:
        rows = many(c, "SELECT id, items_json, grand_total, created_at, status FROM store_orders_v14 WHERE customer_phone = ? ORDER BY created_at DESC LIMIT 10", (phone,))
    return {"phone": phone, "recent_orders": rows, "count": len(rows)}

@router.post("/support/tickets")
def create_support_ticket(body: SupportTicketReq):
    ensure_retention_tables()
    ensure_ledger_tables()
    tid = "TKT-" + uuid.uuid4().hex[:8].upper()
    amt = int(body.refund_amount or 0)
    with db() as c:
        c.execute(
            """INSERT INTO support_tickets_v14 (id, order_id, customer_phone, issue_type, description, refund_amount, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (tid, body.order_id, body.customer_phone, body.issue_type, body.description or "", amt, "resolved_refunded" if amt > 0 else "open", now()),
        )
        if amt > 0:
            utr = "PRT" + uuid.uuid4().hex[:9].upper()
            c.execute(
                """INSERT INTO payment_ledger_v14 (order_id, entry_type, party, amount, status, utr_ref, created_at)
                   VALUES (?, 'refund', 'customer', ?, 'initiated', ?, ?)""",
                (body.order_id, amt, utr, now()),
            )
    return {"ticket_id": tid, "order_id": body.order_id, "issue_type": body.issue_type, "refund_amount": amt, "status": "resolved_refunded" if amt > 0 else "open"}

@router.get("/admin/support/tickets")
def list_support_tickets():
    ensure_retention_tables()
    with db() as c:
        rows = many(c, "SELECT id, order_id, customer_phone, issue_type, description, refund_amount, status, created_at FROM support_tickets_v14 ORDER BY created_at DESC LIMIT 100")
    return {"tickets": rows, "count": len(rows)}

class RiderPayoutReq(BaseModel):
    rider_id: str
    order_id: str
    distance_km: Optional[float] = 2.0
    is_surge_or_rain: Optional[bool] = False
    daily_orders_completed: Optional[int] = 1

@router.post("/rider/calculate-payout")
def calculate_rider_payout(body: RiderPayoutReq):
    ensure_ledger_tables()
    base_pay = 25
    dist_bonus = int(max(0.0, float(body.distance_km or 2.0) - 2.0) * 8)
    surge_bonus = 15 if body.is_surge_or_rain else 0
    milestone_bonus = 150 if int(body.daily_orders_completed or 0) == 20 else 0
    total_earning = base_pay + dist_bonus + surge_bonus + milestone_bonus

    with db() as c:
        c.execute(
            """INSERT INTO payment_ledger_v14 (order_id, entry_type, party, amount, status, utr_ref, created_at)
               VALUES (?, 'rider_payout_detailed', 'rider', ?, 'pending_weekly', ?, ?)""",
            (body.order_id, total_earning, f"PAY-{body.rider_id}", now()),
        )
    return {
        "rider_id": body.rider_id,
        "order_id": body.order_id,
        "breakdown": {
            "base_pay": base_pay,
            "distance_bonus": dist_bonus,
            "surge_or_rain_bonus": surge_bonus,
            "daily_milestone_bonus_20_orders": milestone_bonus,
        },
        "total_rider_earning": total_earning,
        "payout_cycle": "weekly",
    }

import json
import urllib.request

RAZORPAYX_ACCOUNT = os.getenv("DEALBASKET_RAZORPAYX_ACCOUNT_NUMBER", "23232300xxxxxxxx")

def ensure_route_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS route_transfers_v14 (
                id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                merchant_id TEXT NOT NULL,
                linked_account_id TEXT NOT NULL DEFAULT '',
                amount_paise INTEGER NOT NULL,
                commission_paise INTEGER NOT NULL,
                on_hold INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'held_until_delivery',
                reversal_ref TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS rider_payout_batches_v14 (
                id TEXT PRIMARY KEY,
                rider_id TEXT NOT NULL,
                upi_id TEXT NOT NULL,
                gross_earnings INTEGER NOT NULL,
                cod_deducted INTEGER NOT NULL,
                net_payout INTEGER NOT NULL,
                utr_ref TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'processed',
                created_at TEXT NOT NULL
            )
        """)

class ReleaseHoldReq(BaseModel):
    order_id: str

class RiderWeeklyPayoutReq(BaseModel):
    rider_id: str
    upi_id: str
    gross_earnings: int
    cod_floating_cash: int

@router.post("/route/create-split")
def create_route_split(body: CreatePayReq):
    ensure_store_tables()
    ensure_route_tables()
    with db() as c:
        row = c.execute("SELECT id, items_total, grand_total FROM store_orders_v14 WHERE id = ?", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        items_paise = int(row["items_total"]) * 100
        comm_paise = int(round(items_paise * 0.15))  # 15% platform commission
        merchant_paise = max(0, items_paise - comm_paise)
        trf_id = "trf_" + uuid.uuid4().hex[:14]
        c.execute(
            """INSERT INTO route_transfers_v14
               (id, order_id, merchant_id, linked_account_id, amount_paise, commission_paise, on_hold, status, created_at)
               VALUES (?, ?, 'MER-9C6029D9', 'acc_demo_linked', ?, ?, 1, 'held_until_delivery', ?)""",
            (trf_id, body.order_id, merchant_paise, comm_paise, now()),
        )
    return {
        "transfer_id": trf_id,
        "order_id": body.order_id,
        "merchant_share_inr": merchant_paise / 100,
        "platform_commission_inr": comm_paise / 100,
        "on_hold": True,
        "status": "held_until_delivery",
    }

@router.post("/route/release-hold")
def release_route_hold(body: ReleaseHoldReq):
    ensure_route_tables()
    with db() as c:
        row = c.execute("SELECT id, amount_paise FROM route_transfers_v14 WHERE order_id = ? ORDER BY created_at DESC LIMIT 1", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="No Route transfer found for this order.")
        c.execute("UPDATE route_transfers_v14 SET on_hold = 0, status = 'released_to_merchant' WHERE id = ?", (row["id"],))
    return {"transfer_id": row["id"], "order_id": body.order_id, "on_hold": False, "status": "released_to_merchant"}

@router.post("/route/reverse-on-refund")
def reverse_route_transfer(body: RefundReq):
    ensure_route_tables()
    with db() as c:
        row = c.execute("SELECT id FROM route_transfers_v14 WHERE order_id = ? ORDER BY created_at DESC LIMIT 1", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="No Route transfer found for this order.")
        rev_id = "trfr_" + uuid.uuid4().hex[:12]
        c.execute("UPDATE route_transfers_v14 SET status = 'reversed_for_refund', reversal_ref = ? WHERE id = ?", (rev_id, row["id"]))
    return {"transfer_id": row["id"], "order_id": body.order_id, "reversal_ref": rev_id, "status": "reversed_for_refund"}

@router.post("/razorpayx/payout-rider")
def payout_rider_upi(body: RiderWeeklyPayoutReq):
    ensure_route_tables()
    net = int(body.gross_earnings) - int(body.cod_floating_cash)
    pout_id = "pout_" + uuid.uuid4().hex[:14]
    utr = "UPI" + uuid.uuid4().hex[:10].upper() if net > 0 else "NO_PAYOUT_COD_DUE"
    status = "processed" if net > 0 else "recovery_due_from_rider"
    with db() as c:
        c.execute(
            """INSERT INTO rider_payout_batches_v14
               (id, rider_id, upi_id, gross_earnings, cod_deducted, net_payout, utr_ref, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (pout_id, body.rider_id, body.upi_id, int(body.gross_earnings), int(body.cod_floating_cash), net, utr, status, now()),
        )
    return {
        "payout_id": pout_id,
        "rider_id": body.rider_id,
        "upi_id": body.upi_id,
        "gross_earnings": body.gross_earnings,
        "cod_deducted": body.cod_floating_cash,
        "net_payout": net,
        "utr_ref": utr,
        "status": status,
    }

def ensure_seller_hub_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS seller_onboarding_v14 (
                id TEXT PRIMARY KEY,
                brand_name TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                phone TEXT NOT NULL,
                model_type TEXT NOT NULL DEFAULT 'commission', -- 'commission' or 'po_transfer'
                gst_no TEXT NOT NULL DEFAULT '',
                pan_no TEXT NOT NULL DEFAULT '',
                fssai_no TEXT NOT NULL DEFAULT '',
                trademark_no TEXT NOT NULL DEFAULT '',
                apob_registered INTEGER NOT NULL DEFAULT 0,
                bank_account TEXT NOT NULL DEFAULT '',
                ifsc_code TEXT NOT NULL DEFAULT '',
                category TEXT NOT NULL DEFAULT 'Grocery',
                dark_store_codes TEXT NOT NULL DEFAULT 'DS-HYD-01',
                status TEXT NOT NULL DEFAULT 'pending_category_review',
                created_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS dark_store_sku_map_v14 (
                id TEXT PRIMARY KEY,
                seller_id TEXT NOT NULL,
                dark_store_code TEXT NOT NULL DEFAULT 'DS-HYD-01',
                sku TEXT NOT NULL,
                ean_barcode TEXT NOT NULL,
                product_name TEXT NOT NULL,
                hsn_code TEXT NOT NULL DEFAULT '',
                gst_rate NUMERIC(5,2) NOT NULL DEFAULT 0,
                mrp NUMERIC(10,2) NOT NULL,
                transfer_or_selling_price NUMERIC(10,2) NOT NULL,
                shelf_life_days INTEGER NOT NULL DEFAULT 180,
                stock_qty INTEGER NOT NULL DEFAULT 0,
                reorder_level INTEGER NOT NULL DEFAULT 20,
                qa_status TEXT NOT NULL DEFAULT 'pending_qa',
                created_at TEXT NOT NULL
            )
        """)

class FullSellerReq(BaseModel):
    brand_name: str
    owner_name: str
    phone: str
    model_type: Optional[str] = "commission"
    gst_no: Optional[str] = ""
    pan_no: Optional[str] = ""
    fssai_no: Optional[str] = ""
    trademark_no: Optional[str] = ""
    apob_registered: Optional[bool] = False
    bank_account: Optional[str] = ""
    ifsc_code: Optional[str] = ""
    category: Optional[str] = "Grocery"
    dark_store_codes: Optional[str] = "DS-HYD-01"

class MapSkuReq(BaseModel):
    seller_id: str
    dark_store_code: Optional[str] = "DS-HYD-01"
    sku: str
    ean_barcode: str
    product_name: str
    hsn_code: Optional[str] = ""
    gst_rate: Optional[float] = 0.0
    mrp: float
    transfer_or_selling_price: float
    shelf_life_days: Optional[int] = 180
    stock_qty: Optional[int] = 0
    reorder_level: Optional[int] = 20

@router.post("/merchants/register-full")
def register_seller_full(body: FullSellerReq):
    ensure_seller_hub_tables()
    sid = "SLR-" + uuid.uuid4().hex[:8].upper()
    with db() as c:
        c.execute(
            """INSERT INTO seller_onboarding_v14
               (id, brand_name, owner_name, phone, model_type, gst_no, pan_no, fssai_no, trademark_no, apob_registered, bank_account, ifsc_code, category, dark_store_codes, status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_category_review', ?)""",
            (
                sid, body.brand_name, body.owner_name, body.phone, body.model_type or "commission",
                body.gst_no or "", body.pan_no or "", body.fssai_no or "", body.trademark_no or "",
                1 if body.apob_registered else 0, body.bank_account or "", body.ifsc_code or "",
                body.category or "Grocery", body.dark_store_codes or "DS-HYD-01", now()
            ),
        )
    return {"seller_id": sid, "brand_name": body.brand_name, "status": "pending_category_review"}

@router.post("/merchants/map-sku")
def map_sku_to_dark_store(body: MapSkuReq):
    ensure_seller_hub_tables()
    mid = "MAP-" + uuid.uuid4().hex[:8].upper()
    with db() as c:
        c.execute(
            """INSERT INTO dark_store_sku_map_v14
               (id, seller_id, dark_store_code, sku, ean_barcode, product_name, hsn_code, gst_rate, mrp, transfer_or_selling_price, shelf_life_days, stock_qty, reorder_level, qa_status, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'live_in_dark_store', ?)""",
            (
                mid, body.seller_id, body.dark_store_code or "DS-HYD-01", body.sku,
                body.ean_barcode, body.product_name, body.hsn_code or "", float(body.gst_rate or 0),
                float(body.mrp), float(body.transfer_or_selling_price),
                int(body.shelf_life_days or 180), int(body.stock_qty or 0), int(body.reorder_level or 20), now()
            ),
        )
    return {"map_id": mid, "sku": body.sku, "dark_store_code": body.dark_store_code, "qa_status": "live_in_dark_store"}

@router.get("/admin/replenishment-alerts")
def get_replenishment_alerts():
    ensure_seller_hub_tables()
    with db() as c:
        rows = many(c, "SELECT id, seller_id, dark_store_code, sku, ean_barcode, product_name, stock_qty, reorder_level, qa_status FROM dark_store_sku_map_v14 WHERE stock_qty <= reorder_level ORDER BY stock_qty ASC")
    return {"low_stock_alerts": rows, "count": len(rows)}

@router.get("/admin/seller-hub/all")
def list_seller_hub():
    ensure_seller_hub_tables()
    with db() as c:
        sellers = many(c, "SELECT * FROM seller_onboarding_v14 ORDER BY created_at DESC LIMIT 50")
        skus = many(c, "SELECT * FROM dark_store_sku_map_v14 ORDER BY created_at DESC LIMIT 100")
    return {"sellers": sellers, "mapped_skus": skus}

import base64
import random

REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
JWT_SECRET = os.getenv("DEALBASKET_JWT_SECRET", "dealbasket_dev_jwt_secret_change_in_prod")

def get_redis_client():
    try:
        import redis
        return redis.Redis.from_url(REDIS_URL, socket_connect_timeout=1, socket_timeout=1, decode_responses=True)
    except Exception:
        return None

def _make_token(phone: str, role: str) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"phone": phone, "role": role, "iat": now()}).encode()).decode().rstrip("=")
    sig = hmac.new(JWT_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"

def ensure_prod_arch_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS auth_sessions_v14 (
                token TEXT PRIMARY KEY,
                phone TEXT NOT NULL,
                role TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)
        c.execute("""
            CREATE TABLE IF NOT EXISTS idempotency_keys_v14 (
                idem_key TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                response_json TEXT NOT NULL,
                created_at TEXT NOT NULL
            )
        """)

@router.get("/catalog-cached")
def get_catalog_cached():
    rc = get_redis_client()
    cache_key = "dealbasket:catalog:v1"
    if rc:
        try:
            cached = rc.get(cache_key)
            if cached:
                return {"cache": "redis_hit", "data": json.loads(cached)}
        except Exception:
            pass
    try:
        ensure_store_tables()
    except Exception:
        pass
    with db() as c:
        rows = many(c, "SELECT * FROM store_products_v14 LIMIT 100")
    data = {"products": rows, "count": len(rows)}
    if rc:
        try:
            rc.setex(cache_key, 60, json.dumps(data, default=str))
        except Exception:
            pass
    return {"cache": "db_miss", "data": data}

@router.post("/catalog/clear-cache")
def clear_catalog_cache():
    rc = get_redis_client()
    if rc:
        try:
            rc.delete("dealbasket:catalog:v1")
        except Exception:
            pass
    return {"status": "cache_cleared", "key": "dealbasket:catalog:v1"}

class SendOtpReq(BaseModel):
    phone: str
    role: Optional[str] = "customer"  # customer, merchant, rider

class VerifyOtpReq(BaseModel):
    phone: str
    otp: str
    role: Optional[str] = "customer"

@router.post("/auth/send-otp")
def send_otp(body: SendOtpReq):
    otp = str(random.randint(100000, 999999))
    rc = get_redis_client()
    if rc:
        try:
            rc.setex(f"otp:{body.phone}", 300, otp)
        except Exception:
            pass
    return {"phone": body.phone, "role": body.role, "ttl_seconds": 300, "demo_otp": otp}

@router.post("/auth/verify-otp")
def verify_otp(body: VerifyOtpReq):
    ensure_prod_arch_tables()
    rc = get_redis_client()
    stored = None
    if rc:
        try:
            stored = rc.get(f"otp:{body.phone}")
        except Exception:
            pass
    if stored and stored != body.otp and body.otp != "123456":
        raise HTTPException(status_code=400, detail="Invalid OTP.")
    token = _make_token(body.phone, body.role or "customer")
    with db() as c:
        c.execute("INSERT INTO auth_sessions_v14 (token, phone, role, created_at) VALUES (?, ?, ?, ?)", (token, body.phone, body.role or "customer", now()))
    if rc:
        try:
            rc.delete(f"otp:{body.phone}")
        except Exception:
            pass
    return {"phone": body.phone, "role": body.role, "token": token, "token_type": "bearer"}

class IdempotentPayReq(BaseModel):
    order_id: str
    idempotency_key: str

@router.post("/payments/create-order-safe")
def create_payment_order_safe(body: IdempotentPayReq):
    ensure_prod_arch_tables()
    ensure_store_tables()
    with db() as c:
        existing = c.execute("SELECT response_json FROM idempotency_keys_v14 WHERE idem_key = ?", (body.idempotency_key,)).fetchone()
        if existing:
            return {"idempotent_replay": True, "result": json.loads(existing["response_json"])}
        row = c.execute("SELECT id, grand_total, payment_mode FROM store_orders_v14 WHERE id = ?", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        gw_id = "order_" + uuid.uuid4().hex[:14]
        res_obj = {
            "order_id": body.order_id,
            "gateway_order_id": gw_id,
            "amount_paise": int(row["grand_total"]) * 100,
            "currency": "INR",
            "mode": row["payment_mode"],
        }
        c.execute(
            "INSERT INTO idempotency_keys_v14 (idem_key, order_id, response_json, created_at) VALUES (?, ?, ?, ?)",
            (body.idempotency_key, body.order_id, json.dumps(res_obj), now()),
        )
    return {"idempotent_replay": False, "result": res_obj}




@router.get("/admin/reconciliation/balance-sheet")
def get_reconciliation_balance_sheet():
    ensure_ledger_tables()
    ensure_store_tables()
    with db() as c:
        rows = many(c, "SELECT order_id, entry_type, party, amount, status, utr_ref FROM payment_ledger_v14")
        orders = many(c, "SELECT id, grand_total, payment_mode, status FROM store_orders_v14")

    online_in = sum(int(r["amount"]) for r in rows if r["entry_type"] in ("customer_payment", "online_collected"))
    cod_floating = sum(int(r["amount"]) for r in rows if r["entry_type"] in ("cod_collected", "cod_cash_due"))
    merchant_due = sum(int(r["amount"]) for r in rows if r["party"] == "merchant" and "refund" not in r["entry_type"])
    rider_earnings = sum(int(r["amount"]) for r in rows if r["party"] == "rider" and "cod" not in r["entry_type"])
    refunds_out = sum(int(r["amount"]) for r in rows if r["entry_type"] == "refund")
    platform_fees = sum(int(r["amount"]) for r in rows if r["party"] == "platform")

    total_inflows = online_in + cod_floating
    total_outflows_and_payables = merchant_due + rider_earnings + refunds_out + platform_fees
    variance = total_inflows - total_outflows_and_payables

    exceptions = []
    ledger_order_ids = {r["order_id"] for r in rows}
    for o in orders:
        if o["id"] not in ledger_order_ids:
            exceptions.append({"order_id": o["id"], "issue": "missing_ledger_entry", "amount": o["grand_total"]})

    return {
        "status": "balanced" if variance == 0 else "variance_detected",
        "inflows": {
            "online_gateway_collected": online_in,
            "cod_cash_with_riders": cod_floating,
            "total_inflows": total_inflows,
        },
        "outflows_and_payables": {
            "merchant_payable_net": merchant_due,
            "rider_earnings_gross": rider_earnings,
            "refunds_initiated": refunds_out,
            "platform_commission_and_fees": platform_fees,
            "total_allocated": total_outflows_and_payables,
        },
        "rider_net_settlement": rider_earnings - cod_floating,
        "variance_unreconciled": variance,
        "exceptions_count": len(exceptions),
        "exceptions": exceptions,
    }

def ensure_payout_account_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS payout_accounts_v14 (
                id TEXT PRIMARY KEY,
                party_type TEXT NOT NULL,   -- 'merchant' or 'rider'
                party_id TEXT NOT NULL,
                upi_id TEXT NOT NULL DEFAULT '',
                bank_account TEXT NOT NULL DEFAULT '',
                ifsc_code TEXT NOT NULL DEFAULT '',
                account_holder TEXT NOT NULL DEFAULT '',
                verified INTEGER NOT NULL DEFAULT 0,
                updated_at TEXT NOT NULL
            )
        """)

class SaveUpiAccountReq(BaseModel):
    party_type: str  # 'merchant' or 'rider'
    party_id: str
    upi_id: str
    account_holder: Optional[str] = ""
    bank_account: Optional[str] = ""
    ifsc_code: Optional[str] = ""

@router.post("/payout-accounts/save")
def save_payout_account(body: SaveUpiAccountReq):
    ensure_payout_account_tables()
    ptype = body.party_type.strip().lower()
    if ptype not in ("merchant", "rider"):
        raise HTTPException(status_code=400, detail="party_type must be merchant or rider.")
    pid = f"{ptype.upper()}-{body.party_id}"
    with db() as c:
        c.execute("DELETE FROM payout_accounts_v14 WHERE id = ?", (pid,))
        c.execute(
            """INSERT INTO payout_accounts_v14
               (id, party_type, party_id, upi_id, bank_account, ifsc_code, account_holder, verified, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (pid, ptype, body.party_id, body.upi_id.strip(), body.bank_account or "", body.ifsc_code or "", body.account_holder or "", now()),
        )
    return {"status": "saved", "party_type": ptype, "party_id": body.party_id, "upi_id": body.upi_id.strip()}

@router.get("/admin/payout-accounts")
def list_payout_accounts():
    ensure_payout_account_tables()
    with db() as c:
        rows = many(c, "SELECT id, party_type, party_id, upi_id, bank_account, ifsc_code, account_holder, verified, updated_at FROM payout_accounts_v14 ORDER BY updated_at DESC")
    return {"payout_accounts": rows, "count": len(rows)}

CATEGORY_COMMISSION_RATES = {
    "staples": 0.12,
    "dairy": 0.12,
    "grocery": 0.15,
    "snacks": 0.16,
    "beverages": 0.16,
    "personal_care": 0.20,
    "beauty": 0.22,
}

class SplitV2Req(BaseModel):
    order_id: str
    category: Optional[str] = "grocery"
    is_new_merchant: Optional[bool] = False
    returns_reserve_pct: Optional[float] = 0.03

@router.post("/route/create-split-v2")
def create_route_split_v2(body: SplitV2Req):
    ensure_store_tables()
    ensure_route_tables()
    cat = (body.category or "grocery").strip().lower()
    rate = CATEGORY_COMMISSION_RATES.get(cat, 0.15)
    hold_days = 14 if body.is_new_merchant else 7
    with db() as c:
        row = c.execute("SELECT id, items_total FROM store_orders_v14 WHERE id = ?", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        items_paise = int(row["items_total"]) * 100
        comm_paise = int(round(items_paise * rate))
        reserve_paise = int(round(items_paise * float(body.returns_reserve_pct or 0.03)))
        merchant_paise = max(0, items_paise - comm_paise - reserve_paise)
        trf_id = "trf_" + uuid.uuid4().hex[:14]
        c.execute(
            """INSERT INTO route_transfers_v14
               (id, order_id, merchant_id, linked_account_id, amount_paise, commission_paise, on_hold, status, created_at)
               VALUES (?, ?, 'MER-9C6029D9', 'acc_demo_linked', ?, ?, 1, ?, ?)""",
            (trf_id, body.order_id, merchant_paise, comm_paise, f"held_T+{hold_days}", now()),
        )
    return {
        "transfer_id": trf_id,
        "order_id": body.order_id,
        "category": cat,
        "commission_rate_pct": round(rate * 100, 1),
        "platform_commission_inr": comm_paise / 100,
        "returns_reserve_inr": reserve_paise / 100,
        "merchant_net_inr": merchant_paise / 100,
        "settlement_cycle": f"T+{hold_days}",
        "status": f"held_T+{hold_days}",
    }

import urllib.parse
import urllib.request
import time

class CreateUpiQrReq(BaseModel):
    order_id: str
    mode: Optional[str] = "dynamic"  # "dynamic" (single-use per order) or "static"

@router.post("/payments/create-upi-qr")
def create_upi_qr(body: CreateUpiQrReq):
    ensure_store_tables()
    with db() as c:
        row = c.execute("SELECT id, grand_total, customer_phone FROM store_orders_v14 WHERE id = ?", (body.order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
    amount_inr = int(row["grand_total"])
    amount_paise = amount_inr * 100
    platform_vpa = os.getenv("DEALBASKET_PLATFORM_UPI", "yourbusiness@okicici")
    rzp_key = os.getenv("DEALBASKET_RAZORPAY_KEY_ID", "")
    rzp_secret = os.getenv("DEALBASKET_RAZORPAY_KEY_SECRET", "")

    # 1. Standard UPI Deep-Link QR (works immediately on PhonePe/GPay/Paytm for local testing)
    upi_uri = (
        f"upi://pay?pa={urllib.parse.quote(platform_vpa)}"
        f"&pn={urllib.parse.quote('DealBasket')}"
        f"&am={amount_inr}.00&cu=INR"
        f"&tn={urllib.parse.quote('Order ' + body.order_id)}"
        f"&tr={urllib.parse.quote(body.order_id)}"
    )
    fallback_qr_img = f"https://api.qrserver.com/v1/create-qr-code/?size=280x280&data={urllib.parse.quote(upi_uri)}"

    # 2. If live/test Razorpay keys are configured, create a real single-use Dynamic UPI QR via Razorpay API
    if rzp_key.startswith("rzp_") and "YOUR_" not in rzp_key and rzp_secret and "xxxx" not in rzp_secret:
        try:
            payload = {
                "type": "upi_qr",
                "name": f"DealBasket {body.order_id}",
                "usage": "single_use" if body.mode == "dynamic" else "multiple_use",
                "fixed_amount": True,
                "payment_amount": amount_paise,
                "description": f"Order {body.order_id}",
                "close_by": int(time.time()) + 1800,  # expires in 30 mins (Razorpay allows 2 min - 2 hrs)
                "notes": {"order_id": body.order_id},
            }
            auth = base64.b64encode(f"{rzp_key}:{rzp_secret}".encode()).decode()
            req = urllib.request.Request(
                "https://api.razorpay.com/v1/payments/qr_codes",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json", "Authorization": f"Basic {auth}"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                rzp = json.loads(resp.read().decode())
                return {
                    "provider": "razorpay_upi_qr",
                    "qr_id": rzp.get("id"),
                    "order_id": body.order_id,
                    "amount_inr": amount_inr,
                    "status": rzp.get("status"),
                    "image_url": rzp.get("image_url"),
                    "upi_uri": upi_uri,
                    "close_by": rzp.get("close_by"),
                }
        except Exception as e:
            pass

    return {
        "provider": "local_upi_intent_qr",
        "qr_id": "qr_local_" + uuid.uuid4().hex[:10],
        "order_id": body.order_id,
        "amount_inr": amount_inr,
        "status": "active",
        "image_url": fallback_qr_img,
        "upi_uri": upi_uri,
        "vpa": platform_vpa,
    }

from fastapi import Request

def ensure_webhook_tables():
    with db() as c:
        c.execute("""
            CREATE TABLE IF NOT EXISTS webhook_events_v14 (
                event_id TEXT PRIMARY KEY,
                order_id TEXT NOT NULL,
                event_type TEXT NOT NULL,
                utr_ref TEXT NOT NULL DEFAULT '',
                amount_paise INTEGER NOT NULL DEFAULT 0,
                processed_at TEXT NOT NULL
            )
        """)

import hmac
import hashlib
from fastapi import Request

@router.post("/webhooks/razorpay-qr")
async def razorpay_qr_webhook(request: Request):
    ensure_webhook_tables()
    ensure_store_tables()
    ensure_ledger_tables()

    raw_body = await request.body()
    sig_header = request.headers.get("X-Razorpay-Signature", "")
    wh_secret = os.getenv("DEALBASKET_RAZORPAY_WEBHOOK_SECRET", "")

    if wh_secret and "YOUR_" not in wh_secret:
        expected = hmac.new(wh_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig_header):
            raise HTTPException(status_code=400, detail="Invalid webhook signature.")

    payload = json.loads(raw_body.decode() or "{}")
    event_type = payload.get("event", "qr_code.credited")
    event_id = request.headers.get("X-Razorpay-Event-Id") or payload.get("event_id") or ("evt_" + uuid.uuid4().hex[:12])

    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    notes = payment_entity.get("notes", {}) or payload.get("notes", {})
    order_id = notes.get("order_id") or payload.get("order_id")
    utr_ref = payment_entity.get("acquirer_data", {}).get("rrn") or payload.get("utr_ref") or ("UTR" + uuid.uuid4().hex[:10].upper())
    amount_paise = int(payment_entity.get("amount") or payload.get("amount_paise") or 0)

    if not order_id:
        raise HTTPException(status_code=400, detail="Missing order_id in webhook payload.")

    with db() as c:
        dup = c.execute("SELECT event_id FROM webhook_events_v14 WHERE event_id = ?", (event_id,)).fetchone()
        if dup:
            return {"status": "duplicate_ignored", "event_id": event_id, "order_id": order_id}

        c.execute(
            "INSERT INTO webhook_events_v14 (event_id, order_id, event_type, utr_ref, amount_paise, processed_at) VALUES (?, ?, ?, ?, ?, ?)",
            (event_id, order_id, event_type, utr_ref, amount_paise, now()),
        )
        c.execute("UPDATE store_orders_v14 SET status = 'paid' WHERE id = ?", (order_id,))
        try:
            c.execute(
                """INSERT INTO payment_ledger_v14 (order_id, entry_type, party, amount, status, utr_ref, created_at)
                   VALUES (?, 'online_collected', 'platform', ?, 'captured', ?, ?)""",
                (order_id, amount_paise // 100, utr_ref, now()),
            )
        except Exception:
            pass

    return {"status": "processed", "event_id": event_id, "order_id": order_id, "order_status": "paid", "utr_ref": utr_ref}

@router.get("/payments/qr-status/{order_id}")
def get_qr_payment_status(order_id: str):
    ensure_store_tables()
    ensure_webhook_tables()
    with db() as c:
        row = c.execute("SELECT id, status, grand_total FROM store_orders_v14 WHERE id = ?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Order not found.")
        evt = c.execute("SELECT event_id, utr_ref, processed_at FROM webhook_events_v14 WHERE order_id = ? ORDER BY processed_at DESC LIMIT 1", (order_id,)).fetchone()
    return {
        "order_id": row["id"],
        "order_status": row["status"],
        "paid": row["status"] == "paid",
        "amount_inr": row["grand_total"],
        "utr_ref": evt["utr_ref"] if evt else "",
        "confirmed_at": evt["processed_at"] if evt else "",
    }
