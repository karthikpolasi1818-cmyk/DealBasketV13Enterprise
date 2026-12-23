"""Read-only preview and multi-store order lifecycle with Excel instead of CSV."""
import base64,io,os,sys,unittest
from pathlib import Path
from openpyxl import load_workbook
sys.path.insert(0,str(Path(__file__).resolve().parent))
from test_excel_v19 import workbook, template, convert, app, db, uid, password_hash, now, one, onboard, TestClient
class PreviewTests(unittest.TestCase):
    def test_preview_readonly_and_invalid(self):
        with TestClient(app) as c:
            sid=onboard(place_id='preview-mvp',name='Preview merchant',address='Fixture',lat=17.44,lon=78.35,radius=3,fee=0,minimum=0,email='preview-owner@test.local',password='long-test-password',shop_group='groceries')
            with db(True) as conn:
                conn.execute('INSERT INTO launch_stores(store_id,enabled,prep_minutes) VALUES(?,?,?)',(sid,0,3))
            def login(email):
                data=c.post('/api/auth/login',json={'email':email,'password':'long-test-password'})
                self.assertEqual(data.status_code,200,data.text)
                return {'Authorization':'Bearer '+data.json()['access_token']}
            auth=login('preview-owner@test.local')
            path='/api/launch/vendor/'+sid+'/preview-excel'
            body={'expected_revision':0,'observed_at':now(),'confirmed_unreserved':True,'workbook_b64':workbook()}
            self.assertEqual(c.post(path,json=body).status_code,401)
            preview=c.post(path,json=body,headers=auth)
            self.assertEqual(preview.status_code,200,preview.text)
            self.assertEqual(preview.json()['discounted'],1)
            self.assertEqual(preview.json()['rows'],1)
            with db() as conn:
                self.assertEqual(one(conn,'SELECT revision FROM launch_stores WHERE store_id=?',(sid,))['revision'],0)
                self.assertEqual(one(conn,'SELECT count(*) n FROM listings WHERE store_id=?',(sid,))['n'],0)
            self.assertEqual(c.post(path,headers=auth,json={**body,'workbook_b64':workbook(price=65)}).status_code,422)
            book=load_workbook(io.BytesIO(base64.b64decode(workbook())))
            book['Products'].append(['0001','Duplicate','Test','1 L','Dairy',60,55,1,'',''])
            out=io.BytesIO();book.save(out);book.close()
            self.assertEqual(c.post(path,headers=auth,json={**body,'workbook_b64':base64.b64encode(out.getvalue()).decode()}).status_code,422)
            self.assertEqual(c.post(path,headers=auth,json={**body,'observed_at':now()-600}).status_code,422)
            self.assertEqual(c.post(path,headers=auth,json={**body,'expected_revision':9}).status_code,409)
            r=c.post(path.replace('preview-excel','sync-excel'),json=body,headers=auth)
            self.assertEqual(r.status_code,200,r.text)
            self.assertEqual(c.post(path,json=body,headers=auth).status_code,409)
if __name__=='__main__':unittest.main()
