"""Loadplan PDF and CCI release integration, using offline OFP fixtures."""
import base64
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ['DATABASE_URL'] = 'sqlite:///' + tempfile.mkdtemp(prefix='loadplan-test-') + '/test.db'
os.environ['SECRET_KEY'] = 'test-only'
os.environ['FOS_ENV'] = 'development'
from pypdf import PdfReader
import loadplan
import loadplan_engine
import server


def fixture(acft='B763', units='lbs', flight='101'):
    return f'''<OFP><params><units>{units}</units></params>
    <general><flight_number>{flight}</flight_number></general>
    <origin><icao_code>KPHX</icao_code></origin><destination><icao_code>KLAX</icao_code></destination>
    <atc><callsign>GTI101</callsign></atc><aircraft><icaocode>{acft}</icaocode><reg>N101GT</reg></aircraft>
    <weights><cargo>20000</cargo><pax_count>2</pax_count><pax_weight>200</pax_weight></weights>
    <fuel><plan_ramp>30000</plan_ramp><taxi>1000</taxi><plan_takeoff>29000</plan_takeoff>
    <enroute_burn>15000</enroute_burn><plan_landing>14000</plan_landing></fuel></OFP>'''.encode()


class Response:
    content = fixture()
    def raise_for_status(self):
        pass


class LoadplanTests(unittest.TestCase):
    def test_supported_types_pdf_and_original_text(self):
        for acft in ('B763', 'B752', 'MD11'):
            response = Response()
            response.content = fixture(acft)
            record = {'flight_number': '101', 'origin': 'KPHX', 'destination': 'KLAX'}
            with patch.object(loadplan_engine.requests, 'get', return_value=response):
                xml, pdf, name = loadplan_engine.generate_for_leg('test', record, server._airport_icao)
            reader = PdfReader(io.BytesIO(pdf))
            self.assertEqual(len(reader.pages), 6)
            self.assertIn('MAIN DECK', reader.pages[1].extract_text())
            self.assertIn('LOWER DECK', reader.pages[2].extract_text())
            self.assertIn('G E N E R A L', reader.pages[3].extract_text())
            self.assertEqual(ET.fromstring(xml).findtext('aircraft/icaocode'), acft)
            self.assertTrue(name.startswith('LOADPLAN_'))
        self.assertFalse(loadplan_engine.supports('A320'))

    def test_snapshot_hook_restored_after_failure(self):
        import types
        import release_engine
        original = lambda user: 'original'
        generator = types.SimpleNamespace(fetch_simbrief_data=original)
        def fail(gen, *args, **kwargs):
            self.assertEqual(gen.fetch_simbrief_data('test'), '<OFP>snapshot</OFP>')
            raise RuntimeError('render failed')
        with patch.object(release_engine, 'load_format', return_value=generator), \
                patch.object(release_engine, '_generate_with', side_effect=fail):
            with self.assertRaisesRegex(RuntimeError, 'render failed'):
                release_engine.generate_release_pdfs('test', ofp_xml='<OFP>snapshot</OFP>')
        self.assertIs(generator.fetch_simbrief_data, original)

    def test_wrong_flight_rejected(self):
        with patch.object(loadplan_engine.requests, 'get', return_value=Response()):
            with self.assertRaisesRegex(RuntimeError, 'flight changed'):
                loadplan_engine.generate_for_leg('test', {'flight_number': '202'}, server._airport_icao)

    def test_kg_converted_only_for_loadplan(self):
        response = Response()
        response.content = fixture(units='kgs')
        original_parse = loadplan.parse_simbrief
        with patch.object(loadplan_engine.requests, 'get', return_value=response), \
                patch.object(loadplan, 'parse_simbrief', wraps=original_parse) as parser:
            xml, pdf, _ = loadplan_engine.generate_for_leg('test',
                {'flight_number': '101', 'origin': 'KPHX', 'destination': 'KLAX'}, server._airport_icao)
        self.assertEqual(ET.fromstring(xml).findtext('weights/cargo'), '20000')
        self.assertEqual(parser.call_args.args[0].findtext('weights/cargo'), '44092')

    def test_release_generates_caches_and_refreshes_loadplan(self):
        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username': 'loadtester', 'password': 'password123'})
        with server.app.app_context():
            user = server.User.query.filter_by(username='loadtester').first()
            leg = server.Leg(user_id=user.id, flight_number='101', dep_date='10/03/26',
                data={**server.DEFAULT_LEG, 'flight_number': '101', 'origin': 'KPHX',
                      'destination': 'KLAX', 'fleet_type': 'B763', 'fit_for_duty': True})
            server.db.session.add(leg)
            server.db.session.commit()
            leg_id = leg.id
        with patch.object(server, '_ofp_is_this_leg', return_value=(True, '')), \
                patch.object(server, '_ofp_time_generated', return_value='fixture'), \
                patch.object(server.release_engine, 'is_available', return_value=True), \
                patch.object(server.release_engine, 'extract_named_pages', return_value={}), \
                patch.object(server.release_engine, 'generate_release_pdfs',
                    return_value=(b'%PDF-release', None, 'GTI101-RLS.pdf')) as release, \
                patch.object(loadplan_engine.requests, 'get', return_value=Response()) as fetch:
            response = client.post(f'/fos/{leg_id}/release', json={'user_id': 'test'})
            self.assertEqual(response.status_code, 200, response.get_json())
            body = response.get_json()
            self.assertEqual(len(PdfReader(io.BytesIO(base64.b64decode(body['loadplan_pdf_b64']))).pages), 6)
            self.assertIn('ofp_xml', release.call_args.kwargs)
            cached = client.post(f'/fos/{leg_id}/release', json={'cached_only': True}).get_json()
            self.assertEqual(cached['loadplan_pdf_b64'], body['loadplan_pdf_b64'])
            self.assertEqual(fetch.call_count, 1)
            html = client.get(f'/fos/{leg_id}').get_data(as_text=True)
            self.assertIn('data-release-field="loadplan_pdf_b64" style=""', html)
            self.assertEqual(client.post(f'/fos/{leg_id}/release', json={'user_id': 'test', 'force': True}).status_code, 200)
            self.assertEqual(fetch.call_count, 2)

    def test_md11_release_shares_loadplan_cg_and_reference_speeds(self):
        from masterlog_core import extract_runway_data
        from write_tps_section import write_takeoff_performance_string

        root = ET.fromstring(fixture('MD11'))
        ET.SubElement(root.find('params'), 'time_generated').text = 'fixture'
        ET.SubElement(root.find('general'), 'release').text = '1'
        ET.SubElement(ET.SubElement(root, 'fetch'), 'userid').text = '123'
        ET.SubElement(ET.SubElement(root, 'times'), 'sched_out').text = str(
            int(datetime(2026, 10, 3, 12, tzinfo=timezone.utc).timestamp()))
        ET.SubElement(root.find('origin'), 'plan_rwy').text = '08'
        ET.SubElement(root.find('origin'), 'iata_code').text = 'PHX'
        for key, value in dict(est_tow=551156, est_zfw=401156, max_tow_struct=630500).items():
            ET.SubElement(root.find('weights'), key).text = str(value)
        root.find('weights/cargo').text = '147456'
        root.find('fuel/plan_ramp').text = '151000'
        root.find('fuel/plan_takeoff').text = '150000'
        takeoff = ET.SubElement(ET.SubElement(root, 'tlr'), 'takeoff')
        takeoff.append(ET.fromstring('<conditions><airport_icao>KPHX</airport_icao>'
            '<temperature>20</temperature><altimeter>29.92</altimeter></conditions>'))
        for identifier, flaps, v2 in (('08', '15', 175), ('07L', '15', 178), ('07R', '28', 170)):
            runway = ET.SubElement(takeoff, 'runway')
            for key, value in dict(identifier=identifier, length=12000, elevation=1135,
                    flap_setting=flaps, max_weight=600000, limit_code='S',
                    bleed_setting='ON', thrust_setting='FLEX', flex_temperature=40,
                    speeds_v1=160, speeds_vr=169, speeds_v2=v2).items():
                ET.SubElement(runway, key).text = str(value)
        response = Response()
        response.content = ET.tostring(root)

        client = server.app.test_client()
        client.get('/login')
        with client.session_transaction() as session:
            client.environ_base['HTTP_X_CSRF_TOKEN'] = session['csrf_token']
        client.post('/register', data={'username': 'md11tester', 'password': 'password123'})
        leg = client.post('/generate', json=dict(flight_number='101', origin='KPHX',
            destination='KLAX', dep_date='10/03/26', fleet_type='MD11')).get_json()
        url = f"/fos/{leg['id']}"

        def render_tps(generator, user_id, *args, **kwargs):
            xml = ET.fromstring(generator.fetch_simbrief_data(user_id))
            rows, info, anti_ice, lines = extract_runway_data(xml)
            text = write_takeoff_performance_string(info, rows, anti_ice, lines,
                icao_code='MD11', xml_root=xml)
            with tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / 'tps.pdf'
                generator.save_as_pdf(str(path), text)
                return b'%PDF-release', path.read_bytes(), 'GTI101-RLS.pdf'

        with (
            patch.object(server, '_ofp_is_this_leg', return_value=(True, '')),
            patch.object(server, '_ofp_time_generated', return_value='fixture'),
            patch.object(server.release_engine, 'extract_named_pages', return_value={}),
            patch.object(server.release_engine, '_generate_with', side_effect=render_tps),
            patch.object(loadplan_engine.requests, 'get', return_value=response),
            patch.object(loadplan, 'parse_simbrief', wraps=loadplan.parse_simbrief) as parser,
        ):
            generated = client.post(f'{url}/release', json={'user_id': 'test'})
        self.assertEqual(generated.status_code, 200, generated.get_json())
        parser.assert_called_once()
        release = generated.get_json()
        plan_page = PdfReader(io.BytesIO(base64.b64decode(release['loadplan_pdf_b64']))).pages[0]
        cg = re.search(r'TOW MAC\s+([\d.]+)\s*%', plan_page.extract_text())[1]
        self.assertRegex(release['master_tps_text'], rf'TOW CG\s+{re.escape(cg)}')
        self.assertRegex(release['master_tps_text'], r'VFR/15\s+188\s+VSR 238\s+VCL 268')
        self.assertRegex(release['master_tps_text'], r'VFR/28\s+180')

        packet = client.get(f'{url}/decs-packet?format=json').get_json()
        data = packet['takeoffData']
        self.assertEqual(data['balance']['plannedTakeoffCgPercentMac'], float(cg))
        zfw_cg = re.search(r'ZFW MAC\s+([\d.]+)\s*%', plan_page.extract_text())[1]
        self.assertEqual(data['balance']['plannedZeroFuelCgPercentMac'], float(zfw_cg))
        self.assertEqual(data['balance']['cgTarget']['basis'], 'ZFW')
        self.assertEqual(data['balance']['cgTarget']['value'], float(zfw_cg))
        with server.app.app_context():
            row = server.db.session.get(server.Leg, leg['id'])
            row.data = {**row.data, 'aircraft_auth': {
                'token_hash': hashlib.sha256(b'md11-test-device').hexdigest()}}
            server.db.session.commit()
        device = client.get(f"/api/aircraft/{leg['id']}",
                            headers={'Authorization': 'Bearer md11-test-device'})
        self.assertEqual(device.status_code, 200)
        self.assertEqual(device.json['loadPacket']['aim_cg'],
                         {'basis': 'ZFW', 'unit': 'percent_mac', 'value': float(zfw_cg),
                          'range': {'min': 9.0, 'max': 35.0}})
        self.assertIsNone(device.json['loadError'])
        self.assertIn('actual', device.json['loadPacket']['wbd_load'])
        self.assertEqual(device.json['takeoffData'], data)
        self.assertEqual(data['supplementalSpeeds'], {
            'vfrByFlap': [{'flaps': '15', 'vfr': 188}, {'flaps': '28', 'vfr': 180}],
            'vsr': 238, 'vcl': 268,
        })
        configs = [config for runway in data['runways'] for config in runway['configurations']
                   if config['status'] == 'AVAILABLE']
        self.assertTrue(configs)
        for config in configs:
            self.assertEqual(config['takeoffCgPercentMac'], float(cg))
            self.assertEqual(config['vfr'], {'15': 188, '28': 180}[config['flaps']])
            self.assertEqual((config['vsr'], config['vcl']), (238, 268))
        self.assertEqual(packet['fmcUplink']['takeoffReference'], data)
        xml = ET.fromstring(client.get(f'{url}/decs-packet').data)
        self.assertEqual(xml.findtext('takeoffData/supplementalSpeeds/vfrByFlap/item/vfr'), '188')
        self.assertEqual(xml.findtext('takeoffData/balance/plannedTakeoffCgPercentMac'), cg)
        incomplete = ET.fromstring('<OFP><aircraft><icaocode>MD11</icaocode></aircraft></OFP>')
        self.assertEqual(xml.findtext('takeoffData/balance/cgTarget/basis'), 'ZFW')
        self.assertEqual(float(xml.findtext('takeoffData/balance/cgTarget/value')), float(zfw_cg))
        self.assertEqual(loadplan_engine.md11_balance(incomplete), {})


if __name__ == '__main__':
    unittest.main()
