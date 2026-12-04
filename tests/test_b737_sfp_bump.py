"""Exercise rating selection and SFP bump through the TPS and packet."""
import copy
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from takeoff_payload import collecting, takeoff_data
from write_tps_section import write_takeoff_performance_string
from SPEEDOTHER import get_speed_other


class BumpTests(unittest.TestCase):
    def render(self, airport='KMIA', name='B737-800 SFP', limit=170000, alternate=None, tow=166734, headwind='0'):
        root = ET.fromstring(f"""<OFP>
        <aircraft><icaocode>B738</icaocode><name>{name}</name></aircraft>
        <general><flight_number>831</flight_number></general>
        <origin><icao_code>{airport}</icao_code><plan_rwy>08R</plan_rwy></origin>
        <weights><max_tow_struct>174200</max_tow_struct><max_ldw>170000</max_ldw></weights>
        <fuel><enroute_burn>10000</enroute_burn></fuel></OFP>""")
        base = dict(id='08R',airport=airport,icao='B738',aircraft=name,
                    engine='CFM56-7BE',qnh='29.92',elevation=0,temp=25,
                    est_tow=tow,est_zfw=130400,fuel=36800,taxi_fuel=500,
                    surface_condition='DRY',max_weight=limit,flaps='1',length=10506,
                    HD=headwind,flight_number='831',fin='3LA',dte_time='05/1200Z',
                    v1='155',vr='156',v2='162',flex='50',limit_code='C',thr='D-TO1')
        # Deliberately put the TO runway before planned TO1.
        rows = [dict(base,id='08L',thr='D-TO',max_weight=alternate or limit),base]
        lines = ['08L 1 ON 155 156 162 D-TO 50','08R 1 ON 155 156 162 D-TO1 50']
        packet = {}
        with collecting(packet), patch('write_tps_section.load_full_runway_index',return_value={}):
            text = write_takeoff_performance_string({},copy.deepcopy(rows),False,lines,
                icao_code='B738',xml_root=root)
        self.assertNotEqual(text,'ERR')
        packet.update(release_id='test',revision=1)
        public = takeoff_data({'takeoff_performance':packet},{},{'token':'test','revision':1})
        return text, packet, public

    def test_planned_rating_and_each_runway_n1(self):
        text,packet,_=self.render()
        self.assertIn('24K DRY ***',text)
        self.assertNotIn('MTOW   RATE',text)
        self.assertEqual(packet['calculated']['atow_str'], '168.7')
        rows={r['identifier']:r['tps_values'] for r in packet['runways']}
        self.assertEqual(rows['08R']['thrust_rating_k'],24)
        self.assertEqual(rows['08L']['thrust_rating_k'],26)
        self.assertNotEqual(rows['08R']['thr_display'],rows['08L']['thr_display'])
        self.assertFalse(any(r['bump'] for r in rows.values()))

    def test_special_airport_full_bump_and_packet(self):
        text,packet,public=self.render(airport='KSNA')
        self.assertIn('27K BUMP',text)
        for row in packet['runways']:
            values=row['tps_values']
            self.assertTrue(values['bump'])
            self.assertEqual(values['thrust_rating_k'],27)
            self.assertEqual(row['thrust'],str(get_speed_other('B738',oat=25,altitude=0,thrust_rating=27)['n1']))
            self.assertTrue(row['assumed_temperature'].startswith('MAX'))
            self.assertEqual(values['bump_gain_lbs'],1000)
        for row in public['runways']:
            if not row['configurations']:
                continue
            config=row['configurations'][0]
            self.assertEqual(config['thrustMode'],'BUMP')
            self.assertTrue(config['bump'])
            self.assertIsNone(config['assumedTempC'])

    def test_bump_only_when_no_normal_solution(self):
        _,packet,_=self.render(limit=166000)
        self.assertTrue(all(r['tps_values']['bump'] for r in packet['runways']))
        _,packet,_=self.render(limit=166000,alternate=170000)
        self.assertFalse(any(r['tps_values']['bump'] for r in packet['runways']))

    def test_ksna_bump_retains_applied_headwind_limit(self):
        text, packet, _ = self.render(
            airport='KSNA', limit=150536, tow=149447, headwind='8')
        self.assertEqual(packet['calculated']['atow_str'], 'N/A')
        self.assertNotIn('ATOW', text)
        self.assertIn('STD', text)
        self.assertIn('N/A', text)
        primary = next(r for r in packet['runways'] if r['identifier'] == '08R')
        self.assertTrue(primary['maximum_weight_display'].startswith('151.5'))
        self.assertEqual(primary['tps_values']['bump_gain_lbs'], 1000)

    def test_standard_aircraft_and_structural_cap(self):
        _,packet,_=self.render(airport='KSNA',name='B737-800')
        self.assertFalse(any(r['tps_values']['bump'] for r in packet['runways']))
        _,packet,_=self.render(airport='KSNA',limit=174000)
        self.assertTrue(all(r['tps_values']['bump_gain_lbs']==200 for r in packet['runways']))


if __name__=='__main__':
    unittest.main()
