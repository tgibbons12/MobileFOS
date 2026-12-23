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
WIDTH = 61                 # body text; tables may run to the right margin
LINES = 47                 # 13.6 pt leading on US Letter, 1 in left margin
RULE = "." * 61
NAV_HEADER = (
    "CKPT  LAT      LONG      SEG         SEG  TTL     ADBO",
    "FREQ  FL WIND TEMP MH    MC  DIST GS TIME TIME    FRMG",
)
SPOT_HEADER = (
    "          ENROUTE SPOT WIND SUMMARY",
    "      HIGHER    PLANNED   LOWER LEVELS        FL100",
    "TO    FL WIND   FL WIND   FL WIND   FL WIND   WIND",
)
NOTAM_ORDER = ("AIRPORT", "RUNWAY", "APPROACH AND LANDING", "DEPARTURE PROCEDURES",
               "NAVIGATION", "TAXIWAY", "COMMUNICATION", "GENERAL", "OBSTACLE")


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


def signed(raw):
    n = number(raw)
    return "" if n is None else f"{'M' if n < 0 else 'P'}{abs(round(n)):03d}"


def winds_at(node, altitude):
    """dddsss at a level, interpolated by vector between SimBrief's levels."""
    levels = {}
    for level in node.findall("wind_data/level"):
        values = [number(field(level, key)) for key in ("altitude", "wind_dir", "wind_spd")]
        if None not in values:
            levels[values[0]] = values[1:]
    below = max((a for a in levels if a <= altitude), default=None)
    above = min((a for a in levels if a >= altitude), default=None)
    if below is None or above is None:
        return "------"
    share = 0 if above == below else (altitude - below) / (above - below)
    u = v = 0
    for level, weight in ((below, 1 - share), (above, share)):
        direction, speed = levels[level]
        u += weight * speed * math.sin(math.radians(direction))
        v += weight * speed * math.cos(math.radians(direction))
    direction = round(math.degrees(math.atan2(u, v))) % 360 or 360
    return f"{direction:03d}{round(math.hypot(u, v)):03d}"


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


def initial_name(name):
    """C KIDDER from CHRIS KIDDER."""
    parts = str(name).upper().split()
    return " ".join([parts[0][0], *parts[1:]]) if len(parts) > 1 else "".join(parts)


def blocks(lines):
    """Blank-line separated groups, so a table is not split across pages."""
    group = []
    for line in lines:
        if line.strip():
            group.append(line)
        elif group:
            yield group + [""]
            group = []
    if group:
        yield group


def fit_table(rows):
    """Tighten a header and its data rows to single-space columns."""
    cells = [row.split() for row in rows]
    if len({len(row) for row in cells}) != 1:
        return rows
    widths = [max(map(len, column)) for column in zip(*cells)]
    return [" ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip() for row in cells]


class PilgrimRelease:
    def __init__(self, root, generation=None, gate="", arr_gate=""):
        self.root = root
        self.ctx = flightkeys_context(root)
        self.gate, self.arr_gate = gate, arr_gate
        self.flight = self.get("general/flight_number", "----")
        self.out = number(self.get("times/sched_out"))
        self.date = clock(self.out, "%d%b%y")
        self.issued = self.get("params/time_generated")
        self.revision = str(generation) if generation is not None else self.get("general/release", "1")
        self.origin = self.airport("origin")
        self.destination = self.airport("destination")
        self.alt = self.airport("alternate")
        self.alt2 = self.airport("alternate2")
        self.to_alt = self.airport("takeoff_alternate") or self.airport("takeoff_altn")
        self.reg = self.get("aircraft/reg", self.get("general/reg"))
        self.ship = self.get("aircraft/fin", self.reg[-3:])
        self.aircraft = self.get("aircraft/name", self.get("aircraft/icaocode"))
        self.fixes = root.findall("navlog/fix")
        self.timing = published_timing(root)

    def get(self, path, default=""):
        return field(self.root, path, default)

    def airport(self, section):
        return self.get(section + "/iata_code", self.get(section + "/icao_code"))

    def mass(self, path, default=""):
        return integer(self.get(path), default)

    def local(self, fmt):
        """Scheduled departure in origin local time."""
        offset = number(self.get("times/orig_timezone", self.get("origin/timezone"))) or 0
        return clock(self.out + offset * 3600, fmt) if self.out is not None else ""

    def extra_fuel(self):
        """Fuel above the required takeoff fuel (tankering, holding, captain extra)."""
        return number(self.get("fuel/extra")) or 0

    def takeoff_fuel(self):
        total = number(self.get("fuel/plan_takeoff"))
        return "" if total is None else str(round(total - self.extra_fuel()))

    def crew_rows(self):
        roster = self.ctx.get("roster") or []
        if roster:
            seats = {"CA": "CAPT", "FO": "F/O"}
            crew = [(seats.get(m["seat"], "F/A"), m["name"], m.get("emp", "")) for m in roster]
        else:
            crew = [(label, node.text, "") for role, label in
                    (("cpt", "CAPT"), ("fo", "F/O"), ("pu", "F/A"), ("fa", "F/A"))
                    for node in self.root.findall("crew/" + role) if (node.text or "").strip()]
        cells = [f"{seat:<4} {initial_name(name):<14} {emp}".rstrip() if i % 2 == 0
                 else f"{seat} {initial_name(name)} {emp}".rstrip()
                 for i, (seat, name, emp) in enumerate(crew)]
        return [f"{left:<30}{right}".rstrip() for left, right in zip(cells[::2], cells[1::2] + [""])]

    def passengers(self):
        pax = self.ctx.get("customer_load")
        if pax in (None, "", "--"):
            pax = self.get("general/passengers", self.get("weights/pax_count"))
        return str(pax)

    def release_page(self):
        rules = {"I": "IFR", "V": "VFR", "Y": "IFR/VFR", "Z": "VFR/IFR"}
        rule = rules.get(self.get("atc/flight_rules"), "IFR")
        pax = self.passengers()
        load = "/".join((self.mass("weights/payload"), pax.zfill(3), self.mass("weights/bag_count", "0").zfill(3)))
        kind = self.get("aircraft/iatacode", self.get("aircraft/icaocode"))
        lines = ["@QU INTXSPG",
                 f".{self.origin}75PG {clock(self.issued, '%d%H%M')}",
                 "FFL",
                 f"{self.flight}/{self.local('%d')}/{self.ship}/{self.local('%H%M')}",
                 "--",
                 "-" + " ".join(filter(None, (self.origin, self.destination, self.alt, self.alt2))),
                 f"RELEASE FLIGHT {rule} {self.date}",
                 "TAIL TYP FLT  ORG DST TOA AL1 AL2 PAYLD/PAX/BAG T/OFUEL RAMP",
                 f"{self.ship:<4} {kind:<3} {self.flight:<4} {self.origin:<3} {self.destination:<3} "
                 f"{self.to_alt:<3} {self.alt:<3} {self.alt2:<3} {load:<13} {self.takeoff_fuel():>6} {self.mass('fuel/plan_ramp'):>5}",
                 "AC REG", self.reg, "",
                 f"DISPATCH RELEASE {self.revision} GENERATED AT {clock(self.issued)} {clock(self.issued, '%d%b%y')} UTC",
                 "", "SUBJECT TO THE FOLLOWING CONDITIONS"]
        for phase, station in (("takeoff", self.origin), ("landing", self.destination)):
            lines.append(f"{phase.upper()} ANALYSIS REMARKS - FLIGHT {self.flight} {station}")
            condition = self.get(f"tlr/{phase}/conditions/surface_condition")
            if condition:
                lines.extend(wrap(condition.upper() + " RUNWAY"))
            if phase == "takeoff":
                for path in ("general/dx_rmk", "general/sys_rmk"):
                    for node in self.root.findall(path):
                        if (node.text or "").strip().upper() not in ("", "NONE"):
                            lines.extend(wrap(node.text.upper()))
        lines.extend([RULE,
                      "BY SIGNING THIS DISPATCH RELEASE I ACKNOWLEDGE THAT THIS",
                      "FLIGHT CAN BE CONDUCTED SAFELY AND IN ACCORDANCE WITH ALL",
                      "APPLICABLE FARS.",
                      f"ETD-{clock(self.get('times/est_out', self.get('times/sched_out')))}Z "
                      f"ETA-{clock(self.get('times/est_in', self.get('times/sched_in')))}Z",
                      *wrap("SIGNED BY DISPATCHER " + self.get("crew/dx").upper()),
                      RULE, *self.crew_rows(), RULE,
                      "DISPATCH RELEASE ACCEPTANCE",
                      "I ACKNOWLEDGE RECEIPT OF THIS RELEASE AND CERTIFY THIS",
                      "FLIGHT CAN BE CONDUCTED SAFELY AND THAT I MEET THE",
                      "REQUIREMENTS OF 14CFR PARTS 121.439 THRU 445 AND 117.5D.",
                      "I HAVE REVIEWED AND ENSURED COMPLIANCE WITH THE EFB STAR.",
                      "", "CAPTAINS SIGNATURE ...........................................",
                      "I AM IN COMPLIANCE WITH 117.5D. I HAVE REVIEWED AND ENSURED",
                      "COMPLIANCE WITH THE EFB STAR.",
                      "", "FIRST OFFICER SIGNATURE ......................................",
                      f"PAX BOOKED {pax}"])
        return lines

    def fuel_table(self):
        f = self.get
        actual = recorded_actual_times()
        simbrief = self.timing["source"] == "SimBrief"
        sched = {"OUT": clock(f("times/sched_out") if simbrief else self.timing["out"]),
                 "IN": clock(f("times/sched_in") if simbrief else self.timing["into"])}

        def event(name):
            seen = actual[name.lower()].strftime("%H%M") if name.lower() in actual else ""
            if name in sched:
                return f"{name} {sched[name]}" + (f"/{seen}" if seen else ". . .")
            return f"{name}. . ./{seen or '. . .'}" if name == "OFF" else f"{name} . . ./{seen or '. . .'}"

        def row(label, fuel, seconds, weight, plan, limit="", when="", dots="......"):
            left = f"{label:<9} {fuel:<4} {duration(seconds):<5} {weight:<4} {plan + dots:<11}"
            return f"{left}{limit:>6}".ljust(45) + when if when else (left + f"{limit:>6}").rstrip()

        weight = lambda key: self.mass("weights/" + key)
        fuel = lambda key: self.mass("fuel/" + key)
        extra = self.extra_fuel()
        reserve_time, alt_time, endurance, extra_time = (
            number(f(path)) or 0 for path in
            ("times/reserve_time", "alternate/ete", "times/endurance", "times/extrafuel_time"))
        rows = ["          FUEL TIME      PLAN      ACT STRUC SKED /ACT",
                row("BURN", fuel("enroute_burn"), f("times/est_time_enroute"), "BOW", weight("oew"), " LIMIT"),
                row("RESERVE", fuel("reserve"), reserve_time, "PYLD", weight("payload"), when=event("OUT")),
                row("ALT", fuel("alternate_burn"), alt_time, "ZFW", weight("est_zfw"), weight("max_zfw")),
                row("CONTINGY", fuel("contingency"), f("times/contfuel_time"), "FOB", fuel("plan_takeoff"),
                    fuel("max_tanks"), event("OFF"))]
        etops = number(f("fuel/etops")) or 0
        if etops:
            rows.append(f"{'ETOPS':<9} {round(etops):<4} {duration(f('times/etopsfuel_time'))}")
        rows.extend([
            row("T/OFUEL", self.takeoff_fuel(), endurance - extra_time, "TOW", weight("est_tow"),
                weight("max_tow_struct") or weight("max_tow")),
            row("TANKER" if self.tankering() or not extra else "EXTRA", str(round(extra)), extra_time, "BURN",
                fuel("enroute_burn"), when=event("ON"), dots=""),
            row("TAXI", fuel("taxi"), f("times/taxi_out"), "LGW", weight("est_ldw"), weight("max_ldw")),
            f"{'RAMP':<9} {fuel('plan_ramp'):<4}       FOD  {fuel('plan_landing')} {event('IN')}",
            f"COST INDEX {f('general/costindex')}"])
        return rows

    def tankering(self):
        return any("TANK" in field(bucket, "label").upper() and (number(field(bucket, "fuel")) or 0) > 0
                   for bucket in self.root.findall("fuel_extra/bucket"))

    def plan_page(self):
        f = self.get
        engine = f("aircraft/engines")
        if len(engine) > 7:
            engine = engine.rsplit("-", 1)[0]
        wind = signed(f("general/avg_wind_comp"))
        lines = ["FLIGHT DATE    ORG DEST ALT1 ALT2  A/C  TYPE  ENGINES TAIL",
                 f"{self.flight:<6} {self.date:<7} {self.origin:<3} {self.destination:<4} {self.alt:<4} {self.alt2:<4}  "
                 f"{self.aircraft[:10]:<10} {engine[:7]:<7} {self.reg}",
                 "",
                 *wrap(f"SPEED SCHEDULES CLIMB {f('general/climb_profile')} CRUISE {f('general/cruise_profile')}"
                       f" DESCENT {f('general/descent_profile')}", 65),
                 *self.fuel_table(), "",
                 f"ROUTE {self.mass('general/route_distance').zfill(4)}M WIND {wind} "
                 f"ETE {duration(f('times/est_time_enroute'))} TAXI IN {round((number(f('times/taxi_in')) or 0) / 60):04d}",
                 ""]
        fpl = f("atc/flightplan_text", f("atc/flightplan", f("atc/flight_plan")))
        if fpl:
            text = fpl.strip().removeprefix("(").removesuffix(")")
            for i, line in enumerate(text.splitlines()):
                lines.extend(wrap(("." if i == 0 else "") + line))
            lines[-1] += "."
        else:
            route = f("atc/route", f("general/route"))
            lines.extend(wrap(" ".join(filter(None, [f("origin/icao_code"), route, f("destination/icao_code")]))))
        if self.out is not None:
            until = self.out + 7200
            lines.append(f"FLIGHT PLAN VALID FOR DEPARTURE UNTIL {clock(until)} {clock(until, '%d%b%y')}")
        lines.extend(["... A/C INFO ...",
                      "PLACARD........DESCRIPTION.....................................",
                      *wrap(f("maintenance/discrepancies", "NONE")), ""])
        return lines

    def navigation_groups(self):
        rows = [[f"{self.get('origin/icao_code'):<50}{self.mass('fuel/plan_takeoff').zfill(5)}"]]
        for index, fix in enumerate(self.fixes):
            ident = flightkeys._fky_ident(fix) or field(fix, "ident")
            names = wrap(ident, 5) if len(ident) > 5 else [ident]
            position = f"{coordinate(field(fix, 'pos_lat'), True)} {coordinate(field(fix, 'pos_long'), False)}"
            onboard = integer(field(fix, "fuel_plan_onboard")).zfill(5)
            leg, total = duration(field(fix, "time_leg")), duration(field(fix, "time_total"))
            if index == len(self.fixes) - 1:
                rows.append([f"{names[0]:<5} {position:<30} {leg:<5} {total:<5}  {onboard}", *names[1:]])
                continue
            altitude = number(field(fix, "altitude_feet"))
            level = {"CLB": "CL", "DSC": "DC"}.get(field(fix, "stage"))
            if level:
                winds, speed = "", level
            else:
                direction, knots = number(field(fix, "wind_dir")), number(field(fix, "wind_spd"))
                winds = "" if None in (direction, knots) else f"{int(direction % 360 / 10):02d}{round(knots):03d}"
                level = f"{altitude / 1000:02.0f}" if altitude is not None else ""
                speed = integer(field(fix, "groundspeed"))
            oat = number(field(fix, "oat"))
            temp = "" if oat is None else f"{'M' if oat < 0 else 'P'}{abs(round(oat)):02d}"
            three = lambda key: integer(field(fix, key)).zfill(3)
            burn = integer(field(fix, "fuel_leg")).zfill(5)
            # A two-decimal frequency takes the gap ahead of the level.
            frequency = field(fix, "frequency")[:6]
            frequency = frequency[:-1] if len(frequency) == 6 and frequency.endswith("0") else frequency
            cruise = f"{frequency:<6}{level:<2} {winds:<5} " if len(frequency) < 6 else f"{frequency} {level:<2} {winds:<5}"
            rows.append([
                f"{names[0]:<5} {position:<26} ...              {onboard}",
                f"{cruise}{temp:<3} {three('heading_mag')}   "
                f"{three('track_mag')} {three('distance')} {speed:<3} {leg:<5} {total:<5}  {burn}",
                *names[1:]])
        if not self.fixes:
            rows.append(["NAVLOG NOT AVAILABLE"])
        return rows

    def spot_winds(self):
        planned = number(self.get("general/initial_altitude"))
        lines = list(SPOT_HEADER)
        for fix in self.fixes[:-1]:
            target = number(field(fix, "altitude_feet")) if field(fix, "stage") == "CRZ" else planned
            if target is None or field(fix, "ident") in ("TOC", "TOD") or fix.find("wind_data/level") is None:
                continue
            cells = [f"{level / 1000:02.0f} {winds_at(fix, level)}"
                     for level in (target + 2000, target, target - 2000, target - 4000)]
            name = flightkeys._fky_ident(fix) or field(fix, "ident")
            lines.append(f"{name[:5]:<5} " + " ".join(cells) + " " + winds_at(fix, 10000))
        if len(lines) == len(SPOT_HEADER):
            lines.append("SPOT WINDS NOT PROVIDED")
        return lines

    def performance(self, text):
        """The shared TLR, headed and spaced as Pilgrim prints it."""
        for section, iata in (("origin", self.origin), ("destination", self.destination)):
            icao = self.get(section + "/icao_code")
            if icao and iata:
                text = re.sub(rf"\b{re.escape(icao)}\b", iata, text)
        rows = printable(text)
        while rows and not rows[0].strip():
            rows.pop(0)
        out, i = [], 0
        while i < len(rows):
            row = rows[i]
            if row.startswith("A/C " + self.reg):
                row = re.sub(r"\s+BEW/CG.*", "", row).replace(self.reg, self.ship, 1)
            following = rows[i + 1:i + 2]
            if re.match(r"(APT\s+PRWY|-{3,}\s+-{2,}\s+-)", row) and following and following[0].strip():
                out.extend(fit_table([row, following[0]]))
                i += 2
                continue
            title = re.fullmatch(r"(-{3,}) (.+?) (-{3,})", row)
            if title:
                row = f" {title[2]} ".center(WIDTH, "-")
            if re.fullmatch(r"RWY\s+ACARS\s+LENGTH\s+EFP\s+NOTES", row):
                # The shared landing table prints the weight without a heading.
                row = "RWY     ACARS  LENGTH  PMRLW  EFP        NOTES"
            if len(row) > WIDTH + 5:
                while i + 1 < len(rows) and rows[i + 1].startswith("    ") and rows[i + 1].strip():
                    i += 1
                    row += " " + rows[i].strip()
                indent = " " * (re.match(r"\S+\s+", row) or re.match(r"\s*", row)).end()
                out.extend(textwrap.wrap(row, WIDTH + 2, subsequent_indent=indent[:12], break_on_hyphens=False))
            elif row.strip() or (out and out[-1].strip()):
                out.append(row)
            i += 1
        return out

    def stations(self):
        for section in ("origin", "destination", "alternate", "alternate2", "takeoff_altn", "takeoff_alternate"):
            for node in self.root.findall(section):
                if field(node, "icao_code"):
                    yield field(node, "iata_code") or field(node, "icao_code"), node

    def weather(self):
        f, toa = self.get, self.issued
        lines = [f"WXM-FLT {self.flight}/{self.local('%d')} {self.origin} {self.destination} RTE ALT "
                 + " ".join(filter(None, (self.alt, self.alt2))) + f" TOA {clock(toa, '%d%H%M')}",
                 f"SKD {clock(f('times/sched_out'))}/{clock(f('times/sched_in'))}Z", ""]
        stations = list(self.stations())
        for iata, node in stations:
            report = re.sub(rf"^(METAR |SPECI )?{field(node, 'icao_code')} ", "", field(node, "metar"))
            lines.extend([iata, *wrap(report or "NOT AVAILABLE", indent="    ")])
        lines.extend(["", "SIGMETS"])
        sigmets = [" ".join(node.itertext()) for node in self.root.find("sigmets") or []]
        for text in sigmets or ["NONE PROVIDED"]:
            lines.extend(wrap(text))
        lines.append("")
        for iata, node in stations:
            report = " ".join(field(node, "taf").split())
            report = re.sub(rf"^(TAF )?(AMD |COR )?{field(node, 'icao_code')} ", r"\2", report)
            groups = re.split(r" (?=FM\d{6}|TEMPO |BECMG |PROB\d\d )", report or "NOT AVAILABLE")
            lines.extend(wrap(f"TAF {iata} {groups[0]}", indent="     "))
            for group in groups[1:]:
                lines.extend(textwrap.wrap(group, WIDTH, initial_indent="     ", subsequent_indent="     "))
        pireps = [field(node, "text", (node.text or "").strip()) for node in self.root.findall("weather/pireps/pirep")]
        if any(pireps):
            lines.extend(["", "PILOT REPORTS"])
            for report in filter(None, pireps):
                lines.extend(wrap(report))
        return lines

    @staticmethod
    def notam_category(node, text):
        kind = field(node, "notam_qcode_category")
        text = re.sub(r"^(DLY|SR|SS|MON|TUE|WED|THU|FRI|SAT|SUN)\b.*?(?=\b(TWY|RWY|APRON|AIRSPACE|OBST|NAV|AD)\b)", "", text)
        if text.startswith("OBST"):
            return "OBSTACLE"
        if kind in ("SID", "STAR") or re.search(r"\b(ODP|SID)\b", text[:12]):
            return "DEPARTURE PROCEDURES"
        if kind == "Approach Procedures" or re.search(r"\bIAP\b", text[:12]):
            return "APPROACH AND LANDING"
        for pattern, category in ((r"(\w{3} )?NAV\b", "NAVIGATION"), (r"(\w{3} )?COM\b", "COMMUNICATION"),
                                  (r"TWY\b", "TAXIWAY"), (r"RWY\b", "RUNWAY"),
                                  (r"(AD|APRONT?|SVC)\b", "AIRPORT")):
            if re.match(pattern, text):
                return category
        return "GENERAL"

    def notam_groups(self):
        """Departure, destination and alternate stations, grouped by subject."""
        def stamp(raw):
            try:
                return datetime.fromisoformat(raw.replace("Z", "+00:00")).strftime("%d%b%y/%H%M").upper()
            except ValueError:
                return "UFN"

        yield ["NOTAMS"]
        for iata, node in self.stations():
            icao = field(node, "icao_code")
            head = [f"{iata} NO/", "-" * 54, f"- {icao}/{iata} - {field(node, 'name').upper()}", "-" * 53 + "/"]
            grouped = {}
            for notam in node.findall("notam"):
                text = " ".join(field(notam, "notam_text").upper().split())
                if text:
                    grouped.setdefault(self.notam_category(notam, text), []).append((notam, text))
            if not grouped:
                yield head + ["NONE"]
            for category in NOTAM_ORDER:
                for index, (notam, text) in enumerate(grouped.get(category, [])):
                    body = []
                    for part in re.split(r"(?<=\.\.\.) ", "-" + text):
                        body.extend(wrap(part))
                    until = stamp(field(notam, "date_expire"))
                    if until != "UFN" and field(notam, "date_expire_is_estimated") == "1":
                        until += "EST"
                    body.append(f"{stamp(field(notam, 'date_effective'))} {until:<20} {icao} {field(notam, 'notam_id')}")
                    lead = [f"--------- {category} ---------"] if index == 0 else []
                    yield head + lead + body + [""]
                    head = []

    def field_reports(self, shared):
        match = re.search(r"^\* .* FIELD REPORT \*", shared, re.M)
        if not match:
            return []
        begin = max(shared.rfind("[PAGEBREAK]", 0, match.start()), 0)
        end = re.search(r"\[(?:NOTAM_START|TPS_START|TLR_START)\]", shared[match.end():])
        finish = match.end() + end.start() if end else len(shared)
        reports = [["FIELD CONDITIONS"]]
        for row in printable(shared[begin:finish]):
            station = re.fullmatch(rf"(\w{{3,4}}) \w*{re.escape(self.flight)}", row.strip())
            if station:
                if len(reports[-1]) > 1:
                    reports.append([])
                row = f"{station[1]} {clock(self.issued, '%d%H%M')}"
            elif "FIELD REPORT *" in row:
                reports[-1].append("")
                row = " " * 15 + row.strip()
            if row.strip():
                reports[-1].extend(wrap(row) if len(row) > WIDTH + 5 else [row])
        return reports

    def sections(self, shared):
        """(title, starts a page, lines kept together, continuation heading)."""
        yield "Dispatch release", True, [self.release_page()], ()
        nav = self.navigation_groups()
        yield "Flight plan", True, [self.plan_page(), [*NAV_HEADER, *nav[0]], *nav[1:]], NAV_HEADER
        yield "Spot winds", False, [["", "", *self.spot_winds(), "", ""]], ()
        tlr = marked(shared, "[TLR_START]")
        yield ("Takeoff and landing report", False,
               list(blocks(self.performance(tlr))) if tlr.strip() else [["TAKEOFF AND LANDING REPORT NOT AVAILABLE"]], ())
        if current_override():
            tps = marked(shared, "[TPS_START]", "[TLR_START]")
            if tps.strip():
                yield "Takeoff performance", True, list(blocks(printable(tps))), ()
        yield "Weather briefing", False, [[""], *blocks(self.weather())], ()
        notams = list(self.notam_groups())
        if len(notams) > 1 and any(node.find("notam") is not None for _, node in self.stations()):
            yield "NOTAMs", False, notams, ()
        else:
            # Plans without per-airport records keep the shared NOTAM text.
            rows = [part for block in re.findall(r"\[NOTAM_START\](.*?)\[NOTAM_END\]", shared, re.S)
                    if not re.search(r"^[═= -]+(?:METAR|TAF|SIGMET)[═= -]+$", block, re.M) and "[NIL_WX " not in block
                    for row in printable(block) for part in (wrap(row) if len(row) > WIDTH else [row])]
            yield "NOTAMs", False, [["NOTAMS"], *blocks(rows or ["NOTAM DATA NOT PROVIDED"])], ()
        reports = self.field_reports(shared)
        if reports:
            yield "Field reports", False, reports, ()


def write_pdf(path, sections):
    """Courier New 12 on US Letter; sections run on unless they start a page."""
    pdf = canvas.Canvas(str(path), pagesize=letter, invariant=True)
    pdf.setTitle("Pilgrim Dispatch Release")
    pdf.setAuthor("MobileCCI")
    pdf.setSubject("CCI Pilgrim release")
    font = pioneer._fos_courier_new()
    line = 0

    def turn():
        nonlocal line
        pdf.showPage()
        line = 0

    for index, (title, new_page, groups, heading) in enumerate(sections):
        if new_page and line:
            turn()
        for position, group in enumerate(groups):
            rows = [str(row).rstrip().expandtabs() for row in group]
            # The trailing blank may fall off the page; the text may not split.
            solid = len(rows) - (not rows[-1])
            if line and line + solid > LINES and solid + len(heading) <= LINES:
                turn()
                for row in heading:
                    pdf.setFont(font, 12)
                    pdf.drawString(72, 710 - 13.6 * line, row)
                    line += 1
            if position == 0:
                key = f"section-{index}"
                pdf.bookmarkPage(key, fit="XYZ", left=0, top=722 - 13.6 * line)
                pdf.addOutlineEntry(title, key)
            for row in rows:
                if line >= LINES:
                    if not row:
                        continue
                    turn()
                text = row.encode("cp1252", errors="replace").decode("cp1252")
                pdf.setFont(font, min(12, 500 / (len(text) * .6)) if text else 12)
                pdf.drawString(72, 710 - 13.6 * line, text)
                line += 1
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
    write_pdf(path, release.sections(result[0]))
    return result
