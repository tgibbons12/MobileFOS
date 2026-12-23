"""Station field and deicing reports shared by every release format.

Observed facts come from the SimBrief plan (runway condition codes, closures,
outages, ATIS), the published timetable (station hours) and OurAirports (ATC
frequencies). Company frequencies, telephones, equipment and the agent are
fictional and generated from the station code, so they stay the same from one
release to the next. config.json station_ops[icao] overrides any of them.

Callers add their own message header; this module returns the lines below it.
"""
import csv
import logging
import random
import re
import textwrap
from datetime import datetime, timedelta, timezone
from pathlib import Path

import deicing

LOG = logging.getLogger(__name__)
SEP = "-" * 62
WIDTH = 62
_AGENTS = ("J MORALES", "T BECKETT", "R OKAFOR", "S LINDQVIST", "D PRUITT", "K NAKAMURA",
           "M DELACROIX", "A WHITFIELD", "P SANTORO", "L HARGROVE", "C VENKAT", "B ROURKE",
           "N ABERNATHY", "E CASTELLANO", "G THORNBURY", "W ISAKSEN")
_EQUIPMENT = (("GPU", "gpu"), ("AIRSTART", "airstart"), ("BELT LOADER", "belt_loader"),
              ("JETBRIDGE", "jetbridge"), ("LAV CART", "lav_cart"), ("PCA CART", "gnd_air"),
              ("DEICE TRUCK", "deice_truck"))
_WX_GROUP = re.compile(r"(?:^|\s)([+-]?(?:VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)?"
                       r"(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP){1,3})(?=\s|$)")
_APPROACH = {"IC", "ID", "IG", "II", "IL", "IM", "IN", "IO", "IS", "IT", "IU", "IW", "IX", "IY",
             "LC", "LE", "LF", "LG", "LP", "LR", "LS"}
# What a dispatcher passes on from an ATIS; weather and readback items are not.
_ATIS_KEEP = re.compile(r"\b(ARVG|DPTG|DEPG|ARRIVALS?|DEPARTURES?|APCHS? IN USE|SIMUL|LAHSO|DRONE|LASER|BIRDS?|"
                        r"WILDLIFE|ACTIVITY|CONSTRUCTION|WIP|TOWER FREQ|NOISE ABATEMENT|CAUTION|HAZ\w*)\b")
_ATIS_DROP = re.compile(r"\b(RWYCC|INFO|RDBK|ADVS|DENSITY ALT)\b")


# -- small readers ----------------------------------------------------------

def _text(node, path):
    return ((node.findtext(path) if node is not None else "") or "").strip()


def _flat(raw):
    return " ".join((raw or "").upper().split())


def _moment(raw):
    try:
        when = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _epoch(root, path):
    try:
        return datetime.fromtimestamp(int(float(_text(root, path))), timezone.utc)
    except (ValueError, OverflowError, OSError):
        return None


def _offset(root, *paths):
    for path in paths:
        try:
            return timedelta(hours=float(_text(root, path)))
        except ValueError:
            continue
    return timedelta(0)


def _stamp(when, fmt="%d%b%y"):
    return when.strftime(fmt).upper() if when else ""


def _wrap(text, indent="  "):
    return textwrap.wrap(text, WIDTH, subsequent_indent=indent, break_long_words=False,
                         break_on_hyphens=False)


def runway_pair(name):
    """09L/27R for either end; the text itself when it is not a runway."""
    match = re.fullmatch(r"0?(\d{1,2})([LRC]?)", name.strip().upper())
    if not match or not 1 <= int(match[1]) <= 36:
        return name.strip().upper()
    number, side = int(match[1]), match[2]
    other = f"{(number + 17) % 36 + 1:02d}" + {"L": "R", "R": "L"}.get(side, side)
    ends = sorted((f"{number:02d}{side}", other), key=lambda end: int(end[:2]))
    return "/".join(ends)


def _qcode(notam):
    raw = _text(notam, "notam_qcode").upper()
    if raw:
        return raw[1:3] if raw.startswith("Q") else raw[:2]
    subject = _text(notam, "notam_qcode_subject").upper()
    return next((code for word, code in (("RUNWAY", "MR"), ("TAXIWAY", "MX"), ("APRON", "MA"))
                 if word in subject), "")


# -- generated company details ----------------------------------------------

def company_frequencies(icao):
    """Company frequencies in the 128.825-132.000 band, fixed per station."""
    seed = sum(ord(ch) * (i + 3) for i, ch in enumerate((icao or "XXXX").upper()))
    band = [128.825 + 0.025 * n for n in range(128)]
    picks = random.Random(seed).sample(band, 4)
    return dict(zip(("ops_freq", "maint_freq", "patch_freq", "deice_freq"), (f"{p:.2f}" for p in picks)))


def company_details(icao, config):
    """Frequencies, telephones and ground equipment, with config on top."""
    rng = random.Random(f"{icao}-station")
    # 555-0100 to 555-0199 is reserved for fiction.
    phones = [f"555-{n:04d}" for n in rng.sample(range(100, 200), 4)]
    details = company_frequencies(icao)
    details.update(zip(("ops_phone", "maint_phone", "patch_phone", "atis_phone"), phones))
    details["acars_freq"] = "131.55" if icao[:1] in ("K", "C", "P") else "131.725"
    details.update({key: rng.random() < odds for key, odds in
                    (("gpu", 1), ("airstart", .9), ("belt_loader", 1), ("jetbridge", .9),
                     ("lav_cart", 1), ("gnd_air", .9), ("deice_truck", 1))})
    details.update({key: value for key, value in (config.get("comms") or {}).items() if value not in (None, "")})
    return details


def _timetable():
    """(origin, destination, departure, arrival) local clocks from the published timetable."""
    try:
        from network_search import network_rows
        return [(r["origin"], r["destination"], r["departure"], r["arrival"]) for r in network_rows()]
    except Exception as error:
        LOG.debug("field report: master timetable unavailable: %s", error)
    try:
        path = Path(__file__).with_name("data") / "route_network.csv"
        with path.open(newline="", encoding="utf-8-sig") as handle:
            rows = list(csv.reader(handle))[1:]
        return [leg for r in rows if len(r) > 13
                for leg in ((r[5], r[6], r[9], r[10]), (r[7], r[8], r[12], r[13]))]
    except (OSError, ValueError) as error:
        LOG.debug("field report: route network unavailable: %s", error)
        return []


def station_hours(iata, timetable):
    """Open an hour before the first departure, close after the last arrival."""
    def minutes(clock):
        digits = str(clock).replace(":", "").strip()
        return int(digits[:2]) * 60 + int(digits[2:]) if re.fullmatch(r"\d{4}", digits) else None

    events = set()
    for origin, destination, departure, arrival in timetable:
        for station, clock, before, after in ((origin, departure, 60, 15), (destination, arrival, 30, 45)):
            at = minutes(clock) if str(station).strip().upper() == iata else None
            if at is not None:
                events.add(((at - before) % 1440, (at + after) % 1440))
    if not events:
        return ""
    # The longest quiet stretch starting overnight is when the station closes.
    busy = [False] * 1440
    for start, end in events:
        for minute in range((end - start) % 1440):
            busy[(start + minute) % 1440] = True
    length = closes = 0
    for start in range(1440):
        if busy[start] or not busy[start - 1] or 5 * 60 <= start < 20 * 60:
            continue
        gap = next((n for n in range(1, 1440) if busy[(start + n) % 1440]), 1440)
        if gap > length:
            length, closes = gap, start
    if length < 120:
        return "STATION OPEN 24 HOURS"
    opens = (closes + length) // 15 * 15 % 1440
    closes = -(-closes // 15) * 15 % 1440
    return f"STATION OPENS {opens // 60:02d}{opens % 60:02d} CLOSES {closes // 60:02d}{closes % 60:02d}"


# -- one station ------------------------------------------------------------

class Station:
    """Everything the reports print for one airport."""

    def __init__(self, root, node, role, config, freqs, timetable, runways=()):
        self.role = role
        self.icao = _text(node, "icao_code").upper()
        self.iata = _text(node, "iata_code").upper() or self.icao
        self.config = config
        self.freqs = freqs
        self.planned = _text(node, "plan_rwy").upper() if role != "ALT" else ""
        self.metar = _text(node, "metar").upper()
        self.taf = _text(node, "taf").upper()
        self.notams = node.findall(".//notam")
        self.tlr = root.find({"DEP": "tlr/takeoff", "ARR": "tlr/landing"}.get(role, "none"))
        zone = {"DEP": "times/orig_timezone", "ARR": "times/dest_timezone"}.get(role)
        offset = _offset(root, zone) if zone else _offset(node, "timezone")
        event = _epoch(root, "times/sched_out" if role == "DEP" else "times/sched_in")
        issued = _epoch(root, "params/time_generated") or event
        self.when = event + offset if event else None
        self.issued = issued + offset if issued else None
        self.offset = offset
        # A plan can be issued after its schedule; use the later as "now".
        self.active = max(filter(None, (event, issued)), default=None)
        self.details = company_details(self.icao, config)
        self.hours = config.get("hours") or station_hours(self.iata, timetable)
        self.known_runways = runways
        self.atis = self._pick_atis(node)
        self.weather = self._weather()
        self.conditions = self._conditions()
        self.closures = self._closures()
        self.deicing = self._deicing()

    def _pick_atis(self, node):
        wanted = {"DEP": ("DEP", "DEP/ARR"), "ARR": ("ARR", "DEP/ARR")}.get(self.role, ("DEP/ARR", "ARR"))
        reports = {_text(a, "type").upper(): a for a in reversed(node.findall("atis"))}
        return next((reports[kind] for kind in wanted if kind in reports), None)

    def current(self, notam):
        start, end = (_moment(_text(notam, key)) for key in ("date_effective", "date_expire"))
        return self.active is None or not ((start and start > self.active) or (end and end < self.active))

    def _weather(self):
        cond = self.tlr.find("conditions") if self.tlr is not None else None
        wx = {}
        if _text(cond, "wind_direction") and _text(cond, "wind_speed"):
            wx["wind"] = f"{_text(cond, 'wind_direction').zfill(3)}/{round(float(_text(cond, 'wind_speed'))):02d}"
        if _text(cond, "altimeter"):
            wx["alt"] = _text(cond, "altimeter")
        if _text(cond, "temperature"):
            wx["oat"] = round(float(_text(cond, "temperature")))
        if wx:
            return wx
        wind = re.search(r"\b(\d{3}|VRB)(\d{2,3})(G\d{2,3})?KT\b", self.metar)
        if wind:
            wx["wind"] = f"{wind[1]}/{wind[2]}{wind[3] or ''}"
        alt = re.search(r"\bA(\d{2})(\d{2})\b", self.metar)
        if alt:
            wx["alt"] = f"{alt[1]}.{alt[2]}"
        oat = re.search(r"\b(M?\d{2})/(?:M?\d{2})?(?=\s|$)", self.metar)
        if oat:
            wx["oat"] = int(oat[1].replace("M", "-"))
        return wx

    def _surface(self):
        """Field surface when no condition report covers it."""
        if self.tlr is not None:
            return (_text(self.tlr, "conditions/surface_condition") or "DRY").upper()
        groups = " ".join(_WX_GROUP.findall(self.metar))
        if re.search(r"SN|SG|PL", groups):
            return "SNOW"
        return "WET" if re.search(r"RA|DZ", groups) and "VC" not in groups else "DRY"

    def _conditions(self):
        """{pair: (runway end, codes, contaminant, observed)} from FICON NOTAMs."""
        found = {}
        for notam in self.notams:
            text = _flat(_text(notam, "notam_text"))
            match = re.search(r"\bRWY (\d{1,2}[LRC]?)\b(?:/\d{1,2}[LRC]?)? (?:FICON )?(\d/\d/\d)\b (.*)", text)
            if not match or not self.current(notam):
                continue
            detail, _, observed = match[3].partition(" OBS AT ")
            detail = detail.rstrip(". ")
            pair = runway_pair(match[1])
            # Each end can be reported; the planned end decides, else the first.
            if pair not in found or match[1] == self.planned:
                stamp = re.match(r"\d{6}(\d{4})", observed)
                found[pair] = (match[1], match[2], detail, stamp[1] if stamp else "")
        return found

    @staticmethod
    def _word(detail):
        """One word for the CONDITIONS column, the worst contaminant first."""
        for pattern, word in ((r"\bICE\b", "ICE"), (r"\bSLUSH\b", "SLUSH"), (r"\b(SN|SNOW)\b", "SNOW"),
                              (r"\bFROST\b", "FROST"), (r"\b(WET|WATER)\b", "WET")):
            if re.search(pattern, detail):
                return word
        return "DRY"

    def _closures(self):
        closed = {}
        for notam in self.notams:
            text = _flat(_text(notam, "notam_text"))
            match = re.search(r"\bRWY (\d{1,2}[LRC]?)(?:/(\d{1,2}[LRC]?))? CLSD\b", text)
            if match and _qcode(notam) in ("MR", "") and self.current(notam):
                until = _moment(_text(notam, "date_expire"))
                closed[runway_pair(match[1])] = f"CLSD TILL {_stamp(until, '%d%b%y/%H%M')}" if until else "CLSD UFN"
        return closed

    def runway_rows(self):
        names = [_text(r, "identifier") for r in (self.tlr.findall("runway") if self.tlr is not None else [])]
        pairs = {runway_pair(name) for name in (*names, *self.known_runways) if name}
        pairs |= set(self.conditions) | set(self.closures)
        if not pairs:
            # No runway list at all: the approach and runway NOTAMs name them.
            for notam in self.notams:
                if _qcode(notam) in _APPROACH | {"MR"}:
                    pairs |= {runway_pair(m) for m in re.findall(r"\bRWY (\d{1,2}[LRC]?)\b", _flat(_text(notam, "notam_text")))}
        surface = self._surface()
        rows = [f"{'RWY':<14} {'STATUS':<11} {'CONDITIONS':<11} REMARKS"]
        for pair in sorted(pairs, key=lambda p: (p[:2], p)):
            _, codes, detail, _ = self.conditions.get(pair, ("", "", "", ""))
            condition = self._word(detail) if codes else surface
            if pair in self.closures:
                remark = self.closures[pair]
            else:
                use = ""
                if self.planned and runway_pair(self.planned) == pair:
                    use = f"-{'TAKEOFF' if self.role == 'DEP' else 'LANDING'} RWY {self.planned}-"
                remark = " ".join(filter(None, (codes, use)))
            status = "CLOSED" if pair in self.closures else "OPEN"
            rows.append(f"{pair:<14} {status:<11} {condition:<11} {remark}".rstrip())
        rows.append(f"{'RAMP/TXWY':<14} {'SURFACE':<11} {surface}")
        return rows

    def _notices(self, wanted):
        """Current NOTAMs as wrapped text with the number, without repeats."""
        lines, seen = [], set()
        for notam in self.notams:
            text = _flat(_text(notam, "notam_text"))
            if not text or not self.current(notam) or not wanted(notam, text):
                continue
            text = re.sub(rf"^{re.escape(self.iata)} ", "", text)
            text = re.sub(r"^NAV ", "", text).rstrip(".")
            if text in seen:
                continue
            seen.add(text)
            lines.extend(_wrap(f"{textwrap.shorten(text, 150, placeholder=' ...')}  {_text(notam, 'notam_id')}".rstrip()))
        return lines

    def taxiways(self):
        return self._notices(lambda n, text: _qcode(n) in ("MX", "MY") and re.search(r"\bCLSD\b", text))

    def approaches(self):
        # Every outage on the field, but only the planned runway's when known.
        heads = {self.planned[:2].lstrip("0")} if self.planned else set()
        heads |= {str((int(h) + 17) % 36 + 1) for h in heads if h.isdigit()}

        def wanted(notam, text):
            runways = {m.lstrip("0") for m in re.findall(r"\bRWY (\d{1,2})", text)}
            return _qcode(notam) in _APPROACH and (not heads or not runways or runways & heads)
        return self._notices(wanted)

    def ramps(self):
        return self._notices(lambda n, text: re.match(r"(AD AP )?(APRONT?|RAMP|HLDG PAD|DEICE)\b", text))

    def atis_lines(self):
        if self.atis is None:
            return []
        items = []
        for item in re.split(r"\.(?:\s|$)+|\.\.\.", _flat(_text(self.atis, "message"))):
            item = item.strip(" .")
            if item and _ATIS_KEEP.search(item) and not _ATIS_DROP.search(item) and item not in items:
                items.append(item)
        if not items:
            return []
        issued = _moment(_text(self.atis, "issued"))
        return [f"ATIS INFO {_text(self.atis, 'letter')} {_stamp(issued, '%H%MZ')}".rstrip(),
                *(line for item in items for line in _wrap(item))]

    def special(self):
        lines = [line for note in self.config.get("special_advisories", []) for line in _wrap(str(note))]
        for end, codes, detail, observed in self.conditions.values():
            lines.extend(_wrap(f"RWY {end} {codes} {detail}" + (f" AT {observed}Z" if observed else "")))
        if self.excluded and self._assess().status != deicing.NOT_REQUIRED:
            lines.append("DEICING NOT AVAILABLE AT THIS STATION")
        lines.extend(self.ramps())
        lines.extend(self.atis_lines())
        return lines or ["NONE"]

    def frequency(self, *kinds):
        return next((str(f["freq"]) for kind in kinds for f in self.freqs if f["type"] == kind), "")

    def _updated(self, kind):
        """When the station last updated its field ("FC") or deicing ("DI") report.

        A field report is never older than the ATIS and NOTAMs it quotes, nor a
        deicing report older than the weather it is based on.
        Otherwise it is a few hours old and written while the station is open.
        """
        rng = random.Random(f"{self.icao}-{_stamp(self.issued)}-{kind}")
        when = self.issued - timedelta(minutes=rng.randrange(20, 480))
        hours = re.search(r"OPENS (\d\d)(\d\d) CLOSES (\d\d)(\d\d)", self.hours)
        if hours:
            opens, closes = (int(hours[i]) * 60 + int(hours[i + 1]) for i in (1, 3))
            closed_for = (when.hour * 60 + when.minute - closes) % 1440
            if closed_for < (opens - closes) % 1440:
                when -= timedelta(minutes=closed_for + rng.randrange(5, 60))
        if kind == "FC":
            quoted = [_moment(_text(n, "date_effective")) for n in self.notams if self.current(n)]
            quoted.append(_moment(_text(self.atis, "issued")) if self.atis is not None else None)
        else:
            quoted = [deicing.report_time(report, self.active) for report in (self.metar, self.taf)]
        newest = max(filter(None, quoted), default=None)
        if newest and newest + self.offset > when:
            when = min(self.issued, newest + self.offset + timedelta(minutes=rng.randrange(3, 16)))
        return when, rng.choice(_AGENTS)

    def _header(self, kind):
        """The time the report was pulled, under a banner once it is hours old."""
        lines = [SEP, f"DATE {_stamp(self.issued)}  TIME {_stamp(self.issued, '%H%M')} LOCAL", SEP]
        if self.issued and not self._station_signature(kind):
            when, _ = self._updated(kind)
            if self.issued - when >= timedelta(hours=3):
                text = f"REPORT LAST UPDATED AT {_stamp(when, '%H%M')} LOCAL TIME"
                lines = ["*" * 55, f"*{text:^53}*", "*" * 55, *lines]
        return lines

    def _station_signature(self, kind):
        config = self.config if kind == "FC" else self.config.get("deice") or {}
        return f"{config.get('updated', '')} {config.get('initials', '')}".strip()

    def _signature(self, kind):
        signature = self._station_signature(kind)
        if not signature and self.issued:
            when, agent = self._updated(kind)
            signature = f"{_stamp(when, '%H%M/%d%b')} {agent}"
        return [f"UPDATED {signature}"] if signature else []

    def equipment(self):
        """Equipment on station, now and then with a unit down for the day."""
        rng = random.Random(f"{self.icao}-{_stamp(self.issued)}-equipment")
        status = {}
        for label, key in _EQUIPMENT:
            down = rng.random() < .04
            if key == "deice_truck" and self.deicing is None:
                continue
            fixed = key in (self.config.get("comms") or {})
            status[key] = (label, "INOP" if down and key != "deice_truck" and not fixed and self.details[key]
                           else "OK" if self.details[key] else "NOT AVBL")
        return status

    def field_lines(self):
        d = self.details
        equipment = self.equipment()
        lines = self._header("FC")
        wx = [f"WIND {self.weather['wind']}KT" if "wind" in self.weather else "",
              f"ALT {self.weather['alt']}" if "alt" in self.weather else "",
              f"OAT {self.weather['oat']}C" if "oat" in self.weather else ""]
        if any(wx):
            lines += ["  ".join(filter(None, wx)), SEP]
        lines += ["EXISTING TAA SEE NOTAMS", SEP, *self.runway_rows(), SEP]
        for title, rows in (("TAXIWAY ADVISORIES", self.taxiways()),
                            ("APPROACH/LIGHTING ADVISORIES", self.approaches()),
                            ("SPECIAL ADVISORIES", self.special())):
            if rows:
                lines += [title, *rows, SEP]

        def pair(label, freq, phone_label, phone):
            return f"{label:<16} {str(freq or 'N/A'):<12} {phone_label} {phone or 'N/A'}"

        yes = lambda key: "YES" if equipment[key][1] == "OK" else "NO"
        lines += [pair("OPS RADIO FREQ", d["ops_freq"], "OPS PHONE", d["ops_phone"]),
                  pair("ATIS FREQ", d.get("atis_freq") or self.frequency("ATIS", "ASOS", "AWOS"), "ATIS PHONE", d["atis_phone"]),
                  pair("MAINT FREQ", d["maint_freq"], "MAINT PHONE", d["maint_phone"]),
                  pair("PHONE PATCH FREQ", d["patch_freq"], "PATCH PHONE", d["patch_phone"]),
                  f"{'ACARS FREQ':<16} {d['acars_freq']:<12} GROUND PWR {yes('gpu')}  GROUND AIR {yes('gnd_air')}",
                  SEP, "REMARKS"]
        lines += [line for note in self.config.get("remarks", []) for line in _wrap(str(note))]
        if self.hours:
            lines.append(self.hours)
        elif not self.config.get("remarks"):
            lines.append("HANDLED BY CONTRACT AGENT - CTC OPS BEFORE ARRIVAL")
        atc = [(label, self.frequency(*kinds)) for label, kinds in
               (("TOWER", ("TWR",)), ("GROUND", ("GND", "GROUND")), ("CLEARANCE", ("CLD",)),
                ("APPROACH", ("APP", "A/D")), ("DEPARTURE", ("DEP", "A/D")), ("RAMP", ("RMP", "APRON")))]
        atc = [(f"{label} FREQ", freq) for label, freq in atc if freq]
        if not self.excluded:
            atc.append(("DEICE FREQ", d["deice_freq"]))
        lines += ["".join(f"{label:<16} {freq:<13}" for label, freq in atc[i:i + 2]).rstrip()
                  for i in range(0, len(atc), 2)]
        gear = [f"{label:<12} {state}" for label, state in equipment.values()]
        lines += ["".join(f"{cell:<30}" for cell in gear[i:i + 2]).rstrip() for i in range(0, len(gear), 2)]
        return lines + self._signature("FC")

    @property
    def excluded(self):
        """No deicing here; station_ops deice.excluded decides either way."""
        config = self.config.get("deice") or {}
        return bool(config.get("excluded", deicing.excluded(self.iata)))

    def _assess(self):
        words = [self._word(detail) for _, _, detail, _ in self.conditions.values()]
        contaminated = next((word for word in ("ICE", "SLUSH", "SNOW", "FROST") if word in words), "")
        return deicing.assess(self.metar, self.taf, self.active or datetime.now(timezone.utc), self.offset,
                              self.weather.get("oat"), contaminated)

    def _deicing(self):
        """The deicing need, or None where no report is due."""
        if self.excluded or self.active is None:
            return None
        result = self._assess()
        due = (result.status != deicing.NOT_REQUIRED and (self.metar or self.taf)
               or deicing.in_season(self.iata, self.active) or (self.config.get("deice") or {}).get("always"))
        return result if due else None

    def _deice_notices(self):
        return self._notices(lambda n, text: re.search(r"\bDE-?IC(E|ING)\b", text))

    def deice_lines(self):
        """Empty at stations that never deice, and in warm months without a need."""
        need = self.deicing
        if need is None:
            return []
        config = self.config.get("deice") or {}
        lines = self._header("DI")
        if config.get("lines"):
            lines += [line for note in config["lines"] for line in _wrap(str(note))] + [SEP]
            return lines + self._signature("DI")

        label, after = {"DEP": ("VALID FOR", ""), "ARR": ("NEXT DEPARTURE", "AFTER "),
                        "ALT": ("IF DIVERTED", "AFTER ")}[self.role]
        lines += [f"{'DEICING':<16} {need.status}", f"{label:<16} {after}{self.active:%H%MZ}"]
        for i, reason in enumerate(need.reasons):
            lines += [f"{'REASON' if not i else '':<16} {row}" for row in textwrap.wrap(reason, WIDTH - 17)]
        lines.append(f"{'OAT':<16} {deicing.temperature(need.oat):<12} DEW POINT  {deicing.temperature(need.dewpoint)}")
        fluids = [f"{name:<16} {use}" for name, use in need.fluids]
        if fluids:
            if config.get("blend"):
                fluids[0] = f"{'TYPE I':<16} DEICE      MIX {config['blend']}"
            lines += [SEP, "FLUIDS", *fluids]
        if self.role == "DEP":
            notices = self._deice_notices()
            closed = any(re.search(r"\bPAD\b.*\bCLSD\b", row)
                         for row in "\n".join(notices).replace("\n  ", " ").split("\n"))
            location = config.get("location") or random.Random(f"{self.icao}-deice").choice(
                ("AT GATE - COORDINATE WITH RAMP CONTROL", "DEICE PAD - CONTACT ICEMAN ON DEICE FREQ"))
            if closed and "PAD" in location:
                location = "PAD CLOSED - CONFIRM LOCATION WITH OPS"
            lines += [SEP, f"{'LOCATION':<16} {location}",
                      f"{'DEICE FREQ':<16} {config.get('freq') or self.details['deice_freq']}"]
            if notices:
                lines += [SEP, "DEICING ADVISORIES", *notices]
            if fluids:
                lines += [SEP, "REMARKS", "ANTI-ICE CODE REQUIRED PRIOR TO PUSHBACK"
                          if location.startswith("AT GATE") else "ANTI-ICE CODE REQUIRED PRIOR TO LEAVING PAD",
                          "HOLDOVER TIMES - REF FOM TABLES"]
        return lines + [SEP] + self._signature("DI")


def stations(root, config=None, frequencies=None, runways=None):
    """Departure, destination, then each alternate.

    config is config.json's station_ops; frequencies(icao) and runways(icao)
    return the OurAirports frequency rows and runway idents.
    """
    config = config or {}
    timetable = _timetable()
    result, seen = [], set()
    nodes = [("DEP", n) for n in root.findall("origin")] + [("ARR", n) for n in root.findall("destination")]
    nodes += [("ALT", n) for path in ("alternate", "alternate2", "takeoff_altn") for n in root.findall(path)]
    for role, node in nodes:
        icao = _text(node, "icao_code").upper()
        if not icao or (role == "ALT" and icao in seen):
            continue
        seen.add(icao)
        ops = config.get(icao) or (config.get(icao[1:]) if icao.startswith("K") else None) or {}

        def look_up(source):
            try:
                return list(source(icao)) if source else []
            except Exception as error:
                LOG.warning("field report: lookup for %s skipped: %s", icao, error)
                return []
        result.append(Station(root, node, role, ops, look_up(frequencies), timetable, look_up(runways)))
    return result


def flight_number(root, airline=""):
    return (airline or _text(root, "general/icao_airline")) + _text(root, "general/flight_number")


def sls_text(reports, flight, routing):
    """FOS message pages, SLS*<station>/FC then /DI, for FlightKeys and FOS."""
    stamp = datetime.now(timezone.utc).strftime("%d%H%M")

    def page(station, kind, title, lines):
        command = f" SLS*{station.iata}/{kind} "
        return "\n".join(["", "[PAGEBREAK]", "*" * 18 + command + "*" * 18, routing,
                          f"{station.iata} {station.icao} {stamp}", *([flight] if flight else []), f"/{kind}",
                          f"* {station.iata} {title} *".center(48).rstrip(), *lines, "END DATA", ""])

    out = ""
    for station in reports:
        out += page(station, "FC", "FIELD REPORT", station.field_lines())
        deicing = station.deice_lines()
        if deicing:
            out += page(station, "DI", "DEICING REPORT", deicing)
    return out


def plain_text(reports, flight):
    """One page per station, all field reports before the deicing reports."""
    pages = [(s, "FC", "FIELD REPORT", s.field_lines()) for s in reports]
    pages += [(s, "DI", "DEICING REPORT", lines) for s in reports if (lines := s.deice_lines())]
    return "".join("\n".join(["", "[PAGEBREAK]", f"{s.iata} {flight}".rstrip(), f"/{kind}",
                              f"* {s.iata} {title} *", *lines, "END DATA", ""])
                   for s, kind, title, lines in pages)
