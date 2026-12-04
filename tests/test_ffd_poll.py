"""CCI polling exposes received ACARS FFD without mutating flight state."""
import hashlib
import unittest
from tests.test_hi117 import server

class FfdPoll(unittest.TestCase):
    def test_received_signature_is_available_to_live_poll(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register',data={'username':'ffd-poll','password':'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='ffd-poll').one()
            flight = dict(flight='831',orig='KMIA',dest='KSLC',date='2026-10-27')
            release = dict(empId='263540',revision='1',token='release-test')
            leg = server.Leg(user_id=user.id,flight_number='831',data=dict(flight_number='831',origin='KMIA',destination='KSLC',dep_date='2026-10-27',aircraft_auth={'token_hash':hashlib.sha256(b'test').hexdigest()}))
            server.db.session.add(leg);server.db.session.flush()
            server.db.session.add(server.ReleaseCache(leg_id=leg.id,payload={'aircraft_release':release}));server.db.session.commit()
            leg_id=leg.id
        packet=dict(kind='acceptance',source='ACARS',flight=flight,empId='263540',revision='1',releaseToken='release-test',fit=True)
        response=client.post(f'/api/aircraft/{leg_id}',headers={'Authorization':'Bearer test'},json=packet)
        self.assertEqual(response.status_code,200,response.json)
        poll=client.get(f'/fos/{leg_id}/completion')
        self.assertEqual(poll.status_code,200)
        self.assertTrue(poll.json['fit_for_duty'])
        self.assertEqual(poll.json['ffd_signed_by'],'ACARS EMP 263540')
        self.assertEqual(poll.json['ffd_source'],'ACARS')
        self.assertEqual(poll.json['ffd_signed_at'],response.json['acceptance']['signedAt'])
        self.assertNotIn('releaseToken',poll.json)

if __name__=='__main__':unittest.main()
