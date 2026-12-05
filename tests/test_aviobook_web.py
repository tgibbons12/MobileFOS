"""Aviobook at /avio: own screens, MobileCCI's accounts, legs and database."""
import base64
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

    def _sb(self):
        import simbrief_ofp, types
        from contextlib import ExitStack
        stack = ExitStack()
        stack.enter_context(patch.object(render, 'fetch_xml_from_api', return_value=XML))
        stack.enter_context(patch.object(simbrief_ofp.requests, 'get', return_value=types.SimpleNamespace(
            text=XML.decode() if isinstance(XML, bytes) else XML, raise_for_status=lambda: None, status_code=200)))
        return stack

    def test_load_and_open_ofp(self):
        # A standalone OFP becomes a leg and opens in the leg screens, not the old HTML.
        with self._sb():
            r = self.post('/avio/generate', json={'username': 'sbuser'})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        url = r.get_json()['ofp_url']
        self.assertRegex(url, r'^/avio/leg/\d+$')
        page = self.c.get(url).get_data(as_text=True)
        self.assertNotIn('id="av-home"', page)
        launcher = self.c.get('/avio/').get_data(as_text=True)
        self.assertIn('value="sbuser"', launcher)
        self.assertIn(f'href="{url}"', launcher)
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
        self.assertNotIn(f'href="/avio/leg/{leg_id}"', self.c.get('/avio/').get_data(as_text=True))
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            r = self.post(f'/avio/leg/{leg_id}')
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()['ofp_url'], f'/avio/leg/{leg_id}/ofp')
        with server.app.app_context():
            self.assertEqual(AvioFlight.query.filter_by(leg_id=leg_id).count(), 1)

    def test_leg_rejects_other_ofp(self):
        leg_id = self._leg('202', 'KBNA', 'KCXO')
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            r = self.post(f'/avio/leg/{leg_id}')
        self.assertEqual(r.status_code, 409)

    def test_flights_are_private(self):
        with self._sb():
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


    def _loaded_leg(self):
        leg_id = self._leg('NJT101-1', 'KBNA', 'KCXO')
        with patch.object(render, 'fetch_xml_from_api', return_value=XML):
            self.assertEqual(self.post(f'/avio/leg/{leg_id}').status_code, 200)
        return leg_id

    def test_screens_render_for_a_leg(self):
        leg_id = self._loaded_leg()
        pages = {
            f'/avio/leg/{leg_id}': ['Fit for duty', 'Generate release', 'FLIGHTS'],
            f'/avio/leg/{leg_id}/ofp': ['Fuel', 'Weights', 'MAX PLND', 'Preflight Reference'],
            f'/avio/leg/{leg_id}/navlog': ['Fuel on board', 'Waypoint'],
            f'/avio/leg/{leg_id}/briefing': ['Schedule', 'Dispatch', 'Route', 'Crew'],
            f'/avio/leg/{leg_id}/briefing/flightbox': ['No messages', 'Generate release'],
            f'/avio/leg/{leg_id}/briefing/weather': ['notam-sub-section'],
            f'/avio/leg/{leg_id}/briefing/notams': ['NOTAM'],
            f'/avio/leg/{leg_id}/briefing/atc': ['ATC flight plan'],
            f'/avio/leg/{leg_id}/briefing/bookmarks': ['No bookmarks'],
            f'/avio/leg/{leg_id}/airports': ['FLIGHT PLAN', 'KBNA', 'Local time'],
            f'/avio/leg/{leg_id}/airports/KBNA/weather': ['METAR'],
            f'/avio/leg/{leg_id}/journey': ['Altimeter check', 'Final<br>submit'],
            '/avio/pairings': ['PAIRINGS'],
            '/avio/': ['NO ACTIVE PAIRING', 'Load OFP'],
        }
        for url, needles in pages.items():
            r = self.c.get(url)
            self.assertEqual(r.status_code, 200, url)
            page = r.get_data(as_text=True)
            for needle in needles:
                self.assertIn(needle, page, url)
        self.assertEqual(self.c.get(f'/avio/leg/{leg_id}/briefing/nope').status_code, 404)

    def test_leg_screens_are_private(self):
        leg_id = self._loaded_leg()
        other = AviobookWeb()
        other.setUp()
        for url in (f'/avio/leg/{leg_id}', f'/avio/leg/{leg_id}/ofp', f'/avio/leg/{leg_id}/briefing',
                    f'/avio/leg/{leg_id}/doc/rls'):
            self.assertEqual(other.c.get(url).status_code, 404, url)

    def test_packet_views_only_aviobooks_release(self):
        leg_id = self._leg('202', 'KBNA', 'KCXO')
        pdf = base64.b64encode(b'%PDF-1.4 test').decode()
        with server.app.app_context():
            db.session.add(ReleaseCache(leg_id=leg_id, filename='x.pdf', payload={
                'release_format': ['masterlog', 'TPS'], 'generation': 0, 'rls_pdf_b64': pdf}))
            db.session.commit()
        self.assertEqual(self.c.get(f'/avio/leg/{leg_id}/doc/rls').status_code, 404)
        with server.app.app_context():
            cache = ReleaseCache.query.filter_by(leg_id=leg_id).one()
            cache.payload = {'release_format': ['jetplan', 'TLR'], 'generation': 2,
                             'rls_pdf_b64': pdf, 'wb_pdf_b64': pdf}
            db.session.commit()
        r = self.c.get(f'/avio/leg/{leg_id}/doc/rls')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.mimetype, 'application/pdf')
        self.assertTrue(r.headers['Content-Disposition'].startswith('inline'))
        self.assertEqual(self.c.get(f'/avio/leg/{leg_id}/doc/fi').status_code, 404)
        r = self.c.get(f'/avio/leg/{leg_id}/packet/wb')
        self.assertEqual(r.status_code, 302)
        self.assertIn(f'/avio/leg/{leg_id}/briefing/flightbox?open=wb', r.headers['Location'])
        page = self.c.get(r.headers['Location']).get_data(as_text=True)
        self.assertIn('Dispatch Release', page)
        self.assertIn('Takeoff &amp; Landing Report', page)
        self.assertIn(f'/avio/leg/{leg_id}/doc/wb', page)
        self.assertIn('data-export-leg=', page)
        self.assertIn('data-autoopen="wb"', page)


    def test_pairings_lists_sequences_and_built_legs(self):
        from models import PbsImport
        leg = {'flight_number': '1514', 'origin': 'PHX', 'destination': 'SFO', 'dep_local': '0645',
               'arr_local': '0832', 'block': '1:47', 'equipment': '320', 'ground': ''}
        seq = {'seq': '4127', 'positions': ['CA'], 'ops_per_period': 1, 'block': '3:59', 'tpay': '5:00',
               'tafb': '20:00', 'duty_days': [
                   {'duty_day': 1, 'report': '0545', 'release': '1714', 'legs': [leg, dict(leg, flight_number='1288', origin='SFO', destination='SEA')]}]}
        with server.app.app_context():
            user = User.query.filter_by(username=self.name).one()
            user.active_seq = seq["seq"]
            db.session.add(PbsImport(user_id=user.id, sequences=[seq]))
            db.session.add(Leg(user_id=user.id, flight_number='1514', dep_date='', data=dict(
                server.DEFAULT_LEG, flight_number='1514', origin='PHX', destination='SFO', seq='4127',
                pbs_duty_day=1, pbs_leg_index=0)))
            db.session.commit()
        page = self.c.get('/avio/pairings').get_data(as_text=True)
        self.assertIn('4127', page)
        self.assertIn('1288', page)
        self.assertEqual(page.count('>Build<'), 1)
        self.assertIn('>Open</a>', page)
        self.assertIn('[[1, 1]]', page)
        self.assertIn('1514', self.c.get('/avio/').get_data(as_text=True))


if __name__ == '__main__':
    unittest.main()


class GateCarrier(unittest.TestCase):
    def test_pft_gates_come_from_frontier(self):
        import aeroapi
        def fake(path, key, params=None):
            if 'departures' in path:
                return {'departures': [{'operator_icao': 'FFT', 'gate_origin': 'A5'}, {'operator_icao': 'AAL', 'gate_origin': 'Z9'}]}
            if 'arrivals' in path:
                return {'arrivals': [{'operator_icao': 'FFT', 'gate_destination': '3'}]}
            return {'flights': []}
        aeroapi._cache.clear()
        with patch.object(aeroapi, '_get', fake):
            r = aeroapi.get_suggestions('k', 'TJSJ', 'KBDL', 'A20N', 'PFT')
            self.assertEqual((r['gate_origin'], r['gate_destination'], r['carrier']), ('A5', '3', 'F9'))
            aeroapi._cache.clear()
            self.assertEqual(aeroapi.get_suggestions('k', 'TJSJ', 'KBDL', 'A20N', '')['gate_origin'], 'Z9')
        aeroapi._cache.clear()

    def test_simbrief_airline_from_flight_number(self):
        from aviobook import views
        sb = views.simbrief_prefill({'flight_number': 'PFT4778', 'origin': 'TJSJ', 'destination': 'KBDL'}, lambda c: c)
        self.assertEqual((sb['airline'], sb['fltnum']), ('PFT', '4778'))


class LiveWeather(unittest.TestCase):
    def test_live_metar_replaces_ofp_copy_and_falls_back(self):
        from unittest import mock
        from aviobook import views
        views._WX_CACHE.clear()

        class R:
            def __init__(self, rows): self.rows, self.text = rows, "x"
            def raise_for_status(self): pass
            def json(self): return self.rows

        def get(url, params=None, **kw):
            if url.endswith("metar"):
                return R([{"icaoId": "KBNA", "rawOb": "KBNA 050653Z 18005KT 10SM CLR 08/02 A3012", "obsTime": 1796453580}])
            return R([{"icaoId": "KBNA", "rawTAF": "TAF KBNA 050520Z 0506/0606 18006KT P6SM SKC"}])

        st = [{"icao": "KBNA", "metar": "OLD", "taf": "OLDTAF"}, {"icao": "KCXO", "metar": "OFP KCXO"}]
        with mock.patch("requests.get", side_effect=get):
            out = views.with_live_wx(st)
        self.assertTrue(out[0]["metar"].startswith("KBNA 050653Z"))
        self.assertTrue(out[0]["taf"].startswith("TAF KBNA"))
        self.assertTrue(out[0]["wx_live"])
        self.assertEqual(out[1]["metar"], "OFP KCXO")
        views._WX_CACHE.clear()
        with mock.patch("requests.get", side_effect=OSError):
            self.assertEqual(views.with_live_wx(st)[0]["metar"], "OLD")
