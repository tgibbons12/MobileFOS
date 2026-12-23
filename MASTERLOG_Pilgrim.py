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
RULE = "." * 63
NAV_HEADER = (
    "CKPT         LAT       LONG       SEG                 ADBO",
    "FREQ   FL WIND   TMP MH  MC DIST  GS SEGTM TTLTM    FRMG",
)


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
                crew.extend(wrap(f"{person['seat']:>4} {person['name'].upper()} {person.get('emp','')}".rstrip(), indent="     "))
        else:
            for role, label in (("cpt", "CAPT"), ("fo", "F/O"), ("pu", "FA"), ("fa", "FA")):
                for node in self.root.findall("crew/" + role):
                    if node.text and node.text.strip():
                        crew.extend(wrap(f"{label:>4} {node.text.strip().upper()}", indent="     "))
        rules = {"I": "IFR", "V": "VFR", "Y": "IFR/VFR", "Z": "VFR/IFR"}
        rule = rules.get(self.get("atc/flight_rules"), self.get("api_params/flightrules", "IFR").upper())
        pax = self.ctx.get("customer_load")
        if pax in (None, "", "--"):
            pax = self.get("general/passengers", self.get("weights/pax_count"))
        lines = ["PILGRIM AIRWAYS - FLIGHT DISPATCH RELEASE",
                 f"FFL {self.flight}/{self.date[:2]}/{self.ship}",
                 f"-{self.origin} {self.destination} {self.alt}".rstrip(),
                 f"RELEASE FLIGHT {rule} {self.date}",
                 "",
                 f"{'TAIL':<8}{'TYP':<6}{'FLT':<9}{'ORG':<5}{'DST':<5}{'TOA':<5}{'AL1':<5}AL2",
                 f"{self.ship:<8}{self.aircraft:<6}{self.flight:<9}{self.origin:<5}{self.destination:<5}{self.to_alt:<5}{self.alt:<5}{self.alt2}",
                 f"AC REG {self.reg}                    WEIGHTS {self.units}",
                 f"{'PAYLOAD':>7} {'PAX':>6} {'BAGS':>10} {'T/O FUEL':>14} {'RAMP':>10}",
                 f"{self.mass('weights/payload'):>7} {str(pax):>6} {self.mass('weights/bag_count'):>10} {self.mass('fuel/plan_takeoff'):>14} {self.mass('fuel/plan_ramp'):>10}",
                 "", f"DISPATCH RELEASE {self.revision}  GENERATED {self.issue}",
                 "", "SUBJECT TO THE FOLLOWING CONDITIONS"]
        for phase, station in (("takeoff", self.origin), ("landing", self.destination)):
            lines.append(f"{phase.upper()} ANALYSIS REMARKS - FLIGHT {self.flight} {station}")
            cond = self.root.find(f"tlr/{phase}/conditions")
            condition = field(cond, "surface_condition") if cond is not None else ""
            if condition:
                lines.extend(wrap(condition.upper() + " RUNWAY"))
            remarks = self.get(f"tlr/{phase}/remarks")
            if remarks:
                lines.extend(wrap(remarks.upper(), indent="  "))
        for path in ("general/remarks", "general/dispatcher_remarks", "crew/remarks"):
            if self.get(path):
                lines.extend(wrap(self.get(path).upper(), indent="  "))
        lines.extend([RULE, f"ETD-{clock(self.get('times/est_out', self.get('times/sched_out'))) or '----'}Z ETA-{clock(self.get('times/est_in', self.get('times/sched_in'))) or '----'}Z",
                      *wrap("DISPATCHER " + (self.get("crew/dx") or "NOT PROVIDED").upper()),
                      "DISPATCH SIGNATURE ............................................",
                      RULE, *crew, RULE,
                      "DISPATCH RELEASE ACCEPTANCE",
                      "REVIEW RELEASE, WEATHER, PERFORMANCE AND CREW REQUIREMENTS.",
                      "CAPTAIN SIGNATURE .............................................",
                      "FIRST OFFICER SIGNATURE .......................................",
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
        lines = ["FLIGHT   DATE    ORG  DST  AL1  AL2    A/C TYPE      TAIL",
                 f"{self.flight:<9}{self.date:<8}{self.origin:<5}{self.destination:<5}{self.alt:<5}{self.alt2:<7}{self.aircraft:<14}{self.reg}",
                 *wrap("ENGINES " + f("aircraft/engines")),
                 *wrap("SPEED SCHEDULES CLIMB " + f("general/climb_profile") +
                       " CRUISE " + f("general/cruise_profile") +
                       " DESCENT " + f("general/descent_profile")),
                 "", "             FUEL  TIME      PLAN     ACT   LIMIT    SKED/ACT",
                 ]
        fuel_rows = [
            ("BURN", "enroute_burn", "times/est_time_enroute", "BOW", "oew", "", ""),
            ("RESERVE", "reserve", "times/reserve_time", "PYLD", "payload", "", "OUT"),
            ("ALT", "alternate_burn", "alternate/ete", "ZFW", "est_zfw", "max_zfw", ""),
            ("CONTINGY", "contingency", "times/contfuel_time", "FOB", "", "", "OFF"),
            ("T/O FUEL", "plan_takeoff", "times/endurance", "TOW", "est_tow", "max_tow_struct", ""),
            ("EXTRA", "extra", "times/extrafuel_time", "BURN", "", "", "ON"),
            ("TAXI", "taxi", "times/taxi_out", "LGW", "est_ldw", "max_ldw", ""),
            ("RAMP", "plan_ramp", "", "FOD", "", "", "IN"),
        ]
        for label, fuelpath, timepath, wlabel, weightpath, limitpath, event in fuel_rows:
            plan = self.mass("weights/" + weightpath) if weightpath else self.mass("fuel/" + {"FOB":"plan_takeoff", "BURN":"enroute_burn", "FOD":"plan_landing"}.get(wlabel, ""))
            limit = self.mass("weights/" + limitpath) if limitpath else ""
            if limitpath == "max_tow_struct" and not limit:
                limit = self.mass("weights/max_tow")
            event_cell = f"{event:<3} {times[event]:>4}/{act[event]}" if event else ""
            lines.append(f"{label:<10}{self.mass('fuel/'+fuelpath):>7} {duration(f(timepath)):>5} {wlabel:<5}{plan:>7} ......{limit:>7} {event_cell}")
        # Distinguish optional fuel buckets rather than silently dropping them.
        for label, path in (("ETOPS", "etops"), ("TANKER", "tanker"), ("MIN T/O", "min_takeoff")):
            amount = number(f("fuel/" + path))
            if amount is not None and amount > 0:
                lines.append(f"{label:<10}{round(amount):>7}")
        lines.extend(["", f"COST INDEX {f('general/costindex')}  WEIGHTS {self.units}",
                      f"ROUTE DIST {integer(f('general/route_distance'))}NM  WIND {f('general/avg_wind_comp')}  ETE {duration(f('times/est_time_enroute'))}",
                      "", "ICAO FLIGHT PLAN"])
        fpl = f("atc/flightplan_text", f("atc/flightplan", f("atc/flight_plan")))
        if fpl:
            for line in fpl.splitlines():
                lines.extend(wrap(line, indent=" "))
        else:
            route = f("atc/route", f("general/route"))
            lines.extend(wrap(" ".join(filter(None, [f("origin/icao_code"), route, f("destination/icao_code")])), indent=" "))
        lines.extend(["", "... A/C INFO ..."])
        maintenance = f("maintenance/discrepancies")
        lines.extend(wrap(maintenance or "NO PLACARD DATA PROVIDED"))
        return lines

    def navigation_groups(self):
        rows = []
        initial_fuel = self.mass("fuel/plan_takeoff")
        rows.append([f"{self.get('origin/icao_code'):<47}{initial_fuel:>12}"])
        for fix in self.fixes:
            ident = flightkeys._fky_ident(fix) or field(fix, "ident")
            # Preserve long names on their own continuation lines.
            labels = wrap(ident, 11)
            lat = coordinate(field(fix, "pos_lat"), True)
            lon = coordinate(field(fix, "pos_long"), False)
            onboard = integer(field(fix, "fuel_plan_onboard"))
            elapsed = duration(field(fix, "time_total"))
            stage = field(fix, "stage")
            alt = number(field(fix, "altitude_feet"))
            fl = {"CLB": "CL", "DSC": "DC"}.get(stage, f"{int(alt/100):03d}" if alt is not None else "")
            heading = integer(field(fix, "heading_mag"))
            track = integer(field(fix, "track_mag"))
            temp = number(field(fix, "oat"))
            tmp = ("M" if temp < 0 else "P") + f"{abs(round(temp)):02d}" if temp is not None else ""
            group = [f"{labels[0]:<12} {lat:<9} {lon:<10} {elapsed:>17} {onboard:>7}",
                     f"{field(fix,'frequency')[:6]:<6} {fl:>3} {wind(fix):>6} {tmp:>3} {heading:>3} {track:>3} {integer(field(fix,'distance')):>4} {integer(field(fix,'groundspeed')):>3} {duration(field(fix,'time_leg')):>5} {elapsed:>5} {integer(field(fix,'fuel_leg')):>8}", *labels[1:]]
            rows.append(group)
        if not self.fixes:
            rows.append(["NAVLOG NOT AVAILABLE"])
        return rows

    def spot_winds(self):
        planned = number(self.get("general/initial_altitude"))
        if planned is None:
            planned = next((number(field(f, "altitude_feet")) for f in self.fixes
                            if field(f, "stage") == "CRZ" and number(field(f,"altitude_feet"))), None)
        lines = ["           ENROUTE SPOT WIND SUMMARY",
                 "          HIGHER    PLANNED   LOWER LEVELS      FL100",
                 "TO         FL WIND   FL WIND   FL WIND   FL WIND WIND"]
        for fix in self.fixes:
            levels = {int(n): point for point in fix.findall("wind_data/level")
                      if (n := number(field(point, "altitude"))) is not None}
            target = planned or number(field(fix, "altitude_feet"))
            if not levels or target is None:
                continue
            # Use actual available levels; do not interpolate or invent wind.
            center = min((a for a in levels if a != 10000), key=lambda a: abs(a-target), default=None)
            if center is None:
                continue
            higher = min((a for a in levels if a>center), default=None)
            lower = sorted((a for a in levels if 10000<a<center), reverse=True)[:2]
            profile = [higher, center, *(lower+[None,None])[:2]]
            cells = [f"{a//100:03d} {wind(levels[a])}" if a in levels else "--- ------" for a in profile]
            name = flightkeys._fky_ident(fix) or field(fix, "ident")
            name_lines = wrap(name, 10)
            lines.append(f"{name_lines[0]:<10} " + " ".join(cells) + " " + (wind(levels[10000]) if 10000 in levels else "------"))
            lines.extend(name_lines[1:])
        if len(lines) == 3:
            lines.append("SPOT WINDS NOT PROVIDED")
        return lines

    def sections(self, shared):
        yield "Dispatch release", [self.release_page()]
        nav = self.plan_page()
        pages = [nav]
        if len(nav) + len(NAV_HEADER) + 3 > 57:
            pages.append([])
        pages[-1].extend(["", *NAV_HEADER])
        for group in self.navigation_groups():
            if len(pages[-1]) + len(group) > 57:
                pages.append(list(NAV_HEADER))
            pages[-1].extend(group)
        yield "Flight plan", pages
        yield "Spot winds", [self.spot_winds()]
        tlr = marked(shared, "[TLR_START]")
        if tlr.strip():
            yield "Takeoff and landing report", [printable(tlr)]
        elif get_report_type() == "TLR":
            yield "Takeoff and landing report", [["TAKEOFF AND LANDING REPORT NOT AVAILABLE"]]
        if get_report_type() == "TPS" or current_override():
            tps = marked(shared, "[TPS_START]", "[TLR_START]")
            if tps.strip():
                yield "Takeoff performance", [printable(tps)]
        # Pioneer already obtains categorized weather/NOTAM/field-report text
        # from the same XML and station settings. Preserve that data verbatim.
        wx_blocks, notam_blocks = [], []
        for block in re.findall(r"\[NOTAM_START\](.*?)\[NOTAM_END\]", shared, re.S):
            if re.search(r"^[═= -]+(?:METAR|TAF|SIGMET)[═= -]+$", block, re.M) or "[NIL_WX " in block:
                wx_blocks.extend(printable(block))
            else:
                notam_blocks.extend(printable(block))
        for pirep in self.root.findall("weather/pireps/pirep"):
            report = field(pirep, "text", (pirep.text or "").strip())
            if report:
                wx_blocks.extend(["PILOT REPORT", *wrap(report)])
        wx_head = [f"WXM-FLT {self.flight}/{self.date[:2]} {self.origin} {self.destination} ALTN {self.alt}", self.issue]
        yield "Weather briefing", [wx_head + (wx_blocks or ["WEATHER DATA NOT PROVIDED"])]
        yield "NOTAMs", [["NOTAMS"] + (notam_blocks or ["NOTAM DATA NOT PROVIDED"])]
        # The last PAGEBREAK before the first FIELD REPORT begins the shared
        # station packet; the next NOTAM or TPS marker terminates it.
        match = re.search(r"^\* .* FIELD REPORT \*", shared, re.M)
        if match:
            begin = shared.rfind("[PAGEBREAK]", 0, match.start())
            begin = max(begin, 0)
            end = re.search(r"\[(?:NOTAM_START|TPS_START|TLR_START)\]", shared[match.end():])
            finish = match.end() + end.start() if end else len(shared)
            yield "Field reports", [printable(shared[begin:finish])]


def write_pdf(path, release, sections):
    """Fixed-pitch US Letter, continuous folios and section bookmarks."""
    pdf = canvas.Canvas(str(path), pagesize=letter, invariant=True)
    pdf.setTitle("Pilgrim Dispatch Release")
    pdf.setAuthor("MobileCCI")
    pdf.setSubject("CCI Pilgrim release")
    page = 0
    for index, (title, blocks) in enumerate(sections):
        key = f"section-{index}"
        pdf.bookmarkPage(key)
        pdf.addOutlineEntry(title, key)
        for block in blocks:
            # Table rows remain on one physical line, even in the native TLR.
            rows = [str(row).rstrip().expandtabs() for row in block]
            longest = max(WIDTH, max(map(len, rows), default=0))
            fixed = title in {"Takeoff and landing report", "Takeoff performance", "Flight plan", "Spot winds"}
            if not fixed:
                rows = [part for row in rows for part in (wrap(row) if len(row)>WIDTH else [row])]
                longest = WIDTH
            size = min(10.8, 510 / (longest * .6))
            for start in range(0, len(rows) or 1, 57):
                page += 1
                body = pdf.beginText(51, 741)
                body.setFont("Courier", size)
                body.setLeading(12)
                for row in rows[start:start+57]:
                    body.textLine(row.encode("cp1252", errors="replace").decode("cp1252"))
                pdf.drawText(body)
                pdf.setFont("Courier", 9)
                pdf.drawString(51, 34, f"PGM {release.flight}/{release.date}")
                pdf.drawRightString(561, 34, str(page))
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
