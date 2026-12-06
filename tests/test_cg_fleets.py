"""One CCI aim-CG / load packet for every fleet (cg_fleets registry)."""
import hashlib
from pathlib import Path
import re
import sys
import unittest
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cg_fleets import REGISTRY, build_load_packet, canonical, packet_from_ofp
from aim_cg import planned_737_tow_cg, target_from_ofp

FIXTURE = (Path(__file__).with_name('fixtures') / 'md80_master.xml').read_text()
LOAD = dict(planned_cargo_lbs=3000, planned_pax=150, pax_weight_lbs=190, planned_zfw_lbs=140000)


def ofp(aircraft):
    return ET.fromstring(re.sub(r'<icaocode>[^<]*</icaocode>', f'<icaocode>{aircraft}</icaocode>', FIXTURE, count=1))


def leg(fleet, **extra):
    return dict(id=7, fleet_type=fleet, flight_number='4807', origin='KLAX', destination='KDEN',
                dep_date='2026-12-06', **extra)


class PacketShape:
    def assert_target(self, packet, basis, low, high):
        aim = packet['aim_cg']
        self.assertEqual((aim['basis'], aim['unit']), (basis, 'percent_mac'))
        self.assertEqual(aim['range'], {'min': low, 'max': high})
        self.assertTrue(low <= aim['value'] <= high, aim['value'])
        self.assertFalse(packet['apply_loading'])
        for key in ('aircraft', 'flight_number', 'origin', 'destination', 'departure_date'):
            self.assertTrue(packet[key], key)


class RegistryTests(PacketShape, unittest.TestCase):
    def test_fleet_codes_resolve_through_fleet_type_icao(self):
        self.assertEqual(canonical('32N'), 'A20N')
        self.assertEqual(canonical('E7S'), 'E175')
        self.assertEqual(canonical('S80'), 'MD80')
        self.assertEqual(canonical('A319-115'), 'A319')

    def test_a20n_4807_klax_kden_gets_zfw_aim_cg_and_load(self):
        packet = build_load_packet(leg('32N', **LOAD))
        self.assert_target(packet, 'ZFW', 20.0, 34.0)
        self.assertEqual((packet['aircraft'], packet['flight_number']), ('A20N', '4807'))
        load = packet['wbd_load']
        self.assertEqual((load['unit'], load['planned']['cargo_lbs']), ('lb', 3000))
        self.assertIn('pax_count', load['actual'])
        self.assertEqual(packet, build_load_packet(leg('32N', **LOAD)))

    def test_a32f_and_a330_generated_zfw(self):
        for fleet in ('A319', 'A320', 'A321', 'A21N', 'A333', 'A339'):
            with self.subTest(fleet=fleet):
                self.assert_target(build_load_packet(leg(fleet, **LOAD)), 'ZFW', 20.0, 34.0)

    def test_737_tow_packet_equals_tps_cg(self):
        root = ofp('B738')
        packet = packet_from_ofp(root)
        self.assert_target(packet, 'TOW', 18.0, 24.0)
        self.assertEqual(planned_737_tow_cg(root), packet['aim_cg']['value'])
        # The leg's own packet (exchange / loader) carries the same value.
        flight = dict(id=1, fleet_type='73W', flight_number='731', origin='KAAA', destination='KBBB',
                      dep_date='2026-10-19', **LOAD)
        self.assertEqual(build_load_packet(flight)['aim_cg']['value'], packet['aim_cg']['value'])
        self.assertIn('wbd_load', build_load_packet(flight))

    def test_ejet_tow_target_with_release_spelling(self):
        packet = build_load_packet(leg('E7S', **LOAD), {'release_aircraft_icao': 'E75L'})
        self.assert_target(packet, 'TOW', 15.0, 25.0)
        self.assertEqual(packet['aircraft'], 'E75L')
        self.assertIn('wbd_load', packet)
        for fleet in ('E170', 'E190', 'E195'):
            self.assert_target(build_load_packet(leg(fleet)), 'TOW', 15.0, 25.0)

    def test_md80_uses_only_the_master_plan(self):
        master = target_from_ofp(ofp('MD83'))
        self.assert_target(master, 'TOW', 8.0, 19.0)
        self.assertEqual(master['wbd_load']['policy'], 'cci_master_exact')
        cached = {k: v for k, v in master.items()}
        cached['aim_cg'] = {k: v for k, v in master['aim_cg'].items() if k != 'range'}
        packet = build_load_packet(leg('S80', **LOAD), {'aircraft_master_load': cached})
        self.assertEqual(packet['aim_cg']['value'], master['aim_cg']['value'])
        self.assertEqual(packet['wbd_load'], master['wbd_load'])
        missing = build_load_packet(leg('S80', **LOAD))
        self.assertTrue(missing['no_target'])
        self.assertIn('REGENERATE', missing['reason'])

    def test_md11_from_loadplan_balance_and_legacy_cache(self):
        payload = {'loadplan_balance': {'zfw_mac': 23.46, 'tow_mac': 24.04},
                   'aircraft_release': {'revision': '3'}}
        packet = build_load_packet(leg('MD11', **LOAD), payload)
        self.assert_target(packet, 'ZFW', 9.0, 35.0)
        self.assertEqual(packet['aim_cg']['value'], 23.5)
        self.assertEqual(packet['cci_planned_balance']['tow_cg_percent_mac'], 24.0)
        self.assertEqual(packet['revision'], 3)
        self.assertIn('wbd_load', packet)
        legacy = {'schema_version': 2, 'aircraft': 'MD11', 'flight_number': '4807', 'origin': 'KLAX',
                  'destination': 'KDEN', 'departure_date': '2026-12-06', 'apply_loading': False,
                  'aim_cg': {'basis': 'ZFW', 'unit': 'percent_mac', 'value': 23.5}}
        packet = build_load_packet(leg('MD11', **LOAD), {'aircraft_master_load': legacy})
        self.assertEqual(packet['aim_cg']['value'], 23.5)
        self.assertTrue(build_load_packet(leg('MD11'))['no_target'])

    def test_unknown_fleet_gets_no_target(self):
        packet = build_load_packet(leg('DH4', **LOAD))
        self.assertTrue(packet['no_target'])
        self.assertIsNone(packet['aim_cg'])
        self.assertEqual(packet['aircraft'], 'DH8D')
        self.assertIn('NO CCI CG TARGET', packet['reason'])

    def test_every_registry_fleet_has_basis_range_and_source(self):
        for code, entry in REGISTRY.items():
            self.assertIn(entry['basis'], ('ZFW', 'TOW'), code)
            low, high = entry['range']
            self.assertLess(low, high)
            self.assertIn(entry['source'], ('generated', 'master_tps', 'loadplan', 'planned'))


class ExchangeTests(unittest.TestCase):
    def test_exchange_reports_no_target_for_unknown_fleet(self):
        from flask import Flask
        from flask_login import LoginManager
        from models import db, User, Leg, ReleaseCache
        from aircraft_exchange import register
        app = Flask(__name__)
        app.config.update(SECRET_KEY='test', SQLALCHEMY_DATABASE_URI='sqlite://', TESTING=True)
        db.init_app(app); LoginManager(app)
        register(app, db, Leg, ReleaseCache, lambda i: None, lambda a: a, build_load_packet)
        with app.app_context():
            db.create_all()
            user = User(username='cg-fleets', password_hash='x'); db.session.add(user); db.session.flush()
            token = 'tok'
            rows = {}
            for fleet in ('DH4', '32N'):
                data = leg(fleet, **LOAD)
                data['aircraft_auth'] = {'token_hash': hashlib.sha256(token.encode()).hexdigest()}
                row = Leg(user_id=user.id, data=data); db.session.add(row); db.session.commit()
                rows[fleet] = row.id
            client = app.test_client(); headers = {'Authorization': 'Bearer ' + token}
            unknown = client.get(f'/api/aircraft/{rows["DH4"]}', headers=headers).json
            self.assertTrue(unknown['loadPacket']['no_target'])
            self.assertIn('NO CCI CG TARGET', unknown['loadError'])
            a20n = client.get(f'/api/aircraft/{rows["32N"]}', headers=headers).json
            self.assertIsNone(a20n['loadError'])
            self.assertEqual(a20n['loadPacket']['aim_cg']['basis'], 'ZFW')
            db.session.remove()


if __name__ == '__main__':
    unittest.main()
