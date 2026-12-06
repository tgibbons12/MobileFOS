"""Authenticated aircraft OOOI feeds CCI actual times and completed history."""
import hashlib
import unittest
from flask import Flask
from flask_login import LoginManager
from models import db, User, Leg
from aircraft_exchange import register
from models import ReleaseCache

class AircraftOOOI(unittest.TestCase):
    def test_authenticated_events_publish_progress_and_completion(self):
        app = Flask(__name__)
        app.config.update(SECRET_KEY='test', SQLALCHEMY_DATABASE_URI='sqlite://', TESTING=True)
        db.init_app(app)
        LoginManager(app)
        register(app, db, Leg, ReleaseCache, lambda i: None, lambda a: a, lambda r, p=None: None)
        with app.app_context():
            db.create_all()
            user = User(username='oooi', password_hash='test')
            db.session.add(user)
            db.session.flush()
            flight = dict(flight='831', orig='KMIA', dest='KSLC', date='2026-10-27')
            leg = Leg(user_id=user.id, flight_number='831', data=dict(flight_number='831', origin='KMIA', destination='KSLC', dep_date='2026-10-27', aircraft_auth={'token_hash': hashlib.sha256(b'test').hexdigest()}))
            db.session.add(leg)
            db.session.commit()
            client = app.test_client()
            url = f'/api/aircraft/{leg.id}'
            for event, status, hour in [('OUT','departed',10), ('OFF','airborne',11), ('ON','landed',12), ('IN','arrived',13)]:
                body = dict(kind='oooi', flight=flight, event=event, occurredAt=f'2026-10-27T{hour}:00:00Z', source='ACARS')
                self.assertEqual(client.post(url, json=body).status_code, 401)
                response = client.post(url, headers={'Authorization':'Bearer test'}, json=body)
                self.assertEqual(response.status_code, 200, response.json)
                db.session.refresh(leg)
                self.assertEqual(leg.data['flight_status'], status)
                self.assertIn(event.lower(), leg.data['actual_times'])
                self.assertEqual('completed_flight' in leg.data, event == 'IN')
            before = dict(leg.data)
            body['occurredAt'] = '2026-10-27T14:00:00Z'
            self.assertEqual(client.post(url, headers={'Authorization':'Bearer test'}, json=body).status_code, 409)
            db.session.refresh(leg)
            self.assertEqual(leg.data, before)
            self.assertEqual(leg.data['completed_flight']['out'], '2026-10-27T10:00:00+00:00')
            db.session.remove()
