"""Aviobook at /avio: own screens, MobileCCI's accounts, legs and database."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='fos-avio-')) / 'test.db')
os.environ['SECRET_KEY'] = 'aviobook-tests-only'
os.environ['FOS_ENV'] = 'development'
import server
from models import AvioFlight, Leg, ReleaseCache, User, db
import aviobook.render as render

XML = (Path(__file__).parent / 'fixtures' / 'northjet.xml').read_bytes()


def _token(page):
    return re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)


class AviobookWeb(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server.app.config['TESTING'] = True

    def setUp(self):
        self.c = server.app.test_client()
        page = self.c.get('/avio/register').get_data(as_text=True)
        self.assertIn('AVIOBOOK', page)
        self.name = f'pilot{os.urandom(3).hex()}'
        r = self.c.post('/avio/register', data=dict(username=self.name, password='password123',
                                                    csrf_token=_token(page)))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers['Location'].endswith('/avio/'))
        self.token = _token(self.c.get('/avio/').get_data(as_text=True))

    def post(self, url, **kw):
        return self.c.post(url, headers={'X-CSRF-Token': self.token}, **kw)

    def test_signed_out_avio_goes_to_aviobook_login(self):
        r = server.app.test_client().get('/avio/')
        self.assertIn('/avio/login', r.headers['Location'])
        r = server.app.test_client().get('/')
        self.assertIn('/login', r.headers['Location'])
        self.assertNotIn('/avio', r.headers['Location'])

    def test_one_account_for_both_apps(self):
        with server.app.app_context():
            self.assertIsNotNone(User.query.filter_by(username=self.name).first())
        self.assertEqual(self.c.get('/').status_code, 200)

    def test_load_and_open_ofp(self):
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            r = self.post('/avio/generate', json={'username': 'sbuser'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        page = self.c.get(r.get_json()['ofp_url']).get_data(as_text=True)
        self.assertIn('id="av-home"', page)
        self.assertIn('bottom-nav', page)
        self.assertNotIn("href='/manifest.json'", page)
        launcher = self.c.get('/avio/').get_data(as_text=True)
        self.assertIn('CURRENT', launcher)
        self.assertIn('value="sbuser"', launcher)
        with server.app.app_context():
            self.assertEqual(User.query.filter_by(username=self.name).one().default_simbrief_user, 'sbuser')

    def _leg(self, flight_number, origin, destination):
        with server.app.app_context():
            user = User.query.filter_by(username=self.name).one()
            user.default_simbrief_user = 'sbuser'
            leg = Leg(user_id=user.id, flight_number=flight_number, dep_date='11/01/26',
                      data=dict(server.DEFAULT_LEG, flight_number=flight_number,
                                origin=origin, destination=destination, dep_date='11/01/26'))
            db.session.add(leg)
            db.session.commit()
            return leg.id

    def test_open_cci_leg_in_aviobook(self):
        leg_id = self._leg('NJT101-1', 'KBNA', 'KCXO')
        self.assertIn(f'openLeg({leg_id}', self.c.get('/avio/').get_data(as_text=True))
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            r = self.post(f'/avio/leg/{leg_id}')
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with server.app.app_context():
            self.assertEqual(AvioFlight.query.filter_by(leg_id=leg_id).count(), 1)

    def test_leg_rejects_other_ofp(self):
        leg_id = self._leg('202', 'KBNA', 'KCXO')
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            r = self.post(f'/avio/leg/{leg_id}')
        self.assertEqual(r.status_code, 409)

    def test_flights_are_private(self):
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            url = self.post('/avio/generate', json={'username': 'sbuser'}).get_json()['ofp_url']
        other = AviobookWeb()
        other.setUp()
        self.assertEqual(other.c.get(url).status_code, 404)

    def _cache(self, leg_id, fmt):
        with server.app.app_context():
            db.session.add(ReleaseCache(leg_id=leg_id, filename='x.pdf',
                                        payload={'release_format': list(fmt), 'generation': 0}))
            db.session.commit()

    def test_release_is_pinned_to_jetplan_tlr(self):
        with server.app.test_request_context('/avio/'):
            user = User.query.filter_by(username=self.name).one()
            user.ofp_format = 'masterlog'
            with patch.object(server, 'current_user', user):
                self.assertEqual(server._release_choice({'airline_iata': 'NAC'}), ('masterlog', 'TPS'))
                server.g.release_choice = ('jetplan', 'TLR')
                self.assertEqual(server._release_choice({'airline_iata': 'NAC'}), ('jetplan', 'TLR'))
            db.session.rollback()

    def test_cci_release_in_another_format_is_not_aviobooks(self):
        leg_id = self._leg('202', 'KBNA', 'KCXO')
        self._cache(leg_id, ('masterlog', 'TPS'))
        r = self.post(f'/avio/leg/{leg_id}/release', json={'cached_only': True})
        self.assertEqual(r.status_code, 404)
        r = self.post(f'/fos/{leg_id}/release', json={'cached_only': True})
        self.assertEqual(r.status_code, 200)

    def test_aviobook_serves_its_own_cached_release(self):
        leg_id = self._leg('202', 'KBNA', 'KCXO')
        self._cache(leg_id, ('jetplan', 'TLR'))
        r = self.post(f'/avio/leg/{leg_id}/release', json={'cached_only': True})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()['cached'])


if __name__ == '__main__':
    unittest.main()
