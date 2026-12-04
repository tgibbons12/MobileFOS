import unittest
from b737_speed_policy import lookup_b737_normal_speeds as lookup


class B737NormalSpeedTests(unittest.TestCase):
    def test_user_non_sfp_examples(self):
        for weight, rating, expected in [(150000, 'TO2', (148,149,155)),
                                         (164666,'TO2',(157,157,161)),
                                         (164666,'TO1',(155,156,161))]:
            result = lookup('STANDARD', rating, weight, 0, 16)
            self.assertEqual(tuple(result[k] for k in ('v1','vr','v2')), expected)
            self.assertEqual(result['configuration'], '1')
            self.assertFalse(result['runway_performance_verified'])

    def test_standard_sfp_are_distinct(self):
        std = lookup('STANDARD', 'TO2', 150000, 0, 16)
        sfp = lookup('SFP', 'TO2', 150000, 0, 16)
        self.assertEqual((sfp['v1'], sfp['vr'], sfp['v2']), (148,148,153))
        self.assertNotEqual(std['v2'], sfp['v2'])

    def test_altitude_temperature_interpolation(self):
        r = lookup('STANDARD', 'TO2', 150000, 1000, 35)
        self.assertEqual((r['v1'],r['vr'],r['v2']), (150,151,154))

    def test_invalid_and_limited_cells_are_unavailable(self):
        self.assertIsNone(lookup('STANDARD','TO2',175000,8000,10))
        self.assertIsNone(lookup('STANDARD','TO',175000,8000,50))
        for args in [('MAX','TO',150000,0,16), ('STANDARD','TOB',150000,0,16),
                     ('STANDARD','TO2',164666,-307,16),
                     ('STANDARD','TO2',150000,9000,16),
                     ('STANDARD','TO2',150000,0,51),
                     ('STANDARD','TO2',100000,0,16),
                     ('STANDARD','TO2',float('nan'),0,16)]:
            self.assertIsNone(lookup(*args))
        self.assertIsNone(lookup('STANDARD','TO2',150000,0,16,configuration=5))
        self.assertIsNone(lookup('STANDARD','TO2',150000,0,16,surface='WET'))

    def test_cold_column_and_rating_alias(self):
        self.assertEqual(lookup('STANDARD','D-TO1',164666,0,-10)['v1'],155)

class B737FPPMSpeedTests(unittest.TestCase):
    def test_exact_manual_row_and_user_example(self):
        from b737_speed_policy import lookup_b737_fppm_speeds as f
        exact = f('TO1', 75000 / 0.45359237, 0, 20)
        actual = f('TO1', 164666, -307, 16)
        for result in (exact, actual):
            self.assertEqual(tuple(result[k] for k in ('v1','vr','v2')), (155,156,161))
            self.assertEqual(result['source_pages'], ['1.3.40'])
            self.assertFalse(result['runway_performance_verified'])

    def test_wind_slope_and_vr_cap(self):
        from b737_speed_policy import lookup_b737_fppm_speeds as f
        result = f('TO1',75000 / 0.45359237,0,20,slope_percent=1,headwind_kts=20)
        self.assertEqual((result['v1'],result['vr'],result['v2']),(156,156,161))

    def test_missing_corners_and_out_of_range(self):
        from b737_speed_policy import lookup_b737_fppm_speeds as f
        for args in [('TO1',164666,-2001,16),('TO1',164666,8000,70),
                     ('TO1',164666,0,71),('TO1',164666,0,float('nan')),
                     ('TOB',164666,0,16)]:
            self.assertIsNone(f(*args))
        self.assertIsNone(f('TO1',164666,0,16,headwind_kts=41))
        self.assertIsNone(f('TO1',164666,0,16,assumed_temp_c=10))


if __name__ == '__main__':
    unittest.main()
