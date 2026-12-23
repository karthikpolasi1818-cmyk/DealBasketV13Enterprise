"""Real-mode email OTP contracts; SMTP mocked, no external mail or account."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
T=tempfile.TemporaryDirectory()
os.environ.update(DEALBASKET_DB=str(Path(T.name)/"v25.db"),DEALBASKET_STORE_MODE="real",DEALBASKET_LAUNCH="1",DEALBASKET_SECRET="test-only")
from app.main import app
from app.db import db
from app import platform
from fastapi.testclient import TestClient

class EmailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx=TestClient(app);cls.client=cls.ctx.__enter__()
        with db(True) as c:
            for ident,role in (("c1","customer"),("c2","customer"),("a1","admin")):
                c.execute("INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)",(ident,ident+"@test.invalid",ident,role,"unused"))
    @classmethod
    def tearDownClass(cls):cls.ctx.__exit__(None,None,None)
    def request(self,email):
        return self.client.post("/api/platform/otp/request",json={"email":email})
    def verify(self,challenge,code):
        return self.client.post("/api/platform/otp/verify",json={"challenge":challenge,"code":code})
    def test_real_email_one_time_and_role(self):
        with patch.dict(os.environ,{"DEALBASKET_SMTP_HOST":"smtp.test.invalid","DEALBASKET_SMTP_FROM":"sender@test.invalid"}),patch.object(platform,"smtp_send") as send:
            response=self.request("c1@test.invalid")
            self.assertEqual(response.status_code,200,response.text)
            data=response.json()
            self.assertNotIn("demo_code",data)
            send.assert_called_once()
            email,code=send.call_args.args
            self.assertEqual(email,"c1@test.invalid")
            wrong="000000" if code!="000000" else "111111"
            self.assertEqual(self.verify(data["challenge"],wrong).status_code,401)
            result=self.verify(data["challenge"],code)
            self.assertEqual(result.status_code,200)
            self.assertEqual(result.json()["user"]["role"],"customer")
            self.assertEqual(self.verify(data["challenge"],code).status_code,401)
            for address in ("a1@test.invalid","unknown@test.invalid"):
                other=self.request(address)
                self.assertEqual(other.status_code,200)
                self.assertEqual(other.json()["message"],data["message"])
                self.assertEqual(self.verify(other.json()["challenge"],code).status_code,401)
            send.assert_called_once()
    def test_smtp_failure_disables_challenge(self):
        with patch.dict(os.environ,{"DEALBASKET_SMTP_HOST":"smtp.test.invalid","DEALBASKET_SMTP_FROM":"sender@test.invalid"}),patch.object(platform,"smtp_send",side_effect=OSError("offline")):
            self.assertEqual(self.request("c2@test.invalid").status_code,503)
            with db() as c:
                self.assertEqual(c.execute("SELECT consumed FROM login_codes WHERE user_id='c2'").fetchone()[0],1)
    def test_missing_provider(self):
        with patch.dict(os.environ,{"DEALBASKET_SMTP_HOST":"","DEALBASKET_SMTP_FROM":""}):
            self.assertEqual(self.request("other@test.invalid").status_code,503)
