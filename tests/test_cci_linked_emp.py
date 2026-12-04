"""CCI account identity, independent of cockpit ID input and current leg."""
import hashlib
from pathlib import Path
import sys
import time
import types
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from flask import Flask
from flask_login import LoginManager
from models import db,User,Leg,ReleaseCache
from aircraft_exchange import register,linked_emp_id

class LinkedEmpTests(unittest.TestCase):
    def response(self,emp='263540'):
        return types.SimpleNamespace(content=('<OFP><fetch><userid>'+emp+'</userid></fetch></OFP>').encode(),raise_for_status=lambda:None)
    def setUp(self):
        self.app=Flask(__name__);self.app.config.update(SECRET_KEY='test-only',SQLALCHEMY_DATABASE_URI='sqlite://',TESTING=True)
        db.init_app(self.app);self.context=self.app.app_context();self.context.push();self.addCleanup(self.context.pop)
        db.create_all();self.addCleanup(db.session.remove)
        auth=LoginManager(self.app)
        @auth.user_loader
        def load(uid):return db.session.get(User,int(uid))
        self.owner=User(username='pilot',password_hash='test-only',default_simbrief_user='linked_owner_alias')
        self.other=User(username='other',password_hash='test-only',default_simbrief_user='111111');db.session.add_all([self.owner,self.other]);db.session.commit()
        self.token='t'*43;self.digest=hashlib.sha256(self.token.encode()).hexdigest()
        self.leg=Leg(user_id=self.owner.id,data={'flight_number':'741','origin':'EGLL','destination':'KRDU','dep_date':'2026-10-25','aircraft_devices':{self.digest:{'accountDevice':True,'empId':None,'expires':time.time()+1000}}})
        db.session.add(self.leg);db.session.commit()
        register(self.app,db,Leg,ReleaseCache,lambda i:None,lambda a:a,lambda r:None)
        self.client=self.app.test_client()
    def test_saved_cci_account_alias_resolves_to_canonical_emp(self):
        with patch('requests.get',return_value=self.response()) as fetch:
            self.assertEqual(linked_emp_id(self.owner),'263540')
        self.assertEqual(fetch.call_args.kwargs['params'],{'username':'linked_owner_alias'})
    def test_numeric_profile_mismatch_is_rejected(self):
        self.owner.default_simbrief_user='111111'
        with patch('requests.get',return_value=self.response()):
            with self.assertRaisesRegex(ValueError,'COULD NOT BE VERIFIED'):linked_emp_id(self.owner)
    def test_new_device_grant_is_bound_at_cci_link_not_preflight(self):
        with self.client.session_transaction() as session:session['_user_id']=str(self.owner.id);session['_fresh']=True
        with patch('requests.get',return_value=self.response()) as fetch:
            result=self.client.post('/aircraft/login',data={'device_setup':'1','challenge':'c'*43,'state':'s'*43,'return_origin':'http://localhost:8766','simbriefUser':'999999'})
        self.assertEqual(result.status_code,303)
        grants=db.session.get(Leg,self.leg.id).data['aircraft_login_codes']
        self.assertEqual(next(iter(grants.values()))['empId'],'263540')
        self.assertEqual(fetch.call_args.kwargs['params'],{'username':'linked_owner_alias'})
    def test_legacy_grant_get_status_uses_its_cci_owner_only(self):
        with patch('requests.get',return_value=self.response()) as fetch:
            result=self.client.get('/api/aircraft/'+str(self.leg.id)+'/device',headers={'Authorization':'Bearer '+self.token})
        self.assertEqual(result.status_code,200);self.assertEqual(result.json['empId'],'263540')
        self.assertEqual(fetch.call_args.kwargs['params'],{'username':'linked_owner_alias'})
        self.assertNotIn('token',result.json)
        self.assertEqual(db.session.get(Leg,self.leg.id).data['aircraft_devices'][self.digest]['empId'],'263540')
    def test_bound_grant_does_not_refetch_or_accept_another_form_id(self):
        devices=dict(self.leg.data['aircraft_devices']);devices[self.digest]={**devices[self.digest],'empId':'263540'}
        self.leg.data={**self.leg.data,'aircraft_devices':devices};db.session.commit()
        with patch('requests.get',side_effect=AssertionError('no fetch')):
            status=self.client.get('/api/aircraft/'+str(self.leg.id)+'/device',headers={'Authorization':'Bearer '+self.token})
            denied=self.client.post('/api/aircraft/'+str(self.leg.id)+'/device',headers={'Authorization':'Bearer '+self.token},json={'simbriefUser':'999999'})
        self.assertEqual(status.json['empId'],'263540');self.assertEqual(denied.status_code,409)
    def test_unknown_device_cannot_read_an_account_identity(self):
        with patch('requests.get',side_effect=AssertionError('no fetch')):
            result=self.client.get('/api/aircraft/'+str(self.leg.id)+'/device',headers={'Authorization':'Bearer '+'z'*43})
        self.assertEqual(result.status_code,401);self.assertNotIn('empId',result.json)

if __name__=='__main__':unittest.main()
