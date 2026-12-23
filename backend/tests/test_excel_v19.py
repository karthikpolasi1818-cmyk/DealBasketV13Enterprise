import base64, io, os, tempfile, unittest, sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from openpyxl import load_workbook
T=tempfile.TemporaryDirectory()
for k in ('DEALBASKET_DATABASE_URL','DEALBASKET_REDIS_URL','DEALBASKET_ENV','DEALBASKET_LIVE_ONLY'):os.environ.pop(k,None)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/'excel.sqlite3'),DEALBASKET_STORE_MODE='real',DEALBASKET_LAUNCH='1',DEALBASKET_SECRET='test-only')
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,uid,password_hash,now,one
from app.partner_admin import onboard
from app.excel_inventory import template,convert

def workbook(sku='0001',price=55,stock=5,formula=False):
 b=load_workbook(io.BytesIO(template()));s=b['Products'];s.append([sku,'Milk','Test','1 L','Dairy',60,'=1+1' if formula else price,stock,'','']);f=io.BytesIO();b.save(f);b.close();return base64.b64encode(f.getvalue()).decode()
class TestExcel(unittest.TestCase):
 def test_conversion(self):
  data=convert(workbook());self.assertIn('0001,Milk,Test,1 L,Dairy,6000,5500,5',data)
  for encoded in ('invalid',workbook(formula=True),workbook(price=55.001),workbook(stock=1.5),workbook(sku=1)):
   with self.assertRaises(ValueError):convert(encoded)
 def test_roles_revision_atomic(self):
  with TestClient(app) as c:
   def login(email):
    v=c.post('/api/auth/login',json={'email':email,'password':'long-test-password'});self.assertEqual(v.status_code,200,v.text);return {'Authorization':'Bearer '+v.json()['access_token']}
   with db(True) as conn:conn.execute('INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)',(uid('admin'),'admin@test.local','Admin','admin',password_hash('long-test-password')))
   admin=login('admin@test.local')
   def onboard_store(key):return onboard(place_id='test-'+key,name='Test '+key,address='Test location',lat=17.44,lon=78.35,radius=3,fee=0,minimum=0,email=key+'@test.local',password='long-test-password',shop_group='groceries')
   a,b=onboard_store('a'),onboard_store('b');v1,v2=login('a@test.local'),login('b@test.local')
   for sid in (a,b):self.assertEqual(c.put('/api/launch/admin/stores/'+sid,headers=admin,json={'enabled':False,'prep_minutes':3,'confirmed':False}).status_code,200)
   path='/api/launch/vendor/'+a+'/sync-excel';body={'expected_revision':0,'observed_at':now(),'confirmed_unreserved':True,'workbook_b64':workbook()}
   self.assertEqual(c.post(path,json=body).status_code,401)
   self.assertEqual(c.post(path,json=body,headers=admin).status_code,403)
   self.assertEqual(c.post(path,json=body,headers=v2).status_code,404)
   r=c.post(path,json=body,headers=v1);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['updated'],1)
   self.assertEqual(c.post(path,json=body,headers=v1).status_code,409)
   self.assertEqual(c.post(path,json={**body,'expected_revision':1,'workbook_b64':workbook(price=65)},headers=v1).status_code,422)
   with db() as conn:
    self.assertEqual(one(conn,'SELECT price,stock,visible FROM listings WHERE store_id=?',(a,)),{'price':5500,'stock':5,'visible':1})
    self.assertIsNone(one(conn,'SELECT id FROM listings WHERE store_id=?',(b,)))
   r=c.get('/api/launch/inventory-template.xlsx');self.assertEqual(r.status_code,200);self.assertTrue(r.content.startswith(b'PK'))
if __name__=='__main__':unittest.main()
