"""Offline, one-way V12 SQLite -> PostgreSQL migration. Original unchanged."""
import argparse,hashlib,json,sqlite3,datetime,re
from pathlib import Path
from .db import db,init,one,many,now,POSTGRES,SCHEMA
def migrate(source,backup):
    if not POSTGRES:raise RuntimeError("Configure PostgreSQL first.")
    if not source.is_file():raise RuntimeError("Source SQLite DB does not exist.")
    if backup.exists():raise RuntimeError("Choose a new backup path.")
    backup.parent.mkdir(parents=True,exist_ok=True)
    src=sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)
    try:
        with sqlite3.connect(backup) as b:src.backup(b)
    finally:src.close()
    digest=hashlib.sha256(backup.read_bytes()).hexdigest()
    src=sqlite3.connect(backup.resolve().as_uri()+"?mode=ro",uri=True)
    src.row_factory=sqlite3.Row
    try:
        if src.execute("PRAGMA integrity_check").fetchone()[0]!="ok" or src.execute("PRAGMA foreign_key_check").fetchone():raise RuntimeError("Source database integrity failure.")
        tables=re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)\(",SCHEMA)
        present={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "launch_zone" not in present or "partner_stores" not in present:raise RuntimeError("Expected real V12 launch database.")
        if src.execute("SELECT s.id FROM stores s LEFT JOIN partner_stores p ON p.store_id=s.id WHERE p.store_id IS NULL LIMIT 1").fetchone():raise RuntimeError("Unregistered stores found; refusing demo data.")
        unknown=present-set(tables)-{"sqlite_sequence"}
        if unknown:raise RuntimeError("Unknown source tables: "+str(sorted(unknown)))
        init()
        with db(True) as c:
            if one(c,"SELECT id FROM migration_receipts LIMIT 1"):raise RuntimeError("Migration already completed. Do not replay.")
            for table in tables:
                if table!="launch_zone" and one(c,f"SELECT count(*) n FROM {table}")["n"]:raise RuntimeError("Target is not empty: "+table)
            c.execute("DELETE FROM launch_zone")
            counts={}
            for table in tables:
                if table not in present:continue
                rows=src.execute(f"SELECT * FROM {table}")
                columns=[d[0] for d in rows.description]
                if not all(re.fullmatch("[a-zA-Z_][a-zA-Z_0-9]*",i) for i in columns):raise RuntimeError("Invalid source schema.")
                # No string interpolation of values. Column and table identifiers validated above.
                stmt=f"INSERT INTO {table}({','.join(columns)}) VALUES({','.join('?' for _ in columns)})"
                count=0
                while batch:=rows.fetchmany(500):
                    c.executemany(stmt,[tuple(r) for r in batch]); count+=len(batch)
                if one(c,f"SELECT count(*) n FROM {table}")["n"]!=count:raise RuntimeError("Count mismatch: "+table)
                counts[table]=count
            for table in ("categories","audit","order_history"):
                c.raw.execute("SELECT setval(pg_get_serial_sequence(%s,'id'),GREATEST(COALESCE((SELECT max(id) FROM "+table+"),0),1),COALESCE((SELECT max(id) FROM "+table+"),0)>0)",(table,))
            # Keep historical records, but require operator review of new server before accepting orders.
            c.execute("UPDATE launch_zone SET enabled=0")
            c.execute("UPDATE launch_stores SET stock_updated=0,revision=revision+1")
            c.execute("UPDATE launch_rider_gps SET updated=0")
            c.execute("DELETE FROM launch_quotes")
            c.execute("DELETE FROM refresh_tokens")
            c.execute("DELETE FROM login_codes")
            c.execute("INSERT INTO migration_receipts VALUES(?,?,?,?)",("v12",digest,now(),json.dumps(counts)))
        return counts
    finally:src.close()
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--source",required=True,type=Path);p.add_argument("--backup",required=True,type=Path);a=p.parse_args()
    print(json.dumps(migrate(a.source,a.backup),indent=2))
