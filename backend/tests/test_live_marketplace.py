"""Run separately from legacy demo tests: python -m unittest discover -s tests -p test_live_marketplace.py -v"""
import os,tempfile,unittest,time,uuid,csv
from pathlib import Path
from unittest.mock import patch
TEMP=tempfile.TemporaryDirectory()
os.environ["DEALBASKET_DB"]=str(Path(TEMP.name)/"real.sqlite3")
os.environ["DEALBASKET_STORE_MODE"]="real"
os.environ["DEALBASKET_CATALOG"]="full"
os.environ["DEALBASKET_SECRET"]="isolated-local-test"
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,one
from app.partner_admin import onboard,import_catalog
class LiveMarketplace(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(app);cls.client.__enter__()
        cls.origin=(17.44,78.35)
        cls.register=cls.client.post("/api/auth/register",json={"name":"Test User","email":"test@example.test","password":"longtestpass123"}).json()
        cls.auth={"Authorization":"Bearer "+cls.register["access_token"]}
        cls.s1=onboard(place_id="test-place-1",name="Authorized Test Market A",address="Partner supplied test address",lat=17.44,lon=78.35,radius=5,fee=1000,minimum=0,email="vendor1@example.test",password="partner-pass123",shop_group="groceries")
        cls.s2=onboard(place_id="test-place-2",name="Authorized Test Market B",address="Partner supplied test address",lat=17.45,lon=78.35,radius=5,fee=1200,minimum=0,email="vendor2@example.test",password="partner-pass123",shop_group="groceries")
        cls.csv=Path(TEMP.name)/"catalog.csv"
        cls.write_csv(cls.csv,[["milk","Milk","Test brand","1 L","Dairy",6500,6500,10,"",0,1],["rice","Rice","Test brand","1 kg","Grains",10000,8000,10,"",0,1]])
        import_catalog(cls.s1,cls.csv);import_catalog(cls.s2,cls.csv)
        # A store record and inventory without authorization must never be orderable.
        with db(True) as c:
            v=one(c,"SELECT vendor_id FROM stores WHERE id=?",(cls.s1,))["vendor_id"]
            c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("unregistered",v,"Not a partner","Test",17.44,78.35,15,0,0,0,0,1,1))
            pid=one(c,"SELECT product_id FROM partner_products WHERE store_id=?",(cls.s1,))["product_id"]
            c.execute("INSERT INTO listings VALUES(?,?,?,?,?,?,?,?,?,?,?)",("unregistered-line","unregistered",pid,1000,1000,99,0,1,1,"PERCENTAGE",1))
    @classmethod
    def tearDownClass(cls): cls.client.__exit__(None,None,None); TEMP.cleanup()
    @staticmethod
    def write_csv(path,rows):
        with path.open("w",newline="") as f:
            w=csv.writer(f);w.writerow(["sku","name","brand","pack","category","mrp_paise","price_paise","stock","image_url","offer_start","offer_end"]);w.writerows(rows)
    def req(self,method,path,**kwargs):return self.client.request(method,"/api"+path,headers=self.auth,**kwargs)
    def test_01_real_mode_no_demo(self):
        self.assertEqual(self.req("GET","/health").json()["mode"],"real")
        self.assertEqual(self.req("POST","/auth/login",json={"email":"customer@dealbasket.demo","password":"Demo@12345"}).status_code,401)
        stores=self.req("GET","/stores?lat=17.44&lon=78.35&radius=5").json()
        self.assertEqual({s["id"] for s in stores},{self.s1,self.s2})
        self.assertEqual(self.req("GET","/products?store_id=unregistered&lat=17.44&lon=78.35").json(),[])
        self.assertEqual(self.req("PUT","/cart/unregistered-line?lat=17.44&lon=78.35",json={"quantity":1}).status_code,409)
    def test_02_discovery_real_and_partner_match(self):
        def mock_item(id,lat,lon,status="OPERATIONAL"):
            return {"id":id,"displayName":{"text":id},"formattedAddress":"Test provider address","location":{"latitude":lat,"longitude":lon},"businessStatus":status}
        data=[mock_item("test-place-1",17.44,78.35),mock_item("unregistered-place",17.45,78.35),mock_item("far",0,0),mock_item("closed",17.44,78.35,"CLOSED_PERMANENTLY")]
        with patch("app.maps_provider.nearby",return_value=data):
            r=self.req("POST","/location/supermarkets",json={"lat":17.44,"lon":78.35,"radius":5})
        self.assertEqual(r.status_code,200,r.text)
        results=r.json()["stores"];self.assertEqual(len(results),2)
        self.assertTrue(results[0]["orderable"]);self.assertFalse(results[1]["orderable"])
        self.assertEqual(results[0]["partner_store_id"],self.s1)
        with patch("app.maps_provider.geocode",return_value=[{"label":"Test street","lat":17.44,"lon":78.35}]):
            self.assertEqual(self.req("POST","/location/resolve",json={"address":"Test street"}).status_code,200)
    def test_03_regular_and_expired_and_multistore_checkout(self):
        items=self.req("GET","/products?lat=17.44&lon=78.35&radius=5").json()
        self.assertEqual(len(items),4);self.assertTrue(all(not p["on_offer"] for p in items))
        self.assertTrue(all(p["mrp"]==p["price"] for p in items))
        for sid in (self.s1,self.s2):
            item=next(x for x in items if x["store_id"]==sid and x["name"]=="Milk")
            self.assertEqual(self.req("PUT","/cart/"+item["id"]+"?lat=17.44&lon=78.35&radius=5",json={"quantity":1}).status_code,200)
        stores=[{"store_id":sid,"label":"Home","address":"Test delivery address","lat":17.44,"lon":78.35,"radius":5} for sid in (self.s1,self.s2)]
        result=self.req("POST","/checkout",json={"stores":stores,"method":"SIMULATED","idempotency_key":uuid.uuid4().hex})
        self.assertEqual(result.status_code,200,result.text);self.assertEqual(len(result.json()["orders"]),2)
        self.assertEqual(result.json()["parent"]["total"],15200)
    def test_04_disable_and_catalog_snapshot(self):
        with db(True) as c:c.execute("UPDATE partner_stores SET active=0 WHERE store_id=?",(self.s2,))
        self.assertNotIn(self.s2,[s["id"] for s in self.req("GET","/stores?lat=17.44&lon=78.35").json()])
        self.assertTrue(all(p["store_id"]!=self.s2 for p in self.req("GET","/products?lat=17.44&lon=78.35").json()))
        self.write_csv(self.csv,[["milk","Milk","Test brand","1 L","Dairy",6500,6000,23,"",int(time.time())-60,int(time.time())+3600]])
        import_catalog(self.s1,self.csv)
        items=self.req("GET","/products?store_id="+self.s1+"&lat=17.44&lon=78.35").json()
        self.assertEqual(len(items),1);self.assertEqual(items[0]["price"],6000);self.assertTrue(items[0]["on_offer"])
    def test_05_missing_key_no_fake_results(self):
        with patch.dict(os.environ,{"DEALBASKET_MAPS_KEY":""}):
            r=self.req("POST","/location/supermarkets",json={"lat":17.44,"lon":78.35,"radius":5})
        self.assertEqual(r.status_code,503)
    def test_06_retail_discovery_and_price_filters(self):
        from app import maps_provider
        with patch("app.maps_provider._data",return_value={"places":[]}) as fake, patch.dict(os.environ,{"DEALBASKET_MAPS_KEY":"test-key-not-real"}):
            maps_provider.nearby(17.44,78.35,5,"all")
            types=fake.call_args.kwargs["json"]["includedTypes"]
            self.assertIn("electronics_store",types)
            self.assertIn("clothing_store",types)
            self.assertIn("grocery_store",types)
            maps_provider.nearby(17.44,78.35,5,"electronics")
            self.assertEqual(fake.call_args.kwargs["json"]["includedTypes"],["electronics_store","cell_phone_store"])
        with patch("app.maps_provider.nearby",return_value=[]) as fake:
            self.assertEqual(self.req("POST","/location/shops",json={"lat":17.44,"lon":78.35,"shop_type":"electronics"}).status_code,200)
            fake.assert_called_once_with(17.44,78.35,5,"electronics")
        now=int(time.time())
        self.write_csv(self.csv,[["milk","Milk","Test brand","1 L","Dairy",6500,6500,10,"",now-60,now+3600],["rice","Rice","Test brand","1 kg","Grains",10000,8000,10,"",now-60,now+3600]])
        import_catalog(self.s1,self.csv)
        base="/products?store_id="+self.s1+"&lat=17.44&lon=78.35&price_filter="
        self.assertEqual(len(self.req("GET",base+"all").json()),2)
        self.assertEqual([x["name"] for x in self.req("GET",base+"offers").json()],["Rice"])
        self.assertEqual([x["name"] for x in self.req("GET",base+"regular").json()],["Milk"])
    def test_07_catalog_sections(self):
        res=self.req("GET","/catalog/sections?lat=17.44&lon=78.35&radius=5")
        self.assertEqual(res.status_code,200,res.text)
        sections=res.json()
        self.assertEqual({s["name"] for s in sections},{"Dairy","Grains"})
        products=[p for section in sections for p in section["items"]]
        self.assertEqual({p["name"] for p in products},{"Milk","Rice"})
        self.assertTrue(all(p["store_id"]==self.s1 for p in products))
        self.assertEqual({p["name"]:p["on_offer"] for p in products},{"Milk":False,"Rice":True})
        self.assertEqual(self.req("GET","/catalog/sections?lat=0&lon=0&radius=5").json(),[])
    def test_08_platform_real_not_simulated(self):
        with patch.dict(os.environ,{"DEALBASKET_SMTP_HOST":"","DEALBASKET_SMTP_FROM":""}):
            self.assertEqual(self.req("POST","/platform/otp/request",json={"email":"test@example.test"}).status_code,503)
        self.assertEqual(self.req("GET","/platform/applications").status_code,403)
        self.assertEqual(self.req("POST","/platform/apply",json={"kind":"vendor","name":"Test","email":"pending@example.test","password":"long-test-password","store_name":"Store","address":"Test area","lat":17.44,"lon":78.35,"authorized":True}).status_code,422)
    def test_09_global_lookup_and_expanded_scan(self):
        from app import maps_provider
        with patch("app.maps_provider._data",return_value={"status":"ZERO_RESULTS"}) as fake,patch.dict(os.environ,{"DEALBASKET_MAPS_KEY":"test-only"}):
            self.assertEqual(maps_provider.geocode("London, United Kingdom"),[])
            self.assertNotIn("region",fake.call_args.kwargs["params"])
        def lookup(lat,lon,radius,group):
            return [{"id":"same-shop","displayName":{"text":"Test overseas shop"},"location":{"latitude":lat,"longitude":lon},"primaryType":"electronics_store","types":["electronics_store","store"],"businessStatus":"OPERATIONAL"},{"id":"far","displayName":{"text":"Far away"},"location":{"latitude":0,"longitude":0}}]
        with patch("app.main.maps_quota"),patch("app.maps_provider.nearby",side_effect=lookup) as fake:
            result=self.req("POST","/location/shops",json={"lat":51.5074,"lon":-0.1278,"radius":5,"shop_type":"all","scan":True})
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(fake.call_count,len(maps_provider.SHOP_GROUPS))
        data=result.json();self.assertEqual(len(data["stores"]),1)
        self.assertFalse(data["stores"][0]["orderable"]);self.assertEqual(data["stores"][0]["shop_group"],"electronics")
        self.assertEqual(data["request_count"],len(maps_provider.SHOP_GROUPS))
        self.assertEqual(len(data["stores"][0]["groups"]),len(maps_provider.SHOP_GROUPS))
        self.assertEqual(self.req("GET","/stores?lat=51.5074&lon=-0.1278&radius=5").json(),[])
    def test_10_smart_savings_exact_pack_and_eligibility(self):
        now=int(time.time())
        with db(True) as c:c.execute("UPDATE partner_stores SET active=1 WHERE store_id=?",(self.s2,))
        self.write_csv(self.csv,[["milk","Milk","Test brand","1 L","Dairy",6000,4500,10,"",now-60,now+3600],["rice","Rice","Test brand","1 kg","Grains",10000,8000,10,"",now-60,now+3600]])
        import_catalog(self.s1,self.csv)
        self.write_csv(self.csv,[["different-retailer-milk-sku"," milk ","TEST BRAND","1 L","Dairy",6000,4000,10,"",now-3600,now-60],["small","Milk","Test brand","500 ml","Dairy",3000,3000,10,"",0,1],["other-brand","Milk","Other brand","1 L","Dairy",2500,2500,10,"",0,1],["rice","Rice","Test brand","1 kg","Grains",7000,7000,10,"",0,1],["unavailable","Milk","Test brand","1 L","Dairy",1000,1000,0,"",0,1]])
        import_catalog(self.s2,self.csv)
        base="?lat=17.44&lon=78.35&radius=5&scope=supermarkets"
        r=self.req("GET","/products"+base+"&q=milk")
        self.assertEqual(r.status_code,200,r.text)
        items=r.json();self.assertEqual(len(items),4);self.assertNotIn("unregistered",{p["store_id"] for p in items})
        a=next(p for p in items if p["store_id"]==self.s1)
        b=next(p for p in items if p["store_id"]==self.s2 and p["name"].lower()=="milk" and p["pack"]=="1 L" and p["brand"]=="TEST BRAND")
        self.assertEqual(a["matched_store_count"],2);self.assertTrue(a["is_lowest_price"]);self.assertEqual(a["price"],4500)
        self.assertEqual(a["savings_vs_highest_paise"],1500);self.assertEqual(b["price"],6000);self.assertFalse(b["on_offer"]);self.assertEqual(b["cheaper_elsewhere_paise"],1500)
        for p in items:
            if p["id"] not in {a["id"],b["id"]}:self.assertFalse(p["is_lowest_price"]);self.assertEqual(p["matched_store_count"],1)
        detail=self.req("GET","/products/"+a["id"]+base).json()
        self.assertEqual([p["price"] for p in detail["comparison"]],[4500,6000])
        self.assertEqual(len({p["product_id"] for p in detail["comparison"]}),2)
        cheapest=self.req("GET","/products"+base+"&lowest_only=true&sort_by=price_asc").json()
        self.assertEqual([p["price"] for p in cheapest],[4500,7000])
        offers=self.req("GET","/products"+base+"&price_filter=offers&sort_by=discount").json()
        self.assertEqual([p["price"] for p in offers],[4500,8000])
        first=self.req("GET","/products"+base+"&sort_by=price_asc&limit=1").json()
        self.assertEqual(first[0]["price"],2500)
        savings=self.req("GET","/catalog/savings"+base).json()
        self.assertEqual(savings["store_count"],2);self.assertEqual(savings["compared_count"],2);self.assertEqual(savings["offer_count"],2)
        self.assertEqual([p["price"] for p in savings["lowest"]],[4500,7000])
        close=self.req("GET","/products?lat=17.44&lon=78.35&radius=0.1&scope=supermarkets&lowest_only=true").json()
        self.assertEqual(close,[])
        with db(True) as c:c.execute("UPDATE store_profiles SET shop_group='fashion' WHERE store_id=?",(self.s2,))
        self.assertEqual(self.req("GET","/products"+base+"&lowest_only=true").json(),[])
        self.assertEqual(len(self.req("GET","/products"+base.replace("supermarkets","all")+"&lowest_only=true").json()),2)
        with db(True) as c:c.execute("UPDATE store_profiles SET shop_group='groceries' WHERE store_id=?",(self.s2,));c.execute("UPDATE stores SET open=0 WHERE id=?",(self.s2,))
        self.assertEqual(self.req("GET","/products"+base+"&lowest_only=true").json(),[])
        with db(True) as c:c.execute("UPDATE stores SET open=1 WHERE id=?",(self.s2,))
if __name__=="__main__":unittest.main()
