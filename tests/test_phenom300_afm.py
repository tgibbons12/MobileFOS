import unittest
import json
from pathlib import Path
import phenom300_afm as afm

class ManualTables(unittest.TestCase):
    def test_printed_takeoff_example(self):
        result=afm.takeoff(0,20,8000,'1',False)
        self.assertIsNotNone(result)
        self.assertEqual(result['distance_m'],1087)
        self.assertEqual([result[k] for k in ['v1','vr','v2','vfs','limited_weight_kg']],[107,107,118,135,8340])

    def test_printed_landing_example(self):
        self.assertEqual(afm.landing(2000,6800,10,'3',False),748)

    def test_n1_exact_interpolation_and_envelope(self):
        self.assertEqual(afm.n1(0,20),87.5)
        self.assertEqual(afm.n1(0,0,True),84.6)
        self.assertAlmostEqual(afm.n1(500,20),88.15)
        self.assertIsNone(afm.n1(0,19,True))
        self.assertIsNone(afm.n1(15000,20))
        self.assertIsNone(afm.takeoff(0,20,9000))

    def test_import_grids_and_no_missing_corners(self):
        t=afm.tables()
        self.assertEqual(len(t['n1']),396)
        self.assertEqual(len(t['takeoff']),56)
        self.assertEqual(len(t['landing']),3136)
        self.assertIsNone(afm.interpolate([{'x':0,'y':0,'z':1},{'x':1,'y':1,'z':2}],{'x':.5,'y':.5},'z'))

    def test_e1_enrichment_provenance_preserves_xml(self):
        data={'engines':'PW535E1','units':'lbs','performance':{'takeoff':{'conditions':{'planned_runway':'02R','temperature':'19','altimeter':'30.25','planned_weight':'16640'},'runways':[{'identifier':'02R','elevation':'590','flap_setting':'1','anti_ice_setting':'OFF','thrust_value':''}]}}}
        result=afm.enrich(data)
        self.assertTrue(result['manual_performance']['e1_assumed'])
        self.assertEqual(result['performance']['takeoff']['runways'][0]['thrust_value'],'87.7')
        self.assertEqual(data['performance']['takeoff']['runways'][0]['thrust_value'],'')
        self.assertEqual(len(result['manual_performance']['rows']),12)
        self.assertEqual({r['weight_delta_lb'] for r in result['manual_performance']['rows']},{-1000,0,1000})
        self.assertEqual({r['flap'] for r in result['manual_performance']['rows']},{'1','2'})
        self.assertEqual({r['temperature'] for r in result['manual_performance']['rows']},{19,24})
        data['performance']['takeoff']['runways'][0]['thrust_value']='99.9'
        self.assertEqual(afm.enrich(data)['performance']['takeoff']['runways'][0]['thrust_value'],'99.9')

if __name__=='__main__':unittest.main()
