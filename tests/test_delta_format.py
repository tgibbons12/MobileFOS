"""Exercise the Delta release through the same headless entry point used by CCI."""

from io import BytesIO
from types import SimpleNamespace
import re
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

from PIL import Image
from pypdf import PdfReader
import requests

import release_engine


OFP = """<OFP>
  <params><units>lbs</units><time_generated>1794651143</time_generated></params>
  <general><icao_airline>TST</icao_airline><flight_number>17</flight_number>
    <release>4</release><route>TEST DCT WPT</route><dx_rmk>FIRST REMARK</dx_rmk>
    <dx_rmk>SECOND REMARK</dx_rmk><costindex>10</costindex></general>
  <aircraft><fin>123</fin><icaocode>A333</icaocode></aircraft>
  <origin><icao_code>EHAM</icao_code><iata_code>AMS</iata_code>
    <metar>TEST ORIGIN METAR</metar><notam><notam_id>A0001/26</notam_id>
    <date_effective>2026-11-14T10:00:00Z</date_effective>
    <date_expire>2026-11-14T17:00:00Z</date_expire><date_expire_is_estimated/>
    <notam_text>TEST ORIGIN ONLY</notam_text></notam></origin>
  <destination><icao_code>KMSP</icao_code><iata_code>MSP</iata_code></destination>
  <takeoff_altn><icao_code>EHEH</icao_code><iata_code>EIN</iata_code></takeoff_altn>
  <times><sched_out>1794642000</sched_out><sched_in>1794676200</sched_in>
    <est_time_enroute>29888</est_time_enroute><orig_timezone>1</orig_timezone>
    <dest_timezone>-6</dest_timezone></times>
  <fuel><plan_ramp>105715</plan_ramp><min_takeoff>104515</min_takeoff>
    <enroute_burn>92082</enroute_burn><plan_landing>12433</plan_landing></fuel>
  <navlog><fix><ident>WPT</ident><stage>CRZ</stage><pos_lat>46.23</pos_lat>
    <pos_long>-32.5</pos_long><fuel_plan_onboard>12900</fuel_plan_onboard>
    <time_total>23000</time_total></fix></navlog>
  <crew><cpt>TEST PILOT</cpt><pu>CABIN LEAD</pu><fa>CREW ONE</fa><fa>CREW TWO</fa></crew>
  <notams><notamdrec><icao_id>EHAA</icao_id><notam_id>A9920/26</notam_id>
    <notam_effective_dtg>202611141000</notam_effective_dtg>
    <notam_expire_dtg>202611141700</notam_expire_dtg>
    <notam_text>A9920/26 NOTAMN
 D) 1000-1400
 E) FIR TEST NOTICE
 F) SFC
 G) FL100</notam_text></notamdrec></notams>
  <images><directory>https://www.simbrief.com/ofp/uads/</directory>
    <map><name>Route</name><link>TEST.gif</link></map>
    <map><name>Vertical profile</name><link>TEST2.gif</link></map></images>
  <text><tlr_section>TAKEOFF AND LANDING REPORT
/// TAKEOFF DATA ///
DRY RWY - PTOW - CALM WIND
SimBrief
- Not for real world navigation -
Page 1 of 1</tlr_section><plan_html>UNTRUSTED TEMPLATE</plan_html></text>
</OFP>"""


class DeltaFormatTests(unittest.TestCase):
    def test_packet_and_named_downloads(self):
        self.assertEqual(release_engine.format_status()["delta"]["label"], "Cardinal")
        source = ET.fromstring(OFP)
        for i in range(140):
            note = ET.SubElement(source.find("origin"), "notam")
            ET.SubElement(note, "notam_id").text = f"B{i:04}/26"
            ET.SubElement(note, "notam_text").text = f"TEST RUNWAY NOTICE {i}"
        chart = BytesIO()
        Image.new("RGB", (64, 48), "white").save(chart, format="PNG")
        response = requests.Response()
        response.status_code = 200
        response._content = chart.getvalue()
        with patch("MASTERLOG_Delta.requests.get",
                   side_effect=[response, requests.ConnectionError("offline")]) as fetch:
            full, tlr, name = release_engine.generate_release_pdfs(
                "test", ofp_format="delta", ofp_xml=ET.tostring(source, encoding="unicode"))
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(name, "EHAMKMSP1714NOV-RLS.pdf")
        packet = PdfReader(BytesIO(full))
        embedded_fonts = [font.get_object() for font in packet.pages[0]["/Resources"]["/Font"].values()
                          if "DotMatrix-Regular" in str(font.get_object().get("/BaseFont", ""))]
        self.assertTrue(embedded_fonts)
        self.assertIn("/FontFile2", embedded_fonts[0]["/FontDescriptor"])
        pages = [page.extract_text() for page in packet.pages]
        self.assertIn("FLIGHT DISPATCH RELEASE ACKNOWLEDGEMENT", pages[0])
        self.assertIn("CAPTAIN COPY", pages[1])
        self.assertIn("104515", pages[2])
        text = "\n".join(pages)
        for expected in ("TST 0017/14NOV", "FIRST REMARK", "SECOND REMARK", "W03230.0",
                         "CABIN LEAD", "CREW TWO", "12433", "TAKEOFF AND LANDING REPORT"):
            self.assertIn(expected, text)
        for excluded in ("SIMBRIEF", "NOT FOR REAL WORLD NAVIGATION", "PAGE 1 OF 1", "UNTRUSTED TEMPLATE"):
            self.assertNotIn(excluded, text.upper())
        self.assertEqual(len(packet.pages[-2].images), 1)
        self.assertIn("CHART UNAVAILABLE", pages[-1])
        self.assertIn("CALM WIND", PdfReader(BytesIO(tlr)).pages[0].extract_text())

        named = release_engine.extract_named_pages(full)
        notams = PdfReader(BytesIO(named["notams"]))
        self.assertGreater(len(notams.pages), 1)
        notice_text = "\n".join(page.extract_text() for page in notams.pages)
        self.assertIn("TEST RUNWAY NOTICE 139", notice_text)
        self.assertIn("A9920/26 14NOV1000-14NOV1700Z", notice_text)
        self.assertIn("A0001/26 14NOV1000-14NOV1700Z\n", notice_text)
        self.assertIn("FIR TEST NOTICE\nF) SFC\nG) FL100", notice_text)
        weather = PdfReader(BytesIO(named["weather"]))
        self.assertIn("TEST ORIGIN METAR", weather.pages[0].extract_text())
        self.assertIsNone(named["fi"])

    def test_no_performance_data_returns_no_companion(self):
        full, tlr, _ = release_engine.generate_release_pdfs("test", ofp_format="delta", ofp_xml="<OFP/>")
        self.assertTrue(full.startswith(b"%PDF"))
        self.assertIsNone(tlr)

    def position_report_rows(self, fixes):
        root = ET.fromstring(OFP)
        root.remove(root.find("images"))
        navlog = root.find("navlog")
        navlog.clear()
        for ident, stage, elapsed in fixes:
            fix = ET.SubElement(navlog, "fix")
            ET.SubElement(fix, "ident").text = ident
            ET.SubElement(fix, "stage").text = stage
            ET.SubElement(fix, "time_total").text = str(elapsed)
        full, _, _ = release_engine.generate_release_pdfs(
            "test", ofp_format="delta", ofp_xml=ET.tostring(root, encoding="unicode"))
        pages = [page.extract_text() for page in PdfReader(BytesIO(full)).pages]
        text = "\n".join(pages)
        return re.findall(r"POSITION ATA.*\n\s*(.*?)\s+\*\* TST POSN RPT \*\*", text)

    def test_position_report_at_takeoff_eet_hours_in_cruise(self):
        reports = self.position_report_rows([
            ("TOC", "CLB", 1800), ("EARLY", "CRZ", 3500),
            ("ONE", "CRZ", 3700), ("BEFORE", "CRZ", 7100), ("TWO", "CRZ", 7200),
            ("NEARTOD", "CRZ", 10500), ("TOD", "CRZ", 10900),
            ("DESCENT", "DSC", 11000),
        ])
        self.assertEqual(len(reports), 2)
        self.assertRegex(reports[0], r"^ONE +BEFORE +TWO$")
        self.assertRegex(reports[1], r"^TWO +NEARTOD +\* T-O-D \*$")

    def test_short_flight_gets_one_report_nearest_takeoff_to_tod_midpoint(self):
        reports = self.position_report_rows([
            ("TOC", "CLB", 1200), ("HALFWAY", "CRZ", 1550),
            ("LATER", "CRZ", 2250), ("TOD", "CRZ", 3000),
        ])
        self.assertEqual(len(reports), 1)
        self.assertRegex(reports[0], r"^HALFWAY +LATER +\* T-O-D \*$")

    def test_no_report_during_climb_or_descent(self):
        reports = self.position_report_rows([
            ("CLIMB", "CLB", 1200), ("TOD", "CRZ", 2400), ("DESCENT", "DSC", 2700),
        ])
        self.assertEqual(reports, [])

    def test_cardinal_default_uses_crd_and_honors_settings(self):
        import server
        defaults = SimpleNamespace(ofp_format="auto", report_type="AUTO")
        with patch.object(server, "current_user", defaults):
            for record in ({"airline_iata": "CRD"}, {"airline_iata": "QC", "airline_icao": "CRD"}):
                self.assertEqual(server._release_choice(record), ("delta", "TLR"))
            self.assertEqual(server._release_choice({"airline_iata": "RBD"}), ("jetplan", "TLR"))
            self.assertEqual(server._release_choice({"airline_iata": "YC"}), ("jetplan", "TLR"))
            defaults.ofp_format = "masterlog"
            defaults.report_type = "TPS"
            self.assertEqual(server._release_choice({"airline_iata": "CRD"}), ("masterlog", "TPS"))
