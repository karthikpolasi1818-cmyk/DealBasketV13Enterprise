"""Isolated launch integration tests, fake provider routes only; no real retailer or purchase."""
import os,tempfile,time,uuid,unittest,base64,io
from openpyxl import load_workbook
from pathlib import Path
from unittest.mock import patch
for _key in ("DEALBASKET_DATABASE_URL","DEALBASKET_REDIS_URL","DEALBASKET_ENV","DEALBASKET_LIVE_ONLY"):
    os.environ.pop(_key,None)
T=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"launch.sqlite3"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="test-only",DEALBASKET_CATALOG="full")
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,uid,password_hash,now,one
from app.partner_admin import onboard
from app import maps_provider
from app.excel_inventory import template
class LaunchTests(unittest.TestCase):
    def test_routes_adapter_uses_provider_duration(self):
        with patch.dict(os.environ,{"DEALBASKET_MAPS_KEY":"unit-test-placeholder"}),patch("app.maps_provider._data",return_value={"routes":[{"duration":"123.5s","distanceMeters":600}]}) as fake:
            self.assertEqual(maps_provider.route_seconds((17.44,78.35),(17.441,78.351)),123.5)
            payload=fake.call_args.kwargs["json"]
            self.assertEqual(payload["travelMode"],"TWO_WHEELER")
            self.assertEqual(payload["routingPreference"],"TRAFFIC_AWARE")
            self.assertEqual(fake.call_args.args[1],"https://routes.googleapis.com/directions/v2:computeRoutes")
        with patch.dict(os.environ,{"DEALBASKET_MAPS_KEY":"unit-test-placeholder"}),patch("app.maps_provider._data",return_value={"routes":[]}):
            with self.assertRaises(maps_provider.MapsUnavailable):maps_provider.route_seconds((17.44,78.35),(17.441,78.351))
    def test_full_launch_lifecycle_and_fail_closed(self):
        with TestClient(app) as c:
            self.assertTrue(c.get("/api/health").json()["launch_mode"])
            self.assertEqual(c.get("/api/health").json()["payments"],"COD only")
            loc="?lat=17.4401&lon=78.3489&radius=2"
            self.assertEqual(c.get("/api/products"+loc).json(),[])
            customers=[]
            for email,role in [("operator@test.local","admin"),("r1@test.local","delivery"),("r2@test.local","delivery")]:
                with db(True) as conn:
                    id=uid("test")
                    conn.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(id,email,email,role,password_hash("long-test-password")))
                    if role=="delivery":conn.execute("INSERT INTO rider_state VALUES(?,0,17.4401,78.3489)",(id,))
            def login(email):
                r=c.post("/api/auth/login",json={"email":email,"password":"long-test-password"});self.assertEqual(r.status_code,200,r.text)
                return {"Authorization":"Bearer "+r.json()["access_token"]}
            admin=login("operator@test.local");r1=login("r1@test.local");r2=login("r2@test.local")
            reg=c.post("/api/auth/register",json={"name":"Test Customer","email":"buyer@test.local","password":"long-test-password"})
            customer={"Authorization":"Bearer "+reg.json()["access_token"]}
            def store(n,lat):
                return onboard(place_id="test-"+n,name="Test market "+n,address="Test location",lat=lat,lon=78.3489,radius=3,fee=1000,minimum=0,email=n+"@test.local",password="long-test-password",shop_group="groceries")
            s1=store("a",17.4401);s2=store("b",17.441)
            v1=login("a@test.local");v2=login("b@test.local")
            zone={"name":"Gachibowli test","lat":17.4401,"lon":78.3489,"radius":2.5,"enabled":True,"confirmed":True}
            self.assertEqual(c.put("/api/launch/admin/zone",json=zone,headers=customer).status_code,403)
            self.assertEqual(c.put("/api/launch/admin/zone",json={**zone,"confirmed":False},headers=admin).status_code,422)
            self.assertEqual(c.put("/api/launch/admin/zone",json=zone,headers=admin).status_code,200)
            wb=load_workbook(io.BytesIO(template()))
            wb['Products'].append(['milk','Milk','Test','1 L','Dairy',60,55,5,'',''])
            output=io.BytesIO();wb.save(output);wb.close()
            data=base64.b64encode(output.getvalue()).decode()
            def sync(s,v,revision=0):
                return c.post("/api/launch/vendor/"+s+"/sync-excel",headers=v,json={"expected_revision":revision,"observed_at":now(),"confirmed_unreserved":True,"workbook_b64":data})
            for s,v in [(s1,v1),(s2,v2)]:
                self.assertEqual(c.put("/api/launch/admin/stores/"+s,headers=admin,json={"enabled":True,"prep_minutes":3,"confirmed":True}).status_code,200)
                self.assertEqual(c.get("/api/products?store_id="+s+"&lat=17.4401&lon=78.3489").json(),[])
                self.assertEqual(sync(s,v).status_code,200)
                self.assertEqual(sync(s,v).status_code,409)
                self.assertEqual(c.get("/api/products?store_id="+s+"&lat=17.4401&lon=78.3489").json(),[])
                self.assertEqual(c.put("/api/launch/admin/merchant-terms/"+s,headers=admin,json={"agreement_ref":"Test signed contract","commission_bps":500,"signed_verified":True}).status_code,200)
                self.assertEqual(c.post("/api/launch/vendor/merchant-terms/"+s+"/accept",headers=v,json={"proposal_version":1,"confirmed":True}).status_code,200)
            self.assertEqual(sync(s1,v2,1).status_code,404)
            products=c.get("/api/products"+loc).json();self.assertEqual(len(products),2)
            self.assertTrue(all(p["eta"] is None for p in products))
            self.assertEqual(c.get("/api/products?lat=51.5&lon=-.1").json(),[])
            for p in products:
                self.assertEqual(c.put("/api/cart/"+p["id"]+loc,headers=customer,json={"quantity":1}).status_code,200)
            dests=[{"store_id":s,"label":"Home","address":"Test delivery address","lat":17.4401,"lon":78.3489,"radius":2,"slot":"ASAP"} for s in (s1,s2)]
            body={"stores":dests,"method":"COD","idempotency_key":uuid.uuid4().hex}
            self.assertEqual(c.post("/api/checkout",headers=customer,json={**body,"method":"SIMULATED"}).status_code,409)
            self.assertEqual(c.post("/api/checkout",headers=customer,json=body).status_code,409)
            for r in [r1,r2]:
                self.assertEqual(c.put("/api/platform/rider/state",headers=r,json={"available":True,"lat":17.4401,"lon":78.3489}).status_code,200)
            with patch("app.maps_provider.route_seconds",side_effect=maps_provider.MapsUnavailable("test provider failure")):
                self.assertEqual(c.post("/api/launch/quote",headers=customer,json={"stores":dests}).status_code,503)
            with patch("app.maps_provider.route_seconds",return_value=1200):
                self.assertEqual(c.post("/api/launch/quote",headers=customer,json={"stores":dests}).status_code,409)
            with patch("app.maps_provider.route_seconds",return_value=120):
                quote=c.post("/api/launch/quote",headers=customer,json={"stores":dests});self.assertEqual(quote.status_code,200,quote.text)
            q=quote.json();self.assertTrue(all(x["eta_minutes"]==8 for x in q["stores"]))
            body["quote_id"]=q["quote_id"]
            with db(True) as conn:conn.execute("UPDATE launch_quotes SET expires=0 WHERE id=?",(q["quote_id"],))
            self.assertEqual(c.post("/api/checkout",headers=customer,json=body).status_code,409)
            with db(True) as conn:conn.execute("UPDATE launch_quotes SET expires=? WHERE id=?",(now()+60,q["quote_id"]));conn.execute("UPDATE launch_rider_gps SET updated=0")
            self.assertEqual(c.post("/api/checkout",headers=customer,json=body).status_code,409)
            with db(True) as conn:conn.execute("UPDATE launch_rider_gps SET updated=?",(now(),));conn.execute("UPDATE launch_stores SET revision=revision+1 WHERE store_id=?",(s1,))
            self.assertEqual(c.post("/api/checkout",headers=customer,json=body).status_code,409)
            with db(True) as conn:conn.execute("UPDATE launch_stores SET revision=revision-1 WHERE store_id=?",(s1,))
            order=c.post("/api/checkout",headers=customer,json=body);self.assertEqual(order.status_code,200,order.text)
            orders=order.json()["orders"];self.assertEqual(len(orders),2);self.assertEqual(len({o["rider_id"] for o in orders}),2);self.assertTrue(all(o["tracking"] is None for o in orders))
            self.assertEqual(c.post("/api/checkout",headers=customer,json=body).json()["replayed"],True)
            self.assertEqual(sync(s1,v1,1).status_code,409)
            with db(True) as conn:
                self.assertEqual(one(conn,"SELECT count(*) n FROM launch_order_meta")["n"],2)
                conn.execute("UPDATE launch_stores SET stock_updated=0 WHERE store_id=?",(s1,))
            self.assertTrue(all(p["store_id"]!=s1 for p in c.get("/api/products"+loc).json()))
            with db(True) as conn:
                conn.execute("UPDATE launch_rider_gps SET updated=0")
            self.assertEqual(c.get("/api/launch/admin",headers=admin).json()["free_fresh_riders"],0)
            self.assertEqual(c.get("/api/launch/admin",headers=admin).json()["metrics"]["delivered"],0)
            # Complete a physical-cash workflow in isolated fixtures (no actual cash).
            o=orders[0];rr=r1 if c.get("/api/me",headers=r1).json()["id"]==o["rider_id"] else r2
            for step in ["CONFIRMED","PICKING","PACKED","READY"]:
                self.assertEqual(c.post("/api/orders/"+o["id"]+"/status",headers=v1,json={"status":step}).status_code,200)
            self.assertEqual(c.post("/api/v15/rider/offers/"+o["id"],headers=rr,json={"accept":True}).status_code,200)
            for step in ["PICKED_UP","OUT_FOR_DELIVERY","ARRIVING"]:
                self.assertEqual(c.post("/api/orders/"+o["id"]+"/status",headers=rr,json={"status":step}).status_code,200)
            self.assertEqual(c.post("/api/orders/"+o["id"]+"/status",headers=rr,json={"status":"DELIVERED","otp":o["otp"],"cod_received":False}).status_code,422)
            self.assertEqual(c.post("/api/orders/"+o["id"]+"/status",headers=rr,json={"status":"DELIVERED","otp":o["otp"],"cod_received":True}).status_code,200)
            self.assertEqual(c.get("/api/launch/admin",headers=admin).json()["metrics"]["within_15_minutes"],1)
            ledger=c.get("/api/launch/merchant",headers=v1).json()["orders"]
            self.assertEqual(len(ledger),1);row=ledger[0]
            self.assertEqual(row["commission"],275);self.assertEqual(row["merchant_due"],5225)
            self.assertEqual(c.put("/api/launch/admin/merchant-ledger/"+o["id"]+"/payout",headers=admin,json={"amount":5225,"reference":"Test transfer","confirmed":True}).status_code,409)
            self.assertEqual(c.put("/api/launch/admin/merchant-ledger/"+o["id"]+"/cash",headers=admin,json={"amount":6500,"reference":"Test cash count","confirmed":True}).status_code,200)
            self.assertEqual(c.put("/api/launch/admin/merchant-ledger/"+o["id"]+"/payout",headers=admin,json={"amount":5225,"reference":"Test transfer","confirmed":True}).json()["transferred_by_app"],False)
            self.assertEqual(c.put("/api/launch/admin/merchant-ledger/"+o["id"]+"/payout",headers=admin,json={"amount":5225,"reference":"Test duplicate","confirmed":True}).status_code,409)
            # Simulate the next quote-rate-limit window in this isolated fixture only.
            from app import hardening
            with hardening.lock:
                for k in list(hardening.local):
                    if k.startswith("db13:quota:route-quote:"):hardening.local.pop(k)
            # A separate checkout is allowed while the second original store order is active.
            revision=c.get("/api/launch/vendor/"+s1+"/sync-state",headers=v1).json()["revision"]
            self.assertEqual(sync(s1,v1,revision).status_code,200)
            self.assertEqual(c.put("/api/platform/rider/state",headers=rr,json={"available":True,"lat":17.4401,"lon":78.3489}).status_code,200)
            product=c.get("/api/products"+loc+"&store_id="+s1).json()[0]
            self.assertEqual(c.put("/api/cart/"+product["id"]+loc,headers=customer,json={"quantity":1}).status_code,200)
            with patch("app.maps_provider.route_seconds",return_value=120):
                quote=c.post("/api/launch/quote",headers=customer,json={"stores":[dests[0]]})
            self.assertEqual(quote.status_code,200,quote.text)
            new=c.post("/api/checkout",headers=customer,json={"stores":[dests[0]],"method":"COD","idempotency_key":uuid.uuid4().hex,"quote_id":quote.json()["quote_id"]})
            self.assertEqual(new.status_code,200,new.text)
            self.assertEqual(len(new.json()["orders"]),1)
            with db() as conn:
                self.assertEqual(one(conn,"SELECT status FROM orders WHERE id=?",(orders[1]["id"],))["status"],"PLACED")
                self.assertEqual(one(conn,"SELECT count(*) n FROM launch_order_meta")["n"],3)

if __name__=="__main__":unittest.main()
