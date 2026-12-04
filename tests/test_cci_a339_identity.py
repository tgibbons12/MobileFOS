import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from write_tps_section import write_takeoff_performance_string


class A339IdentityTests(unittest.TestCase):
    def render(self, basetype, engine='', temp='20', altitude='0'):
        root = ET.fromstring(f'''<OFP><aircraft><icaocode>A333</icaocode>
        <basetype>{basetype}</basetype></aircraft><general><flight_number>123</flight_number></general>
        <times><sched_out>1792837200</sched_out></times>
        <origin><icao_code>KLAX</icao_code><iata_code>LAX</iata_code></origin>
        <destination><icao_code>KJFK</icao_code></destination>
        <weights><max_tow_struct>550000</max_tow_struct><max_ldw>450000</max_ldw></weights>
        <fuel><enroute_burn>50000</enroute_burn></fuel></OFP>''')
        row = dict(id='25R', airport='KLAX', icao='A333', aircraft='A333', engine='',
            engine_designation=engine, qnh='29.92', elevation=altitude, temp=temp,
            est_tow=350000, est_zfw=300000, fuel=50000, taxi_fuel=500,
            surface_condition='DRY', max_weight=550000, flaps='2', length=12000,
            HD='0', flight_number='123', fin='123', dte_time='24/1800Z',
            v1='130', vr='135', v2='140', flex='55', limit_code='S')
        with patch('write_tps_section.load_full_runway_index', return_value={}):
            return write_takeoff_performance_string({}, [row], False,
                ['25R 2 ON 130 135 140 TO 55'], icao_code='A333', xml_root=root)

    def test_explicit_neo_base_prints_cg_and_n1(self):
        text = self.render('A339')
        self.assertNotEqual(text, 'ERR')
        self.assertIn('ZFW CG', text)
        self.assertIn('TOW CG', text)
        self.assertRegex(text, r'APU OFF\s+\d+\.\d')
        self.assertNotIn('XX.X', next(line for line in text.splitlines() if '350.0' in line))

    def test_ceo_not_assigned_trent7000(self):
        self.assertNotRegex(self.render('A333'), r'APU OFF\s+\d+\.\d')

    def test_user_condition_stale_ge_profile(self):
        from SPEEDOTHER import get_takeoff_thrust
        text = self.render('A339', engine='CF6-80E1A4', temp='14', altitude='711')
        expected = get_takeoff_thrust('A339','TRENT7000-72',14,711)['value']
        reduced = get_takeoff_thrust('A339','TRENT7000-72',14,711,assumed_temp=55)['value']
        self.assertRegex(text, rf'APU OFF\s+{expected:.1f}')
        self.assertIn(f'{reduced:.1f}',text)
        self.assertIn('N/U',text)
        self.assertRegex(text, r'137\s+167\s+202')
