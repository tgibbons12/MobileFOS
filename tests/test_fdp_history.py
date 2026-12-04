"""Historical FDP stops at final IN and planned durations do not mix clocks."""
from tests.test_hi117 import server
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import unittest

class FDPHistory(unittest.TestCase):
    def test_completed_yesterday_does_not_keep_accumulating(self):
        day={'duty_day':2,'legs':[{}]}
        details={'fdp_deadline':'2026-10-29T10:11:00Z'}
        groups={(2,0):[SimpleNamespace(data={'actual_times':{'out':'2026-10-28T22:00:00Z','in':'2026-10-29T01:00:00Z'}})]}
        now=datetime(2026,10,30,1,43,tzinfo=timezone.utc)
        self.assertEqual(server._dated_fdp_status(day,groups,details,now),'Final IN 9h 11m before FDP deadline')
        self.assertEqual(server._dated_fdp_status(day,{},details,now),'FDP deadline passed · final IN not recorded')
        groups[(2,0)][0].data['actual_times']['in']='2026-10-29T11:11:00Z'
        self.assertEqual(server._dated_fdp_status(day,groups,details,now),'Final IN 1h 00m after FDP deadline')

    def test_final_in_uses_saved_aircraft_events_on_final_leg(self):
        day = {"duty_day": 2, "legs": [{}, {}]}
        details = {"fdp_deadline": "2026-10-29T10:11:00Z"}
        aircraft = SimpleNamespace(data={"aircraft_state": {"oooi": {
            "OUT": {"occurredAt": "2026-10-28T22:00:00Z"},
            "IN": {"occurredAt": "2026-10-29T01:00:00Z"},
        }}})
        blank = SimpleNamespace(data={})
        now = datetime(2026, 10, 30, tzinfo=timezone.utc)
        self.assertEqual(server._dated_fdp_status(day, {(2, 1): [aircraft, blank]}, details, now),
                         "Final IN 9h 11m before FDP deadline")
        self.assertIn("final IN not recorded",
                      server._dated_fdp_status(day, {(2, 0): [aircraft]}, details, now))

    def details(self, data, leg=None):
        leg=leg or dict(origin='PHL',destination='PLS',dep_local='1000',arr_local='1300')
        row=SimpleNamespace(data={**data,'ffd_first_signed_at':'2026-10-29T13:00:00Z'})
        day=dict(duty_day=3,legs=[leg])
        with patch.object(server,'_seq_pack_meta',return_value={'base':'PHL'}):
            return server._signed_mot_details({'seq':'500'},day,0,{(3,0):[row]})

    def test_lone_delayed_out_cannot_create_23_hour_block(self):
        details=self.details(dict(est_out='1400',sched_out='1000',sched_in='1300'))
        self.assertEqual(details['planned_block_minutes'],180)
        self.assertEqual(details['projected_block_minutes'],180)
        self.assertNotIn('Projected flight time',details['mot_display'])

    def test_both_estimates_and_actuals_remain_authoritative(self):
        self.assertEqual(self.details(dict(est_out='1400',est_in='1600',sched_out='1000',sched_in='1300'))['planned_block_minutes'],120)
        details=self.details(dict(completed_flight={'out':'2026-10-29T14:00:00Z','in':'2026-10-29T16:00:00Z'}))
        self.assertEqual(details['recorded_block_minutes'],120)
        self.assertEqual(details['projected_block_minutes'],0)

    def test_mot_stays_a_time_even_when_limit_metadata_is_exceeded(self):
        projected=self.details(dict(sched_out='0000',sched_in='1000'))
        self.assertTrue(projected['flight_limit_exceeded'])
        self.assertIn('Z',projected['mot_display'])
        self.assertNotIn('limit',projected['mot_display'])
        recorded=self.details(dict(completed_flight={'out':'2026-10-29T00:00:00Z','in':'2026-10-29T10:00:00Z'}))
        self.assertTrue(recorded['flight_limit_exceeded'])
        self.assertNotIn('limit',recorded['mot_display'])

class PublishedBlock(unittest.TestCase):
    def test_pls_roundtrip_uses_six_hours_24_not_delayed_clock_span(self):
        legs=[dict(origin='PHL',destination='PLS',block='3.10',dep_local='1032',arr_local='1342'),
              dict(origin='PLS',destination='PHL',block='3.14',dep_local='1442',arr_local='1756')]
        data=[dict(ffd_first_signed_at='2026-10-29T13:00:00Z',est_out='1032',est_in='1737'),
              dict(est_out='1742',est_in='2056')]
        groups={(3,i):[SimpleNamespace(data=d)] for i,d in enumerate(data)}
        with patch.object(server,'_seq_pack_meta',return_value={'base':'PHL'}):
            result=server._signed_mot_details({'seq':'500'},dict(duty_day=3,legs=legs),0,groups)
        self.assertEqual(result['planned_block_minutes'],384)
        self.assertFalse(result['flight_limit_exceeded'])
        self.assertEqual(result['remaining_minutes'],414) # turn affects MOT, not block
        self.assertNotIn('flight time',result['mot_display'])

if __name__=='__main__':unittest.main()
