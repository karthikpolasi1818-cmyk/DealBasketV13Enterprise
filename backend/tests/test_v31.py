"""Isolated V31 tests; no live calls, no provider keys or real data."""
import os, tempfile, unittest
from pathlib import Path
T=tempfile.TemporaryDirectory()
from urllib.parse import urlparse
qa = os.getenv("DB_V31_QA_ONLY") == "1"
qa_url = os.getenv("DEALBASKET_DATABASE_URL", "")
qa_redis = os.getenv("DEALBASKET_REDIS_URL", "")
if qa:
    parsed=urlparse(qa_url)
    if (parsed.scheme,parsed.hostname,parsed.port,parsed.path,parsed.username,parsed.query,parsed.fragment)!=("postgresql","db",5432,"/dealbasket_qa","dealbasket","","") or not parsed.password or qa_redis!="redis://redis:6379/0" or os.getenv("DEALBASKET_ENV")!="pilot":
        raise RuntimeError("Only disconnected disposable QA compose allowed")
for key in list(os.environ):
    if key.startswith("DEALBASKET_") or key=="GOOGLE_APPLICATION_CREDENTIALS":
        os.environ.pop(key,None)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"v31.sqlite"), DEALBASKET_STORE_MODE="real", DEALBASKET_LAUNCH="1", DEALBASKET_SECRET="v31-fixture-only", DEALBASKET_V17_PAUSE_ORDERS="1")
if qa:
    os.environ.update(DEALBASKET_DATABASE_URL=qa_url,DEALBASKET_REDIS_URL=qa_redis)
from fastapi.testclient import TestClient
from app.main import app,issue
from app.db import db,now
from app.v21 import digest

class V31(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=TestClient(app);cls.client=cls.ctx.__enter__()
        with db(True) as c:
            if qa:
                from app.db import one
                if one(c,"SELECT count(*) n FROM v31_shopping_preferences")["n"]:
                    raise RuntimeError("V31 QA requires an unused snapshot table")
            for uid,role in (("u1","customer"),("u2","customer"),("v1","vendor"),("v2","vendor"),("a","admin")):
                c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(uid,uid+"@example.invalid",uid,role,"unused"))
            c.execute("INSERT INTO products VALUES(?,?,?,?,?,?)",("p",None,"Milk","Brand","1 L","Milk"))
            for sid,owner in (("s1","v1"),("s2","v2")):
                c.execute("INSERT INTO stores(id,vendor_id,name,area,lat,lon,service_radius,fee,minimum,rating,reviews) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(sid,owner,sid,"test",17,78,2,0,0,0,0))
                c.execute("INSERT INTO partner_stores VALUES(?,?,?,?)",(sid,"place"+sid,1,now()))
                c.execute("INSERT INTO launch_stores VALUES(?,?,?,?,?)",(sid,1,10,now(),3))
            c.execute("INSERT INTO listings(id,store_id,product_id,mrp,price,stock,offer_start,offer_end) VALUES(?,?,?,?,?,?,?,?)",("l1","s1","p",100,90,2,0,now()+100))
            c.execute("INSERT INTO v26_catalogue VALUES(?,?,?,?,?)",("04006381333931","Milk","Brand","1 L",now()))
            c.execute("INSERT INTO v26_catalogue_links VALUES(?,?)",("p","04006381333931"))
            c.execute("INSERT INTO v21_store_operators VALUES(?,?,?,?,?,?,?,?)",("op","v1","s1","op@example.invalid","Operator","unused",1,now()))
            c.execute("INSERT INTO v21_store_sessions VALUES(?,?,?)",(digest("db21_fixture"),"op",now()+1000))
    @classmethod
    def tearDownClass(cls):cls.ctx.__exit__(None,None,None);T.cleanup()
    def h(self,u):return {"Authorization":"Bearer "+issue({"id":u})}
    def test_cloud_snapshot_isolated_and_revision(self):
        url="/api/v31/customer/shopping"
        body={"revision":0,"addresses":[{"label":"Home","address":"Fixture address","lat":17,"lon":78}],"favourites":["l1"]}
        self.assertEqual(self.client.get(url).status_code,401)
        self.assertEqual(self.client.put(url,headers=self.h("v1"),json=body).status_code,403)
        r=self.client.put(url,headers=self.h("u1"),json=body)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["revision"],1)
        self.assertEqual(self.client.get(url,headers=self.h("u2")).json()["favourites"],[])
        self.assertEqual(self.client.put(url,headers=self.h("u1"),json=body).status_code,409)
        self.assertEqual(self.client.put(url,headers=self.h("u1"),json={**body,"revision":1,"favourites":["missing"]}).status_code,422)
        r=self.client.put(url,headers=self.h("u1"),json={"revision":1,"addresses":[],"favourites":[]})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["revision"],2)
    def test_concurrent_snapshot_conflict(self):
        from concurrent.futures import ThreadPoolExecutor
        url="/api/v31/customer/shopping"
        def update(_):
            return self.client.put(url,headers=self.h("u2"),json={"revision":0,"addresses":[],"favourites":["l1"]}).status_code
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(update,range(2))),[200,409])
    def test_invalid_preferences(self):
        url="/api/v31/customer/shopping"
        body={"revision":0,"addresses":[],"favourites":["l1","l1"]}
        self.assertEqual(self.client.put(url,headers=self.h("u2"),json=body).status_code,422)
        self.assertEqual(self.client.put(url,headers=self.h("u2"),json={**body,"favourites":[],"addresses":[{"label":"x","address":"test","lat":91,"lon":78}]}).status_code,422)
    def test_inventory_scope(self):
        url="/api/v31/merchant/branches/s1/inventory-health"
        self.assertEqual(self.client.get(url,headers=self.h("v2")).status_code,404)
        r=self.client.get(url,headers=self.h("v1"))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["low_stock"],1)
        self.assertFalse(r.json()["snapshot_stale"])
        h={"Authorization":"Bearer db21_fixture"}
        self.assertEqual(self.client.get("/api/v31/store/s2/inventory-health",headers=h).status_code,404)
        self.assertEqual(self.client.get("/api/v31/store/s1/inventory-health",headers=h).json()["revision"],3)
        self.assertEqual(self.client.get("/api/v31/store/s1/inventory-health",headers=self.h("v1")).status_code,401)
    def test_barcode_scope(self):
        url="/api/v31/merchant/branches/s1/barcode?gtin=4006381333931"
        self.assertEqual(self.client.get(url,headers=self.h("v2")).status_code,404)
        r=self.client.get(url,headers=self.h("v1"))
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()[0]["stock"],2)
        self.assertEqual(self.client.get(url.replace("4006381333931","4006381333932"),headers=self.h("v1")).status_code,422)
        self.assertEqual(self.client.get("/api/v31/store/s2/barcode?gtin=4006381333931",headers={"Authorization":"Bearer db21_fixture"}).status_code,404)
    def test_readiness_gated(self):
        self.assertEqual(self.client.get("/api/v31/admin/readiness",headers=self.h("u1")).status_code,403)
        r=self.client.get("/api/v31/admin/readiness",headers=self.h("a"))
        self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(r.json()["provider_delivery_verified"])
        self.assertTrue(r.json()["ordering_paused"])
        self.assertFalse(r.json()["live_payments"])
        self.assertEqual(self.client.post("/api/checkout",headers=self.h("u1"),json={}).status_code,423)
