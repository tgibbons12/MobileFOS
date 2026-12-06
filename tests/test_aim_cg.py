"""Flight-scoped aim-CG packets and target-only plugin validation."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + str(Path(tempfile.mkdtemp(prefix='cg-packet-')) / 'test.db')
os.environ['SECRET_KEY'] = 'cg-packet-tests-only'
os.environ['FOS_ENV'] = 'development'
import server
from cg_fleets import build_load_packet


def build_a321_target(record, aircraft):
    return build_load_packet(dict(record, fleet_type=aircraft))
from scripts.xppython.aim_cg_client import validate_packet, fetch_aim_cg


class AimCgTests(unittest.TestCase):
    def test_manifest_matches_ofp_and_rejects_partial_inputs(self):
        query = dict(aircraft='A321',flight_number='1746',origin='KLAX',destination='KATL',
                     departure_date='2026-10-15',planned_cargo_lbs=6090,planned_pax=187,
                     pax_weight_lbs=220,planned_zfw_lbs=152567)
        client = server.app.test_client()
        response = client.get('/api/plugin/aim-cg',query_string=query)
        self.assertEqual(response.status_code,200)
        flight = dict(icaocode='A321',flight_number='1746',origin_icao='KLAX',dest_icao='KATL',
                      date='2026-10-15',cargo_xml=6090,pax_count_xml=187,pax_weight=220,est_zfw_xml=152567)
        validate_packet(response.json,flight)
        self.assertEqual(response.json['wbd_load']['planned']['cargo_lbs'],6090)
        with self.assertRaises(ValueError):
            validate_packet(response.json,dict(flight,cargo_xml=2772))
        del query['planned_pax']
        self.assertEqual(client.get('/api/plugin/aim-cg',query_string=query).status_code,422)

    def test_targets_stable_in_requested_band(self):
        targets = []
        for leg in range(1000):
            record = dict(id=leg, flight_number=str(leg), origin='KLAX',
                          destination='KJFK', dep_date='10/15/26')
            packet = build_a321_target(record, 'A321')
            self.assertEqual(packet, build_a321_target(record, 'A321'))
            self.assertFalse(packet['apply_loading'])
            self.assertEqual(packet['aim_cg']['basis'], 'ZFW')
            balance = packet['cci_planned_balance']
            self.assertEqual(balance['zfw_cg_percent_mac'], packet['aim_cg']['value'])
            self.assertLessEqual(abs(balance['tow_cg_percent_mac'] - balance['zfw_cg_percent_mac']), 0.301)
            targets.append(packet['aim_cg']['value'])
        self.assertTrue(all(20 <= t <= 34 for t in targets))
        self.assertGreater(sum(targets) / len(targets), 27)

    def test_a319_subtype_gets_a_stable_planned_balance(self):
        record = dict(id=319, flight_number='319', origin='KEGE',
                      destination='KDFW', dep_date='2026-10-16')
        packet = build_a321_target(record, 'A319-115')
        self.assertEqual(packet['aircraft'], 'A319')
        self.assertEqual(packet['aircraft_family'], 'A319')
        self.assertEqual(packet, build_a321_target(record, 'A319-115'))
        self.assertIsNotNone(packet['cci_planned_balance']['stab'])

    def test_same_target_for_mobilecci_and_automatic_plugin_query(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username':'cg-owner','password':'test-password-123'})
        with server.app.app_context():
            owner = server.User.query.filter_by(username='cg-owner').one()
            other = server.User(username='cg-other'); other.set_password('test-password-123')
            server.db.session.add(other); server.db.session.flush()
            data = dict(fleet_type='A321', flight_number='1746', origin='LAX',
                        destination='JFK', dep_date='10/15/26')
            leg = server.Leg(user_id=owner.id, flight_number='1746', dep_date='10/15/26', data=data)
            foreign = server.Leg(user_id=other.id, flight_number='1746', dep_date='10/15/26', data=data)
            server.db.session.add_all([leg,foreign]); server.db.session.commit()
            leg_id, foreign_id = leg.id, foreign.id
        issued = client.get(f'/fos/{leg_id}/load-target')
        self.assertEqual(issued.status_code, 200)
        self.assertEqual(client.get(f'/fos/{foreign_id}/load-target').status_code,404)
        anonymous = server.app.test_client()
        packet = anonymous.get('/api/plugin/aim-cg', query_string={
            'aircraft':'A321','flight_number':'AA1746','origin':'KLAX',
            'destination':'KJFK','departure_date':'2026-10-15'})
        self.assertEqual(packet.status_code,200)
        self.assertEqual(packet.json['aim_cg'],issued.json['packet']['aim_cg'])
        self.assertIsNone(packet.json['leg_id'])
        self.assertEqual(packet.headers['Cache-Control'],'no-store')
        self.assertEqual(anonymous.get('/api/plugin/aim-cg').status_code,422)
        self.assertNotEqual(anonymous.get(f'/fos/{leg_id}/load-target').status_code,200)

    def test_plugin_checks_aircraft_route_date_and_target_only(self):
        packet = build_a321_target(dict(id=1, dep_date='10/15/26', flight_number='1746',
            origin='KLAX', destination='KJFK'), 'A321')
        flight = dict(icaocode='A321', flight_number='AA1746', origin_icao='KLAX',
                      dest_icao='KJFK', date='2026-10-15')
        self.assertEqual(validate_packet(packet,flight),packet)
        for key,value in [('icaocode','A319'),('flight_number','123'),
                          ('dest_icao','KBOS'),('date','2026-10-16')]:
            with self.assertRaises(ValueError):
                validate_packet(packet,dict(flight,**{key:value}))
        with self.assertRaises(ValueError):
            validate_packet(dict(packet,apply_loading=True),flight)

    def test_plugin_accepts_a320_family_packets(self):
        for aircraft in ('A319', 'A320', 'A20N'):
            packet = build_a321_target(dict(id=1, dep_date='2026-12-06', flight_number='4807',
                origin='KLAX', destination='KDEN'), aircraft)
            flight = dict(icaocode=aircraft, flight_number='4807', origin_icao='KLAX',
                          dest_icao='KDEN', date='2026-12-06')
            self.assertEqual(validate_packet(packet, flight)['aim_cg']['basis'], 'ZFW')
            with self.assertRaises(ValueError):
                validate_packet(packet, dict(flight, icaocode='A321'))


if __name__ == '__main__':
    unittest.main()
