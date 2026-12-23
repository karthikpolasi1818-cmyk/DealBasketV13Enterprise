"""V21 branch staff: independently authenticated, strictly branch scoped."""
import csv, io, hashlib, secrets, re
from contextlib import asynccontextmanager
from typing import Literal
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from .db import db, one, many, uid, now, password_hash, check_password, audit, history
from .main import role, error, BEARER
from .hardening import rate_limit
from .launch_api import ExcelSync, Sync, excel_to_csv, inventory_state, apply_snapshot, require_launch
from .maps_provider import SHOP_GROUPS

SCHEMA = """
CREATE TABLE IF NOT EXISTS v21_store_operators(id TEXT PRIMARY KEY, owner_id TEXT NOT NULL REFERENCES users(id), store_id TEXT NOT NULL REFERENCES stores(id), email TEXT UNIQUE NOT NULL, name TEXT NOT NULL, password TEXT NOT NULL, active INTEGER NOT NULL, created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v21_store_sessions(token_hash TEXT PRIMARY KEY, operator_id TEXT NOT NULL REFERENCES v21_store_operators(id), expires INTEGER NOT NULL);
CREATE INDEX IF NOT EXISTS v21_operator_store ON v21_store_operators(store_id);
CREATE INDEX IF NOT EXISTS v21_session_operator ON v21_store_sessions(operator_id);
"""
router = APIRouter(prefix='/api/v21', tags=['V21 branches'])
SCOPE = """ FROM v21_store_operators o JOIN stores s ON s.id=o.store_id AND s.vendor_id=o.owner_id
 JOIN users u ON u.id=o.owner_id AND u.active=1 AND u.role='vendor'
 JOIN partner_stores p ON p.store_id=s.id AND p.active=1
 WHERE o.active=1 AND s.verified=1 """
def digest(token): return hashlib.sha256(token.encode()).hexdigest()
def scope(c, token, sid=None):
    if not token or not token.startswith('db21_'): error(401,'Store operator sign-in required.')
    op=one(c,"SELECT o.id,o.name,o.email,o.owner_id,o.store_id,s.name store_name,s.area "+SCOPE+
        " AND EXISTS(SELECT 1 FROM v21_store_sessions t WHERE t.operator_id=o.id AND t.token_hash=? AND t.expires>?)",(digest(token),now()))
    if not op:error(401,'Store session expired or access revoked.')
    if sid is not None and op['store_id']!=sid:error(404,'Branch not found.')
    return op
def token(cred=Depends(BEARER)):
    if not cred:error(401,'Store operator sign-in required.')
    return cred.credentials
def owned(c, sid, owner):
    if not one(c,"SELECT s.id FROM stores s JOIN partner_stores p ON p.store_id=s.id JOIN users u ON s.vendor_id=u.id WHERE s.id=? AND s.vendor_id=? AND p.active=1 AND s.verified=1 AND u.active=1 AND u.role='vendor'",(sid,owner)):error(404,'Authorized branch not found.')
def email_value(email):
    email=email.strip().lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+',email):error(422,'Enter a valid email.')
    return email

class Login(BaseModel):
    email:str=Field(min_length=3,max_length=150)
    password:str=Field(min_length=12,max_length=128)
class Staff(Login):
    name:str=Field(min_length=2,max_length=80)
class Branch(BaseModel):
    owner_email:str=Field(min_length=3,max_length=150)
    name:str=Field(min_length=2,max_length=120)
    area:str=Field(min_length=2,max_length=250)
    place_id:str=Field(min_length=2,max_length=200)
    lat:float=Field(ge=-90,le=90)
    lon:float=Field(ge=-180,le=180)
    radius:float=Field(default=3,ge=.1,le=15)
    fee:int=Field(default=0,ge=0,le=100000)
    minimum:int=Field(default=0,ge=0,le=1000000)
    shop_group:str='general'
    authorized:bool=False
class Progress(BaseModel):
    status:Literal['CONFIRMED','PICKING','PACKED','READY']

@router.get('/release')
def release():return {'version':'21.0.0','apps':['customer','merchant','store','delivery','admin'],'public_launch_approved':False}

@router.post('/admin/branches',status_code=201)
def add_branch(b:Branch,u=Depends(role('admin'))):
    require_launch()
    if not b.authorized or b.shop_group not in SHOP_GROUPS or not all(x.strip() for x in (b.name,b.area,b.place_id)):error(422,'Confirm authorization and enter valid branch details.')
    with db(True) as c:
        owner=one(c,"SELECT id FROM users WHERE email=? AND role='vendor' AND active=1",(email_value(b.owner_email),))
        if not owner:error(404,'Active merchant owner not found.')
        if one(c,"SELECT store_id FROM partner_stores WHERE place_id=?",(b.place_id.strip(),)):error(409,'Place ID already registered.')
        sid=uid('branch_')
        c.execute("INSERT INTO stores VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",(sid,owner['id'],b.name.strip(),b.area.strip(),b.lat,b.lon,b.radius,b.fee,b.minimum,0,0,0,1))
        c.execute("INSERT INTO partner_stores VALUES(?,?,?,?)",(sid,b.place_id.strip(),1,now()))
        c.execute("INSERT INTO store_profiles VALUES(?,?)",(sid,b.shop_group))
        c.execute("INSERT INTO launch_stores(store_id,enabled,prep_minutes) VALUES(?,0,5)",(sid,))
        audit(c,u['id'],'v21_branch_created',sid)
    return {'id':sid,'enabled':False,'open':False}

@router.get('/merchant/branches')
def branches(u=Depends(role('vendor'))):
    with db() as c:
        rows=many(c,"SELECT s.id,s.name,s.area,s.open,s.verified,p.active,l.enabled,l.revision FROM stores s LEFT JOIN partner_stores p ON p.store_id=s.id LEFT JOIN launch_stores l ON l.store_id=s.id WHERE s.vendor_id=? ORDER BY s.name,s.id",(u['id'],))
        for row in rows:
            row.update(one(c,"SELECT count(*) order_count,coalesce(sum(CASE WHEN status='DELIVERED' THEN subtotal ELSE 0 END),0) delivered_subtotal FROM orders WHERE store_id=?",(row['id'],)))
            row['staff']=many(c,"SELECT id,name,email,active FROM v21_store_operators WHERE owner_id=? AND store_id=? ORDER BY name",(u['id'],row['id']))
    return rows
@router.get('/merchant/branches/{sid}/orders')
def owner_orders(sid:str,u=Depends(role('vendor'))):
    with db() as c:
        owned(c,sid,u['id'])
        return many(c,"SELECT id,status,subtotal,created FROM orders WHERE store_id=? ORDER BY created DESC LIMIT 100",(sid,))
@router.post('/merchant/branches/{sid}/staff',status_code=201)
def create_staff(sid:str,b:Staff,u=Depends(role('vendor'))):
    require_launch()
    rate_limit('v21-staff',u['id'],30,60)
    email=email_value(b.email)
    if len(b.name.strip())<2:error(422,'Enter a name.')
    hashed=password_hash(b.password)
    with db(True) as c:
        owned(c,sid,u['id'])
        if one(c,"SELECT id FROM v21_store_operators WHERE email=?",(email,)) or one(c,"SELECT id FROM users WHERE email=?",(email,)):error(409,'Email already assigned.')
        oid=uid('staff_')
        c.execute("INSERT INTO v21_store_operators VALUES(?,?,?,?,?,?,1,?)",(oid,u['id'],sid,email,b.name.strip(),hashed,now()))
        audit(c,u['id'],'v21_staff_created',oid)
    return {'id':oid,'store_id':sid,'email':email}
@router.delete('/merchant/branches/{sid}/staff/{oid}')
def revoke(sid:str,oid:str,u=Depends(role('vendor'))):
    with db(True) as c:
        owned(c,sid,u['id'])
        if not one(c,"SELECT id FROM v21_store_operators WHERE id=? AND owner_id=? AND store_id=?",(oid,u['id'],sid)):error(404,'Staff not found.')
        c.execute("UPDATE v21_store_operators SET active=0 WHERE id=?",(oid,))
        c.execute("DELETE FROM v21_store_sessions WHERE operator_id=?",(oid,))
        audit(c,u['id'],'v21_staff_revoked',oid)
    return {'ok':True}
@router.post('/store/login')
def login(b:Login,request:Request):
    email=email_value(b.email)
    rate_limit('v21-store-login-ip',request.client.host if request.client else 'local',30,60)
    rate_limit('v21-store-login-email',email,8,300)
    with db(True) as c:
        op=one(c,"SELECT o.id,o.name,o.store_id,o.password,s.name store_name "+SCOPE+" AND o.email=?",(email,))
        if not check_password(b.password,op['password'] if op else '600000:'+('00'*16)+':'+('00'*32)) or not op:error(401,'Invalid store credentials.')
        raw='db21_'+secrets.token_urlsafe(48)
        c.execute("DELETE FROM v21_store_sessions WHERE expires<=? OR operator_id=?",(now(),op['id']))
        c.execute("INSERT INTO v21_store_sessions VALUES(?,?,?)",(digest(raw),op['id'],now()+28800))
        audit(c,op['id'],'v21_staff_login',op['store_id'])
    return {'access_token':raw,'user':{'id':op['id'],'name':op['name'],'role':'store','store_id':op['store_id'],'store_name':op['store_name']},'expires_in':28800}
@router.post('/store/logout')
def logout(t=Depends(token)):
    with db(True) as c:
        scope(c,t);c.execute("DELETE FROM v21_store_sessions WHERE token_hash=?",(digest(t),))
    return {'ok':True}
@router.get('/store/me')
def me(t=Depends(token)):
    with db() as c:
        op=scope(c,t)
        return {k:op[k] for k in ('id','name','email','store_id','store_name','area')}
@router.get('/store/{sid}/inventory')
def inventory(sid:str,t=Depends(token)):
    require_launch()
    with db() as c:
        op=scope(c,t,sid)
        return {**inventory_state(c,sid,op['owner_id']),
            'products':many(c,"SELECT p.sku,q.name,q.pack,l.price,l.mrp,l.stock,l.visible FROM listings l JOIN products q ON q.id=l.product_id JOIN partner_products p ON p.product_id=q.id AND p.store_id=l.store_id WHERE l.store_id=? ORDER BY q.name LIMIT 5000",(sid,))}
def excel_payload(b):
    if not b.confirmed_unreserved or not now()-300<=b.observed_at<=now()+10:error(422,'Confirm fresh, physically observed unreserved stock.')
    try:return Sync(expected_revision=b.expected_revision,observed_at=b.observed_at,confirmed_unreserved=True,csv=excel_to_csv(b.workbook_b64))
    except ValueError as e:error(422,'Excel rejected: '+str(e))
@router.post('/store/{sid}/preview-excel')
def preview(sid:str,b:ExcelSync,t=Depends(token)):
    require_launch()
    with db() as c:
        op=scope(c,t,sid);rate_limit('v21-staff-preview',op['id'],10,60)
        state=inventory_state(c,sid,op['owner_id'])
        if b.expected_revision!=state['revision']:error(409,'Inventory changed. Refresh and reconcile.')
        rows=list(csv.DictReader(io.StringIO(excel_payload(b).csv)))
        return {'rows':len(rows),'discounted':sum(int(r['price_paise'])<int(r['mrp_paise']) for r in rows),'out_of_stock':sum(int(r['stock'])==0 for r in rows),'revision':state['revision'],'reserved':state['reserved'],'snapshot':True}
@router.post('/store/{sid}/sync-excel')
def publish(sid:str,b:ExcelSync,t=Depends(token)):
    require_launch()
    with db(True) as c:
        op=scope(c,t,sid);rate_limit('v21-staff-publish',op['id'],10,60)
        return apply_snapshot(sid,excel_payload(b),op['owner_id'],conn=c,actor=op['id'])
@router.get('/store/{sid}/orders')
def orders(sid:str,t=Depends(token)):
    with db() as c:
        scope(c,t,sid)
        result=many(c,"SELECT id,status,created FROM orders WHERE store_id=? ORDER BY CASE WHEN status IN ('PLACED','CONFIRMED','PICKING','PACKED','READY') THEN 0 ELSE 1 END,created DESC LIMIT 100",(sid,))
        for row in result:row['items']=many(c,"SELECT name,pack,quantity FROM order_items WHERE order_id=?",(row['id'],))
        return result
@router.post('/store/{sid}/orders/{oid}/status')
def progress(sid:str,oid:str,b:Progress,t=Depends(token)):
    with db(True) as c:
        op=scope(c,t,sid)
        row=one(c,"SELECT status FROM orders WHERE id=? AND store_id=?",(oid,sid))
        if not row:error(404,'Order not found.')
        if {'PLACED':'CONFIRMED','CONFIRMED':'PICKING','PICKING':'PACKED','PACKED':'READY'}.get(row['status'])!=b.status:error(409,'Invalid preparation transition.')
        c.execute("UPDATE orders SET status=? WHERE id=? AND store_id=?",(b.status,oid,sid))
        history(c,oid,b.status,op['id']);audit(c,op['id'],'v21_store_status:'+b.status,oid)
    return {'id':oid,'status':b.status}
def initialize():
    with db(True) as c:c.executescript(SCHEMA)
def install(app):
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(a):
        async with previous(a):
            initialize()
            yield
    app.router.lifespan_context=lifespan
    app.include_router(router)
