"""Network filters/sorts use published local clocks, including overnight windows."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from network_search import search_network


class NetworkBrowseTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / 'routes.csv'
        with self.path.open('w', newline='') as stream:
            writer = csv.writer(stream)
            writer.writerow([''] * 16)
            for number, departure, block in [('100', '0600', '0200'), ('200', '1200', '0100'), ('300', '2200', '0300'), ('400', '', '')]:
                writer.writerow(['DOM', '320/D', '321N', number, str(int(number)+1), 'MIA', 'LAX', '', '', departure, '1500', block, '1600', '2300', block, 'NAC'])

    def search(self, **filters):
        return search_network({'origin': 'MIA', **filters}, self.path)

    def test_inclusive_daytime_and_open_bounds(self):
        self.assertEqual([r['flight'] for r in self.search(departure_from='06:00', departure_to='12:00')['results']], ['100', '200'])
        self.assertEqual(self.search(departure_from='1200')['total'], 2)
        self.assertEqual(self.search(departure_to='0600')['total'], 1)

    def test_overnight_window_excludes_missing_clocks(self):
        rows = self.search(departure_from='21:00', departure_to='07:00')['results']
        self.assertEqual({r['flight'] for r in rows}, {'100', '300'})
        self.assertEqual(self.search(departure_from='06:00', departure_to='06:00')['total'], 1)
        ordered = self.search(departure_from='21:00', departure_to='07:00', sort='departure')
        self.assertEqual([r['flight'] for r in ordered['results']], ['300', '100'])

    def test_departure_and_duration_sort_missing_values_last(self):
        self.assertEqual([r['flight'] for r in self.search(sort='departure')['results']], ['100', '200', '300', '400'])
        self.assertEqual([r['flight'] for r in self.search(sort='block')['results']], ['200', '100', '300', '400'])

    def test_exact_filters_and_facets_survive_time_window(self):
        data = self.search(departure_from='2100', operator='NAC', fleet='320/D')
        self.assertEqual(data['total'], 1)
        self.assertEqual(data['operator'], ['NAC'])
        self.assertEqual(data['fleet'], ['320/D'])
        self.assertEqual(self.search(flight='999')['total'], 0)

    def test_eqp_and_division_filters_are_independent(self):
        data = self.search(eqp='320', division='/D')
        self.assertEqual(data['total'], 4)
        self.assertEqual(data['eqp'], ['320'])
        self.assertEqual(data['division'], ['D'])
        self.assertTrue(all((row['eqp'], row['division']) == ('320', 'D') for row in data['results']))
        self.assertEqual(self.search(eqp='320', division='I')['total'], 0)

    def test_invalid_inputs_are_rejected(self):
        for value in ['24:00', '12:60', '900', 'noon', '<script>']:
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'Departure times'):
                self.search(departure_from=value)
        with self.assertRaisesRegex(ValueError, 'sort'):
            self.search(sort='unknown')
        with self.assertRaisesRegex(ValueError, 'page'):
            self.search(page='abc')

    def test_pagination_preserved(self):
        self.assertEqual(self.search(page=1)['results'], [])
        self.assertEqual(self.search(page=-1)['page'], 0)


if __name__ == '__main__':
    unittest.main()
