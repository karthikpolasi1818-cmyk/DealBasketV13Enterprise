import os, tempfile, unittest, base64, io
from pathlib import Path
T=tempfile.TemporaryDirectory()
for k in ('DEALBASKET_DATABASE_URL','DEALBASKET_REDIS_URL','DEALBASKET_ENV'):os.environ.pop(k,None)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/'branch.sqlite3'),DEALBASKET_STORE_MODE='real',DEALBASKET_LAUNCH='1',DEALBASKET_SECRET='v21-test-only')
from fastapi.testclient import TestClient
from app.main import app
from app.db import db, uid, password_hash, now, one
from app.partner_admin import onboard
from app.excel_inventory import template
from openpyxl import load_workbook
PW='v21-long-test-password'
def workbook():
    w=load_workbook(io.BytesIO(template()));w['Products'].append(['001','Milk','Test','1 L','Dairy',60,55,5,'','']);f=io.BytesIO();w.save(f);w.close();return base64.b64encode(f.getvalue()).decode()
class BranchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=TestClient(app);cls.c=cls.ctx.__enter__()
        with db(True) as c:
            for name,role in [('admin','admin'),('customer','customer')]:
                c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(name,name+'@test.local',name,role,password_hash(PW)))
        def make(key):return onboard(place_id=key,name=key,address='Fixture',lat=17.44,lon=78.35,radius=3,fee=0,minimum=0,email=key+'@test.local',password=PW)
        cls.a=make('owner');cls.other=make('other')
        cls.admin=cls.login('admin');cls.owner=cls.login('owner');cls.outsider=cls.login('other')
        r=cls.c.put('/api/launch/admin/stores/'+cls.a,headers=cls.admin,json={'enabled':False,'prep_minutes':5,'confirmed':False});assert r.status_code==200,r.text
        body={'owner_email':'owner@test.local','name':'Branch B','area':'Fixture B','place_id':'branch-b','lat':17.44,'lon':78.35,'authorized':True}
        assert cls.c.post('/api/v21/admin/branches',headers=cls.owner,json=body).status_code==403
        r=cls.c.post('/api/v21/admin/branches',headers=cls.admin,json=body);assert r.status_code==201,r.text;cls.b=r.json()['id']
        assert cls.c.post('/api/v21/admin/branches',headers=cls.admin,json=body).status_code==409
        cls.staff=cls.create('staff',cls.a);cls.staff2=cls.create('staff2',cls.b)
        cls.h=cls.login('staff',True);cls.h2=cls.login('staff2',True)
        with db(True) as c:
            c.execute("INSERT INTO parent_orders(id,user_id,total,payment_method,created,idem,request_hash) VALUES(?,?,?,?,?,?,?)",('parent','customer',100,'COD',now(),'fixture','fixture'))
            for oid,sid in [('order-a',cls.a),('order-b',cls.b)]:
                c.execute("INSERT INTO orders(id,parent_id,store_id,user_id,status,subtotal,delivery_fee,total,discount,address,lat,lon,slot,eta,otp,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(oid,'parent',sid,'customer','PLACED',100,0,100,0,'private',17.44,78.35,'asap',15,'123456',now()))
    @classmethod
    def tearDownClass(cls):cls.ctx.__exit__(None,None,None)
    @classmethod
    def login(cls,key,staff=False):
        r=cls.c.post('/api/v21/store/login' if staff else '/api/auth/login',json={'email':key+'@test.local','password':PW});assert r.status_code==200,r.text;return {'Authorization':'Bearer '+r.json()['access_token']}
    @classmethod
    def create(cls,key,sid):
        r=cls.c.post('/api/v21/merchant/branches/'+sid+'/staff',headers=cls.owner,json={'name':key,'email':key+'@test.local','password':PW});assert r.status_code==201,r.text;return r.json()['id']
    def test_01_multi_branch(self):
        r=self.c.get('/api/v21/merchant/branches',headers=self.owner);self.assertEqual({x['id'] for x in r.json()},{self.a,self.b})
        self.assertEqual(self.c.get('/api/v21/merchant/branches/'+self.a+'/orders',headers=self.outsider).status_code,404)
        self.assertEqual(self.c.post('/api/v21/merchant/branches/'+self.a+'/staff',headers=self.outsider,json={'name':'Fake','email':'fake@test.local','password':PW}).status_code,404)
        self.assertEqual(self.c.get('/api/v21/merchant/branches',headers=self.h).status_code,401)
        self.assertEqual(self.c.get('/api/v21/store/me',headers=self.owner).status_code,401)
        self.assertEqual(self.c.post('/api/auth/login',json={'email':'staff@test.local','password':PW}).status_code,401)
    def test_02_inventory(self):
        path='/api/v21/store/'+self.a
        body=dict(expected_revision=0,observed_at=now(),confirmed_unreserved=True,workbook_b64=workbook())
        for verb in ('preview-excel','sync-excel'):
            self.assertEqual(self.c.post(path+'/'+verb,headers=self.h2,json=body).status_code,404)
        r=self.c.post(path+'/preview-excel',headers=self.h,json=body);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.c.get(path+'/inventory',headers=self.h).json()['products'],[])
        r=self.c.post(path+'/sync-excel',headers=self.h,json=body);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(self.c.post(path+'/sync-excel',headers=self.h,json=body).status_code,409)
        self.assertEqual(self.c.get(path+'/inventory',headers=self.h).json()['products'][0]['stock'],5)
        self.assertEqual(self.c.get('/api/v21/store/'+self.b+'/inventory',headers=self.h2).json()['products'],[])
        self.assertEqual(self.c.get('/api/v21/store/'+self.b+'/inventory',headers=self.h).status_code,404)
        self.assertEqual(self.c.post('/api/launch/vendor/'+self.a+'/sync-excel',headers=self.h,json=body).status_code,401)
        with db() as c:self.assertIsNotNone(one(c,"SELECT id FROM audit WHERE user_id=? AND action='launch_inventory_sync'",(self.staff,)))
    def test_03_orders(self):
        path='/api/v21/store/'+self.a+'/orders'
        rows=self.c.get(path,headers=self.h).json();self.assertEqual([x['id'] for x in rows],['order-a']);self.assertEqual(set(rows[0]),{'id','status','created','items'})
        self.assertEqual(self.c.post(path+'/order-b/status',headers=self.h,json={'status':'CONFIRMED'}).status_code,404)
        self.assertEqual(self.c.post(path+'/order-a/status',headers=self.h,json={'status':'READY'}).status_code,409)
        for state in ('CONFIRMED','PICKING','PACKED','READY'):
            self.assertEqual(self.c.post(path+'/order-a/status',headers=self.h,json={'status':state}).status_code,200)
        self.assertEqual(self.c.post(path+'/order-a/status',headers=self.h,json={'status':'DELIVERED'}).status_code,422)
        self.assertEqual(self.c.post('/api/orders/order-a/status',headers=self.h,json={'status':'PICKED_UP'}).status_code,401)
    def test_04_revocation(self):
        self.assertEqual(self.c.delete('/api/v21/merchant/branches/'+self.a+'/staff/'+self.staff,headers=self.outsider).status_code,404)
        self.assertEqual(self.c.delete('/api/v21/merchant/branches/'+self.a+'/staff/'+self.staff,headers=self.owner).status_code,200)
        self.assertEqual(self.c.get('/api/v21/store/me',headers=self.h).status_code,401)
        self.assertEqual(self.c.get('/api/v21/store/me',headers=self.h2).status_code,200)
    def test_05_disable_and_logout(self):
        with db(True) as c:c.execute("UPDATE partner_stores SET active=0 WHERE store_id=?",(self.b,))
        self.assertEqual(self.c.get('/api/v21/store/me',headers=self.h2).status_code,401)
        with db(True) as c:c.execute("UPDATE partner_stores SET active=1 WHERE store_id=?",(self.b,))
        self.assertEqual(self.c.post('/api/v21/store/logout',headers=self.h2).status_code,200)
        self.assertEqual(self.c.get('/api/v21/store/me',headers=self.h2).status_code,401)
if __name__=='__main__':unittest.main()
