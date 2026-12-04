"""Import one SimBrief calculator result for a single release generation."""

from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal
import re


class OverrideError(ValueError):
    pass


_active = ContextVar("dispatch_tps_override", default=None)
_COLUMN_LABEL = re.compile(
    r"(?<!\S)(APT|RWY COND|RWY LIM|RWY|WIND|HW/XW|TORA|OAT|HDG|QNH|ELEV|WEIGHT|"
    r"FLAPS|THRUST|BLEEDS|FLEX/ATM|A/ICE|V1|VR|V2|SEL TEMP|SELECTED TEMP|LIM CODE|"
    r"STOP MARGIN|STOP MARGN|STOP MARG|VREF40|EPR)(?=\s|[:=]|$)\s*(?:[:=]\s*)?"
)
_LABEL_ALIASES = {
    "STOP MARGN": "STOP MARGIN",
    "STOP MARG": "STOP MARGIN",
    "SELECTED TEMP": "SEL TEMP",
}


def parse(text):
    if not isinstance(text, str) or len(text) > 8192:
        raise OverrideError("Paste one SimBrief takeoff performance result (up to 8,192 characters).")
    if not text.strip():
        return None
    lines = [" ".join(line.split()) for line in text.upper().splitlines() if line.strip()]
    if len(lines) < 2 or lines[0].rstrip(" :") != "TAKEOFF PERFORMANCE":
        raise OverrideError("Paste the complete SimBrief TAKEOFF PERFORMANCE result.")

    sections = {}
    section = None
    for line in lines[2:]:
        line = re.sub(r"\s*/\s*", "/", line)
        heading, _, message = line.partition(":")
        heading = heading.rstrip()
        if heading == "MESSAGES" or line == "MESSAGES NONE":
            section = sections.setdefault("MESSAGES:", {})
            message = "NONE" if line == "MESSAGES NONE" else message.strip()
            if message:
                section[message] = True
        elif heading in ("RUNWAY AND WEATHER", "INPUTS", "OUTPUTS") and not message.strip():
            section = sections.setdefault(heading + ":", {})
        elif section is not None:
            if section is sections.get("MESSAGES:"):
                section[line] = True
            else:
                columns = list(_COLUMN_LABEL.finditer(line))
                for index, match in enumerate(columns):
                    label = _LABEL_ALIASES.get(match[1], match[1])
                    end = columns[index + 1].start() if index + 1 < len(columns) else len(line)
                    if label in section:
                        raise OverrideError(f"The SimBrief result has more than one {label} entry.")
                    section[label] = line[match.end():end].strip()

    try:
        weather = sections["RUNWAY AND WEATHER:"]
        inputs = sections["INPUTS:"]
        outputs = sections["OUTPUTS:"]
        messages = set(sections["MESSAGES:"])
        accepted = {"SOLUTION PROVIDED WITH BLEEDS OFF", "SPEEDS INCREASED TO IMPROVE CLIMB LIM"}
        if messages != {"NONE"} and (not messages or messages - accepted):
            raise OverrideError("Review the calculator messages. This result has an unsupported message.")

        def field(section, label, pattern):
            value = section[label]
            if not re.fullmatch(pattern, value):
                raise OverrideError(f"Check {label} in the pasted SimBrief result.")
            return value

        airports = field(weather, "APT", r"[A-Z0-9]{4}(?:/[A-Z0-9]{3})?").split("/")
        departure = field(weather, "RWY", r"(?:0?[1-9]|[12][0-9]|3[0-6])[LRC]?(?:/(?:[+-]?\d+(?:\.\d+)?|[A-Z][A-Z0-9]{0,5}))?")
        runway, _, departure_suffix = departure.partition("/")
        departure_fields = {}
        if departure_suffix and departure_suffix[0].isalpha():
            departure_fields["taxiway"] = departure_suffix
        elif departure_suffix and Decimal(departure_suffix):
            departure_fields["runway_shift"] = departure_suffix
        runway = runway.zfill(3 if runway[-1].isalpha() else 2)

        def weight(section, label):
            return int(Decimal(field(section, label, r"\d{1,4}(?:\.\d{1,3})?")) * 1000)

        tow = weight(inputs, "WEIGHT")
        limit = weight(outputs, "RWY LIM")
        speeds = [int(field(outputs, label, r"[1-9]\d{1,2}")) for label in ("V1", "VR", "V2")]
        if not 0 < tow <= limit or not speeds[0] <= speeds[1] <= speeds[2]:
            raise OverrideError("Check takeoff weight, runway limit, and V-speed order in the pasted result.")
        temperature = field(outputs, "SEL TEMP", r"NONE|-?\d{1,2}")
        margin = outputs.get("STOP MARGIN", "")
        margin_match = re.fullmatch(r"(\d{1,5}|\d{1,2},\d{3})(?: ?(?:FT|FEET))?", margin)
        return dict(aircraft_description=lines[1], epr=float(field(outputs, "EPR", r"[1-2](?:\.\d{1,3})?")) if "EPR" in outputs else None,
                    airport=airports[0], runway=runway, registration=lines[1].split()[0],
                    weight_lb=tow, limit_lb=limit,
                    flaps=field(outputs, "FLAPS", r"\d{1,2}(?:\.\d)?|[123]\+F"),
                    thrust=field(outputs, "THRUST", r"[A-Z0-9][A-Z0-9-]{0,7}"),
                    assumed_temp_c=None if temperature == "NONE" else int(temperature),
                    bleeds=field(outputs, "BLEEDS", r"ON|OFF"),
                    anti_ice=field(outputs, "A/ICE", r"ON|OFF|ENG|ALL|WING"),
                    limit_code=field(outputs, "LIM CODE", r"[A-Z0-9-]{1,12}"),
                    condition=field(weather, "RWY COND", r"[A-Z0-9 /-]{1,24}"),
                    tora_ft=int(field(weather, "TORA", r"[1-9]\d{2,4}")),
                    elevation_ft=int(field(weather, "ELEV", r"-?\d{1,5}")),
                    wind=field(weather, "WIND", r"(?:\d{3}|VRB)/\d{2,3}(?:G\d{2,3})?|CALM"),
                    oat_c=int(field(weather, "OAT", r"-?\d{1,2}")),
                    qnh=field(weather, "QNH", r"\d{2}\.\d{2}|\d{3,4}"),
                    stop_margin_ft=int(margin_match[1].replace(",", "")) if margin_match else None,
                    vref40=int(field(outputs, "VREF40", r"[1-9]\d{1,2}")) if "VREF40" in outputs else None,
                    **departure_fields, **dict(zip(("v1", "vr", "v2"), speeds)))
    except KeyError as exc:
        missing = exc.args[0].removesuffix(":")
        raise OverrideError(f"The SimBrief result is missing {missing}. Paste the full calculator output.") from exc


MAX_RESULTS = 5
_RESULT_HEADER = re.compile(r"^[ \t]*TAKEOFF PERFORMANCE[ \t:]*$", re.I | re.M)


def parse_many(text, limit=MAX_RESULTS):
    """Every calculator result in one paste, in the order pasted.

    A pilot computing several runways has several results, and splitting them
    by hand into separate fields is busywork — each one already begins with
    its own TAKEOFF PERFORMANCE header, so that header is the separator.
    Returns [] for empty text; a single result parses exactly as before.
    """
    if not isinstance(text, str):
        raise OverrideError("Paste one or more SimBrief takeoff performance results.")
    if not text.strip():
        return []
    starts = [match.start() for match in _RESULT_HEADER.finditer(text)]
    if not starts:
        # Let parse() produce the specific complaint rather than guessing here.
        scenario = parse(text)
        return [scenario] if scenario else []
    if len(starts) > limit:
        raise OverrideError(
            f"That is {len(starts)} results. Paste at most {limit} at a time.")
    bounds = starts + [len(text)]
    scenarios = []
    for index, start in enumerate(starts):
        scenario = parse(text[start:bounds[index + 1]])
        if scenario:
            scenarios.append(scenario)
    return scenarios


@contextmanager
def using_override(scenario):
    state = {"scenario": scenario, "applied": False, "error": None}
    token = _active.set(state)
    try:
        yield state
    finally:
        _active.reset(token)


def current_override():
    state = _active.get()
    return state["scenario"] if state else None


def mark_applied():
    _active.get()["applied"] = True


def record_error(error):
    _active.get()["error"] = error


def replace_runway(rows, scenario, root, *, airbus, thrust_column, n1=None, rating=None,
                   landing_limit_lb=None, epr=None, thrust_mode=None, full_thrust_at="MAX-WT", show_landing_limit=True, intersection=None, thrust_provisional=False):
    if root is None or root.findtext("origin/icao_code", "").strip().upper() != scenario["airport"]:
        raise OverrideError("The TPS override airport must match the release departure airport.")
    registration = root.findtext("aircraft/reg", "").strip().upper()
    if registration and re.sub(r"[^A-Z0-9]", "", registration) != re.sub(r"[^A-Z0-9]", "", scenario["registration"]):
        raise OverrideError("The TPS override registration must match the release aircraft.")

    identifier, taxiway = intersection or (scenario["runway"], None)
    matching = [row for row in rows if row["rwy"] == identifier]
    if not matching:
        raise OverrideError(f"Runway {identifier} has no row in this release's TPS.")
    previous = matching[0]
    flap = scenario["flaps"]
    bleeds = scenario["bleeds"]
    temperature = scenario["assumed_temp_c"]
    limit_lb = scenario["limit_lb"]
    limit_code = scenario["limit_code"]
    if landing_limit_lb is not None and landing_limit_lb < limit_lb:
        limit_lb = landing_limit_lb
        limit_code = "LANDING"
    display_lb, display_code = limit_lb, limit_code
    if limit_code == "LANDING" and not show_landing_limit and scenario["weight_lb"] <= limit_lb:
        display_lb, display_code = scenario["limit_lb"], scenario["limit_code"]
    limit_suffix = {"FIELD": "T", "CLIMB": "C", "STRUCT": "S", "STRUCTURAL": "S",
                    "LANDING": "L", "LDW": "L", "AFM": "S", "FLD": "T", "F": "T",
                    }.get(display_code, display_code[:1])
    thrust_display = scenario["thrust"] if thrust_column == "THR" else "XXX"
    if epr is not None:
        thrust_display = f"{epr:.2f}"
    elif n1 is not None:
        thrust_display = f"{n1:.1f}"
    if thrust_provisional and thrust_display != "XXX" and thrust_column in ("N1", "EPR"):
        thrust_display += "*"
    replacement = dict(
        previous, flap=flap, flap_fmt=flap.zfill(2) if flap.isdigit() else flap,
        apu_status=("OFF" if bleeds == "ON" else "ON") if airbus else bleeds,
        v1=scenario["v1"], vr=scenario["vr"], v2=scenario["v2"],
        v215_display=str(scenario["v2"] + 15), ext_display=str(scenario["v2"] + 5),
        vfs_display="XXX",
        thr_display=thrust_display,
        thrust_mode="BUMP" if rating == 27 else (thrust_mode or scenario["thrust"]), thrust_rating_k=rating, bump=rating == 27, bump_gain_lbs=0,
        at_display=f"{temperature}C" if temperature is not None else full_thrust_at,
        mtow=f"{display_lb / 1000:.1f}{limit_suffix}",
        effective_limit_lb=limit_lb, effective_limit_code=limit_code,
        wind_adjm=False, dispatch_override=scenario,
        rwy_message="PTOW EXCEEDS MTOW - RQST NEW TPS" if scenario["weight_lb"] > limit_lb else "",
    )
    if taxiway:
        replacement["dispatch_intersection"] = taxiway
    return [replacement if row is previous else row for row in rows
            if row is previous or row["rwy"] != identifier]
