import unittest,copy
from pathlib import Path
import xml.etree.ElementTree as ET
from md80_master import from_ofp
from write_tps_section import write_takeoff_performance_string
class MasterTests(unittest.TestCase):
 def setUp(self):self.root=ET.parse(Path(__file__).parent/'fixtures/md80_master.xml').getroot()
 def test_master_and_instructions_stable_and_exact(self):
  a=from_ofp(self.root);self.assertEqual(a,from_ofp(self.root))
  self.assertEqual(a['aim_cg']['basis'],'TOW');self.assertTrue(8<=a['aim_cg']['value']<=19)
  load=a['wbd_load'];i=load['instructions']
  self.assertEqual(i['target_tow_cg'],a['cci_planned_balance']['tow_cg_percent_mac'])
  self.assertEqual(i['pax_fwd']+i['pax_aft'],load['planned']['pax_count'])
  self.assertAlmostEqual(sum(i['cargo_kg'].values())*2.20462262,load['planned']['cargo_lbs'])
 def test_master_tps_prints_the_packet_cg(self):
  master=from_ofp(self.root)
  base=dict(id='18R',airport='KDFW',icao='MD83',aircraft='MD83',engine='JT8D-219',engine_designation='JT8D-219',qnh='29.92',elevation='607',temp='20',est_tow=128000,est_zfw=100000,fuel=28000,taxi_fuel=500,surface_condition='DRY',max_weight=160000,flaps='11',length=13000,HD='0',flight_number='1402',fin='984',dte_time='14/1200Z',v1='130',vr='135',v2='140',flex='40',limit_code='S')
  text=write_takeoff_performance_string({},[base],False,['18R 11 ON 130 135 140 TO 40'],icao_code='MD83',xml_root=self.root)
  self.assertNotEqual(text,'ERR');self.assertRegex(text,r'TOW CG[^\n]*\n\s*'+str(master['aim_cg']['value']))

