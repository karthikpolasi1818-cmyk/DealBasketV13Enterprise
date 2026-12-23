import os,tempfile,unittest,hmac,hashlib,json
from pathlib import Path
from unittest.mock import patch
T=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(T.name)/'v23.sqlite3'),DEALBASKET_STORE_MODE='real',DEALBASKET_LAUNCH='1',DEALBASKET_SECRET='test-v23-only',DEALBASKET_V23_TEST='1')
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,password_hash,one,now
from app.v23_settlements import split
PW='test-password-v23'
class SettlementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=TestClient(app);cls.c=cls.ctx.__enter__()
        with db(True) as d:
            for ident,role in [('v23admin','admin'),('v23merchant','vendor'),('v23rider','delivery'),('v23other','delivery')]:
                d.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(ident,ident+'@test.local',ident,role,password_hash(PW)))
        cls.h={}
        for k in ('v23admin','v23merchant','v23rider','v23other'):
            r=cls.c.post('/api/auth/login',json={'email':k+'@test.local','password':PW});assert r.status_code==200,r.text
            cls.h[k]={'Authorization':'Bearer '+r.json()['access_token']}
        cls.base='/api/v23/settlements'
        cls.admin=cls.h['v23admin']
        cls.sample={'merchant_email':'v23merchant@test.local','rider_email':'v23rider@test.local','subtotal_paise':100000,'delivery_fee_paise':5000,'commission_bps':1000,'rider_bps':8000}
    @classmethod
    def tearDownClass(cls):cls.ctx.__exit__(None,None,None)
    def new(self):
        r=self.c.post(self.base+'/admin/sample',json=self.sample,headers=self.admin);self.assertEqual(r.status_code,200,r.text)
        bid=r.json()['id']; rows=self.c.get(self.base+'/records',headers=self.admin).json()
        return r.json(),{x['kind']:x for x in rows if x['batch_id']==bid}
    def test_01_math(self):
        self.assertEqual(split(100000,5000,1000,8000),(90000,4000,11000))
        for s in range(0,111):
            a,b,c=split(s,101,3333,6667);self.assertEqual(a+b+c,s+101)
    def test_02_permissions_and_simulation(self):
        self.assertEqual(self.c.post(self.base+'/admin/sample',json=self.sample,headers=self.h['v23rider']).status_code,403)
        batch,p=self.new();self.assertEqual(batch['platform_gross'],11000)
        self.assertEqual(self.c.get(self.base+'/records',headers=self.h['v23other']).json(),[])
        self.assertTrue(all(x['kind']=='merchant' for x in self.c.get(self.base+'/records',headers=self.h['v23merchant']).json()))
        url=self.base+'/admin/payout/'+p['merchant']['id']+'/run';body={'mode':'simulation','confirmed':True}
        self.assertEqual(self.c.post(url,json=body,headers=self.h['v23merchant']).status_code,403)
        self.assertEqual(self.c.post(url,json={'mode':'simulation','confirmed':False},headers=self.admin).status_code,422)
        self.assertEqual(self.c.post(url,json=body,headers=self.admin).json()['state'],'SIMULATED_TEST')
        self.assertEqual(self.c.post(url,json=body,headers=self.admin).status_code,409)
        with db() as d:self.assertIsNone(one(d,'SELECT * FROM v15_rider_earnings LIMIT 1'))
    def test_03_provider_test_and_webhook(self):
        _,p=self.new();pid=p['rider']['id'];fid='fa_TEST123456';provider='pout_TEST123456';payload={'id':provider,'reference_id':pid,'fund_account_id':fid,'amount':4000,'currency':'INR','status':'processing'}
        def fake(method,path,body=None,idem=None):
            if path.startswith('fund_accounts/'):return {'id':fid,'active':True,'account_type':'bank_account'}
            if method=='POST':
                self.assertEqual(idem,pid);self.assertEqual(body['amount'],4000);self.assertEqual(body['fund_account_id'],fid)
                return payload
            return {**payload,'status':'processed'}
        with patch.dict(os.environ,{'DEALBASKET_X_TEST_KEY':'rzp_test_mock','DEALBASKET_X_TEST_SECRET':'mock-secret','DEALBASKET_X_TEST_SOURCE':'1234567890','DEALBASKET_X_TEST_WEBHOOK_SECRET':'test-webhook-secret'}),patch('app.v23_settlements.gateway',side_effect=fake):
            r=self.c.post(self.base+'/admin/beneficiary',headers=self.admin,json={'email':'v23rider@test.local','fund_id':fid});self.assertEqual(r.status_code,200,r.text)
            url=self.base+'/admin/payout/'+pid+'/run'
            r=self.c.post(url,headers=self.admin,json={'mode':'razorpay_test','confirmed':True});self.assertEqual(r.json()['state'],'PROCESSING_TEST',r.text)
            self.assertEqual(self.c.post(url,headers=self.admin,json={'mode':'razorpay_test','confirmed':True}).status_code,409)
            raw=json.dumps({'event':'payout.processed','payload':{'payout':{'entity':payload}}}).encode()
            self.assertEqual(self.c.post(self.base+'/webhook',content=raw).status_code,401)
            headers={'X-Razorpay-Signature':hmac.new(b'test-webhook-secret',raw,hashlib.sha256).hexdigest(),'X-Razorpay-Event-Id':'test-event-1'}
            r=self.c.post(self.base+'/webhook',headers=headers,content=raw);self.assertEqual(r.json()['state'],'PROCESSED_TEST',r.text)
            self.assertTrue(self.c.post(self.base+'/webhook',headers=headers,content=raw).json()['duplicate'])
    def test_05_fixture_order_reconciliation(self):
        with db(True) as d:
            d.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",('v23cust','v23cust@test.local','Customer','customer',password_hash(PW)))
            d.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",('v23store','v23merchant','Test shop','Fixture',17.4,78.4,3,5000,0,0,0,1,1))
            d.execute("INSERT INTO parent_orders VALUES(?,?,?,?,?,?,?)",('v23parent','v23cust',105000,'COD',now(),'key','hash'))
            d.execute("INSERT INTO orders VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",('v23order','v23parent','v23store','v23cust','v23rider','DELIVERED',100000,5000,105000,0,'Fixture',17.4,78.4,'asap',0,15,'123456',now()))
            d.execute("INSERT INTO merchant_ledger(order_id,store_id,agreement_ref,commission_bps,merchandise,commission,merchant_due,delivery_fee) VALUES(?,?,?,?,?,?,?,?)",('v23order','v23store','fixture-agreement',1000,100000,10000,90000,5000))
        url=self.base+'/admin/order/v23order'
        self.assertEqual(self.c.post(url,headers=self.admin,json={'rider_bps':8000}).status_code,409)
        with db(True) as d:
            d.execute("INSERT INTO cod_collections VALUES(?,?,?,?)",('v23order',105000,'v23rider',now()))
            d.execute("UPDATE merchant_ledger SET cash_verified_at=? WHERE order_id=?",(now(),'v23order'))
        first=self.c.post(url,headers=self.admin,json={'rider_bps':8000});self.assertEqual(first.status_code,200,first.text)
        self.assertEqual(first.json()['merchant_due'],90000)
        self.assertEqual(self.c.post(url,headers=self.admin,json={'rider_bps':9000}).json()['id'],first.json()['id'])
        with db() as d:self.assertIsNone(one(d,"SELECT payout_at FROM merchant_ledger WHERE order_id='v23order'")['payout_at'])
    def test_04_live_blocked(self):
        with patch.dict(os.environ,{'DEALBASKET_ENV':'production'}):
            self.assertEqual(self.c.get(self.base+'/status',headers=self.admin).status_code,403)
        with patch.dict(os.environ,{'DEALBASKET_X_TEST_KEY':'rzp_live_never','DEALBASKET_X_TEST_SECRET':'mock-secret','DEALBASKET_X_TEST_SOURCE':'1234567890'}):
            self.assertFalse(self.c.get(self.base+'/status',headers=self.admin).json()['razorpayx_test_configured'])
if __name__=='__main__':unittest.main()
