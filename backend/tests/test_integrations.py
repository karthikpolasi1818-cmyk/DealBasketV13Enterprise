"""Isolated tests. All sellers and external responses are synthetic test fixtures."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
T=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"integrations.sqlite3"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="test-secret")
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,now,uid,password_hash,one
from app.partner_admin import onboard
from app.integrations import BridgeResponse
class Integrations(unittest.TestCase):
    def test_pos_credential_scope_and_snapshot(self):
        with TestClient(app) as c:
            def store(n):
                sid=onboard(place_id=n,name=n,address="test",lat=17.44,lon=78.35,radius=2,fee=0,minimum=0,email=n+"@test.local",password="long-test-password")
                with db(True) as conn:conn.execute("INSERT INTO launch_stores(store_id,enabled,prep_minutes) VALUES(?,1,3)",(sid,))
                return sid,{"Authorization":"Bearer "+c.post("/api/auth/login",json={"email":n+"@test.local","password":"long-test-password"}).json()["access_token"]}
            s,v=store("pos-one");s2,v2=store("pos-two")
            url="/api/integrations/pos/"+s
            self.assertEqual(c.post(url+"/credential",headers=v2).status_code,404)
            self.assertEqual(c.get(url+"/state").status_code,401)
            key=c.post(url+"/credential",headers=v).json()["key"]
            h={"X-DealBasket-POS-Key":key}
            self.assertEqual(c.get("/api/integrations/pos/"+s2+"/state",headers=h).status_code,401)
            self.assertEqual(c.get(url+"/state",headers=h).json()["revision"],0)
            csv="sku,name,brand,pack,category,mrp_paise,price_paise,stock,image_url\nmilk,Milk,Test,1 L,Dairy,6000,5000,5,\n"
            b={"expected_revision":0,"observed_at":now(),"confirmed_unreserved":True,"csv":csv}
            self.assertEqual(c.post(url+"/snapshot",json={**b,"observed_at":now()-400},headers=h).status_code,422)
            self.assertEqual(c.post(url+"/snapshot",json=b,headers=h).status_code,200)
            self.assertEqual(c.post(url+"/snapshot",json=b,headers=h).status_code,409)
            self.assertEqual(c.get("/api/products?lat=17.44&lon=78.35").json(),[]) # no acknowledged terms/zone
            with db() as conn:self.assertNotEqual(one(conn,"SELECT token_hash FROM pos_credentials WHERE store_id=?",(s,))["token_hash"],key)
            key2=c.post(url+"/credential",headers=v).json()["key"]
            self.assertEqual(c.get(url+"/state",headers=h).status_code,401)
            self.assertEqual(c.delete(url+"/credential",headers=v).status_code,200)
            self.assertEqual(c.get(url+"/state",headers={"X-DealBasket-POS-Key":key2}).status_code,401)
    def test_ondc_isolation(self):
        with TestClient(app) as c:
            with db(True) as conn:conn.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(uid("a"),"ondc-admin@test.local","Operator","admin",password_hash("long-test-password")))
            admin={"Authorization":"Bearer "+c.post("/api/auth/login",json={"email":"ondc-admin@test.local","password":"long-test-password"}).json()["access_token"]}
            customer={"Authorization":"Bearer "+c.post("/api/auth/register",json={"name":"Test Buyer","email":"ondc-buyer@test.local","password":"long-test-password"}).json()["access_token"]}
            b={"query":"milk","lat":17.44,"lon":78.35,"radius":5}
            path="/api/integrations/ondc/search"
            env={"DEALBASKET_ONDC_MODE":"sandbox","DEALBASKET_ONDC_BRIDGE_URL":"https://test.invalid/catalog","DEALBASKET_ONDC_BRIDGE_KEY":"fixture"}
            item={"seller_id":"s","item_id":"i","seller_name":"Fixture","name":"Milk","pack":"1 L","currency":"INR","mrp_paise":6000,"price_paise":5000,"available":True,"serviceable":True,"lat":17.44,"lon":78.35,"observed_at":now()}
            with patch.dict(os.environ,env),patch("app.integrations.bridge_search",return_value=BridgeResponse(environment="sandbox",results=[item,{**item,"observed_at":now()-400}])) as bridge:
                self.assertEqual(c.post(path,json=b,headers=customer).status_code,403)
                bridge.assert_not_called()
                r=c.post(path,json=b,headers=admin);self.assertEqual(r.status_code,200,r.text)
                self.assertEqual(len(r.json()["results"]),1)
                self.assertFalse(r.json()["results"][0]["orderable"])
                with patch.dict(os.environ,{"DEALBASKET_ONDC_MODE":"live","DEALBASKET_ONDC_APPROVAL_REF":""}):
                    self.assertEqual(c.post(path,json=b,headers=customer).status_code,503)
                with patch.dict(os.environ,{"DEALBASKET_ONDC_MODE":"live","DEALBASKET_ONDC_APPROVAL_REF":"fixture approval"}):
                    self.assertEqual(c.post(path,json=b,headers=customer).status_code,502)
                    bridge.return_value=BridgeResponse(environment="live",results=[item])
                    self.assertEqual(c.post(path,json=b,headers=customer).json()["environment"],"live")
            self.assertEqual(c.get("/api/products?lat=17.44&lon=78.35").json(),[])
if __name__=="__main__":unittest.main()
