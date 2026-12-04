"""Captured A32F data supersedes and replaces the legacy ODM grids."""
import unittest
from fleet_thrust_tables import AIRBUS_TAKEOFF_THRUST
from toliss_a32f_thrust_tables import TOLISS_A32F_TAKEOFF_THRUST
from SPEEDOTHER import get_takeoff_thrust


class AirbusCapturedTablesTests(unittest.TestCase):
    def test_only_captured_airbus_engines_and_explicit_neo_aliases(self):
        self.assertEqual(set(AIRBUS_TAKEOFF_THRUST),
                         set(TOLISS_A32F_TAKEOFF_THRUST) |
                         {('A20N', 'LEAP-1A26'), ('A21N', 'LEAP-1A33')})
        for identity, entry in TOLISS_A32F_TAKEOFF_THRUST.items():
            self.assertIs(AIRBUS_TAKEOFF_THRUST[identity], entry)
            self.assertNotIn('odm_bleed', entry)
            self.assertNotIn('odm_hot_extension', entry)

    def test_removed_variants_have_no_odm_fallback(self):
        for aircraft, engine in [('A319', 'CFM56-5A5'), ('A320', 'CFM56-5A1'),
                                 ('A320', 'CFM56-5A3'), ('A321', 'V2500')]:
            self.assertIsNone(get_takeoff_thrust(aircraft, engine, 20, 0))

    def test_new_a319_capture_is_loaded(self):
        result = get_takeoff_thrust('A319', 'V2524-A5', 10, -1000)
        self.assertEqual(result['param'], 'EPR')
        self.assertEqual(result['value'], 1.35)
        self.assertEqual(get_takeoff_thrust('A319', 'CFM56-5B6', 10, -1000)['value'], 84.5)
        self.assertEqual(get_takeoff_thrust('A319', 'CFM56-5B7', 10, -1000)['value'], 89.3)


if __name__ == '__main__':
    unittest.main()
