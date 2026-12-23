"""Separated partner web interfaces, using existing role-scoped APIs."""
import os
from pathlib import Path
from typing import Literal
from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import FileResponse
from pydantic import Field, ConfigDict
from .platform import Apply, apply
from .main import role
from .db import db, one
import json

router=APIRouter()
PUBLIC=Path(__file__).resolve().parents[2]/'web'/'public'

class PortalApplication(Apply):
    model_config=ConfigDict(extra='forbid')
    business_name:str=Field(default='',max_length=150)
    vehicle_registration:str=Field(default='',max_length=25,pattern=r'^[A-Za-z0-9 -]*$')
    beneficiary_name:str=Field(min_length=2,max_length=100)
    bank_last4:str=Field(pattern=r'^[0-9]{4}$')
    payout_consent:bool
    identity_consent:bool

@router.post('/api/partner-portals/apply/{portal}',status_code=201)
def submit(portal:Literal['merchant','rider'],body:PortalApplication,request:Request):
    if body.kind!=('vendor' if portal=='merchant' else 'delivery'):
        raise HTTPException(422,'Application role does not match this portal.')
    if not body.phone.strip() or not body.beneficiary_name.strip() or not body.payout_consent or not body.identity_consent:
        raise HTTPException(422,'Contact, beneficiary and verification consent are required.')
    if portal=='merchant' and not body.business_name.strip():
        raise HTTPException(422,'Enter the legal business name.')
    if portal=='rider' and (not body.vehicle.strip() or len(body.vehicle_registration.strip())<4):
        raise HTTPException(422,'Vehicle type and registration are required.')
    return apply(body,request)

@router.get('/api/partner-portals/profile')
def profile(u=Depends(role('vendor','delivery'))):
    with db() as c:
        row=one(c,'SELECT status,payload FROM partner_applications WHERE user_id=? ORDER BY created DESC LIMIT 1',(u['id'],))
    data=json.loads(row['payload']) if row else {}
    return {'name':u['name'],'role':u['role'],'application_status':row['status'] if row else 'EXISTING_ACCOUNT',
            'business_name':data.get('business_name'),'vehicle_registration':data.get('vehicle_registration'),
            'beneficiary_name':data.get('beneficiary_name'),'bank_last4':data.get('bank_last4'),
            'payout_verification':'NOT_PROVIDER_VERIFIED'}

@router.get('/api/partner-portals/status')
def status():
    return {'version':'22.1','portals':['/','/merchant','/store','/rider','/admin'],'live_payouts':False,'bank_data':'masked_only','public_launch_approved':False}

def page():
    if os.getenv('DEALBASKET_ENV')=='production':
        raise HTTPException(404)
    return FileResponse(PUBLIC/'partner-portal.html',headers={'Cache-Control':'no-store'})

for path in ('/merchant','/store','/rider','/admin'):
    router.add_api_route(path,page,methods=['GET'],include_in_schema=False)

def install(app):
    app.include_router(router)
