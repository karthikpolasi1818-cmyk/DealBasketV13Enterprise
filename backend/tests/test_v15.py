"""Isolated SQLite contract tests. Never access real PostgreSQL or provider."""
import os,tempfile,unittest,json,hashlib,hmac
from pathlib import Path
from unittest.mock import patch
T=tempfile.TemporaryDirectory()
# Dedicated invocation (do not run in a shared import process with other app tests).
for key in ("DEALBASKET_DATABASE_URL","DEALBASKET_REDIS_URL","DEALBASKET_ENV","DEALBASKET_LIVE_ONLY"):
    os.environ.pop(key,None)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"test.sqlite"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="unit-test-only")
from app.main import app,issue
from app import v15_commerce as v
from app.db import db,one,now,password_hash
from fastapi.testclient import TestClient
from fastapi import HTTPException
class CommerceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.context=TestClient(app);cls.client=cls.context.__enter__()
        with db(True) as c:
            for id,role in (("admin","admin"),("buyer","customer"),("r1","delivery"),("r2","delivery")):
                c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(id,id+"@example.test",id,role,"unused"))
            c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("s",None,"Fixture","Pilot",17.44,78.35,2,100,0,0,0,1,1))
            c.execute("INSERT INTO partner_stores VALUES(?,?,?,?)",("s","fixture",1,now()))
            c.execute("UPDATE launch_zone SET lat=17.44,lon=78.35,radius=3,enabled=1 WHERE id=1")
            for r in ("r1","r2"):
                c.execute("INSERT INTO rider_state VALUES(?,?,?,?)",(r,1,17.44,78.35));c.execute("INSERT INTO launch_rider_gps VALUES(?,?)",(r,now()))
            c.execute("INSERT INTO parent_orders VALUES(?,?,?,?,?,?,?)",("parent","buyer",1000,"COD",now(),"fixture","hash"))
            c.execute("INSERT INTO payments VALUES(?,?,?,?,?)",("payment","parent",1000,"COD_PENDING",0))
            c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",("child","parent","s","buyer","r1","READY",900,100,1000,0,"fixture address",17.44,78.35,"ASAP",0,12,"123456",now()))
    @classmethod
    def tearDownClass(cls):cls.context.__exit__(None,None,None)
    def headers(self,id):return {"Authorization":"Bearer "+issue({"id":id})}
    def test_01_disabled_and_role_gate(self):
        self.assertFalse(self.client.get('/api/v15/status').json()['live_payments'])
        self.assertEqual(self.client.post('/api/v15/test/qr',headers=self.headers("buyer"),json={"amount_paise":1000}).status_code,403)
        with patch.dict(os.environ,{"DEALBASKET_RAZORPAY_TEST_KEY":"rzp_live_fake","DEALBASKET_RAZORPAY_TEST_SECRET":"abcdefgh","DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET":"long-fixture-secret"}):
            self.assertEqual(self.client.post('/api/v15/test/qr',headers=self.headers("admin"),json={"amount_paise":1000}).status_code,503)
        self.assertEqual(self.client.post('/api/store/webhooks/razorpay-qr',json={}).status_code,423)
    def test_01b_legacy_routes_and_records(self):
        import sys
        self.assertNotIn("app.store_live",sys.modules)
        self.assertNotIn("app.rider_portal",sys.modules)
        self.assertEqual(self.client.post('/api/store/payments/verify',json={"gateway_signature":"demo_verified"}).status_code,423)
        self.assertEqual(self.client.get('/api/rider/admin/applications').status_code,423)
        self.assertEqual(self.client.get('/merchant.html',follow_redirects=False).headers["location"],"/v15.html")
        self.assertEqual(self.client.get('/store.html',follow_redirects=False).headers["location"],"/")
        self.assertEqual(self.client.get('/api/v15/admin/legacy-review',headers=self.headers("buyer")).status_code,403)
        with db(True) as c:
            c.execute("CREATE TABLE store_orders_v14(id TEXT PRIMARY KEY,status TEXT NOT NULL)")
            c.execute("INSERT INTO store_orders_v14 VALUES('legacy-order','placed')")
        r=self.client.get('/api/v15/admin/legacy-review',headers=self.headers("admin")).json()
        self.assertEqual(r["legacy_tables"]["store_orders_v14"],1)
        self.assertFalse(r["migrated"])
        with db() as c:self.assertEqual(one(c,"SELECT status FROM store_orders_v14 WHERE id='legacy-order'")["status"],"placed")
    def test_02_acceptance_and_reassign(self):
        self.assertEqual(self.client.post('/api/orders/child/status',headers=self.headers("r1"),json={"status":"PICKED_UP"}).status_code,409)
        self.assertEqual(self.client.post('/api/v15/rider/offers/child',headers=self.headers("r2"),json={"accept":True}).status_code,404)
        v1=self.client.post('/api/v15/rider/offers/child',headers=self.headers("r1"),json={"accept":False})
        self.assertEqual(v1.status_code,200,v1.text);self.assertTrue(v1.json()["reassigned"])
        self.assertEqual(self.client.post('/api/v15/rider/offers/child',headers=self.headers("r2"),json={"accept":True}).status_code,200)
        self.assertEqual(self.client.post('/api/orders/child/status',headers=self.headers("r2"),json={"status":"PICKED_UP"}).status_code,200)
        self.assertEqual(self.client.post('/api/orders/child/gps',headers=self.headers("r1"),json={"lat":17.44,"lon":78.35}).status_code,404)
        self.assertEqual(self.client.post('/api/orders/child/gps',headers=self.headers("r2"),json={"lat":17.44,"lon":78.35}).status_code,200)
        buyer=self.client.get('/api/orders/child',headers=self.headers("buyer")).json();self.assertEqual(buyer["tracking_source"],"GPS_REPORTED")
        self.assertNotIn("otp",self.client.get('/api/orders/child',headers=self.headers("r2")).json())
    def test_03_gateway_mock_webhook_refund(self):
        env={"DEALBASKET_RAZORPAY_TEST_KEY":"rzp_test_fixture","DEALBASKET_RAZORPAY_TEST_SECRET":"secret1234","DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET":"long-fixture-secret"}
        p={"id":"pay_fixture","amount":1000,"currency":"INR","status":"captured","method":"upi"}
        def gateway(method,path,body=None):
            if path=="payments/qr_codes":return {"id":"qr_fixture","payment_amount":1000,"fixed_amount":True,"usage":"single_use","image_url":"https://rzp.io/i/fixture"}
            if path.endswith("/payments"):return {"items":[p]}
            if path.endswith("/refund"):return {"id":"rfnd_fixture","payment_id":"pay_fixture","amount":400,"status":"processed"}
            raise AssertionError(path)
        with patch.dict(os.environ,env),patch.object(v,"gateway",side_effect=gateway):
            c=self.client.post('/api/v15/test/qr',headers=self.headers("admin"),json={"amount_paise":1000})
            self.assertEqual(c.status_code,200,c.text);ref=c.json()["id"]
            raw=json.dumps({"event":"qr_code.credited","payload":{"qr_code":{"entity":{"id":"qr_fixture"}},"payment":{"entity":{"id":"pay_fixture"}}}}).encode()
            h={"X-Razorpay-Event-Id":"event1","X-Razorpay-Signature":"bad"}
            self.assertEqual(self.client.post('/api/v15/test/webhook',content=raw,headers=h).status_code,401)
            h["X-Razorpay-Signature"]=hmac.new(env["DEALBASKET_RAZORPAY_TEST_WEBHOOK_SECRET"].encode(),raw,hashlib.sha256).hexdigest()
            self.assertTrue(self.client.post('/api/v15/test/webhook',content=raw,headers=h).json()["captured"])
            self.assertTrue(self.client.post('/api/v15/test/webhook',content=raw,headers=h).json()["duplicate"])
            r=self.client.post('/api/v15/test/qr/'+ref+'/refund',headers=self.headers("admin"),json={"amount_paise":400})
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(self.client.post('/api/v15/test/qr/'+ref+'/refund',headers=self.headers("admin"),json={"amount_paise":601}).status_code,409)
            with db() as c:
                self.assertEqual(one(c,"SELECT status FROM payments WHERE id='payment'")["status"],"COD_PENDING")
                self.assertEqual(one(c,"SELECT state FROM v15_test_qr WHERE id=?",(ref,))["state"],"PART_REFUNDED_TEST")
    def test_04_signature_amount_and_urls(self):
        self.assertFalse(v.signed(b'x','','secret'));self.assertFalse(v.valid_payment({"amount":1000,"currency":"USD","status":"captured","method":"upi"},1000))
        with self.assertRaises(HTTPException):v.safe_image("https://evil.example/qr")
if __name__=="__main__":unittest.main(verbosity=2)
