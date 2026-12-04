"""767 CF6 reduced-thrust regressions from cargo FCOM PI.10.13-.14."""
import unittest
from SPEEDOTHER import get_takeoff_thrust


class AssumedTemperature767(unittest.TestCase):
    def thrust(self, oat, at, altitude=0, **kwargs):
        return get_takeoff_thrust('B763', 'CF6-80C2B6F', oat, altitude,
                                  assumed_temp=at, **kwargs)

    def test_published_actual_oat_and_assumed_temperature_cells(self):
        # Same AT, different actual OAT: ordinary takeoff lookup cannot do this.
        self.assertEqual(self.thrust(25, 45)['value'], 104.1)
        self.assertEqual(self.thrust(30, 45)['value'], 104.9)
        self.assertEqual(self.thrust(15, 45)['value'], 102.4)
        self.assertEqual(self.thrust(55, 60)['value'], 104.3)

    def test_miami_interpolation(self):
        # OAT 27 / AT 47; interpolated from four FCOM cells, at sea level.
        self.assertEqual(self.thrust(27, 47)['value'], 103.9)
        self.assertEqual(self.thrust(27, 47, packs_off=True)['value'], 104.2)

    def test_altitude_and_pack_adjustments(self):
        self.assertEqual(self.thrust(25, 50, 4000)['value'], 102.5)
        self.assertEqual(self.thrust(25, 50, 4000, packs_off=True)['value'], 102.9)
        self.assertEqual(self.thrust(25, 50, 8000)['value'], 101.7)
        self.assertEqual(self.thrust(25, 50, 8000, packs_off=True)['value'], 102.2)

    def test_published_minimum_and_blank_cells(self):
        self.assertIsNone(self.thrust(25, 25))
        self.assertIsNone(self.thrust(25, 29))  # Below minimum AT at sea level.
        self.assertIsNone(self.thrust(55, 57))  # Blank corner; no clamping.
        self.assertIsNone(self.thrust(25, 75))
        self.assertIsNone(self.thrust(25, 45, 9000))
        self.assertIsNone(self.thrust(25, 70))  # Below minimum permitted N1.
        self.assertIsNone(self.thrust(None, 47))
        self.assertIsNone(self.thrust(float('nan'), 47))

    def test_derated_assumed_temperature_requires_its_own_source(self):
        for rating in ('TO1', 'TO2'):
            self.assertIsNone(self.thrust(27, 47, derate=rating))
        for rating, expected in ((None, 108.0), ('TO1', 104.4), ('TO2', 100.3)):
            self.assertEqual(get_takeoff_thrust('B763', 'CF6-80C2B6F', 20, 0,
                                              derate=rating)['value'], expected)

    def test_freighter_alias_and_757_unchanged(self):
        for code in ('B76F', 'B763F'):
            self.assertEqual(get_takeoff_thrust(code, 'CF6-80C2B6F', 25, 0,
                                              assumed_temp=45)['value'], 104.1)
        self.assertEqual(get_takeoff_thrust('B752', 'RB211-535E4', 20, 0,
                                          assumed_temp=35, derate='TO1')['value'], 1.61)


if __name__ == '__main__':
    unittest.main()
