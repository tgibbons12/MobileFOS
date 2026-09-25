"""First FFD starts a shared duty clock; subsequent signing cannot reset it."""
import copy
from datetime import datetime, timezone
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-mot-')) / 'test.db')
os.environ['SECRET_KEY'] = 'mot-ffd-test-only'
os.environ['FOS_ENV'] = 'development'
import server


def flight(number, origin, destination, dep, arr):
    return dict(flight_number=number, origin=origin, destination=destination,
                dep_local=dep, arr_local=arr, block='2.00', ground='1.00', equipment='321E')


SEQ = dict(seq='MOT1', positions=['CA'], duty_days=[
    dict(duty_day=1, report='0800', report_hbt='0800', duty='6.00', legs=[
        flight('101', 'SFO', 'LAX', '0900', '1100'), flight('102', 'LAX', 'SFO', '1200', '1400')]),
    dict(duty_day=2, report='0800', report_hbt='0800', duty='6.00', legs=[
        flight('101', 'SFO', 'LAX', '0900', '1100'), flight('102', 'LAX', 'SFO', '1200', '1400')]),
])


class FirstFFD(unittest.TestCase):
    def setUp(self):
        self.name = self._testMethodName
        self.client = server.app.test_client()
        self.client.get('/login')
        with self.client.session_transaction() as session:
            self.client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        self.client.post('/register', data={'username':self.name, 'password':'password123'})
        with server.app.app_context():
            self.user = server.User.query.filter_by(username=self.name).one().id
            server.db.session.add(server.PbsImport(user_id=self.user, sequences=[copy.deepcopy(SEQ)]))
            self.ids = {}
            for day in SEQ['duty_days']:
                for i, leg in enumerate(day['legs']):
                    data = dict(leg, seq='MOT1', pbs_duty_day=day['duty_day'], pbs_leg_index=i,
                                sched_out='09:00', dep_date='', fit_for_duty=False)
                    row = server.Leg(user_id=self.user, flight_number=leg['flight_number'], dep_date='', data=data)
                    server.db.session.add(row)
                    server.db.session.flush()
                    self.ids[day['duty_day'],i] = row.id
            server.db.session.commit()

    def sign(self, day, index, at, kind='ffd'):
        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                value = datetime.fromisoformat(at)
                return value.astimezone(tz) if tz else value.replace(tzinfo=None)
        with patch.object(server, 'datetime', Clock):
            response = self.client.post('/fos/%s/sign' % self.ids[day,index], json={
                'kind':kind, 'signature':'data:image/png;base64,dGVzdA=='})
        self.assertEqual(response.status_code, 200, response.json)
        return response.json

    def log(self):
        response = self.client.get('/pbs/sequences/MOT1/mot-log')
        self.assertEqual(response.status_code, 200)
        return response.json['legs']

    def test_day_shared_re_sign_and_later_leg_do_not_reset(self):
        signed = self.sign(1,0,'2026-09-23T17:00:00+00:00')  # 1000 SFO
        first = self.log()
        self.assertEqual(first[0]['report_shifted_to'],'1000')
        self.assertEqual(first[1]['report_shifted_to'],'1000')
        self.assertEqual(first[0]['duty_started_at'],first[1]['duty_started_at'])
        self.assertEqual(signed['mot_display'],first[0]['mot_display'])
        self.sign(1,0,'2026-09-23T18:00:00+00:00')
        self.sign(1,1,'2026-09-23T20:00:00+00:00')
        after = self.log()
        self.assertEqual([l['mot_display'] for l in first],[l['mot_display'] for l in after])
        self.assertEqual(after[0]['signed_at'],'2026-09-23T18:00:00+00:00')
        self.assertEqual(after[0]['duty_started_at'],'2026-09-23T17:00:00+00:00')
        self.assertEqual(after[2]['duty_started_at'],'')

    def test_second_day_same_flights_has_its_own_anchor(self):
        self.sign(1,0,'2026-09-23T17:00:00+00:00')
        self.sign(2,0,'2026-09-24T15:30:00+00:00')
        legs = self.log()
        self.assertEqual([l['report_shifted_to'] for l in legs],['1000','1000','0830','0830'])
        with server.app.test_request_context():
            server.login_user(server.db.session.get(server.User,self.user))
            row = server._find('101','','SFO','LAX','MOT1',2)
            self.assertEqual(row.id,self.ids[2,0])

    def test_eflight_signature_does_not_start_duty(self):
        self.sign(1,0,'2026-09-23T17:00:00+00:00','eflightplan')
        self.assertEqual(self.log()[0]['duty_started_at'],'')

    def test_first_ffd_on_later_leg_starts_whole_day(self):
        self.sign(1,1,'2026-09-23T18:00:00+00:00')
        legs = self.log()
        self.assertEqual(legs[0]['report_shifted_to'],'1100')
        self.assertEqual(legs[0]['duty_started_at'],legs[1]['duty_started_at'])

    def test_timezone_midnight_and_departure_changes(self):
        self.sign(1,0,'2026-09-24T06:30:00+00:00')  # 2330 on 23rd at SFO
        with server.app.app_context():
            row = server.db.session.get(server.Leg,self.ids[1,0])
            row.data = dict(row.data,sched_out='03:00')
            server.db.session.commit()
        self.assertEqual(self.log()[0]['report_shifted_to'],'2330')

    def test_legacy_earliest_signature_is_used_and_preserved(self):
        with server.app.app_context():
            row = server.db.session.get(server.Leg,self.ids[1,1])
            row.data = dict(row.data,ffd_signed_at='2026-09-23T16:45:00+00:00',fit_for_duty=True)
            server.db.session.commit()
        self.sign(1,0,'2026-09-23T18:00:00+00:00')
        self.assertEqual(self.log()[0]['report_shifted_to'],'0945')

    def test_unsigned_schedule_shift_remains_provisional(self):
        day = copy.deepcopy(SEQ['duty_days'][0])
        row = SimpleNamespace(data={'sched_out':'11:00','fit_for_duty':False})
        self.assertEqual(server._day_report_override(day,lambda leg:row),'1000')
        row.data['fit_for_duty'] = True  # legacy toggle with no timestamp
        self.assertIsNone(server._day_report_override(day,lambda leg:row))

    def test_account_isolation(self):
        other = server.app.test_client()
        other.get('/login')
        with other.session_transaction() as session:
            other.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        other.post('/register',data={'username':'other-mot','password':'password123'})
        result = other.post('/fos/%s/sign' % self.ids[1,0],json={'kind':'ffd','signature':'data:image/png;base64,eA=='})
        self.assertEqual(result.status_code,404)
        self.assertEqual(other.get('/pbs/sequences/MOT1/mot-log').status_code,404)
        self.assertEqual(self.log()[0]['duty_started_at'],'')


if __name__ == '__main__':
    unittest.main()
