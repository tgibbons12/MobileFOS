"""Field and deicing reports shared by the FlightKeys, FOS, JetPlan and Pilgrim releases."""
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

import field_report as F

HOURS = [("AAA", "SYR", "2309", "0038"), ("SYR", "AAA", "0539", "0701"), ("AAA", "SYR", "1000", "1137"),
         ("SYR", "AAA", "1207", "1329"), ("AAA", "SYR", "1602", "1725"), ("SYR", "AAA", "1808", "1930"),
         ("SYR", "AAA", "0830", "1000"), ("SYR", "AAA", "1450", "1600"), ("AAA", "SYR", "2100", "2210")]


def notam(number, text, qcode="", start="2026-12-22T00:00:00Z", end="2027-01-22T00:00:00Z"):
    return (f"<notam><notam_id>{number}</notam_id><notam_qcode>{qcode}</notam_qcode><notam_text>{text}</notam_text>"
            f"<date_effective>{start}</date_effective><date_expire>{end}</date_expire></notam>")


def plan(notams="", metar="KSYR 222054Z 09008KT 10SM CLR 06/M03 A3014", atis=""):
    return ET.fromstring(f"""<OFP><params><time_generated>1797975825</time_generated></params>
<general><icao_airline>PGM</icao_airline><flight_number>6360</flight_number></general>
<times><sched_out>1797951540</sched_out><sched_in>1797956040</sched_in><orig_timezone>-5</orig_timezone><dest_timezone>-5</dest_timezone></times>
<origin><icao_code>KPHL</icao_code><iata_code>PHL</iata_code><plan_rwy>27L</plan_rwy></origin>
<destination><icao_code>KSYR</icao_code><iata_code>SYR</iata_code><plan_rwy>10</plan_rwy><metar>{metar}</metar>{atis}{notams}</destination>
<alternate><icao_code>KROC</icao_code><iata_code>ROC</iata_code><timezone>-5</timezone><metar>KROC 222054Z 15010G18KT 10SM CLR 08/M06 A3006</metar></alternate>
<tlr><takeoff><conditions><surface_condition>dry</surface_condition></conditions><runway><identifier>27L</identifier></runway></takeoff>
<landing><conditions><surface_condition>dry</surface_condition></conditions><runway><identifier>10</identifier></runway><runway><identifier>15</identifier></runway></landing></tlr></OFP>""")


class FieldReportTests(unittest.TestCase):
    def setUp(self):
        patcher = patch.object(F, "_timetable", return_value=HOURS)
        patcher.start()
        self.addCleanup(patcher.stop)

    def syr(self, config=None, **kwargs):
        return F.stations(plan(**kwargs), config)[1]

    def row(self, station, runway):
        return next(line for line in station.runway_rows() if line.startswith(runway))

    def test_departure_destination_and_alternate(self):
        reports = F.stations(plan())
        self.assertEqual([(s.iata, s.role) for s in reports], [("PHL", "DEP"), ("SYR", "ARR"), ("ROC", "ALT")])
        self.assertIn("WIND 150/10G18KT  ALT 30.06  OAT 8C", reports[2].field_lines())

    def test_condition_codes_replace_the_planned_surface(self):
        station = self.syr(notams=notam("A1", "RWY 10 FICON 5/5/5 30 PCT WET OBS AT 2612221654.", "QMRXX")
                           + notam("A2", "RWY 33 3/3/2 100 PCT 1/8IN DRY SN OBS AT 2612221700.", "QMRXX"))
        self.assertRegex(self.row(station, "10/28"), r"OPEN +WET +5/5/5 -LANDING RWY 10-$")
        self.assertRegex(self.row(station, "15/33"), r"OPEN +SNOW +3/3/2$")
        self.assertIn("RWY 10 5/5/5 30 PCT WET AT 1654Z", station.special())

    def test_expired_and_future_notams_are_left_out(self):
        station = self.syr(notams=notam("A1", "RWY 10 FICON 5/5/5 30 PCT WET OBS AT 2612201654.", "QMRXX", end="2026-12-21T00:00:00Z")
                           + notam("A2", "RWY 15/33 CLSD", "QMRLC", start="2026-12-30T00:00:00Z"))
        self.assertRegex(self.row(station, "10/28"), r"DRY +-LANDING RWY 10-$")
        self.assertRegex(self.row(station, "15/33"), r"OPEN +DRY$")

    def test_closures_and_outages_say_what_is_affected(self):
        station = self.syr(notams=notam("A2", "RWY 15/33 CLSD", "QMRLC") + notam("A3", "SYR NAV ILS RWY 10 GP U/S", "QIGAS")
                           + notam("A4", "TWY B BTN RWY 15/33 AND TWY M CLSD", "QMXLC") + notam("12/1", "APRON DEICE PAD CLSD"))
        self.assertRegex(self.row(station, "15/33"), r"CLOSED +DRY +CLSD TILL 22JAN27/0000$")
        self.assertEqual(station.approaches(), ["ILS RWY 10 GP U/S  A3"])
        self.assertEqual(station.taxiways(), ["TWY B BTN RWY 15/33 AND TWY M CLSD  A4"])
        self.assertIn("APRON DEICE PAD CLSD  12/1", station.special())

    def test_atis_keeps_operations_and_drops_weather(self):
        atis = ("<atis><type>DEP/ARR</type><letter>G</letter><issued>2026-12-22T20:54:00Z</issued><message>SYRACUSE ARPT, INFO GOLF. 2054Z. "
                "ARVG AND DPTG RWYS 10, 15. WIND 090 AT 8. ALTIM 30.14. ILS RWY 10 APCHS IN USE. DRONE ACTIVITY IN VCNTY. "
                "ADVS ON INITIAL CTC YOU HAVE INFO GOLF.</message></atis>")
        self.assertEqual(self.syr(atis=atis).atis_lines(),
                         ["ATIS INFO G 2054Z", "ARVG AND DPTG RWYS 10, 15", "ILS RWY 10 APCHS IN USE", "DRONE ACTIVITY IN VCNTY"])

    def test_station_hours_span_the_overnight_gap(self):
        self.assertEqual(F.station_hours("SYR", HOURS), "STATION OPENS 0430 CLOSES 0130")
        self.assertEqual(F.station_hours("ZZZ", HOURS), "")

    def test_generated_details_are_stable_and_fictional(self):
        first, second = F.company_details("KSYR", {}), F.company_details("KSYR", {})
        self.assertEqual(first, second)
        self.assertNotEqual(first["ops_freq"], F.company_details("KROC", {})["ops_freq"])
        for key in ("ops_phone", "maint_phone", "patch_phone", "atis_phone"):
            self.assertRegex(first[key], r"^555-01\d\d$")

    def test_update_time_follows_the_newest_quoted_item(self):
        # The plan is generated at 1643 local; the ATIS is from 1554 local.
        atis = "<atis><type>ARR</type><letter>G</letter><issued>2026-12-22T20:54:00Z</issued><message>VISUAL APCHS IN USE.</message></atis>"
        station = self.syr(atis=atis)
        updated = station.field_lines()[-1]
        self.assertRegex(updated, r"^UPDATED 1[56]\d\d/22DEC \w \w+$")
        self.assertTrue("1554" < updated.split()[1][:4] <= "1643")
        self.assertIn("DATE 22DEC26  TIME 1643 LOCAL", station.field_lines())
        self.assertNotIn("LAST UPDATED", "\n".join(station.field_lines()))

    def test_older_reports_carry_the_last_updated_banner(self):
        station = self.syr()
        with patch.object(F.random.Random, "randrange", return_value=300):
            self.assertRegex(station.field_lines()[1], r"^\* +REPORT LAST UPDATED AT 1143 LOCAL TIME +\*$")
            # The deicing report is based on the 1554 local weather.
            self.assertGreater(station.deice_lines()[-1], "UPDATED 1554/22DEC")

    def test_updates_are_made_while_the_station_is_open(self):
        station = self.syr()
        station.issued = station.issued.replace(hour=5, minute=0)
        for minutes in (30, 59, 200):
            with patch.object(F.random.Random, "randrange", side_effect=[minutes, 10]):
                when, _ = station._updated("FC")
            self.assertFalse("0130" <= when.strftime("%H%M") < "0430", when)

    def test_station_notes_override_generated_details(self):
        config = {"SYR": {"comms": {"ops_freq": "130.375", "gpu": False}, "remarks": ["DOOR CODE 1704"],
                          "special_advisories": ["GATE 4 LEAD-IN LINE FADED"], "hours": "STATION OPENS 0500 CLOSES 2300",
                          "updated": "1755/22DEC", "initials": "TG"}}
        text = "\n".join(self.syr(config).field_lines())
        for expected in ("OPS RADIO FREQ   130.375", "GROUND PWR NO", "GPU          NOT AVBL", "DOOR CODE 1704",
                         "GATE 4 LEAD-IN LINE FADED", "STATION OPENS 0500 CLOSES 2300", "UPDATED 1755/22DEC TG"):
            self.assertIn(expected, text)

    def test_deicing_report_covers_the_departure_in_full_and_others_briefly(self):
        snow = "KSYR 222054Z 09008KT 2SM -SN OVC010 M02/M03 A3014"
        root = plan(metar=snow)
        ET.SubElement(root.find("origin"), "metar").text = snow.replace("KSYR", "KPHL")
        departure, arrival, _ = F.stations(root)
        for expected in ("DEICING          ACTIVE", "REASON           LIGHT SNOW AT 2054Z", "TYPE IV          ANTI-ICE   MIX 100/0"):
            self.assertIn(expected, departure.deice_lines())
            self.assertIn(expected, arrival.deice_lines())
        self.assertIn("LOCATION", "\n".join(departure.deice_lines()))
        self.assertNotIn("LOCATION", "\n".join(arrival.deice_lines()))

    def test_mild_winter_day_needs_no_deicing(self):
        text = "\n".join(self.syr().deice_lines())
        self.assertIn("DEICING          NOT REQUIRED", text)
        self.assertNotIn("TYPE I", text)

    def test_no_report_in_warm_months_or_at_excluded_stations(self):
        station = self.syr()
        station.active = station.active.replace(month=7)
        station.metar = "KSYR 222054Z 09008KT 10SM CLR 26/13 A3014"
        self.assertIsNone(station._deicing())
        excluded = self.syr({"SYR": {"deice": {"excluded": True}}}, metar="KSYR 222054Z 09008KT 2SM FZRA OVC010 M02/M03 A3014")
        self.assertEqual(excluded.deice_lines(), [])
        self.assertIn("DEICING NOT AVAILABLE AT THIS STATION", excluded.special())
        self.assertNotIn("DEICE", "\n".join(excluded.field_lines()))

    def test_closed_pad_moves_the_deicing_location(self):
        root = plan()
        for row in ET.fromstring("<n>" + notam("12/1", "APRON DEICE PAD CLSD") + "</n>"):
            root.find("origin").append(row)
        departure = F.stations(root, {"PHL": {"deice": {"location": "DEICE PAD 2"}}})[0]
        text = "\n".join(departure.deice_lines())
        self.assertIn("PAD CLOSED - CONFIRM LOCATION WITH OPS", text)
        self.assertIn("APRON DEICE PAD CLSD  12/1", text)

    def test_lines_fit_and_avoid_the_weather_page_markers(self):
        for station in F.stations(plan(notams=notam("A4", "TWY B " + "BTN RWY 15/33 AND TWY M " * 9 + "CLSD", "QMXLC"))):
            lines = station.field_lines() + station.deice_lines()
            self.assertLessEqual(max(map(len, lines)), 66)
            # release_engine sorts release pages by these words.
            self.assertNotRegex("\n".join(lines), r"\b(METAR|TAF|CREATED:)")


if __name__ == "__main__":
    unittest.main()
