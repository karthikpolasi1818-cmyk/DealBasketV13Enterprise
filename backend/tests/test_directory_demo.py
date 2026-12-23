import os,tempfile,unittest
from pathlib import Path
TEMP=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(TEMP.name)/"directory.sqlite3"),DEALBASKET_STORE_MODE="demo",DEALBASKET_CATALOG="full",DEALBASKET_SPECIALTY_DEMO="1",DEALBASKET_SECRET="test-only")
from fastapi.testclient import TestClient
from app.main import app
from app.db import db,one,init
from app.maps_provider import SHOP_GROUPS
class DirectoryDemo(unittest.TestCase):
    def test_demo_specialty_and_repeat_upgrade(self):
        with TestClient(app) as c:
            r=c.get("/api/stores?lat=17.4401&lon=78.3489&radius=5");self.assertEqual(r.status_code,200,r.text)
            shops=r.json();self.assertTrue(set(SHOP_GROUPS).issubset({s["shop_group"] for s in shops}))
            fashion=next(s for s in shops if s["shop_group"]=="fashion")
            products=c.get("/api/products",params={"lat":17.4401,"lon":78.3489,"radius":5,"store_id":fashion["id"]}).json()
            self.assertTrue(any(p["name"]=="Cotton T-shirt" for p in products))
            savings=c.get("/api/catalog/savings",params={"lat":17.4401,"lon":78.3489,"radius":5}).json()
            self.assertGreater(savings["store_count"],1)
            self.assertGreater(savings["compared_count"],0)
            self.assertGreater(savings["offer_count"],0)
            self.assertTrue(all(x["shop_group"]=="groceries" and x["is_lowest_price"] for x in savings["lowest"]))
            with db() as conn:n=one(conn,"SELECT count(*) n FROM stores")["n"];old=one(conn,"SELECT count(*) n FROM orders")["n"]
            init()
            with db() as conn:
                self.assertEqual(n,one(conn,"SELECT count(*) n FROM stores")["n"]);self.assertEqual(old,one(conn,"SELECT count(*) n FROM orders")["n"])
            print("Demo contains",n,"shops across all category groups.")
if __name__=="__main__":unittest.main()
