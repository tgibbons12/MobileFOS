from tests.test_hi117 import server
import unittest

class ArrivalBlock(unittest.TestCase):
    def test_pls_return_does_not_add_arrival_delay_twice(self):
        leg=dict(origin='PLS',destination='PHL',dep_local='1442',arr_local='1756',block='3.14')
        data=dict(dep_date='10/29/26',est_out='1839',est_in='0157',flight_time='03:20')
        delay=server._block_arrival_delay(leg,data)
        result=server.turn_times.project_day([leg],{0:{**data,'actual_arrival_delay':delay}})[0]
        self.assertEqual(result['est_out'],'18:39')
        self.assertEqual(result['est_in'],'21:59')
        self.assertEqual(result['arrival_day_offset'],0)
        record={**leg,**data,'est_in':result['est_in'],'arr_date':'10/30/26','sched_out':'1442'}
        self.assertEqual(server._arrival_card_date(record),'10/29/26')

    def test_timezone_crossing_and_overnight(self):
        leg=dict(origin='SFO',destination='PHL',dep_local='2000',arr_local='0400',block='5.00')
        data=dict(dep_date='10/29/26',est_out='2300',flight_time='05:00')
        delay=server._block_arrival_delay(leg,data)
        result=server.turn_times.project_day([leg],{0:{**data,'actual_arrival_delay':delay}})[0]
        self.assertEqual(result['est_in'],'07:00')

    def test_simbrief_overnight_arrival_preserves_next_day_rest(self):
        inbound = dict(origin='MIA', destination='BOG', dep_local='2001', arr_local='2338')
        data = dict(dep_date='11/05/26', est_out='22:55', est_in='02:26',
                    ofp_est_out_utc='2026-11-05T03:55:00Z',
                    ofp_est_in_utc='2026-11-05T07:26:00Z', flight_time='03:45')
        days = [
            dict(duty_day=1, release='0008', legs=[inbound]),
            dict(duty_day=2, report='1415', legs=[
                dict(origin='BOG', destination='MIA', dep_local='1515', arr_local='1901'),
                dict(origin='MIA', destination='LGA', dep_local='2109', arr_local='2359'),
            ]),
        ]
        delay = server._block_arrival_delay(inbound, data)
        result = server.turn_times.project_sequence(days, {1: {0: {
            **data, 'actual_arrival_delay': delay,
        }}})
        self.assertEqual(result[1, 0]['est_in'], '02:26')
        self.assertEqual(result[2, 0]['est_out'], '15:15')
        self.assertEqual(result[2, 1]['est_out'], '21:09')


    def test_in_without_out_does_not_replace_overnight_estimate(self):
        record = dict(origin='MIA', destination='BOG', dep_date='11/05/26',
                      est_out='22:55', est_in='02:26',
                      actual_times={'in': '2026-11-04T19:26:00Z'})
        self.assertIsNone(server._recorded_arrival(record))
        self.assertIn('2:26 AM', server._arrival_time_html(record))
        self.assertEqual(server._arrival_card_date(record), '11/05/26')


if __name__=='__main__':unittest.main()
