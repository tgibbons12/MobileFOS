import copy
import importlib.util
import unittest

from scripts.fit_cfm_n1 import canonical, load_samples, regress


class CfmCalibrationTests(unittest.TestCase):
    def test_engine_and_parameter_separation(self):
        base = dict(pressure_altitude_ft=0, oat_c=20, max_apu_off=90, max_apu_on=90.7)
        self.assertIsNone(canonical(dict(base, aircraft_banner='A319 -A5 DRY', param='EPR')))
        self.assertIsNone(canonical(dict(base, aircraft_banner='A321NA/A321NX - DRY')))
        self.assertIsNone(canonical(dict(base, aircraft_banner='A321NY - DRY')))
        self.assertEqual(canonical(dict(base, aircraft_banner='A319 -5B7 SHARKLET DRY'))['engine'], 'CFM56-5B7')

    def test_source_overlap_deduplicated(self):
        samples, candidates = load_samples()
        self.assertGreater(candidates, len(samples))
        target = [row for row in samples if row['aircraft'] == 'A319' and
                  row['engine'] == 'CFM56-5B6' and row['pressure_altitude_ft'] == 18 and
                  row['oat_c'] == 26 and row['selected_temperature_c'] == 58]
        self.assertEqual(len(target), 1)
        self.assertGreater(len(target[0]['sources']), 1)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'offline regression requires optional NumPy')
    def test_full_rank_synthetic_fit_and_holdout(self):
        rows = [dict(oat_c=oat, pressure_altitude_ft=pa, target=90 + .15*(oat-20) + pa/1000)
                for oat in (10, 20, 30) for pa in (0, 500, 1000)]
        model = regress(rows)
        self.assertEqual(model['held_out_count'], 9)
        self.assertLess(model['held_out_max_error_n1'], 1e-9)
        for actual, expected in zip(model['coefficients'], (90, .15, 1)):
            self.assertAlmostEqual(actual, expected)

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'offline regression requires optional NumPy')
    def test_same_predictors_held_out_together(self):
        rows = [dict(oat_c=oat, pressure_altitude_ft=pa, target=90 + oat/10 + pa/1000)
                for oat in (10, 20, 30) for pa in (0, 500)]
        duplicate = copy.deepcopy(rows[0])
        duplicate['target'] += 1
        model = regress(rows + [duplicate])
        first = next(r for r in model['holdouts'] if r['sample_index'] == 0)
        last = next(r for r in model['holdouts'] if r['sample_index'] == 6)
        self.assertAlmostEqual(first['predicted'], last['predicted'])

    @unittest.skipUnless(importlib.util.find_spec('numpy'), 'offline regression requires optional NumPy')
    def test_saturated_or_rank_deficient_fit_rejected(self):
        rows = [dict(oat_c=20+i, pressure_altitude_ft=0, selected_temperature_c=50+i, target=90-i)
                for i in range(4)]
        self.assertEqual(regress(rows, True)['status'], 'insufficient independent conditions')
        self.assertEqual(regress(rows + [rows[0]])['status'], 'insufficient independent conditions')


if __name__ == '__main__':
    unittest.main()
