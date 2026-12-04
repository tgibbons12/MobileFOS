"""Read and match the locally supplied NAC/EMY fleet roster.

The source CSV is an export of a wider planning sheet rather than a clean
database table.  Its useful columns have stable positions, while several
unrelated columns intentionally have blank headers.  Keep that source file
untouched and normalize only the fields the pilot-facing fleet views use.
"""

from __future__ import annotations

import csv
import os
import re
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parent
FLEET_DIR = ROOT / "data" / "FLEET IMAGES"
FLEET_CSV = FLEET_DIR / "NAC FLEET - full.csv"
SUPPORTED_OPERATORS = {"NAC", "EMY"}

# The roster's fleet codes and the supplied artwork do not always use the
# same label.  These are display aliases only; aircraft matching continues
# to use the roster's exact code.
IMAGE_ALIASES = {
    "321T": "321R.png",
    "339N": "A339.png",
    "75P": "B752.png",
    "75S": "B752.png",
    "76J": "B763.png",
    "76T": "B763.png",
    "E7W": "E75W.png",
    "E90": "E190.png",
    "H320": "A320.png",
    "S80": "MD80-NEW.png",
}

AIRCRAFT_NAMES = {
    "A319": "Airbus A319",
    "A320": "Airbus A320",
    "A321": "Airbus A321",
    "A321N": "Airbus A321neo",
    "A339": "Airbus A330-900neo",
    "B738": "Boeing 737-800",
    "B38M": "Boeing 737 MAX 8",
    "B752": "Boeing 757-200",
    "B763": "Boeing 767-300",
    "B772": "Boeing 777-200",
    "E175": "Embraer E175",
    "E190": "Embraer E190",
    "MD80": "McDonnell Douglas MD-80",
}

ICAO_BY_ROSTER_TYPE = {
    "A319": "A319",
    "A320": "A320",
    "A321": "A321",
    "A321N": "A21N",
    "A339": "A339",
    "B738": "B738",
    "B38M": "B38M",
    "B752": "B752",
    "B763": "B763",
    "B772": "B772",
    "E175": "E175",
    "E190": "E190",
    "MD80": "MD80",
}

_cache_mtime = None
_cache_records = []


def _clean(value):
    return re.sub(r"\s+", " ", (value or "").strip())


def _key(value):
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def _tail_key(value):
    value = _key(value)
    if value.isdigit():
        return str(int(value))
    return value


def _image_for(fleet_code, aircraft_type):
    exact = FLEET_DIR / f"{fleet_code}.png"
    if exact.is_file():
        return exact.name
    alias = IMAGE_ALIASES.get(fleet_code)
    if alias and (FLEET_DIR / alias).is_file():
        return alias
    generic = FLEET_DIR / f"{aircraft_type}.png"
    return generic.name if generic.is_file() else ""


def _record_from_row(row, optional_columns=None):
    row = list(row) + [""] * max(0, 15 - len(row))
    optional_columns = optional_columns or {}

    def optional(*names):
        for name in names:
            index = optional_columns.get(_key(name))
            if index is not None and index < len(row):
                value = _clean(row[index])
                if value:
                    return value
        return ""

    operator = _clean(row[3]).upper()
    if operator not in SUPPORTED_OPERATORS:
        return None

    registration = _clean(row[9]).upper()
    tail = _clean(row[10]).upper()
    # Thirty A320 rows in the supplied export place "N123UV        123" in
    # REG and leave TAIL blank.  Split only that unambiguous two-token shape;
    # ordinary notes and registrations remain unchanged.
    combined = re.fullmatch(r"([A-Z0-9-]+)\s+([A-Z0-9]+)", registration)
    if combined and (not tail or _tail_key(combined.group(2)) == _tail_key(tail)):
        registration = combined.group(1)
        tail = tail or combined.group(2)

    aircraft_type = _clean(row[4]).upper()
    fleet_code = _clean(row[5]).upper()
    variant = _clean(row[7])
    notes = _clean(row[12])
    fleet_name = optional("FLEET", "FLEET NAME")
    if not fleet_name:
        fleet_name = "A321XLR" if "XLR" in f"{variant} {notes}".upper() else aircraft_type
    return {
        "operator": operator,
        "type": aircraft_type,
        "icao_type": ICAO_BY_ROSTER_TYPE.get(aircraft_type, aircraft_type),
        "aircraft_name": AIRCRAFT_NAMES.get(aircraft_type, aircraft_type),
        "fleet_code": fleet_code,
        "variant": variant,
        "msn": _clean(row[8]),
        "registration": registration,
        "tail": tail,
        "configuration": _clean(row[11]),
        "notes": notes,
        "engine": _clean(row[13]),
        "notes_2": _clean(row[14]),
        "total_ship_cycles": optional("TOTAL SHIP CYCLES", "SHIP CYCLES"),
        "total_ship_time": optional("TOTAL SHIP TIME", "SHIP TIME"),
        "selcal_code": optional("SELCAL CODE", "SELCAL"),
        "fleet_name": fleet_name,
        "sub_fleet": optional("SUB FLEET") or fleet_code,
        "sceptre_fleet": optional("SCEPTRE FLEET"),
        "image_file": _image_for(fleet_code, aircraft_type),
    }


def records():
    """Return the current NAC/EMY roster, reloading after a CSV replacement."""
    global _cache_mtime, _cache_records
    try:
        mtime = os.path.getmtime(FLEET_CSV)
    except OSError:
        return []
    if _cache_mtime == mtime:
        return _cache_records
    parsed = []
    try:
        with FLEET_CSV.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(source)
            header = next(reader, [])
            optional_columns = {
                _key(name): index for index, name in enumerate(header) if _key(name)
            }
            for row in reader:
                record = _record_from_row(row, optional_columns)
                if record:
                    parsed.append(record)
    except (OSError, csv.Error, UnicodeError):
        return []
    _cache_mtime = mtime
    _cache_records = parsed
    return _cache_records


def _type_matches(record, icao_type):
    requested = _key(icao_type)
    return not requested or requested in {
        _key(record.get("type")), _key(record.get("icao_type"))
    }


def _single_candidate(candidates, registration="", icao_type=""):
    if len(candidates) == 1:
        return candidates[0]
    reg_key = _key(registration)
    if reg_key:
        by_reg = [r for r in candidates if _key(r.get("registration")) == reg_key]
        if len(by_reg) == 1:
            return by_reg[0]
        if by_reg:
            candidates = by_reg
    by_type = [r for r in candidates if _type_matches(r, icao_type)]
    return by_type[0] if len(by_type) == 1 else None


def fleet_summary(operator, fleet_code):
    operator = _key(operator)
    fleet_code = _key(fleet_code)
    matches = [
        record for record in records()
        if record["operator"] == operator and _key(record["fleet_code"]) == fleet_code
    ]
    if not matches:
        return None
    sample = matches[0]

    def distinct(field):
        return sorted({r[field] for r in matches if r.get(field)})

    return {
        "match_scope": "fleet",
        "operator": operator,
        "fleet_code": sample["fleet_code"],
        "type": sample["type"],
        "icao_type": sample["icao_type"],
        "aircraft_name": sample["aircraft_name"],
        "variant": ", ".join(distinct("variant")),
        "configuration": ", ".join(distinct("configuration")),
        "engine": ", ".join(distinct("engine")),
        "image_file": sample["image_file"],
        "aircraft_count": len(matches),
        "registration": "",
        "tail": "",
        "msn": "",
        "notes": "",
        "notes_2": "",
        "total_ship_cycles": "",
        "total_ship_time": "",
        "selcal_code": "",
        "fleet_name": sample["fleet_name"],
        "sub_fleet": sample["sub_fleet"],
        "sceptre_fleet": "",
    }


def aircraft_for_fleet(operator, fleet_code):
    """Return every individual airframe for one exact DECS equipment code."""
    operator = _key(operator)
    fleet_code = _key(fleet_code)
    if operator not in SUPPORTED_OPERATORS or not fleet_code:
        return []
    return [
        record for record in records()
        if record["operator"] == operator and _key(record["fleet_code"]) == fleet_code
    ]


def match_aircraft(operator, fin="", registration="", fleet_code="", icao_type=""):
    """Match FIN first, registration second, and fleet code last.

    A reused FIN is never allowed to select an arbitrary airframe: registration
    and type resolve the collision, otherwise matching continues to the safer
    registration/fleet fallbacks.
    """
    operator = _key(operator)
    if operator not in SUPPORTED_OPERATORS:
        return None
    scoped = [r for r in records() if r["operator"] == operator]

    fin_key = _tail_key(fin)
    if fin_key:
        found = _single_candidate(
            [r for r in scoped if _tail_key(r.get("tail")) == fin_key],
            registration=registration, icao_type=icao_type,
        )
        if found:
            return {**found, "match_scope": "aircraft", "matched_by": "tail"}

    reg_key = _key(registration)
    if reg_key:
        found = _single_candidate(
            [r for r in scoped if _key(r.get("registration")) == reg_key],
            registration=registration, icao_type=icao_type,
        )
        if found:
            return {**found, "match_scope": "aircraft", "matched_by": "registration"}

    if fleet_code:
        return fleet_summary(operator, fleet_code)
    return None


def search(operator, query="", limit=150):
    operator = _key(operator)
    if operator not in SUPPORTED_OPERATORS:
        return []
    query_key = _key(query)
    found = []
    for record in records():
        if record["operator"] != operator:
            continue
        if query_key and not any(query_key in _key(record.get(field)) for field in (
            "tail", "registration", "fleet_code", "type", "icao_type",
            "aircraft_name", "variant", "configuration", "engine", "msn",
        )):
            continue
        found.append(record)
        if len(found) >= limit:
            break
    return found


def groups(operator):
    operator = _key(operator)
    counts = Counter(
        record["fleet_code"] for record in records()
        if record["operator"] == operator and record["fleet_code"]
    )
    result = []
    for code in sorted(counts):
        summary = fleet_summary(operator, code)
        if summary:
            result.append(summary)
    return result


def allowed_image(filename):
    """Return an existing supplied PNG name, or an empty string."""
    name = os.path.basename(filename or "")
    if name != filename or not name.lower().endswith(".png"):
        return ""
    return name if (FLEET_DIR / name).is_file() else ""
