import unittest
import xml.etree.ElementTree as ET
from notam_validity import notam_applies_at

class NotamValidityTests(unittest.TestCase):
    def setUp(self):
        self.notam = ET.fromstring('<notam><date_effective>2026-10-09T07:00:00Z</date_effective>'
                                  '<date_expire>2026-10-09T15:00:00Z</date_expire></notam>')

    def test_effective_interval(self):
        for departure, expected in [('2026-10-09T04:40:00Z', False),
                                    ('2026-10-09T07:00:00Z', True),
                                    ('2026-10-09T14:59:59Z', True),
                                    ('2026-10-09T15:00:00Z', False),
                                    ('2026-10-10T04:40:00Z', False)]:
            with self.subTest(departure=departure):
                self.assertEqual(notam_applies_at(self.notam, departure), expected)

    def test_unix_departure(self):
        self.assertFalse(notam_applies_at(self.notam, '1791520800'))

    def test_missing_and_bad_dates_preserve_existing_behavior(self):
        self.assertTrue(notam_applies_at(self.notam, None))
        self.assertTrue(notam_applies_at(ET.fromstring('<notam/>'), '2026-10-09T04:40:00Z'))
        self.notam.find('date_effective').text = 'INVALID'
        self.assertTrue(notam_applies_at(self.notam, '2026-10-09T04:40:00Z'))

if __name__ == '__main__':
    unittest.main()
