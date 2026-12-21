"""FlightKeys FIL/APAX data from one pilot's saved legs and PBS sequences."""
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from release_schedule import master_clocks_for
from turn_times import minutes

# Simulation defaults, not measured passenger flows.
HUBS = {
    "NAC": "ANC PDX SFO PHX AUS DEN MIA BOS",
    "AUR": "SEA PDX ANC LAX SAN",
    "AAH": "HNL",
    "PFT": "MCO",
    "AAL": "CLT DCA DFW JFK LAX LGA MIA ORD PHL PHX",
}


def connections(pax, recorded, operator, destination):
    if str(recorded).isdigit() and (not str(pax).isdigit() or int(recorded) <= int(pax)):
        return str(recorded)
    if not str(pax).isdigit():
        return "--"
    if not int(pax):
        return "0"
    network = {"EMY": "NAC", "RBD": "NAC", "PGM": "NAC", "ENY": "AAL"}.get(operator, operator)
    hubs = HUBS.get(network)
    if not hubs:
        return "--"
    rate = 0.30 if destination in hubs.split() else 0.05
    return str(int(int(pax) * rate + 0.5))


def _instant(leg, event, actual_only=False):
    for source in ("actual_times", "completed_flight"):
        raw = (leg.get(source) or {}).get(event)
        if raw:
            try:
                dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
                if dt.tzinfo:
                    return dt
            except ValueError:
                pass
    if not actual_only:
        try:
            dt = datetime.fromisoformat(str(leg.get(f"ofp_est_{event}_utc")).replace("Z", "+00:00"))
            if dt.tzinfo:
                return dt
        except ValueError:
            pass
    return None


def _names(leg, roles):
    entries = leg.get("crew") or []
    if isinstance(entries, str):
        entries = [entries]
    names = []
    for entry in entries:
        role, _, name = " ".join(str(entry).upper().split()).partition(" ")
        if role in roles and any(ch.isalpha() for ch in name) and name not in ("NONE", "N/A"):
            names.append((role, name))
    return sorted(names)


def _pairing_source(leg, sequences, station):
    """Resolve the cockpit assignment independently of the aircraft rotation."""
    if not leg.get("seq"):
        return "--"
    matches = []
    for seq in sequences:
        if seq.get("seq") != leg["seq"]:
            continue
        days = seq.get("duty_days") or []
        for d, day in enumerate(days):
            if leg.get("pbs_duty_day") is not None and day.get("duty_day") != leg["pbs_duty_day"]:
                continue
            for i, item in enumerate(day.get("legs") or []):
                if leg.get("pbs_leg_index") is not None and i != leg["pbs_leg_index"]:
                    continue
                if (str(item.get("flight_number")).lstrip("0") == str(leg.get("flight_number")).lstrip("0")
                        and all(station(item.get(k)) == station(leg.get(k)) for k in ("origin", "destination"))):
                    matches.append((days, d, i))
    if len(matches) != 1:
        return "--"
    days, d, i = matches[0]
    origin = station(leg.get("origin"))
    if i:
        previous = days[d]["legs"][i - 1]
        if station(previous.get("destination")) == origin:
            return str(previous.get("flight_number") or "--")
    elif d and (days[d - 1].get("hotel") or "").upper().startswith(origin + " "):
        return "HOTEL"
    elif origin and origin == station(leg.get("base")):
        return "ORIG"
    return "--"


def _sources(leg, rows, sequences, station):
    cockpit = _pairing_source(leg, sequences, station)
    cabin = "--"
    departure = _instant(leg, "out")
    if departure:
        for roles in (("CA", "FO"), ("FA",)):
            names = _names(leg, roles)
            if not names or (roles[0] == "CA" and {r for r, _ in names} != set(roles)):
                continue
            inbound = []
            for other in rows:
                if other is leg or station(other.get("destination")) != station(leg.get("origin")):
                    continue
                arrival = _instant(other, "in")
                if (arrival and timedelta(0) <= departure - arrival <= timedelta(hours=6)
                        and names == _names(other, roles)):
                    inbound.append(str(other.get("flight_number") or "--"))
            if len(inbound) == 1:
                if roles[0] == "FA":
                    cabin = inbound[0]
                elif cockpit == "--":
                    cockpit = inbound[0]
    return cockpit, cabin


def _tail(leg):
    value = str(leg.get("tail_number") or "").strip().upper()
    return "" if value in ("UNKNOWN", "NONE", "TBD", "N/A", "--") else value


def _onward(leg, rows, station):
    tail, arrival = _tail(leg), _instant(leg, "in")
    if not tail or not arrival or not leg.get("destination"):
        return None
    candidates = []
    for other in rows:
        if (other is leg or _tail(other) != tail
                or str(other.get("status") or "").upper() in ("CANCELED", "CANCELLED", "CXL")):
            continue
        departure = _instant(other, "out")
        if departure and arrival <= departure <= arrival + timedelta(hours=24):
            candidates.append((departure, other))
    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0])
    departure, following = candidates[0]
    if len(candidates) > 1 and candidates[1][0] == departure:
        return None
    if (not following.get("flight_number") or not following.get("destination")
            or not leg.get("destination") or station(following.get("origin")) != station(leg["destination"])):
        return None
    if leg.get("fin") and following.get("fin") and str(leg["fin"]) != str(following["fin"]):
        return None
    return following


def details(leg, rows, sequences, station, timezone_name):
    """Return printable values only. Never attach the other leg records to a release."""
    info = {"sources": _sources(leg, rows, sequences, station)}
    following = _onward(leg, rows, station)
    if not following:
        return info
    data = dict(number=following["flight_number"], origin=station(following["origin"]),
                destination=station(following["destination"]), fin=following.get("fin"),
                operator=following.get("airline_icao"), pax=following.get("customer_load"),
                cnx=following.get("connecting_pax"), sources=_sources(following, rows, sequences, station))
    clocks = (following.get("pairing_sched_out"), following.get("pairing_sched_in"))
    if not all(clocks):
        try:
            master = master_clocks_for(data["number"], data["operator"] or "",
                                       data["origin"], data["destination"])
        except (OSError, ValueError, KeyError):
            master = None
        clocks = master[:2] if master else (following.get("sched_out"), following.get("sched_in"))
    for event, endpoint, scheduled in zip(("out", "in"), ("origin", "destination"), clocks):
        try:
            zone = ZoneInfo(timezone_name(following[endpoint]) or "")
        except (ZoneInfoNotFoundError, ValueError):
            return info
        dt = _instant(following, event)
        if event == "out":
            data["day"] = dt.astimezone(zone).strftime("%d%b").upper()
        data["sched_" + event] = clock(scheduled)
        if _instant(following, event, actual_only=True):
            data[event] = (event.upper(), dt.astimezone(zone).strftime("%H%M"))
        elif following.get("est_" + event) or dt:
            data[event] = ("EST", clock(following.get("est_" + event)) if following.get("est_" + event)
                           else dt.astimezone(zone).strftime("%H%M"))
        else:
            data[event] = ("SKD", data["sched_" + event])
    info["next"] = data
    return info


def clock(value):
    n = minutes(value)
    return "----" if n is None else f"{n // 60:02d}{n % 60:02d}"


def row(origin, destination, out, sched_out, into, sched_in, pax, cnx, fin, sources):
    ca, fa = sources
    pax = "--" if pax in (None, "") else str(pax)
    return (f"{origin:3} {destination:3} {out[0]:3} {out[1]} {sched_out} "
            f"{into[0]:3} {into[1]} {sched_in} {pax:>3} {cnx:>4} "
            f"{str(fin or '--'):3} {ca:7} {fa}\n")
