"""Station timezone lookup remains compatible with existing ICAO consumers."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL']='sqlite:///'+str(Path(tempfile.mkdtemp())/'test.db')
os.environ['SECRET_KEY']='station-clocks-tests'
os.environ['FOS_ENV']='development'
import server


class StationClockTests(unittest.TestCase):
    def setUp(self):
        self.client=server.app.test_client()
        self.client.get('/login')
        with self.client.session_transaction() as session:
            self.client.environ_base['HTTP_X_CSRF_TOKEN']=session['csrf_token']
        self.client.post('/register',data={'username':'clocks','password':'password123'})
        self.client.post('/login',data={'username':'clocks','password':'password123'})

    def test_iata_and_icao_use_same_timezone(self):
        iata=self.client.get('/airport-timezone/mia')
        icao=self.client.get('/airport-timezone/KMIA')
        self.assertEqual(iata.status_code,200)
        self.assertEqual(iata.json,icao.json)
        self.assertEqual(iata.json['tz'],'America/New_York')
        self.assertEqual(iata.json['icao'],'KMIA')
        self.assertEqual(iata.json['iata'],'MIA')

    def test_unknown_station_is_actionable(self):
        response=self.client.get('/airport-timezone/ZZZZ')
        self.assertEqual(response.status_code,404)
        self.assertIn('IATA',response.json['error'])

    def test_station_tool_is_reachable_without_flight(self):
        self.assertIn(b'/schedule?view=station-clocks',self.client.get('/').data)
        response=self.client.get('/schedule?view=station-clocks')
        self.assertEqual(response.status_code,200)
        self.assertIn(b'id="station-clocks-view"',response.data)
        self.assertIn(b'/static/station_clocks.js',response.data)

    def test_lookup_still_requires_signin(self):
        response=server.app.test_client().get('/airport-timezone/KMIA')
        self.assertEqual(response.status_code,302)
        self.assertIn('/login',response.location)


if __name__=='__main__':unittest.main()
