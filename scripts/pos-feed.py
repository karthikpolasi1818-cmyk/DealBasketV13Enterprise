"""Reference POS push client: export AFTER state, reconcile actual reservations.
Reads only seller-provided CSV. Never generates or automatically replays stock.
Usage: python scripts/pos-feed.py STORE_ID state
       python scripts/pos-feed.py STORE_ID push --revision N --observed-at UNIX_SECONDS --csv PATH --confirmed-unreserved
"""
import argparse, getpass, json, os
from pathlib import Path
from urllib.parse import quote, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
p=argparse.ArgumentParser(description=__doc__)
p.add_argument("store");p.add_argument("command",choices=["state","push"])
p.add_argument("--base",default="http://127.0.0.1:8011")
p.add_argument("--revision",type=int);p.add_argument("--observed-at",type=int)
p.add_argument("--csv",type=Path);p.add_argument("--confirmed-unreserved",action="store_true")
a=p.parse_args()
u=urlsplit(a.base)
if not (u.scheme=="https" or (u.scheme=="http" and u.hostname in ("localhost","127.0.0.1","::1"))) or u.username or u.password or u.query or u.fragment:p.error("Use HTTPS or local loopback.")
key=os.getenv("DEALBASKET_POS_KEY") or getpass.getpass("Store POS key: ")
body=None
if a.command=="push":
    if not a.confirmed_unreserved or a.revision is None or a.observed_at is None or not a.csv:p.error("Push requires actual observation time, revision, full CSV and verified unreserved stock.")
    if a.csv.stat().st_size>4_000_000:p.error("CSV too large.")
    body=json.dumps({"expected_revision":a.revision,"observed_at":a.observed_at,"csv":a.csv.read_text(encoding="utf-8-sig"),"confirmed_unreserved":True}).encode()
route="state" if a.command=="state" else "snapshot"
req=Request(a.base.rstrip("/")+"/api/integrations/pos/"+quote(a.store,safe="")+"/"+route,data=body,headers={"Content-Type":"application/json","X-DealBasket-POS-Key":key})
try:
    with build_opener(NoRedirect()).open(req,timeout=20) as r:print(json.dumps(json.load(r),indent=2))
except HTTPError as e:raise SystemExit("HTTP "+str(e.code)+": "+e.read(2000).decode(errors="replace"))
