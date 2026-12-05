"""Shapes MobileCCI's leg, release and OFP records into what the Aviobook
screens show. Nothing here writes; the screens act through MobileCCI's own
endpoints."""
import re
from datetime import datetime

# Release packet documents, in packet order: (kind, title, short code).
PACKET = (
    ("rls", "Dispatch Release", "RLS"),
    ("wb", "Takeoff & Landing Report", "TLR"),
    ("wbr", "Weight & Balance", "WB"),
    ("fi", "Flight Information", "FI"),
    ("fil", "Filed Flight Plan", "FPL"),
    ("weather", "Weather", "WX"),
    ("notams", "NOTAMs", "NOTAM"),
    ("loadplan", "Load Plan", "LP"),
    ("field_report", "Field Report", "FR"),
    ("cabin_zone", "Cabin Zone Report", "CZ"),
)
PACKET_FIELDS = {kind: f"{kind}_pdf_b64" for kind, _, _ in PACKET}


def _num(value):
    try:
        return int(float(str(value).replace(",", "")))
    except (TypeError, ValueError):
        return None


def fmt_num(value):
    n = _num(value)
    return f"{n:,}" if n is not None else ""


def hhmm(seconds):
    n = _num(seconds)
    if n is None:
        return ""
    return f"{n // 3600:02d}:{(n % 3600) // 60:02d}"


def colon(t):
    """'0150' -> '01:50' (render.py writes durations without the colon)."""
    t = str(t or "").strip()
    return f"{t[:-2]}:{t[-2:]}" if t.isdigit() and len(t) in (3, 4) else t


def stamp(iso):
    """'DEC 05, 2026 - 12:41' (UTC) from an ISO timestamp."""
    if not iso:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return ""
    return dt.strftime("%b %d, %Y - %H:%M").upper()


def clock(iso):
    """'13:51' from an ISO instant; a bare clock passes through."""
    if not iso:
        return ""
    text = str(iso)
    if len(text) <= 5:
        return text
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).strftime("%H:%M")
    except ValueError:
        return ""


def airline_icao(rec):
    """Operator ICAO for a leg: airline_icao, else airline_iata (a 3-letter operator code, or IATA mapped to ICAO)."""
    import sys
    icao = (rec.get("airline_icao") or "").strip().upper()
    if icao:
        return icao
    code = (rec.get("airline_iata") or rec.get("operator") or "").strip().upper()
    if len(code) == 3:
        return code
    srv = sys.modules.get("server") or sys.modules.get("__main__")
    return (getattr(srv, "_IATA_TO_ICAO", {}) or {}).get(code, "")


def flight_label(rec):
    prefix = airline_icao(rec)
    number = str(rec.get("flight_number") or "").strip()
    return f"{prefix}{number}" if prefix and not number.startswith(prefix) else number


_AIRPORTS = None


def _airport(icao):
    """airportsdata's record for an ICAO code (name, IATA), or {}."""
    global _AIRPORTS
    if _AIRPORTS is None:
        try:
            import airportsdata
            _AIRPORTS = airportsdata.load("ICAO")
        except Exception:
            _AIRPORTS = {}
    return _AIRPORTS.get((icao or "").upper()) or {}


def _tz(icao):
    from zoneinfo import ZoneInfo
    try:
        return ZoneInfo(_airport(icao).get("tz") or "UTC")
    except Exception:
        from datetime import timezone
        return timezone.utc


def dual_times(rec, origin_icao, destination_icao, std, sta, etd, eta, actual):
    """Each leg time as {'lt': local, 'z': UTC}. Schedules are station-local; actuals are UTC instants."""
    from datetime import timedelta, timezone
    otz, dtz = _tz(origin_icao), _tz(destination_icao)
    day = None
    for raw in (rec.get("dep_date"), rec.get("date")):
        for fmt in ("%m/%d/%y", "%Y-%m-%d", "%m/%d/%Y", "%d%b%y"):
            try:
                day = datetime.strptime(str(raw or "")[:10].strip(), fmt).date()
                break
            except ValueError:
                continue
        if day:
            break
    if day is None:
        # Pairing legs carry no calendar date: today still gives the stations' UTC offsets.
        day = datetime.now(timezone.utc).date()

    def local(hhmm, tz, after=None):
        if not day or not hhmm or len(str(hhmm)) < 4:
            return None
        try:
            digits = str(hhmm).replace(":", "")[:4]
            h, m = int(digits[:2]), int(digits[2:4])
        except ValueError:
            return None
        t = datetime(day.year, day.month, day.day, h, m, tzinfo=tz)
        while after is not None and t < after:
            t += timedelta(days=1)
        return t

    def pair(t, tz):
        return {"lt": t.astimezone(tz).strftime("%H:%M"), "z": t.astimezone(timezone.utc).strftime("%H:%M")} if t else {"lt": "", "z": ""}

    def inst(iso):
        if not iso or len(str(iso)) <= 5:
            return None
        try:
            return datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        except ValueError:
            return None

    t_std = local(std, otz)
    t_etd = local(etd, otz)
    t_sta = local(sta, dtz, t_std)
    t_eta = local(eta, dtz, t_etd or t_std)
    out = {"std": pair(t_std, otz), "etd": pair(t_etd, otz), "sta": pair(t_sta, dtz), "eta": pair(t_eta, dtz)}
    out["std_ts"] = int(t_std.timestamp()) if t_std else 0
    for k, src, tz in (("atd", "out", otz), ("atot", "off", otz), ("aldt", "on", dtz), ("ata", "in", dtz)):
        t = inst(actual.get(src))
        out[k] = pair(t, tz) if t else {"lt": clock(actual.get(src)), "z": clock(actual.get(src))}
    # no date to anchor on: show what we have in both modes
    for k, v in (("std", std), ("etd", etd), ("sta", sta), ("eta", eta)):
        if not out[k]["lt"] and v:
            out[k] = {"lt": v, "z": v}
    return out


def leg_view(rec, airport_icao, ofp=None, release=None):
    """One leg for the header, flights list and schedule arc."""
    ofp = ofp or {}
    airports = ofp.get("airports") or {}
    o = airports.get("origin") or {}
    d = airports.get("destination") or {}
    actual = rec.get("actual_times") or {}
    std = rec.get("pairing_sched_out") or rec.get("sched_out") or ""
    sta = rec.get("pairing_sched_in") or rec.get("sched_in") or ""
    etd = rec.get("est_out") or std
    eta = rec.get("est_in") or sta
    delay = _num(rec.get("delay_minutes")) or 0
    status = (rec.get("flight_status") or rec.get("status") or "").upper()
    if actual.get("in"):
        pill = ("ARRIVED", "done")
    elif delay > 0:
        pill = (f"DELAYED +{delay}", "late")
    elif status in ("CANCELLED", "CNL"):
        pill = ("CANCELLED", "late")
    else:
        pill = ("ON TIME", "ok")
    general = ofp.get("general") or {}
    fuel = ofp.get("fuel") or {}
    return {
        "id": rec.get("id"),
        "flight": flight_label(rec),
        "operator": airline_icao(rec),
        "number": str(rec.get("flight_number") or ""),
        "seq": rec.get("seq") or "",
        "dep_date": rec.get("dep_date") or "",
        "origin": rec.get("origin") or "",
        "destination": rec.get("destination") or "",
        "origin_icao": o.get("icao") or airport_icao(rec.get("origin") or "") or rec.get("origin") or "",
        "destination_icao": d.get("icao") or airport_icao(rec.get("destination") or "") or rec.get("destination") or "",
        "origin_name": (o.get("name") or _airport(o.get("icao") or airport_icao(rec.get("origin") or "")).get("name") or "").upper(),
        "destination_name": (d.get("name") or _airport(d.get("icao") or airport_icao(rec.get("destination") or "")).get("name") or "").upper(),
        "origin_iata": o.get("iata") or _airport(o.get("icao") or airport_icao(rec.get("origin") or "")).get("iata") or "",
        "destination_iata": d.get("iata") or _airport(d.get("icao") or airport_icao(rec.get("destination") or "")).get("iata") or "",
        "dep_gate": rec.get("dep_gate") or o.get("gate") or "",
        "arr_gate": rec.get("arr_gate") or d.get("gate") or "",
        "tail": rec.get("tail_number") or (ofp.get("aircraft") or {}).get("reg") or "",
        "fleet": rec.get("fleet_type") or rec.get("pairing_fleet_type") or "",
        "std": std, "sta": sta, "etd": etd, "eta": eta,
        "tz": dual_times(rec, o.get("icao") or airport_icao(rec.get("origin") or ""),
                         d.get("icao") or airport_icao(rec.get("destination") or ""), std, sta, etd, eta, actual),
        "atd": clock(actual.get("out")), "ata": clock(actual.get("in")),
        "atot": clock(actual.get("off")), "aldt": clock(actual.get("on")),
        "oooi": {k: actual.get(k) or "" for k in ("out", "off", "on", "in")},
        "block": colon(rec.get("flight_time") or (ofp.get("times") or {}).get("est_block")),
        "fl": _fl(general.get("initial_altitude")),
        "distance": general.get("route_distance") or "",
        "max_plnd": fmt_num((revised_weights(ofp) or {}).get("ramp") or fuel.get("plan_ramp")),
        "pill": pill,
        "signed_in": bool(rec.get("signed_in")),
        "ffd": bool(rec.get("fit_for_duty")),
        "ffd_at": stamp(rec.get("ffd_signed_at")),
        "accepted_at": stamp(rec.get("eflightplan_signed_at")),
        "release": release,
        "units": "KG" if str(ofp.get("units") or "").lower().startswith("kg") else "LB",
    }


def _fl(altitude):
    n = _num(altitude)
    return str(n // 100) if n else ""


def release_view(cache, choice):
    """The leg's cached release, when it is in Aviobook's layout."""
    if not cache:
        return None
    payload = cache.payload or {}
    if tuple(payload.get("release_format") or ()) != tuple(choice):
        return None
    docs = [{"kind": k, "title": t, "code": c} for k, t, c in PACKET if payload.get(PACKET_FIELDS[k])]
    return {
        "number": (payload.get("aircraft_release") or {}).get("revision") or "",
        "generation": payload.get("generation", 0),
        "generated_at": cache.generated_at.strftime("%d %b %H:%MZ").upper() if cache.generated_at else "",
        "filename": payload.get("filename") or "",
        "docs": docs,
    }


def fuel_rows(ofp):
    f = ofp.get("fuel") or {}
    t = ofp.get("times") or {}
    rows = [
        ("ENROUTE", f.get("enroute_burn"), f.get("t_enroute")),
        ("CONT/HOLD", f.get("contingency"), f.get("t_contingency")),
        ("ALTERNATE", f.get("alternate_burn"), f.get("t_alternate")),
        ("RESERVE", f.get("reserve"), f.get("t_reserve")),
    ]
    if _num(f.get("etops")):
        rows.append(("ETOPS", f.get("etops"), f.get("t_etops")))
    rows.append(("DISPATCH ADD", f.get("extra"), f.get("t_extra")))
    rows.append(("BALLAST", f.get("ballast"), ""))
    rows += [
        ("MIN T/O", f.get("min_takeoff"), ""),
        ("TAXI", f.get("taxi_out"), f"({colon(f.get('t_taxi'))})" if f.get("t_taxi") else ""),
        ("PLND T/O", f.get("plan_takeoff"), ""),
        ("MAX PLND", f.get("plan_ramp"), t.get("est_block") or ""),
        ("ARR FUEL", f.get("plan_landing"), ""),
    ]
    return [{"label": l, "plnd": fmt_num(v), "time": colon(tm), "key": l == "MAX PLND"}
            for l, v, tm in rows if _num(v) is not None]


def _mins(t):
    t = str(t or "").replace(":", "").strip()
    return int(t[:-2] or 0) * 60 + int(t[-2:]) if t.isdigit() and len(t) >= 3 else 0


def _hm(m):
    return f"{m // 60:02d}:{m % 60:02d}" if m else ""


def jetplan_fuel_rows(ofp):
    """Fuel lines as the internally generated (JetPlan-format) release prints them."""
    f = ofp.get("fuel") or {}
    br = sum(_mins(f.get(k)) for k in ("t_enroute", "t_contingency", "t_reserve"))
    rows = [("BURN", f.get("enroute_burn"), colon(f.get("t_enroute"))),
            ("CONTNGNCY", f.get("contingency"), colon(f.get("t_contingency"))),
            ("ALTN", f.get("alternate_burn"), colon(f.get("t_alternate"))),
            ("RESERVE", f.get("reserve"), colon(f.get("t_reserve"))),
            ("BRAKE RLS", f.get("min_takeoff"), _hm(br)),
            ("EXTRA", f.get("extra") or 0, ""),
            ("TANKER", f.get("tanker") or 0, ""),
            ("TAXI FUEL", f.get("taxi_out"), colon(f.get("t_taxi"))),
            ("RAMP FUEL", f.get("plan_ramp"), "")]
    return [{"label": l, "plnd": fmt_num(v), "time": tm, "key": l == "RAMP FUEL"}
            for l, v, tm in rows if _num(v) is not None]


def jetplan_weight_rows(ofp):
    w = ofp.get("weights") or {}
    f = ofp.get("fuel") or {}
    zfw, ramp = _num(w.get("zero_fuel")), _num(f.get("plan_ramp"))
    txwt = w.get("ramp") or (zfw + ramp if zfw is not None and ramp is not None else None)
    rows = [("TXWT", txwt, ""), ("SOW", w.get("oew"), ""), ("PYLD", w.get("payload"), ""),
            ("ZFW", w.get("zero_fuel"), w.get("max_zfw")), ("FOB", f.get("plan_ramp"), w.get("max_fw")),
            ("TOW", w.get("takeoff"), w.get("max_tow_struct") or w.get("max_tow")), ("BURN", f.get("enroute_burn"), ""),
            ("LGW", w.get("landing"), w.get("max_ldw"))]
    return [{"label": l, "plnd": fmt_num(v), "max": fmt_num(m)} for l, v, m in rows if _num(v) is not None]


def weight_rows(ofp):
    w = ofp.get("weights") or {}
    f = ofp.get("fuel") or {}
    rows = [("OEW", w.get("oew"), ""), ("PYLD", w.get("payload"), ""),
            ("ZFW", w.get("zero_fuel"), w.get("max_zfw")), ("MAX PLND", f.get("plan_ramp"), w.get("max_fw")),
            ("TOW", w.get("takeoff"), w.get("max_tow")),
            ("LGW", w.get("landing"), w.get("max_ldw"))]
    return [{"label": l, "plnd": fmt_num(v), "max": fmt_num(m)} for l, v, m in rows if _num(v) is not None]


def revised_weights(ofp):
    """Baseline after the crew's RVSD entries (ramp fuel, ZFW, payload).

    Payload and ZFW move together through SOW; everything downstream (TXWT, TOW,
    LGW, landing fuel) follows. Returns None when nothing has been revised."""
    rev = ofp.get("revised") or {}
    if not any(_num(rev.get(k)) is not None for k in ("ramp", "zfw", "payload")):
        return None
    w = ofp.get("weights") or {}
    f = ofp.get("fuel") or {}
    sow, zfw0, pyld0 = _num(w.get("oew")), _num(w.get("zero_fuel")), _num(w.get("payload"))
    ramp0 = _num(f.get("plan_ramp"))
    taxi, burn = _num(f.get("taxi_out")) or 0, _num(f.get("enroute_burn")) or 0
    ramp = _num(rev.get("ramp")) if _num(rev.get("ramp")) is not None else ramp0
    zfw, pyld = _num(rev.get("zfw")), _num(rev.get("payload"))
    if zfw is not None and pyld is None:
        pyld = zfw - sow if sow is not None else pyld0
    elif pyld is not None and zfw is None:
        zfw = sow + pyld if sow is not None else zfw0
    elif zfw is None:
        zfw, pyld = zfw0, pyld0
    out = {"ramp": ramp, "zfw": zfw, "payload": pyld, "sow": sow,
           "fuel_delta": (ramp - ramp0) if ramp is not None and ramp0 is not None else 0,
           "zfw_delta": (zfw - zfw0) if zfw is not None and zfw0 is not None else 0,
           "entered": {k: _num(rev.get(k)) for k in ("ramp", "zfw", "payload")}}
    if zfw is not None and ramp is not None:
        out.update(txwt=zfw + ramp, tow=zfw + ramp - taxi, lgw=zfw + ramp - taxi - burn)
    out["takeoff_fuel"] = ramp - taxi if ramp is not None else None
    landing = _num(f.get("plan_landing"))
    out["landing_fuel"] = landing + out["fuel_delta"] if landing is not None else None
    return out


def add_revised(rows, ofp, kind):
    """RVSD column values for the fuel or weight rows, and which rows take an entry."""
    r = revised_weights(ofp) or {}
    f = ofp.get("fuel") or {}
    d = r.get("fuel_delta") or 0
    plus = lambda v: _num(v) + d if _num(v) is not None else None
    if kind == "fuel":
        table = {"RAMP FUEL": ("ramp", r.get("ramp")), "MAX PLND": ("ramp", r.get("ramp")),
                 "PLND T/O": (None, r.get("takeoff_fuel")), "ARR FUEL": (None, r.get("landing_fuel")),
                 "EXTRA": (None, plus(f.get("extra") or 0)), "DISPATCH ADD": (None, plus(f.get("extra")))}
    else:
        table = {"PYLD": ("payload", r.get("payload")), "ZFW": ("zfw", r.get("zfw")),
                 "FOB": (None, r.get("ramp")), "MAX PLND": (None, r.get("ramp")),
                 "TXWT": (None, r.get("txwt")), "TOW": (None, r.get("tow")), "LGW": (None, r.get("lgw"))}
    for row in rows:
        edit, value = table.get(row["label"], (None, None))
        row["edit"] = edit
        row["rvsd"] = fmt_num(value) if r else ""
        row["rvsd_n"] = value if r else None
        row["entered"] = bool(edit and (r.get("entered") or {}).get(edit) is not None)
    return rows


def navlog_plan_key(ofp):
    """Identify the ordered fixes and calculations that the actuals describe."""
    import hashlib
    import json
    fixes = ofp.get("fixes") or (ofp.get("navlog") or {}).get("fixes") or []
    if ofp.get("fixes"):
        fixes = [{key: value for key, value in fix.items() if key not in _FIX_DETAIL_FIELDS} for fix in fixes]
    payload = json.dumps(fixes, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def navlog_rows(ofp):
    if ofp.get("fixes"):
        return _full_navlog(ofp["fixes"])
    nav = ofp.get("navlog") or {}
    ramp = _num(nav.get("plan_ramp")) or 0
    rows, fir = [], None
    for fix in nav.get("fixes") or []:
        if fix.get("fir") and fix.get("fir") != fir:
            if fir is not None:
                rows.append({"fir": f"({fix['fir']}) {(fix.get('fir_name') or '').upper()}".strip()})
            fir = fix.get("fir")
        alt = _num(fix.get("altitude"))
        used = _num(fix.get("cum_fuel_used")) or 0
        rows.append({
            "ident": fix.get("ident") or "", "airway": fix.get("airway") or "",
            "mora": fix.get("mora") and str((_num(fix.get("mora")) or 0) // 100) or "",
            "fl": str(alt // 100) if alt else "",
            "et": fix.get("et_hhmm") or "", "fob": fmt_num(ramp - used) if ramp else "",
            "detail": [("AWY", fix.get("airway")), ("MH", fix.get("heading_mag")),
                       ("TC", fix.get("track_true")), ("MC", fix.get("mag_course") or fix.get("track_mag")),
                       ("DIST", fix.get("dist")), ("DTG", fix.get("dist_to_go")),
                       ("IAS/TAS", fix.get("ind_true")), ("MACH", fix.get("mach")),
                       ("WIND", fix.get("wind")), ("TEMP", fix.get("temperature")),
                       ("SEGF", fix.get("seg_fuel")), ("SEGT", hhmm(fix.get("seg_time")))],
        })
    return rows


_FIX_FIELDS = ("ident", "via_airway", "altitude_feet", "distance", "time_total", "time_leg",
               "fuel_plan_onboard", "fuel_totalused", "heading_mag", "track_true", "track_mag",
               "wind_dir", "wind_spd", "ind_airspeed", "true_airspeed", "groundspeed", "mach",
               "oat", "fir", "fir_name", "grid_mora", "mora", "fuel_leg")

_FIX_DETAIL_FIELDS = ("dist_to_go", "distance_to_go", "pos_lat", "pos_long", "tropopause_feet")


def fixes_from_xml(root):
    """Every navlog fix, departure to destination, as plain dicts."""
    return [{k: (fix.findtext(k) or "").strip() for k in _FIX_FIELDS + _FIX_DETAIL_FIELDS}
            for fix in root.findall("navlog/fix")]


def _full_navlog(fixes):
    rows, fir = [], None
    for fix in fixes:
        if fix.get("fir") and fix["fir"] != fir:
            if fir is not None:
                rows.append({"fir": f"({fix['fir']}) {(fix.get('fir_name') or '').upper()}".strip()})
            fir = fix["fir"]
        alt = _num(fix.get("altitude_feet"))
        mora = _num(fix.get("grid_mora") or fix.get("mora"))
        mach = fix.get("mach") or ""
        try:
            mach = f"{float(mach):.2f}" if mach else ""
        except ValueError:
            pass
        wind = f"{fix.get('wind_dir')}/{fix.get('wind_spd')}" if fix.get("wind_dir") else ""
        rows.append({
            "ident": fix.get("ident") or "", "airway": fix.get("via_airway") or "",
            "mora": str(mora // 100) if mora else "",
            "fl": str(alt // 100) if alt else "",
            "et": hhmm(fix.get("time_total")), "fob": fmt_num(fix.get("fuel_plan_onboard")),
            "detail": [("AWY", fix.get("via_airway")), ("MH", fix.get("heading_mag")),
                       ("TC", fix.get("track_true")), ("MC", fix.get("track_mag")),
                       ("DIST", fix.get("distance")), ("TAS", fix.get("true_airspeed")),
                       ("GS", fix.get("groundspeed")), ("MACH", mach), ("WIND", wind),
                       ("DTG", fix.get("dist_to_go") or fix.get("distance_to_go")),
                       ("LAT", fix.get("pos_lat")), ("LONG", fix.get("pos_long")),
                       ("TRP", fix.get("tropopause_feet")),
                       ("TEMP", fix.get("oat")), ("SEGF", fmt_num(fix.get("fuel_leg"))),
                       ("SEGT", hhmm(fix.get("time_leg")))],
        })
    return rows


def _minutes(value):
    hours, sep, minutes = colon(value).partition(":")
    if sep and hours.isdecimal() and len(hours) <= 3 and minutes.isdecimal() and len(minutes) == 2:
        if int(minutes) < 60:
            return int(hours) * 60 + int(minutes)
    return None


def _utc_minutes(value):
    minutes = _minutes(value)
    return minutes if minutes is not None and minutes < 1440 else None


def _utc_label(minutes):
    return "" if minutes is None else f"{(minutes // 60) % 24:02d}:{minutes % 60:02d}"


def navlog_progress(ofp, actual_takeoff=""):
    """Project the route using planned segment times and fuel burn."""
    rows = navlog_rows(ofp)
    fixes = [(index, row) for index, row in enumerate(rows) if not row.get("fir")]
    entries = ofp.get("navlog_actuals") or {}
    times = ofp.get("times") or {}
    takeoff = _num(times.get("sched_off_ts"))
    planned_off = takeoff // 60 % 1440 if takeoff and takeoff > 0 else None
    time_anchor = (0, _utc_minutes(actual_takeoff))
    next_time = fuel_delta = None
    baseline = revised_weights(ofp)
    shift = (baseline or {}).get("fuel_delta") or 0
    if shift:  # revised ramp fuel is the new planned baseline
        for _, row in fixes:
            if _num(row.get("fob")) is not None:
                row["fob"] = fmt_num(_num(row["fob"]) + shift)

    for position, (index, row) in enumerate(fixes):
        entry = entries.get(str(index)) or {}
        elapsed = _minutes(row["et"])
        planned_utc = planned_off + elapsed if planned_off is not None and elapsed is not None else None
        actual_utc = _utc_minutes(entry.get("utc"))
        anchor_elapsed, anchor_utc = time_anchor
        estimate = next_time
        if estimate is None and anchor_utc is not None and elapsed is not None:
            estimate = anchor_utc + elapsed - anchor_elapsed
        crossing = actual_utc if actual_utc is not None else estimate
        if elapsed is not None and (actual_utc is not None or next_time is not None):
            time_anchor = (elapsed, crossing)
        next_time = _utc_minutes(entry.get("next_utc"))

        planned_fuel = _num(row["fob"])
        actual_fuel = _num(entry.get("fuel"))
        if actual_fuel is not None and planned_fuel is not None:
            fuel_delta = actual_fuel - planned_fuel
        estimated_fuel = None
        if planned_fuel is not None and fuel_delta is not None:
            projected_fuel = planned_fuel + fuel_delta
            if projected_fuel >= 0:
                estimated_fuel = projected_fuel

        next_row = fixes[position + 1][1] if position + 1 < len(fixes) else None
        row.update(
            entry=entry, planned_utc=_utc_label(planned_utc),
            next_ident=next_row["ident"] if next_row else "",
            crossing=_utc_label(crossing), crossing_estimate=actual_utc is None,
            time_delta=(crossing - planned_utc + 720) % 1440 - 720
            if crossing is not None and planned_utc is not None else None,
            fuel_reading=fmt_num(actual_fuel if actual_fuel is not None else estimated_fuel),
            fuel_estimate=actual_fuel is None,
            fuel_delta=fuel_delta if planned_fuel is not None and (actual_fuel is not None or estimated_fuel is not None) else None,
        )

    flight_minutes = _minutes(times.get("est_time_enroute"))
    anchor_elapsed, anchor_utc = time_anchor
    landing_time = None
    if anchor_utc is not None and flight_minutes is not None and flight_minutes >= anchor_elapsed:
        landing_time = anchor_utc + flight_minutes - anchor_elapsed
    planned_landing_fuel = _num((ofp.get("fuel") or {}).get("plan_landing"))
    if planned_landing_fuel is not None:
        planned_landing_fuel += shift
    landing_weight = _num((ofp.get("weights") or {}).get("landing"))
    if landing_weight is not None and baseline:
        landing_weight += baseline["zfw_delta"] + shift
    landing_fuel = None
    if fuel_delta is not None and planned_landing_fuel is not None:
        landing_fuel = planned_landing_fuel + fuel_delta
    raw_landing_fuel, raw_landing_time = landing_fuel, landing_time
    if landing_fuel is None or landing_fuel < 0:
        landing_fuel = landing_weight = None
    elif landing_weight is not None:
        landing_weight = max(landing_weight + fuel_delta, 0) or None
    return {
        "rows": rows, "landing_time": _utc_label(landing_time),
        "landing_fuel": fmt_num(landing_fuel), "landing_weight": fmt_num(landing_weight),
        "landing_fuel_n": raw_landing_fuel, "landing_time_n": raw_landing_time,
        "landing_weight_n": landing_weight,
    }


def navlog_validations(ofp, progress, sta=None):
    """AvioBook navlog checks against the estimated landing fuel, weight and time."""
    f, w = ofp.get("fuel") or {}, ofp.get("weights") or {}
    fuel = progress.get("landing_fuel_n")
    cont, altn, resv = (_num(f.get(k)) or 0 for k in ("contingency", "alternate_burn", "reserve"))
    out = []
    if fuel is not None:
        if fuel < 0:
            out.append("INSUFFICIENT FUEL")
        elif fuel < resv:
            out.append("EST LDG FUEL BELOW FRES FUEL")
        elif fuel < altn + resv:
            out.append("EST LDG FUEL BELOW MIN DIVERSION FUEL AT DEST")
        elif fuel < cont + altn + resv:
            out.append("USING CONT FUEL")
    eta, sched = progress.get("landing_time_n"), _minutes(sta) if sta else None
    if eta is not None and sched is not None:
        late = (eta - sched + 720) % 1440 - 720
        if late > 0:
            out.append(f"DELAY UPON LANDING EST {late // 60:02d}:{late % 60:02d}")
    mlw = _num(w.get("max_ldw"))
    heavy = progress.get("landing_weight_n") is not None and mlw is not None and progress["landing_weight_n"] > mlw
    return {"messages": out, "heavy": heavy}


def preflight_reference(ofp, leg):
    """The OFP header block, laid out the way the printed plan reads."""
    g = ofp.get("general") or {}
    f = ofp.get("fuel") or {}
    w = ofp.get("weights") or {}
    r = ofp.get("route") or {}
    ap = ofp.get("airports") or {}
    o, d = ap.get("origin") or {}, ap.get("destination") or {}
    alts = ofp.get("alternate") or []
    rel = leg.get("release") or {}

    def stn(a, fallback):
        icao = a.get("icao") or fallback
        return f"{icao}/{a['iata']}" if a.get("iata") else icao

    def elev(a):
        return f"({a['elevation']}')" if a.get("elevation") else ""

    def col(*cells, widths=(26, 28)):
        out = ""
        for i, c in enumerate(cells):
            out += c.ljust(widths[i]) if i < len(widths) and i < len(cells) - 1 else c
        return out.rstrip()

    wind = f"{g.get('avg_wind_dir') or ''}/{g.get('avg_wind_spd') or ''}".strip("/")
    lines = [
        col(f"IFR OFP - {rel.get('number') or rel.get('generation') or 1}", "", f"PLAN# {g.get('plan_number') or ''}"),
        "",
        col(f"DEPART: {leg.get('std') or ''}", f"STE/ETE: {colon(g.get('ste'))}/{colon(g.get('ete'))}", f"ARRIVE: {leg.get('sta') or ''}"),
        col(stn(o, leg.get("origin_icao")), f"FL{leg.get('fl') or ''}", stn(d, leg.get("destination_icao"))),
        col(elev(o), f"COST INDEX: {g.get('cost_index') or ''}", elev(d)),
        "",
        col(f"  TOW: {fmt_num(w.get('takeoff'))}", f"MINIMUM TAKEOFF {fmt_num(f.get('min_takeoff'))}", f"WIND: {wind}"),
        col(f"  ZFW: {fmt_num(w.get('zero_fuel'))}", f"PLAN ARR FUEL   {fmt_num(f.get('plan_landing'))}", f"TEMP/DEV: {g.get('avg_temp_dev') or ''}"),
        "",
    ]
    names = [a for a in alts if a.get("icao")]
    if names:
        lines.append(col(*[f"ALTN {i + 1}: {a['icao']}" for i, a in enumerate(names[:3])]))
        lines.append(col(*[f"  FUEL: {fmt_num(a.get('burn'))}" for a in names[:3]]))
        lines.append("")
    lines += ["ROUTE:", f"{stn(o, leg.get('origin_icao'))} {r.get('route') or ''} {stn(d, leg.get('destination_icao'))}".replace("  ", " "), ""]
    if g.get("remarks") or g.get("dx_rmk"):
        lines += ["REMARKS:", g.get("remarks") or g.get("dx_rmk"), ""]
    if g.get("mel_cdl"):
        lines += ["MEL/CDL:", g.get("mel_cdl")]
    return "\n".join(lines).rstrip()


# --- airports -------------------------------------------------------------

def stations_from_xml(root):
    """DEP / DEST / alternates with weather, ATIS and NOTAMs, from the SimBrief XML."""
    from aviobook.render import _render_notam_html
    out = []

    def one(node, role):
        if node is None:
            return
        t = lambda *tags: next(((node.findtext(x) or "").strip() for x in tags if (node.findtext(x) or "").strip()), "")
        icao = t("icao_code", "icao").upper()
        if not icao:
            return
        atis = {}
        for a in node.findall("atis"):
            msg = (a.findtext("message") or a.text or "").strip()
            kind = "ARR" if "ARR" in (a.findtext("type") or "").upper() else "DEP"
            if msg and kind not in atis:
                atis[kind] = msg
        notams = []
        for n in node.findall("notam"):
            try:
                html, expired = _render_notam_html(n)
            except Exception:
                continue
            if not expired:
                notams.append(html)
        out.append({"role": role, "icao": icao, "iata": t("iata_code", "iata").upper(), "name": t("name"),
                    "elevation": t("elevation"), "metar": t("metar"), "taf": t("taf"),
                    "category": t("metar_category").upper(), "plan_rwy": t("plan_rwy"),
                    "trans_alt": t("trans_alt"), "trans_level": t("trans_level"),
                    "atis": atis, "notams": notams})

    one(root.find("origin"), "DEP")
    one(root.find("destination"), "DEST")
    one(root.find("takeoff_altn"), "T/O ALTN")
    for a in root.findall("alternate"):
        one(a, "ALTN")
    for a in root.findall("enroute_altn"):
        one(a, "ERA")
    return out


def _metar_parts(metar):
    import re
    m = (metar or "").upper()
    wind = re.search(r"\b(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT\b", m)
    temp = re.search(r"\b(M?\d{2})/(M?\d{2})?\b", m)
    layers = re.findall(r"\b(FEW|SCT|BKN|OVC|VV)(\d{3})", m)
    vis = re.search(r"\b(\d+(?:/\d+)?|\d+ \d/\d)SM\b", m)
    meters = re.search(r"\s(\d{4})\s", f" {m} ")
    return wind, temp, layers, vis, meters, ("CAVOK" in m or "SKC" in m or "CLR" in m or "NCD" in m)


def metar_summary(metar):
    """Temperature, first cloud layer, wind and flight category from a METAR."""
    if not metar:
        return {}
    wind, temp, layers, vis, meters, clear = _metar_parts(metar)
    out = {}
    if temp:
        c = int(temp.group(1).replace("M", "-"))
        out["temp_c"], out["temp_f"] = c, round(c * 9 / 5 + 32)
    if layers:
        cov, h = layers[0]
        out["cloud"], out["cloud_ft"] = cov, int(h) * 100
    elif clear:
        out["cloud"] = "CLR"
    if wind:
        d, s, gst = wind.groups()
        out["wind"] = f"{d}/{int(s)}" + (f"G{int(gst)}" if gst else "")
    ceiling = min([int(h) * 100 for c, h in layers if c in ("BKN", "OVC", "VV")] or [99999])
    sm = None
    if vis:
        v = vis.group(1)
        try:
            if " " in v:
                w, fr = v.split(" ")
                a, b = fr.split("/")
                sm = int(w) + int(a) / int(b)
            elif "/" in v:
                a, b = v.split("/")
                sm = int(a) / int(b)
            else:
                sm = float(v)
        except (ValueError, ZeroDivisionError):
            sm = None
    elif meters:
        sm = int(meters.group(1)) / 1609
    elif clear:
        sm = 10
    if sm is not None or ceiling < 99999:
        sm = 10 if sm is None else sm
        out["category"] = ("LIFR" if ceiling < 500 or sm < 1 else "IFR" if ceiling < 1000 or sm < 3
                           else "MVFR" if ceiling <= 3000 or sm <= 5 else "VFR")
    return out


def sun_times(lat, lon, day, tz):
    """Local sunrise and sunset (NOAA approximation), as HH:MM."""
    import math
    from datetime import datetime, timedelta, timezone
    n = day.timetuple().tm_yday
    out = []
    for rising in (True, False):
        lng_hour = lon / 15
        t = n + ((6 if rising else 18) - lng_hour) / 24
        m = 0.9856 * t - 3.289
        l = (m + 1.916 * math.sin(math.radians(m)) + 0.020 * math.sin(math.radians(2 * m)) + 282.634) % 360
        ra = math.degrees(math.atan(0.91764 * math.tan(math.radians(l)))) % 360
        ra = (ra + (math.floor(l / 90) * 90 - math.floor(ra / 90) * 90)) / 15
        sin_dec = 0.39782 * math.sin(math.radians(l))
        cos_dec = math.cos(math.asin(sin_dec))
        cos_h = (math.cos(math.radians(90.833)) - sin_dec * math.sin(math.radians(lat))) / (cos_dec * math.cos(math.radians(lat)))
        if not -1 <= cos_h <= 1:
            out.append("-")
            continue
        h = (360 - math.degrees(math.acos(cos_h)) if rising else math.degrees(math.acos(cos_h))) / 15
        ut = (h + ra - 0.06571 * t - 6.622 - lng_hour) % 24
        dt = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(hours=ut)
        out.append(dt.astimezone(tz).strftime("%H:%M"))
    return out


def airport_view(st):
    """Everything the airports screen shows for one station."""
    from datetime import datetime, timezone
    from zoneinfo import ZoneInfo
    ref = _airport(st.get("icao"))
    elev = st.get("elevation") or ref.get("elevation")
    view = dict(st)
    view["iata"] = st.get("iata") or ref.get("iata") or ""
    view["name"] = (ref.get("name") or st.get("name") or "").upper()
    place = [ref.get("name"), ref.get("city"), ref.get("subd"), ref.get("country")]
    view["place"] = ", ".join(p for p in place if p).upper() or view["name"]
    view["elevation_ft"] = f"{round(float(elev))} ft" if elev not in (None, "") else ""
    view["wx"] = metar_summary(st.get("metar"))
    view["category"] = st.get("category") or view["wx"].get("category") or ""
    view["local_time"] = view["sunrise"] = view["sunset"] = ""
    if ref.get("tz"):
        try:
            tz = ZoneInfo(ref["tz"])
            now = datetime.now(timezone.utc).astimezone(tz)
            off = now.utcoffset().total_seconds() / 3600
            view["local_time"] = f"{now:%H:%M} (GMT{'+' if off >= 0 else '-'}{abs(off):g})"
            if ref.get("lat") is not None:
                view["sunrise"], view["sunset"] = sun_times(ref["lat"], ref["lon"], now.date(), tz)
        except Exception:
            pass
    return view


def flight_stations(ofp):
    """Stations from a stored OFP; older OFPs (no stations) fall back to the airport codes."""
    if ofp.get("stations"):
        return ofp["stations"]
    ap = ofp.get("airports") or {}
    out = []
    for key, role in (("origin", "DEP"), ("destination", "DEST")):
        a = ap.get(key) or {}
        if a.get("icao"):
            out.append({"role": role, "icao": a["icao"].upper(), "iata": a.get("iata", ""), "name": a.get("name", ""),
                        "elevation": a.get("elevation", ""), "plan_rwy": a.get("gate", "")})
    alts = ap.get("alternate") or []
    for icao in (alts if isinstance(alts, list) else [alts]):
        if icao:
            out.append({"role": "ALTN", "icao": str(icao).upper()})
    return out


def simbrief_prefill(rec, airport_icao, simbrief_user=""):
    """What we already know about a leg, for SimBrief's dispatch page."""
    import sys
    rec = rec or {}
    srv = sys.modules.get("server") or sys.modules.get("__main__")
    decode = getattr(srv, "_fleet_type_icao", None) or (lambda c: (c or "").strip().upper())
    orig = airport_icao(rec.get("origin") or "") or rec.get("origin") or ""
    dest = airport_icao(rec.get("destination") or "") or rec.get("destination") or ""
    iso = ""
    try:
        from datetime import datetime as _dt
        iso = _dt.strptime(rec.get("dep_date") or "", "%m/%d/%y").strftime("%Y-%m-%d")
    except ValueError:
        pass
    clock = rec.get("est_out") or rec.get("sched_out") or rec.get("pairing_sched_out") or ""
    if len(clock) == 4 and clock.isdigit():
        clock = clock[:2] + ":" + clock[2:]
    number = str(rec.get("flight_number") or "").strip().upper()
    iata_map = getattr(srv, "_IATA_TO_ICAO", {}) or {}
    iata = (rec.get("airline_iata") or "").strip().upper()
    airline = (rec.get("airline_icao") or "").strip().upper() or iata_map.get(iata, "")
    lead = re.match(r"([A-Z]{3})(?=\d)", number)
    if not airline and lead:
        airline = lead.group(1)
    if not airline and len(iata) == 3:
        airline = iata
    if airline and number.startswith(airline):
        number = number[len(airline):]
    elif iata and number.startswith(iata):
        number = number[len(iata):]
    return {
        "user": simbrief_user, "orig": orig, "dest": dest,
        "type": decode(rec.get("fleet_type") or rec.get("equipment_type") or rec.get("pairing_fleet_type") or ""),
        "route": " ".join(str(rec.get("route") or "").split()),
        "airline": airline, "fltnum": number.split("-")[0], "date": iso, "time": clock[:5],
        "reg": (rec.get("tail_number") or "").upper(),
        "tz": _airport(orig).get("tz") or "",
    }


# --- live weather ---------------------------------------------------------

_WX_URL = "https://aviationweather.gov/api/data/{kind}"
_WX_CACHE = {}
_WX_TTL = 300


def live_wx(icaos, timeout=4):
    """Current METAR/TAF per ICAO from aviationweather.gov, cached 5 min. Empty on failure."""
    import time
    import requests
    want = sorted({(i or "").upper() for i in icaos if i})
    if not want:
        return {}
    now = time.time()
    out, missing = {}, []
    for i in want:
        hit = _WX_CACHE.get(i)
        if hit and now - hit[0] < _WX_TTL:
            out[i] = hit[1]
        else:
            missing.append(i)
    if missing:
        got = {i: {} for i in missing}
        for kind, raw in (("metar", "rawOb"), ("taf", "rawTAF")):
            try:
                r = requests.get(_WX_URL.format(kind=kind), params={"ids": ",".join(missing), "format": "json"},
                                 timeout=timeout, headers={"User-Agent": "aviobook-efb"})
                r.raise_for_status()
                rows = r.json() if r.text.strip() else []
            except Exception:
                continue
            for row in rows or []:
                i = (row.get("icaoId") or "").upper()
                if i in got and row.get(raw) and kind not in got[i]:
                    got[i][kind] = row[raw].strip()
                    if kind == "metar":
                        t = row.get("obsTime")
                        try:
                            got[i]["obs"] = datetime.utcfromtimestamp(int(t)).strftime("%d%H%MZ")
                        except (TypeError, ValueError):
                            pass
        for i, v in got.items():
            if v:
                _WX_CACHE[i] = (now, v)
                out[i] = v
    return out


def with_live_wx(stations):
    """Stations with live METAR/TAF swapped in where available (OFP copy kept otherwise)."""
    live = live_wx([s.get("icao") for s in stations])
    out = []
    for s in stations:
        w = live.get((s.get("icao") or "").upper())
        if w:
            s = dict(s)
            if w.get("metar"):
                s["metar"], s["category"], s["wx_obs"] = w["metar"], "", w.get("obs", "")
            if w.get("taf"):
                s["taf"] = w["taf"]
            s["wx_live"] = True
        out.append(s)
    return out


# Optional Preflight widgets behind the + tile: key -> (label, icon). "{o}"/"{d}" = origin/destination ICAO.
WIDGETS = {
    "brief": ("Briefing<br>cards", "briefing"),
    "wx_o": ("{o}<br>weather", "atis"),
    "tod": ("Takeoff<br>data", "scale"),
    "ofp": ("OFP", "ofp"),
    "oooi": ("OOOI<br>times", "clock"),
    "calc": ("Calculator", "calc"),
    "datis_o": ("{o}<br>D-ATIS", "atis"),
    "datis_d": ("{d}<br>D-ATIS", "atis"),
    "wx_d": ("{d}<br>weather", "atis"),
    "conv": ("Unit<br>converter", "conv"),
    "xwind": ("Crosswind", "wind"),
    "wb": ("Weight &amp;<br>balance", "scale"),
    "navlog": ("Navlog", "route"),
    "airport_d": ("{d}<br>airport", "pin"),
    "duty": ("Duty<br>clock", "clock"),
}

# Tiles every pilot starts with; saved lists carry "_v2" once they include these.
DEFAULT_WIDGETS = ["brief", "wx_o", "tod", "ofp", "oooi"]


def pilot_widgets(saved):
    """The pilot's Preflight tiles in order; lists saved before the defaults became removable get them prepended."""
    saved = list(saved or [])
    if "_v2" not in saved:
        saved = DEFAULT_WIDGETS + [k for k in saved if k not in DEFAULT_WIDGETS]
    return [k for k in saved if k in WIDGETS]


# 14 CFR 117 Table B: max flight duty period (hours) by scheduled report hour
# (acclimated, local) and number of flight segments 1..7+.
_FDP_TABLE_B = [
    ((0, 4), (9, 9, 9, 9, 9, 9, 9)),
    ((4, 5), (10, 10, 10, 10, 9, 9, 9)),
    ((5, 6), (12, 12, 12, 12, 11.5, 11, 10.5)),
    ((6, 7), (13, 13, 12, 12, 11.5, 11, 10.5)),
    ((7, 12), (14, 14, 13, 13, 12.5, 12, 11.5)),
    ((12, 13), (13, 13, 13, 13, 12.5, 12, 11.5)),
    ((13, 17), (12, 12, 12, 12, 11.5, 11, 10.5)),
    ((17, 22), (12, 12, 11, 11, 10, 9, 9)),
    ((22, 23), (11, 11, 10, 10, 9, 9, 9)),
    ((23, 24), (10, 10, 10, 9, 9, 9, 9)),
]


def fdp_limit(report_hour, segments):
    """Max FDP in hours from Part 117 Table B."""
    for (a, b), row in _FDP_TABLE_B:
        if a <= report_hour < b:
            return row[min(max(segments, 1), 7) - 1]
    return 9


def duty_clock(day, report, origin_icao, segments, release=None, release_icao=None):
    """Report, FDP limit and scheduled release as UTC instants for the duty clock widget."""
    from datetime import timedelta, timezone
    if not day or not report or len(str(report).replace(":", "")) < 4:
        return None
    try:
        r = str(report).replace(":", "")
        rep = datetime(day.year, day.month, day.day, int(r[:2]), int(r[2:4]), tzinfo=_tz(origin_icao))
    except ValueError:
        return None
    hours = fdp_limit(rep.hour, segments)
    end = rep + timedelta(hours=hours)
    out = {"report": rep.astimezone(timezone.utc).isoformat(), "end": end.astimezone(timezone.utc).isoformat(),
           "report_lt": rep.strftime("%H:%M"), "end_lt": end.strftime("%H:%M"), "station": origin_icao,
           "max": f"{int(hours)}:{int(round((hours % 1) * 60)):02d}", "segments": segments}
    if release and len(str(release).replace(":", "")) >= 4:
        try:
            q = str(release).replace(":", "")
            rls = datetime(day.year, day.month, day.day, int(q[:2]), int(q[2:4]), tzinfo=_tz(release_icao or origin_icao))
            while rls < rep:
                rls += timedelta(days=1)
            out["release"] = rls.astimezone(timezone.utc).isoformat()
        except ValueError:
            pass
    return out

_DATIS_CACHE = {}
_DATIS_URL = "https://datis.clowd.io/api/{icao}"


def datis(icao, timeout=4):
    """Digital ATIS for a US airport from datis.clowd.io, cached 2 min: [{'type','code','text'}]. Empty on failure."""
    import time
    import requests
    icao = (icao or "").upper()
    hit = _DATIS_CACHE.get(icao)
    if hit and time.time() - hit[0] < 120:
        return hit[1]
    try:
        r = requests.get(_DATIS_URL.format(icao=icao), timeout=timeout, headers={"User-Agent": "aviobook-efb"})
        r.raise_for_status()
        rows = r.json()
    except Exception:
        return []
    if not isinstance(rows, list):
        return []
    out = [{"type": (x.get("type") or "combined").upper(), "code": x.get("code") or "", "text": x.get("datis") or ""}
           for x in rows if isinstance(x, dict) and x.get("datis")]
    _DATIS_CACHE[icao] = (time.time(), out)
    return out
