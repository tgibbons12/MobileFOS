"""Cardinal’s Delta-style CCI dispatch packet using FlightKeys' OFP data sources."""

import math
import re
import textwrap
from datetime import datetime, timedelta, timezone
from html import unescape
from io import BytesIO
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

import MASTERLOG as flightkeys
from dispatch_tps_override import current_override
from release_schedule import published_timing

fetch_simbrief_data = flightkeys.fetch_simbrief_data

WIDTH = 65
PRINT_FONT = "DeltaDotMatrix"
PRINT_FONT_PATH = Path(__file__).resolve().parent / "assets/fonts/dotmatrix/DotMatrix-Regular.ttf"
RULE = "-" * 63
STARS = "*" * 63
LINES = 59
NAV_COLUMNS = (
    " RTE            LAT        MAG   IAS/M    GS   ZT   TRMG     ZF",
    "FMS             LONG       TRUE FL        ZD   ETA ATA    PRMG",
)
POSITION_REPORT_COLUMNS = "  POSITION ATA      FL    ESTIMATE    ETA    NEXT         FUEL"
POSITION_REPORT_SECONDS = 60 * 60
NAV_LABELS = {"TOC": "* T-O-C *", "TOD": "* T-O-D *"}


def value(node, path, default=""):
    # Unlike FlightKeys' general lookup, a missing child must never match
    # the same tag on another station or navlog fix.
    return flightkeys.get_element_text(node, path, default) or default


def number(raw):
    try:
        result = float(raw)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def stamp(raw):
    try:
        return datetime.fromtimestamp(int(raw), timezone.utc)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def time_text(raw, pattern):
    moment = stamp(raw)
    return moment.strftime(pattern).upper() if moment else ""


def duration(raw, compact=False, nearest=False):
    seconds = number(raw)
    if seconds is None or seconds < 0:
        return ""
    minutes = int((seconds + (30 if nearest else 0)) // 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours if hours or not compact else ''}:{minutes:02d}"


def scaled(raw, divisor, precision=0):
    amount = number(raw)
    return f"{amount / divisor:.{precision}f}" if amount is not None else ""


def coordinate(raw, latitude):
    degrees = number(raw)
    if degrees is None or abs(degrees) > (90 if latitude else 180):
        return ""
    whole, minute_tenths = divmod(round(abs(degrees) * 600), 600)
    hemisphere = ("S" if degrees < 0 else "N") if latitude else ("W" if degrees < 0 else "E")
    return f"{hemisphere}{whole:0{2 if latitude else 3}d}{minute_tenths / 10:04.1f}"


def wrap(text, indent=""):
    return textwrap.wrap(text, WIDTH, initial_indent=indent,
                         subsequent_indent=indent, break_on_hyphens=False)


class DeltaRelease:
    def __init__(self, root, gate=""):
        self.root = root
        self.gate = gate
        self.origin = self.get("origin/icao_code")
        self.destination = self.get("destination/icao_code")
        self.orig_iata = self.get("origin/iata_code", self.origin)
        self.dest_iata = self.get("destination/iata_code", self.destination)
        self.pair = f"{self.orig_iata}-{self.dest_iata}"
        self.airline = self.get("general/icao_airline")
        self.flight = self.get("general/flight_number")
        self.flight_display = self.flight.zfill(4) if self.flight.isdigit() else self.flight
        self.ship = self.get("aircraft/fin", self.get("aircraft/reg", "---"))
        self.revision = self.get("general/release", "1")
        self.date = time_text(self.get("times/sched_out"), "%d%b")
        self.issue = time_text(self.get("params/time_generated"), "%d%b%H%MZ")
        self.ete = duration(self.get("times/est_time_enroute"))
        self.fixes = root.findall("navlog/fix")
        self.rules = {"I": "IFR", "V": "VFR", "Y": "IFR/VFR", "Z": "VFR/IFR"}.get(
            self.get("atc/flight_rules"), self.get("api_params/flightrules").upper())
        self.timing = published_timing(root)
        self.offsets = {
            station: number(self.get(f"times/{key}_timezone", self.get(f"{station}/timezone")))
            for station, key in (("origin", "orig"), ("destination", "dest"))
        }

    def get(self, path, default=""):
        return value(self.root, path, default)

    def local(self, instant, station):
        offset = self.offsets[station]
        if instant and offset is not None and abs(offset) <= 14:
            return instant + timedelta(hours=offset)
        return None

    def clock(self, key, station):
        instant = stamp(self.get("times/" + key))
        published = {"sched_out": "out", "sched_in": "into"}.get(key)
        if published and self.timing["source"] != "SimBrief":
            instant = stamp(self.timing[published])
        local = self.local(instant, station)
        return (instant.strftime("%H%MZ") if instant else "----Z",
                local.strftime("%H%ML") if local else "----L")

    def airport(self, path, include_name=False):
        code = self.get(path + "/icao_code")
        iata = self.get(path + "/iata_code")
        name = self.get(path + "/name") if include_name else ""
        return "/".join(filter(None, (iata if iata != code else "", code, name)))

    def banner(self):
        left = f"FLT {self.flight_display}/{self.date}    SHIP {self.ship}"
        reserve = self.get("api_params/resvrule").upper()
        body = f"{left:<28} {self.pair:<11}{reserve:<9}RLS {self.revision}"
        return ["*" * 61, f"* {body:<57} *", "*" * 61]

    def schedule(self):
        sched_out = "-".join(self.clock("sched_out", "origin"))
        sched_in = "-".join(self.clock("sched_in", "destination"))
        plan_out = "-".join(self.clock("est_out", "origin"))
        plan_in = "-".join(self.clock("est_in", "destination"))
        dep, arr = self.airport("origin"), self.airport("destination")
        return [f"SCHEDULED {dep} {sched_out} - {arr} {sched_in}",
                f"PLANNED   {' ' * len(dep)} {plan_out}   {' ' * len(arr)} {plan_in}"]

    def route(self):
        route = self.get("atc/route")
        route = re.sub(r"^(?:[NK]\d{4}|M\d{3})(?:[FA]\d{3}|[SM]\d{4})\s+", "", route)
        return " ".join(filter(None, (self.origin, route or self.get("general/route"), self.destination)))

    def identity(self):
        return f"{self.airline} {self.flight_display}/{self.date} ETE- {self.ete} RLS {self.revision}"

    def summary(self):
        airports = f"{self.airport('origin', True)} - {self.airport('destination', True)}"
        return [self.identity(), self.get("crew/dx", "DISPATCHER ---"),
                airports[:63], *self.schedule(),
                f"DEST ALTN: {self.airport('alternate', True) or '---'}",
                f"TKOF ALTN: {self.airport('takeoff_altn', True) or '---'}"]

    def acknowledgement(self):
        return [
            "", "           FLIGHT DISPATCH RELEASE ACKNOWLEDGEMENT", "",
            *self.banner(), *self.summary(), "", "",
            f"SHIP {self.ship:<9}{self.rules:<6} ICAO FLIGHT PLAN BLK FUEL {self.get('fuel/plan_ramp')}",
            f"                      MIN FUEL FOR T/O {self.get('fuel/min_takeoff')}", "",
            "CAPTAINS SIGNATURE VERIFIES THAT CURRENT FAR 121.445 SPECIAL",
            "AIRPORT PICTORIALS (JEPP 19-XX)-IF REQUIRED FOR THIS FLIGHT-",
            "HAVE BEEN REVIEWED WITHIN THE LAST 12 MONTHS.", "",
            "I HAVE RECEIVED WEATHER REPORTS AND FORECASTS FOR THE",
            "DESTINATION AND ALL REQUIRED ALTERNATE AIRPORTS. I BELIEVE",
            "THE PLANNED FLIGHT CAN BE COMPLETED SAFELY AND I CONSIDER",
            "MY PHYSICAL CONDITION SATISFACTORY FOR THIS FLIGHT:", "",
            *self.signatures("CAPTAIN"), "",
            "I CONSIDER MY PHYSICAL CONDITION SATISFACTORY FOR THIS FLIGHT", "",
            *self.signatures("FIRST OFFICER"), "", RULE, RULE,
        ]

    @staticmethod
    def signatures(role):
        return [part for i in (1, 2) for part in (
            "-" * 59, f"{role} {i} SIGNATURE/PRINTED NAME/CREW BASE", "")]

    def captain_copy(self):
        dep = stamp(self.get("times/sched_out"))
        local = self.local(dep, "origin")
        local_date = local.strftime("%d%b").upper() if local else "-----"
        on = self.clock("est_on", "destination")[0]
        into = self.clock("est_in", "destination")[0]
        fixes = next((fix for fix in self.fixes if value(fix, "ident") == "TOC"), None)
        wind = self.wind(fixes) if fixes is not None else ""
        isa = value(fixes, "oat_isa_dev") if fixes is not None else ""
        if (deviation := number(isa)) is not None:
            isa = f"{'M' if deviation < 0 else 'P'}{abs(deviation):02.0f}"
        equipment = self.get("aircraft/equip")
        aircraft = self.get("aircraft/icaocode", self.get("aircraft/icao_code"))
        section18 = self.get("atc/section18")
        groups = re.split(r"\s+(?=[A-Z][A-Z0-9]{1,4}/)", section18)
        briefing_groups = ("PBN/", "NAV/", "REG/", "SEL/", "CODE/", "RMK/")
        selected = " ".join(group for group in groups if group.startswith(briefing_groups))
        lines = [
            "", *self.banner(),
            f"ACARS USE {self.flight_display}/{self.date[:2]}          LOCAL DEP DATE IS {local_date}", "",
            "     FLIGHT DISPATCH RELEASE ACKNOWLEDGEMENT - CAPTAIN COPY", "",
            "I CONSIDER ALL FACTORS INCLUDING MY OWN PHYSICAL",
            "CONDITION SATISFACTORY FOR THIS FLIGHT.", "",
            *self.summary(), "",
            STARS, f"TARGET LANDING WINDOW    *** {on} - {into} ***", STARS, "",
            f"{self.rules} ICAO FLIGHT PLAN",
            *wrap(f"SHIP {self.ship} {aircraft}/{equipment}".rstrip("/")),
            *wrap(selected),
            f"ELEVATION {self.airport('origin')} {self.get('origin/elevation'):>6} FT"
            f"     {self.airport('destination')} {self.get('destination/elevation'):>5} FT",
            "", *wrap(self.route()), "",
            f"FL {self.initial_fl()} T-O-C WINDS {wind or '-----'} ISA {isa or '---'}",
            f"ETE- {self.ete} NM {self.get('general/route_distance')} TAS {self.get('general/cruise_tas')}",
            f"SCHEDULED GATE {self.gate or '---'}", "",
        ]
        fields = (
            ("PASSENGERS", "weights/pax_count"), ("CARGO", "weights/cargo"),
            ("ZERO FUEL WT", "weights/est_zfw"), ("BLOCK FUEL", "fuel/plan_ramp"),
            ("MIN FUEL FOR T/O", "fuel/min_takeoff"), ("RAMP WT", "weights/est_ramp"),
            ("TAKEOFF GROSS WT", "weights/est_tow"), ("FMS RESERVE FUEL", None),
            ("LANDING WT", "weights/est_ldw"),
        )
        for label, path in fields:
            amount = self.get(path) if path else self.minimum_landing()
            lines.append(f"{label:<20}{amount:>6}")
        return lines

    def minimum_landing(self):
        takeoff = number(self.get("fuel/min_takeoff"))
        burn = number(self.get("fuel/enroute_burn"))
        return f"{takeoff - burn:.0f}" if takeoff is not None and burn is not None and takeoff >= burn else ""

    def initial_fl(self):
        return self.get("atc/initial_alt") or scaled(self.get("general/initial_altitude"), 100)

    def fuel_plan(self):
        units = self.get("params/units").upper()
        factor = number(self.get("aircraft/fuelfactor", self.get("aircraft/fuelfact")))
        perf = "----"
        if factor is not None:
            correction = round((factor - 1) * 100, 1)
            perf = f"{'MINUS' if correction < 0 else 'PLUS'} {abs(correction):.1f}"
        lines = [
            RULE, f"FFF / PERF        {perf:<18}COST INDEX   {self.get('general/costindex')}",
            RULE, f"{f'FLIGHT PLAN FUEL ({units})':<35}REQUIRED     DISCRETIONARY",
            "                                   TIME/BURN    TIME/BURN", RULE,
        ]

        def row(label, elapsed, fuel, discretionary=False, show_zero_hour=False):
            time = duration(elapsed, compact=not show_zero_hour)
            columns = (" " * 14 if discretionary else "") + f"{time:>5}/{fuel:>6}"
            return f"{label:<34}{columns}"

        lines += [
            row("TAXI", self.get("times/taxi_out"), self.get("fuel/taxi"), True),
            row(f"TRIP {self.airport('origin')}-{self.airport('destination')}",
                self.get("times/est_time_enroute"), self.get("fuel/enroute_burn")),
        ]
        if self.get("alternate/icao_code"):
            alt_fl = scaled(self.get("alternate/cruise_altitude"), 100)
            lines.append(row(f"ALTN {self.airport('alternate')}     FL{alt_fl}",
                             self.get("alternate/ete"), self.get("fuel/alternate_burn")))
        lines.append(row("RESERVE FUEL", self.get("times/reserve_time"), self.get("fuel/reserve")))
        if number(self.get("fuel/etops")):
            lines.append(row("ETOPS FUEL", self.get("times/etopsfuel_time"), self.get("fuel/etops")))
        lines.append(row("CONTINGENCY FUEL", self.get("times/contfuel_time"),
                         self.get("fuel/contingency"), show_zero_hour=True))
        for bucket in self.root.findall("fuel_extra/bucket"):
            if number(value(bucket, "fuel")):
                lines.append(row(value(bucket, "label")[:33], value(bucket, "time"),
                                 value(bucket, "fuel"), value(bucket, "required") != "1"))
        if not self.root.findall("fuel_extra/bucket") and number(self.get("fuel/extra")):
            lines.append(row("EXTRA FUEL", self.get("times/extrafuel_time"), self.get("fuel/extra")))
        minimum, block = self.get("fuel/min_takeoff"), self.get("fuel/plan_ramp")
        landing = self.get("fuel/plan_landing")
        min_landing = self.minimum_landing()
        delay = (str(int(float(landing) - float(min_landing)))
                 if number(landing) is not None and min_landing else "")
        names = [value(fix, "ident") for fix in self.fixes
                 if value(fix, "ident") not in {"TOC", "TOD", "TOC2", "TOD2"}]
        if self.origin and self.origin not in names[:1]:
            names.insert(0, self.origin)
        if self.destination and self.destination not in names[-1:]:
            names.append(self.destination)
        fixes = textwrap.wrap(" ".join(names), WIDTH, initial_indent="FIX LIST ",
                              subsequent_indent="         ")
        lines.extend([
            RULE, " " * 36 + "*" * 10,
            f"{'MIN FUEL FOR T/O':<36}* {minimum:>6} *",
            " " * 36 + "*" * 10 + " " * 4 + "*" * 10,
            f"{'BLOCK FUEL':<50}* {block:>6} *", " " * 50 + "*" * 10,
            RULE, "ENROUTE FUEL PLAN", RULE,
            f"*** PLANNED LNDG FUEL AT DEST     *** {landing:>6} ***",
            f"*** MINIMUM LNDG FUEL AT DEST     *** {min_landing:>6} ***",
            f"*** AVAIL DELAY FUEL ***               {delay:>6}",
            RULE, "CONTINGENCY FUEL ANALYSIS",
            f"95PCT                    -TIME/   {self.get('fuel/contingency_95', 'N/A')}",
            f"99PCT                    -TIME/   {self.get('fuel/contingency_99', 'N/A')}",
            RULE, row("TAXI IN", self.get("times/taxi_in"), self.get("fuel/taxi_in")),
            RULE, "", *fixes,
        ])
        return lines

    def dispatch(self):
        lines = [STARS, f"MEL ITEMS FOR SHIP NUMBER {self.ship}",
                 self.get("maintenance/mel", "NO MEL DATA PROVIDED"),
                 STARS, RULE, "** DISPATCHER REMARKS **"]
        remarks = [node.text.strip() for node in self.root.findall("general/dx_rmk")
                   if node.text and node.text.strip()]
        lines.extend(f"{i:02d} {remark}" for i, remark in enumerate(remarks, 1))
        if not remarks:
            lines.append("NONE PROVIDED")
        airports = self.root.findall("etops/suitable_airport")
        if airports:
            lines.extend(["", f"ETOPS ALTERNATES - {self.get('etops/rule')} MINUTES"])
            for airport in airports:
                windows = []
                for key in ("suitability_start", "suitability_end"):
                    source = value(airport, key)
                    windows.append(source[11:16].replace(":", "") + "Z" if len(source) >= 16 else "----Z")
                lines.append(f"   {value(airport, 'icao_code'):<10}{windows[0]}-{windows[1]}")
        points = list(self.root.findall("etops/critical_point"))
        point_types = {value(point, "fix_type") for point in points}
        for kind in ("entry", "exit"):
            point = self.root.find(f"etops/{kind}")
            if point is not None and kind.upper() not in point_types:
                points.append(point)
        if points:
            lines.extend(["", "** ETP/ETOP INFORMATION **",
                          "POINT    LAT/LONG             ELAPSED     FOB     CRIT FUEL"])
            for point in points:
                lat = coordinate(value(point, "pos_lat", value(point, "pos_lat_fix")), True)
                lon = coordinate(value(point, "pos_long", value(point, "pos_long_fix")), False)
                elapsed = duration(value(point, "elapsed_time"))
                kind = value(point, "fix_type", point.tag.upper())
                lines.append(f"{kind:<9}{lat:<8}{lon:<11}{elapsed:>7}"
                             f"{value(point, 'est_fob'):>10}{value(point, 'critical_fuel'):>12}")
        # Use the FlightKeys direction/track selection. Its layout markers
        # belong to that renderer, so only pass through the track message.
        selected = flightkeys.write_nat_tracks_section(self.root)
        normalized = " ".join(selected.split()).upper()
        tracks = [
            line.rstrip()
            for track in self.root.findall("tracks/nat_notams/*")
            if (message := (track.text or "").strip())
            and " ".join(message.split())[:65].upper() in normalized
            for line in message.splitlines()
        ]
        if not tracks:
            tracks = [line for line in selected.splitlines()
                      if line.strip() and not line.startswith("[") and line.strip() != "NAT-TRACKS"]
        if tracks:
            lines.extend(["", "** NAT TRACKS **", *tracks])
        lines.extend(["", RULE, "-OVERFLT AUTHORIZATIONS", "",
                      self.get("general/overflight_authorizations", "NO AUTHORIZATION DATA PROVIDED")])
        return lines

    def position_report_indices(self):
        if not self.airline:
            return set()
        cruise = []
        tod = None
        for index, fix in enumerate(self.fixes):
            stage = value(fix, "stage").upper()
            ident = value(fix, "ident").upper()
            elapsed = number(value(fix, "time_total"))
            if ident in {"TOD", "TOD2"} or stage in {"DSC", "DES"}:
                if ident in {"TOD", "TOD2"}:
                    tod = elapsed
                break
            if stage == "CRZ" and ident and ident not in {"TOC", "TOC2"} and elapsed is not None and elapsed >= 0:
                cruise.append((index, elapsed))
        if not cruise:
            return set()
        # Without a timed TOD, the last timed cruise fix bounds the schedule.
        cruise_end = tod if tod is not None and tod > 0 else cruise[-1][1]
        if 0 < cruise_end < POSITION_REPORT_SECONDS:
            return {min(cruise, key=lambda fix: abs(fix[1] - cruise_end / 2))[0]}
        reports = set()
        next_report = POSITION_REPORT_SECONDS
        for index, elapsed in cruise:
            if next_report <= elapsed:
                reports.add(index)
                # Keep milestones on the takeoff clock, even after a late fix.
                next_report = (int(elapsed // POSITION_REPORT_SECONDS) + 1) * POSITION_REPORT_SECONDS
        return reports

    def navigation(self):
        out_z, out_l = self.clock("est_out", "origin")
        off_z, off_l = self.clock("est_off", "origin")
        on_z, on_l = self.clock("est_on", "destination")
        in_z, in_l = self.clock("est_in", "destination")
        offset_origin, offset_dest = self.offsets.values()
        tz_difference = ""
        if offset_origin is not None and offset_dest is not None:
            diff = offset_dest - offset_origin
            tz_difference = f"TZDIF {'MINUS' if diff < 0 else 'PLUS'} {abs(diff):g} HRS"
        intro = [
            RULE, *self.schedule(), RULE,
            " PLND      PLND         TAKEOFF       ETE   ETA     PLND   PLND",
            " OUT       OFF                                      ON     IN",
            f" {out_z:<10}{off_z:<17}Z        {self.ete:<9}Z   {on_z:<7}{in_z}",
            f" {out_l:<10}{off_l:<10}{tz_difference:<26}L   {on_l:<7}{in_l}",
        ]
        prime = [RULE, *NAV_COLUMNS, RULE]
        ramp = scaled(self.get("fuel/plan_takeoff", self.get("fuel/min_takeoff")), 1000, 1)
        lat = coordinate(self.get("origin/pos_lat"), True)
        lon = coordinate(self.get("origin/pos_long"), False)
        groups = [[f" TAXI           {lat:<32}{self.ete:>7}",
                   f"{self.origin:<16}{lon:<16}CLB{' ' * 22}{ramp:>5}", RULE]]
        ete = number(self.get("times/est_time_enroute"))
        oceanic_points = sorted(
            (elapsed, name, point)
            for name in ("entry", "exit")
            if (point := self.root.find(f"etops/{name}")) is not None
            and (elapsed := number(value(point, "elapsed_time"))) is not None
        )
        previous = 0
        step_levels = dict(re.findall(r"([A-Z0-9]+)/([0-9]{4})(?:/|$)",
                                      self.get("general/stepclimb_string")))
        idents = [value(fix, "ident") for fix in self.fixes]
        labels = [NAV_LABELS.get(ident, ident) for ident in idents]
        reports = self.position_report_indices()
        for index, (fix, ident, fix_label) in enumerate(zip(self.fixes, idents, labels)):
            stage = value(fix, "stage")
            mag, true = value(fix, "track_mag"), value(fix, "track_true")
            altitude = scaled(value(fix, "altitude_feet"), 100)
            top = ident in {"TOC", "TOC2"}
            level = f"FL{altitude}" if (top or stage == "CRZ") and altitude else stage.replace("DSC", "DES")
            ias = value(fix, "ind_airspeed")
            mach = scaled(value(fix, "mach"), 1, 2).lstrip("0")
            if stage != "CRZ" and not top:
                ias_mach = ""
            else:
                ias_mach = "/".join(filter(None, (ias, mach.lstrip("0"))))
            elapsed = number(value(fix, "time_total"))
            remain = duration(max(ete - elapsed, 0), compact=True) if ete is not None and elapsed is not None else ""
            lat = coordinate(value(fix, "pos_lat"), True)
            lon = coordinate(value(fix, "pos_long"), False)
            leg_fuel = scaled(value(fix, "fuel_leg"), 1000, 1)
            onboard = scaled(value(fix, "fuel_plan_onboard"), 1000, 1)
            leg_time = duration(value(fix, "time_leg"), compact=True, nearest=True)
            gs, dist = value(fix, "groundspeed"), value(fix, "distance")
            group = [
                f" {value(fix, 'via_airway'):<15}{lat:<10}{'M' + mag if mag else '':<5}"
                f"{ias_mach:<7}{gs:>4}{leg_time:>5}{remain:>6}{leg_fuel:>9}",
                f"{fix_label:<16}{lon:<10}{'T' + true if true else '':<5}"
                f"{level:<7}{dist:>4}{onboard:>20}",
            ]
            if index in reports:
                estimate, next_fix = (labels[index + 1:index + 3] + ["", ""])[:2]
                group += [POSITION_REPORT_COLUMNS, "",
                          f"{fix_label:<26}{estimate:<18}{next_fix}", "",
                          f"  ** {self.airline} POSN RPT **"]
            for fir in fix.findall("fir_crossing/fir"):
                entry_lat = coordinate(value(fir, "pos_lat_entry"), True)
                entry_lon = coordinate(value(fir, "pos_long_entry"), False)
                group += ["", f"  ** FIR {value(fir, 'fir_icao')} {entry_lat} {entry_lon} **"]
            if elapsed is not None:
                for event_time, name, point in oceanic_points:
                    if previous <= event_time < elapsed:
                        event_lat = coordinate(value(point, "pos_lat_fix"), True)
                        event_lon = coordinate(value(point, "pos_long_fix"), False)
                        group += ["", f"  ** ETOPS {name.upper()} AT {event_lat} {event_lon} **"]
                previous = elapsed
            if top:
                group += ["", f"  ** COST INDEX {self.get('general/costindex')} **",
                          STARS, "NAV ACCURACY CHECKS COMPLETED ----", STARS]
            if ident in step_levels and level.startswith("FL"):
                current, target = int(level[2:]), int(step_levels[ident])
                if target != current:
                    group += ["", f"  ** {'CLIMB' if target > current else 'DESCENT'} TO FL{target:03} **"]
            group.append(RULE)
            groups.append(group)
        nav_pages = [intro + prime]
        for group in groups:
            if len(nav_pages[-1]) + len(printable_lines(group)) > LINES:
                nav_pages.append(prime.copy())
            nav_pages[-1].extend(group)
            if any(line.startswith("NAV ACCURACY") for line in group) and group is not groups[-1]:
                nav_pages.append(prime.copy())
        return nav_pages

    @staticmethod
    def wind(fix):
        heading = number(value(fix, "wind_dir"))
        velocity = number(value(fix, "wind_spd"))
        return f"{round(heading / 10) * 10 % 360:03d}{round(velocity):02d}" if (
            heading is not None and velocity is not None) else ""

    def forecast_winds(self):
        levels = ("24000", "30000", "34000", "39000")
        lines = [STARS, "ENROUTE FORECAST WINDS",
                 "FIX          CRZ FL     FL240     FL300     FL340     FL390",
                 "        TROP SAT TAT    SAT TAT SAT TAT SAT TAT SAT TAT"]
        for fix in self.fixes:
            ident = value(fix, "ident")
            if value(fix, "stage") != "CRZ" or ident.startswith(("TOC", "TOD")):
                continue
            profile = {value(level, "altitude"): level for level in fix.findall("wind_data/level")}
            winds = [self.wind(profile[alt]) if alt in profile else "" for alt in levels]
            sat = [value(profile[alt], "oat") if alt in profile else "" for alt in levels]
            trop = scaled(value(fix, "tropopause_feet"), 1000)
            flight_level = scaled(value(fix, "altitude_feet"), 1000)
            oat = value(fix, "oat")
            temperatures = [value(fix, "tat"), *(value(profile[alt], "tat") if alt in profile else ""
                                                for alt in levels)]
            pairs = [f"{ambient:>3} {total:>3}" for ambient, total in zip([oat, *sat], temperatures)]

            lines.extend([
                f"{ident:<12}{flight_level:>3} {self.wind(fix):5}   " + "".join(f"{wind:<9}" for wind in winds),
                f"{trop:>12} {pairs[0]}   " + "  ".join(pairs[1:]),
            ])
        if len(lines) == 4:
            lines.append("NO ENROUTE FORECAST WINDS PROVIDED")
        wind_time = time_text(self.get("database_updates/winds"), "%H%MZ")
        lines.extend([RULE, f"FORECAST WINDS *{wind_time}*" if wind_time else "FORECAST WINDS", RULE])
        if self.fixes:
            descents = {int(alt): level for level in self.fixes[-1].findall("wind_data/level")
                        if (alt := value(level, "altitude")).isdigit() and 5000 <= int(alt) <= 35000}
            if descents:
                ordered = sorted(descents, reverse=True)
                lines.extend(["DESCENT FORECAST WINDS",
                              " ".join(f"{alt:05}" for alt in ordered),
                              " ".join(f"{self.wind(descents[alt]):5}" for alt in ordered)])
        lines.append(STARS)
        return lines

    def company_notams(self):
        lines = [RULE, "                       COMPANY NOTAMS", RULE, ""]
        for label, tag in (("COMPANY AIRPORT NOTAMS", "airport"),
                           ("COMPANY AIRPORT PAIR NOTAMS", "airport_pair"),
                           ("FLIGHT OPERATIONS AND MAINTENANCE REMARKS", "operations"),
                           ("ALTERNATE AND ENROUTE COMPANY AIRPORT NOTAMS", "alternate"),
                           ("WAYPOINT NOTAMS (COMPANY AND GOVERNMENT)", "waypoint")):
            data = self.get(f"company_notams/{tag}", "NONE PROVIDED")
            lines.extend([f" {label} ".center(63, "-"), data, ""])
        lines.extend([self.get("crew/dx"), f"{self.identity()} {self.pair} {self.issue}"])
        return lines

    def station_groups(self):
        for path, role, code in (
            ("origin", "ORIGIN", "orig"), ("destination", "DESTINATION", "dest"),
            ("alternate", "ALTERNATE", "altn"), ("takeoff_altn", "TAKEOFF ALTERNATE", "toaltn"),
            ("enroute_altn", "ENROUTE ALTERNATE", "eualtn"),
            ("etops/suitable_airport", "ENROUTE ALTERNATES/ETP", "etops"),
        ):
            yield role, self.root.findall(path), code

    def notams(self):
        lines = ["", "                            NOTAMS", "",
                 f"{self.airline}{self.flight_display}/{self.date[:2]} REV {self.revision.zfill(2)} {self.pair}"]
        seen = set()

        def append_record(node, icao, label, station_record):
            ident = value(node, "notam_id")
            effective = value(node, "date_effective" if station_record else "notam_effective_dtg")
            expiry = value(node, "date_expire" if station_record else "notam_expire_dtg")
            scheduled = value(node, "notam_schedule")
            part = value(node, "notam_part", "1")
            body = value(node, "notam_text" if station_record else "notam_report")
            raw = value(node, "notam_text") if not station_record else ""
            fields = dict(re.findall(r"(?ms)^\s*([D-G])\)\s*(.*?)(?=\n\s*[A-Z]\)|\Z)", raw))
            if fields.get("E"):
                body = "\n".join(fields[key].strip() if key == "E" else f"{key}) {fields[key].strip()}"
                                 for key in ("E", "F", "G") if fields.get(key))
                scheduled = scheduled or fields.get("D", "").strip()
            if not body:
                body = value(node, "notam_text", value(node, "notam_raw"))
            if not body:
                return
            start = self.notam_time(effective)
            key = (icao, ident, part, start) if ident else (icao, body)
            if key in seen:
                return
            seen.add(key)
            if station_record:
                end = self.notam_time(expiry)
                estimated = value(node, "date_expire_is_estimated").lower() in {"1", "true", "yes"}
                span = self.notam_span(start, end)
                if estimated:
                    span += " EST"
            else:
                estimated = value(node, "notam_expire_dtg_estimated")
                end = self.notam_time(expiry or estimated)
                span = self.notam_span(start, end)
                if estimated and not expiry:
                    span += " EST"
            lines.append(" ".join(filter(None, (label, ident, span))))
            if scheduled:
                lines.append(scheduled)
            lines.extend([unescape(body), ""])

        for _, stations, _ in self.station_groups():
            for station in stations:
                icao = value(station, "icao_code")
                label = value(station, "iata_code", icao)
                if not station.findall("notam"):
                    continue
                lines.extend(["", f"      *****{icao}/{label} -- {value(station, 'name')}*****",
                              "", "      ***GEN***", "      **AIRPORT**", ""])
                for node in station.findall("notam"):
                    append_record(node, icao, label, True)
        grouped = {}
        for node in self.root.findall("notams/notamdrec"):
            icao = value(node, "icao_id", value(node, "cns_location_id"))
            grouped.setdefault(icao, []).append(node)
        for icao, records in grouped.items():
            heading = ["", f"      *****{icao or 'ENROUTE'}*****", "", "      **FIR/UIR**", ""]
            start = len(lines)
            for node in records:
                append_record(node, icao, icao, False)
            if len(lines) > start:
                lines[start:start] = heading
        if not seen:
            lines.extend(["", "NO NOTAMS PROVIDED"])
        return lines

    @staticmethod
    def notam_span(start, end):
        if not start:
            return end
        if end and start.endswith("Z") and end.endswith("Z"):
            return f"{start[:-1]}-{end}"
        return f"{start}-{end or 'UFN'}"

    @staticmethod
    def notam_time(raw):
        if not raw:
            return ""
        instant = flightkeys._parse_iso_date(raw) if "-" in raw else flightkeys._parse_dtg(raw)
        return instant.strftime("%d%b%H%MZ").upper() if instant else raw

    def weather(self):
        order = {"DESTINATION": 0, "ALTERNATE": 1, "ORIGIN": 2}
        groups = sorted(self.station_groups(), key=lambda group: order.get(group[0], 3))
        out_z, out_l = self.clock("est_out", "origin")
        in_z, in_l = self.clock("est_in", "destination")
        lines = ["", "            WEATHER BRIEFING",
                 f"{self.airline}{self.flight}/{self.date[:2]} {self.pair} SH-{self.ship} RLS {self.revision}",
                 f"FL {self.initial_fl()}       ETE {self.ete}      {self.issue}",
                 f"{self.orig_iata} {out_z} {out_l}-{self.dest_iata} {in_z} {in_l}",
                 f"ALTN {self.airport('alternate')}     TAKEOFF ALTN {self.airport('takeoff_altn')}",
                 self.route().replace(" ", "."), ""]
        for role, stations, code in groups:
            if not stations and role not in {"ORIGIN", "DESTINATION"}:
                continue
            for key, title in (("metar", "WEATHER"), ("taf", "FORECAST")):
                lines.append(f"              {role} {title}")
                reports = [node.text.strip() for node in self.root.findall(f"weather/{code}_{key}")
                           if node.text and node.text.strip()]
                if not reports:
                    reports = [value(station, key) for station in stations if value(station, key)]
                for report in reports:
                    if key == "taf":
                        lines.append(" TERMINAL FORECAST")
                    lines.extend(printable_lines([part if i else f"{key.upper()} {part}"
                                                  for i, part in enumerate(report.splitlines())]))
                if not reports:
                    lines.append(f"{key.upper()} NIL")
                lines.append("")
        sigmets = self.root.findall("sigmets/sigmet") or self.root.findall("weather/sigmets/sigmet")
        if sigmets:
            lines.extend(["              ENROUTE SIGMETS",
                          *(value(item, "text") for item in sigmets), ""])
        lines.append(f"WEATHER BRIEFING {self.airline}{self.flight}/{self.date[:2]} RLS NBR {self.revision.zfill(2)} END")
        return lines

    def crew(self):
        pilots = [name for role in ("cpt", "fo") for node in self.root.findall(f"crew/{role}")
                  if (name := (node.text or "").strip())]
        cabin = [name for role in ("pu", "fa") for node in self.root.findall(f"crew/{role}")
                 if (name := (node.text or "").strip())]
        lines = ["", "CREW MEMBER LIST",
                 f"{self.airline}{self.flight}/{self.date[:2]}/RLS {self.revision}    {self.pair}    {self.issue}",
                 "", f" {len(pilots)}P"]
        lines.extend(f"    PLT {chr(65 + i)}  {name}" for i, name in enumerate(pilots))
        lines.extend(["", f"{len(cabin):>2}F"])
        lines.extend(f"    F/A {chr(65 + i)}  {name}" for i, name in enumerate(cabin))
        lines.extend(["", f"         CREW FOR {self.airline}{self.flight}/{self.date[:2]} RLS NBR {self.revision.zfill(2)}"])
        return lines

    def performance(self):
        # FlightKeys' TPS path also reads this tag for the calm-wind and
        # landing scenarios that are absent from the structured runway list.
        raw = self.get("text/tlr_section", self.get("tlr_section"))
        report = source_lines(raw)
        if report:
            return [STARS, *report]
        takeoff = self.root.find("tlr/takeoff")
        landing = self.root.find("tlr/landing")
        if takeoff is None and landing is None:
            return []
        lines = [STARS, f"TAKEOFF AND LANDING REPORT {self.airline} {self.flight} "
                 f"{self.origin}-{self.destination} {self.date}",
                 f"A/C {self.get('aircraft/reg')} {self.get('aircraft/name')} {self.get('aircraft/engines')}"]
        if takeoff is not None:
            lines.extend(["", "/// TAKEOFF DATA ///", *self.conditions(takeoff),
                          "RWY   TORA   MAX WT FLP     V1  VR  V2  THRUST / TEMP   LIMIT"])
            for runway in takeoff.findall("runway"):
                fields = [value(runway, key) for key in (
                    "identifier", "length_tora", "max_weight", "flap_setting",
                    "speeds_v1", "speeds_vr", "speeds_v2", "thrust_setting",
                    "flex_temperature", "limit_code")]
                lines.append(("{:<5}{:>5}{:>9} {:<7}{:>4}{:>4}{:>4}  "
                              "{:<8}{:>3}   {}").format(*fields))
        if landing is not None:
            lines.extend(["", "/// LANDING DATA ///", *self.conditions(landing),
                          "RWY        LDA   DRY MAX WT   WET MAX WT  NOTES"])
            for runway in landing.findall("runway"):
                rwy, lda, dry, wet, ils = (value(runway, key) for key in (
                    "identifier", "length_lda", "max_weight_dry", "max_weight_wet", "ils_frequency"))
                lines.append(f"{rwy:<7}{lda:>7}{dry:>13}{wet:>13}  {f'ILS {ils}' if ils else ''}")
            lines.extend(["", "LANDING DISTANCE", "SURFACE       LDW    VREF     ACTUAL     FACTORED"])
            for surface in ("dry", "wet"):
                row = landing.find(f"distance_{surface}")
                if row is not None:
                    fields = [value(row, key) for key in ("weight", "speeds_vref", "actual_distance", "factored_distance")]
                    lines.append(f"{surface.upper():<10}" + "{:>7}{:>8}{:>11}{:>13}".format(*fields))
        return lines

    @staticmethod
    def performance_pages(lines):
        # Keep the second dry takeoff scenario and the landing runway tables
        # with their column headings, as in the reference packet.
        starts = [0]
        for i, line in enumerate(lines):
            plus_weight = re.match(r"-+\s*DRY RWY - PTOW PLUS ", line)
            landing_runways = ("ACARS RUNWAYS" in line and i + 1 < len(lines)
                               and "PMRLW" in lines[i + 1])
            if (plus_weight or landing_runways) and i > starts[-1]:
                starts.append(i)
        return [lines[start:end] for start, end in zip(starts, starts[1:] + [len(lines)])]

    @staticmethod
    def conditions(phase):
        node = phase.find("conditions")
        if node is None:
            return []
        return [" ".join(f"{label} {value(node, key)}" for label, key in (
            ("APT", "airport_icao"), ("RWY", "planned_runway"),
            ("OAT", "temperature"), ("QNH", "altimeter"))),
            f"WIND {value(node, 'wind_direction')}/{value(node, 'wind_speed')} "
            f"PLANNED WT {value(node, 'planned_weight')}  {value(node, 'surface_condition').upper()}", ""]

    def chart_sources(self):
        directory = self.get("images/directory")
        for entry in self.root.findall("images/map"):
            link = value(entry, "link")
            if not link:
                continue
            url = urljoin(directory.rstrip("/") + "/", link)
            parts = urlsplit(url)
            host = parts.hostname or ""
            if parts.scheme == "https" and (host == "simbrief.com" or host.endswith(".simbrief.com")):
                yield value(entry, "name", "Chart"), url

    def sections(self, performance, override_sheet):
        yield "Release acknowledgement", [self.acknowledgement()]
        yield "Captain copy", [self.captain_copy()]
        yield "Fuel plan", [self.fuel_plan()]
        yield "Dispatcher remarks", [self.dispatch()]
        yield "Navigation log", self.navigation()
        yield "Forecast winds", [self.forecast_winds()]
        yield "Company NOTAMs", [self.company_notams()]
        yield "NOTAMs", [self.notams()]
        yield "Aircraft discrepancy report", [[
            "", "AIRCRAFT DISCREPANCY REPORT - CAPTAIN COPY", f"         FOR SHIP {self.ship}",
            "CODE      LOC DATE     DESCRIPTION",
            self.get("maintenance/discrepancies", "                      NO DISCREPANCY DATA PROVIDED"),
            "END OF REPORT",
        ]]
        yield "Weather briefing", [self.weather()]
        yield "Crew member list", [self.crew()]
        if performance:
            yield "Takeoff and landing report", self.performance_pages(performance)
        if override_sheet:
            yield "Takeoff performance", [override_sheet]


def source_lines(raw):
    lines = []
    for line in unescape(raw).splitlines():
        line = line.rstrip()
        if (line.strip() not in {"[PAGEBREAK]", "[TLR_START]", "[TPS_START]"}
                and not re.search(r"simbrief|not for real world navigation|^\s*page \d+ of \d+\s*$", line, re.I)):
            lines.append(line)
    return lines


def printable_lines(lines, width=WIDTH):
    result = []
    for entry in lines:
        for line in entry.split("\n"):
            line = line.expandtabs().rstrip()
            if len(line) <= width:
                result.append(line)
            else:
                indent = " " * min(10, len(line) - len(line.lstrip()))
                result.extend(textwrap.wrap(line.lstrip(), width, initial_indent=indent,
                                           subsequent_indent=indent, break_on_hyphens=False))
    return result


def write_pdf(filename, sections, charts=()):
    if PRINT_FONT not in pdfmetrics.getRegisteredFontNames():
        pdfmetrics.registerFont(TTFont(PRINT_FONT, str(PRINT_FONT_PATH)))
    cell_width = pdfmetrics.stringWidth("M", PRINT_FONT, 1)
    body_size = 6 / cell_width
    pdf = canvas.Canvas(str(filename), pagesize=A4, invariant=True)
    pdf.setTitle("Cardinal Dispatch Release")
    pdf.setAuthor("CCI")
    pdf.setSubject("CCI Cardinal release")
    for index, (title, blocks) in enumerate(sections):
        key = f"section-{index}"
        pdf.bookmarkPage(key)
        pdf.addOutlineEntry(title, key)
        for block in blocks:
            # TLR was already typeset as a fixed-width table. Use a smaller
            # size when needed so its columns stay on their original rows.
            performance = title in {"Takeoff and landing report", "Takeoff performance"}
            width = 92 if performance else WIDTH
            rows = printable_lines(block, width)
            longest = max(65, max(map(len, rows), default=0))
            font = min(body_size, (A4[0] - 102) / (longest * cell_width)) if performance else body_size
            for start in range(0, len(rows), LINES):
                body = pdf.beginText(51, 772)
                body.setFont(PRINT_FONT, font)
                body.setLeading(12.5)
                for line in rows[start:start + LINES]:
                    body.textLine(line.encode("cp1252", errors="replace").decode("cp1252"))
                pdf.drawText(body)
                pdf.showPage()
    for index, (name, url) in enumerate(charts):
        key = f"chart-{index}"
        pdf.bookmarkPage(key)
        pdf.addOutlineEntry(name, key)
        pdf.setFont(PRINT_FONT, body_size)
        pdf.drawString(51, 772, name)
        try:
            response = requests.get(url, timeout=5, allow_redirects=False)
            response.raise_for_status()
            image = ImageReader(BytesIO(response.content))
            width, height = image.getSize()
            scale = min((A4[0] - 100) / width, 693 / height)
            pdf.drawImage(image, 51, 756 - height * scale, width * scale, height * scale)
        except (requests.RequestException, OSError, ValueError):
            pdf.drawString(51, 750, "CHART UNAVAILABLE")
        pdf.showPage()
    pdf.save()


def get_report_type():
    return "TLR"


def generate_enhanced_howgozit(user_id, output_path=None, gate=""):
    xml = fetch_simbrief_data(user_id)
    root = flightkeys.parse_xml_string(xml)
    if root is None or root.tag != "OFP":
        raise ValueError("Expected an OFP XML document for the Cardinal release.")
    release = DeltaRelease(root, gate)
    folder = Path(output_path).parent if output_path else Path.cwd()

    def safe(value, fallback):
        return re.sub(r"[^A-Za-z0-9]", "", value)[:16] or fallback

    prefix = (safe(release.origin, "ORIG") + safe(release.destination, "DEST")
              + safe(release.flight, "FL001") + safe(release.date, "NODATE"))
    performance = release.performance()
    runways, info, anti_ice, runway_lines = [], {}, False, []
    override_sheet = []
    report_type = get_report_type()
    if root.find("tlr/takeoff") is not None or current_override():
        runways, info, anti_ice, runway_lines = flightkeys.extract_runway_data(root)
        elevation = int(number(release.get("origin/elevation")) or 0)
        tps = flightkeys.write_takeoff_performance_string(
            info, runways, anti_ice, runway_lines,
            airport_altitudes=flightkeys.get_airport_specific_altitudes(release.origin, elevation),
            max_elevation=elevation, icao_code=release.get("aircraft/icaocode", "XXXX"),
            xml_root=root, atis_text=release.get("weather/orig_atis"),
        )
        if report_type == "TPS" and tps:
            # Retain the native TPS/W&B formatting in the explicitly selected companion.
            flightkeys.save_as_pdf(str(folder / f"{prefix}-WB.pdf"), tps)
        elif current_override() and tps:
            override_sheet = ["CCI TAKEOFF PERFORMANCE - DISPATCH OVERRIDE", "", *source_lines(tps)]
    if report_type == "TLR" and (performance or override_sheet):
        reports = [("Takeoff and landing report", release.performance_pages(performance))] if performance else []
        if override_sheet:
            reports.append(("Takeoff performance", [override_sheet]))
        write_pdf(folder / f"{prefix}-TLR.pdf", reports)
    write_pdf(folder / f"{prefix}-RLS.pdf", release.sections(performance, override_sheet), release.chart_sources())
    return "\n".join(performance), info, runways, anti_ice, runway_lines
