"""V18 local pilot: Firebase phone ID token exchange, never privileges or email linking."""
import os, re, secrets, time
from fastapi import Request
from pydantic import BaseModel, Field
from .db import db, one, uid, password_hash
from .hardening import rate_limit

class PhoneToken(BaseModel):
    id_token: str = Field(min_length=100, max_length=12000)

def project_id():
    if os.getenv('DEALBASKET_ENV') == 'production':
        return ''
    return os.getenv('DEALBASKET_PHONE_PROJECT', '') if re.fullmatch(r'\+91[6-9][0-9]{9}', os.getenv('DEALBASKET_PHONE_TEST_NUMBER','')) else ''

def verify_provider_token(token, project):
    from google.oauth2.id_token import verify_firebase_token
    from google.auth.transport.requests import Request as GoogleRequest
    return verify_firebase_token(token, GoogleRequest(), audience=project)

def validate_claims(claims, project, now):
    subject = claims.get('sub')
    phone = claims.get('phone_number')
    auth = claims.get('auth_time')
    provider = claims.get('firebase') or {}
    if (claims.get('iss') != f'https://securetoken.google.com/{project}' or
        claims.get('aud') != project or not isinstance(subject, str) or not 1 <= len(subject) <= 128 or
        not isinstance(phone, str) or not re.fullmatch(r'\+[1-9][0-9]{7,14}', phone) or
        not isinstance(provider, dict) or provider.get('sign_in_provider') != 'phone' or
        type(auth) is not int or not now-600 <= auth <= now+30):
        raise ValueError('Invalid or stale phone identity')
    return subject, phone

def install(app):
    from .main import error, session
    @app.get('/api/v18/phone/status')
    def status():
        return {'enabled': bool(project_id()), 'test_only': True}

    @app.post('/api/auth/firebase-phone')
    def exchange(body: PhoneToken, request: Request):
        project = project_id()
        if not project: error(503, 'Phone sign-in is disabled.')
        rate_limit('firebase-phone-ip', request.client.host if request.client else 'local', 20, 60)
        try:
            claims = verify_provider_token(body.id_token, project)
            subject, phone = validate_claims(claims, project, int(time.time()))
        except Exception:
            error(401, 'Phone authentication could not be verified. Sign in again.')
        if phone != os.environ.get('DEALBASKET_PHONE_TEST_NUMBER'): error(403, 'Only the configured pilot test number is allowed.')
        rate_limit('firebase-phone-sub', (project, subject), 10, 60)
        with db(True) as c:
            c.execute('CREATE TABLE IF NOT EXISTS v18_phone_identities (project TEXT NOT NULL, subject TEXT NOT NULL, phone TEXT NOT NULL, user_id TEXT NOT NULL UNIQUE REFERENCES users(id), PRIMARY KEY(project,subject), UNIQUE(project,phone))')
            identity = one(c, 'SELECT * FROM v18_phone_identities WHERE project=? AND subject=?', (project,subject))
            if identity:
                if identity['phone'] != phone: error(409, 'Phone identity changed. Contact support.')
                u = one(c, 'SELECT * FROM users WHERE id=? AND active=1 AND role=?', (identity['user_id'],'customer'))
                if not u: error(403, 'Customer account is unavailable.')
            else:
                if one(c, 'SELECT user_id FROM v18_phone_identities WHERE project=? AND phone=?',(project,phone)):
                    error(409, 'Phone already registered to another identity.')
                user_id = uid('c')
                # Unusable, random internal email/password. Never link a verified phone to an email account.
                email = f'{secrets.token_hex(24)}@phone.invalid'
                u = {'id':user_id,'email':email,'name':'DealBasket customer','role':'customer'}
                c.execute('INSERT INTO users(id,email,name,role,password) VALUES(?,?,?,?,?)', (user_id,email,u['name'],'customer',password_hash(secrets.token_urlsafe(48))))
                c.execute('INSERT INTO v18_phone_identities(project,subject,phone,user_id) VALUES(?,?,?,?)',(project,subject,phone,user_id))
            result = session(c,u)
            result['user']['phone'] = phone
            return result
