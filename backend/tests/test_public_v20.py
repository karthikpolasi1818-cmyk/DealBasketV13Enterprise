import os,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
T=tempfile.TemporaryDirectory()
for key in list(os.environ):
    if key.startswith("DEALBASKET_"): os.environ.pop(key)
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"v20.db"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1")
from app.main import app
from app.hardening import public_candidate_guard
from app.v17 import ordering_paused
from fastapi.testclient import TestClient
class PublicCandidateTests(unittest.TestCase):
    def test_guard(self):
        flags={"DEALBASKET_ENV":"production","DEALBASKET_V20_PUBLIC_CANDIDATE":"1","DEALBASKET_RELEASE_APPROVED":"1","DEALBASKET_V17_PAUSE_ORDERS":"1","DEALBASKET_LIVE_ONLY":"1"}
        with patch.dict(os.environ,flags):
            public_candidate_guard()
            self.assertTrue(ordering_paused())
            for key in tuple(flags)[1:]:
                with patch.dict(os.environ,{key:"0"}):
                    with self.assertRaises(RuntimeError):public_candidate_guard()
                    self.assertTrue(ordering_paused())
    def test_candidate_status_and_order_pause(self):
        with TestClient(app) as c,patch.dict(os.environ,{"DEALBASKET_V17_PAUSE_ORDERS":"1"}):
            d=c.get("/api/v20/release").json()
            self.assertEqual(d["version"],"20.0.0")
            self.assertTrue(d["ordering_paused"])
            self.assertEqual(c.post("/api/checkout",json={}).status_code,423)
            self.assertEqual(c.post("/api/launch/quote",json={}).status_code,423)
    def test_public_phone_disabled(self):
        from app.phone_auth import project_id
        with patch.dict(os.environ,{"DEALBASKET_ENV":"production","DEALBASKET_PHONE_PROJECT":"test-project","DEALBASKET_PHONE_TEST_NUMBER":"+919999999999"}):
            self.assertFalse(project_id())
if __name__=="__main__":unittest.main()
