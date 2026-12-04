import unittest
import xml.etree.ElementTree as ET
from fmc_uplink import build_fmc_uplink, released_fmc_uplink

class FMCUplinkTests(unittest.TestCase):
    def setUp(self):
        self.flight=dict(flight='12',orig='KJFK',dest='KBOS',date='2026-11-03')
        self.release=dict(token='release-test',revision='2')
        self.root=ET.fromstring('''<OFP><params><units>kgs</units><time_generated>123</time_generated></params>
        <general><flight_number>0012</flight_number><release>2</release><route>DCT MERIT DCT</route><initial_altitude>21000</initial_altitude><costindex>0</costindex></general>
        <times><sched_out>1793664000</sched_out></times><origin><icao_code>KJFK</icao_code></origin><destination><icao_code>KBOS</icao_code></destination>
        <weights><est_zfw>50000</est_zfw></weights><fuel><plan_ramp>5000</plan_ramp></fuel>
        <navlog><fix><ident>MERIT</ident><pos_lat>41</pos_lat><pos_long>-73</pos_long><wind_dir>270</wind_dir><wind_spd>40</wind_spd><altitude_feet>21000</altitude_feet></fix>
        <fix><ident>NOCOORD</ident><pos_lat>NaN</pos_lat></fix></navlog>
        <wind_data><level><altitude>10000</altitude><wind_dir>200</wind_dir></level><level><altitude>20000</altitude></level></wind_data></OFP>''')
        # Fixed matching UTC date independent of the host timezone.
        from datetime import datetime, timezone
        self.root.find('times/sched_out').text=str(int(datetime(2026,11,3,tzinfo=timezone.utc).timestamp()))
    def build(self):return build_fmc_uplink(self.root,self.flight,self.release)
    def test_route_units_missing_and_profiles(self):
        v=self.build();self.assertEqual(v['flightNumber'],'12');self.assertAlmostEqual(v['performance']['zeroFuelWeightLbs'],110231.131)
        self.assertEqual(v['performance']['costIndex'],0)
        self.assertIsNone(v['performance']['reservesLbs'])
        self.assertIsNone(v['route']['fixes'][1]['pos_lat'])
        self.assertEqual(len(v['winds']['sourceProfiles']['level']),2)
        self.assertEqual(v['winds']['navlog'][0]['speedKt'],40)
    def test_waypoint_levels_atmosphere_and_airport_weather(self):
        fix = self.root.find('navlog/fix')
        ET.SubElement(fix, 'oat').text = '-42'
        ET.SubElement(fix, 'oat_isa_dev').text = '5'
        ET.SubElement(fix, 'tropopause_feet').text = '36300'
        ET.SubElement(fix, 'shear').text = '0'
        wind = ET.SubElement(fix, 'wind_data')
        for altitude, direction, speed, oat in ((0, 0, 0, 15), (30000, 270, 43, -42)):
            level = ET.SubElement(wind, 'level')
            for key, value in (('altitude', altitude), ('wind_dir', direction),
                               ('wind_spd', speed), ('oat', oat)):
                ET.SubElement(level, key).text = str(value)
        weather = ET.SubElement(self.root, 'weather')
        ET.SubElement(weather, 'orig_metar').text = 'KJFK 031200Z 00000KT 10SM CLR 15/10 A2992'
        ET.SubElement(weather, 'orig_taf').text = 'KJFK TAF SAMPLE'
        alt = ET.SubElement(self.root, 'alternate_navlog')
        ET.SubElement(alt, 'fix').append(ET.fromstring('<ident>ALTFIX</ident>'))
        value = self.build()
        profile = value['winds']['waypointProfiles'][0]
        self.assertEqual(profile['levels'][0]['altitudeFt'], 0)
        self.assertEqual(profile['levels'][0]['speedKt'], 0)
        self.assertEqual(profile['levels'][1]['temperatureC'], -42)
        self.assertEqual(profile['tropopauseFt'], 36300)
        self.assertEqual(profile['sourceShearValue'], 0)
        self.assertEqual(value['winds']['alternateWaypointProfiles'][0]['ident'], 'ALTFIX')
        self.assertEqual(value['winds']['alternateWaypointProfiles'][0]['levels'], [])
        self.assertEqual(value['atmosphere']['airports'][0]['airport'], 'KJFK')
        self.assertIn('A2992', value['atmosphere']['airports'][0]['metar'])

    def test_boeing_reserves_exclude_contingency_and_cached_reads_are_stable(self):
        aircraft = ET.SubElement(self.root, 'aircraft')
        ET.SubElement(aircraft, 'icaocode').text = 'B738'
        self.root.find('params/units').text = 'lbs'
        fuel = self.root.find('fuel')
        for tag, value in (('reserve', '3405'), ('alternate_burn', '3772'), ('contingency', '999')):
            ET.SubElement(fuel, tag).text = value
        value = self.build()
        self.assertEqual(value['performance']['reservesLbs'], 7177)
        self.assertEqual(value['performance']['finalReserveFuelLbs'], 3405)
        payload = {'fmc_uplink': value}
        reread = released_fmc_uplink(payload, self.flight, self.release)
        self.assertEqual(reread['performance']['reservesLbs'], 7177)
        self.assertEqual(value['performance']['reservesLbs'], 7177)
        legacy = self.build()
        legacy.pop('aircraftType')
        legacy['performance'].pop('finalReserveFuelLbs')
        legacy['performance']['reservesLbs'] = 3405
        payload = {'fmc_uplink': legacy, 'takeoff_performance': {'aircraft': 'B738'}}
        self.assertEqual(released_fmc_uplink(payload, self.flight, self.release)['performance']['reservesLbs'], 7177)
        self.assertEqual(legacy['performance']['reservesLbs'], 3405)

    def test_stale_snapshot_rejected_and_no_mutation(self):
        v=self.build();p={'fmc_uplink':v}
        self.assertIsNone(released_fmc_uplink({},self.flight,self.release))
        self.assertIsNone(released_fmc_uplink(p,self.flight,dict(token='new',revision='2')))
        self.assertIsNone(released_fmc_uplink(p,{**self.flight,'date':'2026-11-04'},self.release))
        out=released_fmc_uplink(p,self.flight,self.release);out['route']['fixes'].clear()
        self.assertEqual(len(v['route']['fixes']),2)
    def test_wrong_identity_revision_date_and_units_rejected(self):
        for path,value in [('general/flight_number','13'),('general/release','3'),('origin/icao_code','KLAX'),('times/sched_out','0'),('params/units','unknown')]:
            node=self.root.find(path);old=node.text;node.text=value
            with self.assertRaises(ValueError):self.build()
            node.text=old
