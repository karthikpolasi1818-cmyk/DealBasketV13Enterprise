import os, sys, tempfile, types, unittest
from unittest.mock import patch
from pathlib import Path
T=tempfile.TemporaryDirectory()
for key in ("DEALBASKET_DATABASE_URL","DEALBASKET_REDIS_URL","DEALBASKET_ENV"):
    os.environ.pop(key,None)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"v26.sqlite"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="v26-fixture-only",DEALBASKET_V17_PAUSE_ORDERS="1")
from fastapi.testclient import TestClient
from app.main import app,issue,pack_key
from app.db import db,now
from app import postgres,v26

class StartupTests(unittest.TestCase):
    def test_retry_startup_only(self):
        class OperationalError(Exception):
            sqlstate=None
        conn=object()
        fake=types.SimpleNamespace(OperationalError=OperationalError,ClientCursor=object(),connect=unittest.mock.Mock(side_effect=[OperationalError(),conn]))
        with patch.dict(sys.modules,{"psycopg":fake,"psycopg.rows":types.SimpleNamespace(dict_row=object())}),patch("app.postgres.time.sleep"):
            self.assertIs(postgres.connect("fixture",startup=True),conn)
            self.assertEqual(fake.connect.call_count,2)
            fake.connect.side_effect=OperationalError()
            with self.assertRaises(OperationalError):postgres.connect("fixture")
    def test_auth_failure_no_retry(self):
        class OperationalError(Exception):
            sqlstate="28P01"
        fake=types.SimpleNamespace(OperationalError=OperationalError,ClientCursor=object(),connect=unittest.mock.Mock(side_effect=OperationalError()))
        with patch.dict(sys.modules,{"psycopg":fake,"psycopg.rows":types.SimpleNamespace(dict_row=object())}):
            with self.assertRaises(OperationalError):postgres.connect("fixture",startup=True)
            fake.connect.assert_called_once()

class CommercialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=TestClient(app);cls.client=cls.ctx.__enter__()
        with db(True) as c:
            for user,role in (("admin","admin"),("customer","customer")):
                c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(user,user+"@example.invalid",user,role,"unused"))
            c.execute("INSERT INTO products VALUES(?,?,?,?,?,?)",("p",None,"Milk","Brand","1 L","Milk"))
        cls.admin={"Authorization":"Bearer "+issue({"id":"admin"})}
        cls.customer={"Authorization":"Bearer "+issue({"id":"customer"})}
    @classmethod
    def tearDownClass(cls):cls.ctx.__exit__(None,None,None)
    def test_release_and_analytics(self):
        self.assertEqual(self.client.get("/api/health").json()["source_release"],"26.0.0-dev")
        self.assertEqual(self.client.get("/api/v26/admin/analytics",headers=self.customer).status_code,403)
        r=self.client.get("/api/v26/admin/analytics",headers=self.admin)
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["orders"]["orders"],0)
        self.assertFalse(self.client.get("/api/v26/release").json()["live_payments"])
    def test_catalogue_verified(self):
        url="/api/v26/admin/catalogue/p"
        body={"gtin":"4006381333931","name":"Milk","brand":"Brand","pack":"1 L","verified":True}
        self.assertEqual(self.client.put(url,headers=self.customer,json=body).status_code,403)
        self.assertEqual(self.client.put(url,headers=self.admin,json={**body,"gtin":"4006381333932"}).status_code,422)
        r=self.client.put(url,headers=self.admin,json=body);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["gtin"],"04006381333931")
        self.assertEqual(self.client.put(url,headers=self.admin,json={**body,"pack":"2 L"}).status_code,409)
        self.assertEqual(pack_key({"canonical_gtin":r.json()["gtin"],"name":"Other"}),pack_key({"canonical_gtin":r.json()["gtin"],"name":"Milk"}))
    def test_paused_dispatch(self):
        with db(True) as c:self.assertEqual(v26.dispatch_waiting(c),0)

    def test_z_redispatch_exclusive(self):
        from app.db import one
        with db(True) as c:
            c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",("rider","rider@example.invalid","rider","delivery","unused"))
            c.execute("UPDATE launch_zone SET enabled=1 WHERE id=1")
            c.execute("INSERT INTO stores(id,name,area,lat,lon,service_radius,fee,minimum,rating,reviews) VALUES(?,?,?,?,?,?,?,?,?,?)",("s","Fixture","Fixture",17.4401,78.3489,2,0,0,0,0))
            c.execute("INSERT INTO rider_state VALUES(?,?,?,?)",("rider",1,17.4401,78.3489))
            c.execute("INSERT INTO launch_rider_gps VALUES(?,?)",("rider",now()))
            c.execute("INSERT INTO parent_orders VALUES(?,?,?,?,?,?,?)",("parent","customer",200,"COD",now(),"idem","hash"))
            for oid in ("a","b"):
                c.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(oid,"parent","s","customer",None,"READY",100,0,100,0,"Fixture",17.4401,78.3489,"ASAP",0,15,"123456",now()))
            with patch("app.v17.ordering_paused",return_value=False):
                self.assertEqual(v26.dispatch_waiting(c),1)
                self.assertEqual(v26.dispatch_waiting(c),0)
            self.assertEqual(one(c,"SELECT count(*) n FROM orders WHERE rider_id='rider'")["n"],1)
            self.assertEqual(one(c,"SELECT state FROM v15_rider_offers WHERE rider_id='rider'")["state"],"PENDING")
