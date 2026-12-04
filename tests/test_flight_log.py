"""FlightLog actual/schedule separation and authenticated handoff contracts."""
from tests.test_hi117 import server
from flight_log import flight, monthly
from types import SimpleNamespace
from urllib.parse import unquote
import json
import unittest

class FlightLog(unittest.TestCase):
    def item(self, actual=None):
        row=SimpleNamespace(id=1,flight_number='87',dep_date='11/23/26',data=dict(origin='BCN',destination='JFK',
            dep_date='11/23/26',arr_date='11/23/26',sched_out='1240',sched_in='1605',
            actual_times=actual or {},tail_number='N300NY',fleet_type='A333',
            flight_log=dict(role='PM',captain='Captain',first_officer='Officer')))
        return flight(row,server._history_oooi,lambda s:{'BCN':'Europe/Madrid','JFK':'America/New_York'}[s])
    def test_missing_actual_never_uses_schedule(self):
        f=self.item()
        self.assertIsNone(f['minutes']['actual']);self.assertIsNone(f['minutes']['air'])
        self.assertEqual(f['minutes']['scheduled'],565)
        self.assertEqual(monthly([f])[0]['actual_count'],0)
    def test_air_and_taxi_need_their_own_events(self):
        f=self.item(dict(out='2026-11-23T11:40:00Z', **{'in':'2026-11-23T21:05:00Z'}))
        self.assertEqual(f['minutes']['actual'],565)
        self.assertIsNone(f['minutes']['air']);self.assertIsNone(f['minutes']['taxi_out'])
    def test_overnight_and_greater_of_per_leg(self):
        f=self.item(dict(out='2026-11-23T23:40:00Z',off='2026-11-23T23:50:00Z',on='2026-11-24T01:00:00Z',**{'in':'2026-11-24T01:05:00Z'}))
        self.assertEqual(f['minutes']['actual'],85);self.assertEqual(f['minutes']['air'],70)
        self.assertEqual(f['minutes']['taxi_out'],10);self.assertEqual(f['minutes']['taxi_in'],5)
        self.assertIn('00:40', f['local']['out'])
        g=self.item(dict(out='2026-11-23T10:00:00Z',off='2026-11-23T10:10:00Z',on='2026-11-23T20:00:00Z',**{'in':'2026-11-23T20:10:00Z'}))
        self.assertEqual(monthly([f,g])[0]['greater_of'],565+610)
    def test_invalid_order_blocked(self):
        f=self.item(dict(out='2026-11-23T11:40:00Z',off='2026-11-23T11:30:00Z',on='2026-11-23T20:00:00Z',**{'in':'2026-11-23T21:05:00Z'}))
        self.assertIn('Actual OOOI times are out of order',f['warnings']);self.assertIsNone(f['minutes']['taxi_out'])
    def test_owned_routes_and_no_logten(self):
        client=server.app.test_client();client.get('/login')
        with client.session_transaction() as session:client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        client.post('/register',data=dict(username='flight_log_owner',password='password123'))
        with server.app.app_context():
            user=server.User.query.filter_by(username='flight_log_owner').one()
            data=dict(origin='BCN',destination='JFK',actual_times=dict(out='2026-01-01T23:00:00Z',off='2026-01-01T23:10:00Z',on='2026-01-02T01:00:00Z',**{'in':'2026-01-02T01:10:00Z'}))
            row=server.Leg(user_id=user.id,flight_number='87',data=data);server.db.session.add(row);server.db.session.commit();lid=row.id
        self.assertEqual(client.get('/flight-time/logbook').status_code,404)
        path=f'/flight-time/logbook/flights/{lid}'
        self.assertEqual(client.patch(path,json=dict(role='PF',registration='N300NY',aircraft_type='A333',captain='C',first_officer='F')).status_code,200)
        self.assertEqual(client.post(path+'/logten',json={}).status_code,404)
        page=client.get(f'/fos/{lid}?view=motlog').text
        self.assertIn('id="hi117-log"',page)
        self.assertNotIn('<iframe title="HI117 flights"',page)
        self.assertNotIn('LogTen',page)
        client.post('/logout');client.get('/login')
        with client.session_transaction() as session:client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        client.post('/register',data=dict(username='flight_log_other',password='password123'))
        self.assertEqual(client.get('/flight-time/logbook/flights').json['flights'],[])
        self.assertEqual(client.patch(path,json={'role':'PM'}).status_code,404)
        self.assertEqual(client.post(path+'/logten',json={}).status_code,404)

if __name__=='__main__':unittest.main()
