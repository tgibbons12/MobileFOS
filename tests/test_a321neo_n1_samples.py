import json
import pathlib
import unittest


class A321NeoN1SampleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = pathlib.Path(__file__).resolve().parent.parent / 'a321neo_n1_samples.json'
        cls.data = json.loads(path.read_text())
        cls.rows = cls.data['observations']

    def test_unique_calibration_set(self):
        self.assertEqual(len(self.rows), 11)
        keys = {(row['flight'], row['aircraft_number']) for row in self.rows}
        self.assertEqual(len(keys), 11)

    def test_airframes_provenance_and_duplicate_exclusion(self):
        rows = [row for row in self.rows if isinstance(row.get('source'), dict)]
        self.assertEqual(len(rows), 3)
        ids = {row['source']['message_id'] for row in rows}
        self.assertEqual(len(ids), 3)
        for row in rows:
            self.assertTrue(row['tail'].startswith('N'))
            self.assertTrue(row['source']['search_url'].startswith('https://app.airframes.io/'))
            self.assertFalse(ids.intersection(row['source']['duplicate_message_ids']))
        mismatched = next(row for row in rows if row['flight'] == '2115')
        self.assertEqual(mismatched['source']['airframes_flight_association'], 'AA2311')

    def test_samples_are_identified_as_leap(self):
        self.assertEqual(self.data['aircraft_family'], 'A321NA/A321NX')
        self.assertEqual(self.data['engine_family'], 'LEAP-1A')
        self.assertFalse(self.data['engine_identity_required'])

    def test_apu_on_correction_is_consistently_point_six(self):
        for row in self.rows:
            with self.subTest(flight=row['flight']):
                delta = row['max_n1_apu_on'] - row['max_n1_apu_off']
                self.assertAlmostEqual(delta, 0.6, places=6)

    def test_flex_rows_have_selected_temperature_above_oat(self):
        flex_rows = [row for row in self.rows
                     if row['runway_thrust_mode'] == 'FLEX']
        self.assertEqual(len(flex_rows), 9)
        for row in flex_rows:
            with self.subTest(flight=row['flight']):
                self.assertGreater(row['selected_temperature_c'], row['oat_c'])
                self.assertLess(row['runway_n1'], row['max_n1_apu_off'])

    def test_non_flex_rows_match_their_apu_state(self):
        rows = [row for row in self.rows
                if row['runway_thrust_mode'] == 'MAX-WT']
        self.assertEqual(len(rows), 2)
        for row in rows:
            expected = (row['max_n1_apu_on'] if row['runway_apu'] == 'ON'
                        else row['max_n1_apu_off'])
            self.assertEqual(row['runway_n1'], expected)


if __name__ == '__main__':
    unittest.main()
