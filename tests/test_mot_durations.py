"""PBS duration fields are hours.minutes, including the reported sequence."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pbs_parser


class MotDurations(unittest.TestCase):
    def setUp(self):
        self.day = dict(report='0510', report_hbt='0610', duty='10.49', legs=[
            dict(dep_local='0610', block='2.32', ground='0.49'),
            dict(dep_local='1031', block='5.58')])

    def test_reported_sequence_published_mot(self):
        self.assertEqual(pbs_parser.mot_for_leg(self.day, 0), '0821')

    def test_unstarted_day_shifts_report_with_auto_delay(self):
        report = pbs_parser.shifted_report_for_day(self.day, '0951', False)
        self.assertEqual(report, '0851')
        self.assertEqual(pbs_parser.mot_for_leg(self.day, 0, report), '1302')

    def test_started_day_cannot_gain_duty_from_delay(self):
        self.assertIsNone(pbs_parser.shifted_report_for_day(self.day, '0951', True))

    def test_missing_duty_fallback_uses_minutes(self):
        self.day.pop('duty')
        self.assertEqual(pbs_parser.mot_for_leg(self.day, 0), '0851')


if __name__ == '__main__':
    unittest.main()
