"""Pairing previews cannot rewrite flying already recorded in HI117."""
from tests.test_hi117 import server
from unittest.mock import patch
from uuid import uuid4
import copy
import unittest

class Airports:
    def off(self,station):return 0
    def cc(self,station):return 'US'
    def known(self,station):return True

class LoggedEdits(unittest.TestCase):
    def setUp(self):
        self.client=server.app.test_client();self.client.get('/login')
        with self.client.session_transaction() as session:self.client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        name='logged-'+uuid4().hex[:12];self.client.post('/register',data=dict(username=name,password='password123'))
        def leg(n,o,d,dep,arr):return dict(flight_number=n,origin=o,destination=d,dep_local=dep,arr_local=arr,block='1.00',equipment='320',da='1/1')
        self.seq=dict(seq='123',start_date='2026-01-01',positions=['CA'],duty_days=[dict(duty_day=1,report='0800',release='1430',legs=[leg('100','PHX','LAX','0900','1000'),leg('101','LAX','SFO','1100','1200'),leg('102','SFO','PHX','1300','1400')])])
        self.events=dict(out='2026-01-01T09:00:00Z',off='2026-01-01T09:10:00Z',on='2026-01-01T09:50:00Z',**{'in':'2026-01-01T10:00:00Z'})
        with server.app.app_context():
            self.uid=server.User.query.filter_by(username=name).one().id
            row=server.PbsImport(user_id=self.uid,sequences=[copy.deepcopy(self.seq)]);server.db.session.add(row)
            flown=server.Leg(user_id=self.uid,flight_number='100',dep_date='01/01/26',data=dict(seq='123',pbs_duty_day=1,flight_number='100',origin='PHX',destination='LAX',actual_times=self.events))
            server.db.session.add(flown);server.db.session.commit();self.lid=flown.id
        self.network=[dict(f='103',o='LAX',d='SAN',dep=11,arr=12,blk=1,fleet='320/D',ac='320')]
    def propose(self):
        with patch.object(server,'_recovery_route_data',return_value=(self.network,Airports())):
            return self.client.post('/pbs/sequences/123/legs/1/1/propose-edit',json=dict(new_destination='SAN',flight_number='103'))
    def test_future_edit_preserves_logged_times_and_readonly_markers(self):
        before=self.client.get(f'/fos/{self.lid}/completion').json['completion']
        result=self.propose();self.assertEqual(result.status_code,200,result.json)
        saved=self.client.post('/pbs/sequences/123/legs/resolve-edit',json=dict(action='confirm',preview_id=result.json['preview_id']))
        self.assertEqual(saved.status_code,200,saved.json)
        after=self.client.get(f'/fos/{self.lid}/completion').json
        self.assertEqual(after['completion'],before);self.assertEqual(after['scorecard']['completed_legs'],1)
        detail=self.client.get('/pbs/sequences/123').json
        self.assertTrue(detail['duty_days'][0]['legs'][0]['edit_locked'])
        self.assertTrue(detail['duty_days'][0]['legs'][0]['logged'])
        self.assertEqual(detail['duty_days'][0]['legs'][-1]['destination'],'SAN')
    def test_legacy_column_flight_number_still_locks_recording(self):
        with server.app.app_context():
            row=server.db.session.get(server.Leg,self.lid);data=dict(row.data);data.pop('flight_number');row.data=data;server.db.session.commit()
        detail=self.client.get('/pbs/sequences/123').json
        self.assertTrue(detail['duty_days'][0]['legs'][0]['edit_locked'])
        self.assertEqual(self.client.post('/pbs/sequences/123/legs/1/0/propose-edit',json=dict(new_destination='SAN')).status_code,409)

    def test_logged_start_date_cannot_be_shifted(self):
        result=self.client.post('/pbs/sequences/123/start-date',json=dict(start_date='2026-02-01'))
        self.assertEqual(result.status_code,409)

    def test_recorded_leg_cannot_be_replaced(self):
        result=self.client.post('/pbs/sequences/123/legs/1/0/propose-edit',json=dict(new_destination='SAN'))
        self.assertEqual(result.status_code,409)
    def test_new_recording_after_preview_blocks_apply(self):
        result=self.propose();self.assertEqual(result.status_code,200,result.json)
        with server.app.app_context():
            new=server.Leg(user_id=self.uid,flight_number='101',data=dict(seq='123',pbs_duty_day=1,flight_number='101',origin='LAX',destination='SFO',actual_times={'out':'2026-01-01T11:00:00Z'}))
            server.db.session.add(new);server.db.session.commit()
        result=self.client.post('/pbs/sequences/123/legs/resolve-edit',json=dict(action='confirm',preview_id=result.json['preview_id']))
        self.assertEqual(result.status_code,409,result.json)
    def test_newer_preview_rejects_older_apply(self):
        first=self.propose();second=self.propose()
        self.assertEqual(second.status_code,200)
        result=self.client.post('/pbs/sequences/123/legs/resolve-edit',json=dict(action='confirm',preview_id=first.json['preview_id']))
        self.assertEqual(result.status_code,409)

if __name__=='__main__':unittest.main()
