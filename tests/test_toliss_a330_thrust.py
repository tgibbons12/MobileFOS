import csv
import unittest
from pathlib import Path

from SPEEDOTHER import get_takeoff_thrust
from toliss_a330_thrust_tables import TOLISS_A330_TAKEOFF_THRUST


class A330ThrustTests(unittest.TestCase):
    def test_grid_coverage(self):
        self.assertEqual(set(TOLISS_A330_TAKEOFF_THRUST), {('A339', 'TRENT7000-72')})
        entry = TOLISS_A330_TAKEOFF_THRUST[('A339', 'TRENT7000-72')]
        self.assertEqual(set(entry['toga']), {-1000, 0, 2500, 5000, 7500, 10000})
        count = sum(map(len, entry['toga'].values())) + sum(
            len(curve) for by_oat in entry['flex_by_oat'].values() for curve in by_oat.values())
        self.assertEqual(count, 210)

    def test_all_captured_cells(self):
        entry = TOLISS_A330_TAKEOFF_THRUST[('A339', 'TRENT7000-72')]
        for pa, curve in entry['toga'].items():
            for oat, n1 in curve.items():
                self.assertEqual(get_takeoff_thrust('A339', 'RR Trent 7000-72', oat, pa)['value'], n1)
        for pa, by_oat in entry['flex_by_oat'].items():
            for oat, curve in by_oat.items():
                for flex, n1 in curve.items():
                    self.assertEqual(get_takeoff_thrust('A339', 'TRENT7000', oat, pa,
                                                       assumed_temp=flex)['value'], n1)

    def test_interpolation_and_identity_bounds(self):
        self.assertIsNotNone(get_takeoff_thrust('A339', 'Trent 7000-72', 25, 1250, assumed_temp=58))
        self.assertIsNone(get_takeoff_thrust('A333', 'Trent 7000-72', 20, 0))
        self.assertIsNone(get_takeoff_thrust('A339', 'CF6-80E1', 20, 0))
        self.assertIsNone(get_takeoff_thrust('A339', 'Trent 7000-72', 20, 11000))
