import os
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("FOS_ENV", "development")
os.environ.setdefault("SECRET_KEY", "mobilecci-reference-test-only")
import server


class MobileCciReferenceFormattingTests(unittest.TestCase):
    def test_flight_card_clock_uses_twelve_hour_time(self):
        self.assertEqual(server._clock_12h("00:05"), "12:05 AM")
        self.assertEqual(server._clock_12h("12:30"), "12:30 PM")
        self.assertEqual(server._clock_12h("16:28"), "4:28 PM")

    def test_station_time_html_formats_current_and_original_times(self):
        rendered = server._station_time_html("14:26", "16:28", "")
        self.assertIn(">4:28 PM<", rendered)
        self.assertIn(">2:26 PM<", rendered)
        self.assertIn("superseded", rendered)

    def test_pilot_facing_codes_use_iata(self):
        self.assertEqual(server._display_airline_iata("NAC"), "NC")
        self.assertEqual(server._display_airline_iata("NC"), "NC")
        self.assertEqual(server._airport_iata("KDCA"), "DCA")
        self.assertEqual(server._airport_iata("KMCO"), "MCO")
        self.assertEqual(server._airport_iata("ONT"), "ONT")

    def test_reference_font_weights_and_mot_layout_are_in_template(self):
        self.assertIn(".leg-pill{flex:0 0 auto;font-family:inherit;font-size:14px;font-weight:400", server.FOS_TEMPLATE)
        self.assertIn(".leg-pill.selected{background:var(--blue);color:#fff;font-weight:500", server.FOS_TEMPLATE)
        self.assertIn('<span>Mandatory Off Time</span><span class="mot-time"', server.FOS_TEMPLATE)
        self.assertIn(".mot-scorecard .desc{font-size:13px;color:var(--value);}", server.FOS_TEMPLATE)


if __name__ == "__main__":
    unittest.main()
