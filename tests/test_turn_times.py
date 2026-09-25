"""Minimum turn projection uses station clocks, preserves block and completed legs."""
import sys
from pathlib import Path
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from turn_times import project_day, project_sequence


def leg(origin, dest, out, incoming):
    return dict(origin=origin, destination=dest, dep_local=out, arr_local=incoming)


class Turns(unittest.TestCase):
    def test_next_day_rest_and_following_connection(self):
        days = [dict(duty_day=1, release='2230', hotel_rest='10.00', legs=[leg('A','B','2000','2200')]),
                dict(duty_day=2, report='0830', legs=[leg('B','C','0930','1100'),leg('C','A','1130','1300')])]
        result = project_sequence(days, {1:{0:{'actual_arrival_local':'23:45','completed_flight':True}}})
        self.assertEqual(result[2,0]['est_out'], '11:15')
        self.assertEqual(result[2,0]['est_in'], '12:45')
        self.assertEqual(result[2,1]['est_out'], '13:15')
        self.assertIn('Rest', result[2,0]['turn_reason'])

    def test_long_rest_absorbs_delay_and_dates_preserve_whole_days(self):
        days = [dict(duty_day=1, release='2230', hotel_rest='34.00', legs=[leg('A','B','2000','2200')]),
                dict(duty_day=2, report='0830', legs=[leg('B','A','0930','1100')])]
        result = project_sequence(days, {1:{0:{'actual_arrival_delay':90,'completed_flight':True}}})
        self.assertEqual(result[2,0]['turn_delay_minutes'], 0)
        result = project_sequence(days, {1:{0:{'actual_arrival_delay':1500,'completed_flight':True}}})
        self.assertEqual(result[2,0]['est_out'], '10:30')

    def test_short_turn_and_cascade(self):
        legs = [leg('SFO','PHX','0800','1000'), leg('PHX','DCA','1045','1700'), leg('DCA','PHX','1740','2000')]
        result = project_day(legs, {0:{'est_in':'10:40'}})
        self.assertEqual(result[1]['est_out'], '11:10')
        self.assertEqual(result[1]['est_in'], '17:25')
        self.assertEqual(result[2]['est_out'], '17:55')

    def test_exact_turn_and_existing_later_estimate(self):
        legs = [leg('A','B','0800','1000'), leg('B','A','1030','1200')]
        self.assertEqual(project_day(legs, {})[1]['turn_delay_minutes'], 0)
        self.assertEqual(project_day(legs, {1:{'est_out':'11:00','est_in':'12:30'}})[1]['est_out'], '11:00')

    def test_midnight_and_completed(self):
        legs = [leg('A','B','2200','2350'), leg('B','A','0010','0200')]
        result = project_day(legs, {0:{'actual_arrival_local':'00:05','completed_flight':True}})
        self.assertEqual(result[1]['est_out'], '00:35')
        result = project_day(legs, {1:{'completed_flight':True}})
        self.assertEqual(result[1]['est_out'], '00:10')

    def test_disconnected_and_missing_times(self):
        legs = [leg('A','B','0800','1000'), leg('C','A','1010','1200')]
        self.assertEqual(project_day(legs, {})[1]['turn_delay_minutes'], 0)
        legs[0]['arr_local'] = ''
        self.assertEqual(project_day(legs, {})[1]['turn_delay_minutes'], 0)


if __name__ == '__main__':
    unittest.main()
