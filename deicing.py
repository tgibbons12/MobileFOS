"""Whether a flight needs deicing, from the METAR, TAF and runway reports.

assess() answers for one station at one time; field_report.py prints it.
Holdover times are not worked out here.
"""
import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

LOG = logging.getLogger(__name__)
ACTIVE, STANDBY, NOT_REQUIRED = "ACTIVE", "STANDBY", "NOT REQUIRED"

# Stations nearer the equator than this have no deicing.
_WARM_LATITUDE = 29.0
# Nor do these: coastal California, the low deserts, north Florida and mild coasts abroad.
_WARM_STATIONS = frozenset(
    "LAX SAN SNA LGB BUR ONT CLD PSP SBA SMX SBP MRY SFO OAK SJC STS "
    "PHX YUM IPL TUS BDA DAB GNV HMO LIS AKL MEL SYD EZE SCL".split())

_WEATHER = re.compile(
    r"(?<!\S)(?P<sign>[+-]?)(?P<vc>VC)?(?P<kind>MI|PR|BC|DR|BL|SH|TS|FZ)?"
    r"(?P<what>(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP|FG)+)(?!\S)")
_SIGNS = {"-": "LIGHT ", "+": "HEAVY "}


@lru_cache(maxsize=1)
def _latitudes():
    try:
        path = Path(__file__).with_name("data") / "airports.json"
        return {code: row["lat"] for code, row in json.loads(path.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, KeyError) as error:
        LOG.warning("deicing report: airport latitudes unavailable: %s", error)
        return {}


def excluded(iata):
    """True for a station that never deices."""
    latitude = _latitudes().get(iata)
    return iata in _WARM_STATIONS or (latitude is not None and abs(latitude) < _WARM_LATITUDE)


def in_season(iata, when):
    """October to April, September to May in Alaska, May to September down south."""
    latitude = _latitudes().get(iata, 40)
    if latitude < 0:
        return 5 <= when.month <= 9
    return when.month >= (9 if latitude >= 58 else 10) or when.month <= (5 if latitude >= 58 else 4)


def _date(day, hour, minute, near):
    """The UTC time for a report's day and hour, in the month closest to near."""
    options = []
    for shift in (-1, 0, 1):
        month = near.month - 1 + shift
        try:
            start = datetime(near.year + month // 12, month % 12 + 1, int(day), tzinfo=timezone.utc)
        except ValueError:
            continue
        options.append(start + timedelta(hours=int(hour), minutes=int(minute)))  # hour 24 is valid
    return min(options, key=lambda when: abs(when - near), default=None)


def report_time(report, near):
    """When a METAR or TAF was issued."""
    match = re.search(r"\b(\d\d)(\d\d)(\d\d)Z\b", report)
    return _date(*match.groups(), near) if match else None


@dataclass
class Period:
    start: datetime
    end: datetime
    text: str
    temporary: bool = False


def forecast(taf, near):
    """A TAF as periods: each FM or BECMG runs to the next, TEMPO and PROB overlay them."""
    taf = " ".join(taf.upper().split())
    valid = re.search(r"\b(\d\d)(\d\d)/(\d\d)(\d\d)\b", taf)
    if not valid:
        return []
    start, end = _date(valid[1], valid[2], 0, near), _date(valid[3], valid[4], 0, near)
    if not start or not end:
        return []
    pieces = re.split(r"\s(?=FM\d{6}\b|BECMG\b|(?:PROB\d\d )?TEMPO\b|PROB\d\d (?!TEMPO))", taf[valid.end():])
    main, overlays = [Period(start, end, pieces[0])], []
    for piece in pieces[1:]:
        since = re.match(r"FM(\d\d)(\d\d)(\d\d)", piece)
        span = re.search(r"\b(\d\d)(\d\d)/(\d\d)(\d\d)\b", piece)
        if since:
            begins = _date(*since.groups(), near)
        elif span:
            begins = _date(span[1], span[2], 0, near)
        else:
            continue
        if not begins:
            continue
        if since or piece.startswith("BECMG"):
            text = piece
            # A BECMG that names no weather leaves the earlier weather as it was.
            if not since and not _WEATHER.search(piece) and "NSW" not in piece:
                text += " " + " ".join(m[0] for m in _WEATHER.finditer(main[-1].text))
            main[-1].end = begins
            main.append(Period(begins, end, text))
        else:
            overlays.append(Period(begins, _date(span[3], span[4], 0, near) or end, piece, True))
    return main + overlays


def _hazard(text, oat):
    """(rank, words) for the worst icing weather in a report, or None."""
    worst = None
    for match in _WEATHER.finditer(text):
        kind, what = match["kind"], match["what"]
        if match["vc"]:
            continue
        sign = _SIGNS.get(match["sign"], "")
        cold = oat is not None and oat <= 5
        if kind == "FZ" and "FG" not in what:
            found = (6, sign + ("FREEZING DRIZZLE" if "RA" not in what else "FREEZING RAIN"))
        elif "PL" in what:
            found = (5, sign + "ICE PELLETS")
        elif kind in ("BL", "DR") and "SN" in what:
            found = (1, "BLOWING SNOW")
        elif "SN" in what:
            words = "RAIN AND SNOW" if "RA" in what else "SNOW SHOWERS" if kind == "SH" else "SNOW"
            found = (4, sign + words)
        elif "SG" in what:
            found = (4, sign + "SNOW GRAINS")
        elif kind == "FZ":
            found = (3, "FREEZING FOG")
        elif re.search("GS|GR|UP|IC", what) and cold:
            found = (3, sign + ("HAIL" if "GR" in what else "SMALL HAIL" if "GS" in what
                                else "ICE CRYSTALS" if "IC" in what else "UNKNOWN PRECIP"))
        elif re.search("RA|DZ", what) and oat is not None and oat <= 3:
            found = (1, f"RAIN AT {temperature(oat)}")
        else:
            continue
        worst = max(worst or found, found)
    return worst


def temperature(value):
    return "N/A" if value is None else f"M{-value:02d}C" if value < 0 else f"{value:02d}C"


def type_one_mix(oat):
    """Fluid/water mix that freezes at least 10C below the air temperature.

    From the nominal propylene glycol curve: 30% -13C, 40% -21C, 50% -33C.
    """
    if oat is None:
        return "55/45"
    return next((mix for limit, mix in ((-3, "30/70"), (-11, "40/60"), (-23, "50/50")) if oat >= limit), "60/40")


@dataclass
class Assessment:
    status: str
    oat: int | None = None
    dewpoint: int | None = None
    reasons: list = field(default_factory=list)
    frost_only: bool = False

    @property
    def fluids(self):
        """[(type, how it is used)] for the conditions."""
        if self.status == NOT_REQUIRED:
            return []
        rows = [("TYPE I", f"DEICE      MIX {type_one_mix(self.oat)}")]
        if not self.frost_only:
            rows.append(("TYPE IV", "ANTI-ICE   MIX 100/0"))
        return rows


def _frost(metar, text, oat, dewpoint, local, lead):
    """Clear, calm, moist and near freezing, overnight or early in the morning."""
    if oat is None or dewpoint is None or not (local.hour >= 21 or local.hour <= 9):
        return False
    wind = re.search(r"\b(?:\d{3}|VRB)(\d{2,3})(?:G\d+)?KT\b", text) or re.search(r"\b\d{3}(\d\d)KT\b", metar)
    calm = not wind or int(wind[1]) <= 6
    # An evening report still has the night's cooling to come.
    margin = 3 if lead >= timedelta(hours=4) else 0
    return calm and oat <= 3 + margin and oat - dewpoint <= 3 + margin and not re.search(r"\b(BKN|OVC)\d", text)


def assess(metar, taf, when, offset=timedelta(0), oat=None, contaminated=""):
    """Deicing need at a UTC time. contaminated names snow or ice on the runways."""
    metar = " ".join(metar.upper().split())
    observed = report_time(metar, when)
    body = metar.split(" RMK")[0]
    dewpoint = None
    reading = re.search(r"(?<!\S)(M?\d\d)/(M?\d\d)?(?!\S)", body)
    if reading:
        oat = int(reading[1].replace("M", "-"))
        dewpoint = int(reading[2].replace("M", "-")) if reading[2] else None

    periods = forecast(taf, when)
    main = next((p for p in periods if not p.temporary and p.start <= when < p.end), None)
    lead = when - observed if observed else timedelta(0)
    active, standby = [], []

    now = _hazard(body, oat)
    if now and (main is None or lead <= timedelta(hours=2)):
        (active if now[0] > 1 else standby).append(f"{now[1]} AT {observed:%H%MZ}" if observed else now[1])
    for period in periods:
        found = _hazard(period.text, oat)
        if not found or period.end <= when or period.start > when + timedelta(hours=3):
            continue
        words = f"{found[1]} {period.start:%H%MZ} TO {period.end:%H%MZ}"
        if period.temporary:
            standby.append(f"POSSIBLE {words}")
        elif period.start <= when + timedelta(minutes=30) and found[0] > 1:
            active.append(f"{words} FORECAST")
        else:
            standby.append(f"{words} FORECAST")
    if contaminated and oat is not None and oat <= 2:
        standby.append(f"{contaminated} ON RUNWAYS")
    frost = _frost(body, main.text if main else body, oat, dewpoint, when + offset, lead)
    if frost and not active:
        standby.append("FROST LIKELY ON PARKED AIRCRAFT")

    status = ACTIVE if active else STANDBY if standby else NOT_REQUIRED
    reasons = active + standby
    if not reasons:
        reasons = ["NO FROZEN PRECIP OR FROST EXPECTED"] if metar or periods else ["NO WEATHER REPORT AVAILABLE"]
        if not metar and not periods:
            status = STANDBY
    return Assessment(status, oat, dewpoint, reasons, frost and len(reasons) == 1)
