import os, tempfile, unittest, json
from pathlib import Path
T=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(T.name)/'portals.sqlite3'),DEALBASKET_STORE_MODE='real',DEALBASKET_LAUNCH='1',DEALBASKET_SECRET='test-partners-only',DEALBASKET_PARTNER_PORTALS='1')
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,password_hash,one
PW='portal-test-password'
class PartnerPortals(unittest.TestCase):
    def test_portals_and_onboarding(self):
        with TestClient(app) as c:
            for path in ('/merchant','/store','/rider','/admin','/partner-portal.js','/partner-portal.css','/'):
                self.assertEqual(c.get(path).status_code,200,path)
            self.assertEqual(c.get('/api/partner-portals/profile').status_code,401)
            with db(True) as d:
                d.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",('admin-test','admin@portal.test','Admin','admin',password_hash(PW)))
            def login(email):
                return c.post('/api/auth/login',json={'email':email,'password':PW})
            admin={'Authorization':'Bearer '+login('admin@portal.test').json()['access_token']}
            base=dict(kind='delivery',name='Test Rider',email='rider@portal.test',password=PW,phone='9999999999',vehicle='Motorcycle',vehicle_registration='TS00TEST123',lat=17.4,lon=78.4,beneficiary_name='Test Rider',bank_last4='1234',identity_consent=True,payout_consent=True)
            self.assertEqual(c.post('/api/partner-portals/apply/rider',json={**base,'vehicle_registration':''}).status_code,422)
            self.assertEqual(c.post('/api/partner-portals/apply/rider',json={**base,'bank_account':'12345678901'}).status_code,422)
            self.assertEqual(c.post('/api/partner-portals/apply/merchant',json=base).status_code,422)
            r=c.post('/api/partner-portals/apply/rider',json=base);self.assertEqual(r.status_code,201,r.text)
            self.assertEqual(login(base['email']).status_code,401)
            aid=r.json()['id']
            self.assertEqual(c.post('/api/platform/applications/'+aid+'/review',headers=admin,json={'approve':True,'verified':False}).status_code,422)
            self.assertEqual(c.post('/api/platform/applications/'+aid+'/review',headers=admin,json={'approve':True,'verified':True}).status_code,200)
            rider={'Authorization':'Bearer '+login(base['email']).json()['access_token']}
            p=c.get('/api/partner-portals/profile',headers=rider).json()
            self.assertEqual(p['vehicle_registration'],base['vehicle_registration'])
            self.assertEqual(p['bank_last4'],'1234');self.assertEqual(p['payout_verification'],'NOT_PROVIDER_VERIFIED')
            self.assertEqual(c.get('/api/platform/applications',headers=rider).status_code,403)
            self.assertEqual(c.get('/api/v21/merchant/branches',headers=rider).status_code,403)
            m={**base,'kind':'vendor','name':'Test Merchant','email':'merchant@portal.test','business_name':'Test Business','store_name':'First Branch','address':'Fixture road','place_id':'test-portal-place','authorized':True}
            r=c.post('/api/partner-portals/apply/merchant',json=m);self.assertEqual(r.status_code,201,r.text)
            self.assertEqual(c.post('/api/platform/applications/'+r.json()['id']+'/review',headers=admin,json={'approve':True,'verified':True}).status_code,200)
            merchant={'Authorization':'Bearer '+login(m['email']).json()['access_token']}
            branches=c.get('/api/v21/merchant/branches',headers=merchant).json();self.assertEqual(len(branches),1)
            self.assertFalse(branches[0]['enabled'])
            with db() as d:
                row=one(d,"SELECT payload FROM partner_applications WHERE id=?",(aid,))
                self.assertNotIn('password',json.loads(row['payload']))
if __name__=='__main__':unittest.main()
