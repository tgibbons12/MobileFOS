import os
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FOS_ENV", "development")
os.environ.setdefault("SECRET_KEY", "mobilecci-reference-test-only")
import server


class MobileCciReferenceFormattingTests(unittest.TestCase):
    def test_unsigned_noon_delay_moves_provisional_mot(self):
        day = dict(report='0510', report_hbt='0610', duty='10.49', legs=[
            dict(origin='MSP', dep_local='0610'), dict(origin='PHL', dep_local='1031')])
        row = SimpleNamespace(data=dict(sched_out='06:10', est_out='1200'))
        report = server._day_report_override(day, lambda leg: row if leg is day['legs'][0] else None)
        self.assertEqual(report, '1100')
        self.assertEqual(server.pbs_parser.mot_for_leg(day, 0, report), '1411')
        day['legs'][0]['est_out'] = '1200'
        self.assertEqual(server._day_report_override(day, lambda leg: None), '1100')
        row.data['fit_for_duty'] = True
        self.assertIsNone(server._day_report_override(day, lambda leg: row))
        with patch.object(server, '_day_ffd_start', return_value=server._ffd_instant('2026-10-28T10:10:00Z')):
            self.assertEqual(server._day_report_override(day, lambda leg: row), '0510')

    def test_compact_auto_delay_clocks_match_scheduled_format(self):
        record = dict(sched_out="06:10", sched_in="09:42",
                      est_out="0951", est_in="1323", auto_turn={})
        self.assertIn('class="est-time late">9:51 AM<', server._departure_time_html(record))
        self.assertIn('class="est-time late">1:23 PM<', server._arrival_time_html(record))
        self.assertIn('class="sched-time superseded">6:10 AM<', server._departure_time_html(record))
        self.assertNotIn('superseded', server._station_time_html("0610", "06:10", "0610"))
        self.assertEqual(server._clock_12h("0005"), "12:05 AM")
        self.assertEqual(server._clock_12h("1230"), "12:30 PM")

    def test_flight_card_clock_uses_twelve_hour_time(self):
        self.assertEqual(server._clock_12h("00:05"), "12:05 AM")
        self.assertEqual(server._clock_12h("12:30"), "12:30 PM")
        self.assertEqual(server._clock_12h("16:28"), "4:28 PM")

    def test_station_time_html_uses_flight_schedule(self):
        rendered = server._station_time_html("14:26", "16:28", "17:00")
        self.assertIn('class="sched-time superseded">4:28 PM<', rendered)
        self.assertIn('>5:00 PM<', rendered)
        self.assertNotIn('>2:26 PM<', rendered)

    def test_scheduled_label_stays_visible_on_time_and_without_pairing(self):
        rendered = server._station_time_html("", "16:28", "")
        self.assertIn('class="sched-time">4:28 PM<', rendered)
        self.assertNotIn('superseded', rendered)
        fallback = server._station_time_html("14:26", "", "17:00")
        self.assertIn('class="sched-time superseded">2:26 PM<', fallback)

    def test_actual_departure_and_arrival_projection_keep_scheduled_labels(self):
        record = dict(pairing_sched_out="14:26", sched_out="16:28",
                      actual_out_local="17:00", pairing_sched_in="18:00",
                      sched_in="19:00", actual_arrival_projection_local="20:00")
        self.assertIn('class="sched-time superseded">4:28 PM<',
                      server._departure_time_html(record))
        self.assertIn('class="sched-time superseded">7:00 PM<',
                      server._arrival_time_html(record))

    def test_pilot_facing_codes_use_iata(self):
        self.assertEqual(server._display_airline_iata("NAC"), "NC")
        self.assertEqual(server._display_airline_iata("NC"), "NC")
        self.assertEqual(server._airport_iata("KDCA"), "DCA")
        self.assertEqual(server._airport_iata("KMCO"), "MCO")
        self.assertEqual(server._airport_iata("ONT"), "ONT")

    def test_reference_font_weights_and_mot_layout_are_in_template(self):
        self.assertIn(".leg-pill{flex:0 0 auto;font-family:inherit;font-size:15px;font-weight:400", server.FOS_TEMPLATE)
        self.assertIn(".leg-pill.selected{background:var(--blue);color:#fff;font-weight:500", server.FOS_TEMPLATE)
        self.assertIn('<span>Mandatory off time</span><span class="mot-time"', server.FOS_TEMPLATE)
        self.assertIn(".mot-scorecard .desc{font-size:15px;color:var(--value);}", server.FOS_TEMPLATE)


if __name__ == "__main__":
    unittest.main()
