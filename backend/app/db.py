import os, sqlite3, hashlib, secrets, time, math, json
from contextlib import contextmanager
from pathlib import Path

STORE_MODE=os.getenv("DEALBASKET_STORE_MODE","demo").lower()
if STORE_MODE not in ("demo","real"): raise RuntimeError("DEALBASKET_STORE_MODE must be demo or real")
REAL_MODE=STORE_MODE=="real"
LAUNCH_MODE=REAL_MODE and os.getenv("DEALBASKET_LAUNCH","0")=="1"
if os.getenv("DEALBASKET_LIVE_ONLY")=="1" and not LAUNCH_MODE: raise RuntimeError("Live-only mode requires the isolated real launch database.")
DB = os.environ.get("DEALBASKET_DB", str(Path(__file__).resolve().parents[1] / "data" / ("dealbasket-launch.sqlite3" if LAUNCH_MODE else "dealbasket-real.sqlite3" if REAL_MODE else "dealbasket.sqlite3")))
DATABASE_URL=os.getenv("DEALBASKET_DATABASE_URL","")
POSTGRES=bool(DATABASE_URL)
if POSTGRES and not LAUNCH_MODE: raise RuntimeError("PostgreSQL is reserved for the real launch environment.")
SCHEMA = """
CREATE TABLE IF NOT EXISTS migration_receipts(id TEXT PRIMARY KEY,source_sha256 TEXT NOT NULL,created INTEGER NOT NULL,counts TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sandbox_payment_orders(id TEXT PRIMARY KEY,admin_id TEXT NOT NULL,provider_id TEXT UNIQUE NOT NULL,amount INTEGER NOT NULL,currency TEXT NOT NULL,status TEXT NOT NULL,created INTEGER NOT NULL,payment_id TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS sandbox_payment_events(id TEXT PRIMARY KEY,received INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('customer','vendor','delivery','admin')), password TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS refresh_tokens(token_hash TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS addresses(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),label TEXT NOT NULL,address TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL);
CREATE TABLE IF NOT EXISTS stores(id TEXT PRIMARY KEY, vendor_id TEXT REFERENCES users(id), name TEXT NOT NULL, area TEXT NOT NULL, lat REAL NOT NULL,lon REAL NOT NULL, service_radius REAL NOT NULL, fee INTEGER NOT NULL, minimum INTEGER NOT NULL, rating REAL NOT NULL, reviews INTEGER NOT NULL, open INTEGER NOT NULL DEFAULT 1, verified INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,icon TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS products(id TEXT PRIMARY KEY,category_id INTEGER REFERENCES categories(id),name TEXT NOT NULL,brand TEXT NOT NULL,pack TEXT NOT NULL,description TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS listings(id TEXT PRIMARY KEY,store_id TEXT REFERENCES stores(id),product_id TEXT REFERENCES products(id),mrp INTEGER NOT NULL CHECK(mrp>0),price INTEGER NOT NULL CHECK(price>0),stock INTEGER NOT NULL CHECK(stock>=0),offer_start INTEGER NOT NULL,offer_end INTEGER NOT NULL,visible INTEGER NOT NULL DEFAULT 1, offer_kind TEXT NOT NULL DEFAULT 'PERCENTAGE', pack_units INTEGER NOT NULL DEFAULT 1 CHECK(pack_units>=1), UNIQUE(store_id,product_id));
CREATE TABLE IF NOT EXISTS wishlists(user_id TEXT REFERENCES users(id),listing_id TEXT REFERENCES listings(id),created INTEGER NOT NULL,PRIMARY KEY(user_id,listing_id));
CREATE TABLE IF NOT EXISTS cart_items(user_id TEXT REFERENCES users(id),listing_id TEXT REFERENCES listings(id),quantity INTEGER NOT NULL CHECK(quantity>0),PRIMARY KEY(user_id,listing_id));
CREATE TABLE IF NOT EXISTS parent_orders(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),total INTEGER NOT NULL,payment_method TEXT NOT NULL,created INTEGER NOT NULL,idem TEXT NOT NULL,request_hash TEXT NOT NULL, UNIQUE(user_id,idem));
CREATE TABLE IF NOT EXISTS payments(id TEXT PRIMARY KEY,parent_id TEXT UNIQUE REFERENCES parent_orders(id),amount INTEGER NOT NULL,status TEXT NOT NULL,refunded INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS orders(id TEXT PRIMARY KEY,parent_id TEXT REFERENCES parent_orders(id),store_id TEXT REFERENCES stores(id),user_id TEXT REFERENCES users(id),rider_id TEXT REFERENCES users(id),status TEXT NOT NULL,subtotal INTEGER NOT NULL,delivery_fee INTEGER NOT NULL,total INTEGER NOT NULL,discount INTEGER NOT NULL,address TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,slot TEXT NOT NULL,substitution INTEGER NOT NULL DEFAULT 0,eta INTEGER NOT NULL,otp TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS order_items(order_id TEXT REFERENCES orders(id),listing_id TEXT REFERENCES listings(id),name TEXT NOT NULL,pack TEXT NOT NULL,quantity INTEGER NOT NULL,price INTEGER NOT NULL,mrp INTEGER NOT NULL,PRIMARY KEY(order_id,listing_id));
CREATE TABLE IF NOT EXISTS order_history(id INTEGER PRIMARY KEY AUTOINCREMENT,order_id TEXT REFERENCES orders(id),status TEXT NOT NULL,created INTEGER NOT NULL,actor TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS refunds(id TEXT PRIMARY KEY,order_id TEXT UNIQUE REFERENCES orders(id),amount INTEGER NOT NULL,status TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS rider_state(user_id TEXT PRIMARY KEY REFERENCES users(id),available INTEGER NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tracking(order_id TEXT PRIMARY KEY REFERENCES orders(id),lat REAL NOT NULL,lon REAL NOT NULL,updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id TEXT,action TEXT NOT NULL,target TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS partner_stores(store_id TEXT PRIMARY KEY REFERENCES stores(id),place_id TEXT UNIQUE NOT NULL,active INTEGER NOT NULL DEFAULT 1,authorized_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS partner_products(store_id TEXT REFERENCES stores(id),sku TEXT NOT NULL,product_id TEXT UNIQUE REFERENCES products(id),image_url TEXT NOT NULL DEFAULT '',PRIMARY KEY(store_id,sku));

CREATE TABLE IF NOT EXISTS store_profiles(store_id TEXT PRIMARY KEY REFERENCES stores(id),shop_group TEXT NOT NULL DEFAULT 'general');
CREATE TABLE IF NOT EXISTS partner_applications(id TEXT PRIMARY KEY,user_id TEXT UNIQUE REFERENCES users(id),kind TEXT NOT NULL,payload TEXT NOT NULL,status TEXT NOT NULL,created INTEGER NOT NULL,reviewed INTEGER,reviewer TEXT,decision TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS login_codes(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),digest TEXT NOT NULL,expires INTEGER NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,consumed INTEGER NOT NULL DEFAULT 0,created INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS idx_login_codes_user ON login_codes(user_id,created);
CREATE TABLE IF NOT EXISTS return_requests(order_id TEXT PRIMARY KEY REFERENCES orders(id),reason TEXT NOT NULL,status TEXT NOT NULL,decision TEXT NOT NULL DEFAULT '',created INTEGER NOT NULL,updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS tracking_sources(order_id TEXT PRIMARY KEY REFERENCES orders(id),source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cod_collections(order_id TEXT PRIMARY KEY REFERENCES orders(id),amount INTEGER NOT NULL,reported_by TEXT NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS launch_zone(id INTEGER PRIMARY KEY CHECK(id=1),name TEXT NOT NULL,lat REAL NOT NULL,lon REAL NOT NULL,radius REAL NOT NULL,enabled INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS launch_stores(store_id TEXT PRIMARY KEY REFERENCES stores(id),enabled INTEGER NOT NULL,prep_minutes INTEGER NOT NULL,stock_updated INTEGER NOT NULL DEFAULT 0,revision INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS launch_rider_gps(user_id TEXT PRIMARY KEY REFERENCES users(id),updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS launch_quotes(id TEXT PRIMARY KEY,user_id TEXT REFERENCES users(id),payload TEXT NOT NULL,expires INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pos_credentials(store_id TEXT PRIMARY KEY REFERENCES stores(id),token_hash TEXT NOT NULL UNIQUE,created INTEGER NOT NULL,last_sync INTEGER);
CREATE TABLE IF NOT EXISTS merchant_terms(store_id TEXT PRIMARY KEY REFERENCES stores(id),agreement_ref TEXT NOT NULL,commission_bps INTEGER NOT NULL CHECK(commission_bps BETWEEN 0 AND 10000),proposal_version INTEGER NOT NULL,accepted INTEGER NOT NULL DEFAULT 0,proposed_by TEXT NOT NULL,accepted_at INTEGER);
CREATE TABLE IF NOT EXISTS merchant_ledger(order_id TEXT PRIMARY KEY REFERENCES orders(id),store_id TEXT NOT NULL REFERENCES stores(id),agreement_ref TEXT NOT NULL,commission_bps INTEGER NOT NULL,merchandise INTEGER NOT NULL,commission INTEGER NOT NULL,merchant_due INTEGER NOT NULL,delivery_fee INTEGER NOT NULL,cash_verified_at INTEGER,cash_reference TEXT,payout_at INTEGER,payout_reference TEXT);
CREATE TABLE IF NOT EXISTS launch_order_meta(order_id TEXT PRIMARY KEY REFERENCES orders(id),eta_minutes INTEGER NOT NULL,quoted_at INTEGER NOT NULL);

CREATE TABLE IF NOT EXISTS v26_catalogue(gtin TEXT PRIMARY KEY, name TEXT NOT NULL, brand TEXT NOT NULL, pack TEXT NOT NULL, updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v26_catalogue_links(product_id TEXT PRIMARY KEY REFERENCES products(id), gtin TEXT NOT NULL REFERENCES v26_catalogue(gtin));
CREATE INDEX IF NOT EXISTS idx_v26_catalogue_links_gtin ON v26_catalogue_links(gtin);
CREATE INDEX IF NOT EXISTS idx_stores_coords ON stores(lat,lon);
CREATE INDEX IF NOT EXISTS idx_listings_product ON listings(product_id);
CREATE INDEX IF NOT EXISTS idx_listing_offer ON listings(store_id,offer_end,visible);
CREATE INDEX IF NOT EXISTS idx_orders_customer ON orders(user_id,created);
CREATE INDEX IF NOT EXISTS idx_orders_store ON orders(store_id,status);
CREATE INDEX IF NOT EXISTS idx_orders_rider ON orders(rider_id,status);
"""
def now(): return int(time.time())
def uid(prefix): return prefix + secrets.token_hex(8)
def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return "600000:" + salt + ":" + hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),600000).hex()
def check_password(password, stored):
    try:
        parts=stored.split(":")
        rounds,salt,expected=(310000,*parts) if len(parts)==2 else (int(parts[0]),parts[1],parts[2])
        if rounds not in (310000,600000):return False
        return secrets.compare_digest(hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),rounds).hex(),expected)
    except (ValueError,IndexError,TypeError):return False
def distance(a,b,c,d):
    a,b,c,d=map(math.radians,(a,b,c,d))
    v=math.sin((c-a)/2)**2+math.cos(a)*math.cos(c)*math.sin((d-b)/2)**2
    return 6371*2*math.asin(math.sqrt(min(1,max(0,v))))
@contextmanager
def db(write=False, *, startup=False):
    if POSTGRES:
        from .postgres import connect,Adapter
        raw=connect(DATABASE_URL, startup=startup)
        try:
            c=Adapter(raw)
            if write:c.lock()
            yield c
            raw.commit()
        except BaseException:
            raw.rollback()
            raise
        finally:raw.close()
        return
    Path(DB).parent.mkdir(parents=True,exist_ok=True)
    conn=sqlite3.connect(DB,timeout=15)
    conn.row_factory=sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=15000")
    try:
        if write: conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally: conn.close()
def one(c,sql,params=()):
    r=c.execute(sql,params).fetchone()
    return dict(r) if r else None
def many(c,sql,params=()): return [dict(r) for r in c.execute(sql,params)]
def audit(c,user,action,target): c.execute("INSERT INTO audit(user_id,action,target,created) VALUES(?,?,?,?)",(user,action,target,now()))
def history(c,oid,status,actor): c.execute("INSERT INTO order_history(order_id,status,created,actor) VALUES(?,?,?,?)",(oid,status,now(),actor))
def init():
    with db(write=POSTGRES, startup=True) as c:
        if not POSTGRES:c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        if POSTGRES:c.spatial()
        if LAUNCH_MODE and one(c,"SELECT s.id FROM stores s LEFT JOIN partner_stores p ON p.store_id=s.id WHERE p.store_id IS NULL LIMIT 1"):
            raise RuntimeError("Launch database contains unregistered stores. Use the isolated launch database, never a demo database.")
        if LAUNCH_MODE:c.execute("INSERT OR IGNORE INTO launch_zone VALUES(1,'Gachibowli pilot',17.4401,78.3489,2.5,0)")
    if not REAL_MODE:
        from .seed import seed
        seed()
        if os.getenv("DEALBASKET_SPECIALTY_DEMO","1")=="1":
            from .specialty_demo import seed_specialty
            seed_specialty()
