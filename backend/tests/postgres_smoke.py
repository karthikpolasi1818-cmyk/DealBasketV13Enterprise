"""Run only on a disposable database created by this script; no retailer data touched."""
import os,subprocess,sys,tempfile,secrets,json
from pathlib import Path
import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
dsn=os.environ["DEALBASKET_DATABASE_URL"]
name="db13_test_"+secrets.token_hex(8)
base={**os.environ,"DEALBASKET_ENV":"pilot","DEALBASKET_REDIS_URL":"","DEALBASKET_STORE_MODE":"real","DEALBASKET_LAUNCH":"1","DEALBASKET_V17_PAUSE_ORDERS":"0","DEALBASKET_SECRET":"isolated-test-only"}
with psycopg.connect(dsn,autocommit=True) as ctl:
    ctl.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    try:
        test_env={**base,"DEALBASKET_DATABASE_URL":make_conninfo(dsn,dbname=name)}
        with tempfile.TemporaryDirectory() as temp:
            source=str(Path(temp)/"source.sqlite3")
            legacy={**base,"DEALBASKET_DATABASE_URL":"","DEALBASKET_DB":source}
            subprocess.run([sys.executable,"-c","from app.db import init; init(); from app.partner_admin import onboard; print(onboard(place_id='migration-fixture',name='Fixture',address='Test',lat=17.44,lon=78.35,radius=2,fee=0,minimum=0,email='migration-fixture@test.local',password='test-password-long'))"],env=legacy,check=True)
            subprocess.run([sys.executable,"-m","app.migrate_v12","--source",source,"--backup",str(Path(temp)/"backup.sqlite3")],env=test_env,check=True)
        subprocess.run([sys.executable,"-m","unittest","discover","-s","tests","-p","test_launch.py","-v"],env=test_env,check=True)
        print("PostgreSQL/PostGIS migration and isolated SQLite checkout smoke passed.")
    finally:
        ctl.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
