"""Per-flight OOOI selection is owned and corrections stay on the selected leg."""
from tests.test_hi117 import server
import unittest

class OOOILegPicker(unittest.TestCase):
    def test_select_previous_leg_and_leave_current_and_other_owner_untouched(self):
        client=server.app.test_client();client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        client.post('/register',data={'username':'oooi_picker','password':'password123'})
        with server.app.app_context():
            user=server.User.query.filter_by(username='oooi_picker').one()
            other=server.User(username='other_picker',password_hash='test');server.db.session.add(other);server.db.session.flush()
            rows=[server.Leg(user_id=owner,flight_number='101',dep_date='01/01/26',data=dict(seq='500',pbs_duty_day=1,origin='PHL',destination=dest)) for owner,dest in [(user.id,'PLS'),(user.id,'SFO'),(other.id,'MIA')]]
            server.db.session.add_all(rows);server.db.session.commit();previous,current,foreign=[r.id for r in rows]
        choices=client.get('/flight-time/legs')
        self.assertEqual(choices.status_code,200)
        self.assertEqual({r['id'] for r in choices.json['legs']},{previous,current})
        entry=next(r for r in choices.json['legs'] if r['id']==previous)
        self.assertEqual((entry['date'],entry['seq'],entry['duty_day'],entry['destination']),('01/01/26','500',1,'PLS'))
        events={'out':'2026-01-01T23:00:00Z','in':'2026-01-02T01:00:00Z'}
        self.assertEqual(client.post(f'/fos/{previous}/completion',json=events).status_code,200)
        self.assertIsNone(client.get(f'/fos/{current}/completion').json['completion'])
        self.assertEqual(client.post(f'/fos/{foreign}/completion',json=events).status_code,404)
        self.assertEqual(client.get('/flight-time/legs').json['legs'][1]['date'],'2026-01-01')
        self.assertEqual(client.delete(f'/fos/{previous}/completion').status_code,200)
        self.assertIsNone(client.get(f'/fos/{previous}/completion').json['completion'])

if __name__=='__main__':unittest.main()
