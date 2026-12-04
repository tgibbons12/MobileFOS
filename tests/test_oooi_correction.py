"""Correct a recorded event's day and replace its counted duration."""
from tests.test_hi117 import server
import unittest

class OOOICorrection(unittest.TestCase):
    def test_correct_previous_day_and_recalculate_without_duplicate(self):
        client=server.app.test_client();client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        client.post('/register',data={'username':'oooi_correction','password':'password123'})
        with server.app.app_context():
            user=server.User.query.filter_by(username='oooi_correction').one()
            row=server.Leg(user_id=user.id,flight_number='101',data={'origin':'PHL','destination':'PLS'})
            server.db.session.add(row);server.db.session.commit();leg_id=row.id
        url=f'/fos/{leg_id}/completion'
        initial={'out':'2026-01-01T23:00:00Z','off':'2026-01-01T23:10:00Z','on':'2026-01-03T00:50:00Z','in':'2026-01-03T01:00:00Z'}
        self.assertEqual(client.post(url,json=initial).status_code,200)
        corrected={**initial,'on':'2026-01-02T00:50:00Z','in':'2026-01-02T01:00:00Z'}
        response=client.post(url,json=corrected)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json['scorecard']['completed_legs'],1)
        self.assertEqual(response.json['completion']['in'],'2026-01-02T01:00:00+00:00')
        with server.app.app_context():
            row=server.db.session.get(server.Leg,leg_id)
            completed=row.data['completed_flight']
            self.assertEqual((server._ffd_instant(completed['in'])-server._ffd_instant(completed['out'])).total_seconds()/60,120)
        bad={**corrected,'off':'2026-01-03T00:00:00Z'}
        self.assertEqual(client.post(url,json=bad).status_code,400)
        self.assertEqual(client.get(url).json['completion'],response.json['completion'])

if __name__=='__main__':unittest.main()
