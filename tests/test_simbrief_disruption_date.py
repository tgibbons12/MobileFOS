"""Undated disruption flights adopt only the exact matching SimBrief departure date."""
import copy
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.update(DATABASE_URL='sqlite:///'+str(Path(tempfile.mkdtemp(prefix='fos-sb-date-'))/'test.db'),SECRET_KEY='isolated-simbrief-date',FOS_ENV='development')
import server


class SimBriefDisruptionDate(unittest.TestCase):
    def setUp(self):
        self.client=server.app.test_client();self.client.get('/login')
        with self.client.session_transaction() as session:
            self.client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        self.client.post('/register',data={'username':self._testMethodName,'password':'password123'})
        self.baseline=dict(seq='1000*',flight_number='1914',origin='PHL',destination='PLS',dep_date='',date='',sched_out='1000',fit_for_duty=True)
        self.fields=dict(flight_number='01914',origin='KPHL',destination='MBPV',dep_date='10/29/26')
        with server.app.app_context():
            user=server.User.query.filter_by(username=self._testMethodName).one()
            user.default_simbrief_user='test-simbrief'
            row=server.Leg(user_id=user.id,flight_number='1914',dep_date='',data=copy.deepcopy(self.baseline))
            server.db.session.add(row);server.db.session.commit();self.leg_id=row.id
        server._simbrief_date_failures.clear()
        self.url=f'/fos/{self.leg_id}/decs-packet?format=json'

    def test_matching_simbrief_date_repairs_existing_flight_and_decs(self):
        with patch.object(server,'_cached_ofp_fields',return_value=self.fields) as fetch:
            response=self.client.get(self.url)
            self.assertEqual(response.status_code,200,response.json)
            self.assertEqual(response.json['flight']['date'],'2026-10-29')
            self.assertEqual(response.json['flight']['orig'],'KPHL')
            self.assertEqual(response.json['flight']['dest'],'MBPV')
            self.assertNotIn('identityError',response.json)
            self.assertEqual(self.client.get(self.url).status_code,200)
            fetch.assert_called_once_with('test-simbrief')
        with server.app.app_context():
            row=server.db.session.get(server.Leg,self.leg_id)
            self.assertEqual(row.dep_date,'10/29/26')
            self.assertEqual(row.data,dict(self.baseline,dep_date='10/29/26',date='10/29/26',departure_date_source='simbrief'))

    def test_other_flight_or_route_cannot_supply_date(self):
        for override in [dict(flight_number='9999'),dict(origin='KMIA'),dict(destination='KMIA'),dict(dep_date='not-a-date')]:
            with self.subTest(override=override),patch.object(server,'_cached_ofp_fields',return_value={**self.fields,**override}):
                response=self.client.get(self.url)
                self.assertEqual(response.status_code,200)
                self.assertIsNone(response.json['flight']['date'])
                self.assertIn('SimBrief',response.json['identityError'])
        with server.app.app_context():
            self.assertEqual(server.db.session.get(server.Leg,self.leg_id).data,self.baseline)

    def test_existing_date_is_not_silently_overwritten(self):
        with server.app.app_context():
            row=server.db.session.get(server.Leg,self.leg_id)
            row.data={**row.data,'dep_date':'10/28/26'};row.dep_date='10/28/26';server.db.session.commit()
        with patch.object(server,'_cached_ofp_fields',side_effect=AssertionError('Already dated')):
            response=self.client.get(self.url)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['flight']['date'],'2026-10-28')

    def test_simbrief_failure_is_soft_and_throttled(self):
        with patch.object(server,'_cached_ofp_fields',side_effect=RuntimeError('offline')) as fetch:
            for _ in range(2):
                response=self.client.get(self.url)
                self.assertEqual(response.status_code,200)
                self.assertIsNone(response.json['flight']['date'])
            fetch.assert_called_once()

    def test_non_owner_does_not_fetch_or_update_flight(self):
        other=server.app.test_client();other.get('/login')
        with other.session_transaction() as session:other.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        other.post('/register',data={'username':'other-date-owner','password':'password123'})
        with patch.object(server,'_cached_ofp_fields',side_effect=AssertionError('Not owned')):
            self.assertEqual(other.get(self.url).status_code,404)


if __name__=='__main__':unittest.main()
