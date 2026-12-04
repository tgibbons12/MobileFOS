"""Completed flight history, rolling limits and account isolation."""
import os
import sys
import tempfile
from pathlib import Path
from datetime import datetime, timezone
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp()) / 'test.db')
os.environ['SECRET_KEY'] = 'hi117-tests'
os.environ['FOS_ENV'] = 'development'
import server


def row(start=None, end=None):
    return SimpleNamespace(flight_number='101', data={'completed_flight': {
        'out': start, 'in': end, 'origin': 'SFO', 'destination': 'LAX'}} if start else {})


class Scorecard(unittest.TestCase):
    def test_windows_duplicates_midnight_and_uncompleted(self):
        now = datetime(2026, 9, 23, 12, tzinfo=timezone.utc)
        flight = row('2026-09-22T23:00:00Z', '2026-09-23T01:00:00Z')
        boundary = row('2026-08-26T11:00:00Z', '2026-08-26T13:00:00Z')
        result = server._flight_time_scorecard([flight, flight, boundary, row(),
            row('2026-09-24T10:00:00Z', '2026-09-24T11:00:00Z')], now)
        self.assertEqual([w['used_minutes'] for w in result['windows']], [120, 180, 240])
        self.assertEqual(result['windows'][1]['available_minutes'], 5820)
        self.assertIsNone(result['windows'][0]['available_minutes'])

    def test_history_counts_saved_webacars_actual_times(self):
        now = datetime(2026, 11, 12, 18, tzinfo=timezone.utc)
        events = {'out': '2026-11-12T14:00:00Z', 'in': '2026-11-12T16:00:00Z'}
        actual = SimpleNamespace(flight_number='101', data=dict(
            origin='SFO', destination='LAX', actual_times=events))
        complete = row(events['out'], events['in'])
        result = server._flight_time_scorecard([actual, complete], now)
        self.assertEqual(result['completed_legs'], 1)
        self.assertEqual(result['windows'][0]['used_minutes'], 120)

    def test_history_reads_legacy_aircraft_events_and_honors_clear(self):
        events = {"OUT": {"occurredAt": "2026-11-12T14:00:00Z"},
                  "IN": {"occurredAt": "2026-11-12T16:00:00Z"}}
        data = dict(aircraft_state={"oooi": events})
        self.assertEqual(server._history_oooi(data)["out"], "2026-11-12T14:00:00+00:00")
        actual = SimpleNamespace(flight_number="101", data=data)
        now = datetime(2026, 11, 12, 18, tzinfo=timezone.utc)
        self.assertEqual(server._flight_time_scorecard([actual], now)["completed_legs"], 1)
        data["actual_times"] = {}
        self.assertEqual(server._history_oooi(data), {})
        self.assertEqual(server._flight_time_scorecard([actual], now)["completed_legs"], 0)

    def test_annual_calendar_cutoff_and_exceeded(self):
        now = datetime(2026, 9, 23, 12, tzinfo=timezone.utc)
        result = server._flight_time_scorecard([
            row('2025-09-23T12:00:00Z', '2025-09-23T14:00:00Z'),
            row('2026-09-01T00:00:00Z', '2026-09-06T00:00:00Z')], now)
        self.assertEqual(result['windows'][2]['used_minutes'], 7200)
        self.assertEqual(result['windows'][1]['available_minutes'], 0)
        self.assertEqual(result['windows'][1]['exceeded_minutes'], 1200)

    def test_save_correct_clear_and_isolation(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'scorecard', 'password':'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='scorecard').one()
            leg = server.Leg(user_id=user.id, flight_number='101', data={'origin':'SFO', 'destination':'LAX'})
            other = server.User(username='other')
            other.set_password('password123')
            server.db.session.add(other)
            server.db.session.flush()
            foreign = server.Leg(user_id=other.id, flight_number='202', data={})
            server.db.session.add_all([leg, foreign])
            server.db.session.commit()
            leg_id, foreign_id = leg.id, foreign.id
        url = f'/fos/{leg_id}/completion'
        data = {'out':'2026-01-01T23:00:00Z', 'in':'2026-01-02T01:00:00Z'}
        for _ in range(2):
            response = client.post(url, json=data)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json['scorecard']['completed_legs'], 1)
        self.assertEqual(client.delete(f'/fos/{leg_id}').status_code, 409)
        cleared = client.delete('/archive')
        self.assertEqual(cleared.status_code, 200)
        self.assertEqual(cleared.json['history_retained'], 1)
        self.assertEqual(client.get('/archive').json, [])
        self.assertEqual(client.get(url).json['scorecard']['completed_legs'], 1)
        self.assertEqual(client.post(f'/fos/{foreign_id}/completion', json=data).status_code, 404)
        self.assertEqual(client.post(url, json={'out':data['in'], 'in':data['out']}).status_code, 400)
        self.assertEqual(client.post(url, json={'out':'2099-01-01T00:00:00Z', 'in':'2099-01-02T00:00:00Z'}).status_code, 400)
        self.assertEqual(client.delete(url).json['scorecard']['completed_legs'], 0)


if __name__ == '__main__':
    unittest.main()
