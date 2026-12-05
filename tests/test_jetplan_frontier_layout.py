"""JetPlan release pages laid out like the Frontier dispatch release."""
import os
import unittest
import xml.etree.ElementTree as ET

import release_engine  # noqa: F401  (installs the tkinter stub)
import MASTERLOG_JetPlan as jp

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "frontier_den_fll.xml")


class FrontierFlightPlanPage(unittest.TestCase):
    def setUp(self):
        self.root = ET.parse(FIXTURE).getroot()
        self.page = jp._build_frontier_flight_plan_page(self.root, {
            "airline_display": "FRONTIER AIRLINES", "flight_number": "384",
            "origin": "KDEN", "origin_iata": "DEN", "destination": "KFLL", "destination_iata": "FLL",
            "aircraft_reg": "N951FR", "aircraft_type": "A319-112", "rls": "2"})

    def test_header_and_fuel_table(self):
        self.assertIn("PLAN 002", self.page)
        self.assertIn("CI 04", self.page)
        self.assertIn("FUEL REMAINING AT DESTINATION 0079", self.page)
        self.assertRegex(self.page, r"FOB\s+025502")       # takeoff fuel, not ramp
        self.assertNotRegex(self.page, r"SOW\s+093053\s+093053")

    def test_fpl_one_field_per_line(self):
        lines = self.page.splitlines()
        self.assertIn("(FPL-FFT384-IS", lines)
        self.assertIn("-KDEN1305", lines)
        self.assertTrue(all(len(l) <= 63 for l in lines if l.startswith(("-", " ")) and "FPL" not in l))

    def test_navlog_origin_row_and_hundreds(self):
        self.assertRegex(self.page, r"KDEN\s+N39 51.7\s+W104 40.4\s+\.\.\. \.\.\.\s+ORIGIN\s+00255")
        self.assertRegex(self.page, r"117.9\s+CL 235001 M54 158 157 003 CL\s+001 00.01 00253")
        self.assertRegex(self.page, r"35 121013 M54 099 098 020 422 003 00.22 00221")


if __name__ == "__main__":
    unittest.main()


class AircraftStatusAndMetw(unittest.TestCase):
    def test_approach_category_by_type(self):
        self.assertEqual(jp._approach_cat("A319"), "CAT IIIB")
        self.assertEqual(jp._approach_cat("B738"), "CAT IIIA")
        self.assertEqual(jp._approach_cat("E175"), "CAT II")
        self.assertEqual(jp._approach_cat("E55P"), "CAT I")

    def test_metw_uses_driftdown_tables(self):
        import oei_driftdown
        root = ET.parse(FIXTURE).getroot()
        self.assertEqual(oei_driftdown.metw(root, 161100)[0], 161100)   # no terrain
        for f in root.findall("navlog/fix"):
            ET.SubElement(f, "mora").text = "25000" if f.findtext("ident") == "TOC" else "4000"
        w, fix, alt = oei_driftdown.metw(root, 161100, None, -5)
        self.assertEqual((fix, alt), ("TOC", 25000))
        self.assertLess(w, 161100)


class SeparateWeightBalance(unittest.TestCase):
    def test_jetplan_writes_wb_report_outside_the_release(self):
        import io
        from pypdf import PdfReader
        extras = {}
        rls, _, _ = release_engine.generate_release_pdfs(
            "123", ofp_format="jetplan", report_type="TLR", ofp_xml=open(FIXTURE).read(), extras=extras)
        text = lambda b: "".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(b)).pages)
        self.assertNotIn("WEIGHT AND BALANCE DATA", text(rls))
        wbr = text(extras["wbr"])
        self.assertIn("WEIGHT AND BALANCE DATA", wbr)
        self.assertIn("LIMITED BY ZFW", wbr)
