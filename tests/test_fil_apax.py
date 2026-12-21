"""FIL has distinct crew, aircraft and passenger sources."""
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from fil_apax import connections, details
from fos_pages import build_fil_page, flightkeys_context
from release_schedule import using_schedule


def flight(number, origin, destination, departure, arrival, tail="N123NC"):
    return dict(flight_number=number, origin=origin, destination=destination, tail_number=tail,
                ofp_est_out_utc=departure, ofp_est_in_utc=arrival, airline_icao="NAC",
                crew=["CA A Pilot", "FO B Pilot", "FA C Crew"], fin="123", customer_load="100")


class FilTests(unittest.TestCase):
    def setUp(self):
        self.a = flight("10", "JFK", "BOS", "2026-12-21T01:00Z", "2026-12-21T02:00Z")
        self.b = flight("20", "BOS", "DEN", "2026-12-21T03:00Z", "2026-12-21T07:00Z")
        self.c = flight("30", "DEN", "LAX", "2026-12-21T08:00Z", "2026-12-21T10:30Z")
        self.legs = [self.a, self.b, self.c]
        self.seq = dict(seq="123", duty_days=[
            dict(duty_day=1, legs=[self.a, self.b], hotel="DEN TEST"),
            dict(duty_day=2, legs=[self.c])])
        for index, leg in enumerate(self.legs):
            leg.update(seq="123", base="JFK", pbs_duty_day=1 if index < 2 else 2,
                       pbs_leg_index=index % 2)
        self.zones = dict(JFK="America/New_York", BOS="America/New_York",
                          DEN="America/Denver", LAX="America/Los_Angeles")

    def info(self, leg):
        return details(leg, self.legs, [self.seq], str, self.zones.get)

    def test_aircraft_swap_keeps_crew_only(self):
        self.b["tail_number"] = "N456NC"
        self.assertNotIn("next", self.info(self.a))
        self.assertEqual(self.info(self.b)["sources"], ("10", "10"))
        self.b["crew"][-1] = "FA New Crew"
        self.assertEqual(self.info(self.b)["sources"], ("10", "--"))

    def test_domicile_overnight_and_local_date(self):
        info = self.info(self.a)
        self.assertEqual(info["sources"], ("ORIG", "--"))
        self.assertEqual(info["next"]["day"], "20DEC")
        self.assertEqual(info["next"]["out"], ("EST", "2200"))
        self.assertEqual(info["next"]["in"], ("EST", "0000"))
        self.c["crew"] = []
        self.assertEqual(self.info(self.c)["sources"], ("HOTEL", "--"))

    def test_ambiguous_unknown_and_wrong_station(self):
        self.legs.append(dict(self.b))
        self.assertNotIn("next", self.info(self.a))
        self.legs.pop()
        self.b["origin"] = "LAX"
        self.assertNotIn("next", self.info(self.a))
        self.a["tail_number"] = ""
        self.assertNotIn("next", self.info(self.a))

    def test_counts(self):
        self.assertEqual(connections("100", None, "NAC", "DEN"), "30")
        self.assertEqual(connections("100", None, "NAC", "JFK"), "5")
        self.assertEqual(connections("100", 0, "NAC", "DEN"), "0")
        self.assertEqual(connections("100", "19", "NAC", "DEN"), "19")
        self.assertEqual(connections("--", None, "NAC", "DEN"), "--")

    def test_printed_status_and_fin(self):
        self.a.update(actual_times={"out":"2026-12-21T01:04Z"}, connecting_pax=19,
                      est_in="21:03", pairing_sched_out="20:00", pairing_sched_in="21:00")
        self.b.update(actual_times={"out":"2026-12-21T03:02Z"}, pairing_sched_out="22:00",
                      pairing_sched_in="00:00")
        self.a["fil_apax"] = self.info(self.a)
        root = ET.fromstring("""<OFP><general><flight_number>10</flight_number></general>
          <origin><iata_code>JFK</iata_code></origin><destination><iata_code>BOS</iata_code></destination>
          <times><orig_timezone>-5</orig_timezone><dest_timezone>-5</dest_timezone>
          <sched_out>1797814800</sched_out><sched_in>1797818400</sched_in></times></OFP>""")
        with using_schedule(self.a), patch("release_schedule.schedule_rows", return_value=[]):
            page = build_fil_page(root, flightkeys_context(root))
        self.assertIn("OUT 2004 2000 EST 2103 2100 100   19 123 ORIG", page)
        self.assertIn("FIL 20/20DEC", page)
        self.assertIn("OUT 2202 2200 EST 0000 0000 100   30 123 10", page)
        self.assertNotIn("ESTIMATED CONNECTING PASSENGERS", page)
        self.assertNotIn("30*", page)
