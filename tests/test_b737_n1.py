"""737 simulator N1 regression cases checked against supplied aircraft Lua."""
import unittest
from SPEEDOTHER import get_reduced_thrust_n1, get_takeoff_thrust, get_speed_other


class B737N1Tests(unittest.TestCase):
    def test_supplied_odm_27k_full_thrust(self):
        for oat, altitude, on, off in (
            (25, 0, 102.0, 102.8), (30, 0, 102.6, 103.4),
            (40, 0, 100.8, 101.6), (25, 1000, 102.7, 103.6),
            (25, -1000, 100.2, 101.0), (25, -2000, 100.2, 101.0),
        ):
            value = get_speed_other('B738', oat=oat, altitude=altitude, thrust_rating=27)
            self.assertEqual((value['n1'], value['n1_pack_off']), (on, off))
        self.assertIsNone(get_reduced_thrust_n1('B738', 27, 50, 0, oat=25))

    def test_actual_oat_correction(self):
        for aircraft, engine in [('B738', 'CFM56-7B26'), ('B38M', 'LEAP-1B27')]:
            for oat, expected in [(15, 91.9), (25, 93.4), (30, 94.2)]:
                with self.subTest(aircraft=aircraft, oat=oat):
                    value = get_reduced_thrust_n1(aircraft, 26, 50, 0, oat=oat)
                    self.assertEqual(value['n1'], expected)
                    packs = get_takeoff_thrust(aircraft, engine, oat, 0,
                                              assumed_temp=50, packs_off=True)
                    self.assertEqual(packs['value'], round(expected + 1, 1))

    def test_missing_oat_and_unavailable_schedule(self):
        self.assertIsNone(get_reduced_thrust_n1('B738', 26, 50, 0))
        self.assertIsNone(get_reduced_thrust_n1('B738', 27, 50, 0, oat=15))
        for sel, oat in [(80, 15), (50, 55), (float('nan'), 15)]:
            self.assertIsNone(get_reduced_thrust_n1('B738', 26, sel, 0, oat=oat))

    def test_source_rounding(self):
        # Allow half a display increment for the raw Lua value (Python round is retained).
        self.assertAlmostEqual(get_reduced_thrust_n1('B738', 26, 50, 0, oat=15)['n1'],
                               91.95, delta=0.051)
