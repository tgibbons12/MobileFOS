"""Published passenger departures and airport metadata for the route map."""

import re

from network_search import _clock_minutes, network_rows

AIRLINES = {
    "NAC": "Northern Airways",
    "CARGO": "Northern Air Cargo",
    "AMZ": "Amazon",
    "DHL": "DHL",
    "UPS": "UPS",
    "EMY": "Northern Airways",
    "RBD": "Northern Airways",
    "PGM": "Northern Airways",
    "SSX": "Northern Airways",
    "RVF": "Ravn",
    "PFT": "Pioneer",
    "AAH": "Aloha Airlines",
    "AUR": "Aurora",
}

REGIONAL = {"EMY", "RBD", "PGM", "SSX"}
EXCLUDED_OPERATORS = {"", "AAA", "OLD", "RETRO"}


def carrier_codes(operator):
    """Read an optional marketing carrier after a regional operator code."""
    parts = operator.split()
    if len(parts) == 2 and parts[0] in REGIONAL and re.fullmatch(r"[A-Z0-9]{2,3}", parts[1]):
        return parts[0], parts[1]
    return operator, ""


def route_map_data(icao_airports, iata_to_icao, path=None):
    rows = network_rows() if path is None else network_rows(path)
    departures = set()
    for flight in rows:
        raw_operator = flight["operator"]
        operator, marketing = carrier_codes(raw_operator)
        codeshare = flight["codeshare"]
        if re.fullmatch(r"[A-Z0-9]{2,3}", codeshare):
            marketing = codeshare
        departure = _clock_minutes(flight["departure"])
        if (operator in EXCLUDED_OPERATORS or "OFF SEASON" in raw_operator
                or departure is None or _clock_minutes(flight["arrival"]) is None
                or not re.fullmatch(r"\d+", flight["flight"])
                or not re.fullmatch(r"\d{2}:?[0-5]\d", flight["block"])):
            continue
        departures.add((flight["origin"], flight["destination"], operator,
                        flight["flight"], departure, flight["eqp"], flight["aircraft"], marketing))

    stations = {}
    for code in {code for departure in departures for code in departure[:2]}:
        airport = icao_airports.get(iata_to_icao.get(code, code)) or {}
        point = [airport["lon"], airport["lat"]] if "lon" in airport and "lat" in airport else None
        stations[code] = {"city": airport.get("city") or "", "point": point}
    return {"departures": sorted(departures), "stations": stations,
            "airlines": AIRLINES, "regional": sorted(REGIONAL)}
