"""
Thin client for FlightAware's AeroAPI (v4) — suggests a likely gate at the
origin and destination airports, and a filed route for the exact city pair,
all scoped to American Airlines regardless of what a caller's VA livery
code might say. "American" here means mainline AA (operator_icao "AAL") or
a regional partner flying it under an American Eagle codeshare (see
_is_aa_flight) — most short/thin AA markets are regional-only, so mainline
alone under-reports real AA service. Each pilot brings their own AeroAPI
key (a paid FlightAware subscription); this module itself is a stateless
pass-through for it — it never writes the key anywhere, only relays it to
FlightAware per request. Callers may still persist it themselves: as of
2026-08-19, server.py saves it on the pilot's own account (models.User.
aeroapi_key) at their explicit request, a deliberate reversal of this
module's original "never stored" design.

Gates come from AA's *airport*-level recent departures/arrivals — AA's
gate samples are separated by operating carrier (mainline or Eagle). The
city pair does not limit those samples, so gates can be suggested for a route being
flown even if AA has never connected it nonstop. Route comes from a separate city-pair lookup and stays
blank in that case, which is the correct answer, not a failure.

Endpoints and field names (gate_origin, gate_destination, terminal_origin,
terminal_destination, route, operator_icao, codeshares, codeshares_iata,
actual_in/actual_out, the `airline` filter param on the airport-flights
endpoints) verified 2026-08-19 against FlightAware's public OpenAPI spec:
https://www.flightaware.com/commercial/aeroapi/resources/aeroapi-openapi.yml
"""
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

import requests

AEROAPI_BASE = "https://aeroapi.flightaware.com/aeroapi"
AA_ICAO = "AAL"
REGIONAL_TYPES = frozenset({
    "CRJ2", "CRJ7", "CRJ9", "CRJX", "E135", "E140", "E145", "E170",
    "E175", "E75L", "E75S", "ERJ135", "ERJ145", "Q400", "DH8D",
})

# Gate/route assignments don't change by the second, and AeroAPI bills per
# call — cache by city pair (not by caller's key) since it's the same
# public flight data no matter who's asking.
_CACHE_TTL = 30 * 60
_cache = {}

# AeroAPI's airport-flights endpoints cap "start" at 10 days in the past —
# stay a day inside that so request latency between us computing "now" and
# AeroAPI evaluating it server-side can't tip the value over the limit.
_LOOKBACK_DAYS = 9


class AeroApiError(Exception):
    pass


# Operators whose gates are looked up under another carrier's flights:
# operator ICAO -> (carrier ICAO, carrier IATA). Everything else uses American's.
CARRIER_PROXY = {"PFT": ("FFT", "F9")}


def carrier_for(airline_icao):
    """The (ICAO, IATA) carrier whose recent flights give this operator's gates."""
    return CARRIER_PROXY.get((airline_icao or "").strip().upper(), (AA_ICAO, "AA"))


def _mode(values):
    """Most common truthy value in an iterable, or "" if none are truthy."""
    counts = Counter(v for v in values if v)
    return counts.most_common(1)[0][0] if counts else ""


def _first_present(flights, key):
    """First truthy `key` walking `flights` in order, or ""."""
    return next((f.get(key) for f in flights if f.get(key)), "")


def _get(path, api_key, params=None):
    try:
        resp = requests.get(f"{AEROAPI_BASE}{path}", headers={"x-apikey": api_key}, params=params, timeout=15)
    except requests.RequestException as e:
        raise AeroApiError(f"couldn't reach AeroAPI: {e}")
    if resp.status_code == 401:
        raise AeroApiError("AeroAPI rejected that key (401 Unauthorized)")
    if resp.status_code == 404:
        return {}
    if not resp.ok:
        raise AeroApiError(f"AeroAPI error {resp.status_code}: {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError:
        raise AeroApiError("AeroAPI returned unparseable data")


def _is_aa_mainline(f):
    return (f.get("operator_icao") or "").upper() == AA_ICAO


def _is_carrier_flight(f, icao, iata):
    """Same test as _is_aa_flight for any carrier: operated by it, or sold
    under its code (codeshare idents start with its ICAO/IATA code)."""
    if icao == AA_ICAO:
        return _is_aa_flight(f)
    if (f.get("operator_icao") or "").upper() == icao:
        return True
    if any((c or "").upper().startswith(icao) for c in (f.get("codeshares") or [])):
        return True
    return any((c or "").upper().startswith(iata) for c in (f.get("codeshares_iata") or []))


def _is_aa_flight(f):
    """True if this flight is American — flown by mainline AA (operator_icao
    "AAL"), or flown by a regional partner (Envoy, SkyWest, PSA, Republic,
    etc.) under an American Eagle codeshare. Filtering on operator_icao
    alone only ever caught mainline nonstops: most short/thin AA markets
    (e.g. PHX-RNO, LGA-ROA) are flown entirely by a regional partner, whose
    own ICAO shows up as the operator while "AAL" only appears in that
    flight's codeshares — so an operator_icao-only filter reported AA
    doesn't serve them at all.

    Confirmed 2026-08-24 against a real Republic-operated LGA-ROA flight
    (GET /flights/AA4688): `codeshares`/`codeshares_iata` don't hold bare
    airline codes ("AAL"/"AA") the way an exact-membership check assumed —
    they hold the OTHER carrier's full flight ident, e.g.
    codeshares=["AAL4688"], codeshares_iata=["AA4688"]. `"AAL" in
    {"AAL4688"}` is False, so that exact-match check silently matched
    nothing, ever, on any regionally-operated AA flight — this is why AA
    regional routes like LGA-ROA showed no AA service at all. Matching by
    ident PREFIX instead: both "AAL" (ICAO, 3 chars) and "AA" (IATA, 2
    chars) are uniquely American's own codes, so a startswith check can't
    false-positive on an unrelated carrier."""
    if _is_aa_mainline(f):
        return True
    if any((c or "").upper().startswith(AA_ICAO) for c in (f.get("codeshares") or [])):
        return True
    return any((c or "").upper().startswith("AA") for c in (f.get("codeshares_iata") or []))


def _aa_airport_flights(api_key, airport, direction, carrier=(AA_ICAO, "AA")):
    """AA's flights that recently departed (direction='departures') or
    arrived ('arrivals') at a single airport — AeroAPI itself only returns
    completed ones for these two endpoints, newest first.

    Two things this got wrong on the first pass, per AeroAPI's OpenAPI
    spec: (1) unlike /flights/{ident} and .../to/{dest_id}, these two
    endpoints key their array as `departures`/`arrivals` — literally
    `direction` — not `flights`, so reading data["flights"] here silently
    returned [] no matter what actually came back. (2) the endpoint's own
    `airline` query param filter is unconfirmed in the spec (only a bare
    "UAL" example, no stated ICAO/IATA requirement), so filter by
    operator_icao client-side instead — same proven approach the route
    lookup below already uses successfully."""
    start = (datetime.now(timezone.utc) - timedelta(days=_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    data = _get(f"/airports/{airport}/flights/{direction}", api_key, {"start": start, "max_pages": 3})
    flights = data.get(direction, [])
    return [f for f in flights if _is_carrier_flight(f, *carrier)]


def _aa_route_between(api_key, orig, dest, carrier=(AA_ICAO, "AA")):
    """AA's nonstop flights filed between these two exact airports, if any
    — empty when AA doesn't connect them, which is a legitimate answer."""
    start = (datetime.now(timezone.utc) - timedelta(days=_LOOKBACK_DAYS)).strftime("%Y-%m-%d")
    data = _get(f"/airports/{orig}/flights/to/{dest}", api_key, {"connection": "nonstop", "start": start})
    segments = [entry["segments"][0] for entry in data.get("flights", []) if entry.get("segments")]
    return [s for s in segments if _is_carrier_flight(s, *carrier)]


def get_suggestions(api_key, orig, dest, aircraft_type="", airline_icao=""):
    """Gate + route suggestion for the orig/dest city pair (4-letter ICAO
    airport codes). Raises AeroApiError on any failure — callers should
    treat that as "suggestion unavailable," not fatal."""
    carrier = carrier_for(airline_icao)
    regional = carrier[0] == AA_ICAO and aircraft_type.strip().upper() in REGIONAL_TYPES
    cache_key = (orig, dest, regional, carrier[0])
    cached = _cache.get(cache_key)
    if cached and time.time() - cached[0] < _CACHE_TTL:
        return cached[1]

    # Three independent calls — one hitting a transient/edge-case error
    # (rate limit, a validation quirk on one specific airport) shouldn't
    # sink suggestions the other two could still answer.
    errors = []

    def safe(fn, *args):
        try:
            return fn(*args)
        except AeroApiError as e:
            errors.append(str(e))
            return []

    departures = safe(_aa_airport_flights, api_key, orig, "departures", carrier)
    arrivals = safe(_aa_airport_flights, api_key, dest, "arrivals", carrier)
    route_flights = safe(_aa_route_between, api_key, orig, dest, carrier)

    if not departures and not arrivals and not route_flights:
        raise AeroApiError("; ".join(dict.fromkeys(errors)) or f"no {carrier[1]} flight data on file for {orig}/{dest}")

    # The airport lists already contain only this carrier's flights. For AA,
    # AAL is the operating carrier on mainline flights, while Eagle uses AA codeshares.
    if carrier[0] == AA_ICAO:
        departures = [f for f in departures if _is_aa_mainline(f) != regional]
        arrivals = [f for f in arrivals if _is_aa_mainline(f) != regional]

    # route_flights may mix completed and still-scheduled entries (the
    # to/{dest_id} endpoint doesn't guarantee only-completed the way the
    # airport departures/arrivals endpoints do) — prefer a completed one's
    # filed route over a merely-scheduled one's.
    completed_routes = [f for f in route_flights if f.get("actual_in") or f.get("actual_out")]

    result = {
        "route": _first_present(completed_routes, "route") or _first_present(route_flights, "route"),
        "route_found": bool(route_flights),
        "gate_origin": _mode(f.get("gate_origin") for f in departures[:10]) or _first_present(departures, "gate_origin"),
        "gate_destination": _mode(f.get("gate_destination") for f in arrivals[:10]) or _first_present(arrivals, "gate_destination"),
        "terminal_origin": _mode(f.get("terminal_origin") for f in departures[:10]) or _first_present(departures, "terminal_origin"),
        "terminal_destination": _mode(f.get("terminal_destination") for f in arrivals[:10]) or _first_present(arrivals, "terminal_destination"),
        "sample_size_origin": len(departures[:10]),
        "sample_size_destination": len(arrivals[:10]),
        "carrier": carrier[1],
    }
    _cache[cache_key] = (time.time(), result)
    return result
