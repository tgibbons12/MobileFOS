import unittest
from SPEEDOTHER import engine_family, get_takeoff_thrust
from thrust_fallback import get_tps_thrust

class CfmTpsFallback(unittest.TestCase):
    def test_aliases_retain_exact_table(self):
        for label in ['CFM56-5B4/P', 'CFM-5B4/P', 'CFM 56 – 5B4/P']:
            self.assertEqual(engine_family(label), ('CFM56-5B4','N1'))
            result = get_tps_thrust('A320', label, 20, 0)
            self.assertEqual(result, get_takeoff_thrust('A320','CFM56-5B4',20,0))

    def test_missing_variant_uses_only_aircraft_reference_and_marks_approximation(self):
        for aircraft, reference in [('A319','CFM56-5B7'),('A320','CFM56-5B4'),('A321','CFM56-5B3')]:
            for label in ['CFM-5B9', 'CFM56-5A3', 'CFM56-5']:
                with self.subTest(aircraft=aircraft,label=label):
                    result = get_tps_thrust(aircraft,label,20,0)
                    self.assertIsNotNone(result)
                    self.assertTrue(result['engine_fallback'])
                    self.assertTrue(result['provisional'])
                    self.assertEqual(result['param'],'N1')
                    self.assertEqual(result['substituted_engine'],reference)
                    self.assertEqual(result['value'],get_takeoff_thrust(aircraft,reference,20,0)['value'])

    def test_no_substitution_for_other_engine_or_exact_table_envelope(self):
        for aircraft, engine in [('A320','UNKNOWN'),('A320','V2533-A5'),('B763','CFM56-5B9')]:
            self.assertIsNone(get_tps_thrust(aircraft,engine,20,0))
        self.assertIsNone(get_tps_thrust('A319','CFM56-5B7',-1,6540,assumed_temp=45))
        self.assertFalse(get_tps_thrust('A319','CFM56-5B6',20,0).get('engine_fallback',False))

if __name__ == '__main__': unittest.main()
