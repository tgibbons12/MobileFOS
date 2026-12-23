"""PGM formatting uses the shared Pioneer packet and MobileCCI release data."""
import tempfile
from io import BytesIO
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

from pypdf import PdfReader

from release_engine import extract_named_pages, load_format

M = load_format("pilgrim")

XML = """<OFP><params><time_generated>1797973200</time_generated><units>lbs</units></params>
<general><icao_airline>PGM</icao_airline><flight_number>4512</flight_number><initial_altitude>22000</initial_altitude><costindex>20</costindex><route_distance>209</route_distance><passengers>45</passengers></general>
<origin><icao_code>KRDU</icao_code><iata_code>RDU</iata_code><name>RALEIGH-DURHAM INTL</name><metar>KRDU 222054Z 18007KT 10SM CLR 10/M07 A3026</metar><taf>KRDU 222034Z 2221/2324 17005KT P6SM BKN250
FM222300 12003KT P6SM SCT250</taf>
<notam><notam_id>A0001/26</notam_id><date_effective>2026-12-20T10:00:00Z</date_effective><date_expire>2027-01-05T11:00:00Z</date_expire><notam_text>TWY B CLSD</notam_text><notam_qcode_category>Airport</notam_qcode_category></notam>
<notam><notam_id>12/002</notam_id><date_effective>2026-12-20T10:00:00Z</date_effective><date_expire/><notam_text>OBST CRANE 200FT AGL</notam_text><notam_qcode_category>Airport</notam_qcode_category></notam></origin>
<destination><icao_code>KPHL</icao_code><iata_code>PHL</iata_code></destination>
<alternate><icao_code>KBWI</icao_code><iata_code>BWI</iata_code><ete>1200</ete></alternate>
<aircraft><fin>745</fin><reg>N745PG</reg><icaocode>E145</icaocode><engines>AE3007A1</engines></aircraft>
<times><sched_out>1797976800</sched_out><sched_in>1797980400</sched_in><est_out>1797976800</est_out><est_in>1797980400</est_in><est_time_enroute>1800</est_time_enroute><reserve_time>2700</reserve_time><taxi_out>900</taxi_out></times>
<weights><payload>9900</payload><bag_count>45</bag_count><oew>26600</oew><est_zfw>36500</est_zfw><max_zfw>38000</max_zfw><est_tow>42600</est_tow><max_tow_struct>48500</max_tow_struct><est_ldw>40600</est_ldw><max_ldw>42500</max_ldw></weights>
<fuel><plan_takeoff>6100</plan_takeoff><plan_ramp>6400</plan_ramp><plan_landing>4100</plan_landing><enroute_burn>2000</enroute_burn><reserve>2300</reserve><alternate_burn>800</alternate_burn><contingency>1000</contingency><taxi>300</taxi></fuel>
<crew><dx>DISPATCH TEST</dx><cpt>CAPTAIN TEST</cpt><fo>FIRST OFFICER TEST</fo><fa>FA TEST</fa></crew>
<atc><flightplan_text>(FPL-PGM4512-IS
-KRDU2200
-N0400F220 LONGFIX12345
-KPHL0030 KBWI)</flightplan_text></atc>
<navlog><fix><ident>LONGFIX12345</ident><frequency>114.85</frequency><pos_lat>37.5</pos_lat><pos_long>-77.2</pos_long><stage>CRZ</stage><altitude_feet>22000</altitude_feet><wind_dir>270</wind_dir><wind_spd>80</wind_spd><oat>-20</oat><time_leg>1800</time_leg><time_total>1800</time_total><distance>200</distance><groundspeed>400</groundspeed><heading_mag>50</heading_mag><track_mag>60</track_mag><fuel_leg>2000</fuel_leg><fuel_plan_onboard>4100</fuel_plan_onboard><wind_data><level><altitude>18000</altitude><wind_dir>270</wind_dir><wind_spd>60</wind_spd></level><level><altitude>24000</altitude><wind_dir>270</wind_dir><wind_spd>90</wind_spd></level><level><altitude>10000</altitude><wind_dir>260</wind_dir><wind_spd>30</wind_spd></level></wind_data></fix><fix><ident>KPHL</ident><pos_lat>39.9</pos_lat><pos_long>-75.2</pos_long><stage>DSC</stage><altitude_feet>36</altitude_feet><time_leg>420</time_leg><time_total>1800</time_total><fuel_plan_onboard>4100</fuel_plan_onboard></fix></navlog>
</OFP>"""

SHARED = """PREVIOUS PIONEER OFP
[PAGEBREAK]
RDU PGM4512
/FC
* RDU FIELD REPORT *
RUNWAY CONDITIONS
END DATA
[NOTAM_START]
══════ TAF ══════
KRDU TAF TEST
══════ METAR ══════
KRDU METAR TEST
[NOTAM_END]
[NOTAM_START]
RUNWAY
NOTAM A0001/26
CREATED: TEST
[NOTAM_END]
[TPS_START]
TPS ROW
[PAGEBREAK]
[TLR_START]
TAKEOFF AND LANDING REPORT
RWY  TORA  V1  VR  V2
05R  7500  111 116 121
END TAKEOFF AND LANDING REPORT
[PAGEBREAK]
"""

class PilgrimTests(unittest.TestCase):
    def release(self):
        return M.PilgrimRelease(ET.fromstring(XML), generation=2)

    def text(self, release=None):
        return {title: "\n".join(row for group in groups for row in group)
                for title, _, groups, _ in (release or self.release()).sections(SHARED)}

    def test_sections_and_shared_data(self):
        text = self.text()
        self.assertEqual(list(text), ["Dispatch release", "Flight plan", "Spot winds",
                                      "Takeoff and landing report", "Weather briefing", "NOTAMs", "Field reports"])
        self.assertIn("745  ", text["Dispatch release"])
        self.assertIn("N745PG", text["Dispatch release"])
        self.assertIn("N37 30.0 W077 12.0", text["Flight plan"])
        self.assertIn("05R  7500  111 116 121", text["Takeoff and landing report"])
        self.assertNotIn("TPS ROW", text["Takeoff and landing report"])
        self.assertIn("RDU FIELD REPORT", text["Field reports"])

    def test_navlog_columns(self):
        rows = self.text()["Flight plan"].splitlines()
        fix = next(i for i, row in enumerate(rows) if row.startswith("LONGF"))
        self.assertEqual(rows[fix][50:], "04100")
        # A two-decimal frequency still leaves the level and wind readable.
        self.assertTrue(rows[fix + 1].startswith("114.85 22 27080M20 050   060 200 400"))
        self.assertEqual(rows[fix + 1][50:], "02000")
        self.assertTrue(any(row.startswith("KPHL  N39 54.0") and row.endswith("04100") for row in rows))

    def test_spot_winds_are_at_the_planned_level(self):
        row = next(r for r in self.text()["Spot winds"].splitlines() if r.startswith("LONGF"))
        self.assertEqual(row, "LONGF 24 270090 22 270080 20 270070 18 270060 260030")

    def test_extra_fuel_is_outside_takeoff_fuel(self):
        release = self.release()
        ET.SubElement(release.root.find("fuel"), "extra").text = "500"
        rows = "\n".join(release.fuel_table())
        self.assertRegex(rows, r"T/OFUEL +5600 ")
        self.assertRegex(rows, r"EXTRA +500 ")
        self.assertRegex(rows, r"FOB +6100\.")

    def test_weather_and_notams_come_from_the_stations(self):
        text = self.text()
        self.assertIn("RDU\n222054Z 18007KT", text["Weather briefing"])
        self.assertIn("TAF RDU 222034Z 2221/2324 17005KT P6SM BKN250\n     FM222300", text["Weather briefing"])
        notams = text["NOTAMs"]
        self.assertIn("- KRDU/RDU - RALEIGH-DURHAM INTL", notams)
        self.assertIn("--------- TAXIWAY ---------\n-TWY B CLSD\n20DEC26/1000 05JAN27/1100         KRDU A0001/26", notams)
        self.assertIn("20DEC26/1000 UFN                  KRDU 12/002", notams)
        self.assertLess(notams.index("TAXIWAY"), notams.index("OBSTACLE"))

    def test_pages_and_named_page_extraction(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "x-RLS.pdf"
            M.write_pdf(path, self.release().sections(SHARED))
            named = extract_named_pages(path.read_bytes())
        # Sections share pages, so each document keeps the page it starts on.
        for key, marker in (("weather", "WXM-FLT"), ("notams", "KRDU A0001/26"), ("field_report", "RDU FIELD REPORT")):
            text = "".join(page.extract_text() for page in PdfReader(BytesIO(named[key])).pages)
            self.assertIn(marker, text)

    def test_pioneer_generation_and_companions_reused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            def generate(user, output_path=None):
                for suffix in ("RLS", "TLR", "WBR"):
                    (path / f"KRDUKPHL4512-{suffix}.pdf").write_bytes(b"native")
                return SHARED, {"origin": "KRDU"}, [], False, []
            with patch.object(M, "fetch_simbrief_data", return_value=XML), patch.object(M.pioneer, "generate_enhanced_howgozit", side_effect=generate):
                result = M.generate_enhanced_howgozit("test", str(path / "placeholder.pdf"))
            self.assertEqual(result[0], SHARED)
            self.assertTrue((path / "KRDUKPHL4512-RLS.pdf").read_bytes().startswith(b"%PDF"))
            self.assertEqual((path / "KRDUKPHL4512-TLR.pdf").read_bytes(), b"native")
            self.assertEqual((path / "KRDUKPHL4512-WBR.pdf").read_bytes(), b"native")


if __name__ == "__main__":
    unittest.main()
