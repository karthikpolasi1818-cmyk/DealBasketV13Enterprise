import os,tempfile,unittest,uuid,time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
TEMP=tempfile.TemporaryDirectory()
os.environ["DEALBASKET_DB"]=str(Path(TEMP.name)/"test.sqlite3")
os.environ["DEALBASKET_SECRET"]="test-secret-not-for-production"
os.environ["DEALBASKET_STORE_MODE"]="demo"
os.environ["DEALBASKET_CATALOG"]="offers"
os.environ["DEALBASKET_SPECIALTY_DEMO"]="0"
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,one

class MarketplaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(app);cls.client.__enter__()
        cls.customer=cls.login("customer")
        cls.vendor=cls.login("vendor")
        cls.admin=cls.login("admin")
    @classmethod
    def tearDownClass(cls): cls.client.__exit__(None,None,None);TEMP.cleanup()
    @classmethod
    def login(cls,role):
        r=cls.client.post("/api/auth/login",json={"email":role+"@dealbasket.demo","password":"Demo@12345"})
        assert r.status_code==200,r.text
        return {"Authorization":"Bearer "+r.json()["access_token"]}
    def req(self,method,path,auth=None,**kw):
        return self.client.request(method,"/api"+path,headers=auth or {},**kw)
    def put(self,lid,qty):
        return self.req("PUT","/cart/"+lid,self.customer,json={"quantity":qty})
    def checkout_body(self,ids):
        return {"stores":[{"store_id":i,"label":"Home","address":"Demo Hyderabad address","lat":17.4401,"lon":78.3489,"slot":"ASAP"} for i in ids],"method":"SIMULATED","idempotency_key":uuid.uuid4().hex}
    def test_01_demo_data_and_radius(self):
        r=self.req("GET","/admin/metrics",self.admin).json()
        self.assertEqual((r["stores"],r["products"],r["customers"],r["riders"]),(30,1000,50,30))
        stores=self.req("GET","/stores?radius=15").json()
        self.assertGreaterEqual(len(stores),20)
        self.assertEqual(r["active_offers"],500)
        self.assertTrue(all(s["distance"]<=15 for s in stores))
        self.assertEqual(len(self.req("GET","/categories").json()),25)
    def test_02_three_carts_payment_fourth_cancel(self):
        # milk, vegetables, snacks (distinct store carts)
        lines=[]
        for store,query in [("s0","Milk"),("s1","Tomato"),("s2","Potato Chips")]:
            r=self.req("GET",f"/products?store_id={store}&q={query}").json()
            self.assertTrue(r);lines.append(r[0])
            self.assertEqual(self.put(r[0]["id"],1).status_code,200)
        cart=self.req("GET","/cart",self.customer).json()
        self.assertEqual(len(cart),3)
        total=sum(c["total"] for c in cart)
        payload=self.checkout_body(["s0","s1","s2"])
        r=self.req("POST","/checkout",self.customer,json=payload)
        self.assertEqual(r.status_code,200,r.text)
        data=r.json();orders=data["orders"]
        self.assertEqual(len(orders),3);self.assertEqual(data["parent"]["total"],total)
        self.assertEqual(len({o["id"] for o in orders}),3)
        self.assertTrue(all(o["rider_id"] for o in orders))
        self.assertEqual(self.req("GET","/cart",self.customer).json(),[])
        replay=self.req("POST","/checkout",self.customer,json=payload).json()
        self.assertTrue(replay["replayed"]);self.assertEqual(replay["parent"]["id"],data["parent"]["id"])
        self.assertEqual(self.req("GET","/orders/"+orders[0]["id"],self.vendor).status_code,200)
        self.assertEqual(self.req("GET","/orders/"+orders[1]["id"],self.vendor).status_code,404)
        self.assertEqual(self.req("GET","/orders/"+orders[0]["id"],self.vendor).json().get("otp"),None)
        self.assertEqual(self.put(lines[0]["id"],1).status_code,200)
        fourth=self.req("POST","/checkout",self.customer,json=self.checkout_body(["s0"]));self.assertEqual(fourth.status_code,200,fourth.text)
        self.assertEqual(len(self.req("GET","/orders",self.customer).json()),4)
        cancelled=self.req("POST","/orders/"+orders[1]["id"]+"/cancel",self.customer)
        self.assertEqual(cancelled.status_code,200,cancelled.text);self.assertEqual(cancelled.json()["refund"]["amount"],orders[1]["total"])
        self.assertEqual(self.req("GET","/orders/"+orders[0]["id"],self.customer).json()["status"],"PLACED")
        self.assertEqual(self.req("GET","/orders/"+orders[2]["id"],self.customer).json()["status"],"PLACED")
        self.req("POST","/orders/"+orders[1]["id"]+"/cancel",self.customer)
        with db() as c:
            p=one(c,"SELECT * FROM payments WHERE parent_id=?",(data["parent"]["id"],))
            self.assertEqual(p["refunded"],orders[1]["total"])
            l=one(c,"SELECT stock FROM listings WHERE id=?",(lines[1]["id"],))
            self.assertEqual(l["stock"],lines[1]["stock"])
        for status in ["CONFIRMED","PICKING","PACKED","READY"]:
            response=self.req("POST","/orders/"+orders[0]["id"]+"/status",self.vendor,json={"status":status})
            self.assertEqual(response.status_code,200,response.text)
        rider=orders[0]["rider_id"];rider_auth=self.login("delivery" if rider=="r0" else "delivery"+rider[1:])
        for status in ["PICKED_UP","OUT_FOR_DELIVERY","ARRIVING"]:
            res=self.req("POST","/orders/"+orders[0]["id"]+"/status",rider_auth,json={"status":status})
            self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(self.req("POST","/orders/"+orders[0]["id"]+"/simulate-gps",rider_auth).status_code,200)
        res=self.req("POST","/orders/"+orders[0]["id"]+"/status",rider_auth,json={"status":"DELIVERED","otp":"wrong"});self.assertEqual(res.status_code,422)
        res=self.req("POST","/orders/"+orders[0]["id"]+"/status",rider_auth,json={"status":"DELIVERED","otp":orders[0]["otp"]});self.assertEqual(res.status_code,200,res.text)
        self.assertEqual(self.req("GET","/orders/"+orders[0]["id"]+"/invoice",self.customer).status_code,200)
    def test_03_offer_validation_atomicity(self):
        lid="l0-100";good="l1-101"
        self.assertEqual(self.put(lid,1).status_code,200)
        self.assertEqual(self.put(good,1).status_code,200)
        with db(True) as c:
            original=one(c,"SELECT * FROM listings WHERE id=?",(lid,))
            c.execute("UPDATE listings SET price=mrp WHERE id=?",(lid,))
        self.assertEqual(self.req("GET","/products/"+lid).status_code,404)
        self.assertEqual(self.put(lid,1).status_code,409)
        self.assertEqual(self.req("POST","/checkout",self.customer,json=self.checkout_body(["s0","s1"])).status_code,409)
        self.assertEqual(len(self.req("GET","/cart",self.customer).json()),2)
        with db(True) as c: c.execute("UPDATE listings SET price=? WHERE id=?",(original["price"],lid))
        payload=self.checkout_body(["s0"]);payload["stores"][0]["lat"]=0
        self.assertEqual(self.req("POST","/checkout",self.customer,json=payload).status_code,409)
        self.put(lid,0);self.put(good,0)
        self.assertEqual(self.req("GET","/admin/metrics",self.customer).status_code,403)
    def test_04_concurrent_idempotency(self):
        self.assertEqual(self.put("l0-200",1).status_code,200)
        payload=self.checkout_body(["s0"])
        with ThreadPoolExecutor(2) as pool:
            rs=list(pool.map(lambda _:self.req("POST","/checkout",self.customer,json=payload),range(2)))
        self.assertTrue(all(r.status_code==200 for r in rs),[r.text for r in rs])
        self.assertEqual(rs[0].json()["parent"]["id"],rs[1].json()["parent"]["id"])
        self.assertEqual(sum(r.json()["replayed"] for r in rs),1)
    def test_05_optimizer_and_websocket(self):
        res=self.req("POST","/optimize",json={"items":[{"product_id":"p0","quantity":1},{"product_id":"p2","quantity":1}]})
        self.assertEqual(res.status_code,200,res.text);self.assertGreater(res.json()["cheapest"]["total"],0)
        with self.client.websocket_connect("/ws/orders") as ws:
            ws.send_text(self.customer["Authorization"].split()[1])
            self.assertIn("orders",ws.receive_json())
    def test_06_role_inventory(self):
        p=self.req("GET","/vendor/inventory",self.vendor).json()[0]
        body={"mrp":p["mrp"],"price":p["mrp"],"stock":p["stock"],"visible":True,"offer_end":int(time.time())+1000}
        r=self.req("PUT","/vendor/inventory/"+p["id"],self.vendor,json=body)
        self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()["customer_visible"])
        self.assertEqual(self.req("GET","/products/"+p["id"]).status_code,404)
        self.assertEqual(self.req("PUT","/vendor/inventory/l1-0",self.vendor,json=body).status_code,404)
    def test_07_registration_wishlist_and_expiry(self):
        r=self.req("POST","/auth/register",json={"name":"Test New Customer","email":"new@dealbasket.demo","password":"StrongTest123!"})
        self.assertEqual(r.status_code,201,r.text)
        auth={"Authorization":"Bearer "+r.json()["access_token"]}
        self.assertEqual(self.req("GET","/me",auth).json()["role"],"customer")
        self.assertEqual(self.req("GET","/vendor/inventory",auth).status_code,403)
        listing=self.req("GET","/products?store_id=s0").json()[0]
        lid=listing["id"]
        self.assertEqual(self.req("PUT","/wishlist/"+lid,auth).status_code,200)
        self.assertTrue(any(x["id"]==lid for x in self.req("GET","/wishlist",auth).json()))
        self.assertEqual(self.req("PUT","/cart/"+lid,auth,json={"quantity":1}).status_code,200)
        with db(True) as c: c.execute("UPDATE listings SET offer_end=? WHERE id=?",(int(time.time())-1,lid))
        self.assertEqual(self.req("GET","/products/"+lid).status_code,404)
        self.assertEqual(self.req("GET","/wishlist",auth).json(),[])
        self.assertEqual(self.req("POST","/checkout",auth,json=self.checkout_body(["s0"])).status_code,409)
        self.assertEqual(self.req("DELETE","/wishlist/"+lid,auth).status_code,200)
        with db(True) as c: c.execute("UPDATE listings SET offer_end=? WHERE id=?",(listing["offer_end"],lid))
        self.assertEqual(self.req("POST","/addresses",auth,json={"label":"Work","address":"Demo Work, Hyderabad","lat":17.44,"lon":78.35}).status_code,200)
        self.assertEqual(len(self.req("GET","/addresses",auth).json()),1)
    def test_08_promotion_and_csv_scope(self):
        packs=self.req("GET","/products?kind=BOGO&limit=500").json()
        self.assertTrue(packs)
        self.assertTrue(all(x["pack_units"]==2 and x["price"]*2==x["mrp"] for x in packs))
        packs=self.req("GET","/products?kind=BUY2GET1&limit=500").json()
        self.assertTrue(packs)
        self.assertTrue(all(x["pack_units"]==3 and x["price"]*3==x["mrp"]*2 for x in packs))
        p=self.req("GET","/vendor/inventory",self.vendor).json()[0]
        header="listing_id,mrp_paise,price_paise,stock,offer_start,offer_end,visible,offer_kind\n"
        t=int(time.time())
        row=f'{p["id"]},10000,8000,5,{t-100},{t+1000},1,PERCENTAGE'
        foreign=f'l1-0,10000,8000,5,{t-100},{t+1000},1,PERCENTAGE'
        response=self.req("POST","/vendor/inventory/import",self.vendor,json={"csv":header+row+"\n"+foreign})
        self.assertEqual(response.status_code,403)
        with db() as c: self.assertEqual(one(c,"SELECT stock FROM listings WHERE id=?",(p["id"],))["stock"],p["stock"])
        response=self.req("POST","/vendor/inventory/import",self.vendor,json={"csv":header+row})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()["updated"],1)
    def test_09_no_oversell_and_reorder(self):
        lid="l0-100"
        other=self.login("customer2")
        with db(True) as c: c.execute("UPDATE listings SET stock=1 WHERE id=?",(lid,))
        for auth in (self.customer,other):
            self.assertEqual(self.req("PUT","/cart/"+lid,auth,json={"quantity":1}).status_code,200)
        payloads=[self.checkout_body(["s0"]),self.checkout_body(["s0"])]
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(lambda pair:self.req("POST","/checkout",pair[0],json=pair[1]),zip((self.customer,other),payloads)))
        self.assertEqual(sorted(r.status_code for r in results),[200,409])
        winner=0 if results[0].status_code==200 else 1;auth=(self.customer,other)[winner]
        oid=results[winner].json()["orders"][0]["id"]
        with db() as c: self.assertEqual(one(c,"SELECT stock FROM listings WHERE id=?",(lid,))["stock"],0)
        self.assertEqual(self.req("POST","/orders/"+oid+"/reorder",auth).status_code,409)
        self.assertEqual(self.req("POST","/orders/"+oid+"/cancel",auth).status_code,200)
        self.assertEqual(self.req("POST","/orders/"+oid+"/reorder",auth).status_code,200)
        with db() as c:self.assertEqual(one(c,"SELECT stock FROM listings WHERE id=?",(lid,))["stock"],1)
    def test_10_optimizer_cost_and_performance_smoke(self):
        res=self.req("POST","/optimize",json={"items":[{"product_id":"p0","quantity":1},{"product_id":"p40","quantity":2},{"product_id":"p240","quantity":1}]})
        self.assertEqual(res.status_code,200,res.text)
        for key in ("cheapest","fastest","balanced"):
            plan=res.json()[key]
            with db() as c:
                fees=sum(one(c,"SELECT fee FROM stores WHERE name=?",(name,))["fee"] for name in plan["stores"])
            self.assertEqual(plan["total"],sum(x["quantity"]*x["price"] for x in plan["lines"])+fees)
            self.assertEqual(sum(x["quantity"] for x in plan["lines"]),4)
        start=time.perf_counter()
        with ThreadPoolExecutor(8) as pool:
            responses=list(pool.map(lambda _:self.req("GET","/products?limit=50"),range(40)))
        elapsed=time.perf_counter()-start
        self.assertTrue(all(r.status_code==200 for r in responses))
        print(f"Local in-process API smoke: 40 requests, 8 worker threads, {elapsed:.3f} seconds ({40/elapsed:.1f} req/s); not production load testing.")
    def test_11_nearby_only_ordering(self):
        # Check the exact store location, a remote customer, a narrower local radius, and store availability.
        auth=self.login("customer3")
        original_orders=self.req("GET","/orders",auth).json()
        with db() as c:
            store=one(c,"SELECT * FROM stores WHERE id='s0'")
        here=f"lat={store['lat']}&lon={store['lon']}&radius=2"
        far="lat=0&lon=0&radius=15"
        items=self.req("GET","/products?store_id=s0&"+here).json()
        self.assertTrue(items)
        lid=items[0]["id"]
        self.assertIn("s0",[x["id"] for x in self.req("GET","/stores?"+here).json()])
        self.assertEqual(self.req("GET","/stores?"+far).json(),[])
        self.assertEqual(self.req("GET","/products?store_id=s0&"+far).json(),[])
        self.assertEqual(self.req("GET","/products/"+lid+"?"+far).status_code,404)
        self.assertEqual(self.req("PUT","/cart/"+lid+"?"+far,auth,json={"quantity":1}).status_code,409)
        self.assertEqual(self.req("PUT","/cart/"+lid+"?"+here,auth,json={"quantity":1}).status_code,200)
        body=self.checkout_body(["s0"])
        body["stores"][0].update(lat=0,lon=0,radius=15)
        self.assertEqual(self.req("POST","/checkout",auth,json=body).status_code,409)
        body["stores"][0].update(lat=store["lat"]+.02,lon=store["lon"],radius=1)
        self.assertEqual(self.req("POST","/checkout",auth,json=body).status_code,409)
        for col in ("open","verified"):
            with db(True) as c: c.execute(f"UPDATE stores SET {col}=0 WHERE id='s0'")
            try:
                self.assertNotIn("s0",[s["id"] for s in self.req("GET","/stores?"+here).json()])
                self.assertEqual(self.req("GET","/products?store_id=s0&"+here).json(),[])
                self.assertEqual(self.req("PUT","/cart/"+lid+"?"+here,auth,json={"quantity":2}).status_code,409)
            finally:
                with db(True) as c: c.execute(f"UPDATE stores SET {col}=1 WHERE id='s0'")
        with db(True) as c: c.execute("UPDATE stores SET service_radius=0.1 WHERE id='s0'")
        try:
            near=f"lat={store['lat']+.02}&lon={store['lon']}&radius=5"
            self.assertNotIn("s0",[s["id"] for s in self.req("GET","/stores?"+near).json()])
            self.assertEqual(self.req("GET","/products?store_id=s0&"+near).json(),[])
            body["stores"][0].update(lat=store["lat"]+.02,lon=store["lon"],radius=5)
            self.assertEqual(self.req("POST","/checkout",auth,json=body).status_code,409)
        finally:
            with db(True) as c: c.execute("UPDATE stores SET service_radius=? WHERE id='s0'",(store["service_radius"],))
        self.assertTrue(self.req("GET","/cart",auth).json())
        self.assertEqual(self.req("GET","/orders",auth).json(),original_orders)
        self.assertEqual(self.req("PUT","/cart/"+lid+"?"+far,auth,json={"quantity":0}).status_code,200)
if __name__=="__main__":unittest.main(verbosity=2)
