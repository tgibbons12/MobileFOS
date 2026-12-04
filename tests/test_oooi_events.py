"""OOOI ordering, status, and non-destructive import regression checks."""
from tests.test_hi117 import server
import unittest

class OOOI(unittest.TestCase):
    def test_events_and_bad_import(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'oooi_events', 'password':'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='oooi_events').one()
            leg = server.Leg(user_id=user.id, flight_number='101', data={'origin':'SFO','destination':'LAX'})
            trip = server.PbsImport(user_id=user.id, meta={}, sequences=[{'seq':'KEEP'}])
            server.db.session.add_all([leg,trip]); server.db.session.commit(); leg_id=leg.id; user_id=user.id
        url = f'/fos/{leg_id}/completion'
        events = {'out':'2026-01-01T23:00:00Z','off':'2026-01-01T23:10:00Z','on':'2026-01-02T00:55:00Z','in':'2026-01-02T01:00:00Z'}
        for key, status in [('out','departed'),('off','airborne'),('on','landed'),('in','arrived')]:
            subset = {k:v for k,v in events.items() if list(events).index(k)<=list(events).index(key)}
            response = client.post(url,json=subset)
            self.assertEqual(response.status_code,200)
            self.assertEqual(response.json['flight_status'],status)
        bad = dict(events, off='2026-01-02T02:00:00Z')
        self.assertEqual(client.post(url,json=bad).status_code,400)
        self.assertEqual(client.get(url).json['completion']['off'],'2026-01-01T23:10:00+00:00')
        self.assertEqual(client.post('/import-pbs',data='unrecognized text').status_code,400)
        with server.app.app_context():
            self.assertEqual(server.PbsImport.query.filter_by(user_id=user_id).one().sequences,[{'seq':'KEEP'}])
        self.assertEqual(client.delete(url).json['flight_status'],'planned')

if __name__ == '__main__': unittest.main()
