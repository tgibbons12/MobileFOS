import unittest
from unittest.mock import patch
from thrust_fallback import get_tps_thrust

class ThrustFallbackTests(unittest.TestCase):
    def test_pw2037_derate_is_removed_but_at_preserved(self):
        result = get_tps_thrust('B752', 'PW2037', 22, 225,
                                assumed_temp=49, derate='TO2', packs_off=False)
        from SPEEDOTHER import get_takeoff_thrust
        expected = get_takeoff_thrust('B752', 'PW2037', 22, 225,
                                      assumed_temp=49, packs_off=False)
        self.assertEqual(result, expected)
        self.assertTrue(result['flex'])
        self.assertNotIn('full_to_fallback', result)

    def test_all_75_76_ratings_preserve_at_and_conditions(self):
        for code in ('B752', 'B753', 'B762', 'B763', 'B764', 'B75F', 'B76F', 'B763F'):
            for rating in ('TO1', 'TO2'):
                with patch('thrust_fallback.get_takeoff_thrust', return_value=None) as lookup:
                    self.assertIsNone(get_tps_thrust(code, 'engine', 22, 225,
                        assumed_temp=49, derate=rating, packs_off=True, anti_ice='engine'))
                    lookup.assert_called_once_with(code, 'engine', 22, 225,
                        assumed_temp=49, derate=None, packs_off=True, anti_ice='engine')

    def test_supported_lookup_is_preserved(self):
        result = get_tps_thrust('B752', 'PW2037', 16, 11,
                                assumed_temp=46, derate=None)
        self.assertAlmostEqual(result['value'], 1.34)
        self.assertNotIn('full_to_fallback', result)

    def test_b764_simbrief_b7f_dto_atm_uses_installed_b8f_full_to(self):
        # Supplied KEWR-KCLE OFP reports B7F, while the aircraft FMS reports
        # the installed B8F. D-TO is full TO with ATM, not a fixed derate.
        from SPEEDOTHER import derate_from_thrust_setting
        self.assertIsNone(derate_from_thrust_setting('D-TO'))
        max_result = get_tps_thrust('B764', 'CF6-80C2B7F', 17, -520)
        self.assertEqual(max_result['value'], 107.1)
        result = get_tps_thrust('B764', 'CF6-80C2B7F', 17, -520,
                                assumed_temp=48,
                                derate=derate_from_thrust_setting('D-TO'),
                                packs_off=False)
        self.assertEqual(result['param'], 'N1')
        self.assertEqual(result['engine'], 'CF6-80C2B8F')
        self.assertEqual(result['value'], 101.9)
        self.assertTrue(result['flex'])

        self.assertIsNone(get_tps_thrust('B763', 'CF6-80C2B7F', 17, -520,
                                         assumed_temp=48,
                                         derate=derate_from_thrust_setting('D-TO')))

    def test_no_fabricated_missing_data(self):
        with patch('thrust_fallback.get_takeoff_thrust', return_value=None):
            self.assertIsNone(get_tps_thrust('B752', 'UNKNOWN', 16, 11, derate='TO1'))
        with patch('thrust_fallback.get_takeoff_thrust', side_effect=[None, {'param':'N1','value':100}]):
            self.assertIsNone(get_tps_thrust('TEST', 'CF6', 16, 11, derate='TO1'))

    def test_fallback_preserves_bleed_and_anti_ice_inputs(self):
        with patch('thrust_fallback.get_takeoff_thrust', side_effect=[None, {'param':'EPR','value':1.4}]) as lookup:
            get_tps_thrust('TEST', 'PW2037', 16, 11, derate='TO2', assumed_temp=50,
                           packs_off=True, anti_ice='engine')
            self.assertEqual(lookup.call_args.kwargs,
                             dict(derate=None, assumed_temp=None, packs_off=True, anti_ice='engine'))

    def test_cold_a319_cfm_toga_uses_marked_local_extrapolation(self):
        result = get_tps_thrust('A319', 'CFM56-5B7/3', -1, 6540,
                                assumed_temp=None, apu_on=False)
        self.assertEqual(result['param'], 'N1')
        self.assertFalse(result['provisional'])
        self.assertTrue(result['extrapolated'])
        self.assertEqual(result['extrapolated_from_c'], (10, 15))
        self.assertAlmostEqual(result['value'], 93.7, places=1)

    def test_cold_floor_does_not_create_flex_or_unknown_engine_data(self):
        self.assertIsNone(get_tps_thrust(
            'A319', 'CFM56-5B7/3', -1, 6540, assumed_temp=45))
        self.assertIsNone(get_tps_thrust(
            'A319', 'UNKNOWN', -1, 6540, assumed_temp=None))

if __name__ == '__main__':
    unittest.main()
