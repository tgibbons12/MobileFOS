"""User's LAX A321 conditions and weight/target integration regressions."""
import copy
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from SPEEDOTHER import get_speed_other
from write_tps_section import write_takeoff_performance_string
from aim_cg import target_from_ofp


class RequestedTpsFixTests(unittest.TestCase):
    def render(self, other_limit=203800, landing_limit=190000, code='S', flex='38',
               other_flap='2', cg_percent=None, zfw_cg_percent=None, primary='25R'):
        root = ET.fromstring(f'''<OFP>
          <aircraft><icaocode>A321</icaocode></aircraft>
          <general><flight_number>1746</flight_number></general>
          <times><sched_out>1792087200</sched_out></times>
          <origin><icao_code>KLAX</icao_code><iata_code>LAX</iata_code><plan_rwy>{primary}</plan_rwy></origin>
          <destination><icao_code>KJFK</icao_code></destination>
          <weights><max_tow_struct>205000</max_tow_struct>
          <max_ldw>{landing_limit}</max_ldw></weights>
          <fuel><enroute_burn>10000</enroute_burn></fuel>
        </OFP>''')
        base = dict(id='25R', airport='KLAX', icao='A321',
            aircraft='A321', engine='-5B3/P', engine_designation='CFM56-5B3/P',
            qnh='29.92', elevation='59', temp='31', est_tow=199000,
            est_zfw=155000, fuel=44000, taxi_fuel=500, surface_condition='DRY',
            max_weight=205000, flaps='2', length=12000, HD='0',
            flight_number='1746', fin='1705', dte_time='15/1800Z',
            v1='157', vr='162', v2='162', flex=flex, limit_code=code)
        rows = [base, dict(base, id='24L', max_weight=other_limit, flaps=other_flap)]
        with patch('write_tps_section.load_full_runway_index', return_value={}):
            text = write_takeoff_performance_string({}, copy.deepcopy(rows), False,
                [f'25R 2 ON 157 162 162 TO {flex}', f'24L {other_flap} ON 157 162 162 TO {flex}'],
                icao_code='A321', xml_root=root, cg_percent=cg_percent,
                zfw_cg_percent=zfw_cg_percent)
        self.assertNotEqual(text, 'ERR')
        return text, root

    def test_landing_limit_and_aim_packet(self):
        text, root = self.render()
        self.assertIn('200.0L', text)
        balance = target_from_ofp(root)['cci_planned_balance']
        self.assertNotIn('AIM TOW CG', text)
        self.assertNotIn('TARGET ONLY', text)
        self.assertIn(str(balance['tow_cg_percent_mac']), text)
        self.assertIn(balance['stab'], text)
        self.assertIn('96.9', text)
        self.assertRegex(text, r'APU OFF\s+99\.3')
        self.assertRegex(text, r'APU ON\s+100\.2')
        lines = text.splitlines()
        header = next(i for i,s in enumerate(lines) if 'TEMP' in s and 'PTOW' in s)
        self.assertLessEqual(float(lines[header+1].split()[2]), 200.0)
        self.assertEqual(float(lines[header+1].split()[4]), balance['zfw_cg_percent_mac'])
        self.assertIn('AIRPORT ANALYSIS DATA', text)
        self.assertIn('CLIMB', text)

    def test_other_runway_does_not_lower_primary_atow(self):
        text, _ = self.render(other_limit=162200, landing_limit=200000)
        lines = text.splitlines()
        header = next(i for i,s in enumerate(lines) if 'TEMP' in s and 'PTOW' in s)
        self.assertEqual(float(lines[header+1].split()[2]), 201.0)
        other = next(line for line in lines if line.startswith('24L ') and 'PTOW EXCEEDS' in line)
        self.assertNotIn('157 162 162', other)

    def test_selected_runway_still_caps_atow_when_not_first(self):
        text, _ = self.render(other_limit=199500, landing_limit=200000, primary='24L')
        lines = text.splitlines()
        header = next(i for i,s in enumerate(lines) if 'TEMP' in s and 'PTOW' in s)
        self.assertEqual(float(lines[header+1].split()[2]), 199.5)

    def test_a_suffix_not_structural(self):
        text, _ = self.render(code='A', landing_limit=210000)
        self.assertIn('205.0A', text)

    def test_improved_forces_toga_apu_on_and_std_na_even_when_l_limited(self):
        with patch('write_tps_section.lookup_aom_speeds') as lookup:
            text, _ = self.render(code='X')
        self.assertIn('MAX-IMP', text)
        self.assertIn('STD', text)
        self.assertIn('N/A', text)
        self.assertFalse(lookup.called)
        row = next(s for s in text.splitlines() if s.startswith('25R ') and 'MAX-IMP' in s)
        self.assertIn('ON', row)
        self.assertIn('100.2', row)
        self.assertIn('200.0L', row)

    def test_five_degree_margin_unchanged_and_l_no_longer_bypasses_it(self):
        text, _ = self.render(flex='35')
        self.assertIn('MAX-TEMP', text)
        self.assertIn('STD', text)
        self.assertNotIn('35C', text)

    def test_normal_speeds_use_ptow_not_atow(self):
        with patch('write_tps_section.lookup_aom_speeds', return_value=None) as lookup:
            self.render()
        self.assertTrue(lookup.called)
        self.assertTrue(all(call.args[3] == 199000 for call in lookup.call_args_list))

    def test_original_a_code_uses_normal_speeds_even_after_l_override(self):
        normal = {'v1': 141, 'vr': 146, 'v2': 149, 'source_page': 9}
        with patch('write_tps_section.lookup_aom_speeds', return_value=normal) as lookup:
            text, _ = self.render(code='A')
        self.assertTrue(lookup.called)
        self.assertIn('200.0L', text)
        self.assertRegex(text, r'25R\s+02\s+OFF\s+\S+\s+141\s+146\s+149')

    def test_original_fld_code_is_the_improved_speed_authority(self):
        with patch('write_tps_section.lookup_aom_speeds') as lookup:
            text, _ = self.render(code='FLD')
        self.assertFalse(lookup.called)
        self.assertIn('MAX-IMP', text)
        self.assertIn('200.0L', text)

    def test_other_flap_retained_when_enforcement_disabled(self):
        text, _ = self.render(other_flap='3')
        self.assertNotIn('FLAP N/A', text)
        self.assertRegex(text, r'24L\s+03\s+')

    def test_retained_enforcement_can_be_enabled(self):
        with patch('write_tps_section.ENFORCE_AIRBUS_PRIMARY_FLAP', True):
            text, _ = self.render(other_flap='3')
        self.assertIn('FLAP N/A', text)

    def test_explicit_cg_overrides_planned_proxy(self):
        text, _ = self.render(cg_percent=27.1, zfw_cg_percent=26.8)
        self.assertIn('27.1', text)
        self.assertIn('26.8', text)

    def test_zfw_override_remains_master(self):
        text, _ = self.render(zfw_cg_percent=26.8)
        self.assertIn('27.1', text)
        self.assertIn('26.8', text)

    def test_a319_115_kege_has_cg_n1_and_forced_toga(self):
        root = ET.fromstring('''<OFP>
          <aircraft><icaocode>A319-115</icaocode><engines>CFM56-5B7/3</engines></aircraft>
          <general><flight_number>319</flight_number></general>
          <times><sched_out>1792141200</sched_out></times>
          <origin><icao_code>KEGE</icao_code><iata_code>EGE</iata_code></origin>
          <destination><icao_code>KDFW</icao_code></destination>
          <weights><max_tow_struct>166400</max_tow_struct><max_ldw>137800</max_ldw></weights>
          <fuel><enroute_burn>12000</enroute_burn></fuel>
        </OFP>''')
        row = dict(id='25', airport='KEGE', icao='A319-115',
            aircraft='A319-115', engine='CFM56-5B7/3',
            engine_designation='CFM56-5B7/3', qnh='29.92', elevation='6540',
            temp='-1', est_tow=145000, est_zfw=125000, fuel=20000,
            taxi_fuel=500, surface_condition='DRY', max_weight=160000,
            flaps='2', length=9000, HD='0', flight_number='319', fin='001',
            dte_time='16/1200Z', v1='130', vr='135', v2='140', flex='45',
            limit_code='A')
        with patch('write_tps_section.load_full_runway_index', return_value={}):
            text = write_takeoff_performance_string({}, [row], False,
                ['25 2 ON 130 135 140 FLEX 45'], icao_code='A319-115',
                xml_root=root)
        self.assertNotEqual(text, 'ERR')
        self.assertIn('ZFW CG', text)
        self.assertIn('TOW CG', text)
        self.assertNotIn('XX.X', text)
        self.assertRegex(text, r'APU OFF\s+\d+\.\d')
        self.assertRegex(text, r'APU ON\s+\d+\.\d')
        self.assertNotRegex(text, r'APU (?:OFF|ON)\s+\d+\.\d\*')
        runway = next(line for line in text.splitlines() if line.startswith('25 '))
        self.assertIn('MAX-SPCL', runway)
        self.assertNotIn('45C', runway)
        self.assertRegex(runway, r'\s\d+\.\d\s')
        self.assertNotRegex(runway, r'\d+\.\d\*')


class MD11TpsSpeedTests(unittest.TestCase):
    def render(self, settings, *, units='lbs', weight=551156):
        root = ET.fromstring(f'''<OFP>
            <aircraft><icaocode>MD11</icaocode></aircraft>
            <params><units>{units}</units></params>
            <origin><icao_code>KLAX</icao_code><iata_code>LAX</iata_code>
                <plan_rwy>25R</plan_rwy></origin>
        </OFP>''')
        runways = [dict(id=runway, airport='KLAX', aircraft='MD11', engine='CF6-80C2D1F',
            qnh='29.92', elevation='59', temp='15', est_tow=weight, est_zfw=200000,
            fuel=80000, taxi_fuel=800, surface_condition='DRY', max_weight=weight + 30000,
            flaps=flap, length=12000, HD='0', flight_number='123', fin='011',
            dte_time='27/1200Z', v1='160', vr='169', v2=str(v2), flex='40', limit_code='S',
            runway_message=message) for runway, flap, v2, message in settings]
        lines = [f'{runway} {flap} ON 160 169 {v2} FLEX 40'
                 for runway, flap, v2, message in settings]
        with patch('write_tps_section.load_full_runway_index', return_value={}):
            return write_takeoff_performance_string({}, runways, False, lines,
                icao_code='MD11', xml_root=root)

    def test_weight_table_and_interpolation(self):
        for aircraft, tonnes, vsr, vcl in (
            ('MD11', 145, 181, 205),
            ('MD-11F', 250, 238, 268),
            ('MD11P', 252, 239, 269),
            ('MD11', 290, 256, 291),
        ):
            with self.subTest(aircraft=aircraft, tonnes=tonnes):
                self.assertEqual(
                    get_speed_other(aircraft, weight=tonnes * 1000 / 0.45359237),
                    {'speed': {'VSR': vsr, 'VCL': vcl}},
                )
        for weight in (None, 300000, 650000, float('nan')):
            self.assertIsNone(get_speed_other('MD11', weight=weight))

    def test_speed_schedule_precedes_runway_table(self):
        for units, weight in (('lbs', 551156), ('kgs', 250000), ('lbs', 300000)):
            with self.subTest(units=units, weight=weight):
                text = self.render([('25R', '15', 175, '')], units=units, weight=weight)
                labels = text.index('VFR')
                self.assertLess(text.index('THRUST / V-SPEED'), labels)
                self.assertLess(labels, text.index('RWY', labels))
                vsr, vcl = ('238', '268') if weight != 300000 else ('XXX', 'XXX')
                self.assertRegex(text, rf'VFR/15 +185 +VSR {vsr} +VCL {vcl}')
                self.assertRegex(text, r'(?m)^25R\s+15\s+ON\s+160\s+169\s+175\s')

    def test_one_vfr_per_flap_uses_highest_v2(self):
        for alternate_v2, expected in ((175, '185'), (178, '188'), (173, '185')):
            with self.subTest(alternate_v2=alternate_v2):
                text = self.render([
                    ('25R', '15', 175, ''), ('24L', '15.0', alternate_v2, ''),
                    ('25L', '28', 170, ''), ('24R', '15', 185, 'FLAP N/A THIS RWY'),
                ])
                entries = [line.strip().split()[:2] for line in text.splitlines()
                           if line.lstrip().startswith('VFR/')]
                self.assertEqual(entries, [['VFR/15', expected], ['VFR/28', '180']])


if __name__ == '__main__':
    unittest.main()
