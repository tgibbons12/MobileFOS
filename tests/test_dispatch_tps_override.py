"""Exercise the release POST, TPS PDF, and release-bound DECS PACKET together."""
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import test_mot_ffd as fixture
from dispatch_tps_override import OverrideError, parse, using_override
from takeoff_payload import collecting, takeoff_data
from write_tps_section import write_takeoff_performance_string

server = fixture.server

PASTE = """TAKEOFF PERFORMANCE
N326PJ B737 MAX 8 LEAP-1B28

RUNWAY AND WEATHER:
   APT    KDCA/DCA     WIND     160/07
   RWY       19/+0     HW/XW      6/ 3
   TORA       6869     OAT          15
   HDG         147     QNH       29.78
   ELEV         14     RWY COND    DRY

INPUTS:
   WEIGHT    162.8     FLAPS        15
   THRUST       TO     BLEEDS     AUTO
   FLEX/ATM   NONE     A/ICE      AUTO

OUTPUTS:
   FLAPS        15     V1          136
   THRUST       TO     VR          137
   SEL TEMP   NONE     V2          147

   RWY LIM   175.3     BLEEDS       ON
   LIM CODE  FIELD     A/ICE       OFF

   STOP MARGIN 923     VREF40      145

MESSAGES:
NONE
"""

OFP = """<OFP>
    <params><time_generated>123</time_generated><units>lbs</units></params>
    <fetch><userid>1234</userid></fetch>
    <general><flight_number>101</flight_number><release>2</release><route>DCT TEST</route></general>
    <aircraft><icaocode>B38M</icaocode><name>B737 MAX 8</name><reg>N326PJ</reg></aircraft>
    <origin><icao_code>KDCA</icao_code><plan_rwy>19</plan_rwy></origin>
    <destination><icao_code>KLAX</icao_code></destination>
    <times><sched_out>1794398400</sched_out></times>
    <weights><max_tow_struct>181200</max_tow_struct><max_ldw>165000</max_ldw>
        <cargo>1000</cargo><pax_count>80</pax_count><pax_weight>180</pax_weight>
        <est_zfw>130400</est_zfw><est_tow>162800</est_tow><est_ldw>150000</est_ldw></weights>
    <fuel><enroute_burn>12800</enroute_burn><plan_ramp>32900</plan_ramp></fuel>
</OFP>"""


def generate_fixture(_user_id, output_path, ofp=OFP):
    root = ET.fromstring(ofp)
    runway = root.findtext('origin/plan_rwy')
    base = dict(id=runway, airport=root.findtext('origin/icao_code'), icao='B38M', aircraft='B737 MAX 8',
                engine='LEAP-1B28', qnh='29.78', elevation=14, temp=15,
                est_tow=int(root.findtext('weights/est_tow')), est_zfw=130400, fuel=32400, taxi_fuel=500,
                surface_condition='DRY', max_weight=174000, flaps='5', length=6869,
                HD='0', flight_number='101', fin='326', dte_time='11/1200Z',
                v1='143', vr='145', v2='149', flex='50', limit_code='F', thr='TO')
    runways = [base, dict(base, id='01', max_weight=163400)]
    lines = [f'{runway} 5 ON 143 145 149 TO 50', '01 5 ON 143 145 149 TO 50']
    if base['airport'] == 'KSDF':
        base.update(length=8578)
    if base['airport'] == 'KPHX':
        base.update(qnh='30.01', elevation=1135, temp=19, length=11489)
        runways = [base, dict(base, id='07R', thr='D-TO1'), dict(base, id='25L', thr='D-TO')]
        lines = [lines[0], '07R 5 ON 142 142 151 D-TO1 48', '25L 5 ON 142 142 151 D-TO 49']
    text = write_takeoff_performance_string({}, runways, False, lines, icao_code=root.findtext('aircraft/icaocode'), xml_root=root)
    directory = Path(output_path).parent
    server.release_engine.MASTERLOG.save_as_pdf(str(directory / 'test-RLS.pdf'), 'RELEASE FIXTURE\n')
    server.release_engine.MASTERLOG.save_as_pdf(str(directory / 'test-WB.pdf'), text)
    return text


PHX_PASTE = """TAKEOFF PERFORMANCE
N326PJ B737 MAX 8 LEAP-1B28

RUNWAY AND WEATHER:
   APT    KPHX/PHX     WIND     000/00
   RWY       08/+0     HW/XW      0/ 0
   TORA      11489     OAT          19
   HDG          78     QNH       30.01
   ELEV       1135     RWY COND    DRY

INPUTS:
   WEIGHT    143.5     FLAPS         1
   THRUST      TO2     BLEEDS     AUTO
   FLEX/ATM   AUTO     A/ICE      AUTO

OUTPUTS:
   FLAPS         1     V1          142
   THRUST    D-TO2     VR          142
   SEL TEMP     41     V2          151

   RWY LIM   163.9     BLEEDS       ON
   LIM CODE  CLIMB     A/ICE       OFF

   STOP MARGN 3002     VREF40      137

MESSAGES:
NONE
"""


class SimBriefCalculatorPasteTest(unittest.TestCase):
    def test_sdf_taxiway_d_uses_17lx(self):
        paste = PASTE.replace('KDCA/DCA', 'KSDF/SDF').replace('19/+0', '17L/D').replace('6869', '8389')
        ofp = OFP.replace('KDCA', 'KSDF').replace('<plan_rwy>19', '<plan_rwy>17L').replace('B38M', 'MD11')
        selected = server._takeoff_paste(paste.replace('17L/D', '17L/+0'), 'KSDF', '17L', 'D')
        for scenario in (parse(paste), parse(paste.replace('17L/D', '17L/-200')), selected):
            raw = {}
            with TemporaryDirectory() as tmp, collecting(raw), using_override(scenario):
                result = generate_fixture('test', Path(tmp) / 'placeholder.pdf', ofp)
            self.assertRegex(result, r'(?m)^17LX\s+15\s+ON\s+136 137 147')
            self.assertRegex(result, r'(?m)^17L\s+0?5\s+ON')
            self.assertIn('17LX CALCULATED FROM TXWY D.', result)
            row = next(row for row in raw['runways'] if row['identifier'] == '17LX')
            self.assertEqual(row['tps_values']['dispatch_intersection'], 'D')
            self.assertEqual(row['tps_values']['dispatch_override']['tora_ft'], 8389)
            raw.update(release_id='test', revision=1)
            packet = takeoff_data({'takeoff_performance': raw}, {}, {'token': 'test', 'revision': 1})
            self.assertTrue(any(row['runway'] == '17L' and row['intersection'] == 'D'
                                and row['availableTakeoffRunFt'] == 8389
                                for row in packet['runways']))

    def test_sfp_full_thrust_within_2000_lb_selects_bump(self):
        paste = PASTE.replace('MESSAGES:\nNONE', 'MESSAGES:\nSOLUTION PROVIDED WITH BLEEDS OFF\n'
                              'SPEEDS INCREASED TO IMPROVE CLIMB LIM')
        paste = paste.replace('BLEEDS       ON', 'BLEEDS      OFF')
        paste = paste.replace('175.3', '164.8')
        scenario = parse(paste)
        self.assertEqual(scenario, parse(paste.split('MESSAGES:')[0] + 'MESSAGES: NONE'))
        ofp = OFP.replace('B38M', 'B738').replace('B737 MAX 8', 'B737-800 SFP')
        raw = {}
        with (TemporaryDirectory() as tmp, collecting(raw), using_override(scenario),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            text = generate_fixture('test', Path(tmp) / 'placeholder.pdf', ofp)
        self.assertIn('27K BUMP', text)
        self.assertRegex(text, r'(?m)^19\s+15\s+OFF\s+136 137 147\s+[0-9.]+\s+MAX-IMP')
        row = next(row for row in raw['runways'] if row['identifier'] == '19')
        self.assertEqual(row['tps_values']['thrust_rating_k'], 27)
        self.assertEqual(row['tps_values']['thrust_mode'], 'BUMP')

    def test_757_paste_recovers_engine_and_epr(self):
        paste = (PASTE.replace('B737 MAX 8 LEAP-1B28', 'B757-300 PW2040')
                 .replace('LIM CODE  FIELD', 'LIM CODE  CLB')
                 .replace('VREF40      145', 'VREF40      145   EPR 1.43'))
        ofp = OFP.replace('B38M', 'B753')
        with (TemporaryDirectory() as tmp, using_override(parse(paste)),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            text = generate_fixture('test', Path(tmp) / 'placeholder.pdf', ofp)
        self.assertRegex(text, r'(?m)^19.* 1\.43\s+MAX-WT\s+175\.3C')

    def test_full_thrust_override_prints_at_and_compact_n1(self):
        with (TemporaryDirectory() as tmp, using_override(parse(PASTE)),
              patch('write_tps_section.get_speed_other', return_value={'n1': 88.0, 'n1_pack_off': 88.7}),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            text = generate_fixture('test', Path(tmp) / 'placeholder.pdf')
        self.assertRegex(text, r'(?m)^19\s+15\s+ON\s+136 137 147\s+88\s+MAX-WT')
        self.assertRegex(text, r'(?m)^BLD ON\s+88\s')
        self.assertIn('BLD OFF  88.7', text)
        with (TemporaryDirectory() as tmp, using_override(parse(PASTE.replace('KDCA/DCA', 'KSNA/SNA'))),
              patch('write_tps_section.get_speed_other', return_value={'n1': 88.0, 'n1_pack_off': 88.7}),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            text = generate_fixture('test', Path(tmp) / 'placeholder.pdf', OFP.replace('KDCA', 'KSNA'))
        self.assertRegex(text, r'(?m)^19\s+15\s+ON\s+136 137 147\s+88\s+MAX-SPCL')

    def test_phoenix_result_with_abbreviated_stop_margin(self):
        paste = PHX_PASTE
        result = parse(paste)
        self.assertEqual((result['airport'], result['runway']), ('KPHX', '08'))
        self.assertEqual((result['thrust'], result['assumed_temp_c']), ('D-TO2', 41))
        self.assertEqual((result['v1'], result['vr'], result['v2']), (142, 142, 151))
        self.assertEqual((result['stop_margin_ft'], result['vref40']), (3002, 137))
        self.assertEqual(parse(paste.replace('STOP MARGN', 'STOP MARGIN')), result)
        compact = '\r\n'.join(' '.join(line.split()) for line in paste.splitlines())
        self.assertEqual(parse(compact), result)
        variant = (compact.replace('TAKEOFF PERFORMANCE', 'takeoff performance:')
                   .replace('INPUTS:', 'inputs').replace('OUTPUTS:', 'outputs :')
                   .replace('APT KPHX/PHX', 'APT:KPHX / PHX')
                   .replace('SEL TEMP 41', 'SELECTED\tTEMP=41')
                   .replace('STOP MARGN 3002', 'STOP MARG: 3002')
                   .replace('MESSAGES:\r\nNONE', 'messages: none'))
        self.assertEqual(parse(variant), result)
        optional_omitted = parse(re.sub(r'^.*STOP MARGN.*\n', '', paste, flags=re.M))
        self.assertIsNone(optional_omitted['stop_margin_ft'])
        self.assertIsNone(optional_omitted['vref40'])
        with self.assertRaisesRegex(OverrideError, 'missing V2'):
            parse(paste.replace('V2          151', ''))
        self.assertIsNone(parse(paste.replace('STOP MARGN 3002', 'STOP MARGN N/A'))['stop_margin_ft'])
        self.assertEqual(parse(paste.replace('STOP MARGN 3002', 'STOP MARGN 3,002 FT'))['stop_margin_ft'], 3002)
        with self.assertRaisesRegex(OverrideError, 'more than one STOP MARGIN'):
            parse(paste.replace('VREF40      137', 'STOP MARGIN  3002'))
        with self.assertRaisesRegex(OverrideError, 'Review the calculator messages'):
            parse(paste.replace('MESSAGES:\nNONE', 'MESSAGES: WARNING'))

    def test_phoenix_landing_limit_caps_the_override(self):
        ofp = (OFP.replace('KDCA', 'KPHX').replace('<plan_rwy>19', '<plan_rwy>08')
               .replace('<est_tow>162800', '<est_tow>143500')
               .replace('<max_ldw>165000', '<max_ldw>147500')
               .replace('<est_ldw>150000', '<est_ldw>143500'))
        raw = {}
        with (TemporaryDirectory() as tmp, collecting(raw), using_override(parse(PHX_PASTE)),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            text = generate_fixture('test', Path(tmp) / 'placeholder.pdf', ofp)
        self.assertIn('TO2 DRY ***', text)
        self.assertNotIn('MTOW   RATE', text)
        self.assertRegex(text, r'(?m)^08\s+01\s+ON\s+142 142 151\s+88\.9\s+41C\s+160\.3L *$')
        self.assertRegex(text, r'(?m)^07R\s+.*\s89\.2\s+40C\s+160\.3L *$')
        self.assertRegex(text, r'(?m)^25L\s+.*RQST NEW TPS')
        farther = ofp.replace('<est_ldw>143500', '<est_ldw>143499')
        with (TemporaryDirectory() as tmp, using_override(parse(PHX_PASTE)),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            outside = generate_fixture('test', Path(tmp) / 'placeholder.pdf', farther)
        self.assertRegex(outside, r'(?m)^08\s+01\s+ON.*163\.9C *$')

        raw.update(release_id='test', revision=1)
        packet = takeoff_data({'takeoff_performance': raw}, {}, {'token': 'test', 'revision': 1})
        runway = next(row for row in packet['runways'] if row['runway'] == '08' and row['configurations'])
        config, = runway['configurations']
        self.assertEqual((config['maximumTakeoffWeightLb'], config['limitCode']), (160300, 'LANDING'))
        self.assertEqual((config['calculatorRunwayLimitLb'], config['calculatorLimitCode']), (163900, 'CLIMB'))
        rows = {row['runway']: row['configurations'][0]
                for row in packet['runways'] if row['configurations']}
        self.assertEqual((rows['07R']['thrustRatingK'], rows['07R']['n1'], rows['07R']['assumedTempC']),
                         (22, 89.2, 40))
        self.assertEqual(rows['25L']['status'], 'UNAVAILABLE')


class CalculatedPasteThrustTest(unittest.TestCase):
    def test_a32f_and_md11_recalculate_n1_for_pasted_configuration(self):
        for code, engine in [('A320', 'CFM56-5B4'), ('MD11', 'CF6-80C2D1F')]:
            with self.subTest(aircraft=code):
                ofp = OFP.replace('B38M', code).replace('B737 MAX 8', code).replace('<reg>', '<engines>'+engine+'</engines><reg>')
                raw = {}
                with (TemporaryDirectory() as tmp, collecting(raw), using_override(parse(PASTE)),
                      patch('write_tps_section.get_tps_thrust',return_value={'param':'N1','value':94.2}),
                      patch('write_tps_section.load_full_runway_index',return_value={})):
                    text = generate_fixture('test', Path(tmp)/'placeholder.pdf', ofp)
                row = next(row for row in raw['runways'] if row['identifier']=='19')
                self.assertEqual(float(row['thrust']),94.2)
                self.assertRegex(text,r'(?m)^19.*94\.2')
                raw.update(release_id='test',revision=1)
                packet=takeoff_data({'takeoff_performance':raw},{},{'token':'test','revision':1})
                runway=next(r for r in packet['runways'] if r['runway']=='19' and r['configurations'])
                self.assertEqual(runway['configurations'][0]['n1'],94.2)

    def test_real_a32f_md11_tables_retain_n1_without_n1_in_paste(self):
        from thrust_fallback import get_tps_thrust
        for code, engine, expected in [('A319','CFM56-5B7',91.2),('A320','CFM56-5B4',91.4),('A321','CFM56-5B3',97.3),('MD11','CF6-80C2D1F',107.1)]:
            with self.subTest(aircraft=code):
                ofp=OFP.replace('B38M',code).replace('B737 MAX 8',code).replace('<reg>','<engines>'+engine+'</engines><reg>')
                raw={}
                with (TemporaryDirectory() as tmp, collecting(raw), using_override(parse(PASTE)),
                      patch('write_tps_section.load_full_runway_index',return_value={})):
                    text=generate_fixture('test',Path(tmp)/'placeholder.pdf',ofp)
                row=next(row for row in raw['runways'] if row['identifier']=='19')
                self.assertEqual(row['thrust'],str(expected)+('*' if code=='MD11' else ''))
                self.assertIn(str(expected),text)


class DispatchTPSOverrideTest(unittest.TestCase):
    def setUp(self):
        fixture.FirstFFD.setUp(self)
        leg_id = self.ids[1, 0]
        with server.app.app_context():
            row = server.db.session.get(server.Leg, leg_id)
            row.dep_date = '11/11/26'
            row.data = {**row.data, 'origin': 'KDCA', 'destination': 'KLAX',
                        'dep_date': row.dep_date, 'fleet_type': 'B38M'}
            server.db.session.get(server.User, self.user).default_simbrief_user = 'test'
            server.db.session.commit()
        self.release_url = f'/fos/{leg_id}/release'
        self.packet_url = f'/fos/{leg_id}/decs-packet'

    def test_preview_lists_intersections_and_checks_departure(self):
        url = self.release_url.removesuffix('/release') + '/takeoff-preview'
        response = self.client.post(url, json={'text': PASTE})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['scenario']['v2'], 147)
        self.assertIn(dict(runway='19', taxiway='S', tora_ft=6335), response.json['intersections'])
        response = self.client.post(url, json={'text': PASTE.replace('KDCA/DCA', 'KSNA/SNA')})
        self.assertEqual(response.status_code, 422)
        self.assertIn('KDCA', response.json['error'])
        self.assertTrue(response.json['intersections'])

    def test_selected_intersection_primes_tora_only_paste(self):
        url = self.release_url.removesuffix('/release') + '/takeoff-preview'
        paste = PASTE.replace('6869', '6335')
        fields = dict(text=paste, runway='19', taxiway='S')
        data = self.client.post(url, json=fields).json
        self.assertIn('19', data['runways'])
        self.assertEqual(data['scenario']['intersection_identifier'], '19X')
        self.assertEqual(data['scenario']['taxiway'], 'S')
        for mismatch in (dict(runway='01'), dict(taxiway='N'), dict(text=PASTE)):
            self.assertEqual(self.client.post(url, json={**fields, **mismatch}).status_code, 422)
        response = self.client.post(self.release_url, json=dict(
            dispatch_tps_override=paste, dispatch_tps_runway='01', dispatch_tps_taxiway='S'))
        self.assertEqual(response.status_code, 422)
        self.assertIn('selected runway', response.json['error'])

    def test_standalone_creation_and_dispatch_keep_the_same_leg(self):
        fields = dict(origin='DCA', destination='KLAX', flight_number='101',
                      airline='AA', fleet_type='B38M', tail_number='N326PJ',
                      dep_date='2026-11-11', sched_out='07:30', route='dct test')
        url = '/flights/standalone'
        self.assertEqual(self.client.post(url, json=dict(fields, dep_date='2026-02-31')).status_code, 400)
        response = self.client.post(url, json=fields)
        self.assertEqual(response.status_code, 201, response.json)
        leg_id = response.json['id']
        self.assertNotEqual(leg_id, self.ids[1, 0])
        self.assertEqual(self.client.post(url, json=fields).json['id'], leg_id)
        page = self.client.get(response.json['fos_url'] + '?view=release').get_data(as_text=True)
        self.assertIn('const LEG_DISPATCH_AIRLINE = "AAL";', page)
        self.assertIn('const LEG_DEP_DATE = "11/11/26";', page)
        self.assertIn('const LEG_ROUTE = "DCT TEST";', page)
        dispatched = dict(origin='KDCA', destination='KLAX', flight_number='101',
                          dep_date='11/11/26', airline_icao='AAL', fleet_type='B38M')
        with patch.object(server.simbrief_ofp, 'fetch_ofp_leg_fields', return_value=dispatched):
            imported = self.client.post('/generate', json=dict(simbrief_user='test', carry_gates_from=leg_id))
        self.assertEqual(imported.json['id'], leg_id)
        with server.app.app_context():
            row = server.db.session.get(server.Leg, leg_id)
            self.assertFalse(row.data.get('seq'))
            self.assertEqual(row.data['sched_out'], '07:30')

    def test_pdf_packet_and_cached_release(self):
        source = SimpleNamespace(content=OFP.encode(), text=OFP, raise_for_status=lambda: None)
        generator = SimpleNamespace(generate_enhanced_howgozit=generate_fixture)
        with (patch.object(server.release_engine, 'load_format', return_value=generator),
              patch.object(server.requests, 'get', return_value=source),
              patch.object(server, '_ofp_time_generated', return_value='123'),
              patch('write_tps_section.load_full_runway_index', return_value={})):
            server._ofp_fetch_cache.pop('test', None)
            self.addCleanup(server._ofp_fetch_cache.pop, 'test', None)
            summary = self.client.get(self.release_url + '-summary')
            self.assertEqual(summary.json, dict(route='DCT TEST', planned_zfw_lbs='130,400',
                                                planned_tow_lbs='162,800', planned_ldw_lbs='150,000'))
            normal = self.client.post(self.release_url, json={})
            self.assertEqual(normal.status_code, 200, normal.json.get('error'))
            download_url = self.release_url + '/download/wb'
            self.assertEqual(self.client.get(download_url).status_code, 403)
            with server.app.app_context():
                leg = server.db.session.get(server.Leg, self.ids[1, 0])
                leg.data = {**leg.data, 'fit_for_duty': True}
                server.db.session.commit()
            download = self.client.get(download_url)
            self.assertEqual(download.mimetype, 'application/pdf')
            self.assertEqual(download.headers['Content-Disposition'], 'attachment; filename=test-WB.pdf')
            self.assertTrue(download.data.startswith(b'%PDF-'))
            self.assertEqual(self.client.get(self.release_url + '/download/txt').status_code, 404)
            original = self.client.get(self.packet_url + '?format=json').json
            paste = PASTE.replace('THRUST       TO     VR', 'THRUST     D-TO     VR').replace('SEL TEMP   NONE', 'SEL TEMP     33')
            override = self.client.post(self.release_url, json={'dispatch_tps_override': paste})
            self.assertEqual(override.status_code, 200, override.json.get('error'))
            self.assertIn('136 137 147', override.json['master_tps_text'])
            self.assertIn('175.3T', override.json['master_tps_text'])
            self.assertRegex(override.json['master_tps_text'], r'19\s+15\s+ON\s+136 137 147\s+97\.1\s+33C')
            self.assertRegex(override.json['master_tps_text'], r'15C\s+162\.8\s+163\.4')
            self.assertNotIn('DISPATCH TPS OVERRIDE', override.json['master_tps_text'])
            packet = self.client.get(self.packet_url + '?format=json').json
            rows = {r['runway']: r for r in packet['takeoffData']['runways'] if r['configurations']}
            original_rows = {r['runway']: r for r in original['takeoffData']['runways'] if r['configurations']}
            self.assertEqual(rows['01'], original_rows['01'])
            self.assertEqual(packet['plannedFuelLbs'], original['plannedFuelLbs'])
            config, = rows['19']['configurations']
            self.assertEqual((config['flaps'], config['v1'], config['vr'], config['v2']), ('15', 136, 137, 147))
            self.assertEqual((config['performanceWeightLb'], config['maximumTakeoffWeightLb']), (162800, 175300))
            self.assertEqual((config['engineBleeds'], config['engineAntiIce'], config['source']),
                             ('ON', 'OFF', 'SimBrief Calculator'))
            self.assertEqual(config['n1'], 97.1)
            self.assertEqual(config['assumedTempC'], 33)
            for key in ('thrustReductionAltitudeFtMsl', 'accelerationAltitudeFtMsl',
                        'engineOutAccelerationAltitudeFtMsl'):
                self.assertEqual(config[key], 1514)
            xml = ET.fromstring(self.client.get(self.packet_url).data)
            self.assertIn('SimBrief Calculator', xml.findall('.//configuration/source')[0].text)
            for bad in ('incomplete', PASTE.replace('19/+0', '20/+0')):
                rejected = self.client.post(self.release_url, json={'dispatch_tps_override': bad})
                self.assertEqual(rejected.status_code, 422)
            cached = self.client.post(self.release_url, json={'cached_only': True})
            self.assertEqual(cached.json['wb_pdf_b64'], override.json['wb_pdf_b64'])
            rebuilt = self.client.post(self.release_url, json={'force': True})
            self.assertEqual(rebuilt.status_code, 200, rebuilt.json.get('error'))
            self.assertNotIn('DISPATCH TPS OVERRIDE', rebuilt.json['master_tps_text'])
