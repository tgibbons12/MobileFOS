import unittest

from SPEEDOTHER import get_takeoff_thrust
from toliss_a32f_thrust_tables import TOLISS_A32F_TAKEOFF_THRUST


class TolissA32fThrustTests(unittest.TestCase):
    def test_imported_complete_engines(self):
        self.assertEqual(set(TOLISS_A32F_TAKEOFF_THRUST), {
            ('A319', 'CFM56-5B6'), ('A319', 'CFM56-5B7'),
            ('A319', 'V2524-A5'),
            ('A320', 'CFM56-5B4'), ('A320', 'V2527-A5'), ('A320', 'LEAP-1A26'),
            ('A321', 'CFM56-5B3'), ('A321', 'V2533-A5'), ('A321', 'LEAP-1A33'),
        })
        for entry in TOLISS_A32F_TAKEOFF_THRUST.values():
            count = sum(len(curve) for curve in entry['toga'].values()) + sum(
                len(curve) for by_oat in entry['flex_by_oat'].values()
                for curve in by_oat.values())
            self.assertEqual(count, 210)
            self.assertEqual(set(entry['toga']), {-1000, 0, 2500, 5000, 7500, 10000})

    def test_exact_toga_and_three_axis_flex_cells(self):
        cases = [
            (('A320', 'CFM56-5B4'), 'N1', 92.0, 89.4),
            (('A20N', 'LEAP-1A26'), 'N1', 84.0, 82.7),
            (('A320', 'IAE V2527-A5'), 'EPR', 1.39, 1.35),
            (('A321', 'CFM56-5B3'), 'N1', 98.0, 90.7),
            (('A21N', 'LEAP-1A33'), 'N1', 89.8, 88.0),
            (('A321', 'IAE V2533-A5'), 'EPR', 1.60, 1.43),
        ]
        for (aircraft, engine), param, toga, flex in cases:
            with self.subTest(aircraft=aircraft, engine=engine):
                maximum = get_takeoff_thrust(aircraft, engine, 20, 0)
                reduced = get_takeoff_thrust(aircraft, engine, 20, 0, assumed_temp=55)
                self.assertEqual(maximum['param'], param)
                self.assertEqual(maximum['value'], toga)
                self.assertEqual(reduced['value'], flex)
                self.assertFalse(maximum['provisional'])

    def test_midpoint_interpolation_and_bounds(self):
        lo = get_takeoff_thrust('A320', 'CFM56-5B4', 20, 0, assumed_temp=55)['value']
        hi = get_takeoff_thrust('A320', 'CFM56-5B4', 20, 2500, assumed_temp=55)['value']
        mid = get_takeoff_thrust('A320', 'CFM56-5B4', 20, 1250, assumed_temp=55)['value']
        self.assertEqual(mid, round((lo + hi) / 2, 1))
        self.assertIsNone(get_takeoff_thrust('A320', 'CFM56-5B4', 5, 0))
        self.assertIsNone(get_takeoff_thrust('A320', 'CFM56-5B4', 20, 11000))

    def test_low_flex_interpolates_from_actual_oat_toga_anchor(self):
        self.assertEqual(
            get_takeoff_thrust('A321', 'CFM56-5B3', 27, 19,
                                assumed_temp=27)['value'],
            get_takeoff_thrust('A321', 'CFM56-5B3', 27, 19)['value'],
        )
        self.assertEqual(
            [get_takeoff_thrust('A321', 'CFM56-5B3', 27, 19,
                                 assumed_temp=flex)['value']
             for flex in (35, 36, 37)],
            [97.1, 96.9, 96.6],
        )

    def test_lax_low_flex_above_thirty_oat(self):
        rating = get_takeoff_thrust('A321', 'CFM56-5B3/P', 31, 59, assumed_temp=38)
        self.assertEqual(rating['value'], 96.9)
        for aircraft, engine in TOLISS_A32F_TAKEOFF_THRUST:
            with self.subTest(aircraft=aircraft, engine=engine):
                for oat in range(10, 39):
                    for flex in range(oat + 1, 40):
                        self.assertIsNotNone(get_takeoff_thrust(
                            aircraft, engine, oat, 59, assumed_temp=flex))

    def test_cfm_max_apu_corrections(self):
        for aircraft, engine, delta in [('A319','CFM56-5B6',0.7),
                ('A319','CFM56-5B7',0.6), ('A320','CFM56-5B4',0.7),
                ('A321','CFM56-5B3',0.9)]:
            off = get_takeoff_thrust(aircraft, engine, 31, 59)
            on = get_takeoff_thrust(aircraft, engine, 31, 59, apu_on=True)
            self.assertAlmostEqual(on['value'] - off['value'], delta)

    def test_toliss_a321_cfm_supersedes_odm_and_pw_missing(self):
        self.assertEqual(
            get_takeoff_thrust('A321', 'CFM56-5B3', 20, 0, assumed_temp=45)['value'],
            93.7,
        )
        self.assertIsNone(get_takeoff_thrust('A20N', 'PW1127G-JM', 20, 0))
        self.assertIsNone(get_takeoff_thrust('A21N', 'PW1130G-JM', 20, 0))


if __name__ == '__main__':
    unittest.main()
