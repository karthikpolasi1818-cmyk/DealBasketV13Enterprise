import os,tempfile,unittest,uuid
from pathlib import Path
TEMP=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(TEMP.name)/"platform.sqlite3"),DEALBASKET_STORE_MODE="demo",DEALBASKET_CATALOG="full",DEALBASKET_SECRET="test-platform-local")
os.environ["DEALBASKET_SPECIALTY_DEMO"]="0"
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,one
class Platform(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client=TestClient(app);cls.client.__enter__()
        cls.admin=cls.login("admin@dealbasket.demo","Demo@12345")
        cls.customer=cls.login("customer@dealbasket.demo","Demo@12345")
        cls.newpass="strong-pilot-password"
        cls.vendor_email="new-retailer@example.test";cls.rider_email="new-rider@example.test"
    @classmethod
    def tearDownClass(cls):cls.client.__exit__(None,None,None);TEMP.cleanup()
    @classmethod
    def login(cls,email,password):
        r=cls.client.post("/api/auth/login",json=dict(email=email,password=password));assert r.status_code==200,r.text
        return {"Authorization":"Bearer "+r.json()["access_token"]}
    def req(self,method,path,auth=None,**kw):
        return self.client.request(method,"/api"+path,headers=auth or {},**kw)
    def check(self,r,code=200):
        self.assertEqual(r.status_code,code,r.text);return r.json()
    def test_01_approval_and_authorization(self):
        body=dict(kind="vendor",name="New retailer",email=self.vendor_email,password=self.newpass,store_name="Test partner",address="Test address",lat=17.4401,lon=78.3489,radius=5,authorized=True)
        result=self.check(self.req("POST","/platform/apply",json=body),201)
        self.assertEqual(self.req("POST","/auth/login",json={"email":self.vendor_email,"password":self.newpass}).status_code,401)
        self.assertEqual(self.req("GET","/platform/applications",self.customer).status_code,403)
        self.assertEqual(self.req("POST","/platform/applications/"+result["id"]+"/review",self.admin,json={"approve":True}).status_code,422)
        self.check(self.req("POST","/platform/applications/"+result["id"]+"/review",self.admin,json={"approve":True,"verified":True}))
        cls=type(self);cls.vendor=self.login(self.vendor_email,self.newpass)
        cls.sid=self.check(self.req("GET","/platform/vendor",cls.vendor))["stores"][0]["id"]
        r=self.check(self.req("POST","/platform/apply",json=dict(kind="delivery",name="New rider",email=self.rider_email,password=self.newpass,lat=17.4401,lon=78.3489)),201)
        self.check(self.req("POST","/platform/applications/"+r["id"]+"/review",self.admin,json={"approve":True,"verified":True}))
        cls.rider=self.login(self.rider_email,self.newpass)
        self.assertFalse(self.check(self.req("GET","/platform/rider",cls.rider))["state"]["available"])
    def test_02_catalog_sku_and_settings(self):
        body=dict(sku="fresh-milk",name="Partner Whole Milk",brand="Test",pack="1 L",category="Dairy",mrp_paise=6000,price_paise=6000,stock=20,image_url="https://example.test/milk.png")
        path="/platform/vendor/stores/"+self.sid
        self.assertEqual(self.req("PUT",path+"/sku",self.customer,json=body).status_code,403)
        self.check(self.req("PUT",path+"/sku",self.vendor,json=body))
        self.check(self.req("PUT",path,self.vendor,json={"open":True,"radius":5,"fee":500,"minimum":0}))
        products=self.check(self.req("GET","/products?lat=17.4401&lon=78.3489&radius=5&store_id="+self.sid))
        self.assertEqual(len(products),1);self.assertEqual(products[0]["name"],"Partner Whole Milk");self.assertFalse(products[0]["on_offer"]);self.assertEqual(products[0]["image_url"],"https://example.test/milk.png")
        type(self).lid=products[0]["id"]
        csv="sku,name,brand,pack,category,mrp_paise,price_paise,stock,image_url\nrice,Test Rice,Test,1 kg,Grains,10000,9000,10,\n"
        self.check(self.req("POST",path+"/catalog",self.vendor,json={"csv":csv,"snapshot":False}))
        self.assertEqual(len(self.check(self.req("GET","/products?store_id="+self.sid+"&lat=17.4401&lon=78.3489"))),2)
        self.check(self.req("PUT",path,self.vendor,json={"open":False,"radius":5,"fee":500,"minimum":0}))
        self.assertEqual(self.check(self.req("GET","/products?store_id="+self.sid+"&lat=17.4401&lon=78.3489")),[])
        self.check(self.req("PUT",path,self.vendor,json={"open":True,"radius":5,"fee":500,"minimum":0}))
    def test_03_dispatch_gps_cod_return(self):
        # isolate test rider and prevent preassignment; then claim a ready order
        with db(True) as c:c.execute("UPDATE rider_state SET available=0")
        self.check(self.req("PUT","/cart/"+self.lid+"?lat=17.4401&lon=78.3489&radius=5",self.customer,json={"quantity":1}))
        res=self.check(self.req("POST","/checkout",self.customer,json={"stores":[{"store_id":self.sid,"lat":17.4401,"lon":78.3489,"address":"Test delivery address","label":"Home","radius":5}],"method":"COD","idempotency_key":uuid.uuid4().hex}))
        o=res["orders"][0];oid=o["id"];self.assertIsNone(o["rider_id"])
        for status in ["CONFIRMED","PICKING","PACKED","READY"]:self.check(self.req("POST","/orders/"+oid+"/status",self.vendor,json={"status":status}))
        self.check(self.req("PUT","/platform/rider/state",self.rider,json={"available":True,"lat":17.44,"lon":78.35}))
        jobs=self.check(self.req("GET","/platform/rider",self.rider))["jobs"];self.assertIn(oid,[j["id"] for j in jobs]);self.assertNotIn("address",jobs[0])
        self.check(self.req("POST","/platform/rider/jobs/"+oid+"/claim",self.rider))
        self.assertEqual(self.req("POST","/platform/rider/jobs/"+oid+"/claim",self.rider).status_code,409)
        self.check(self.req("POST","/orders/"+oid+"/gps",self.rider,json={"lat":17.441,"lon":78.35}))
        self.assertEqual(self.check(self.req("GET","/orders/"+oid,self.customer))["tracking_source"],"GPS_REPORTED")
        for status in ["PICKED_UP","OUT_FOR_DELIVERY","ARRIVING"]:self.check(self.req("POST","/orders/"+oid+"/status",self.rider,json={"status":status}))
        self.assertEqual(self.req("POST","/orders/"+oid+"/status",self.rider,json={"status":"DELIVERED","otp":"wrong"}).status_code,422)
        self.assertEqual(self.req("POST","/orders/"+oid+"/status",self.rider,json={"status":"DELIVERED","otp":o["otp"]}).status_code,422)
        self.check(self.req("POST","/orders/"+oid+"/status",self.rider,json={"status":"DELIVERED","otp":o["otp"],"cod_received":True}))
        self.assertEqual(self.check(self.req("GET","/orders/"+oid,self.customer))["cod_collection"]["amount"],6500)
        self.check(self.req("POST","/platform/returns/"+oid,self.customer,json={"reason":"Damaged package"}))
        self.assertEqual(self.req("POST","/platform/returns/"+oid+"/review",self.admin,json={"approve":True}).status_code,422)
        reviewed=self.check(self.req("POST","/platform/returns/"+oid+"/review",self.admin,json={"approve":True,"verified":True}))
        self.assertEqual(reviewed["status"],"APPROVED_MANUAL_CASH_REFUND")
        self.assertEqual(self.check(self.req("GET","/orders/"+oid,self.customer))["refund"]["status"],"MANUAL_REFUND_REQUIRED")
        self.assertTrue(self.check(self.req("GET","/platform/recommendations?lat=17.4401&lon=78.3489&radius=5",self.customer)))
    def test_04_demo_otp_one_time(self):
        r=self.check(self.req("POST","/platform/otp/request",json={"email":"customer@dealbasket.demo"}))
        challenge=r["challenge"];code=r["demo_code"]
        wrong="000000" if code!="000000" else "111111"
        self.assertEqual(self.req("POST","/platform/otp/verify",json={"challenge":challenge,"code":wrong}).status_code,401)
        self.assertEqual(self.check(self.req("POST","/platform/otp/verify",json={"challenge":challenge,"code":code}))["user"]["role"],"customer")
        self.assertEqual(self.req("POST","/platform/otp/verify",json={"challenge":challenge,"code":code}).status_code,401)
if __name__=="__main__":unittest.main()
