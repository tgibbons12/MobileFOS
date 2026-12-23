"""PGM formatting uses the shared Pioneer packet and MobileCCI release data."""
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

from release_engine import load_format

M = load_format("pilgrim")

XML = """<OFP><params><time_generated>1797973200</time_generated><units>lbs</units></params>
<general><icao_airline>PGM</icao_airline><flight_number>4512</flight_number><initial_altitude>22000</initial_altitude><costindex>20</costindex><route_distance>209</route_distance><passengers>45</passengers></general>
<origin><icao_code>KRDU</icao_code><iata_code>RDU</iata_code><metar>KRDU 221900Z 24005KT</metar><taf>KRDU 221720Z 2218/2318 24005KT
FM230000 VRB03KT</taf><notam><notam_id>A0001/26</notam_id><notam_text>TWY A CLSD</notam_text><date_effective>2026-12-20T12:00:00Z</date_effective><date_expire/><notam_qcode_category>Airport</notam_qcode_category></notam></origin>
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
<navlog><fix><ident>LONGFIX12345</ident><pos_lat>37.5</pos_lat><pos_long>-77.2</pos_long><stage>CRZ</stage><altitude_feet>22000</altitude_feet><wind_dir>270</wind_dir><wind_spd>80</wind_spd><oat>-20</oat><time_leg>1800</time_leg><time_total>1800</time_total><distance>200</distance><groundspeed>400</groundspeed><heading_mag>50</heading_mag><track_mag>60</track_mag><fuel_leg>2000</fuel_leg><fuel_plan_onboard>4100</fuel_plan_onboard><wind_data><level><altitude>22000</altitude><wind_dir>270</wind_dir><wind_spd>80</wind_spd></level><level><altitude>10000</altitude><wind_dir>260</wind_dir><wind_spd>30</wind_spd></level></wind_data></fix></navlog>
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

    def test_sections_and_shared_data(self):
        release = self.release()
        sections = dict(release.sections(SHARED))
        self.assertEqual(list(sections), ["Dispatch release", "Flight plan", "Spot winds",
                                          "Takeoff and landing report", "Weather briefing", "NOTAMs", "Field reports"])
        def txt(section):
            return "\n".join(line for page in sections[section] if page is not M.CONTINUE for line in page)
        self.assertIn("RELEASE FLIGHT IFR", txt("Dispatch release"))
        self.assertIn("CAPT CAPTAIN TEST             F/O  FIRST OFFICER TEST", txt("Dispatch release"))
        self.assertIn("N745PG", txt("Dispatch release"))
        self.assertIn("6100", txt("Flight plan"))
        self.assertIn("N37 30.0", txt("Flight plan"))
        self.assertIn("LONGFIX", txt("Flight plan"))
        self.assertIn("270080", txt("Spot winds"))
        self.assertIn("05R  7500  111 116 121", txt("Takeoff and landing report"))
        self.assertIn("RDU\n221900Z 24005KT", txt("Weather briefing"))
        self.assertIn("TAF RDU 221720Z 2218/2318 24005KT\n     FM230000 VRB03KT", txt("Weather briefing"))
        self.assertIn("--------- TAXIWAY ---------\n-TWY A CLSD\n", txt("NOTAMs"))
        self.assertIn("20DEC26/1200 UFN                        KRDU A0001/26", txt("NOTAMs"))
        self.assertIn("RDU FIELD REPORT", txt("Field reports"))
        self.assertNotIn("TPS ROW", txt("Takeoff and landing report"))

    def test_wind_between_forecast_levels_is_blended(self):
        fix = ET.fromstring("<fix>" + "".join(
            f"<level><altitude>{a}</altitude><wind_dir>{d}</wind_dir><wind_spd>{v}</wind_spd></level>"
            for a, d, v in ((24000, 350, 60), (30000, 10, 60))) + "</fix>")
        levels = {int(n.findtext("altitude")): n for n in fix}
        self.assertEqual(M.level_wind(levels, 24000), "350060")
        self.assertEqual(M.level_wind(levels, 27000), "000059")
        self.assertEqual(M.level_wind(levels, 33000), "------")

    def test_pages_fit_and_sections_are_bookmarked(self):
        release = self.release()
        pages = M.paginate(release.sections(SHARED))
        self.assertTrue(all(len(rows) <= M.PAGE_LINES for rows, _ in pages))
        self.assertTrue(all(len(row) <= M.WIDTH for rows, _ in pages for row in rows))
        self.assertEqual([t for _, titles in pages for t in titles],
                         [title for title, _ in release.sections(SHARED)])

    def test_navlog_columns_do_not_touch(self):
        for group in self.release().navigation_groups()[1:]:
            self.assertRegex(group[1] if len(group) > 1 else group[0], r"\d\d\.\d\d +\d{5}$|\d\d\.\d\d *$")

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
