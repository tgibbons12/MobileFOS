"""Saved dates preserve rest-day gaps and account boundaries."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-calendar-')) / 'test.db')
os.environ['SECRET_KEY'] = 'calendar-tests-only'
os.environ['FOS_ENV'] = 'development'
import server

def account(name):
    client = server.app.test_client()
    client.get('/login')
    with client.session_transaction() as session:
        client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
    assert client.post('/register', data={'username':name, 'password':'password123'}).status_code == 302
    return client

class Calendar(unittest.TestCase):
    def test_dates(self):
        owner, other = account('calendar-owner'), account('calendar-other')
        with server.app.app_context():
            user = server.User.query.filter_by(username='calendar-owner').one()
            sequence = {'seq':'100', 'positions':['CA'], 'duty_days':[{'duty_day':1, 'legs':[{'da':'1/1'}]}, {'duty_day':2, 'legs':[{'da':'2/4'}]}]}
            server.db.session.add(server.PbsImport(user_id=user.id, sequences=[sequence]))
            server.db.session.commit()
        url = '/pbs/sequences/100/start-date'
        self.assertEqual(other.post(url, json={'start_date':'2026-10-30'}).status_code, 404)
        for invalid in ['', '2026-02-30', '10/30/26', '2026-1-1', None]:
            self.assertEqual(owner.post(url, json={'start_date':invalid}).status_code, 400)
        self.assertEqual(owner.post(url, json={'start_date':'2026-10-30'}).status_code, 200)
        with server.app.app_context():
            saved = server.PbsImport.query.one().sequences[0]
            self.assertEqual(saved['start_date'], '2026-10-30')
            self.assertEqual([d['date'] for d in saved['duty_days']], ['2026-10-30','2026-11-02'])
            self.assertEqual(server._trip_calendar_day(saved['duty_days'][1], {'da':'2/5'}), 5)
        baseline = {'seq':'100', 'flight_number':'123', 'origin':'MIA', 'destination':'SAN', 'dep_date':'', 'date':''}
        with patch.object(server.pbs_parser, 'pbs_leg_to_fos_leg', return_value=baseline), patch.object(server, '_refresh_turn_estimates', return_value={}):
            generated = owner.post('/pbs/sequences/100/generate', json={'duty_day':2, 'leg_index':0})
            self.assertEqual(generated.status_code, 200)
        with server.app.app_context():
            flight = server.Leg.query.get(generated.json['id'])
            self.assertEqual(flight.dep_date, '11/02/26')
            self.assertEqual(flight.data['dep_date'], '11/02/26')
        self.assertEqual(owner.post(url, json={'start_date':'2026-10-31'}).status_code, 409)
        self.assertEqual(owner.post(url, json={'start_date':'2026-10-30'}).status_code, 200)

if __name__ == '__main__':
    unittest.main()
