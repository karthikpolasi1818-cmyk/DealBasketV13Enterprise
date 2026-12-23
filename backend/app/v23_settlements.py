"""Isolated settlement rehearsal. No live transfer or mutation of production ledger."""
import os, re, uuid, hashlib, hmac, json
from contextlib import asynccontextmanager
from typing import Literal
import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, ConfigDict
from starlette.concurrency import run_in_threadpool
from .main import role, error, rate_limit
from .db import db, one, many, now, audit, POSTGRES
router=APIRouter(prefix='/api/v23/settlements',tags=['Settlement rehearsal'])
SCHEMA="""
CREATE TABLE IF NOT EXISTS v23_test_beneficiaries(user_id TEXT PRIMARY KEY REFERENCES users(id),fund_id TEXT UNIQUE NOT NULL,updated INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v23_test_batches(id TEXT PRIMARY KEY,source TEXT UNIQUE NOT NULL,merchant_id TEXT NOT NULL REFERENCES users(id),rider_id TEXT NOT NULL REFERENCES users(id),subtotal INTEGER NOT NULL,delivery_fee INTEGER NOT NULL,commission_bps INTEGER NOT NULL,rider_bps INTEGER NOT NULL,merchant_due INTEGER NOT NULL,rider_due INTEGER NOT NULL,platform_gross INTEGER NOT NULL,created INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS v23_test_payouts(id TEXT PRIMARY KEY,batch_id TEXT NOT NULL REFERENCES v23_test_batches(id),beneficiary TEXT NOT NULL REFERENCES users(id),kind TEXT NOT NULL,amount INTEGER NOT NULL,state TEXT NOT NULL,mode TEXT,provider_id TEXT UNIQUE,fund_id TEXT,source_hash TEXT,updated INTEGER NOT NULL,UNIQUE(batch_id,kind));
CREATE TABLE IF NOT EXISTS v23_test_events(id TEXT PRIMARY KEY,received INTEGER NOT NULL);
"""
def guard():
    if POSTGRES or os.getenv('DEALBASKET_ENV')=='production' or os.getenv('DEALBASKET_V23_TEST')!='1':
        error(403,'Settlement rehearsal requires an explicitly enabled isolated SQLite test installation.')
def config():
    guard()
    k=os.getenv('DEALBASKET_X_TEST_KEY',''); s=os.getenv('DEALBASKET_X_TEST_SECRET',''); a=os.getenv('DEALBASKET_X_TEST_SOURCE','')
    if not k.startswith('rzp_test_') or len(s)<8 or not re.fullmatch(r'[0-9]{6,40}',a):error(503,'RazorpayX test credentials and dummy source account required.')
    return k,s,a
def configured():
    from fastapi import HTTPException
    try:config();return True
    except HTTPException:return False
def gateway(method,path,body=None,idem=None):
    k,s,_=config()
    try:
        r=httpx.request(method,'https://api.razorpay.com/v1/'+path,auth=(k,s),json=body,headers={'X-Payout-Idempotency':idem} if idem else {},timeout=15,follow_redirects=False)
        r.raise_for_status();v=r.json()
        if not isinstance(v,dict):raise ValueError()
        return v
    except (httpx.HTTPError,ValueError):error(502,'Test provider result uncertain. Do not create a duplicate payout; reconcile in test dashboard.')
def ident(v,prefix):
    if not isinstance(v,str) or not re.fullmatch(prefix+r'[A-Za-z0-9]{5,80}',v):error(422,'Invalid provider reference.')
    return v
def source_hash(account):return hashlib.sha256(account.encode()).hexdigest()
def split(subtotal,fee,commission_bps,rider_bps):
    commission=(subtotal*commission_bps+5000)//10000
    rider=(fee*rider_bps+5000)//10000
    return subtotal-commission,rider,commission+fee-rider
class Sample(BaseModel):
    model_config=ConfigDict(extra='forbid')
    merchant_email:str=Field(min_length=3,max_length=150)
    rider_email:str=Field(min_length=3,max_length=150)
    subtotal_paise:int=Field(strict=True,ge=100,le=100000)
    delivery_fee_paise:int=Field(strict=True,ge=0,le=100000)
    commission_bps:int=Field(strict=True,ge=0,le=10000)
    rider_bps:int=Field(strict=True,ge=0,le=10000)
class ImportOrder(BaseModel):
    rider_bps:int=Field(strict=True,ge=0,le=10000)
class Fund(BaseModel):
    email:str=Field(min_length=3,max_length=150)
    fund_id:str=Field(min_length=8,max_length=83)
class Run(BaseModel):
    mode:Literal['simulation','razorpay_test']
    confirmed:bool
def user_by_email(c,email,expected=None):
    u=one(c,'SELECT id,role FROM users WHERE email=? AND active=1',(email.strip().lower(),))
    if not u or (expected and u['role']!=expected) or u['role'] not in ('vendor','delivery'):error(404,'Approved beneficiary account not found.')
    return u['id']
def create_batch(c,source,merchant,rider,subtotal,fee,cb,rb,actor,expected_due=None):
    old=one(c,'SELECT * FROM v23_test_batches WHERE source=?',(source,))
    if old:return old
    if subtotal<0 or fee<0 or not 0<=cb<=10000 or not 0<=rb<=10000:error(409,'Invalid settlement amounts.')
    md,rd,pg=split(subtotal,fee,cb,rb)
    if expected_due is not None and expected_due!=md:error(409,'Existing merchant ledger mismatch.')
    bid=uuid.uuid4().hex
    c.execute('INSERT INTO v23_test_batches VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(bid,source,merchant,rider,subtotal,fee,cb,rb,md,rd,pg,now()))
    for who,kind,amount in ((merchant,'merchant',md),(rider,'rider',rd)):
        c.execute('INSERT INTO v23_test_payouts(id,batch_id,beneficiary,kind,amount,state,updated) VALUES(?,?,?,?,?,?,?)',(str(uuid.uuid4()),bid,who,kind,amount,'READY' if amount else 'ZERO',now()))
    audit(c,actor,'v23_rehearsal_batch',bid)
    return one(c,'SELECT * FROM v23_test_batches WHERE id=?',(bid,))
@router.get('/status')
def status(u=Depends(role('admin','vendor','delivery'))):
    guard();return {'version':'23.0','test_only':True,'live_payouts':False,'razorpayx_test_configured':configured()}
@router.post('/admin/sample')
def sample(b:Sample,u=Depends(role('admin'))):
    guard();rate_limit('v23-sample',u['id'],10,60)
    with db(True) as c:
        return create_batch(c,'SAMPLE:'+uuid.uuid4().hex,user_by_email(c,b.merchant_email,'vendor'),user_by_email(c,b.rider_email,'delivery'),b.subtotal_paise,b.delivery_fee_paise,b.commission_bps,b.rider_bps,u['id'])
@router.post('/admin/order/{oid}')
def order(oid:str,b:ImportOrder,u=Depends(role('admin'))):
    guard()
    with db(True) as c:
        r=one(c,"SELECT ml.*,o.status,o.total,o.rider_id,s.vendor_id,po.payment_method,cc.amount collected,rr.status return_status FROM merchant_ledger ml JOIN orders o ON o.id=ml.order_id JOIN parent_orders po ON po.id=o.parent_id JOIN stores s ON s.id=o.store_id LEFT JOIN cod_collections cc ON cc.order_id=o.id LEFT JOIN return_requests rr ON rr.order_id=o.id WHERE o.id=?",(oid,))
        if not r or r['status']!='DELIVERED' or r['payment_method']!='COD' or not r['rider_id'] or not r['cash_verified_at'] or r['collected']!=r['total'] or r['payout_at'] or (r['return_status'] and r['return_status']!='REJECTED') or one(c,'SELECT order_id FROM v15_rider_earnings WHERE order_id=?',(oid,)):error(409,'Only delivered, reconciled, unpaid COD fixture orders without returns are eligible.')
        if r['merchandise']+r['delivery_fee']!=r['total']:error(409,'Order totals do not reconcile.')
        return create_batch(c,'ORDER:'+oid,r['vendor_id'],r['rider_id'],r['merchandise'],r['delivery_fee'],r['commission_bps'],b.rider_bps,u['id'],r['merchant_due'])
@router.get('/records')
def records(u=Depends(role('admin','vendor','delivery'))):
    guard()
    sql='SELECT p.id,p.batch_id,p.kind,p.amount,p.state,p.mode,p.provider_id,p.updated,b.source FROM v23_test_payouts p JOIN v23_test_batches b ON b.id=p.batch_id'
    with db() as c:return many(c,sql+('' if u['role']=='admin' else ' WHERE p.beneficiary=?')+' ORDER BY p.updated DESC LIMIT 200',() if u['role']=='admin' else (u['id'],))
@router.post('/admin/beneficiary')
def beneficiary(b:Fund,u=Depends(role('admin'))):
    guard();rate_limit('v23-beneficiary',u['id'],10,60)
    fid=ident(b.fund_id,'fa_')
    with db() as c:who=user_by_email(c,b.email)
    v=gateway('GET','fund_accounts/'+fid)
    if v.get('id')!=fid or v.get('active') is not True or v.get('account_type')!='bank_account':error(409,'Active test bank fund account required.')
    with db(True) as c:
        if one(c,'SELECT user_id FROM v23_test_beneficiaries WHERE fund_id=? AND user_id<>?',(fid,who)):error(409,'Fund account already assigned.')
        c.execute('INSERT INTO v23_test_beneficiaries VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET fund_id=excluded.fund_id,updated=excluded.updated',(who,fid,now()))
        audit(c,u['id'],'v23_test_beneficiary_linked',who)
    return {'linked':True,'test_only':True,'real_bank_verified':False}
def reconcile_result(pid,v):
    with db(True) as c:
        p=one(c,'SELECT * FROM v23_test_payouts WHERE id=?',(pid,))
        provider=ident(v.get('id'),'pout_')
        if not p or p['mode']!='razorpay_test' or v.get('reference_id')!=pid or v.get('fund_account_id')!=p['fund_id'] or type(v.get('amount')) is not int or v['amount']!=p['amount'] or v.get('currency')!='INR' or (p['provider_id'] and p['provider_id']!=provider):error(409,'Test payout mismatch. Manual reconciliation required.')
        state={'processed':'PROCESSED_TEST','queued':'QUEUED_TEST','pending':'PENDING_TEST','processing':'PROCESSING_TEST','failed':'FAILED_TEST','reversed':'REVERSED_TEST','cancelled':'CANCELLED_TEST','rejected':'REJECTED_TEST'}.get(v.get('status'),'REVIEW_TEST')
        if p['state']=='REVERSED_TEST' and state!='REVERSED_TEST':error(409,'Reversed payout cannot regress.')
        if p['state']=='PROCESSED_TEST' and state not in ('PROCESSED_TEST','REVERSED_TEST'):error(409,'Processed payout cannot regress.')
        c.execute('UPDATE v23_test_payouts SET provider_id=?,state=?,updated=? WHERE id=?',(provider,state,now(),pid))
        return {'id':pid,'state':state,'provider_id':provider,'test_only':True}
@router.post('/admin/payout/{pid}/run')
def run(pid:str,b:Run,u=Depends(role('admin'))):
    guard()
    if not b.confirmed:error(422,'Confirm a test-only operation.')
    rate_limit('v23-run',u['id'],20,60)
    if b.mode=='razorpay_test':_,_,account=config()
    with db(True) as c:
        p=one(c,'SELECT * FROM v23_test_payouts WHERE id=?',(pid,))
        if not p:error(404,'Rehearsal record not found.')
        if p['state']!='READY':error(409,'Payout already attempted; reconcile existing record.')
        if b.mode=='simulation':
            c.execute("UPDATE v23_test_payouts SET mode='simulation',state='SIMULATED_TEST',updated=? WHERE id=?",(now(),pid));return {'id':pid,'state':'SIMULATED_TEST','test_only':True}
        if not 100<=p['amount']<=100000:error(422,'Test provider payout capped at ₹1–₹1000.')
        fund=one(c,'SELECT fund_id FROM v23_test_beneficiaries WHERE user_id=?',(p['beneficiary'],))
        if not fund:error(409,'Register an active test fund account first.')
        c.execute("UPDATE v23_test_payouts SET mode='razorpay_test',state='SUBMITTING_TEST',fund_id=?,source_hash=?,updated=? WHERE id=?",(fund['fund_id'],source_hash(account),now(),pid))
        audit(c,u['id'],'v23_provider_test_submit',pid)
    v=gateway('POST','payouts',{'account_number':account,'fund_account_id':fund['fund_id'],'amount':p['amount'],'currency':'INR','mode':'IMPS','purpose':'payout','queue_if_low_balance':False,'reference_id':pid,'narration':'DealBasket Test'},pid)
    return reconcile_result(pid,v)
@router.post('/admin/payout/{pid}/refresh')
def refresh(pid:str,u=Depends(role('admin'))):
    guard();rate_limit('v23-refresh',u['id'],25,60)
    with db() as c:p=one(c,'SELECT * FROM v23_test_payouts WHERE id=?',(pid,))
    if not p or not p['provider_id']:error(409,'No provider reference; reconcile ambiguous attempt in test dashboard.')
    return reconcile_result(pid,gateway('GET','payouts/'+ident(p['provider_id'],'pout_')))
@router.post('/webhook')
async def webhook(req:Request):
    guard();config()
    secret=os.getenv('DEALBASKET_X_TEST_WEBHOOK_SECRET','')
    if len(secret)<16:error(503,'Test webhook secret required.')
    raw=bytearray()
    async for chunk in req.stream():
        raw.extend(chunk)
        if len(raw)>256000:error(413,'Payload too large.')
    sig=req.headers.get('X-Razorpay-Signature','')
    if not hmac.compare_digest(hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest(),sig):error(401,'Invalid test signature.')
    eid=req.headers.get('X-Razorpay-Event-Id','')
    if not eid or len(eid)>200:error(422,'Event ID required.')
    try:
        event=json.loads(raw);v=event['payload']['payout']['entity'];pid=v['reference_id'];provider=ident(v['id'],'pout_')
    except (KeyError,TypeError,ValueError):error(422,'Invalid payout event.')
    if not str(event.get('event','')).startswith('payout.'):return {'ignored':True}
    with db() as c:
        if one(c,'SELECT id FROM v23_test_events WHERE id=?',(eid,)):return {'duplicate':True}
        p=one(c,'SELECT * FROM v23_test_payouts WHERE id=?',(pid,))
    if not p or p['mode']!='razorpay_test' or (p['provider_id'] and p['provider_id']!=provider):error(404,'Test payout not recognized.')
    result=await run_in_threadpool(lambda:reconcile_result(pid,gateway('GET','payouts/'+provider)))
    with db(True) as c:c.execute('INSERT INTO v23_test_events VALUES(?,?) ON CONFLICT(id) DO NOTHING',(eid,now()))
    return result
def install(app):
    previous=app.router.lifespan_context
    @asynccontextmanager
    async def lifespan(a):
        async with previous(a):
            with db(True) as c:c.executescript(SCHEMA)
            yield
    app.router.lifespan_context=lifespan
    app.include_router(router)
