"""Isolated pilot contracts: no network or real database."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
T=tempfile.TemporaryDirectory()
for k in ("DEALBASKET_DATABASE_URL","DEALBASKET_REDIS_URL","DEALBASKET_ENV","DEALBASKET_LIVE_ONLY","DEALBASKET_FCM_ENABLED","GOOGLE_APPLICATION_CREDENTIALS","DEALBASKET_V17_PAUSE_ORDERS"):
    os.environ.pop(k,None)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"test.db"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="test-only")
from app.main import app,issue
from app.db import db,one,now
from app import v17
from fastapi.testclient import TestClient

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=TestClient(app);cls.client=cls.ctx.__enter__()
        with db(True) as c:
            for i,r in (("a","admin"),("b","customer"),("c","customer"),("r","delivery")):
                c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(i,i+"@test.invalid",i,r,"unused"))
            c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",("s",None,"Fixture","Pilot",17.44,78.35,2,100,0,0,0,1,1))
            c.execute("INSERT INTO partner_stores VALUES(?,?,?,?)",("s","fixture",1,now()))
            c.execute("INSERT INTO parent_orders VALUES(?,?,?,?,?,?,?)",("parent","b",1000,"COD",now(),"fixture","hash"))
            c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",("child","parent","s","b",None,"READY",900,100,1000,0,"fixture address",17.44,78.35,"ASAP",0,12,"123456",now()))
    @classmethod
    def tearDownClass(cls):cls.ctx.__exit__(None,None,None)
    def h(self,i):return {"Authorization":"Bearer "+issue({"id":i})}
    def test_support_lifecycle(self):
        path="/api/v17/support"
        self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.post(path,headers=self.h("c"),json={"subject":"Delivery","body":"Need assistance","order_id":"child"}).status_code,404)
        r=self.client.post(path,headers=self.h("b"),json={"subject":"Delivery","body":"Need assistance","order_id":"child"})
        self.assertEqual(r.status_code,201,r.text)
        p=path+"/"+r.json()["id"]
        self.assertEqual(self.client.get(p,headers=self.h("c")).status_code,404)
        self.assertEqual(self.client.put(p+"/state",headers=self.h("b"),json={"closed":True}).status_code,403)
        self.assertEqual(self.client.post(p+"/messages",headers=self.h("a"),json={"body":"We will check."}).status_code,200)
        self.assertEqual(len(self.client.get(p,headers=self.h("b")).json()["messages"]),2)
        self.assertEqual(self.client.put(p+"/state",headers=self.h("a"),json={"closed":True}).status_code,200)
        self.assertEqual(self.client.post(p+"/messages",headers=self.h("b"),json={"body":"Again"}).status_code,409)
    def test_order_pause(self):
        with patch.dict(os.environ, {"DEALBASKET_V17_PAUSE_ORDERS":"1"}):
            for path in ("/api/checkout", "/api/launch/quote"):
                self.assertEqual(self.client.post(path,headers=self.h("b"),json={}).status_code,423)
            self.assertTrue(self.client.get("/api/v17/status",headers=self.h("b")).json()["ordering_paused"])
    def test_status_and_operations(self):
        self.assertFalse(self.client.get("/api/v17/status",headers=self.h("b")).json()["live_payments"])
        self.assertEqual(self.client.get("/api/v17/admin/operations",headers=self.h("b")).status_code,403)
        self.assertEqual(self.client.get("/api/v17/admin/operations",headers=self.h("a")).status_code,200)
    def test_heartbeat_scope(self):
        p="/api/v17/gps/heartbeat"
        self.assertEqual(self.client.post(p,headers=self.h("b"),json={"lat":17,"lon":78}).status_code,403)
        self.assertEqual(self.client.post(p,headers=self.h("r"),json={"lat":17,"lon":78}).json()["updated_orders"],0)
        with db(True) as c:
            c.execute("INSERT INTO rider_state VALUES(?,?,?,?)",("r",0,17,78))
            c.execute("UPDATE orders SET rider_id='r',status='PICKED_UP' WHERE id='child'")
        result=self.client.post(p,headers=self.h("r"),json={"lat":17.4,"lon":78.3}).json()
        self.assertEqual(result["updated_orders"],1)
        self.assertFalse(result["available"])
        with db() as c:
            self.assertEqual(one(c,"SELECT available FROM rider_state WHERE user_id='r'")["available"],0)
    def test_push_scope_and_cursor(self):
        p="/api/v17/devices"; token="test_token_"+"x"*30
        self.assertEqual(self.client.put(p,headers=self.h("b"),json={"token":token}).status_code,503)
        with patch.object(v17,"fcm_enabled",return_value=True):
            self.assertEqual(self.client.put(p,headers=self.h("b"),json={"token":token}).status_code,200)
            self.assertEqual(self.client.put(p,headers=self.h("c"),json={"token":token}).status_code,409)
            other="other_token_"+"y"*30
            self.assertEqual(self.client.put(p,headers=self.h("c"),json={"token":other}).status_code,200)
        with db(True) as c:c.execute("INSERT INTO order_history(order_id,status,created,actor) VALUES(?,?,?,?)",("child","READY",now(),"a"))
        with patch.object(v17,"send_push",return_value=True) as send:
            v17.push_once();v17.push_once()
            send.assert_called_once_with(token)
        self.assertEqual(self.client.post(p+"/remove",headers=self.h("b"),json={"token":token}).status_code,200)
        with db() as c:self.assertIsNone(one(c,"SELECT token FROM v17_devices WHERE token=?",(token,)))
if __name__=="__main__":unittest.main(verbosity=2)
