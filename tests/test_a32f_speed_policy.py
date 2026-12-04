import json
import os
import unittest

from a32f_speed_policy import (lookup_aom_speeds, resolve_aom_family,
                               use_aom_speeds)


class A32FSpeedPolicyTests(unittest.TestCase):
    def test_strict_margin_boundary(self):
        self.assertTrue(use_aom_speeds(197000, 186999))
        self.assertFalse(use_aom_speeds(197000, 187000))
        self.assertFalse(use_aom_speeds(197000, 187001))

    def test_ten_percent_is_used_when_smaller(self):
        self.assertTrue(use_aom_speeds(90000, 80999))
        self.assertFalse(use_aom_speeds(90000, 81000))

    def test_structural_limit_uses_aom_inside_margin_threshold(self):
        self.assertFalse(use_aom_speeds(206100, 199600))
        self.assertTrue(use_aom_speeds(
            206100, 199600, structurally_limited=True))

    def test_supported_family_mapping(self):
        cases = [
            (("A319", "CFM56", "A319 SHARKLET"), "A319_CFM_SHARKLET"),
            (("A319", "CFM56", "A319 NON-SHARKLET"), "A319_CFM_NON_SHARKLET"),
            (("A319", "IAE V2524", "A319"), "A319_IAE"),
            (("A320", "CFM56", "A320"), "A320_CFM"),
            (("A320", "IAE V2527", "A320"), "A320_IAE"),
            (("A321", "CFM56", "A321"), "A321_CFM56"),
            (("A321", "IAE V2533", "A321 SHARKLET"), "A321_IAE_SHARKLET"),
            (("A321", "IAE V2533", "A321 NON-SHARKLET"), "A321_IAE_NON_SHARKLET"),
            (("A21N", "LEAP-1A", "A321NX"), "A321_NEO"),
        ]
        for args, expected in cases:
            with self.subTest(args=args):
                self.assertEqual(resolve_aom_family(*args), expected)

    def test_ambiguous_and_a318_profiles_fail_closed(self):
        self.assertIsNone(resolve_aom_family("A321", "IAE V2533", "A321"))
        self.assertIsNone(resolve_aom_family("A319", "CFM56", "A319"))
        self.assertIsNone(resolve_aom_family("A318", "CFM56", "A318"))

    def test_reproduces_lax_neo_atow_interpolation(self):
        result = lookup_aom_speeds('A321_NEO', 'DRY', '1', 181500, 157, 51)
        self.assertEqual((result['v1'], result['vr'], result['v2']),
                         (156, 161, 161))

    def test_normalizes_displayed_a32f_configuration(self):
        expected_conf_1 = lookup_aom_speeds(
            'A321_NEO', 'DRY', '1', 199600, 69, 34)
        expected_conf_2 = lookup_aom_speeds(
            'A321_NEO', 'DRY', '2', 199600, 69, 45)
        for configuration in ('01', 'CONF 01', '01*'):
            with self.subTest(configuration=configuration):
                self.assertEqual(lookup_aom_speeds(
                    'A321_NEO', 'DRY', configuration, 199600, 69, 34),
                    expected_conf_1)
        for configuration in ('02', 'CONF 02', '02*'):
            with self.subTest(configuration=configuration):
                self.assertEqual(lookup_aom_speeds(
                    'A321_NEO', 'DRY', configuration, 199600, 69, 45),
                    expected_conf_2)

    def test_out_of_table_lookup_fails_closed(self):
        self.assertIsNone(lookup_aom_speeds(
            'A321_NEO', 'DRY', '1', 250000, 157, 51))

    def test_every_digitized_family_has_a_resolvable_panel(self):
        path = os.path.join(os.path.dirname(__file__), '..',
                            'a32f_speed_tables.json')
        with open(path, 'r') as stream:
            panels = json.load(stream)['panels']

        expected = {
            'A319_CFM_SHARKLET', 'A319_CFM_NON_SHARKLET', 'A319_IAE',
            'A320_CFM', 'A320_IAE', 'A321_CFM56',
            'A321_IAE_SHARKLET', 'A321_IAE_NON_SHARKLET', 'A321_NEO',
        }
        checked = set()
        for panel in panels:
            self.assertGreater(panel['columns'], 0)
            for rule in panel['rules']:
                for _low, _high, column in rule['temps']:
                    self.assertGreaterEqual(column, 0)
                    self.assertLess(column, panel['columns'])
            if panel['family'] in checked:
                continue
            rule = panel['rules'][-1]
            low, high, _column = rule['temps'][0]
            temperature = min(high, max(low, -50))
            altitude = sum(rule['alt']) / 2.0
            weights = sorted(float(value) for value in panel['rows'])
            weight_lbs = weights[len(weights) // 2] * 1000.0
            surface = 'DRY' if panel['surface'] == 'BOTH' else panel['surface']
            with self.subTest(family=panel['family']):
                self.assertIsNotNone(lookup_aom_speeds(
                    panel['family'], surface, panel['conf'], weight_lbs,
                    altitude, temperature))
            checked.add(panel['family'])
        self.assertEqual(checked, expected)


if __name__ == "__main__":
    unittest.main()
