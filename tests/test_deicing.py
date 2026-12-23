"""Deicing need worked out from the METAR, TAF and runway reports."""
import unittest
from datetime import datetime, timedelta, timezone

import deicing as D

WHEN = datetime(2026, 12, 22, 23, 45, tzinfo=timezone.utc)
CLEAR = "KSYR 222254Z 09008KT 10SM CLR 06/M03 A3014"
EAST = timedelta(hours=-5)


def assess(metar=CLEAR, taf="", when=WHEN, **kwargs):
    return D.assess(metar, taf, when, EAST, **kwargs)


class DeicingTests(unittest.TestCase):
    def test_current_weather(self):
        for weather, words in (("-SN", "LIGHT SNOW"), ("+SHSN", "HEAVY SNOW SHOWERS"), ("FZRA", "FREEZING RAIN"),
                               ("-FZDZ", "LIGHT FREEZING DRIZZLE"), ("PL", "ICE PELLETS"), ("FZFG", "FREEZING FOG"),
                               ("-RASN", "LIGHT RAIN AND SNOW")):
            result = assess(f"KSYR 222254Z 09008KT 2SM {weather} OVC010 M02/M03 A3014 RMK SNB20")
            self.assertEqual((result.status, result.reasons), (D.ACTIVE, [f"{words} AT 2254Z"]))
        for weather in ("VCSH", "-RA", "BR", "TSGR"):
            result = assess(f"KSYR 222254Z 09008KT 2SM {weather} OVC010 14/10 A3014")
            self.assertEqual(result.status, D.NOT_REQUIRED, weather)

    def test_forecast_decides_for_the_departure_time(self):
        taf = "KSYR 221720Z 2218/2318 12004KT P6SM SCT250 FM222300 12007KT 2SM -SN OVC020 FM230400 15010KT P6SM BKN080"
        self.assertEqual(assess(taf=taf).reasons, ["LIGHT SNOW 2300Z TO 0400Z FORECAST"])
        self.assertEqual(assess(taf=taf).status, D.ACTIVE)
        self.assertEqual(assess(taf=taf, when=WHEN - timedelta(hours=2)).status, D.STANDBY)
        self.assertEqual(assess(taf=taf, when=WHEN + timedelta(hours=8)).status, D.NOT_REQUIRED)

    def test_old_weather_does_not_outweigh_the_forecast(self):
        taf = "KSYR 221720Z 2218/2318 12004KT P6SM OVC250"
        self.assertEqual(assess("KSYR 221754Z 12010KT 2SM -SN OVC010 M01/M03 A3014", taf).status, D.NOT_REQUIRED)

    def test_temporary_groups_mean_standby(self):
        for group in ("TEMPO 2223/2302 1SM -SN", "PROB30 2223/2302 1SM -SN", "PROB30 TEMPO 2223/2302 1SM -SN"):
            result = assess(taf=f"KSYR 221720Z 2218/2318 12004KT P6SM OVC050 {group}")
            self.assertEqual((result.status, result.reasons), (D.STANDBY, ["POSSIBLE LIGHT SNOW 2300Z TO 0200Z"]))

    def test_becoming_group_keeps_unmentioned_weather(self):
        taf = "KSYR 221720Z 2218/2318 12004KT 2SM -SN OVC020 BECMG 2222/2223 27010KT"
        self.assertEqual(assess(taf=taf).status, D.ACTIVE)
        self.assertEqual(assess(taf=taf + " NSW").status, D.NOT_REQUIRED)

    def test_validity_can_cross_the_month_and_end_at_hour_24(self):
        when = datetime(2026, 12, 31, 23, 30, tzinfo=timezone.utc)
        periods = D.forecast("KSYR 311720Z 3118/0124 12004KT P6SM SKC FM010300 2SM -SN", when)
        self.assertEqual(periods[-1].start, datetime(2027, 1, 1, 3, tzinfo=timezone.utc))
        self.assertEqual(periods[-1].end, datetime(2027, 1, 2, tzinfo=timezone.utc))

    def test_frost_needs_only_type_one(self):
        morning = datetime(2026, 12, 22, 11, 30, tzinfo=timezone.utc)
        frost = assess("KSYR 221054Z 00000KT 10SM CLR M01/M02 A3014", when=morning)
        self.assertEqual((frost.status, frost.reasons), (D.STANDBY, ["FROST LIKELY ON PARKED AIRCRAFT"]))
        self.assertEqual([name for name, _ in frost.fluids], ["TYPE I"])
        for metar in ("KSYR 221054Z 27014KT 10SM CLR M01/M02 A3014", "KSYR 221054Z 00000KT 10SM OVC020 M01/M02 A3014"):
            self.assertEqual(assess(metar, when=morning).status, D.NOT_REQUIRED)

    def test_snow_on_the_runways_counts_when_cold(self):
        cold = "KSYR 222254Z 27012KT 10SM OVC040 M04/M08 A3014"
        self.assertEqual(assess(cold, contaminated="SNOW").reasons, ["SNOW ON RUNWAYS"])
        self.assertEqual(assess(contaminated="SNOW").status, D.NOT_REQUIRED)

    def test_mix_gets_stronger_as_it_gets_colder(self):
        self.assertEqual([D.type_one_mix(t) for t in (0, -5, -15, -30)], ["30/70", "40/60", "50/50", "60/40"])

    def test_excluded_stations_and_seasons(self):
        self.assertEqual([s for s in ("MIA", "HNL", "LAX", "PHX", "CUN", "SYD") if not D.excluded(s)], [])
        self.assertEqual([s for s in ("PHL", "SYR", "ANC", "ATL", "DFW", "DEN", "CHC", "???") if D.excluded(s)], [])
        september = datetime(2026, 9, 15)
        self.assertEqual([D.in_season(s, september) for s in ("SYR", "ANC", "CHC")], [False, True, True])


if __name__ == "__main__":
    unittest.main()
