"""Explicitly local-only synthetic fixtures. Passwords generated per run; no production data."""
import json, os, secrets
from .db import db, one, uid, now, password_hash, init, POSTGRES, LAUNCH_MODE, DB
from .main import app  # loads the route modules in normal startup order
from .v21 import initialize
from .partner_admin import onboard, upsert_catalog

def seed():
    if os.getenv('DEALBASKET_V21_DEMO')!='1' or POSTGRES or not LAUNCH_MODE or os.getenv('DEALBASKET_ENV')=='production' or not DB.endswith('/v21-fixtures.sqlite3'):
        raise RuntimeError('Only the isolated V21 fixture database may be seeded.')
    init();initialize()
    # Fail if this is not a fresh fixture workspace, avoiding duplicate accounts or rotation.
    with db() as c:
        if one(c,'SELECT id FROM users LIMIT 1'):raise RuntimeError('Fixture data already exists. Use the saved private credentials.')
    roles=['customer','owner','store','rider','admin']
    creds={r:{'email':r+'@v21.demo.invalid','password':secrets.token_urlsafe(18)} for r in roles}
    a=onboard(place_id='fixture-v21-a',name='Sample Branch A',address='Synthetic branch – no real shop',lat=17.4401,lon=78.3489,radius=2,fee=0,minimum=0,email=creds['owner']['email'],password=creds['owner']['password'])
    with db(True) as c:
        owner=one(c,'SELECT vendor_id FROM stores WHERE id=?',(a,))['vendor_id']
        b=uid('fixture_')
        c.execute('INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)',(b,owner,'Sample Branch B','Synthetic branch – no real shop',17.441,78.349,2,0,0,0,0,0,1))
        c.execute('INSERT INTO partner_stores VALUES(?,?,?,?)',(b,'fixture-v21-b',1,now()))
        c.execute('INSERT INTO store_profiles VALUES(?,?)',(b,'general'))
        for sid in [a,b]:c.execute('INSERT INTO launch_stores(store_id,enabled,prep_minutes) VALUES(?,0,5)',(sid,))
        for key,role in [('customer','customer'),('rider','delivery'),('admin','admin')]:
            ident=uid('fixture_');r=creds[key]
            c.execute('INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)',(ident,r['email'],'Fixture '+key,role,password_hash(r['password'])))
            if role=='delivery':c.execute('INSERT INTO rider_state VALUES(?,?,?,?)',(ident,0,17.44,78.35))
        r=creds['store'];c.execute('INSERT INTO v21_store_operators VALUES(?,?,?,?,?,?,1,?)',(uid('staff_'),owner,a,r['email'],'Sample operator',password_hash(r['password']),now()))
        customer=one(c,'SELECT id FROM users WHERE email=?',(creds['customer']['email'],))['id']
        p=uid('fixture_parent_')
        c.execute('INSERT INTO parent_orders(id,user_id,total,payment_method,created,idem,request_hash) VALUES(?,?,?,?,?,?,?)',(p,customer,11000,'COD',now(),'v21-demo','fixture'))
        c.execute('INSERT INTO payments(id,parent_id,amount,status) VALUES(?,?,?,?)',(uid('fixture_pay_'),p,11000,'COD_PENDING'))
        for sid in [a,b]:
            oid=uid('fixture_order_')
            upsert_catalog(sid,[{'sku':'DEMO-MILK','name':'Sample milk','brand':'Fixture','pack':'1 L','category':'Dairy','mrp_paise':'6000','price_paise':'5500','stock':'5','image_url':''}],owner_id=owner,snapshot=True,conn=c)
            listing=one(c,'SELECT id FROM listings WHERE store_id=?',(sid,))['id']
            c.execute('INSERT INTO orders(id,parent_id,store_id,user_id,status,subtotal,delivery_fee,total,discount,address,lat,lon,slot,eta,otp,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(oid,p,sid,customer,'PLACED',5500,0,5500,500,'Synthetic address',17.44,78.35,'fixture',15,'000000',now()))
            c.execute('INSERT INTO order_items VALUES(?,?,?,?,?,?,?)',(oid,listing,'Sample milk','1 L',1,5500,6000))
    print(json.dumps(creds,indent=2))
if __name__=='__main__':seed()
