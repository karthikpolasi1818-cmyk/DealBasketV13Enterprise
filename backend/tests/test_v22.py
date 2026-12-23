import os,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
T=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"v22.sqlite3"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="test-v22-only")
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,now,password_hash,one
from app import v22
PW='v22-test-password'
class V22(unittest.TestCase):
    def test_checkout_and_onboarding(self):
        with TestClient(app) as c:
            with db(True) as d:
                for i,r in [('a','customer'),('b','customer'),('admin','admin')]:
                    d.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(i,i+'@test.local',i,r,password_hash(PW)))
                d.execute("INSERT INTO launch_quotes VALUES(?,?,?,?)",('quote-test','a',json.dumps({'plans':[{'total':5500},{'total':6500}]}),now()+60))
            def login(k):
                r=c.post('/api/auth/login',json={'email':k+'@test.local','password':PW})
                self.assertEqual(r.status_code,200,r.text)
                return {'Authorization':'Bearer '+r.json()['access_token']}
            a,b,admin=map(login,['a','b','admin'])
            path='/api/v22/checkout/test-qr'
            body={'quote_id':'quote-test'}
            self.assertEqual(c.post(path,headers=a,json=body).status_code,503)
            qr={'id':'qr_fixture','payment_amount':12000,'fixed_amount':True,'usage':'single_use','image_url':'https://rzp.io/test'}
            with patch.object(v22.gateway,'config',return_value=('rzp_test_example','secret','secret')),patch.object(v22.gateway,'gateway',return_value=qr) as call:
                self.assertEqual(c.post(path,headers=b,json=body).status_code,409)
                self.assertEqual(c.post(path,headers=admin,json=body).status_code,403)
                r=c.post(path,headers=a,json=body)
                self.assertEqual(r.status_code,200,r.text);data=r.json()
                self.assertEqual(data['amount'],12000);self.assertFalse(data['fulfillment'])
                self.assertEqual(c.post(path,headers=a,json=body).json()['id'],data['id'])
                self.assertEqual(call.call_count,1)
                verify=path+'/'+data['id']+'/verify'
                self.assertEqual(c.post(verify,headers=b).status_code,404)
                call.return_value={'items':[{'id':'pay_fixture','amount':1,'currency':'INR','status':'captured','method':'upi'}]}
                self.assertFalse(c.post(verify,headers=a).json()['captured'])
                call.return_value={'items':[{'id':'pay_fixture','amount':12000,'currency':'INR','status':'captured','method':'upi'}]}
                self.assertTrue(c.post(verify,headers=a).json()['captured'])
            with db() as d:self.assertEqual(one(d,'SELECT count(*) n FROM orders')['n'],0)
            vendor={'kind':'vendor','name':'New Merchant','email':'owner@test.local','password':PW,'store_name':'Branch A','address':'Fixture','place_id':'test-place','lat':17.44,'lon':78.35,'authorized':True}
            r=c.post('/api/platform/apply',json=vendor);self.assertEqual(r.status_code,201,r.text)
            r=c.post('/api/platform/applications/'+r.json()['id']+'/review',headers=admin,json={'approve':True,'verified':True})
            self.assertEqual(r.status_code,200,r.text)
            owner=login('owner')
            branch=c.get('/api/v21/merchant/branches',headers=owner).json()[0]
            self.assertEqual(branch['open'],0);self.assertEqual(branch['enabled'],0)
            self.assertEqual(c.get('/api/launch/vendor/'+branch['id']+'/sync-state',headers=owner).status_code,200)
            rider={'kind':'delivery','name':'Rider Test','email':'rider@test.local','password':PW,'lat':17.44,'lon':78.35,'phone':'bad','vehicle':'Bike'}
            self.assertEqual(c.post('/api/platform/apply',json=rider).status_code,422)
            rider['phone']='+919000000000'
            r=c.post('/api/platform/apply',json=rider);self.assertEqual(r.status_code,201,r.text)
            apps=c.get('/api/platform/applications',headers=admin).json()
            self.assertEqual(next(x for x in apps if x['id']==r.json()['id'])['payload']['vehicle'],'Bike')
