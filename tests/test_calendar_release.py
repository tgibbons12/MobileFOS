"""Connected overnight flights must count each midnight once."""
import unittest
import pbs_parser

class ReleaseCalendar(unittest.TestCase):
    def test_sequence_193484_tucson_release_is_day_two(self):
        day = dict(duty_day=1, report='1741', release='0121', legs=[
            dict(da='1/1',origin='LGA',destination='MSP',dep_local='1841',arr_local='2039',dep_z='1841',arr_z='2139',block='2.58'),
            dict(da='1/2',origin='MSP',destination='TUS',dep_local='2220',arr_local='0051',dep_z='2320',arr_z='0251',block='3.31')])
        self.assertEqual(list(pbs_parser.duty_leg_calendar_days(day)), [(1,1),(1,2)])
        self.assertEqual(pbs_parser.duty_release_calendar_day(day),2)
        self.assertEqual(pbs_parser.sequence_calendar_days(dict(duty_days=[day])),2)

    def test_midnight_connection_with_repeated_marker(self):
        day=dict(duty_day=5,release='0115',legs=[
            dict(da='5/5',origin='TUS',destination='PHX',dep_local='2139',arr_local='2254',dep_z='2039',arr_z='2154'),
            dict(da='5/5',origin='PHX',destination='LAX',dep_local='0016',arr_local='0045',dep_z='2316',arr_z='0045')])
        self.assertEqual(list(pbs_parser.duty_leg_calendar_days(day)),[(5,5),(6,6)])
        self.assertEqual(pbs_parser.duty_release_calendar_day(day),6)

    def test_westward_clock_change_does_not_add_day(self):
        day=dict(duty_day=5,release='1145',legs=[dict(da='5/5',dep_local='1200',arr_local='1130',dep_z='1200',arr_z='1330')])
        self.assertEqual(pbs_parser.duty_release_calendar_day(day),5)

    def test_rest_gap_first_marker_is_preserved(self):
        day=dict(duty_day=2,release='1500',legs=[dict(da='2/4',dep_local='1200',arr_local='1430',dep_z='1200',arr_z='1430')])
        self.assertEqual(pbs_parser.duty_release_calendar_day(day),4)

if __name__ == '__main__': unittest.main()
