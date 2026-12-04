"""Shared fleet schema and compatibility of the common lookup interface."""
import unittest

from fleet_thrust_tables import TAKEOFF_THRUST_TABLES
from SPEEDOTHER import get_takeoff_thrust, get_speed_other, get_reduced_thrust_n1


class FleetThrustTablesTests(unittest.TestCase):
    def test_every_entry_has_common_fields_and_numeric_grids(self):
        for identity, entry in TAKEOFF_THRUST_TABLES.items():
            with self.subTest(identity=identity):
                self.assertEqual(len(identity), 2)
                self.assertEqual(entry['schema_version'], 1)
                self.assertIn(entry['param'], {'N1', 'EPR'})
                self.assertTrue(entry['source'])
                for name in ('toga', 'flex', 'flex_by_oat', 'derates', 'ratings',
                             'axes', 'interpolation'):
                    self.assertIsInstance(entry[name], dict)
                self.assertTrue(entry['axes']['pressure_altitude_ft'])
                for grid in (entry['toga'], entry['flex']):
                    for altitude, curve in grid.items():
                        self.assertIsInstance(altitude, (int, float))
                        self.assertTrue(all(isinstance(t, (int, float)) for t in curve))

    def test_common_737_interface_matches_existing_api(self):
        for aircraft, engine in [('B738', 'CFM56-7B26'), ('B38M', 'LEAP-1B27')]:
            for pa in (-1000, 0, 1500, 10000):
                for oat in (10, 27, 40):
                    for rating in (26, 27):
                        with self.subTest(aircraft=aircraft, pa=pa, oat=oat, rating=rating):
                            old = get_speed_other(aircraft, oat=oat, altitude=pa,
                                                  thrust_rating=rating)
                            new = get_takeoff_thrust(aircraft, engine, oat, pa,
                                                    thrust_rating=rating)
                            self.assertEqual(new['value'], old['n1'])
                            reduced = get_reduced_thrust_n1(aircraft, rating, 55, pa, oat=oat)
                            flex = get_takeoff_thrust(aircraft, engine, oat, pa,
                                                     assumed_temp=55, thrust_rating=rating)
                            if rating == 27:
                                self.assertIsNone(reduced)
                                self.assertIsNone(flex)
                            else:
                                self.assertEqual(flex['value'], reduced['n1'])
        self.assertIsNone(get_takeoff_thrust('B738', 'LEAP-1B27', 20, 0))

    def test_common_md_interface_preserves_rating_and_packs(self):
        for aircraft in ('MD80', 'MD83', 'MD88', 'S80'):
            for rating in ('normal', 'max'):
                old = get_speed_other('MD83', oat=27, altitude=1500, md8x_rating=rating)
                new = get_takeoff_thrust(aircraft, 'JT8D-219', 27, 1500,
                                         md8x_rating=rating)
                self.assertEqual(new['value'], old['epr'])
                packs = get_takeoff_thrust(aircraft, 'JT8D-219', 27, 1500,
                                           md8x_rating=rating, packs_off=True)
                self.assertEqual(packs['value'], round(old['epr'] + .02, 2))


if __name__ == '__main__':
    unittest.main()
