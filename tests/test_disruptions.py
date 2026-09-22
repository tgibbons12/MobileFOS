"""Disruption reports are isolated, validated and do not modify pairings."""
import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-disruptions-')) / 'test.db')
os.environ['SECRET_KEY'] = 'disruption-tests-only'
os.environ['FOS_ENV'] = 'development'
import server

SEQUENCE = {'seq':'1234', 'duty_days':[{'duty_day':1, 'date':'09/21/26', 'legs':[
    {'flight_number':'3300', 'origin':'MIA', 'destination':'SAN'}]}]}


def account(name):
    client = server.app.test_client()
    client.get('/login')
    with client.session_transaction() as session:
        client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
    assert client.post('/register', data={'username':name, 'password':'password123'}).status_code == 302
    return client


class Disruptions(unittest.TestCase):
    def test_report_boundaries(self):
        client, other = account('owner'), account('other')
        with server.app.app_context():
            owner = server.User.query.filter_by(username='owner').one()
            owner.active_seq = '1234'
            server.db.session.add(server.PbsImport(user_id=owner.id, sequences=[copy.deepcopy(SEQUENCE)]))
            server.db.session.commit()
        url = '/pbs/sequences/1234/disruptions'
        payload = {'duty_day':1, 'leg_index':0, 'kind':'late_departure', 'at':'18:45'}
        self.assertEqual(other.post(url, json=payload).status_code, 404)
        for bad in ['2460', '2400', '9999', '12:60', '12', '12345', '12xx34']:
            self.assertEqual(client.post(url, json={**payload, 'at':bad}).status_code, 400)
        self.assertEqual(client.post(url, json={**payload, 'leg_index':-1}).status_code, 404)
        self.assertEqual(client.post(url, json={**payload, 'kind':'unknown'}).status_code, 400)
        self.assertEqual(client.post(url, json={**payload, 'kind':'diverted'}).status_code, 400)
        response = client.post(url, json=payload)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json['already_reported'])
        self.assertTrue(client.post(url, json=payload).json['already_reported'])
        with server.app.app_context():
            self.assertEqual(server.PbsImport.query.one().sequences, [SEQUENCE])
            self.assertEqual(server.User.query.filter_by(username='owner').one().active_seq, '1234')
            self.assertEqual(server.Message.query.count(), 1)
            self.assertIn('1845 LOCAL AT MIA', server.Message.query.one().body)
        airports = Mock()
        airports.known.side_effect = lambda station: station in {'DFW','LAX'}
        with patch.object(server.pairing_engine, 'get_route_data', return_value=([], airports)):
            self.assertEqual(client.post(url, json={**payload,'kind':'diverted','station':'ZZZ'}).status_code, 400)
            for station in ['DFW','LAX']:
                self.assertEqual(client.post(url, json={**payload,'kind':'diverted','station':station}).status_code, 200)
        with server.app.app_context():
            self.assertEqual(server.Message.query.count(), 3)


if __name__ == '__main__':
    unittest.main()
