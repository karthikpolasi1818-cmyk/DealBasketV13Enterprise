import os, tempfile, time, unittest
from unittest.mock import patch
from pathlib import Path
work=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(work.name)/'test.sqlite'),DEALBASKET_STORE_MODE='demo',DEALBASKET_ENV='pilot',DEALBASKET_SECRET='pilot-test-key',DEALBASKET_PHONE_PROJECT='dealbasket-518209',DEALBASKET_PHONE_TEST_NUMBER='+919999999999')
for key in ('DEALBASKET_DATABASE_URL','DEALBASKET_REDIS_URL','DEALBASKET_LIVE_ONLY','DEALBASKET_LAUNCH'):os.environ.pop(key,None)
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,one
from app.phone_auth import validate_claims

def claims(**extra):
    return dict({'aud':'dealbasket-518209','iss':'https://securetoken.google.com/dealbasket-518209','sub':'test-firebase-uid','phone_number':'+919999999999','firebase':{'sign_in_provider':'phone'},'auth_time':int(time.time())},**extra)

class TestPhone(unittest.TestCase):
    def test_claims(self):
        self.assertEqual(validate_claims(claims(),'dealbasket-518209',int(time.time()))[0],'test-firebase-uid')
        for extra in ({'aud':'wrong'},{'iss':'wrong'},{'firebase':{'sign_in_provider':'password'}},{'auth_time':0},{'phone_number':'x'},{'sub':''}):
            with self.assertRaises(ValueError):validate_claims(claims(**extra),'dealbasket-518209',int(time.time()))
    def test_exchange(self):
        with TestClient(app) as c:
            p='/api/auth/firebase-phone'; body={'id_token':'x'*128}
            with patch('app.phone_auth.verify_provider_token',side_effect=ValueError('bad signature')):
                self.assertEqual(c.post(p,json=body).status_code,401)
            with patch('app.phone_auth.verify_provider_token',return_value=claims(phone_number='+918888888888')):
                self.assertEqual(c.post(p,json=body).status_code,403)
            with patch('app.phone_auth.verify_provider_token',return_value=claims()):
                first=c.post(p,json=body); self.assertEqual(first.status_code,200,first.text)
                second=c.post(p,json=body); self.assertEqual(second.status_code,200,second.text)
                self.assertEqual(first.json()['user']['id'],second.json()['user']['id'])
                self.assertEqual(first.json()['user']['role'],'customer')
                auth={'Authorization':'Bearer '+first.json()['access_token']}
                self.assertEqual(c.get('/api/orders',headers=auth).status_code,200)
                self.assertEqual(c.get('/api/platform/vendor',headers=auth).status_code,403)
                with db(True) as conn:conn.execute('UPDATE users SET active=0 WHERE id=?',(first.json()['user']['id'],))
                self.assertEqual(c.post(p,json=body).status_code,403)
            with patch.dict(os.environ,{'DEALBASKET_ENV':'production'}):
                self.assertEqual(c.post(p,json=body).status_code,503)
if __name__=='__main__':unittest.main()
