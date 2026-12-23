"""Pilgrim regional-airline release; common Pioneer/JetPlan dispatch pipeline."""
from pathlib import Path
from datetime import datetime, timezone
import math
import re
import textwrap
import xml.etree.ElementTree as ET

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

import MASTERLOG as flightkeys
import MASTERLOG_JetPlan as pioneer
from fos_pages import flightkeys_context
from release_schedule import published_timing, recorded_actual_times
from dispatch_tps_override import current_override

fetch_simbrief_data = pioneer.fetch_simbrief_data
WIDTH = 65
TEXT_WIDTH = 61
PAGE_LINES = 49
KEEP_LINES = 14  # Longer tables run across pages, as on the reference.
RULE = "." * 61
NAV_HEADER = (
    "CKPT   LAT      LONG       SEG           SEG  TTL       ADBO",
    "FREQ   FL WIND  TEMP MH    MC  DIST GS   TIME TIME      FRMG",
)
NOTAM_ORDER = ("AIRPORT", "RUNWAY", "APPROACH AND LANDING", "DEPARTURE PROCEDURES", "NAVIGATION",
               "TAXIWAY", "COMMUNICATION", "GENERAL", "OBSTACLE")


def get_report_type():
    return "TLR"


def field(root, path, default=""):
    return (root.findtext(path) or "").strip() or default


def number(raw):
    try:
        n = float(raw)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def integer(raw, default=""):
    n = number(raw)
    return str(round(n)) if n is not None else default


def clock(raw, fmt="%H%M"):
    n = number(raw)
    if n is None or n < 0:
        return ""
    try:
        return datetime.fromtimestamp(n, timezone.utc).strftime(fmt).upper()
    except (ValueError, OverflowError, OSError):
        return ""


def duration(raw):
    n = number(raw)
    if n is None or n < 0:
        return ""
    h, m = divmod(round(n / 60), 60)
    return f"{h:02d}.{m:02d}"


def coordinate(raw, latitude):
    n = number(raw)
    if n is None or abs(n) > (90 if latitude else 180):
        return ""
    hemi = ("N" if n >= 0 else "S") if latitude else ("E" if n >= 0 else "W")
    deg, tenths = divmod(round(abs(n) * 600), 600)
    return f"{hemi}{deg:0{2 if latitude else 3}d} {tenths/10:04.1f}"


def wind(node, width=6):
    direction, speed = number(field(node, "wind_dir")), number(field(node, "wind_spd"))
    if direction is None or speed is None:
        return "-" * width
    return f"{round(direction)%360:03d}{round(speed):0{width-3}d}"


def level_wind(levels, altitude):
    """Wind at altitude: the forecast level, or a vector blend of the two around it."""
    if altitude in levels:
        return wind(levels[altitude])
    below = max((a for a in levels if a < altitude), default=None)
    above = min((a for a in levels if a > altitude), default=None)
    if below is None or above is None:
        return "-" * 6
    share = (altitude - below) / (above - below)
    east = north = 0.0
    for level, weight in ((below, 1 - share), (above, share)):
        direction, speed = (number(field(levels[level], k)) for k in ("wind_dir", "wind_spd"))
        if direction is None or speed is None:
            return "-" * 6
        east += weight * speed * math.sin(math.radians(direction))
        north += weight * speed * math.cos(math.radians(direction))
    return f"{round(math.degrees(math.atan2(east, north))) % 360:03d}{round(math.hypot(east, north)):03d}"


def flight_level(altitude):
    """Two digits on the tens, as printed on the release; three otherwise."""
    fl = round(altitude / 100)
    return f"{fl // 10:02d}" if fl % 10 == 0 else f"{fl:03d}"


def speed_schedule(raw):
    """SimBrief's low/high/Mach profile as the release prints it: 290/M74 or M74/290."""
    climb = re.fullmatch(r"\d{3}/(\d{3})/(\d{2})", raw)
    descent = re.fullmatch(r"(\d{2})/(\d{3})/\d{3}", raw)
    return f"{climb[1]}/M{climb[2]}" if climb else f"M{descent[1]}/{descent[2]}" if descent else raw


def notam_text(raw):
    """Refill lines the source already wrapped, keeping its short lines."""
    lines = []
    for line in raw.splitlines():
        if lines and len(lines[-1][1]) >= 50:
            lines[-1] = (f"{lines[-1][0]} {line.strip()}", line)
        else:
            lines.append((line.strip(), line))
    return [part for text, _last in lines for part in wrap(text, TEXT_WIDTH)]


def notam_category(category, text, station=""):
    head = re.sub(r"^DLY \S+\s+", "", text.lstrip("- ").upper())
    head = head.removeprefix(f"{station} ") if station else head
    if head.startswith("OBST"):
        return "OBSTACLE"
    if category == "Approach Procedures" or re.match(r"(RWY \S+ )?(ILS|LOC|RNAV|IAP)\b", head):
        return "APPROACH AND LANDING"
    if category in ("SID", "STAR") or "DEPARTURE PROCEDURE" in head or head.startswith("SID"):
        return "DEPARTURE PROCEDURES"
    if category == "Runway" or head.startswith("RWY"):
        return "RUNWAY"
    if head.startswith(("TWY", "TAXI")):
        return "TAXIWAY"
    if head.startswith("COM"):
        return "COMMUNICATION"
    if head.startswith(("NAV", "VOR", "DME", "NDB", "TACAN")):
        return "NAVIGATION"
    if head.startswith(("AD ", "AP ", "SVC")):
        return "AIRPORT"
    return "GENERAL"


def notam_time(raw):
    try:
        return datetime.strptime(raw, "%Y-%m-%dT%H:%M:%SZ").strftime("%d%b%y/%H%M").upper()
    except ValueError:
        return ""


def tlr_rows(raw, ship, codes):
    """The shared TLR, set in the reference report's columns."""
    rows, runways = [], ""
    phase, special, procedures = "takeoff", False, []
    for line in [*printable(raw), ""]:
        tokens = line.split()
        if "LANDING DATA" in line:
            phase = "landing"
        if "ACARS RUNWAYS" in line:
            runways = "header"
            rows.append(" ACARS RUNWAYS ".center(TEXT_WIDTH, "-"))
            continue
        if runways == "header" and tokens[:1] == ["RWY"]:
            runways = "rows"
            rows.append(f"{'RWY':<10}{'ACARS':<10}{'LENGTH':<10}" +
                        (f"{'PMTOW':<10}{'EFP':<10}NOTES" if phase == "takeoff" else "NOTES"))
            continue
        if runways == "rows":
            cell = re.fullmatch(r"(\S+)\s+(\S+)\s+(\d+)\s+(\d+)\s*(DT H\d+|\S+)?\s*(.*)", line)
            if cell:
                rwy, acars, length, weight, efp, notes = (v or "" for v in cell.groups())
                rows.append((f"{rwy:<10}{acars:<10}{length:<10}" +
                             (f"{weight.lstrip('0'):<10}{efp:<10}{notes}" if phase == "takeoff" else notes)).rstrip())
                continue
            runways = ""
        if tokens[:3] == ["RWY", "OAT", "WIND"]:
            # The shared column rule is wider than the page.
            while rows and re.fullmatch(r"[- ]*", rows[-1]):
                rows.pop()
            rows.append("")
            if phase == "takeoff":
                rows.extend(["---  ----  ---  ---------------------- ---  --- --- --- -----",
                             "RWY  MTOW  MT   CONFIG                 FLP   V1  VR  V2 LIMIT"])
            else:
                rows.extend(["------ --- ------ ----- ------ --- ----- --- ----------------",
                             "RWY    OAT WIND   QNH   MRLW   FLP VREF  PWR CONFIG/CONDITION"])
            continue
        if tokens[:2] == ["APT", "PRWY"]:
            rows.append("APT PRWY  POAT PWIND  PQNH  PMRTW  FLP  V1    PTOW MFPTW LIMIT" if phase == "takeoff"
                        else "APT PRWY  POAT PWIND  PQNH  PMRLW  FLP  PLDW  LIMIT")
            continue
        if tokens and tokens[0] in codes and len(tokens) == (14 if phase == "takeoff" else 9):
            apt, rwy, oat, wnd, qnh, limit_weight, flap = tokens[:7]
            start = f"{codes[apt]:<4}{rwy:<6}{oat:<5}{wnd:<7}{qnh:<6}{limit_weight.lstrip('0'):<7}{flap:<5}"
            if phase == "takeoff":
                rows.append(f"{start}{tokens[8]:<6}{tokens[11].lstrip('0'):<5}{tokens[12].lstrip('0'):<6}{tokens[13]}")
            else:
                rows.append(f"{start}{tokens[7].lstrip('0'):<6}{tokens[8]}")
            continue
        if line.startswith("A/C ") and ship:
            line = " ".join(["A/C", ship, *line.split("BEW/CG")[0].split()[2:]])
        for icao, iata in codes.items():
            line = line.replace(f"{icao}-", f"{iata}-").replace(f"-{icao}", f"-{iata}")
        # Hundreds of pounds print without a leading zero, columns unchanged.
        line = re.sub(r"(?<![\w.])0(\d{3}A?)(?![\w.])", r" \1", line)
        if special and line.strip():
            if line[0] == " " and procedures:
                procedures[-1] += " " + line.strip()
            else:
                procedures.append(line.strip())
            continue
        if special:
            for entry in procedures:
                rwy, _, text = entry.partition(" ")
                body = wrap(text, WIDTH - 6)
                rows.extend(f"{rwy if not index else '':<6}{part}" for index, part in enumerate(body))
            special, procedures = False, []
        if "SPECIAL ENG FAIL" in line:
            special = True
        rows.append(line.rstrip())
    return rows


def wrap(text, width=WIDTH, indent=""):
    return textwrap.wrap(" ".join(str(text).split()), width=width,
                         subsequent_indent=indent, break_on_hyphens=False) or [""]


def printable(raw):
    """Remove only renderer markers, retaining meaningful text and table spaces."""
    rows = []
    for line in raw.splitlines():
        line = line.rstrip().expandtabs()
        if line.startswith("[NIL_WX "):
            line = line[len("[NIL_WX "):].rstrip("]")
        elif line.strip() == "[NIL_SIGMET]":
            line = "NO SIGMET PROVIDED"
        elif re.fullmatch(r"\[[A-Z_]+(?::[^\]]*)?\]", line.strip()):
            continue
        rows.append(line.replace("═", "-").replace("—", "-").replace("–", "-"))
    return rows


def marked(raw, start, end=None):
    if start not in raw:
        return ""
    part = raw.split(start, 1)[1]
    return part.split(end, 1)[0] if end and end in part else part


class PilgrimRelease:
    def __init__(self, root, generation=None, gate="", arr_gate=""):
        self.root = root
        self.ctx = flightkeys_context(root)
        self.gate, self.arr_gate = gate, arr_gate
        self.flight = self.get("general/flight_number", "----")
        self.date = clock(self.get("times/sched_out"), "%d%b%y")
        self.issue = clock(self.get("params/time_generated"), "%H%MZ %d%b%y")
        self.revision = str(generation) if generation is not None else self.get("general/release", "1")
        self.origin = self.airport("origin")
        self.destination = self.airport("destination")
        self.alt = self.airport("alternate")
        self.alt2 = self.airport("alternate2")
        self.to_alt = self.airport("takeoff_alternate") or self.airport("takeoff_altn")
        self.reg = self.get("aircraft/reg", self.get("general/reg"))
        self.ship = self.get("aircraft/fin", self.reg[-3:])
        self.aircraft = self.get("aircraft/icaocode", self.get("aircraft/name"))
        self.fixes = root.findall("navlog/fix")
        self.units = self.get("params/units", "lbs").upper()
        self.timing = published_timing(root)
        offset = number(self.get("times/orig_timezone")) or 0
        out = number(self.get("times/sched_out"))
        self.local_out = out + offset * 3600 if out is not None else None

    def get(self, path, default=""):
        return field(self.root, path, default)

    def airport(self, section):
        return self.get(section + "/iata_code", self.get(section + "/icao_code"))

    def mass(self, path, default=""):
        return integer(self.get(path), default)

    def release_page(self):
        # Actual names/booking count come from the saved MobileCCI leg first.
        roster = self.ctx.get("roster") or []
        crew = []
        if roster:
            for person in roster:
                crew.append(f"{person['seat']:<4} {person['name'].upper()} {person.get('emp','')}".rstrip())
        else:
            for role, label in (("cpt", "CAPT"), ("fo", "F/O"), ("pu", "F/A"), ("fa", "F/A")):
                for node in self.root.findall("crew/" + role):
                    if node.text and node.text.strip():
                        crew.append(f"{label:<4} {node.text.strip().upper()}")
        crew = [f"{crew[i]:<30}{crew[i+1] if i+1 < len(crew) else ''}".rstrip() if len(crew[i]) < 30
                else "\n".join(crew[i:i+2]) for i in range(0, len(crew), 2)]
        crew = [line for pair in crew for line in pair.split("\n")]
        rules = {"I": "IFR", "V": "VFR", "Y": "IFR/VFR", "Z": "VFR/IFR"}
        rule = rules.get(self.get("atc/flight_rules"), self.get("api_params/flightrules", "IFR").upper())
        pax = self.ctx.get("customer_load")
        if pax in (None, "", "--"):
            pax = self.get("general/passengers", self.get("weights/pax_count"))
        stamp = clock(self.get("params/time_generated"), "%d%H%M")
        load = "/".join((self.mass("weights/payload").zfill(5), str(pax).zfill(3),
                         self.mass("weights/bag_count").zfill(3)))
        lines = ["@QU INTXSAA", f".DAY75AA {stamp}", "FFL",
                 f"{self.flight}/{clock(self.local_out, '%d')}/{self.ship}/{clock(self.local_out)}",
                 "--",
                 f"-{self.origin} {self.destination} {self.alt}".rstrip(),
                 f"RELEASE FLIGHT {rule} {self.date}",
                 "TAIL TYP  FLT  ORG DST TOA AL1 AL2 PAYLD/PAX/BAG T/OFUEL RAMP",
                 f"{self.ship:<5}{self.aircraft:<5}{self.flight:<5}{self.origin:<4}{self.destination:<4}{self.to_alt:<4}{self.alt:<4}{self.alt2:<4}"
                 f"{load:<14}{self.mass('fuel/plan_takeoff'):>7} {self.mass('fuel/plan_ramp'):>5}",
                 "AC REG", self.reg, "",
                 f"DISPATCH RELEASE {self.get('params/request_id', self.revision)} GENERATED AT {clock(self.get('params/time_generated'))} "
                 f"{clock(self.get('params/time_generated'), '%d%b%y')} UTC",
                 "", "SUBJECT TO THE FOLLOWING CONDITIONS"]
        for phase, station in (("takeoff", self.origin), ("landing", self.destination)):
            lines.append(f"{phase.upper()} ANALYSIS REMARKS - FLIGHT {self.flight} {station}")
            cond = self.root.find(f"tlr/{phase}/conditions")
            condition = field(cond, "surface_condition") if cond is not None else ""
            if condition:
                lines.extend(wrap(condition.upper() + " RUNWAY"))
            remarks = self.get(f"tlr/{phase}/remarks")
            if remarks:
                lines.extend(wrap(remarks.upper(), TEXT_WIDTH))
        for path in ("general/dx_rmk", "general/remarks", "general/dispatcher_remarks", "crew/remarks"):
            if self.get(path) and self.get(path).upper() != "NONE":
                lines.extend(wrap(self.get(path).upper(), indent="  "))
        etd = clock(self.get('times/est_out', self.get('times/sched_out'))) or '----'
        eta = clock(self.get('times/est_in', self.get('times/sched_in'))) or '----'
        lines.extend([RULE,
                      "BY SIGNING THIS DISPATCH RELEASE I ACKNOWLEDGE THAT THIS",
                      "FLIGHT CAN BE CONDUCTED SAFELY AND IN ACCORDANCE WITH ALL",
                      "APPLICABLE FARS.",
                      f"ETD-{etd}Z ETA-{eta}Z",
                      *wrap("SIGNED BY DISPATCHER " + self.get("crew/dx").upper(), TEXT_WIDTH),
                      RULE, *crew, RULE,
                      "DISPATCH RELEASE ACCEPTANCE",
                      "I ACKNOWLEDGE RECEIPT OF THIS RELEASE AND CERTIFY THIS",
                      "FLIGHT CAN BE CONDUCTED SAFELY AND THAT I MEET THE",
                      "REQUIREMENTS OF 14CFR PARTS 121.439 THRU 445 AND 117.5D.",
                      "I HAVE REVIEWED AND ENSURED COMPLIANCE WITH THE EFB STAR.",
                      "",
                      "CAPTAINS SIGNATURE " + "." * 43,
                      "I AM IN COMPLIANCE WITH 117.5D. I HAVE REVIEWED AND ENSURED",
                      "COMPLIANCE WITH THE EFB STAR.",
                      "",
                      "FIRST OFFICER SIGNATURE " + "." * 38,
                      f"PAX BOOKED {pax}"])
        return lines

    def plan_page(self):
        f = self.get
        actual = recorded_actual_times()
        times = {
            "OUT": clock(str(self.timing["out"])) if self.timing["source"] != "SimBrief" else clock(f("times/sched_out")),
            "OFF": clock(f("times/sched_off")),
            "ON": clock(f("times/sched_on")),
            "IN": clock(str(self.timing["into"])) if self.timing["source"] != "SimBrief" else clock(f("times/sched_in")),
        }
        act = {key: actual[key.lower()].strftime("%H%M") if key.lower() in actual else "...." for key in times}
        engines = f("aircraft/engines")
        kind = f("aircraft/name", self.aircraft)
        lines = [f"FLIGHT DATE    ORG DEST ALT1 ALT2  {'A/C  TYPE':<11}{'ENGINES':<10}TAIL",
                 f"{self.flight:<7}{self.date:<8}{self.origin:<4}{self.destination:<5}{self.alt:<5}{self.alt2:<6}{kind:<11}{engines:<10}{self.reg}",
                 "",
                 *wrap("SPEED SCHEDULES CLIMB " + speed_schedule(f("general/climb_profile")) +
                       " CRUISE CI" + f("general/costindex").zfill(3) +
                       " DESCENT " + speed_schedule(f("general/descent_profile")), TEXT_WIDTH),
                 "          FUEL TIME      PLAN      ACT STRUC SKED /ACT",
                 ]

        def event(key, sked=True):
            return f"{key:<4}{times[key] if sked else '. . .'}" + (f"/{act[key]}" if act[key] != "...." else ". . ." if sked else "/. . .")

        fuel_rows = [
            ("BURN", "enroute_burn", "times/est_time_enroute", "BOW", "weights/oew", None, ""),
            ("RESERVE", "reserve", "times/reserve_time", "PYLD", "weights/payload", "", event("OUT")),
            ("ALT", "alternate_burn", "alternate/ete", "ZFW", "weights/est_zfw", "weights/max_zfw", ""),
            ("CONTINGY", "contingency", "times/contfuel_time", "FOB", "fuel/plan_takeoff", "fuel/max_tanks", event("OFF", False)),
            ("T/OFUEL", "plan_takeoff", "times/endurance", "TOW", "weights/est_tow", "weights/max_tow_struct", ""),
            ("TANKER", "tanker", "", "BURN", "fuel/enroute_burn", "", event("ON", False)),
            ("TAXI", "taxi", "times/taxi_out", "LGW", "weights/est_ldw", "weights/max_ldw", ""),
            ("RAMP", "plan_ramp", "", "FOD", "fuel/plan_landing", "", event("IN")),
        ]
        for label, fuelpath, timepath, wlabel, planpath, limitpath, sked in fuel_rows:
            if limitpath is None:
                limit = "LIMIT"
            else:
                limit = self.mass(limitpath) if limitpath else ""
                if limitpath == "weights/max_tow_struct" and not limit:
                    limit = self.mass("weights/max_tow")
                limit = f" {limit}"
            actual_cell = "" if wlabel in ("BURN", "FOD") else "......"
            lines.append(f"{label:<10}{self.mass('fuel/'+fuelpath, '0'):<5}{duration(f(timepath)):>5} {wlabel:<5}"
                         f"{self.mass(planpath):<5}{actual_cell:<6}{limit:<9}{sked}".rstrip())
        for label, path, timepath in (("ETOPS", "etops", "times/etopsfuel_time"), ("EXTRA", "extra", "times/extrafuel_time")):
            amount = number(f("fuel/" + path))
            if amount is not None and amount > 0:
                lines.append(f"{label:<10}{round(amount):<5}{duration(f(timepath)):>5}")
        component = number(f("general/avg_wind_comp")) or 0
        taxi_in = number(f("times/taxi_in"))
        lines.extend([f"COST INDEX {f('general/costindex')}", "",
                      f"ROUTE R00 {integer(f('general/route_distance')).zfill(4)}M WIND {'M' if component < 0 else 'P'}{abs(round(component)):03d} "
                      f"ETE {duration(f('times/est_time_enroute'))}" +
                      (f" TAXI IN {round(taxi_in / 60):04d}" if taxi_in is not None else ""), ""])
        fpl = f("atc/flightplan_text", f("atc/flightplan", f("atc/flight_plan")))
        if fpl:
            fpl = fpl.strip().removeprefix("(").removesuffix(")")
            for line in f".{fpl}.".splitlines():
                lines.extend(wrap(line, TEXT_WIDTH))
        else:
            route = f("atc/route", f("general/route"))
            lines.extend(wrap(" ".join(filter(None, [f("origin/icao_code"), route, f("destination/icao_code")])), TEXT_WIDTH))
        departure = number(f("times/est_out", f("times/sched_out")))
        if departure is not None:
            lines.append(f"FLIGHT PLAN VALID FOR DEPARTURE UNTIL {clock(departure + 7200)} {clock(departure + 7200, '%d%b%y')}")
        maintenance = f("maintenance/discrepancies")
        lines.extend(["... A/C INFO ...", "PLACARD........DESCRIPTION" + "." * 35,
                      *wrap(maintenance or "NONE", TEXT_WIDTH)])
        return lines

    def navigation_groups(self):
        def onboard_fuel(raw):
            return integer(raw).zfill(5) if number(raw) is not None else ""

        rows = [[f"{self.get('origin/icao_code'):<53}{onboard_fuel(self.get('fuel/plan_takeoff'))}"]]
        for index, fix in enumerate(self.fixes):
            ident = flightkeys._fky_ident(fix) or field(fix, "ident")
            # Preserve long names on their own continuation lines.
            labels = wrap(ident, 6)
            position = f"{labels[0]:<7}{coordinate(field(fix, 'pos_lat'), True):<9}{coordinate(field(fix, 'pos_long'), False):<11}"
            onboard = onboard_fuel(field(fix, "fuel_plan_onboard"))
            legs = f"{duration(field(fix, 'time_leg')):>5} {duration(field(fix, 'time_total')):>5}"
            if index == len(self.fixes) - 1 and field(fix, "ident") == self.get("destination/icao_code"):
                rows.append([f"{position:<40}{legs}".ljust(53) + onboard, *labels[1:]])
                continue
            stage = field(fix, "stage")
            alt = number(field(fix, "altitude_feet"))
            level = {"CLB": "CL", "DSC": "DC"}.get(stage)
            fl = level or (flight_level(alt) if alt is not None else "")
            temp = number(field(fix, "oat"))
            tmp = ("M" if temp < 0 else "P") + f"{abs(round(temp)):02d}" if temp is not None else ""
            three = lambda path: integer(field(fix, path)).zfill(3) if number(field(fix, path)) is not None else ""
            speed = level or integer(field(fix, "groundspeed"))
            row = (f"{field(fix,'frequency')[:6]:<7}{fl:<3}{'' if level else wind(fix):<7}{tmp:<4}{three('heading_mag'):<6}"
                   f"{three('track_mag'):<4}{three('distance'):<4}{speed:<5}")
            rows.append([f"{position:<34}{'...':<19}{onboard}",
                         f"{row:<40}{legs}".ljust(53) + onboard_fuel(field(fix, "fuel_leg")), *labels[1:]])
        if not self.fixes:
            rows.append(["NAVLOG NOT AVAILABLE"])
        return rows

    def spot_winds(self):
        planned = number(self.get("general/initial_altitude"))
        if planned is None:
            planned = next((number(field(f, "altitude_feet")) for f in self.fixes
                            if field(f, "stage") == "CRZ" and number(field(f,"altitude_feet"))), None)
        lines = ["          ENROUTE SPOT WIND SUMMARY",
                 "      HIGHER    PLANNED   LOWER LEVELS        FL100",
                 "TO    FL WIND   FL WIND   FL WIND   FL WIND   WIND"]
        for fix in self.fixes:
            levels = {int(n): point for point in fix.findall("wind_data/level")
                      if (n := number(field(point, "altitude"))) is not None}
            target = planned or number(field(fix, "altitude_feet"))
            if not levels or target is None:
                continue
            target = int(target)
            higher = min((a for a in levels if a > target), default=None)
            lower = sorted((a for a in levels if 10000 < a < target), reverse=True)[:2]
            cells = [f"{flight_level(a)} {level_wind(levels, a)}" if a is not None else "-- ------"
                     for a in (higher, target, *(lower + [None, None])[:2])]
            name_lines = wrap(flightkeys._fky_ident(fix) or field(fix, "ident"), 5)
            lines.append(f"{name_lines[0]:<6}" + " ".join(cells) + " " + (wind(levels[10000]) if 10000 in levels else "------"))
            lines.extend(name_lines[1:])
        if len(lines) == 3:
            lines.append("SPOT WINDS NOT PROVIDED")
        return lines

    def stations(self):
        for section in ("origin", "destination", "alternate", "alternate2", "takeoff_alternate", "takeoff_altn"):
            node = self.root.find(section)
            if node is not None and field(node, "icao_code"):
                yield section, node, field(node, "icao_code"), self.airport(section)

    def weather_lines(self):
        """Observations, SIGMETs, then forecasts, from the OFP's own station weather."""
        prefixes = {"origin": "orig", "destination": "dest", "alternate": "altn",
                    "alternate2": "altn2", "takeoff_alternate": "toaltn", "takeoff_altn": "toaltn"}
        metars, tafs = [], []
        for section, node, icao, iata in self.stations():
            metar = " ".join((field(node, "metar") or self.get(f"weather/{prefixes[section]}_metar")).split())
            taf = (field(node, "taf") or self.get(f"weather/{prefixes[section]}_taf")).strip()
            metars.extend([iata, *wrap(metar.removeprefix("METAR ").removeprefix(icao + " ") or "NOT AVAILABLE", TEXT_WIDTH, "    ")])
            rows = taf.splitlines() or [f"{icao} NOT AVAILABLE"]
            rows[0] = f"TAF {iata} " + rows[0].strip().removeprefix("TAF ").removeprefix(icao + " ")
            for index, row in enumerate(rows):
                pad = "     " if index else ""
                tafs.extend(pad + part for part in wrap(row, TEXT_WIDTH - 5, "" if index else "     "))
        sigmets = []
        for node in self.root.findall("sigmets/*"):
            text = field(node, "text", field(node, "raw", (node.text or "").strip()))
            if text:
                sigmets.extend([".", *wrap(text, TEXT_WIDTH)] if sigmets else wrap(text, TEXT_WIDTH))
        lines = [*metars, "SIGMEC", *(sigmets or ["NONE PROVIDED"]), "", *tafs]
        reports = [field(node, "text", (node.text or "").strip()) for node in self.root.findall("weather/pireps/pirep")]
        reports = [report for report in reports if report]
        if reports:
            lines.extend(["", "PILOT REPORTS", *(row for report in reports for row in wrap(report, TEXT_WIDTH))])
        return lines

    def notam_lines(self):
        """Station NOTAMs by category; each keeps its validity and number on one line."""
        lines = []
        for _section, node, icao, iata in self.stations():
            groups = {}
            for notam in node.findall("notam"):
                text = field(notam, "notam_text")
                if not text:
                    continue
                start = notam_time(field(notam, "date_effective"))
                end = notam_time(field(notam, "date_expire")) or "UFN"
                if field(notam, "date_expire_is_estimated") in ("1", "true", "True"):
                    end += "EST"
                body = notam_text("-" + text)
                groups.setdefault(notam_category(field(notam, "notam_qcode_category"), text, iata), []).append(
                    [*body, f"{start} {end:<27}{icao} {field(notam, 'notam_id')}", ""])
            if not groups:
                continue
            lines.extend([f"{iata} NO/", "-" * 54, f"- {icao}/{iata} - {field(node, 'name').upper()}", "-" * 53 + "/"])
            for category in NOTAM_ORDER:
                if category in groups:
                    lines.append(f"--------- {category} ---------")
                    lines.extend(row for item in groups[category] for row in item)
        return lines

    def sections(self, shared):
        yield "Dispatch release", [self.release_page()]
        nav = self.plan_page()
        pages = [nav]
        if len(nav) + len(NAV_HEADER) + 3 > PAGE_LINES:
            pages.append([])
        pages[-1].extend(["", *NAV_HEADER])
        for group in self.navigation_groups():
            if len(pages[-1]) + len(group) > PAGE_LINES:
                pages.append(list(NAV_HEADER))
            pages[-1].extend(group)
        # The wind summary and performance run on from the navlog.
        yield "Flight plan", pages
        yield "Spot winds", [CONTINUE, ["", "", *self.spot_winds()]]
        tlr = marked(shared, "[TLR_START]")
        codes = {icao: iata for _s, _n, icao, iata in self.stations()}
        if tlr.strip():
            yield "Takeoff and landing report", [CONTINUE, ["", "", *tlr_rows(tlr.strip("\n"), self.ship, codes)]]
        elif get_report_type() == "TLR":
            yield "Takeoff and landing report", [CONTINUE, ["", "", "TAKEOFF AND LANDING REPORT NOT AVAILABLE"]]
        if get_report_type() == "TPS" or current_override():
            tps = marked(shared, "[TPS_START]", "[TLR_START]")
            if tps.strip():
                yield "Takeoff performance", [printable(tps)]
        out, into = (clock(self.get("times/" + key)) for key in ("sched_out", "sched_in"))
        wx_head = [f"WXM-FLT {self.flight}/{clock(self.local_out, '%d')} {self.origin} {self.destination} RTE ALT {self.alt} TOA {self.to_alt}".rstrip() +
                   " " + clock(self.get("params/time_generated"), "%d%H%M"),
                   f"SKD {out}/{into}Z", ""]
        yield "Weather briefing", [wx_head + self.weather_lines()]
        yield "NOTAMs", [["NOTAMS"] + (self.notam_lines() or ["NOTAM DATA NOT PROVIDED"])]
        # The last PAGEBREAK before the first FIELD REPORT begins the shared
        # station packet; the next NOTAM or TPS marker terminates it.
        match = re.search(r"^\* .* FIELD REPORT \*", shared, re.M)
        if match:
            begin = shared.rfind("[PAGEBREAK]", 0, match.start())
            begin = max(begin, 0)
            end = re.search(r"\[(?:NOTAM_START|TPS_START|TLR_START)\]", shared[match.end():])
            finish = match.end() + end.start() if end else len(shared)
            rows = printable(shared[begin:finish])
            while rows and not rows[0].strip():
                rows.pop(0)
            yield "Field reports", [["FIELD CONDITIONS", *rows]]


CONTINUE = object()  # First block of a section that starts on the current page.


def paginate(sections):
    """[(rows, [section titles starting on the page])], keeping short tables whole."""
    pages = []
    for title, blocks in sections:
        fresh = blocks[0] is not CONTINUE
        blocks = blocks if fresh else blocks[1:]
        fixed = title in FIXED_SECTIONS
        first = True
        for block in blocks:
            rows = [str(row).rstrip().expandtabs() for row in block]
            if not fixed:
                rows = [part for row in rows for part in (wrap(row) if len(row) > WIDTH else [row])]
            if fresh or not pages:
                pages.append(([], []))
            fresh = True
            # Blank-line groups move whole to the next page when they would split.
            groups, group = [], []
            for row in rows:
                if not row.strip() and group and group[-1].strip():
                    groups.append(group)
                    group = []
                group.append(row)
            groups.append(group)
            for group in groups:
                space = PAGE_LINES - len(pages[-1][0])
                if len(group) > space and (len(group) <= KEEP_LINES or space < 6) and pages[-1][0]:
                    pages.append(([], []))
                for row in group:
                    if len(pages[-1][0]) >= PAGE_LINES:
                        pages.append(([], []))
                    if not pages[-1][0] and not row.strip() and len(pages) > 1:
                        continue
                    if first and row.strip():
                        pages[-1][1].append(title)
                        first = False
                    pages[-1][0].append(row)
    return pages


FIXED_SECTIONS = {"Takeoff and landing report", "Takeoff performance", "Flight plan", "Spot winds"}


def write_pdf(path, release, sections):
    """12-point Courier New on 13.56-point lines, as on the reference, with section bookmarks."""
    font = pioneer._fos_courier_new()
    pdf = canvas.Canvas(str(path), pagesize=letter, invariant=True)
    pdf.setTitle("Pilgrim Dispatch Release")
    pdf.setAuthor("MobileCCI")
    pdf.setSubject("CCI Pilgrim release")
    for page, (rows, titles) in enumerate(paginate(sections), 1):
        for title in titles:
            pdf.bookmarkPage(title)
            pdf.addOutlineEntry(title, title)
        size = min(12, 468 / (max(map(len, rows), default=1) * .6))
        body = pdf.beginText(72, 726)
        body.setFont(font, size)
        body.setLeading(13.56)
        for row in rows:
            body.textLine(row.encode("cp1252", errors="replace").decode("cp1252"))
        pdf.drawText(body)
        pdf.setFont(font, 9)
        pdf.drawString(72, 40, f"PGM {release.flight}/{release.date}")
        pdf.drawRightString(540, 40, str(page))
        pdf.showPage()
    pdf.save()


def generate_enhanced_howgozit(user_id, output_path=None, generation=None, gate="", arr_gate=""):
    """Use Pioneer's unmodified OFP pipeline and companion PDFs."""
    xml = fetch_simbrief_data(user_id)
    root = ET.fromstring(xml) if isinstance(xml, (str, bytes)) else xml
    if root is None or root.tag != "OFP":
        raise ValueError("Expected OFP XML for the Pilgrim release")
    previous = pioneer.fetch_simbrief_data, pioneer.get_report_type, pioneer._cached_font_choice, pioneer._cached_report_type
    pioneer.fetch_simbrief_data = lambda *args, **kwargs: xml
    pioneer.get_report_type = get_report_type
    pioneer._cached_font_choice = "1"
    pioneer._cached_report_type = get_report_type()
    try:
        result = pioneer.generate_enhanced_howgozit(user_id, output_path=output_path)
    finally:
        pioneer.fetch_simbrief_data, pioneer.get_report_type, pioneer._cached_font_choice, pioneer._cached_report_type = previous
    if result is None or not result[1]:
        raise RuntimeError("Shared Pioneer release generation failed")
    folder = Path(output_path).parent if output_path else Path(pioneer.get_last_output_folder())
    path = max(folder.glob("*-RLS.pdf"), key=lambda p: p.stat().st_mtime)
    release = PilgrimRelease(root, generation, gate, arr_gate)
    write_pdf(path, release, release.sections(result[0]))
    return result
