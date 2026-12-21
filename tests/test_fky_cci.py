"""FlightKeys consumes the stored MobileCCI operating data, even after an OFP change."""
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import Mock, patch

import fos_pages
import simbrief_ofp
from release_schedule import using_schedule

XML = """<OFP>
<general><flight_number>86</flight_number></general>
<origin><iata_code>JFK</iata_code><gate>b17</gate></origin>
<destination><iata_code>BCN</iata_code><gate>T12</gate></destination>
<times><sched_out>1734739200</sched_out><sched_in>1734768000</sched_in>
<est_out>1734739200</est_out><est_in>1734768000</est_in>
<orig_timezone>-5</orig_timezone><dest_timezone>1</dest_timezone></times>
<crew><cpt>TEST CAPTAIN</cpt><fo>TEST PILOT</fo><pu>IGNORE PU</pu>
<fa>FIRST PERSON</fa><fa>SECOND PERSON</fa><fa>THIRD PERSON</fa></crew>
<weights><pax_count>155</pax_count></weights></OFP>"""


class FlightKeysCCI(unittest.TestCase):
    def imported(self, xml=XML):
        with patch("simbrief_ofp.requests.get", return_value=Mock(text=xml)):
            return simbrief_ofp.fetch_ofp_leg_fields("fixture")

    def test_snapshot_and_local_rollover(self):
        leg = self.imported()
        self.assertEqual(leg["dep_gate"], "B17")
        self.assertEqual(leg["arr_gate"], "T12")
        self.assertEqual(len(leg["crew"]), 5)
        leg.update(base="JFK", seq="45231", dep_gate="D18",
                   actual_times={"out":"2024-12-21T00:15:00Z"})
        root = ET.fromstring(XML.replace("TEST CAPTAIN", "OTHER CAPTAIN"))
        with using_schedule(leg):
            ctx = fos_pages.flightkeys_context(root)
            page = fos_pages.build_nsc_page(root, ctx, mot="21:45 (L)")
            self.assertEqual(ctx["CA"], "Test Captain")
            self.assertIn("1915/20", page)
            self.assertIn("0900/21", page)
            self.assertIn("D18", page)
            self.assertIn("T12", page)
            self.assertIn("45231", page)
            self.assertIn("2145", page)
            for member in fos_pages.cci_roster(leg):
                self.assertIn(member["name"], page)
                self.assertIn(member["emp"], page)
            self.assertNotIn("IGNORE", page)
            fi = fos_pages.build_fi_page(root, ctx)
            self.assertIn("CAPT CAPTAIN T", fi)
            fil = fos_pages.build_fil_page(root, ctx)
            self.assertIn("155", fil)
            self.assertNotIn("ICT SKD", fil)
            self.assertNotIn("HOTEL", fil)
        self.assertNotIn("roster", fos_pages.flightkeys_context(root))

    def test_missing_assignments_are_not_invented(self):
        root = ET.fromstring(XML)
        with using_schedule(dict(flight_number="86")):
            ctx = fos_pages.flightkeys_context(root)
            nsc = fos_pages.build_nsc_page(root, ctx)
            self.assertIn("CREW NOT AVAILABLE", nsc)
            self.assertNotIn("Test Captain", nsc)
            self.assertIn("GATES --  /--", fos_pages.build_fi_page(root, ctx))

    def test_fractional_offsets_and_placeholder_fields(self):
        leg = self.imported(XML.replace("-5</orig", "5.5</orig").replace("b17", "N/A")
                            .replace("TEST CAPTAIN", "..... ."))
        self.assertEqual(leg["sched_out"], "05:30")
        self.assertNotIn("dep_gate", leg)
        self.assertEqual(len(leg["crew"]), 4)
