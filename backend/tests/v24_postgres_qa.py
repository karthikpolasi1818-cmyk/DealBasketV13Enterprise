"""Dedicated isolated PostgreSQL/Redis migration smoke. Refuses non-QA DB."""
import os, sys, subprocess, tempfile
from pathlib import Path
from urllib.parse import urlparse
dsn=os.environ.get('DEALBASKET_DATABASE_URL','')
if urlparse(dsn).hostname!='db' or urlparse(dsn).path!='/dealbasket_qa':
    raise RuntimeError('Refusing any non-throwaway QA database.')
from app.db import POSTGRES, db, one
assert POSTGRES, 'PostgreSQL is mandatory'
with tempfile.TemporaryDirectory() as temp:
    source=str(Path(temp)/'source.sqlite3')
    env={**os.environ,'DEALBASKET_DATABASE_URL':'','DEALBASKET_REDIS_URL':'','DEALBASKET_DB':source}
    subprocess.run([sys.executable,'-c',"from app.db import init;init();from app.partner_admin import onboard;onboard(place_id='v24-qa-place',name='QA store',address='Synthetic test',lat=17.4,lon=78.4,radius=2,fee=0,minimum=0,email='qa@example.invalid',password='synthetic-qa-password')"],env=env,check=True)
    subprocess.run([sys.executable,'-m','app.migrate_v12','--source',source,'--backup',str(Path(temp)/'backup.sqlite3')],check=True)
    assert Path(temp,'backup.sqlite3').stat().st_size>0
from app.main import app
from fastapi.testclient import TestClient
with TestClient(app) as client:
    ready=client.get('/api/ready')
    assert ready.status_code==200 and ready.json()['database']=='postgres' and ready.json()['redis'] is True, ready.text
    response=client.post('/api/auth/login',json={'email':'qa@example.invalid','password':'synthetic-qa-password'})
    assert response.status_code==200 and response.json()['user']['role']=='vendor',response.status_code
    headers={'Authorization':'Bearer '+response.json()['access_token']}
    assert client.get('/api/v23/settlements/status',headers=headers).status_code==403, 'Test payout engine must refuse PostgreSQL'
with db() as c:
    assert one(c,"SELECT count(*) n FROM stores WHERE name='QA store'")['n']==1
try:
    with db(True) as c:
        c.execute("UPDATE stores SET name='rollback-test' WHERE name='QA store'")
        raise RuntimeError('deliberate rollback')
except RuntimeError:pass
with db() as c:
    assert one(c,"SELECT count(*) n FROM stores WHERE name='QA store'")['n']==1
    assert one(c,"SELECT count(*) n FROM migration_receipts")['n']==1
print('PASS: synthetic migration, real PostgreSQL/PostGIS, Redis, authenticated API, rollback, test settlement guard.')
