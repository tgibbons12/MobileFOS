"""Propose and confirm an edit on a dated, repaired trip without losing identity."""
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL']='sqlite:///'+str(Path(tempfile.mkdtemp(prefix='fos-edit-'))/'test.db')
os.environ['SECRET_KEY']='edit-tests-only'
os.environ['FOS_ENV']='development'
import server

class Airports:
    def off(self,station): return 0
    def cc(self,station): return 'US'
    def known(self,station): return True

class EditFlow(unittest.TestCase):
    def test_propose_confirm_repaired_and_dated(self):
        client=server.app.test_client(); client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        client.post('/register',data={'username':'edit-test','password':'password123'})
        flight=lambda fn,o,d,dep,arr: dict(flight_number=fn,origin=o,destination=d,dep_local=dep,arr_local=arr,dep_z=dep,arr_z=arr,block='1.00',equipment='320',da='1/1')
        sequence=dict(seq='123*',positions=['CA'],ops_per_period=1,start_date='2026-10-12',duty_days=[
            dict(duty_day=1,report='0900',release='1330',legs=[flight('100','PHX','LAX','1000','1100'),flight('101','LAX','SFO','1200','1300')])])
        with server.app.app_context():
            owner=server.User.query.filter_by(username='edit-test').one()
            owner.active_seq='123*'
            server.db.session.add(server.PbsImport(user_id=owner.id,sequences=[copy.deepcopy(sequence)]))
            server.db.session.commit()
        network=[dict(f='102',o='LAX',d='SAN',dep=12,arr=13,blk=1,fleet='320/D',ac='320')]
        with patch.object(server.pairing_engine,'get_route_data',return_value=(network,Airports())):
            result=client.post('/pbs/sequences/123*/legs/1/1/propose-edit',json={'new_destination':'SAN','flight_number':'102'})
        self.assertEqual(result.status_code,200,result.json)
        with server.app.app_context():
            self.assertEqual(server.PbsImport.query.one().sequences[0],sequence)
        confirmed=client.post('/pbs/sequences/123*/legs/resolve-edit',json={'action':'confirm'})
        self.assertEqual(confirmed.status_code,200)
        detail=client.get('/pbs/sequences/123*')
        self.assertEqual(detail.status_code,200)
        self.assertEqual(detail.json['start_date'],'2026-10-12')
        self.assertEqual(detail.json['duty_days'][0]['date'],'2026-10-12')
        self.assertEqual(detail.json['duty_days'][0]['legs'][-1]['destination'],'SAN')
        self.assertTrue(detail.json['active'])
        self.assertEqual(client.post('/pbs/sequences/123*/legs/resolve-edit',json={'action':'confirm'}).status_code,404)

if __name__=='__main__': unittest.main()
