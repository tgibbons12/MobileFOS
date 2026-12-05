"""Pioneer's PFT-117 manual zone report replaces the cabin zone report on PFT legs."""
import io
import os
import unittest
import xml.etree.ElementTree as ET

import cabin_zone_report as czr

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "frontier_den_fll.xml")


def _root(actype="A320"):
    root = ET.parse(FIXTURE).getroot()
    root.find("general/icao_airline").text = "PFT"
    root.find("aircraft/icaocode").text = actype
    return root


class PioneerZoneReport(unittest.TestCase):
    def test_zones_follow_seats_and_add_up(self):
        total, children, zones = czr.pioneer_zone_counts(_root())
        self.assertEqual(sum(zones), total)
        self.assertTrue(all(0 <= c <= z for c, z in zip(children, zones)))
        self.assertGreater(zones[1], zones[0])          # zone 2 has the most A320 seats

    def test_pft_gets_the_pioneer_form(self):
        from pypdf import PdfReader
        pdf = czr.build_cabin_zone_report(_root("A321"), "PFT")
        page = PdfReader(io.BytesIO(pdf)).pages[0]
        self.assertEqual([round(float(v)) for v in page.mediabox[2:]], [612, 792])
        self.assertEqual(czr._pioneer_variant(_root("A21N")), "A321")


if __name__ == "__main__":
    unittest.main()
