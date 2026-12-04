"""ACARS runway MTOW must reflect limits, not proximity to planned weight."""
import unittest
from NACCloseout.tps import apply_mtow_limits


class MtowTests(unittest.TestCase):
    def test_landing_limit_even_with_light_planned_weight(self):
        row = apply_mtow_limits(dict(max_weight=205, limit_code='S'),
            {'MAX TOW STRUCT': 205000, 'MAX LDW': 171520,
             'Enroute Burn': 24800, 'TOW': 180000})
        self.assertEqual(row['max_weight'], 196.32)
        self.assertEqual(row['limit_code'], 'L')

    def test_runway_limit_remains_when_lower(self):
        row = apply_mtow_limits(dict(max_weight=190, limit_code='X'),
            {'MAX TOW STRUCT': 205000, 'MAX LDW': 171520, 'Enroute Burn': 24800})
        self.assertEqual((row['max_weight'], row['limit_code']), (190, 'X'))

    def test_structural_and_performance_caps(self):
        row = apply_mtow_limits(dict(max_weight=210, limit_code='X'),
            {'MAX TOW STRUCT': 205000, 'MAX TOW': 202000})
        self.assertEqual((row['max_weight'], row['limit_code']), (202, 'F'))
