"""
FOS backend — same shape as Avio's server.py:
  - in-memory _store (current + archive + next_id), no DB, resets on restart
  - POST /generate builds a record and stashes it as current + archive
  - GET /fos/<id> renders it
  - dedupe on repeat generate, same as Avio's OFP archive logic

Difference from Avio: instead of pulling a SimBrief OFP, /generate takes an
already-merged "leg" — pairing-level fields (SEQ, crew, hotel/limo) from your
crew pairing builder + leg-level fields (times, tail, gate) from a SimBrief OFP.
Where that merge happens is up to you — paste it, curl it, or wire
Aviobook.fetch_xml_from_api() + your pairing builder's export in ahead of the
call to /generate. See build_leg_from_sources() below for the seam.
"""

import base64
import hashlib
import copy
import csv
import html
import io
import json
import logging
import os
import re
import time
import uuid
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import airportsdata
import requests
from flask import Flask, request, jsonify, Response, redirect, url_for, send_from_directory, send_file, g
from flask_login import LoginManager, current_user, login_user, logout_user
from string import Template
import aeroapi
import delay_codes
import fleet_catalog
from cg_fleets import build_load_packet as _cci_load_packet
import pairing_edit
import pairing_engine
import turn_times
import pbs_build
import schedule_source
from flask import has_app_context
import pbs_format
import pbs_parser
from eqp_codes import scheduling_eqp
from nac_qualifications import can_cover, position
import release_engine
from dispatch_tps_override import (OverrideError, parse_many as parse_many_dispatch_tps_overrides,
                                   parse as parse_dispatch_tps_override)
from fos_pages import AIRLINE_IATA, cci_roster
from models import (
    db, User, Leg, PbsImport, PairingPack, SignatureLog, ReleaseCache, TripCheckIn,
    Document, DocumentAck, Message, ScheduleWorkbook, AvioFlight,
)
import simbrief_ofp
import loadplan_engine
from security import init_security, safe_login_destination

# ICAO -> IANA timezone name (e.g. "America/Phoenix"), used to convert a PBS
# leg's bare local departure time to zulu before sending it to SimBrief — a
# small bundled dataset (~1MB), safe to load eagerly unlike the OurAirports
# CSV lookup below.
_AIRPORT_TZ = airportsdata.load("ICAO")

# PBS's "OPERATOR / FLEET" line carries the two-letter IATA code; SimBrief's
# generate-flight-plan form wants the three-letter ICAO code instead. Reuse
# fos_pages' ICAO->IATA map (the release pages' source of truth) rather than
# keeping a second, driftable copy here.
_IATA_TO_ICAO = {iata: icao for icao, iata in AIRLINE_IATA.items()}


def _display_airline_iata(code):
    """Two-letter carrier designator for pilot-facing flight labels.

    PBS stores the pack operator as an ICAO-style three-letter code even
    though the field inherited the name ``airline_iata``. MobileCCI's leg
    tabs use the public two-letter IATA designator instead.
    """
    code = (code or "").strip().upper()
    return AIRLINE_IATA.get(code, code)


def _fleet_operator_code(record):
    """Resolve a roster operator without confusing IATA and ICAO labels."""
    for raw in (record.get("airline_icao"), record.get("airline_iata")):
        code = (raw or "").strip().upper()
        if code in fleet_catalog.SUPPORTED_OPERATORS:
            return code
        mapped = _IATA_TO_ICAO.get(code, code)
        if mapped in fleet_catalog.SUPPORTED_OPERATORS:
            return mapped
    return ""

# PBS station codes are 3-letter IATA (e.g. LAX); SimBrief's orig/dest params
# need the 4-letter ICAO identifier instead. Lazily built from OurAirports'
# public airports.csv (CC0) and disk-cached for a week; falls back to {} on
# any network hiccup so a stale/missing cache just means no conversion happens.
_AIRPORTS_CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ourairports_airports.csv")
_AIRPORTS_CACHE_MAX_AGE = 7 * 24 * 3600
_iata_to_icao_airport = None


def _load_iata_to_icao_airports():
    global _iata_to_icao_airport
    if _iata_to_icao_airport is not None:
        return _iata_to_icao_airport

    raw = None
    if os.path.exists(_AIRPORTS_CACHE_PATH):
        try:
            if time.time() - os.path.getmtime(_AIRPORTS_CACHE_PATH) < _AIRPORTS_CACHE_MAX_AGE:
                with open(_AIRPORTS_CACHE_PATH, "r", encoding="utf-8") as f:
                    raw = f.read()
        except OSError:
            raw = None

    if raw is None:
        try:
            resp = requests.get("https://davidmegginson.github.io/ourairports-data/airports.csv", timeout=12)
            resp.raise_for_status()
            raw = resp.text
            try:
                with open(_AIRPORTS_CACHE_PATH, "w", encoding="utf-8") as f:
                    f.write(raw)
            except OSError:
                pass
        except requests.RequestException as e:
            LOG.debug(f"[OurAirports] airports.csv download failed: {e}")
            _iata_to_icao_airport = {}
            return _iata_to_icao_airport

    db = {}
    try:
        for row in csv.DictReader(io.StringIO(raw)):
            iata = (row.get("iata_code") or "").strip().upper()
            ident = (row.get("ident") or "").strip().upper()
            if iata and ident and iata not in db:
                db[iata] = ident
    except csv.Error as e:
        LOG.warning(f"[OurAirports] airports.csv parse error: {e}")
        db = {}
    _iata_to_icao_airport = db
    return _iata_to_icao_airport


_bundled_iata_to_icao = None


def _bundled_iata_to_icao_airports():
    """IATA->ICAO from the airportsdata package already bundled for
    _AIRPORT_TZ. A fallback under the OurAirports CSV above, not a
    replacement: OurAirports is the richer dataset and stays first.

    This exists because the CSV is a runtime download with no copy in the
    repo — one failed fetch on a container with no cache yet leaves the map
    empty, and _airport_icao() then passes every 3-letter station straight
    through. That silently turns every PBS-vs-SimBrief comparison keyed on
    it ("PHX" vs "KPHX") into a non-match, which is one of the ways a
    re-imported leg came back detached from its pairing."""
    global _bundled_iata_to_icao
    if _bundled_iata_to_icao is None:
        _bundled_iata_to_icao = {
            (rec.get("iata") or "").strip().upper(): icao
            for icao, rec in _AIRPORT_TZ.items()
            if (rec.get("iata") or "").strip()
        }
    return _bundled_iata_to_icao


def _airport_icao(code):
    """Best-effort IATA->ICAO for a station code; passes through anything
    already 4 letters or not found in either map (some PBS stations are
    already ICAO, e.g. Canadian CYxx fields)."""
    code = (code or "").strip().upper()
    if not code or len(code) == 4:
        return code
    found = _load_iata_to_icao_airports().get(code)
    return found or _bundled_iata_to_icao_airports().get(code, code)


RELEASE_RETENTION_DAYS = 30


def _release_identity(leg_data):
    """What makes a cached release belong to a leg: the flight it is for.

    Deliberately NOT the whole leg record. Estimates, gates, signatures and
    turn times all move during normal use without making a generated release
    wrong, so keying on the record as a whole threw releases away constantly.
    These four fields are what the release is built from and what
    _ofp_is_this_leg() matches an OFP against.
    """
    leg_data = leg_data or {}
    return (
        (leg_data.get("flight_number") or "").strip().upper(),
        _airport_icao(leg_data.get("origin") or ""),
        _airport_icao(leg_data.get("destination") or ""),
        (leg_data.get("dep_date") or "").strip(),
    )


def _prune_expired_releases():
    """Drop this pilot's cached releases older than the retention window.

    Retention is a FLOOR, not an expiry applied at read time: a release
    inside the window must never disappear, so nothing here filters what a
    lookup returns. It only clears rows that are genuinely past the window,
    and only for this user. Any failure is swallowed — housekeeping must
    never be the reason a release generation fails.
    """
    try:
        cutoff = datetime.now(timezone.utc) - timedelta(days=RELEASE_RETENTION_DAYS)
        stale = (ReleaseCache.query
                 .join(Leg, Leg.id == ReleaseCache.leg_id)
                 .filter(Leg.user_id == current_user.id)
                 .filter(ReleaseCache.generated_at < cutoff)
                 .all())
        for row in stale:
            db.session.delete(row)
        if stale:
            LOG.info(f"[RELEASE] pruned {len(stale)} cached release(s) older than "
                     f"{RELEASE_RETENTION_DAYS} days")
    except Exception as exc:
        LOG.warning(f"Release retention prune skipped: {type(exc).__name__}")


def _airport_iata(code):
    """Pilot-facing three-letter station code from IATA or ICAO input."""
    code = (code or "").strip().upper()
    if len(code) == 3:
        return code
    record = _AIRPORT_TZ.get(code) or {}
    iata = (record.get("iata") or "").strip().upper()
    if iata:
        return iata
    # airportsdata covers normal US airports, but retain the useful ICAO
    # fallback for a locally supplied station absent from that dataset.
    if len(code) == 4 and code.startswith("K"):
        return code[1:]
    return code


# PBS's equipment codes are keyed by exact sub-fleet code, not a shared
# prefix — a prefix scheme can't work here since it collides on real codes
# (21A/21C/21D/21S are A321ceo but 21Q is A321neo; 73G is a 737-700 but
# 73S/73W are 737-800; 39E is a 737-900 but 39N is an A330; E70 is an E170
# but E7L/E7S/E7W are E175s; E90 is an E190 but E95 is an E195; 738K/738R
# are 737-800s but 738M is a MAX 8; H319 is an A319 but H205 is an A320,
# so even the digits in a code aren't reliable). Table below is straight
# off the operator's own OPERATOR/FLEET sub-fleet reference (equipment
# code -> aircraft), not guessed. Extend as more codes get confirmed;
# anything unmapped (including already-ICAO codes like "B738" or "A320"
# from a SimBrief-loaded leg) passes through unchanged — which is why a
# genuinely unknown code is left OUT of this table rather than given a
# best guess: an unmapped code fails visibly, a wrong one silently feeds
# SimBrief the wrong airframe and returns plausible but wrong performance.
from fleet_codes import FLEET_TYPE_ICAO as _FLEET_TYPE_ICAO


def _fleet_type_icao(code):
    code = (code or "").strip().upper()
    return _FLEET_TYPE_ICAO.get(code, code)


# Seats per ICAO type, from the cabin configs MASTERLOG_FOS uses for the
# release (F+C+W+Y), plus regional types it doesn't list.
_TYPE_SEATS = {
    "A319": 138, "A320": 170, "A20N": 186, "A321": 194, "A21N": 196,
    "A339": 309, "B737": 126, "B738": 172, "B38M": 172, "B739": 179,
    "B752": 170, "B753": 234, "B763": 248, "E170": 70, "E175": 76,
    "E75L": 76, "E75S": 76, "E190": 100, "E195": 120, "DH8D": 76,
    "CRJ9": 76, "CRJ7": 70, "E145": 50, "MD80": 140, "MD83": 140,
}


def _booked_pax(ctx):
    """CCI's booked load for a leg: 70-98% of the type's seats, fixed per
    flight number, date and city pair so it never changes between views."""
    seats = _TYPE_SEATS.get(ctx.get("fleet_type_icao") or "")
    if not seats:
        return ""
    key = "|".join(str(ctx.get(k) or "") for k in (
        "flight_number", "dep_date", "origin", "destination"))
    frac = 0.70 + (int(hashlib.sha256(key.encode()).hexdigest()[:8], 16) % 2801) / 10000
    return str(min(seats, round(seats * frac)))


_CABIN_ZONE_EJET_TYPES = {
    "E170", "E70L", "E70S", "E70W",
    "E175", "E75L", "E75S", "E75W", "E17X",
    "E190", "E90L", "E90S", "E19X", "E290",
    "E195", "E95L", "E95S", "E295",
}


def _is_pioneer(record):
    for raw in (record.get("airline_icao"), record.get("airline_iata")):
        code = (raw or "").strip().upper()
        if code == "PFT" or _IATA_TO_ICAO.get(code) == "PFT":
            return True
    return False


def _cabin_zone_allowed(record, payload):
    leg_aircraft = _fleet_type_icao(
        record.get("fleet_type") or record.get("icaocode")
        or record.get("pairing_fleet_type") or record.get("equipment_type")
    )
    # Older releases only have the aircraft stored on the leg.
    release_aircraft = payload.get("release_aircraft_icao", leg_aircraft)
    # Pioneer files its own manual zone report (PFT-117) on the A320 family.
    if _is_pioneer(record):
        a32x = lambda t: str(t or "").upper().startswith(("A32", "A20N", "A21N"))
        return (not leg_aircraft or a32x(leg_aircraft)) and a32x(release_aircraft)
    return (
        (not leg_aircraft or leg_aircraft in _CABIN_ZONE_EJET_TYPES)
        and release_aircraft in _CABIN_ZONE_EJET_TYPES
    )


def _minutes_late(sched, est):
    """Signed minutes from sched to est on a 24h clock, without real
    calendar dates on both sides to fall back on. A flat HH:MM string/
    lexical compare broke on an overnight delay ("09:40" > "22:40" is
    False, so an 11h-late flight read as early/on-time); a symmetric
    +/-12h "shorter arc around the clock" fix broke again right at (and
    past) exactly 12h late, which wraps to reading as early instead —
    reported for an ~12h delay that still showed green. Real dispatch
    delays routinely run many hours; a flight silently running many hours
    *early* essentially never happens. So this window is deliberately
    asymmetric rather than +/-12h: up to 3h "early" (arbitrary but
    generous — a real early push is rarely more than minutes), and up to
    21h "late" before it wraps. Still a heuristic, not exact, given only
    time-of-day to work with — but strongly biased toward the shape real
    delays actually take instead of splitting the difference evenly."""
    try:
        sh, sm = (int(x) for x in sched.split(":"))
        eh, em = (int(x) for x in est.split(":"))
    except ValueError:
        return None
    diff = (eh * 60 + em) - (sh * 60 + sm)
    early_allowance = 180  # 3h
    return ((diff + early_allowance) % 1440) - early_allowance


def _station_time_html(pairing_sched, current_sched, est):
    """Show the latest known time above the flight's scheduled time.

    Use the pairing schedule only when the flight has no schedule of its own.
    Estimates and recorded times never replace the small scheduled label.
    """
    pairing_sched = (pairing_sched or "").strip()
    current_sched = (current_sched or "").strip()
    est = (est or "").strip()
    # PBS/recovery estimates can use compact HHMM; compare the same clock
    # representation for delay colour and the superseded schedule label.
    def normalize(value):
        return value[:2] + ":" + value[2:] if len(value) == 4 and value.isdigit() else value
    pairing_sched, current_sched, est = map(normalize, (pairing_sched, current_sched, est))
    shown = est or current_sched or pairing_sched
    if not shown:
        return ""
    scheduled = current_sched or pairing_sched
    minutes_late = _minutes_late(scheduled, shown) if scheduled else None
    late = bool(minutes_late and minutes_late > 0)
    css_class = "est-time late" if late else "est-time"
    html_out = f'<span class="{css_class}">{html.escape(_clock_12h(shown))}</span>'
    # The struck-through schedule appears only when the time has moved.
    if scheduled and shown != scheduled:
        html_out += f'<span class="sched-time superseded">{html.escape(_clock_12h(scheduled))}</span>'
    return html_out


def _recorded_arrival(record):
    events = _history_oooi(record)
    out, incoming = (_ffd_instant(events.get(key)) for key in ("out", "in"))
    return incoming if out and incoming and incoming > out else None


def _actual_station_clock(record, event, station):
    from zoneinfo import ZoneInfo
    stamp = (_recorded_arrival(record) if event == "in" else
             _ffd_instant((record.get("actual_times") or {}).get(event)))
    zone = (_AIRPORT_TZ.get(_airport_icao(record.get(station, ""))) or {}).get("tz")
    return stamp.astimezone(ZoneInfo(zone)).strftime("%H:%M") if stamp and zone else None


def _departure_time_html(record):
    """Overview departure display, with recorded OUT as highest priority."""
    pairing = record.get("pairing_sched_out") or record.get("sched_out")
    shown = _actual_station_clock(record, "out", "origin") or record.get("actual_out_local") or record.get("est_out")
    output = _station_time_html(pairing, record.get("sched_out"), shown)
    if not record.get("actual_out_local") and record.get("auto_turn"):
        reason = record["auto_turn"].get(
            "turn_reason", "30-minute turn after inbound")
        output += ('<small style="display:block;color:var(--label);font-size:11px;">'
                   + html.escape(reason) + '</small>')
    return output


def _arrival_card_date(record):
    """Date at the destination for the arrival currently shown on the card."""
    from zoneinfo import ZoneInfo
    try:
        destination = ZoneInfo(_AIRPORT_TZ[_airport_icao(record.get("destination", ""))]["tz"])
        events = record.get("actual_times") or record.get("completed_flight") or {}
        incoming = _recorded_arrival(record)
        if incoming:
            return incoming.astimezone(destination).strftime("%m/%d/%y")
        shown = record.get("actual_arrival_projection_local") or record.get("est_in")
        if not shown:
            return record.get("arr_date") or ""
        origin = ZoneInfo(_AIRPORT_TZ[_airport_icao(record.get("origin", ""))]["tz"])
        out = _ffd_instant(events.get("out"))
        if not out:
            date = datetime.strptime(record.get("dep_date") or "", "%m/%d/%y")
            dep = turn_times.minutes(record.get("est_out") or record.get("sched_out"))
            if dep is None:
                return record.get("arr_date") or ""
            out = (date + timedelta(minutes=dep)).replace(tzinfo=origin)
            out += timedelta(days=(date.date()-out.astimezone(timezone.utc).date()).days)
            out += timedelta(days=(record.get("auto_turn") or {}).get("departure_day_offset", 0))
        minutes = turn_times.minutes(shown)
        arrival = out.astimezone(destination).replace(hour=minutes//60, minute=minutes%60, second=0, microsecond=0)
        if arrival.astimezone(timezone.utc) < out.astimezone(timezone.utc):
            arrival += timedelta(days=1)
        return arrival.strftime("%m/%d/%y")
    except (KeyError, ValueError, TypeError):
        return record.get("arr_date") or ""


def _arrival_time_html(record):
    """Overview arrival display, with an OUT-based projection first."""
    current = record.get("sched_in") or record.get("arr_local") or ""
    if len(current) == 4 and current.isdigit():
        current = current[:2] + ":" + current[2:]
    pairing = record.get("pairing_sched_in") or current
    shown = _actual_station_clock(record, "in", "destination") or record.get("actual_arrival_projection_local") or record.get("est_in")
    return _station_time_html(pairing, current, shown)


def _clock_12h(value):
    """Convert an HH:MM or HHMM flight-card clock to h:MM AM/PM."""
    value = (value or "").strip()
    if len(value) == 4 and value.isdigit():
        value = value[:2] + ":" + value[2:]
    try:
        hour, minute = (int(part) for part in value.split(":"))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except (ValueError, TypeError):
        return value
    suffix = "AM" if hour < 12 else "PM"
    return f"{hour % 12 or 12}:{minute:02d} {suffix}"


def _fmt_display_date(mmddyy):
    """"07/06/26" -> "JUL 06", mobileCCI-style. Blank in, blank out (a
    PBS-only leg has no real dep_date yet — see pbs_leg_to_fos_leg)."""
    mmddyy = (mmddyy or "").strip()
    if not mmddyy:
        return ""
    for fmt in ("%m/%d/%y", "%Y-%m-%d"):
        try:
            return datetime.strptime(mmddyy, fmt).strftime("%b %d").upper()
        except ValueError:
            pass
    return mmddyy


def _fmt_duration_hm(hhmm):
    """"02:27" (or PBS "2.27") -> "02h 27m". Unparseable comes back as is."""
    hhmm = (hhmm or "").strip()
    try:
        h, m = re.split(r"[:.]", hhmm)
        return f"{int(h):02d}h {int(m):02d}m"
    except ValueError:
        return hhmm


def _js_str(s):
    """Escape for embedding inside a double-quoted JS string literal, for
    the "$var" pattern these templates' <script> blocks use throughout
    (e.g. const LEG_ID = "$leg_id";). html.escape() is the wrong escaping
    for this context — it's for HTML attributes/text, not JS string
    content — and would corrupt (not just fail to protect) any value
    containing a literal quote or backslash."""
    return (s or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "")

app = Flask(__name__)
LOG = logging.getLogger(__name__)


def _resolve_app_version():
    """Release label or short commit hash for whatever is actually running.

    Git-backed Railway deploys still identify themselves by commit. A direct
    archive overlay has no new commit SHA, so it may carry a short, explicit
    `.release-version` label rather than misleadingly displaying the base
    archive's older revision.
    """
    release_label = os.environ.get("FOS_RELEASE_VERSION", "").strip()
    if not release_label:
        try:
            with open(os.path.join(os.path.dirname(__file__), ".release-version"), encoding="ascii") as f:
                release_label = f.read().strip()
        except (OSError, UnicodeError):
            release_label = ""
    if re.fullmatch(r"[A-Za-z0-9._-]{1,32}", release_label):
        return release_label
    sha = os.environ.get("RAILWAY_GIT_COMMIT_SHA", "")
    if not sha:
        try:
            import subprocess
            sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=os.path.dirname(__file__), stderr=subprocess.DEVNULL,
            ).decode().strip()
        except Exception:
            sha = ""
    if not sha:
        try:
            with open(os.path.join(os.path.dirname(__file__), ".build-revision"), encoding="ascii") as f:
                candidate = f.read().strip()
            if re.fullmatch(r"[0-9a-f]{40,64}", candidate):
                sha = candidate
        except (OSError, UnicodeError):
            pass
    return sha[:7] if sha else "dev"


APP_VERSION = _resolve_app_version()

# Railway may inject DATABASE_URL as either "postgres://" or "postgresql://".
# Select psycopg2 explicitly: SQLAlchemy 2.1 changed the driver used by a bare
# PostgreSQL URL to psycopg 3, while this app deliberately ships psycopg2.
# Falls back to local SQLite when DATABASE_URL is absent.
_db_url = os.environ.get("DATABASE_URL", "sqlite:///fos.db")
if _db_url.startswith("postgres://"):
    _db_url = _db_url.replace("postgres://", "postgresql+psycopg2://", 1)
elif _db_url.startswith("postgresql://"):
    _db_url = _db_url.replace("postgresql://", "postgresql+psycopg2://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = _db_url
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
init_security(app)
db.init_app(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = "login"


@login_manager.user_loader
def _load_user(user_id):
    return db.session.get(User, int(user_id))


def _ensure_columns():
    """Bare-bones migration for the columns this app has added since its
    first deploy — db.create_all() only creates tables that don't exist
    yet, it never alters an existing one, so a new model column needs this
    to actually show up on a database that's already running. Fine for this
    app's pace of schema change; a real migrations tool (Alembic) would
    replace this if that ever stops being true."""
    from sqlalchemy import inspect, text as sa_text
    inspector = inspect(db.engine)
    existing = {c["name"] for c in inspector.get_columns("users")}
    if "aeroapi_key" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN aeroapi_key VARCHAR(255)"))
        LOG.info("Migrated: added users.aeroapi_key")
    if "bid_shortcut" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN bid_shortcut JSON"))
        LOG.info("Migrated: added users.bid_shortcut")
    if "saved_pairings" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN saved_pairings JSON"))
        LOG.info("Migrated: added users.saved_pairings")
    if "bid_layers" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN bid_layers JSON"))
        LOG.info("Migrated: added users.bid_layers")
    if "avio_widgets" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN avio_widgets JSON"))
        LOG.info("Migrated: added users.avio_widgets")
    if "timezone" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN timezone VARCHAR(64)"))
        LOG.info("Migrated: added users.timezone")
    if "active_seq" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN active_seq VARCHAR(32)"))
        LOG.info("Migrated: added users.active_seq")
    if "is_admin" not in existing:
        # No DB-level default on purpose — "BOOLEAN DEFAULT 0" is rejected
        # by Postgres and "DEFAULT FALSE" by older SQLite, so a bare
        # nullable column is the one form that migrates cleanly on both.
        # Existing rows land as NULL, which bool() reads as not-an-admin.
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN is_admin BOOLEAN"))
        LOG.info("Migrated: added users.is_admin")
    if "ofp_format" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN ofp_format VARCHAR(16)"))
        LOG.info("Migrated: added users.ofp_format")
    if "report_type" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN report_type VARCHAR(8)"))
        LOG.info("Migrated: added users.report_type")
    if "last_seen" not in existing:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE users ADD COLUMN last_seen TIMESTAMP"))
        LOG.info("Migrated: added users.last_seen")
    # Message.body started life as String(200) and was widened to Text when
    # a reassignment began carrying a whole repaired pairing. The model
    # change alone is invisible to an existing database: SQLite ignores the
    # length entirely (so local development never noticed), while Postgres
    # enforces it and rejects the insert — "value too long for type
    # character varying(200)" — which surfaced as a 500 on recover-accept.
    # SQLite is skipped rather than migrated: it does not enforce a VARCHAR
    # length in the first place (nothing to fix), and it has no ALTER COLUMN
    # TYPE, so attempting it would only fail.
    if db.engine.dialect.name != "sqlite":
        for col in inspector.get_columns("messages"):
            if col["name"] != "body":
                continue
            if getattr(col["type"], "length", None) is not None:
                try:
                    with db.engine.begin() as conn:
                        conn.execute(sa_text("ALTER TABLE messages ALTER COLUMN body TYPE TEXT"))
                    LOG.info("Migrated: widened messages.body to TEXT")
                except Exception as e:
                    # Never let a migration stop the app from booting — the
                    # symptom without it is one failing message insert, not
                    # a dead deployment.
                    LOG.error(f"Could not widen messages.body to TEXT: {e}")
            break

    existing_pbs = {c["name"] for c in inspector.get_columns("pbs_imports")}
    if "pending_edits" not in existing_pbs:
        with db.engine.begin() as conn:
            conn.execute(sa_text("ALTER TABLE pbs_imports ADD COLUMN pending_edits JSON"))
        LOG.info("Migrated: added pbs_imports.pending_edits")


def _sync_admin_usernames():
    """Promote the accounts named in ADMIN_USERNAMES ("a" or "a,b,c") on
    boot. This exists because the first admin can't be created from inside
    the app — nothing can grant the right before one holder exists — and
    the alternative bootstrap (running make_admin.py against production)
    means getting the production DATABASE_URL onto a laptop, which is both
    fiddly and easy to get silently wrong: run it without that variable
    and it cheerfully grants admin on the local SQLite file instead, with
    no visible difference. Setting a variable in the Railway dashboard has
    no such failure mode.

    Only ever GRANTS. Removing a name here does NOT revoke it — a
    dropped/renamed variable shouldn't quietly strip publishing rights,
    and revoking is a deliberate act (make_admin.py --revoke). A name
    that doesn't match an account is logged rather than treated as an
    error, since the variable may well be set before the account exists."""
    names = [n.strip() for n in (os.environ.get("ADMIN_USERNAMES") or "").split(",") if n.strip()]
    if not names:
        return
    changed = False
    for name in names:
        user = User.query.filter_by(username=name).first()
        if user is None:
            LOG.warning(f"ADMIN_USERNAMES lists {name!r}, but no such account exists yet")
        elif not user.is_admin:
            user.is_admin = True
            changed = True
            LOG.info(f"Granted admin to {name!r} via ADMIN_USERNAMES")
    if changed:
        db.session.commit()


with app.app_context():
    db.create_all()
    _ensure_columns()
    _sync_admin_usernames()


# ---------------------------------------------------------------------------
# Auth — this is a personal/crew tool, not a public site, so the whole app
# sits behind a login rather than decorating each of the ~18 routes below.
# ---------------------------------------------------------------------------
_PUBLIC_ENDPOINTS = {"login", "register", "health", "static", "plugin_load_target", "aircraft_exchange.exchange", "aircraft_exchange.login_token", "aircraft_exchange.device"}
from aviobook import PUBLIC_ENDPOINTS as _AVIOBOOK_PUBLIC
_PUBLIC_ENDPOINTS |= _AVIOBOOK_PUBLIC


# How stale users.last_seen is allowed to get before a request rewrites it.
# The admin roster shows "last active" to the nearest few minutes at best, so
# writing on every single request would be a per-page-load DB write to buy
# precision nothing displays.
_LAST_SEEN_THROTTLE = timedelta(minutes=5)


def _touch_last_seen():
    last = current_user.last_seen
    now = datetime.now(timezone.utc)
    if last is not None:
        # SQLite hands back naive datetimes where Postgres gives aware ones;
        # compare on common ground rather than raising on the subtraction.
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        if now - last < _LAST_SEEN_THROTTLE:
            return
    current_user.last_seen = now
    db.session.commit()


@app.before_request
def _require_login():
    if request.endpoint in _PUBLIC_ENDPOINTS or request.endpoint is None:
        return None
    if current_user.is_authenticated:
        try:
            _touch_last_seen()
        except Exception as e:
            # Activity tracking is never worth failing a real request over.
            db.session.rollback()
            LOG.warning(f"last_seen update failed: {e}")
        return None
    # A redirect would hand back an HTML login page to a fetch() call that
    # expects JSON — only the full-page GETs (opening a URL directly) should
    # redirect; POST/etc (all the in-app API calls) get a plain 401 instead.
    if request.method == "GET":
        login_page = "aviobook.login" if request.blueprint == "aviobook" else "login"
        return redirect(url_for(login_page, next=request.full_path.rstrip("?")))
    return jsonify({"error": "login required"}), 401


AUTH_TEMPLATE = """<!DOCTYPE html><html><head><meta charset="UTF-8">
<script>(function(){var t=localStorage.getItem('fos_theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);})();</script>
<!-- No viewport-fit=cover. That is what makes the layout viewport span
     the WHOLE screen, status bar included, and it is the actual reason
     content sat under the frosted bar — the status-bar style only
     decides how iOS paints over whatever is up there. Without it the
     web view is laid out inside the safe area, so nothing is beneath
     the bar to blur. It also means env(safe-area-inset-*) reports 0,
     which every use here already handles by adding it to something. -->
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<script>/* no pinch or double-tap zoom (iOS ignores user-scalable) */document.addEventListener("gesturestart",function(e){e.preventDefault()},{passive:false});document.addEventListener("touchmove",function(e){if(e.touches.length>1)e.preventDefault()},{passive:false});</script><style>html,body{touch-action:pan-x pan-y}</style>
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<!-- NOT black-translucent. That asks iOS to draw its status bar OVER the
     page, which is what put a frosted band across the top of every
     screen. "default" makes iOS reserve the space instead, so the app
     starts below the bar and nothing is drawn on top of it. Paired with
     --status-bar-min below, which drops to 0 because there is no longer
     an overlay to sit clear of. -->
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="MobileCCI">
<script>
// How much of the top of the window iOS is covering, which is NOT the same
// as env(safe-area-inset-top).
//
// An iPad has no notch, so that inset is 0 — including in landscape, and
// including when the app is installed to the home screen. But
// apple-mobile-web-app-status-bar-style=black-translucent means iOS still
// draws its translucent status bar OVER the page there. Trusting env()
// alone is why the acknowledgement banner kept ending up underneath it: the
// padding computed to 11px against a ~24pt overlay.
//
// So: take the inset when there is one (a notched phone reports 44-59), and
// otherwise reserve a status bar's worth, but only in standalone — in a
// normal browser tab nothing is overlaid and reserving space would just
// waste it. Every top offset in the stylesheet reads this one value.
(function(){
  var standalone = window.navigator.standalone === true ||
    (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
  var root = document.documentElement;
  // Reserved again, and this time not on a theory about which meta tag
  // controls the overlay. Observed behaviour on iOS 26 is that a
  // home-screen web app's content sits under the status bar regardless of
  // apple-mobile-web-app-status-bar-style or viewport-fit, so the only
  // reliable fix is for the page to keep its own content out of that band.
  // .topbar's padding absorbs it, which leaves the strip painted in
  // .topbar's own flat background — the solid colour-matched bar other PWAs
  // show, rather than the system blurring our content through it.
  root.style.setProperty('--status-bar-min', standalone ? '24px' : '0px');
  root.style.setProperty('--status-bar',
    'max(env(safe-area-inset-top), var(--status-bar-min, 0px))');
})();
</script>
<link rel="manifest" href="/static/manifest.json">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<link rel="icon" href="/static/icon-192.png">
<!-- ONE tag, no media attribute, and it is never removed or replaced —
     only its content is rewritten. iOS samples theme-color when a
     home-screen app launches; a tag that script deletes and recreates
     can leave it with no colour at all, at which point it falls back to
     its own material and the status bar reads as frosted rather than a
     flat colour matching the app. -->
<meta name="theme-color" id="theme-color-tag" content="#f2f2f7">
<script>
// theme-color has to follow the theme the app is ACTUALLY showing. The two
// media-keyed tags above only track the OS, and this app has its own
// Light/Auto/Dark override — so with the OS light and the app set to dark,
// iOS painted the light grouped background over a black page, and vice versa.
// Resolving it here to a single tag removes that whole class of mismatch.
function _syncThemeColor(){
  var t = localStorage.getItem('fos_theme');
  var dark = (t === 'dark') || (t !== 'light' &&
    window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  var m = document.getElementById('theme-color-tag');
  if (m) m.setAttribute('content', dark ? '#000000' : '#f2f2f7');
}
_syncThemeColor();
if (window.matchMedia) {
  try { window.matchMedia('(prefers-color-scheme: dark)')
          .addEventListener('change', _syncThemeColor); } catch (e) {}
}
</script>

<title>$title – MobileCCI</title>
<style>
  :root{
    --bg:#f2f2f7; --card:#fff; --border:#c6c6c8; --label:#8e8e93; --value:#1c1c1e;
    --blue:#0062e0; --blue-dark:#0062e0; --red:#ff3b30; --inactive:#aeaeb2;
    /* iOS was falling all the way through to the generic monospace,
       which is Courier: ui-monospace is not honoured everywhere and a
       bare "Menlo" does not match on iOS. SFMono-Regular is the name
       Safari actually resolves, so it goes first among the real
       families and Courier stays what it should be — the last
       resort. */
    --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas,
            "Liberation Mono", "Courier New", monospace;
  }
  @media (prefers-color-scheme: dark){
    :root{ --bg:#000; --card:#1c1c1e; --border:#38383a; --label:#8e8e93; --value:#fff; --inactive:#636366; --blue:#0a84ff; --blue-dark:#0a84ff; }
  }
  :root[data-theme="dark"]{ --bg:#000; --card:#1c1c1e; --border:#38383a; --label:#8e8e93; --value:#fff; --inactive:#636366; --blue:#0a84ff; --blue-dark:#0a84ff; }
  :root[data-theme="light"]{ --bg:#f2f2f7; --card:#fff; --border:#c6c6c8; --label:#8e8e93; --value:#1c1c1e; --inactive:#aeaeb2; --blue:#0062e0; --blue-dark:#0062e0; }
  html,body{overscroll-behavior:none;background:var(--bg);}
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:0;padding:24px;color:var(--value);}
  h1{font-size:18px;color:var(--blue-dark);margin:0 0 16px;}
  label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px;color:var(--value);}
  input[type=text],input[type=password]{width:100%;max-width:320px;font-family:inherit;font-size:13.5px;padding:9px 10px;border:1px solid var(--border);border-radius:5px;box-sizing:border-box;background:var(--card);color:var(--value);}
  button{margin-top:16px;background:var(--blue);color:#fff;border:none;padding:10px 18px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;}
  .panel{max-width:320px;padding:14px;background:var(--card);border:1px solid var(--border);border-radius:6px;margin-top:10px;}
  .msg{margin-top:8px;font-size:13px;color:var(--red);}
  .switch{margin-top:14px;font-size:13px;color:var(--value);}
  .switch a{color:var(--blue);}
</style><link rel="stylesheet" href="/static/overview.css?v=17"></head><body class="auth">
<h1>$title</h1>
<div class="panel">
  <form method="POST">
    <label for="username">Username</label>
    <input id="username" name="username" type="text" autocomplete="username" required autofocus>
    <label for="password">Password</label>
    <input id="password" name="password" type="password" autocomplete="$autocomplete" required>
    <br><button type="submit">$button_label</button>
  </form>
  $error_html
</div>
<div class="switch">$switch_html</div>
</body></html>"""


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    error = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = User.query.filter_by(username=username).first()
        if user and user.check_password(password):
            login_user(user, remember=True)
            return redirect(safe_login_destination(request.args.get("next")))
        error = "Wrong username or password."
    error_html = f'<div class="msg">{html.escape(error)}</div>' if error else ""
    return Response(Template(AUTH_TEMPLATE).safe_substitute(
        title="Sign In", autocomplete="current-password", button_label="Sign In",
        error_html=error_html, switch_html='New here? <a href="/register">Create an account</a>',
    ), mimetype="text/html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("index"))
    error = ""
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if not username or not password:
            error = "Username and password are both required."
        elif len(password) < 8:
            error = "Password must be at least 8 characters."
        elif User.query.filter_by(username=username).first():
            error = "That username is taken."
        else:
            user = User(username=username)
            user.set_password(password)
            db.session.add(user)
            db.session.commit()
            login_user(user, remember=True)
            return redirect(url_for("index"))
    error_html = f'<div class="msg">{html.escape(error)}</div>' if error else ""
    return Response(Template(AUTH_TEMPLATE).safe_substitute(
        title="Create Account", autocomplete="new-password", button_label="Create Account",
        error_html=error_html, switch_html='Already have an account? <a href="/login">Sign in</a>',
    ), mimetype="text/html")


@app.route("/logout", methods=["POST"])
def logout():
    logout_user()
    return redirect(url_for("login"))

DEFAULT_LEG = {
    "seq": "", "date": "", "base": "", "flight_number": "", "origin": "", "destination": "",
    "route": "", "foreflight_route": "", "dep_date": "", "arr_date": "",
    "sched_out": "", "sched_in": "",
    "cruise_tas": "", "avg_fuel_flow": "", "fuel_flow_units": "",
    "cruise_altitude": "", "etd_zulu": "",
    # Published pairing clocks are immutable across delays and redispatch.
    # _store_leg keeps sched_out/in aligned with these baselines and places
    # SimBrief's updated dispatch clocks in est_out/in.
    "pairing_sched_out": "", "pairing_sched_in": "",
    "airline_iata": "", "airline_icao": "",
    "pending_date_slip": None,
    "est_out": "", "est_in": "", "dep_gate": "", "arr_gate": "",
    # The AeroAPI lookup that produced dep_gate/arr_gate, kept whole so
    # re-opening or regenerating a leg can repaint the panel from what is
    # already on file instead of spending another (paid) API call.
    "aero_suggestion": None,
    "fleet_type": "", "pairing_fleet_type": "", "equipment_type": "", "tail_number": "", "tail_routing": "",
    "aircraft_name": "", "fin": "", "engines": "", "selcal": "", "seat_capacity": "",
    "oew": "", "max_zfw": "", "max_tow_struct": "", "max_ldw": "",
    "bookmarked_docs": [],
    "status": "", "flight_status": "", "delay_code": "", "delay_code_alpha": "",
    "delay_reason": "", "delay_minutes": 0, "delay_authorized_at": "",
    "delay_authorized_by": "", "delay_history": [],
    "customer_load": "", "position": "", "crew": [],
    "flight_time": "", "odl_time": "", "duty_time": "", "ground_time": "", "mot": "",
    "tz_diff": "", "hotel_details": "", "limo_details": "",
    "signed_in": False, "fit_for_duty": False,
    "signature": "", "signed_at": "",
    # Per-attestation signing details — FFD and eFlight Plan used to share
    # this same signature/signed_at pair, so signing either one silently
    # marked BOTH as "signed" and overwrote whichever had signed first.
    # Split so each has its own record of who signed it and when.
    "ffd_signature": "", "ffd_signed_at": "", "ffd_signed_by": "",
    "eflightplan_signature": "", "eflightplan_signed_at": "", "eflightplan_signed_by": "",
    "block_fuel": "", "takeoff_fuel": "", "landing_fuel": "", "trip_fuel": "",
    "taxi_fuel": "", "reserve_fuel": "", "alternate_fuel": "", "contingency_fuel": "", "extra_fuel": "",
}

# ---------------------------------------------------------------------------
# Integration seam. This is where your existing tools plug in. Left as a
# passthrough stub so this file runs standalone — replace the body once
# you're ready to wire it up, nothing else in this file needs to change.
# ---------------------------------------------------------------------------
def build_leg_from_sources(payload):
    """
    payload: whatever /generate (or the PBS-generate route) received, plus
    an optional "simbrief_user" key.

    A PBS bid-pack pairing is a schedule pattern, not one specific day's
    flight — it can never carry tail number, named crew, real calendar date,
    or passenger load (those only exist once someone has dispatched the leg).
    When simbrief_user is given, we fetch that pilot's current SimBrief OFP
    and use it to fill in exactly those gaps. Any field the pairing already
    supplied wins — this only populates what's still blank, it never
    overwrites real pairing data (SEQ, hotel/limo, duty time, route/times
    from the bid pack) with something less authoritative.
    """
    simbrief_user = payload.get("simbrief_user")
    if not simbrief_user:
        return payload

    payload = dict(payload)
    payload.pop("simbrief_user", None)
    try:
        ofp_fields = simbrief_ofp.fetch_ofp_leg_fields(simbrief_user)
    except Exception as e:
        LOG.warning(f"SimBrief OFP enrichment failed for {simbrief_user}: {e}")
        payload["_ofp_error"] = str(e)
        return payload

    known = {k: v for k, v in payload.items() if v not in (None, "", [])}
    merged = {**ofp_fields, **known}
    # Loading a real OFP — whether via Import from SimBrief or the
    # generate-then-send round-trip — means the pilot is actively working
    # this flight right now; Signed In (no longer a manual tap) should
    # reflect that instead of starting every SimBrief-sourced leg blank.
    merged["signed_in"] = True
    return merged


def _dates_match(a, b):
    """Same operational day, tolerating the ways this app's two leg sources
    disagree about "date": a PBS pairing leg has no real calendar date at
    all (pbs_leg_to_fos_leg leaves dep_date "" — see its own docstring), and
    a SimBrief-derived date can land a day off a PBS one across a
    zulu/local midnight rollover. Either side blank, or within a day, counts
    as the same flight."""
    a, b = (a or "").strip(), (b or "").strip()
    if not a or not b:
        return True
    try:
        da = datetime.strptime(a, "%m/%d/%y")
        db_ = datetime.strptime(b, "%m/%d/%y")
    except ValueError:
        return a == b
    return abs((da - db_).days) <= 1


def _find(flight_number, dep_date, origin=None, destination=None, seq=None, duty_day=None):
    """The ORM row (not a plain dict) — only consumer is _store_leg, which
    needs to mutate/insert it. Exact flight_number+dep_date is the fast
    path; when that misses, fall back to flight_number+city pair with a
    tolerant date match (see _dates_match) so the same real flight imported
    from PBS (blank date) and then enriched via SimBrief (real date) syncs
    onto one row instead of leaving two "instances" of it around — the
    duplicate-flight bug this was built to close.

    seq disambiguates PBS-sourced legs specifically: a PBS leg's dep_date
    is always blank (no real calendar date exists in that data — see
    pbs_leg_to_fos_leg's own docstring), and the SAME flight number+route
    recurs across dozens of different SEQs for any daily-flown city pair
    (confirmed against real bid-pack data: flight 625 EWR-LAX alone
    appears in 150+ different SEQs in one pack). Without this, generating
    "flight 625" from one trip's SEQ would silently find and overwrite
    the Leg row already open for a DIFFERENT trip's "flight 625" a pilot
    had generated earlier — the exact "same page shows a different flight
    depending on how you got there" bug this closes. Only enforced when
    BOTH sides actually carry a seq (a SimBrief-only leg has none, and
    that pairing-with-SimBrief merge is exactly what this function exists
    to allow — see the docstring above)."""
    flight_number = (flight_number or "").strip()
    if not flight_number:
        return None
    query = Leg.query.filter_by(user_id=current_user.id, flight_number=flight_number)
    def same_day(row):
        return duty_day is None or row.data.get("pbs_duty_day") in (None, duty_day)
    # There may be more than one same-number flight on the same date (even
    # within one duty day). Checking only .first() here used to merge the
    # second city pair into the first row and silently replace that leg.
    # Treat the route as part of the identity whenever the caller supplied
    # it, and inspect every exact-date candidate so an earlier unrelated row
    # cannot hide the correct one later in the result set.
    origin_icao = _airport_icao(origin) if origin else ""
    dest_icao = _airport_icao(destination) if destination else ""
    for exact in query.filter_by(dep_date=dep_date).all():
        same_route = (
            not origin or not destination
            or (_airport_icao(exact.data.get("origin", "")) == origin_icao
                and _airport_icao(exact.data.get("destination", "")) == dest_icao)
        )
        if same_route and same_day(exact) \
                and (not seq or not exact.data.get("seq") or exact.data.get("seq") == seq or _retained_pairing_row(seq, exact)):
            return exact
    if not origin or not destination:
        return None
    # origin/destination live inside the JSON data blob, not as real
    # columns (see models.Leg) — filter in Python, not filter_by(). Compare
    # ICAO-normalized: a PBS-pairing leg's origin/destination are the
    # pairing's raw 3-letter station codes, while a SimBrief-enriched leg
    # carries the OFP's 4-letter ICAO codes — a raw string compare ("PHX"
    # vs "KPHX") never matches, so this fallback would silently never fire
    # for the exact case it exists to catch.
    origin_icao, dest_icao = _airport_icao(origin), _airport_icao(destination)
    for row in query.all():
        if _airport_icao(row.data.get("origin", "")) == origin_icao \
                and _airport_icao(row.data.get("destination", "")) == dest_icao \
                and _dates_match(row.dep_date, dep_date) \
                and same_day(row) \
                and (not seq or not row.data.get("seq") or row.data.get("seq") == seq or _retained_pairing_row(seq, row)):
            return row
    return None


def _get_leg_row(leg_id):
    row = Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()
    return _fill_simbrief_departure_date(row)


def _get_leg(leg_id):
    """Plain owned record, after filling a missing matching SimBrief date."""
    row = _get_leg_row(leg_id)
    return {**row.data, "id": row.id} if row else None


def _save_leg(row, data):
    """Persist a leg dict back onto its row. JSON columns only pick up
    reassignment, not in-place mutation — always hand this a fresh dict
    built with {**row.data, ...}, never row.data[...] = ... directly."""
    data = dict(data)
    data.pop("id", None)
    row.data = data
    _refresh_turn_estimates(data.get("seq"))
    db.session.commit()
    return {**row.data, "id": row.id}


def _pbs_row():
    return PbsImport.query.filter_by(user_id=current_user.id).first()


def _pbs_sequences():
    row = _pbs_row()
    return row.sequences if row and row.sequences else []


def _pbs_meta():
    row = _pbs_row()
    return (row.meta if row else None) or {}


def _seq_pack_meta(seq):
    """Meta for one sequence — the pool-wide PbsImport.meta, overridden by
    this sequence's own pack stamp when it has one. Same precedence
    generate_from_pbs and get_pbs_sequence already apply (a single pool-wide
    meta goes stale once sequences from more than one pack share the pool)."""
    meta = dict(_pbs_meta())
    if seq.get("_pack_opr"):
        meta["operator"] = seq["_pack_opr"]
        meta["base"] = seq.get("_pack_base") or meta.get("base")
        meta["fleet"] = seq.get("_pack_fleet") or meta.get("fleet")
    return meta


def _recovery_route_data(seq):
    """The bid qualification survives recovery, even an all-domestic repair."""
    meta = _seq_pack_meta(seq)
    fleet = (seq.get("_pack_fleet") or meta.get("fleet") or "320/D").upper()
    opr = (seq.get("_pack_opr") or meta.get("operator") or "NAC").upper()
    # Library filenames use compact keys such as 320I/737D, while the
    # route-network CSV uses the qualified form 320/I/737/D.
    if "/" not in fleet and len(fleet) >= 2 and fleet[-1] in "DI":
        fleet = fleet[:-1] + "/" + fleet[-1]
    base, _, qualification = fleet.partition("/")
    if base in {"320", "737"}:
        fleet = base + "/D" + ("," + base + "/I" if qualification == "I" else "")
    network, ap = pairing_engine.get_route_data(fleet=fleet, opr=opr)
    if current_user and current_user.is_authenticated:
        def qualified(value):
            value = str(value or '').upper().replace(' ', '')
            if '/' not in value and len(value) > 1 and value[-1] in 'DI':
                value = value[:-1] + '/' + value[-1]
            if value in {'320', '737'}:
                value += '/D'
            return value
        allowed = {qualified(value) for value in fleet.split(',')}
        donors = []
        for other in _pbs_sequences():
            if str(other.get('seq')) == str(seq.get('seq')):
                continue
            other_meta = _seq_pack_meta(other)
            other_fleet = qualified(other_meta.get('fleet'))
            if other_meta.get('operator', '').upper() == opr and other_fleet in allowed:
                donors.append((other, other_fleet, opr, other_meta.get('base') or ''))
        aliases = allowed | {value.replace('/', '') for value in allowed}
        aliases |= {value.split('/')[0] for value in allowed
                    if value in {'320/D', '737/D'}}
        packs = (PairingPack.query.filter_by(opr=opr)
                 .filter(PairingPack.fleet.in_(sorted(aliases)))
                 .order_by(PairingPack.id).all())
        for pack in packs:
            pack_fleet = qualified(pack.fleet)
            if pack_fleet in allowed:
                donors.extend((other, pack_fleet, opr, pack.base)
                              for other in (pack.sequences or [])
                              if str(other.get('seq')) != str(seq.get('seq')))
        network = pairing_edit.add_pairing_flights(network, ap, donors)
    assigned_fleet = base + ('/' + qualification if qualification else '')
    return pairing_edit.with_pairing_legs(seq, ap, network, assigned_fleet, opr), ap


def _pairing_baseline_for_leg(leg):
    """The pairing fields for `leg` — seq first among them — looked up in
    this pilot's own PBS sequences, or None when nothing there matches it
    unambiguously.

    A SimBrief OFP has no `seq` field at all (see build_leg_from_sources):
    it carries day-of-ops detail for one flight, nothing about the trip that
    flight belongs to. So a re-import — a leg generated from a sequence in
    the app, edited on SimBrief, then loaded back in — rebuilds the leg from
    the OFP alone and comes back with no pairing linkage. That is invisible
    while _store_leg's merge happens to land on the same row (the existing
    seq survives), and shows up as a standalone leg the moment it doesn't:
    a date the pilot moved past _dates_match's one-day tolerance is enough.

    This re-derives the linkage from the same place it came from the first
    time — the pilot's own sequences, run through pbs_leg_to_fos_leg — so a
    re-imported leg is attached by the same rule as a freshly generated one
    rather than by a second, drifting mechanism.

    Matching is flight number + ICAO-normalized city pair, deliberately
    ignoring dates (the edit that detached the leg is usually a date change,
    and a bid pack has no calendar dates anyway). Two different sequences
    flying the same flight is genuinely ambiguous — real bid packs repeat a
    city pair across dozens of SEQs — so that resolves to the pilot's active
    sequence if one of them is it, and otherwise to nothing at all. Guessing
    would re-attach the leg to the wrong trip, which is worse than leaving
    it standalone."""
    flight_number = (leg.get("flight_number") or "").strip()
    origin, destination = _airport_icao(leg.get("origin", "")), _airport_icao(leg.get("destination", ""))
    if not flight_number or not origin or not destination:
        return None

    matches = []  # (sequence, duty day, pbs leg)
    for seq in _pbs_sequences():
        for day in seq.get("duty_days") or []:
            for pbs_leg in day.get("legs") or []:
                if (
                    (pbs_leg.get("flight_number") or "").strip() == flight_number
                    and _airport_icao(pbs_leg.get("origin", "")) == origin
                    and _airport_icao(pbs_leg.get("destination", "")) == destination
                ):
                    matches.append((seq, day, pbs_leg))
    if not matches:
        return None
    if len({s["seq"] for s, _, _ in matches}) > 1:
        matches = [m for m in matches if m[0]["seq"] == current_user.active_seq]
        if not matches:
            return None
    seq, day, pbs_leg = matches[0]  # a trip that flies the same leg twice is
    # still that one trip — the seq is right either way, and the first match
    # is as good a source as any for the day-level hotel/duty fields.

    # Position isn't in the OFP or the bid pack: it's the pilot's own. Reuse
    # whatever they were already flying this sequence as, falling back to the
    # sequence's first published position.
    flown_as = ""
    for row in Leg.query.filter_by(user_id=current_user.id).all():
        if row.data.get("seq") == seq["seq"] and row.data.get("position"):
            flown_as = row.data["position"]
            break
    position = flown_as or (seq["positions"][0] if seq.get("positions") else "")
    return pbs_parser.pbs_leg_to_fos_leg(_seq_pack_meta(seq), seq, day, pbs_leg, position)


_ofp_fetch_cache = {}  # simbrief_user -> (fetched_at, ofp_fields)
_OFP_CACHE_TTL = 15  # seconds — covers one "Generate & Cache All Legs" burst
# (several requests, same account, milliseconds apart) without re-fetching
# SimBrief's API once per leg for data that can't have changed between
# them; short enough that a genuinely fresh redispatch is still picked up
# well within the time it'd take to notice a stale card.


def _cached_ofp_fields(simbrief_user):
    now = time.monotonic()
    cached = _ofp_fetch_cache.get(simbrief_user)
    if cached and now - cached[0] < _OFP_CACHE_TTL:
        return cached[1]
    fields = simbrief_ofp.fetch_ofp_leg_fields(simbrief_user)
    _ofp_fetch_cache[simbrief_user] = (now, fields)
    return fields


_simbrief_date_failures = {}


def _fill_simbrief_departure_date(row):
    """Give an undated owned pairing flight its matching SimBrief date."""
    if row is None or (row.data or {}).get('dep_date'):
        return row
    user = str(current_user.default_simbrief_user or '').strip()
    if not user or time.monotonic() < _simbrief_date_failures.get(user, 0):
        return row
    record = row.data or {}
    try:
        fields = _cached_ofp_fields(user) or {}
    except Exception:
        _simbrief_date_failures[user] = time.monotonic() + _OFP_CACHE_TTL
        return row
    number = lambda value: str(value or '').strip().lstrip('0') or '0'
    if (not record.get('flight_number') or not record.get('origin') or not record.get('destination')
            or number(fields.get('flight_number')) != number(record['flight_number'])
            or _airport_icao(fields.get('origin')) != _airport_icao(record['origin'])
            or _airport_icao(fields.get('destination')) != _airport_icao(record['destination'])):
        return row
    raw = str(fields.get('dep_date') or '').strip()
    for fmt in ('%m/%d/%y', '%Y-%m-%d', '%m/%d/%Y'):
        try:
            departure = datetime.strptime(raw, fmt).strftime('%m/%d/%y')
            break
        except ValueError:
            continue
    else:
        return row
    row.data = {**record, 'dep_date': departure, 'date': departure,
                'departure_date_source': 'simbrief'}
    row.dep_date = departure
    db.session.commit()
    return row


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
def _keep_published_schedule(record, previous=None):
    """A redispatch updates estimates; it never replaces the schedule."""
    previous = previous or {}
    for scheduled, pairing, estimated in (
        ("sched_out", "pairing_sched_out", "est_out"),
        ("sched_in", "pairing_sched_in", "est_in"),
    ):
        baseline = previous.get(pairing) or record.get(pairing) or previous.get(scheduled)
        if baseline:
            # Some OFPs supply only scheduled clocks for the new dispatch.
            if not record.get(estimated):
                record[estimated] = record.get(scheduled) or baseline
            record[scheduled] = baseline
            if previous.get(pairing):
                record[pairing] = previous[pairing]


def _store_leg(leg, *, new_leg=False, existing=None):
    """Shared by /generate and the PBS import path: dedupe-or-insert + archive."""
    leg = {**DEFAULT_LEG, **leg}
    leg.pop("id", None)
    if existing is None and not new_leg:
        existing = _find(leg.get("flight_number"), leg.get("dep_date"), leg.get("origin"),
                         leg.get("destination"), leg.get("seq"), leg.get("pbs_duty_day"))
    if existing:
        _keep_published_schedule(leg, existing.data)
        # Merge, don't overwrite: neither a PBS re-import nor a SimBrief
        # regenerate carries every field the other source does (PBS has
        # seq/position/hotel/gates-from-AeroAPI; SimBrief has tail/crew/
        # weights but no seq at all), and DEFAULT_LEG backfills whatever a
        # given source omits with "" — so a blank incoming value means
        # "this source doesn't know," not "clear it." A field the caller
        # actually meant to blank isn't a real scenario in this app: every
        # merge here only ever adds day-of-ops detail on top of a pairing,
        # never intentionally erases it. This previously bit signed_in/
        # fit_for_duty (a regenerate flipping a real attestation back off)
        # and gates (a re-import wiping an applied AeroAPI/SimBrief gate);
        # generalizing it here instead of re-special-casing field by field
        # every time this bug class resurfaces (most recently: seq).
        merged = dict(existing.data)
        for key, value in leg.items():
            if value not in ("", None, [], {}):
                merged[key] = value
        # signed_in/fit_for_duty are real booleans, not blankable strings —
        # False is meaningful, not "unknown" — so they need their own OR
        # instead of the generic rule above (which would just re-apply
        # existing.data's own value for a False leg.get() and never let a
        # fresh sign-in actually clear an old one, which is fine, but was
        # already explicit here before the refactor — kept explicit).
        if "ofp_est_out_utc" in leg or "ofp_est_in_utc" in leg:
            for key in ("ofp_est_out_utc", "ofp_est_in_utc"):
                merged[key] = leg.get(key, "")
        # A CCI gate assignment supersedes the imported plan on redispatch.
        for key in ("dep_gate", "arr_gate"):
            if (existing.data.get(key + "_assigned") or
                    (existing.data.get("aero_suggestion") and existing.data.get(key))):
                merged[key] = existing.data.get(key, "")
        merged["signed_in"] = existing.data.get("signed_in") or leg.get("signed_in", False)
        merged["fit_for_duty"] = existing.data.get("fit_for_duty") or leg.get("fit_for_duty", False)
        _keep_published_schedule(merged, existing.data)
        # A genuine date slip: this merge just moved dep_date off whatever
        # it was a moment ago (both sides real dates, not "" -> a date,
        # which is just the leg's first-ever date assignment, not a
        # slip). Flags it for the Overview lockout popup instead of
        # silently accepting it — a day-late reroute like the reported
        # PHX-RNO-after-a-diversion case shouldn't quietly become "normal"
        # without the pilot confirming it. Left alone (not re-derived) when
        # no new slip is found this round, so an already-pending one
        # survives an unrelated field update.
        old_dep_date = (existing.data.get("dep_date") or "").strip()
        new_dep_date = (merged.get("dep_date") or "").strip()
        if old_dep_date and new_dep_date and old_dep_date != new_dep_date:
            merged["pending_date_slip"] = {
                "old_dep_date": old_dep_date, "new_dep_date": new_dep_date,
                "new_sched_out": merged.get("est_out", ""), "new_sched_in": merged.get("est_in", ""),
            }
        if existing.data.get("seq") != merged.get("seq") and _retained_pairing_row(merged.get("seq"), existing):
            merged["seq"] = existing.data["seq"]
        _release_identity_before = _release_identity(existing.data)
        existing.data = merged
        existing.flight_number = merged.get("flight_number")
        existing.dep_date = merged.get("dep_date")
        row = existing
        # PBS-sourced legs always start with dep_date="" (a bid pack is a
        # schedule pattern, never a real calendar date — see
        # pbs_leg_to_fos_leg), so two genuinely different pairings sharing a
        # flight number dedupe onto this same row via _find() above, and the
        # cached release (keyed only on leg id) would then belong to the
        # wrong flight.
        #
        # Scoped to a change of IDENTITY. This used to drop the cache on every
        # regeneration, so a release vanished as soon as the leg was rebuilt
        # for any reason at all — opening the flight on a second device, or
        # Pick Up re-caching the whole sequence — even though the flight was
        # unchanged. Identity is what the release is actually built from and
        # what _ofp_is_this_leg() checks; a different flight number, city pair
        # or date means a different flight and a genuinely stale release,
        # while a refreshed estimate or a signature does not.
        if _release_identity(merged) != _release_identity_before:
            cached = ReleaseCache.query.filter_by(leg_id=row.id).first()
            if cached:
                LOG.info(f"[RELEASE] leg {row.id} changed flight identity "
                         f"{_release_identity_before} -> {_release_identity(merged)}; "
                         f"dropping its cached release")
                db.session.delete(cached)
    else:
        _keep_published_schedule(leg)
        row = Leg(
            user_id=current_user.id, flight_number=leg.get("flight_number"),
            dep_date=leg.get("dep_date"), data=leg,
        )
        db.session.add(row)
        db.session.flush()  # populate row.id before we use it below
    current_user.current_leg_id = row.id
    _refresh_turn_estimates(row.data.get("seq"))
    db.session.commit()
    return {**row.data, "id": row.id}


@app.route("/fleet/catalog")
def fleet_catalog_api():
    operator = (request.args.get("operator") or "NAC").strip().upper()
    if operator not in fleet_catalog.SUPPORTED_OPERATORS:
        return jsonify({"error": "fleet directory is available for NAC and EMY"}), 400
    query = (request.args.get("q") or "").strip()
    fleet_code = (request.args.get("fleet_code") or "").strip().upper()
    if fleet_code:
        items = fleet_catalog.aircraft_for_fleet(operator, fleet_code)
        mode = "aircraft"
    else:
        items = fleet_catalog.search(operator, query) if query else fleet_catalog.groups(operator)
        mode = "aircraft" if query else "groups"
    return jsonify({
        "operator": operator,
        "mode": mode,
        "fleet_code": fleet_code,
        "items": items,
    })


@app.route("/fleet/match")
def fleet_match_api():
    operator = (request.args.get("operator") or "").strip().upper()
    match = fleet_catalog.match_aircraft(
        operator,
        fin=request.args.get("fin") or "",
        registration=request.args.get("registration") or "",
        fleet_code=request.args.get("fleet_code") or "",
        icao_type=request.args.get("icao_type") or "",
    )
    if not match:
        return jsonify({"error": "No NAC/EMY fleet record matched this aircraft."}), 404
    match = dict(match)
    if request.args.get("selcal_code"):
        match["selcal_code"] = (request.args.get("selcal_code") or "").strip().upper()
    return jsonify(match)


@app.route("/fleet/images/<path:filename>")
def fleet_image(filename):
    allowed = fleet_catalog.allowed_image(filename)
    if not allowed:
        return Response(status=404)
    return send_from_directory(fleet_catalog.FLEET_DIR, allowed, conditional=True)


@app.route("/generate", methods=["POST"])
def generate():
    payload = request.get_json(silent=True) or {}
    # A SimBrief-import generate (simbrief_user set, nothing else) almost
    # always lands on a fresh record — the OFP's real dep_date practically
    # never matches the "" dep_date a PBS/manual leg started with, so
    # _find() below can't dedupe them into one. Everything the PBS pairing
    # carries that a SimBrief OFP has no field for at all — seq, position,
    # base, duty/ground time, hotel/limo, gates applied via AeroAPI, any
    # signature/attestation already given, bookmarks — would otherwise be
    # silently orphaned on the old row while current_leg_id moves to this
    # new one. This was the reported "Import PBS -> pick leg -> SimBrief ->
    # Generate" bug: Current Flight coming back later missing the pairing
    # (seq/schedule) because only gates were ever carried forward, not the
    # rest of the PBS-only context.
    carry_from = payload.pop("carry_gates_from", None)
    from_simbrief = bool(payload.get("simbrief_user"))
    leg = build_leg_from_sources(payload)
    ofp_error = leg.pop("_ofp_error", None)
    if ofp_error and not leg.get("flight_number"):
        return jsonify({"error": f"couldn't load SimBrief OFP: {ofp_error}"}), 502
    standalone = None
    if carry_from:
        try:
            src_row = _get_leg_row(int(carry_from))
        except (TypeError, ValueError):
            src_row = None
        # Only trust carry_from's fields (saved docs, gates, hotel, the
        # pairing baseline, etc.) when it's genuinely the SAME real flight
        # as what just got built — not just "whatever leg id the client
        # happened to be viewing." carry_gates_from is sent unconditionally
        # by every SimBrief sync/regenerate call; if the pilot's SimBrief
        # account turns out to have a different flight on it than the one
        # they were viewing (e.g. the flight number got changed on
        # SimBrief's own dispatch page before generating), blindly copying
        # src_row's fields would leak that other flight's saved docs onto
        # this one — the reported "stray docs from other legs" bug.
        if (
            src_row
            and src_row.data.get("flight_number") == leg.get("flight_number")
            and _airport_icao(src_row.data.get("origin", "")) == _airport_icao(leg.get("origin", ""))
            and _airport_icao(src_row.data.get("destination", "")) == _airport_icao(leg.get("destination", ""))
        ):
            if (src_row.data.get("standalone_flight")
                    and _dates_match(src_row.dep_date, leg.get("dep_date"))
                    and _display_airline_iata(src_row.data.get("airline_iata") or src_row.data.get("airline_icao"))
                    in ("", _display_airline_iata(leg.get("airline_iata") or leg.get("airline_icao")))):
                standalone = src_row
            for key in ("dep_gate", "arr_gate"):
                if src_row.data.get(key + "_assigned") and _dates_match(src_row.dep_date, leg.get("dep_date")):
                    leg[key] = src_row.data.get(key, "")
                    leg[key + "_assigned"] = True
            for key in (
                "seq", "position", "base", "duty_time", "ground_time",
                "hotel_details", "limo_details", "dep_gate", "arr_gate",
                "aero_suggestion",
                "bookmarked_docs", "signed_in", "fit_for_duty",
                "pairing_sched_out", "pairing_sched_in", "pairing_fleet_type",
                "pbs_duty_day", "pbs_leg_index", "ffd_first_signed_at",
            ):
                if src_row.data.get(key) and not leg.get(key):
                    leg[key] = src_row.data[key]
    # Still no pairing linkage after all that: either this came in through
    # "Import from SimBrief" on Home (which sends no carry_gates_from at all),
    # or carry_from's same-flight guard above rightly declined. Look the leg
    # up in the pilot's own sequences instead — a re-imported leg belongs to
    # its trip just as much as a freshly generated one does, and the OFP it
    # was rebuilt from has no field that could say so.
    if from_simbrief and not standalone and not leg.get("seq"):
        pairing = _pairing_baseline_for_leg(leg)
        if pairing:
            # Only the fields a pairing owns and a SimBrief OFP has no
            # equivalent for — the same set carry_gates_from carries, minus
            # the ones that aren't the pairing's to give (gates, bookmarks,
            # signatures belong to the leg, not the trip). Everything both
            # sources describe (times, tail, load, fleet) is left to SimBrief:
            # it's the fresher one, and having it is why the pilot re-imported.
            for key in (
                "seq", "position", "base", "airline_iata", "equipment_type", "pairing_fleet_type",
                "duty_time", "ground_time", "mot", "hotel_details", "limo_details",
                "pairing_sched_out", "pairing_sched_in",
            ):
                if pairing.get(key) and not leg.get(key):
                    leg[key] = pairing[key]
    record = _store_leg(leg, existing=standalone)
    return jsonify({"fos_url": f"/fos/{record['id']}", "id": record["id"]})


# ---------------------------------------------------------------------------
# Standalone flights
# ---------------------------------------------------------------------------
@app.post("/flights/standalone")
def create_standalone_flight():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Enter the flight details."), 400

    def field(key):
        value = body.get(key)
        return value.strip().upper() if isinstance(value, str) else ""

    origin, destination = field("origin"), field("destination")
    flight_number, airline = field("flight_number"), field("airline")
    fleet_type, tail = field("fleet_type"), field("tail_number")
    clock, date = field("sched_out"), field("dep_date")
    route = " ".join(field("route").split())
    if not all(re.fullmatch(r"[A-Z0-9]{3,4}", code) for code in (origin, destination)):
        return jsonify(error="Enter a three-letter IATA or four-character ICAO airport code."), 400

    def resolve_airport(code):
        if len(code) == 4:
            return code
        return _bundled_iata_to_icao_airports().get(code) or _airport_icao(code)

    origin, destination = resolve_airport(origin), resolve_airport(destination)
    if len(origin) != 4 or len(destination) != 4:
        return jsonify(error="An airport could not be resolved. Try entering its ICAO code."), 400
    if origin == destination:
        return jsonify(error="Departure and arrival airports must be different."), 400
    if not re.fullmatch(r"[0-9]{1,4}[A-Z]?", flight_number):
        return jsonify(error="Enter a flight number with up to four digits and an optional suffix."), 400
    if not re.fullmatch(r"[A-Z0-9]{2,4}", fleet_type):
        return jsonify(error="Enter an aircraft type code such as MD11 or B738."), 400
    if airline and not re.fullmatch(r"[A-Z0-9]{2,3}", airline):
        return jsonify(error="Enter a two- or three-character airline code."), 400
    if tail and not re.fullmatch(r"[A-Z0-9][A-Z0-9-]{0,11}", tail):
        return jsonify(error="Check the aircraft registration."), 400
    if route and not re.fullmatch(r"[A-Z0-9 .+/\-]{1,1024}", route):
        return jsonify(error="Check the route for unsupported characters."), 400
    if clock and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock):
        return jsonify(error="Enter a valid local departure time."), 400
    try:
        if not re.fullmatch(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}", date):
            raise ValueError
        dep_date = datetime.strptime(date, "%Y-%m-%d").strftime("%m/%d/%y")
    except ValueError:
        return jsonify(error="Enter a valid departure date."), 400

    airline_key = "airline_icao" if len(airline) == 3 else "airline_iata"
    candidates = Leg.query.filter_by(user_id=current_user.id, flight_number=flight_number,
                                     dep_date=dep_date).all()
    for row in candidates:
        saved = row.data
        saved_airline = _display_airline_iata(saved.get("airline_iata") or saved.get("airline_icao"))
        if (not saved.get("seq") and _airport_icao(saved.get("origin")) == origin
                and _airport_icao(saved.get("destination")) == destination
                and saved_airline == _display_airline_iata(airline)):
            current_user.current_leg_id = row.id
            db.session.commit()
            return jsonify(id=row.id, fos_url=f"/fos/{row.id}", existing=True)

    record = _store_leg(dict(origin=origin, destination=destination, flight_number=flight_number,
                             dep_date=dep_date, sched_out=clock, route=route, standalone_flight=True,
                             fleet_type=fleet_type, tail_number=tail, **{airline_key: airline}),
                        new_leg=True)
    return jsonify(id=record["id"], fos_url=f"/fos/{record['id']}"), 201


# ---------------------------------------------------------------------------
# PBS pairing import — parses your crew pairing builder's bid-pack export
# ---------------------------------------------------------------------------
@app.route("/import-pbs", methods=["POST"])
def import_pbs():
    text = request.get_data(as_text=True)
    if not text or not text.strip():
        return jsonify({"error": "empty body — POST the raw PBS bid-pack text"}), 400
    meta = pbs_parser.parse_pbs_meta(text)
    sequences = pbs_parser.parse_pbs(text)
    if not sequences:
        return jsonify(error="No pairings found. Upload or paste a PBS text export; your existing trips have been kept."), 400
    row = _pbs_row()
    if not row:
        row = PbsImport(user_id=current_user.id)
        db.session.add(row)
    row.meta = meta
    row.sequences = sequences
    # A full PBS import replaces the active pool. If the previously selected
    # trip is absent from the new file, clear the pointer so My Trip cannot
    # continue rendering a pairing that the import just removed.
    imported_numbers = {s["seq"] for s in sequences}
    if current_user.active_seq and current_user.active_seq not in imported_numbers:
        current_user.active_seq = None
    db.session.commit()
    return jsonify({
        "meta": meta,
        "sequences_parsed": len(sequences),
        "legs_parsed": sum(len(d["legs"]) for s in sequences for d in s["duty_days"]),
    })


def _sequence_routing(seq):
    """Full station chain for a sequence — first leg's origin, then every
    leg's destination in order. Legs are contiguous (each leg's origin is
    the previous leg's destination, across duty-day boundaries too — a
    night stop just means a gap in time, not in the station chain), so this
    walk alone gives the whole routing without needing to dedupe anything."""
    stations = []
    for day in seq["duty_days"]:
        for leg in day["legs"]:
            if not stations:
                stations.append(leg["origin"])
            stations.append(leg["destination"])
    return stations


def _layover_indices(s):
    """Which positions in _sequence_routing(s)'s station chain are actual
    overnights — every day except the last ends in a layover. Indices, not
    station codes: a trip that overnights back at its own domicile (a real,
    if unusual, shape in this data — a duty period can end back at base
    with a HOTEL line before the next day's report) would otherwise have
    its domicile bolded everywhere the name recurs, including the trip's
    own origin/final destination, if this only matched by station name."""
    indices = []
    pos = 0  # stations[0] is the very first leg's origin; each leg after
    # that adds one more entry (its destination), so the cumulative leg
    # count through a day is exactly that day's last leg's index in
    # _sequence_routing(s)'s station list.
    days = s["duty_days"]
    for day in days[:-1]:
        pos += len(day["legs"])
        if day["legs"]:
            indices.append(pos)
    return indices


def _hhmm_int(v):
    """Plain int from a 4-digit HHMM string ("1145" -> 1145), or None."""
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _summarize_sequence(s):
    """The compact {seq, days, routing, ...} shape both /pbs/sequences and
    the pack-browsing routes list sequences with."""
    duty_days = s["duty_days"]
    first_day = duty_days[0]
    last_day = duty_days[-1]
    first_leg = first_day["legs"][0] if first_day["legs"] else None
    last_leg = last_day["legs"][-1] if last_day["legs"] else None
    try:
        _block_f = float(s.get("block") or 0)
    except (TypeError, ValueError):
        _block_f = 0.0
    # Real calendar-day span, NOT len(duty_days) — a 24+ hour layover can
    # swallow a whole "dead" day with no duty at all, which never gets its
    # own duty_days entry to count. See pbs_parser.sequence_calendar_days.
    num_days = pbs_parser.sequence_calendar_days(s)
    return {
        "seq": s["seq"], "days": num_days,
        "legs": sum(len(day["legs"]) for day in duty_days),
        "start_date": s.get("start_date"),
        "positions": s["positions"], "ops_per_period": s["ops_per_period"],
        "report": first_day["report"],
        # Last day's release, alongside first day's report above — lets the
        # pairing list show "on duty from X to Y" without opening the detail
        # view for every candidate.
        "release": last_day["release"],
        "release_day": pbs_parser.duty_release_calendar_day(last_day),
        "origin": first_leg["origin"] if first_leg else None,
        "final_destination": last_leg["destination"] if last_leg else None,
        "routing": _sequence_routing(s),
        "layover_indices": _layover_indices(s),
        # Pairing totals from the bid-pack's own TTL row — cumulative for
        # the whole trip, distinct from any one day's own block/tpay/tafb.
        "block": s.get("block"), "tpay": s.get("tpay"), "tafb": s.get("tafb"),
        # Block hours per day worked — the same "value density" metric
        # pairing_edit.py's recovery-candidate ranking already uses.
        "dacv": round(_block_f / num_days, 3) if num_days else 0.0,
    }


def _decorate_sequence(seq, operator_iata):
    """Full sequence detail with ICAO-decorated legs — the shape
    /pbs/sequences/<seq> and the pack sequence-detail route both return."""
    out = dict(seq)
    out["operator"] = _IATA_TO_ICAO.get(operator_iata, operator_iata)
    out["operator_iata"] = _display_airline_iata(operator_iata)
    # Real calendar-day span — see _summarize_sequence's own "days" field
    # and pbs_parser.sequence_calendar_days for why this isn't just
    # len(duty_days) (a 24+ hour layover can hide a whole dead day).
    out["days"] = pbs_parser.sequence_calendar_days(seq)
    out["duty_days"] = [
        {**day, "release_day": pbs_parser.duty_release_calendar_day(day), "legs": [
            {
                **leg,
                "origin_icao": _airport_icao(leg["origin"]),
                "destination_icao": _airport_icao(leg["destination"]),
                "fleet_type_icao": _fleet_type_icao(leg.get("equipment", "")),
            }
            for leg in day["legs"]
        ]}
        for day in seq["duty_days"]
    ]
    if seq.get("start_date"):
        start = datetime.strptime(seq["start_date"], "%Y-%m-%d").date()
        for day in out["duty_days"]:
            day["date"] = (start + timedelta(days=_trip_calendar_day(day) - 1)).isoformat()
    return out


def _seq_max_legs_per_day(s):
    return max((len(d["legs"]) for d in s["duty_days"]), default=0)


def _seq_has_red_eye(s):
    """Any leg departing in the 22:00-04:00 local window — the same
    heuristic approved for this in the earlier bid-layers design pass."""
    for day in s["duty_days"]:
        for leg in day["legs"]:
            dep_local = leg.get("dep_local") or ""
            if len(dep_local) == 4 and dep_local.isdigit():
                hour = int(dep_local[:2])
                if hour >= 22 or hour < 4:
                    return True
    return False


def _num_or_none(v):
    """float(v), or None for a blank/missing/unparseable value — same
    "tolerate anything, never throw" contract as _hhmm_int. properties
    dicts round-trip through JSON and arbitrary API callers, so a
    threshold showing up as a string (or junk) shouldn't 500 every layer
    in the list — just treat it as "no filter" instead of failing closed."""
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _layer_matches(seq, summary, properties):
    """True if `seq` (raw parsed sequence) satisfies a bid layer's saved
    filter criteria. `summary` is this seq's own _summarize_sequence()
    output, reused so routing/layover_indices aren't recomputed twice."""
    p = properties or {}

    def num(key):
        return _num_or_none(p.get(key))

    days = summary["days"]
    min_days, max_days = num("min_days"), num("max_days")
    if min_days is not None and days < min_days:
        return False
    if max_days is not None and days > max_days:
        return False
    block = float(summary.get("block") or 0)
    min_block, max_block = num("min_block"), num("max_block")
    if min_block is not None and block < min_block:
        return False
    if max_block is not None and block > max_block:
        return False
    tafb = float(summary.get("tafb") or 0)
    min_tafb, max_tafb = num("min_tafb"), num("max_tafb")
    if min_tafb is not None and tafb < min_tafb:
        return False
    if max_tafb is not None and tafb > max_tafb:
        return False
    tpay = float(summary.get("tpay") or 0)
    min_tpay, max_tpay = num("min_tpay"), num("max_tpay")
    if min_tpay is not None and tpay < min_tpay:
        return False
    if max_tpay is not None and tpay > max_tpay:
        return False
    max_legs = num("max_legs_per_day")
    if max_legs is not None and _seq_max_legs_per_day(seq) > max_legs:
        return False
    # Report (first day RPT) / Release (last day RLS) cutoffs — e.g. "5 day
    # trip, released by 1145". Both stored/compared as plain HHMM ints, no
    # real calendar date exists in this data so a straight numeric compare
    # is exactly as meaningful as the rest of this app's HHMM handling.
    report_val = _hhmm_int(summary.get("report"))
    min_report, max_report = num("min_report"), num("max_report")
    if min_report is not None and (report_val is None or report_val < min_report):
        return False
    if max_report is not None and (report_val is None or report_val > max_report):
        return False
    release_val = _hhmm_int(summary.get("release"))
    min_release, max_release = num("min_release"), num("max_release")
    if min_release is not None and (release_val is None or release_val < min_release):
        return False
    if max_release is not None and (release_val is None or release_val > max_release):
        return False
    # Tri-state: "any" (no filter, default) / "exclude" / "only". Reads
    # the new key first, falls back to the old boolean exclude_red_eye
    # for layers saved before this was a tri-state (still an "exclude"
    # meaning, so no data migration needed).
    red_eye_mode = p.get("red_eye")
    if red_eye_mode is None:
        red_eye_mode = "exclude" if p.get("exclude_red_eye") else "any"
    has_red_eye = _seq_has_red_eye(seq)
    if red_eye_mode == "exclude" and has_red_eye:
        return False
    if red_eye_mode == "only" and not has_red_eye:
        return False
    # Two independent axes: Layover Include is the strict, overnight-only
    # version ("I want to lay over in one of these cities"); Include/Avoid
    # are route-wide ("touches this station at all, same-day stop or
    # overnight, doesn't matter"). No route-wide "must overnight AND avoid"
    # pairing needed — Avoid already covers excluding a layover, since a
    # layover is itself a touch.
    layover_stations = {summary["routing"][i] for i in summary["layover_indices"]}
    layover_include = set(p.get("layover_include") or [])
    if layover_include and not (layover_stations & layover_include):
        return False
    route_stations = set(summary["routing"])
    include = set(p.get("include_stations") or [])
    if include and not (route_stations & include):
        return False
    avoid = set(p.get("avoid_stations") or [])
    if avoid and (route_stations & avoid):
        return False
    return True


# Each rule evaluates one field. Legacy rules without a separator use AND,
# and properties-only bids continue to use the original flat filter.
_CRITERION_VALUE_FOR = {
    "days": lambda seq, summary: summary["days"],
    "block": lambda seq, summary: _num_or_none(summary.get("block")) or 0.0,
    "tafb": lambda seq, summary: _num_or_none(summary.get("tafb")) or 0.0,
    "tpay": lambda seq, summary: _num_or_none(summary.get("tpay")) or 0.0,
    "report": lambda seq, summary: _hhmm_int(summary.get("report")),
    "release": lambda seq, summary: _hhmm_int(summary.get("release")),
    "legs_per_day": lambda seq, summary: _seq_max_legs_per_day(seq),
}
_STATION_CRITERIA = {"layover_include", "include_stations", "avoid_stations"}
# Equipment is per LEG, not per pairing — a trip can change aircraft between
# days — so both the filter and the search look at every leg's code.
_AC_CRITERIA = {"include_ac", "avoid_ac"}


def _sequence_ac_codes(seq):
    return {
        (leg.get("equipment") or "").strip().upper()
        for day in seq.get("duty_days") or []
        for leg in day.get("legs") or []
        if (leg.get("equipment") or "").strip()
    }


def _sequence_flight_numbers(seq):
    return {
        (leg.get("flight_number") or "").strip().upper()
        for day in seq.get("duty_days") or []
        for leg in day.get("legs") or []
        if (leg.get("flight_number") or "").strip()
    }


def _sequence_matches_query(seq, summary, q):
    """Free-text search over one pairing. One box, because a pilot looking
    for "LAX" or "320S" or "1704" should not first have to say which KIND of
    thing it is. Terms are ANDed, so "LAX 320S" means both.

    Understands, per term:
      SEQ number            exact or prefix on the sequence number
      station               any stop in the routing
      A-B                   a leg flown from A to B, in that order, plus the
                            pairing's own origin-destination
      AC code               any leg's equipment
      flight number         any leg's flight number
    """
    q = (q or "").strip().upper()
    if not q:
        return True
    routing = [str(x).upper() for x in summary.get("routing") or []]
    route_set = set(routing)
    pairs = {f"{a}-{b}" for a, b in zip(routing, routing[1:])}
    if routing:
        pairs.add(f"{routing[0]}-{routing[-1]}")
    acs = _sequence_ac_codes(seq)
    flts = _sequence_flight_numbers(seq)
    seq_no = str(summary.get("seq") or "").upper()

    for term in q.replace(",", " ").split():
        if "-" in term and term in pairs:
            continue
        if term in route_set or term in acs or term in flts:
            continue
        if seq_no == term or seq_no.startswith(term):
            continue
        # Partial equipment ("320" finding 320S/320N) and partial flight
        # numbers, which is how people actually half-remember them.
        if any(a.startswith(term) for a in acs) or any(f.startswith(term) for f in flts):
            continue
        return False
    return True



def _criterion_matches(seq, summary, criterion):
    """One layer's single criterion against one sequence. Unknown fields and
    blank/unparseable values pass rather than fail — an incomplete layer the
    pilot is still building shouldn't silently zero out their whole list."""
    c = criterion or {}
    field = c.get("field")
    value = c.get("value")

    if field == "red_eye":
        mode = value or "any"
        if mode == "any":
            return True
        has_red_eye = _seq_has_red_eye(seq)
        return has_red_eye if mode == "only" else not has_red_eye

    if field in {"qualification_held", "qualification_tag"}:
        selected = value if isinstance(value, list) else ([value] if value else [])
        if not selected:
            return True
        tags = summary.get("qualifications") or []
        if field == "qualification_tag":
            return bool(set(selected) & set(tags))
        tier = summary.get("qualification_tier")
        requirements = [*tags, *([tier] if tier else [])]
        return bool(requirements and can_cover(requirements, selected))

    if field in {"fleet_division", "qualification_path"}:
        wanted = {str(code).replace(" ", "").upper() for code in (value or [])}
        if field == "fleet_division":
            return not wanted or "ALL" in wanted or summary.get("division_code") in wanted
        tier = summary.get("qualification_tier")
        available = {str(tier)} if tier else set()
        available.update(f"{tier}>{tag}" for tag in summary.get("qualifications", []) if tier)
        return not wanted or "ALL" in wanted or bool(available & wanted)

    if field in {"division", "qualification"}:
        wanted = {str(code).strip().upper() for code in (value or []) if str(code).strip()}
        available = {summary.get(field)}
        if field == "qualification":
            available.update(str(code).upper() for code in seq.get("qualifications") or [])
        return not wanted or bool(available & wanted)

    if field in _STATION_CRITERIA:
        wanted = {s.strip().upper() for s in (value or []) if s and s.strip()}
        if not wanted:
            return True
        if field == "layover_include":
            # Strict overnight-only sense, vs include/avoid's route-wide
            # "touches this stop at all" — same two axes the flat form had.
            layovers = {summary["routing"][i] for i in summary["layover_indices"]}
            return bool(layovers & wanted)
        route = set(summary["routing"])
        return bool(route & wanted) if field == "include_stations" else not (route & wanted)

    if field in _AC_CRITERIA:
        wanted = {a.strip().upper() for a in (value or []) if a and a.strip()}
        if not wanted:
            return True
        flown = _sequence_ac_codes(seq)
        # Prefix, so "320" covers 320S/320N/320D without listing each — the
        # 4-character sub-fleet codes are what the packs carry now.
        hit = any(any(a.startswith(w) for a in flown) for w in wanted)
        return hit if field == "include_ac" else not hit

    getter = _CRITERION_VALUE_FOR.get(field)
    if getter is None:
        return True
    threshold = _num_or_none(value)
    if threshold is None:
        return True
    actual = getter(seq, summary)
    if actual is None:
        return False
    op = c.get("op") or "min"
    if op == "max":
        return actual <= threshold
    if op == "exact":
        return actual == threshold
    return actual >= threshold


def _criterion_is_active(criterion):
    return criterion.get("value", True) not in (None, "", [], "any")


def _criterion_groups(criteria):
    """AND binds within each alternative. Incomplete rows add no constraint."""
    group = []
    for criterion in criteria or []:
        if criterion.get("join") == "or" and group:
            yield group
            group = []
        if _criterion_is_active(criterion):
            group.append(criterion)
    if group:
        yield group


def _criteria_matches(seq, summary, criteria):
    groups = list(_criterion_groups(criteria))
    return not groups or any(
        all(_criterion_matches(seq, summary, c) for c in group) for group in groups
    )


def _layer_matches_any(seq, summary, layer_or_props):
    """Dispatch for either layer shape. A layer with a `criteria` list uses
    the ordered stack; anything else falls back to the legacy flat
    `properties` dict, so layers saved before this change keep matching
    exactly as they did with no migration step."""
    if isinstance(layer_or_props, dict) and layer_or_props.get("criteria") is not None:
        return _criteria_matches(seq, summary, layer_or_props.get("criteria"))
    props = (layer_or_props or {}).get("properties", layer_or_props) if isinstance(layer_or_props, dict) else layer_or_props
    return _layer_matches(seq, summary, props)


def _layer_funnel(sequences_by_pack, criteria):
    """Match counts for each prefix, reusing survivors within each alternative."""
    counts = []
    candidates = list(enumerate(sequences_by_pack))
    survivors = candidates
    completed = set()
    active = has_alternative = False
    for criterion in criteria or []:
        if criterion.get("join") == "or" and active:
            has_alternative = True
            completed.update(index for index, _ in survivors)
            survivors = [(index, pair) for index, pair in candidates if index not in completed]
            active = False
        if _criterion_is_active(criterion):
            survivors = [(index, (seq, summary)) for index, (seq, summary) in survivors
                         if _criterion_matches(seq, summary, criterion)]
            active = True
        counts.append(len(completed) + (len(survivors) if active else 0)
                      if has_alternative or active else len(candidates))
    return counts


def _bid_layer(layer_id):
    return next((l for l in (current_user.bid_layers or []) if l["id"] == layer_id), None)


# "(ALL)" as a value for opr/base/fleet — a layer (or a preview) can span
# every pack on that dimension instead of being pinned to one exact pack,
# e.g. every base for one operator/fleet, or genuinely every pack there
# is. Bare string sentinel (not None) so it round-trips through the same
# plain-string opr/base/fleet fields every other pack-scoped route uses.
ALL_SCOPE = "ALL"


def _packs_for_scope(opr, base, fleet):
    q = PairingPack.query
    if opr and opr != ALL_SCOPE:
        q = q.filter_by(opr=opr.upper())
    if base and base != ALL_SCOPE:
        q = q.filter_by(base=base.upper())
    if fleet and fleet != ALL_SCOPE:
        family, _, division = fleet.upper().partition("/")
        if division in {"D", "I", ALL_SCOPE}:
            eqp, _ = scheduling_eqp(family)
            codes = []
            for (code,) in q.with_entities(PairingPack.fleet).distinct():
                code_eqp, code_division = scheduling_eqp(code)
                if (family == ALL_SCOPE or eqp == code_eqp) and (division == ALL_SCOPE or division == code_division):
                    codes.append(code)
            q = q.filter(PairingPack.fleet.in_(codes))
        else:
            q = q.filter_by(fleet=fleet.upper())
    return q.all()


def _bid_sequence_summary(seq, pack):
    summary = _summarize_sequence(seq)
    eqp, division = scheduling_eqp(pack.fleet)
    package = position(pack.base, pack.fleet) if pack.opr.upper() == "NAC" else None
    tags = list(dict.fromkeys(tag.upper() for tag in (seq.get("qualifications") or [])))
    if pack.opr.upper() == "NAC" and "HND" in summary.get("routing", []) and "AP" not in tags:
        tags.append("AP")
    return {**summary, "opr": pack.opr, "base": pack.base, "fleet": pack.fleet,
            "division": pack.opr.upper(), "qualification": division,
            "eqp": eqp, "division_code": division, "qualification_tier": package[0] if package else None,
            "qualifications": tags}


def _scope_sequences(opr, base, fleet):
    """Every (sequence, summary) pair in scope, or None when the scope
    resolves to no packs at all. Summaries are built once here so a funnel
    pass (which re-tests the same sequences at every depth) never re-runs
    _summarize_sequence per layer."""
    cache = g.setdefault("bid_scope_sequences", {})
    key = (opr, base, fleet)
    if key in cache:
        return cache[key]
    packs = _packs_for_scope(opr, base, fleet)
    if not packs:
        return None
    cache[key] = [(s, _bid_sequence_summary(s, pack)) for pack in packs for s in (pack.sequences or [])]
    return cache[key]


def _count_layer_matches(opr, base, fleet, layer_or_props):
    """Shared by the layer list (persisted layers) and the live preview (a
    not-yet-saved layer) — one pass over every pack the scope resolves to
    (one pack in the common case, more when any of opr/base/fleet is
    ALL_SCOPE)."""
    scoped = _scope_sequences(opr, base, fleet)
    if scoped is None:
        return None
    return sum(1 for seq, summary in scoped if _layer_matches_any(seq, summary, layer_or_props))


@app.route("/pbs/layers/preview", methods=["POST"])
def preview_bid_layer():
    """Count matching pairings for each rule prefix in the unsaved bid."""
    body = request.get_json(silent=True) or {}
    opr = (body.get("opr") or "").strip().upper()
    base = (body.get("base") or "").strip().upper()
    fleet = (body.get("fleet") or "").strip().upper()
    if not opr or not base or not fleet:
        return jsonify({"error": "opr, base, and fleet are all required"}), 400
    criteria = body.get("criteria") or []
    scoped = _scope_sequences(opr, base, fleet)
    if scoped is None:
        return jsonify({"error": "no pack found for that operator/base/fleet"}), 404
    funnel = _layer_funnel(scoped, criteria)
    return jsonify({
        "count": funnel[-1] if funnel else len(scoped),
        "funnel": funnel,
        "total_in_scope": len(scoped),
    })


@app.route("/pbs/layers")
def list_bid_layers():
    layers = [{**layer, "eqp": scheduling_eqp(layer["fleet"])[0],
               "division": scheduling_eqp(layer["fleet"])[1]}
              for layer in (current_user.bid_layers or [])]
    # The navigation list should be available without scanning every bid
    # pack. Exact live counts are still requested by legacy/API clients.
    if request.args.get("counts") == "0":
        return jsonify([{**layer, "count": None} for layer in layers])
    out = []
    for layer in layers:
        count = _count_layer_matches(layer["opr"], layer["base"], layer["fleet"], layer)
        out.append({**layer, "count": count or 0})
    return jsonify(out)


@app.route("/pbs/layers", methods=["POST"])
def create_bid_layer():
    body = request.get_json(silent=True) or {}
    name = (body.get("name") or "").strip()
    opr = (body.get("opr") or "").strip().upper()
    base = (body.get("base") or "").strip().upper()
    fleet = (body.get("fleet") or "").strip().upper()
    if not name or not opr or not base or not fleet:
        return jsonify({"error": "name, opr, base, and fleet are all required"}), 400
    if not _packs_for_scope(opr, base, fleet):
        return jsonify({"error": "no pack found for that operator/base/fleet"}), 404
    layer = {
        "id": uuid.uuid4().hex[:8], "name": name,
        "opr": opr, "base": base, "fleet": fleet,
        "criteria": body.get("criteria") or [],
    }
    layers = list(current_user.bid_layers or [])
    layers.append(layer)
    current_user.bid_layers = layers
    db.session.commit()
    return jsonify(layer)


@app.route("/pbs/layers/<layer_id>", methods=["PUT"])
def update_bid_layer(layer_id):
    layers = current_user.bid_layers or []
    idx = next((i for i, l in enumerate(layers) if l["id"] == layer_id), None)
    if idx is None:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    # Build a NEW dict rather than mutating layers[idx] in place — bid_layers
    # is a plain (unwrapped) JSON column, so SQLAlchemy only notices a
    # change via a genuinely different value on attribute assignment.
    # layers[idx] is the same dict object already referenced by
    # current_user.bid_layers; mutating its fields in place and then
    # reassigning current_user.bid_layers = layers left old/new comparing
    # equal (the "old" side had already been mutated too, same object) —
    # the update silently never persisted, even though this route's own
    # response looked correct (it just echoed the in-memory dict).
    updated = dict(layers[idx])
    if "name" in body:
        updated["name"] = (body.get("name") or "").strip() or updated["name"]
    if "properties" in body:
        updated["properties"] = body.get("properties") or {}
    if "criteria" in body:
        # Saving a criteria stack retires this layer's legacy flat
        # properties dict — leaving both would make which one actually
        # filters depend on _layer_matches_any's precedence rather than on
        # anything the pilot can see in the form.
        updated["criteria"] = body.get("criteria") or []
        updated.pop("properties", None)
    # Saved layers used to lock opr/base/fleet at creation — a real bid
    # sometimes needs a rescoped layer (moved to a different fleet, or
    # widened to ALL) without losing its saved filters/name/position.
    if "opr" in body or "base" in body or "fleet" in body:
        new_opr = (body.get("opr") or updated["opr"]).strip().upper()
        new_base = (body.get("base") or updated["base"]).strip().upper()
        new_fleet = (body.get("fleet") or updated["fleet"]).strip().upper()
        if not _packs_for_scope(new_opr, new_base, new_fleet):
            return jsonify({"error": "no pack found for that operator/base/fleet"}), 404
        updated["opr"], updated["base"], updated["fleet"] = new_opr, new_base, new_fleet
    new_layers = list(layers)
    new_layers[idx] = updated
    current_user.bid_layers = new_layers
    db.session.commit()
    return jsonify(updated)


@app.route("/pbs/layers/<layer_id>", methods=["DELETE"])
def delete_bid_layer(layer_id):
    layers = list(current_user.bid_layers or [])
    remaining = [l for l in layers if l["id"] != layer_id]
    if len(remaining) == len(layers):
        return jsonify({"error": "not found"}), 404
    current_user.bid_layers = remaining
    db.session.commit()
    return jsonify({"ok": True})


_SORT_KEYS = {"seq", "days", "block", "tafb", "tpay", "report", "release", "dacv", "legs"}


def _sort_summaries(summaries, sort):
    """sort is a key name from _SORT_KEYS, optionally prefixed "-" for
    descending (e.g. "-block"). Missing/non-numeric values sort last
    regardless of direction, rather than crashing or landing first."""
    if not sort:
        return summaries
    desc = sort.startswith("-")
    key = sort[1:] if desc else sort
    if key not in _SORT_KEYS:
        return summaries

    def sort_val(s):
        v = s.get(key)
        try:
            fv = float(v)
            return (0, -fv if desc else fv)
        except (TypeError, ValueError):
            return (1, 0.0)
    return sorted(summaries, key=sort_val)


@app.route("/pbs/layers/<layer_id>/pairings")
def list_bid_layer_pairings(layer_id):
    layer = _bid_layer(layer_id)
    if not layer:
        return jsonify({"error": "not found"}), 404
    scoped = _scope_sequences(layer["opr"], layer["base"], layer["fleet"])
    if scoped is None:
        return jsonify({"error": "no pack found for that operator/base/fleet"}), 404
    _q = request.args.get("q") or ""
    matches = [summary for seq, summary in scoped
               if _layer_matches_any(seq, summary, layer)
               and _sequence_matches_query(seq, summary, _q)]
    matches = _sort_summaries(matches, request.args.get("sort"))
    return jsonify({
        "layer": layer,
        "q": _q,
        "pairings": matches,
        # Empty for a legacy properties-only layer, which has no stack to
        # walk — the frontend only renders a funnel when there is one.
        "funnel": _layer_funnel(scoped, layer.get("criteria") or []),
        "total_in_scope": len(scoped),
    })


# ---------------------------------------------------------------------------
# Company documents — instance-wide PDFs (ops manuals, bulletins, revisions)
# published by an admin and acknowledged by every pilot.
#
# Same "upload once, everyone sees it" model as PairingPack, with one hard
# difference: publishing forces an acknowledgement on every other pilot, so
# unlike pack import (honor system, user_id audit-only) this is gated on a
# real User.is_admin. Uploads come through upload_docs.py, mirroring
# bulk_import_packs.py.
# ---------------------------------------------------------------------------
# Base64 inflates by ~4/3, and the whole payload is JSON-parsed in memory on
# a small Railway dyno — cap the decoded PDF rather than letting an
# accidental 200MB upload take the process down.
MAX_DOC_BYTES = 25 * 1024 * 1024


def _admin_required(action="publish documents"):
    """None when the caller is an admin, else a ready-to-return 403 naming
    what they were trying to do — a stats request refused with "only an
    admin can publish documents" reads like a bug in the caller."""
    if bool(getattr(current_user, "is_admin", False)):
        return None
    return jsonify({"error": f"only an admin can {action}"}), 403


def _doc_slug(filename):
    """Stable cross-revision identity from the filename — lowercased, no
    extension, non-alphanumerics collapsed to '-'. Re-uploading
    "FOM-Rev-12.pdf" over "FOM Rev 12.PDF" is the same document."""
    stem = re.sub(r"\.pdf$", "", (filename or "").strip(), flags=re.I)
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "document"


def _doc_summary(doc, acked_ids):
    return {
        "id": doc.id, "slug": doc.slug, "title": doc.title,
        "filename": doc.filename, "category": doc.category or "",
        "revision": doc.revision, "size_bytes": doc.size_bytes or 0,
        "uploaded_at": doc.uploaded_at.isoformat() if doc.uploaded_at else "",
        "acknowledged": doc.id in acked_ids,
    }


def _acked_doc_ids():
    return {
        a.document_id for a in
        DocumentAck.query.filter_by(user_id=current_user.id).all()
    }


def _unacked_doc_count():
    """Drives the blocking banner. Counts documents this pilot has no ack
    row for — a revision bump deletes that document's acks, so a revised
    doc comes back into this count automatically."""
    total = Document.query.count()
    if not total:
        return 0
    return total - DocumentAck.query.filter_by(user_id=current_user.id).count()


@app.route("/docs/list")
def list_documents():
    acked = _acked_doc_ids()
    docs = Document.query.order_by(Document.uploaded_at.desc()).all()
    return jsonify({
        "documents": [_doc_summary(d, acked) for d in docs],
        "unacknowledged": _unacked_doc_count(),
        "is_admin": bool(getattr(current_user, "is_admin", False)),
    })


@app.route("/docs/<int:doc_id>/pdf")
def document_pdf(doc_id):
    doc = db.session.get(Document, doc_id)
    if not doc:
        return jsonify({"error": "not found"}), 404
    acked = _acked_doc_ids()
    return jsonify({**_doc_summary(doc, acked), "pdf_b64": doc.pdf_b64})


@app.route("/docs/<int:doc_id>/ack", methods=["POST"])
def acknowledge_document(doc_id):
    doc = db.session.get(Document, doc_id)
    if not doc:
        return jsonify({"error": "not found"}), 404
    existing = DocumentAck.query.filter_by(document_id=doc_id, user_id=current_user.id).first()
    acknowledged_at = datetime.now(timezone.utc).isoformat()
    if existing:
        # Idempotent — re-acknowledging just refreshes the recorded
        # revision/timestamp rather than erroring or duplicating the row.
        existing.revision, existing.acknowledged_at = doc.revision, acknowledged_at
    else:
        db.session.add(DocumentAck(
            document_id=doc_id, user_id=current_user.id,
            revision=doc.revision, acknowledged_at=acknowledged_at,
        ))
    db.session.commit()
    LOG.info(f"DOC ACK doc={doc_id} rev={doc.revision} user={current_user.username} at={acknowledged_at}")
    return jsonify({"ok": True, "acknowledged_at": acknowledged_at, "unacknowledged": _unacked_doc_count()})


@app.route("/docs/import", methods=["POST"])
def import_document():
    """Body: {title, filename, pdf_b64, category}. Re-uploading the same
    slug replaces that document in place, bumps its revision, and clears
    its acknowledgements so every pilot has to acknowledge the new
    revision — the whole point of versioning these."""
    denied = _admin_required()
    if denied:
        return denied
    body = request.get_json(silent=True) or {}
    filename = (body.get("filename") or "").strip()
    pdf_b64 = (body.get("pdf_b64") or "").strip()
    title = (body.get("title") or "").strip() or re.sub(r"\.pdf$", "", filename, flags=re.I)
    if not filename or not pdf_b64:
        return jsonify({"error": "filename and pdf_b64 are both required"}), 400
    try:
        raw = base64.b64decode(pdf_b64, validate=True)
    except Exception:
        return jsonify({"error": "pdf_b64 is not valid base64"}), 400
    if not raw.startswith(b"%PDF"):
        return jsonify({"error": "that file isn't a PDF"}), 400
    if len(raw) > MAX_DOC_BYTES:
        return jsonify({"error": f"PDF is {len(raw) // (1024*1024)}MB — the limit is {MAX_DOC_BYTES // (1024*1024)}MB"}), 413

    slug = _doc_slug(filename)
    doc = Document.query.filter_by(slug=slug).first()
    if doc:
        doc.title, doc.filename = title, filename
        doc.category = (body.get("category") or "").strip() or None
        doc.pdf_b64, doc.size_bytes = pdf_b64, len(raw)
        doc.revision += 1
        doc.uploaded_by, doc.uploaded_at = current_user.id, datetime.now(timezone.utc)
        DocumentAck.query.filter_by(document_id=doc.id).delete()
    else:
        doc = Document(
            slug=slug, title=title, filename=filename,
            category=(body.get("category") or "").strip() or None,
            pdf_b64=pdf_b64, size_bytes=len(raw), revision=1,
            uploaded_by=current_user.id,
        )
        db.session.add(doc)
    db.session.commit()
    LOG.info(f"DOC PUBLISH slug={slug} rev={doc.revision} by={current_user.username} bytes={len(raw)}")
    return jsonify({
        "id": doc.id, "slug": doc.slug, "title": doc.title,
        "revision": doc.revision, "size_bytes": doc.size_bytes,
        "acks_cleared": doc.revision > 1,
    })


@app.route("/docs/sync", methods=["POST"])
def sync_documents():
    """Body: {"slugs": [...], "dry_run": bool}. Makes the published set
    match the uploader's folder by deleting every document whose slug is
    NOT in the list.

    Import on its own is add-or-update, so a file deleted from data/DOCS
    stayed published forever with nothing in the app to say it was stale —
    the reported "it caches old deleted ones". This is the other half.

    Two deliberate guards, because this deletes PDFs that exist nowhere
    else once removed (documents live in the database, not in the deployed
    code):
      * An empty slug list is refused outright. That is what an upload run
        against the wrong directory looks like, and honouring it would wipe
        every published document.
      * dry_run returns exactly what WOULD go without touching anything,
        so the uploader can show the list and ask before doing it.
    """
    denied = _admin_required("sync documents")
    if denied:
        return denied
    body = request.get_json(silent=True) or {}
    slugs = body.get("slugs")
    if not isinstance(slugs, list) or not slugs:
        return jsonify({"error": "slugs must be a non-empty list — refusing to "
                                 "delete every document"}), 400
    keep = {_doc_slug(str(x)) for x in slugs}
    doomed = [d for d in Document.query.order_by(Document.title).all() if d.slug not in keep]
    removed = [{"id": d.id, "slug": d.slug, "title": d.title, "filename": d.filename}
               for d in doomed]
    if body.get("dry_run"):
        return jsonify({"would_remove": removed, "kept": len(keep)})
    for d in doomed:
        DocumentAck.query.filter_by(document_id=d.id).delete()
        db.session.delete(d)
    db.session.commit()
    return jsonify({"removed": removed, "kept": len(keep)})


@app.route("/docs/<int:doc_id>", methods=["DELETE"])
def delete_document(doc_id):
    denied = _admin_required("delete documents")
    if denied:
        return denied
    doc = db.session.get(Document, doc_id)
    if not doc:
        return jsonify({"error": "not found"}), 404
    DocumentAck.query.filter_by(document_id=doc_id).delete()
    db.session.delete(doc)
    db.session.commit()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Admin stats — roster, activity, and document-acknowledgement compliance.
# Read-only; the only thing here that can change state is nothing at all.
# ---------------------------------------------------------------------------
def _iso(dt):
    return dt.isoformat() if dt else ""


@app.route("/admin/stats")
def admin_stats():
    denied = _admin_required("view crew stats")
    if denied:
        return denied

    users = User.query.order_by(User.username).all()
    docs = Document.query.order_by(Document.uploaded_at.desc()).all()
    user_count = len(users)

    # One grouped query per table instead of per-user counts in a loop —
    # this page is small today but it's the kind of thing that quietly
    # becomes N+1 once there's a real crew list.
    def _counts(model, col):
        return dict(
            db.session.query(col, db.func.count()).group_by(col).all()
        )

    legs_by_user = _counts(Leg, Leg.user_id)
    sigs_by_user = _counts(SignatureLog, SignatureLog.user_id)
    trips_by_user = _counts(TripCheckIn, TripCheckIn.user_id)
    acks_by_user = _counts(DocumentAck, DocumentAck.user_id)

    roster = [{
        "id": u.id,
        "username": u.username,
        "is_admin": bool(u.is_admin),
        "created_at": _iso(u.created_at),
        "last_seen": _iso(u.last_seen),
        "timezone": u.timezone or "",
        "active_seq": u.active_seq or "",
        "legs": legs_by_user.get(u.id, 0),
        "signings": sigs_by_user.get(u.id, 0),
        "trip_checkins": trips_by_user.get(u.id, 0),
        "docs_acked": acks_by_user.get(u.id, 0),
        "docs_outstanding": len(docs) - acks_by_user.get(u.id, 0),
    } for u in users]

    # Compliance is per document: who has signed off on the CURRENT
    # revision. A re-upload deletes that document's acks, so anyone
    # missing here genuinely hasn't acknowledged what's published now.
    acks_by_doc = {}
    for a in DocumentAck.query.all():
        acks_by_doc.setdefault(a.document_id, {})[a.user_id] = a
    by_id = {u.id: u for u in users}
    documents = []
    for d in docs:
        acked = acks_by_doc.get(d.id, {})
        documents.append({
            "id": d.id, "title": d.title, "revision": d.revision,
            "category": d.category or "",
            "uploaded_at": _iso(d.uploaded_at),
            "acked_count": len(acked), "user_count": user_count,
            "acknowledged": sorted(
                ({"username": by_id[uid].username, "at": a.acknowledged_at}
                 for uid, a in acked.items() if uid in by_id),
                key=lambda r: r["username"],
            ),
            "outstanding": sorted(u.username for u in users if u.id not in acked),
        })

    return jsonify({"users": roster, "documents": documents, "user_count": user_count})


@app.route("/admin/users/<int:user_id>")
def admin_user_detail(user_id):
    denied = _admin_required("view crew stats")
    if denied:
        return denied
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "not found"}), 404

    legs = (Leg.query.filter_by(user_id=user_id)
            .order_by(Leg.created_at.desc()).limit(25).all())
    sigs = (SignatureLog.query.filter_by(user_id=user_id)
            .order_by(SignatureLog.id.desc()).limit(25).all())
    trips = (TripCheckIn.query.filter_by(user_id=user_id)
             .order_by(TripCheckIn.id.desc()).limit(25).all())
    acked = {a.document_id: a for a in DocumentAck.query.filter_by(user_id=user_id).all()}

    return jsonify({
        "user": {
            "id": user.id, "username": user.username,
            "is_admin": bool(user.is_admin),
            "created_at": _iso(user.created_at), "last_seen": _iso(user.last_seen),
            "timezone": user.timezone or "", "active_seq": user.active_seq or "",
            "simbrief_user": user.default_simbrief_user or "",
        },
        "legs": [{
            "id": l.id, "flight_number": l.data.get("flight_number", ""),
            "origin": l.data.get("origin", ""), "destination": l.data.get("destination", ""),
            "seq": l.data.get("seq", ""), "created_at": _iso(l.created_at),
            "fit_for_duty": bool(l.data.get("fit_for_duty")),
        } for l in legs],
        "signings": [{
            "flight_number": s.flight_number or "", "dep_date": s.dep_date or "",
            "signed_at": s.signed_at or "",
        } for s in sigs],
        "trip_checkins": [{"seq": t.seq, "signed_at": t.signed_at or ""} for t in trips],
        "documents": [{
            "title": d.title, "revision": d.revision,
            "acknowledged": d.id in acked,
            "at": acked[d.id].acknowledged_at if d.id in acked else "",
        } for d in Document.query.order_by(Document.uploaded_at.desc()).all()],
    })


@app.route("/docs")
def docs_root():
    """The Docs tab's own leg-independent root, same pattern as
    /schedule — company documents aren't scoped to any one flight, and the
    acknowledgement banner has to be reachable with no leg loaded."""
    return Response(render_fos_html({"id": ""}, default_view="doclocker"), mimetype="text/html")


@app.route("/pbs/sequences")
def list_pbs_sequences():
    return jsonify([
        {**_summarize_sequence(s), "active": s["seq"] == current_user.active_seq,
         "calendar": _trip_calendar_strip(s)}
        for s in _pbs_sequences()
    ])


@app.route("/pbs/sequences", methods=["DELETE"])
def clear_pbs_sequences():
    """Clears this pilot's whole PBS import — the "start over" option
    alongside deleting one sequence at a time below."""
    row = _pbs_row()
    if row:
        db.session.delete(row)
        current_user.active_seq = None
        db.session.commit()
    return jsonify({"ok": True})


@app.route("/pbs/sequences/tidy", methods=["POST"])
def tidy_pbs_sequences():
    """Bulk-declutters 'My Trips' — drops every promoted/pasted sequence
    from the active pool EXCEPT ones bookmarked in the Pairing Library
    (User.saved_pairings) or already flown at least one leg of (a real Leg
    row stamped with that seq number — "cached" via Generate/Generate &
    Cache All Legs). Leaves in-progress and saved-for-later trips alone,
    clears everything else a pilot promoted-then-forgot-about."""
    row = _pbs_row()
    if not row or not row.sequences:
        return jsonify({"ok": True, "removed": 0, "kept": 0})

    saved_seqs = {p.get("seq") for p in (current_user.saved_pairings or [])}
    if current_user.active_seq:
        saved_seqs.add(current_user.active_seq)
    cached_seqs = {
        leg.data.get("seq") for leg in Leg.query.filter_by(user_id=current_user.id).all()
        if leg.data.get("seq")
    }
    keep_seqs = saved_seqs | cached_seqs

    before = len(row.sequences)
    row.sequences = [s for s in row.sequences if s["seq"] in keep_seqs]
    db.session.commit()
    return jsonify({"ok": True, "removed": before - len(row.sequences), "kept": len(row.sequences)})


@app.route("/pbs/sequences/<seq_number>", methods=["DELETE"])
def delete_pbs_sequence(seq_number):
    row = _pbs_row()
    if not row:
        return jsonify({"error": "not found"}), 404
    remaining = [s for s in (row.sequences or []) if s["seq"] != seq_number]
    if len(remaining) == len(row.sequences or []):
        return jsonify({"error": "not found"}), 404
    row.sequences = remaining
    if current_user.active_seq == seq_number:
        current_user.active_seq = None
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/pbs/sequences/<seq_number>")
def get_pbs_sequence(seq_number):
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "not found"}), 404
    # A promoted-from-the-library sequence carries its own pack's operator
    # (see promote_pack_sequence) — prefer that over PbsImport.meta, which
    # is one shared value for the whole pool and goes stale the moment two
    # sequences from different packs/operators sit in that pool together.
    operator_iata = (seq.get("_pack_opr") or _pbs_meta().get("operator") or "").upper()
    out = _decorate_sequence(seq, operator_iata)
    projections = _refresh_turn_estimates(seq_number)
    db.session.commit()
    out = copy.deepcopy(out)
    logged = _logged_pairing_positions(seq)
    cutoff = max(logged) if logged else None
    for day in out.get("duty_days") or []:
        for index, leg in enumerate(day.get("legs") or []):
            leg["logged"] = (day["duty_day"], index) in logged
            leg["edit_locked"] = bool(cutoff and (day["duty_day"], index) <= cutoff)
            estimate = projections.get((day["duty_day"], index))
            if estimate:
                leg.update(estimate)
    out["active"] = (seq_number == current_user.active_seq)
    checkin = TripCheckIn.query.filter_by(user_id=current_user.id, seq=seq_number).order_by(TripCheckIn.id.desc()).first()
    out["checked_in_at"] = checkin.signed_at if checkin and out["active"] else None
    return jsonify(out)


def _block_arrival_delay(leg, data):
    """Carry departure delay once, then add the flight's duration in UTC."""
    from zoneinfo import ZoneInfo
    dep, arr = turn_times.minutes(leg.get("dep_local")), turn_times.minutes(leg.get("arr_local"))
    origin = (_AIRPORT_TZ.get(_airport_icao(leg.get("origin", ""))) or {}).get("tz")
    destination = (_AIRPORT_TZ.get(_airport_icao(leg.get("destination", ""))) or {}).get("tz")
    if dep is None or arr is None or not origin or not destination:
        return None
    try:
        date = datetime.strptime(data.get("dep_date") or "", "%m/%d/%y")
    except ValueError:
        date = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    departure = (date + timedelta(minutes=dep)).replace(tzinfo=ZoneInfo(origin))
    arrival = (date + timedelta(minutes=arr)).replace(tzinfo=ZoneInfo(destination))
    scheduled_block = round((arrival.astimezone(timezone.utc)-departure.astimezone(timezone.utc)).total_seconds()/60) % 1440
    # An OFP has dated estimates. Preserve their elapsed block across
    # midnight when projecting the arrival from the current OUT.
    ofp_out = _ffd_instant(data.get("ofp_est_out_utc"))
    ofp_in = _ffd_instant(data.get("ofp_est_in_utc"))
    block = round((ofp_in - ofp_out).total_seconds() / 60) if ofp_out and ofp_in and ofp_in > ofp_out else None
    if not block:
        block = turn_times.minutes(data.get("flight_time"))
    if not block:
        published = re.fullmatch(r"(\d+)\.([0-5]\d)", str(leg.get("block") or "").strip())
        block = int(published[1])*60 + int(published[2]) if published else scheduled_block
    delay = data.get("actual_departure_delay", turn_times.shift(leg.get("dep_local"), data.get("est_out") or data.get("sched_out") or leg.get("dep_local")))
    return delay + block - scheduled_block


def _refresh_turn_estimates(seq_number):
    """Recompute from independent estimates; never compound our own delay."""
    seq = next((s for s in _pbs_sequences() if s.get("seq") == seq_number), None) if seq_number else None
    if not seq:
        return {}
    from zoneinfo import ZoneInfo
    groups = _mot_rows_for_sequence(seq)
    all_current, all_rows = {}, {}
    for day in seq.get("duty_days") or []:
        current, rows = {}, {}
        for index, leg in enumerate(day.get("legs") or []):
            group = groups.get((day["duty_day"], index), [])
            if not group:
                continue
            row = group[-1]
            data = dict(row.data)
            previous = data.get("auto_turn") or {}
            for key in ("est_out", "est_in"):
                if previous and data.get(key) == previous.get(key):
                    data[key] = previous.get("base_" + key, "")
            completed = data.get("completed_flight") or {}
            actual_times = data.get("actual_times") or {}
            actual_out = _ffd_instant(actual_times.get("out") or completed.get("out"))
            actual_in = _recorded_arrival(data)
            if not actual_in:
                data.pop("completed_flight", None)
                completed = {}
            destination_tz = (_AIRPORT_TZ.get(
                _airport_icao(leg.get("destination", ""))) or {}).get("tz")
            origin_tz = (_AIRPORT_TZ.get(
                _airport_icao(leg.get("origin", ""))) or {}).get("tz")
            dep_local = turn_times.minutes(leg.get("dep_local"))
            arr_local = turn_times.minutes(leg.get("arr_local"))
            if actual_in and destination_tz:
                data["actual_arrival_local"] = actual_in.astimezone(
                    ZoneInfo(destination_tz)).strftime("%H%M")
            else:
                data.pop("actual_arrival_local", None)

            # OUT is operational as soon as it is entered; it must not wait
            # for an IN time before delaying this flight and its connections.
            # Despite their legacy names, dep_z/arr_z contain HOME-BASE clocks,
            # so scheduled instants are built from station-local clocks.
            if dep_local is not None and actual_out and origin_tz:
                baseline = actual_out.astimezone(ZoneInfo(origin_tz)).replace(
                    hour=0, minute=0, second=0, microsecond=0)
                planned_out = (baseline + timedelta(
                    minutes=dep_local)).astimezone(timezone.utc)
                try:
                    scheduled_date = datetime.strptime(
                        data.get("dep_date") or "", "%m/%d/%y").date()
                    baseline += timedelta(
                        days=(scheduled_date-planned_out.date()).days)
                except ValueError:
                    if planned_out - actual_out > timedelta(hours=12):
                        baseline -= timedelta(days=1)
                planned_out = (baseline + timedelta(
                    minutes=dep_local)).astimezone(timezone.utc)
                departure_delay = round(
                    (actual_out-planned_out).total_seconds()/60)
                data["actual_departure_delay"] = departure_delay

                if arr_local is not None:
                    if actual_in and destination_tz:
                        arrival_date = planned_out.astimezone(
                            ZoneInfo(destination_tz)).replace(
                                hour=0, minute=0, second=0, microsecond=0)
                        planned_in = (arrival_date + timedelta(
                            minutes=arr_local)).astimezone(timezone.utc)
                        if planned_in < planned_out:
                            planned_in = (arrival_date + timedelta(
                                days=1, minutes=arr_local)).astimezone(timezone.utc)
                        data["actual_arrival_delay"] = round(
                            (actual_in-planned_in).total_seconds()/60)
                    else:
                        # Until IN is known, preserve the published block and
                        # carry the observed OUT delay to estimated arrival.
                        data["actual_arrival_delay"] = departure_delay
            if not actual_in and not completed and (actual_out or data.get("est_out") or previous):
                arrival_delay = _block_arrival_delay(leg, data)
                if arrival_delay is not None:
                    data["actual_arrival_delay"] = arrival_delay
            current[index], rows[index] = data, row
        all_current[day["duty_day"]], all_rows[day["duty_day"]] = current, rows
    projections = turn_times.project_sequence(seq.get("duty_days") or [], all_current,
        rest_minutes=round(pairing_engine.Rules.MIN_REST*60),
        brief_minutes=round(pairing_engine.Rules.BRIEF*60),
        debrief_minutes=round(pairing_engine.Rules.DEBRIEF*60))
    for (day_number, index), estimate in projections.items():
        current, rows = all_current[day_number], all_rows[day_number]
        row = rows.get(index)
        current_data = current.get(index, {})
        actual_times = current_data.get("actual_times") or {}
        estimate["actual_out_recorded"] = bool(
            _ffd_instant(actual_times.get("out")))
        if row is None:
            continue
        data = dict(row.data)
        if estimate["actual_out_recorded"]:
            data["actual_out_local"] = estimate["est_out"]
            data["actual_departure_delay"] = estimate["departure_delay_minutes"]
            data["actual_arrival_projection_local"] = estimate["est_in"]
        else:
            data.pop("actual_out_local", None)
            data.pop("actual_departure_delay", None)
            data.pop("actual_arrival_projection_local", None)
        if current_data.get("completed_flight"):
            if data != row.data:
                row.data = data
                # Actual-time projections do not revise the issued paperwork.
                # Preserve the DECS release/takeoff packet after completion.
            continue
        previous = data.get("auto_turn")
        if estimate["turn_delay_minutes"]:
            data["auto_turn"] = {**estimate, "base_est_out": current_data.get("est_out", ""),
                                 "base_est_in": current_data.get("est_in", "")}
            data.update({key: estimate[key] for key in ("est_out", "est_in")})
        elif previous:
            data.pop("auto_turn", None)
            data.update({key: current_data.get(key, "") for key in ("est_out", "est_in")})
        data["est_in"] = estimate["est_in"]
        if data != row.data:
            row.data = data
            cached = ReleaseCache.query.filter_by(leg_id=row.id).first()
            if cached and not estimate["actual_out_recorded"]:
                db.session.delete(cached)
    return projections


def _ffd_instant(value):
    """Only timezone-aware recorded signatures can anchor a duty day."""
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (ValueError, TypeError):
        return None


def _day_ffd_start(day, rows):
    saved = _ffd_instant(day.get("ffd_started_at"))
    if saved:
        return saved
    # Legacy records have no day anchor: use the earliest surviving FFD
    # signature, never an eFlight Plan signature or a boolean toggle.
    stamps = [_ffd_instant((r.data or {}).get("ffd_first_signed_at")
                           or (r.data or {}).get("ffd_signed_at")) for r in rows if r]
    return min((s for s in stamps if s), default=None)


def _retained_pairing_row(seq_number, row):
    seq = next((s for s in _pbs_sequences() if s.get("seq") == seq_number), None)
    return bool(seq and _sequence_keeps_row(seq, row))


def _sequence_keeps_row(seq, row):
    """A repaired trip shares records only along its unchanged original prefix."""
    source_number = (row.data or {}).get("seq")
    if source_number == seq.get("seq"):
        return True
    if not str(seq.get("seq", "")).endswith("*") or source_number != seq["seq"][:-1]:
        return False
    original = next((s for s in _pbs_sequences() if s.get("seq") == source_number), None)
    if not original or original.get("start_date") != seq.get("start_date"):
        return False
    target = _duty_day_for_leg(seq, row)
    if target[0] is None:
        return False
    def entries(trip):
        return [((d["duty_day"], i), leg) for d in trip.get("duty_days") or []
                for i, leg in enumerate(d.get("legs") or [])]
    def identity(leg):
        return (str(leg.get("flight_number") or ""),
                _airport_icao(leg.get("origin", "")),
                _airport_icao(leg.get("destination", "")))
    for (old_key, old), (new_key, new) in zip(entries(original), entries(seq)):
        if old_key != new_key or identity(old) != identity(new):
            return False
        if new_key == target:
            return True
    return False


def _mot_rows_for_sequence(seq):
    by_day_leg = {}
    for row in Leg.query.filter_by(user_id=current_user.id).order_by(Leg.id).all():
        if _sequence_keeps_row(seq, row):
            day, index = _duty_day_for_leg(seq, row)
            if day is not None:
                by_day_leg.setdefault((day, index), []).append(row)
    # Older repairs may already have generated an empty duplicate. Recorded
    # operational history takes precedence over that later blank record.
    for rows in by_day_leg.values():
        rows.sort(key=lambda r: (bool(_history_oooi(r.data or {})), r.id))
    return by_day_leg


def _day_report_override(day, row_for_leg):
    """First FFD anchors this day's report in the first departure timezone.

    `row_for_leg(leg)` hands back the generated Leg row for a pairing leg,
    or None. The first leg's own sched_out (SimBrief's current plan) is
    compared against the pairing's published departure only before FFD.
    A recorded signature always wins over a changed flight plan.
    Returns an HHMM string, or None when the published report stands."""
    legs = day.get("legs") or []
    if not legs:
        return None
    rows = [row_for_leg(l) for l in legs]
    started = _day_ffd_start(day, rows)
    if started:
        from zoneinfo import ZoneInfo
        tz_name = (_AIRPORT_TZ.get(_airport_icao(legs[0].get("origin", ""))) or {}).get("tz")
        if tz_name:
            return started.astimezone(ZoneInfo(tz_name)).strftime("%H%M")
        # Never shift a signed day's report to a later departure when the
        # airport timezone is unavailable.
        return None
    duty_started = any(bool(r and (r.data or {}).get("fit_for_duty")) for r in rows)
    first = rows[0]
    first_data = (first.data or {}) if first else {}
    # Use the same latest estimate displayed on the flight card. Manual
    # delays have est_out too, without an auto_turn marker. A pairing can
    # also be delayed before a generated row exists.
    actual = re.sub(r"[^0-9]", "", (first_data.get("est_out")
        or legs[0].get("est_out") or first_data.get("sched_out")) or "")
    if len(actual) < 4:
        return None
    return pbs_parser.shifted_report_for_day(day, actual[:4], duty_started)


def _signed_mot_details(seq, day, index, groups):
    """Dated latest OUT, counting remaining blocks/turns back from final IN."""
    from zoneinfo import ZoneInfo
    legs = day.get("legs") or []
    dn = day["duty_day"]
    rows = [(groups.get((dn, i)) or [None])[-1] for i in range(len(legs))]
    start = _day_ffd_start(day, [r for r in rows if r])
    if not start or not legs:
        return None
    def zone(station):
        name = (_AIRPORT_TZ.get(_airport_icao(station)) or {}).get("tz")
        return ZoneInfo(name) if name else None
    first_zone = zone(legs[0].get("origin", ""))
    display_zone = zone(legs[index].get("origin", ""))
    if not first_zone or not display_zone:
        return None
    base = _seq_pack_meta(seq).get("base") or ""
    base_zone = zone(base)
    if base_zone:
        local_start = start.astimezone(base_zone)
        report_hour = local_start.hour + local_start.minute / 60
    else:
        # Legacy pairing clocks give the base-versus-origin offset.
        local_start = start.astimezone(first_zone)
        report_hour = local_start.hour + local_start.minute / 60
        if day.get("report_hbt") and day.get("report"):
            report_hour += pbs_parser._hhmm_to_dec(day["report_hbt"]) - pbs_parser._hhmm_to_dec(day["report"])
    # FAR Table B has a distinct 2300 row absent from the legacy engine.
    segments = len(legs)
    limit = ([10, 10, 10, 9, 9, 9, 9][min(segments, 7)-1]
             if report_hour % 24 >= 23 else pairing_engine.table_b(report_hour, segments))
    deadline = start + timedelta(hours=limit)
    blocks = []
    recorded_minutes = 0
    recorded_count = 0
    for leg, row in zip(legs, rows):
        data = row.data if row else {}
        actual = data.get("completed_flight") or {}
        out, incoming = _ffd_instant(actual.get("out")), _ffd_instant(actual.get("in"))
        if out and incoming and incoming > out:
            minutes = round((incoming-out).total_seconds()/60)
            blocks.append(minutes)
            recorded_minutes += minutes
            recorded_count += 1
            continue
        # Published block is a duration (H.MM), not the elapsed span of
        # revised departure/arrival estimates, which can include delays.
        published = re.fullmatch(r"(\d+)\.([0-5]\d)", str(leg.get("block") or "").strip())
        planned_minutes = (int(published[1])*60 + int(published[2])) if published else None
        if not planned_minutes:
            planned_minutes = turn_times.minutes(data.get("flight_time"))
        if planned_minutes and planned_minutes > 0:
            blocks.append(planned_minutes)
            continue
        origin_zone, dest_zone = zone(leg.get("origin", "")), zone(leg.get("destination", ""))
        # Never combine a delayed departure with an unrelated scheduled
        # arrival: modulo-midnight would turn a short flight into ~24 hours.
        if data.get("est_out") and data.get("est_in"):
            departure, arrival = data["est_out"], data["est_in"]
        elif data.get("sched_out") and data.get("sched_in"):
            departure, arrival = data["sched_out"], data["sched_in"]
        else:
            departure, arrival = leg.get("dep_local"), leg.get("arr_local")
        dep, arr = turn_times.minutes(departure), turn_times.minutes(arrival)
        if origin_zone is None or dest_zone is None or dep is None or arr is None:
            return None
        out = start.astimezone(origin_zone).replace(hour=dep//60, minute=dep%60, second=0, microsecond=0)
        incoming = start.astimezone(dest_zone).replace(hour=arr//60, minute=arr%60, second=0, microsecond=0)
        blocks.append(round((incoming.astimezone(timezone.utc)-out.astimezone(timezone.utc)).total_seconds()/60) % 1440)
    # Latest wheels-OFF: what is left of this leg after taxi-out, then
    # every later turn and block, must still reach the final IN by the
    # FDP deadline.
    turns = [round(pbs_parser.turn_hours(leg) * 60) for leg in legs]
    taxi_out = round(pbs_parser.TAXI_OUT_HOURS * 60)
    remaining = max(blocks[index] - taxi_out, 0) + sum(turns[j-1] + blocks[j] for j in range(index+1, len(legs)))
    latest = deadline - timedelta(minutes=remaining)
    local = latest.astimezone(display_zone)
    total_block = sum(blocks)
    block_limit = pairing_engine.table_a(report_hour)*60
    display = local.strftime("%H:%M %Z · %b %d") + " / " + latest.strftime("%H:%MZ")
    overview_display = local.strftime("%H:%M (L)")
    return dict(mot_display=display, mot_overview_display=overview_display,
                duty_started_at=start.isoformat(),
                duty_start_display=start.astimezone(first_zone).strftime("%b %d %H:%M %Z") + " / " + start.strftime("%H:%MZ"),
                fdp_deadline=deadline.isoformat(), fdp_limit_hours=limit,
                deadline_display=deadline.strftime("%b %d %H:%MZ"),
                remaining_minutes=remaining, planned_block_minutes=total_block,
                flight_limit_minutes=block_limit, flight_limit_exceeded=total_block > block_limit,
                recorded_block_minutes=recorded_minutes,
                projected_block_minutes=total_block-recorded_minutes,
                recorded_legs=recorded_count, total_legs=len(legs))


def _dated_fdp_status(day, groups, details, now=None):
    """Elapsed calendar days are not evidence of a completed FDP exceedance."""
    deadline = _ffd_instant(details.get("fdp_deadline"))
    if not deadline:
        return None
    legs = day.get("legs") or []
    final_rows = groups.get((day["duty_day"], len(legs)-1)) or []
    final_in = next((stamp for row in reversed(final_rows)
                     if (stamp := _recorded_arrival(row.data or {}))), None)
    reference = final_in or now or datetime.now(timezone.utc)
    minutes = round((deadline-reference).total_seconds()/60)
    amount = f"{abs(minutes)//60}h {abs(minutes)%60:02d}m"
    if final_in:
        return "Final IN " + amount + (" before FDP deadline" if minutes >= 0 else " after FDP deadline")
    if minutes < 0:
        return "FDP deadline passed · final IN not recorded"
    return amount + " remaining"


def _history_oooi(data):
    if "actual_times" in data:
        return data["actual_times"] or {}
    if data.get("completed_flight"):
        return data["completed_flight"]
    saved = (data.get("aircraft_state") or {}).get("oooi") or data.get("oooi") or {}
    return {key.lower(): stamp.isoformat()
            for key in ("OUT", "OFF", "ON", "IN")
            if isinstance(saved.get(key), dict)
            and (stamp := _ffd_instant(saved[key].get("occurredAt")))}


def _flight_time_scorecard(rows, now=None):
    """Recorded operating block only; intersect flights with rolling windows."""
    now = now or datetime.now(timezone.utc)
    flights, seen = [], set()
    for row in rows:
        data = row.data or {}
        record = data.get("completed_flight") or _history_oooi(data)
        start, end = _ffd_instant(record.get("out")), _ffd_instant(record.get("in"))
        if not start or not end or end <= start or end > now:
            continue
        key = (row.flight_number, _airport_icao(record.get("origin") or data.get("origin")),
               _airport_icao(record.get("destination") or data.get("destination")), start, end)
        if key in seen:
            continue
        seen.add(key)
        flights.append((start, end))
    windows = []
    for days, limit in ((7, None), (28, 6000), (365, 60000)):
        # Annual period uses UTC calendar days, including today.
        cutoff = (now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=364)
                  if days == 365 else now - timedelta(days=days))
        used = round(sum(max(0, (end - max(start, cutoff)).total_seconds())
                         for start, end in flights) / 60)
        windows.append(dict(days=days, used_minutes=used, limit_minutes=limit,
                            available_minutes=max(0, limit-used) if limit is not None else None,
                            exceeded_minutes=max(0, used-limit) if limit is not None else 0))
    return dict(windows=windows, completed_legs=len(flights), as_of=now.isoformat())


@app.route("/flight-time/legs")
def flight_time_legs():
    """Owned saved flights selectable for per-leg OOOI corrections."""
    flights = []
    for row in Leg.query.filter_by(user_id=current_user.id).order_by(Leg.id.desc()).all():
        data = row.data or {}
        events = _history_oooi(data)
        flights.append(dict(id=row.id, flight_number=row.flight_number,
                            origin=data.get("origin", ""), destination=data.get("destination", ""),
                            seq=data.get("seq", ""), duty_day=data.get("pbs_duty_day"),
                            date=(events.get("out") or "")[:10] or row.dep_date or "Undated",
                            recorded=bool(events)))
    return jsonify(legs=flights)


@app.route("/fos/<int:leg_id>/completion", methods=["GET", "POST", "DELETE"])
def completed_flight(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify(error="not found"), 404
    data = dict(row.data)
    if request.method == "DELETE":
        data.pop("completed_flight", None)
        data["actual_times"] = {}
        data.pop("flight_status", None)
        _save_leg(row, data)
    elif request.method == "POST":
        body = request.get_json(silent=True) or {}
        start, end = _ffd_instant(body.get("out")), _ffd_instant(body.get("in"))
        now = datetime.now(timezone.utc)
        if not start or start > now or (body.get("in") and not end) or (end and (end <= start or end > now)):
            return jsonify(error="Check the Zulu dates and times. OUT cannot be in the future; IN must follow OUT and cannot be in the future."), 400
        events = {"out": start, "in": end}
        for key in ("off", "on"):
            events[key] = _ffd_instant(body.get(key))
            if body.get(key) and not events[key]:
                return jsonify(error="OOOI times must include a UTC date and timezone."), 400
        previous = None
        for key in ("out", "off", "on", "in"):
            event = events[key]
            if event and (event > now or (previous and event < previous)):
                return jsonify(error="OOOI times must be in OUT, OFF, ON, IN order and cannot be in the future."), 400
            if event:
                previous = event
        data["actual_times"] = {key: value.isoformat() if value else "" for key, value in events.items()}
        data["flight_status"] = ("arrived" if end else "landed" if events["on"] else
                                 "airborne" if events["off"] else "departed")
        if end:
            data["completed_flight"] = dict(out=start.isoformat(), **{"in": end.isoformat()},
                                      origin=data.get("origin", ""), destination=data.get("destination", ""))
        else:
            data.pop("completed_flight", None)
        _save_leg(row, data)
    projections = _refresh_turn_estimates(data.get("seq"))
    out_delay_minutes = 0
    if data.get("seq"):
        seq = next((item for item in _pbs_sequences()
                    if item.get("seq") == data.get("seq")), None)
        if seq:
            duty_day, leg_index = _duty_day_for_leg(seq, row)
            estimate = projections.get((duty_day, leg_index))
            if estimate and estimate.get("actual_out_recorded"):
                out_delay_minutes = max(
                    0, estimate.get("departure_delay_minutes", 0))
    db.session.commit()
    saved_events = _history_oooi(data)
    status = data.get("flight_status", "planned")
    if saved_events.get("in") and not _recorded_arrival(data):
        status = "IN needs review · a valid earlier OUT is missing"
    return jsonify(fit_for_duty=bool(data.get("fit_for_duty")),
                   ffd_signed_at=data.get("ffd_signed_at"),
                   ffd_signed_by=data.get("ffd_signed_by"),
                   ffd_source=data.get("ffd_source"),
                   flight_status=status,
                   completion=saved_events,
                   out_delay_minutes=out_delay_minutes,
                   departure_time_html=_departure_time_html(row.data),
                   arrival_time_html=_arrival_time_html(row.data),
                   arrival_date_display=_fmt_display_date(_arrival_card_date(row.data)),
                   arrival_timezone=(_AIRPORT_TZ.get(
                       _airport_icao(row.data.get("destination", ""))) or {}).get("tz"),
                   adjusted_legs=[dict(duty_day=key[0], leg_index=key[1], **value)
                                  for key, value in projections.items() if value["turn_delay_minutes"]],
                   scorecard=_flight_time_scorecard(Leg.query.filter_by(user_id=current_user.id).all()))


@app.route("/pbs/sequences/<seq_number>/mot-log")
def sequence_mot_log(seq_number):
    """Every leg in this sequence with its own MOT, whether it's been
    generated yet, and — if so — when its FFD was signed (or not). Tapping
    the MOT time on Overview opens this."""
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "not found"}), 404

    # Same identity key _duty_day_for_leg() already matches a flown Leg
    # row against its origin sequence with, just built the other way
    # around here (bulk keyed lookup instead of one at a time).
    rows_by_key = _mot_rows_for_sequence(seq)

    legs_out = []
    for day in seq.get("duty_days") or []:
        day = dict(day)
        day_rows = [r for (dn, _), group in rows_by_key.items() if dn == day["duty_day"] for r in group]
        started = _day_ffd_start(day, day_rows)
        if started:
            day["ffd_started_at"] = started.isoformat()
        def _row_for(leg):
            index = next(i for i, candidate in enumerate(day["legs"]) if candidate is leg)
            group = rows_by_key.get((day["duty_day"], index), [])
            return group[-1] if group else None
        # A first leg planned later than published moves report, and the
        # whole day's MOT with it — but only while the day has not started.
        shifted = _day_report_override(day, _row_for)
        fdp_end = pbs_parser.fdp_end_for_day(day, report_override=shifted)
        fdp_remaining = _fdp_remaining_display(fdp_end, (day.get("legs") or [{}])[0].get("origin", ""), started, shifted)
        for i, leg in enumerate(day.get("legs") or []):
            row = _row_for(leg)
            mot = pbs_parser.mot_for_leg(day, i, report_override=shifted)
            details = _signed_mot_details(seq, day, i, rows_by_key)
            legs_out.append({
                "duty_day": day["duty_day"], "da": leg.get("da"), "flight_number": leg.get("flight_number"),
                "origin": leg.get("origin"), "destination": leg.get("destination"),
                "mot_display": details["mot_display"] if details else _mot_display(mot or "", leg.get("origin") or "", current_user.timezone),
                "mot_basis": details,
                "fdp_remaining": _dated_fdp_status(day, rows_by_key, details) if details else fdp_remaining,
                "generated": row is not None,
                "signed_at": (row.data.get("ffd_signed_at") if row else "") or "",
                "signed_by": (row.data.get("ffd_signed_by") if row else "") or "",
                "fit_for_duty": bool(row.data.get("fit_for_duty")) if row else False,
                "report_shifted_to": shifted or "",
                "duty_started_at": started.isoformat() if started else "",
            })
    return jsonify({"seq": seq_number, "legs": legs_out})


@app.route("/pbs/sequences/<seq_number>/pick-up", methods=["POST"])
def pick_up_sequence(seq_number):
    """Marks this sequence as the pilot's one active trip — a plain
    one-tap check-in, no signature (that requirement was cut: FFD already
    covers the real per-leg attestation, and Pick Up needs to work
    independently of whether legs have been generated to SimBrief yet, in
    either order). Refuses to pick up a second trip while one's already
    active. Still logs a TripCheckIn row for the audit trail."""
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404
    if current_user.active_seq and current_user.active_seq != seq_number:
        return jsonify({"error": f"Close SEQ {current_user.active_seq} before picking up a new trip"}), 400

    if current_user.active_seq == seq_number:
        previous = TripCheckIn.query.filter_by(user_id=current_user.id, seq=seq_number).order_by(TripCheckIn.id.desc()).first()
        return jsonify({"ok": True, "active_seq": seq_number, "signed_at": previous.signed_at if previous else None, "already_checked_in": True})
    signed_at = datetime.now(timezone.utc).isoformat()
    db.session.add(TripCheckIn(user_id=current_user.id, seq=seq_number, signed_at=signed_at))
    current_user.active_seq = seq_number
    db.session.commit()
    LOG.info(f"TRIP CHECK-IN seq={seq_number} user={current_user.id} at={signed_at}")
    return jsonify({"ok": True, "active_seq": seq_number, "signed_at": signed_at})


@app.route("/network/search")
def network_search():
    from network_search import search_network
    try:
        result = search_network(request.args)
        for flight in result["results"]:
            for field in ("origin", "destination"):
                airport = _AIRPORT_TZ.get(_airport_icao(flight[field])) or {}
                flight[field + "_name"] = airport.get("name") or flight[field]
                flight[field + "_city"] = airport.get("city") or ""
                flight[field + "_timezone"] = airport.get("tz") or ""
        return jsonify(result)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    except OSError:
        return jsonify({"error": "The network timetable is currently unavailable"}), 503


@app.route("/network/pairings")
def network_flight_pairings():
    from network_map import carrier_codes
    fields = ("operator", "flight", "origin", "destination")
    operator, flight, origin, destination = (
        request.args.get(field, "").strip().upper() for field in fields
    )
    operator, _ = carrier_codes(operator)
    if not all((operator, flight, origin, destination)):
        return jsonify(error="Operator, flight number, and both airports are required"), 400
    identity = (flight.lstrip("0"), origin, destination)
    matches = []
    for pack in _packs_for_scope(operator, ALL_SCOPE, ALL_SCOPE):
        for seq in pack.sequences or []:
            days = [
                day["duty_day"] for day in seq.get("duty_days", [])
                if any(
                    (str(leg.get("flight_number", "")).lstrip("0"),
                     leg.get("origin"), leg.get("destination")) == identity
                    for leg in day.get("legs", [])
                )
            ]
            if days:
                matches.append(dict(opr=pack.opr, base=pack.base, fleet=pack.fleet,
                                    seq=seq["seq"], days=days))
    return jsonify(matches)


@app.route("/network/map")
def network_map():
    from network_map import route_map_data
    try:
        response = jsonify(route_map_data(_AIRPORT_TZ, _bundled_iata_to_icao_airports()))
        response.cache_control.no_store = True
        return response
    except (OSError, ValueError):
        return jsonify({"error": "The network timetable is currently unavailable"}), 503


@app.route("/pbs/sequences/<seq_number>/close", methods=["POST"])
def close_sequence(seq_number):
    if current_user.active_seq != seq_number:
        return jsonify({"error": "this isn't your active trip"}), 400
    current_user.active_seq = None
    db.session.commit()
    return jsonify({"ok": True})


def _trip_calendar_day(day, leg=None):
    legs = day.get("legs") or []
    da = str((leg or (legs[0] if legs else {})).get("da") or "")
    return int(da.split("/")[-1]) if "/" in da else int(day["duty_day"])


@app.route("/pbs/sequences/<seq_number>/start-date", methods=["POST"])
def set_trip_start_date(seq_number):
    row = _pbs_row()
    sequences = copy.deepcopy(row.sequences or []) if row else []
    seq = next((s for s in sequences if s.get("seq") == seq_number), None)
    if not seq:
        return jsonify(error="sequence not found"), 404
    raw = (request.get_json(silent=True) or {}).get("start_date")
    try:
        start = datetime.strptime(raw, "%Y-%m-%d").date()
        if start.isoformat() != raw:
            raise ValueError()
    except (ValueError, TypeError):
        return jsonify(error="Choose a valid start date"), 400
    if seq.get("start_date") != raw and _logged_pairing_positions(seq):
        return jsonify(error="Recorded flights lock this trip's start date. Correct actual dates in HI117."), 409
    if seq.get("start_date") != raw and any(
        r.data.get("seq") == seq_number and r.dep_date
        for r in Leg.query.filter_by(user_id=current_user.id).all()
    ):
        return jsonify(error="This trip already has dated flight records. Keep its existing dates or load a new trip for another start date."), 409
    seq["start_date"] = raw
    for day in seq.get("duty_days") or []:
        day["date"] = (start + timedelta(days=_trip_calendar_day(day) - 1)).isoformat()
    row.sequences = sequences
    db.session.commit()
    return jsonify(ok=True, start_date=raw)


# ---------------------------------------------------------------------------
# Pairing Library — bulk-imported PBS bid-pack files, browsable
# opr -> base -> fleet -> sequence, distinct from the pilot's own active
# PbsImport.sequences (what they're actually flying). Picking one sequence
# "promotes" a copy into that active pool via the exact same append-based
# mechanism /pairings/accept already uses, so a promoted sequence is
# indistinguishable from any other imported/generated one downstream.
#
# Packs are shared across every pilot on this instance, not siloed per
# account — one admin (via bulk_import_packs.py) uploads the airline's bid
# packs once and every pilot's Pairing Library sees the same browsable
# set. `user_id` on the row records who uploaded it (audit trail only);
# nothing here filters by it.
# ---------------------------------------------------------------------------
def _pack_row(opr, base, fleet):
    return PairingPack.query.filter_by(
        opr=opr.upper(), base=base.upper(), fleet=fleet.upper(),
    ).first()


@app.route("/pbs/packs/import", methods=["POST"])
def import_pack():
    """Body: {opr, base, fleet, text}. One bulk-generated bid-pack file at
    a time — re-importing the same opr/base/fleet replaces just that pack,
    leaving every other pack untouched (unlike /import-pbs, which replaces
    the pilot's whole active sequence list)."""
    body = request.get_json(silent=True) or {}
    opr = (body.get("opr") or "").strip().upper()
    base = (body.get("base") or "").strip().upper()
    fleet = (body.get("fleet") or "").strip().upper()
    text = body.get("text") or ""
    if not opr or not base or not fleet:
        return jsonify({"error": "opr, base, and fleet are all required"}), 400
    if not text.strip():
        return jsonify({"error": "empty text — nothing to import"}), 400

    meta = pbs_parser.parse_pbs_meta(text)
    sequences = pbs_parser.parse_pbs(text)
    if not sequences:
        return jsonify({"error": "no sequences found in that text"}), 400

    row = _pack_row(opr, base, fleet)
    if not row:
        row = PairingPack(user_id=current_user.id, opr=opr, base=base, fleet=fleet)
        db.session.add(row)
    row.meta = meta
    row.sequences = sequences
    row.seq_count = len(sequences)
    db.session.commit()
    return jsonify({
        "opr": opr, "base": base, "fleet": fleet,
        "sequences_parsed": len(sequences),
        "legs_parsed": sum(len(d["legs"]) for s in sequences for d in s["duty_days"]),
    })


def _uploaded_schedule_digest():
    if has_app_context():
        return db.session.query(ScheduleWorkbook.digest).filter_by(id=1).scalar()
    return None


def _uploaded_schedule_rows(digest):
    contents = db.session.query(ScheduleWorkbook.contents).filter_by(id=1, digest=digest).scalar()
    if contents is None:
        return schedule_source.schedule_rows()
    return schedule_source.workbook_rows(contents)


schedule_source.uploaded_digest = _uploaded_schedule_digest
schedule_source.uploaded_rows = _uploaded_schedule_rows


@app.route("/pbs/packs/replace", methods=["POST"])
@app.route("/pbs/packs/replace-with-workbook", methods=["POST"])
def replace_packs():
    """Replace the uploader's packs for the operators represented in the batch."""
    body = request.get_json(silent=True)
    packs = body.get("packs") if isinstance(body, dict) else None
    if not isinstance(packs, list) or not packs:
        return jsonify({"error": "A nonempty pack batch is required"}), 400

    if request.path.endswith("/replace-with-workbook") and "workbook" not in body:
        return jsonify({"error": "A timetable workbook is required"}), 400
    workbook = body.get("workbook")
    contents = None
    if "workbook" in body:
        denied = _admin_required("sync the master timetable")
        if denied:
            return denied
        if not isinstance(workbook, str) or len(workbook) > 16 * 1024 * 1024:
            return jsonify({"error": "Missing or oversized timetable workbook"}), 400
        try:
            contents = base64.b64decode(workbook, validate=True)
            schedule_source.workbook_rows(contents)
        except Exception:
            return jsonify({"error": "Invalid timetable workbook or Smart Routes tab"}), 400

    replacements = {}
    for pack in packs:
        if not isinstance(pack, dict):
            return jsonify({"error": "Invalid pack entry"}), 400
        key = tuple(str(pack.get(field) or "").strip().upper()
                    for field in ("opr", "base", "fleet"))
        pack_text = pack.get("text")
        if not all(key) or key in replacements or not isinstance(pack_text, str):
            return jsonify({"error": "Missing or duplicate pack information"}), 400
        sequences = pbs_parser.parse_pbs(pack_text)
        if not sequences:
            return jsonify({"error": f"No sequences in {'/'.join(key)}"}), 400
        replacements[key] = (pbs_parser.parse_pbs_meta(pack_text), sequences)

    operators = {key[0] for key in replacements}
    old_packs = PairingPack.query.filter(
        PairingPack.user_id == current_user.id, PairingPack.opr.in_(operators)
    ).all()
    existing = {(row.opr, row.base, row.fleet): row for row in old_packs}
    removed = 0
    for key, row in existing.items():
        if key not in replacements:
            db.session.delete(row)
            removed += 1
    for (opr, base, fleet), (meta, sequences) in replacements.items():
        row = existing.get((opr, base, fleet))
        if row is None:
            row = PairingPack(user_id=current_user.id, opr=opr, base=base, fleet=fleet)
            db.session.add(row)
        row.meta = meta
        row.sequences = sequences
        row.seq_count = len(sequences)
    result = {"packs_imported": len(replacements), "packs_removed": removed}
    if contents is not None:
        digest = hashlib.sha256(contents).hexdigest()
        db.session.merge(ScheduleWorkbook(id=1, digest=digest, contents=contents))
        result["workbook_sha256"] = digest
    db.session.commit()
    return jsonify(result)


@app.route("/pbs/packs")
def list_packs():
    """Every pack on the instance, not just this pilot's own uploads —
    see the note above _pack_row. Column-limited on purpose — never
    touches any pack's own (large) `sequences` JSON column just to list
    opr/base/fleet/count."""
    rows = (
        db.session.query(PairingPack.opr, PairingPack.base, PairingPack.fleet, PairingPack.seq_count)
        .order_by(PairingPack.opr, PairingPack.base, PairingPack.fleet)
        .all()
    )
    return jsonify([{"opr": r[0], "base": r[1], "fleet": r[2], "seq_count": r[3],
                     "eqp": scheduling_eqp(r[2])[0], "division": scheduling_eqp(r[2])[1]} for r in rows])


@app.route("/pbs/library/pairings")
def browse_library_pairings():
    family = (request.args.get("fleet") or ALL_SCOPE).strip().upper()
    division = (request.args.get("division") or ALL_SCOPE).strip().upper()
    fleet = ALL_SCOPE if family == division == ALL_SCOPE else f"{family}/{division}"
    q = request.args.get("q") or ""
    days = _num_or_none(request.args.get("days"))
    page = max(1, request.args.get("page", default=1, type=int))
    packs = _packs_for_scope(ALL_SCOPE, ALL_SCOPE, fleet)
    matches = []
    for pack in sorted(packs, key=lambda pack: (pack.opr, pack.base, pack.fleet)):
        for seq in pack.sequences or []:
            summary = _bid_sequence_summary(seq, pack)
            if (days is None or summary["days"] == days) and _sequence_matches_query(seq, summary, q):
                matches.append(summary)
    ordered = _sort_summaries(matches, request.args.get("sort"))
    offset = (page - 1) * 100
    return jsonify({"pairings": ordered[offset:offset + 100], "total": len(ordered)})


@app.route("/pbs/packs/<opr>/<base>/<path:fleet>/sequences")
def list_pack_sequences(opr, base, fleet):
    row = _pack_row(opr, base, fleet)
    if not row:
        return jsonify({"error": "pack not found"}), 404
    q = request.args.get("q") or ""
    days = _num_or_none(request.args.get("days"))
    summaries = []
    for seq in (row.sequences or []):
        summary = _bid_sequence_summary(seq, row)
        if (days is None or summary["days"] == days) and _sequence_matches_query(seq, summary, q):
            summaries.append(summary)
    return jsonify(_sort_summaries(summaries, request.args.get("sort")))


@app.route("/pbs/packs/<opr>/<base>/<path:fleet>/sequences/<seq_number>")
def get_pack_sequence(opr, base, fleet, seq_number):
    row = _pack_row(opr, base, fleet)
    if not row:
        return jsonify({"error": "pack not found"}), 404
    seq = next((s for s in (row.sequences or []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "not found"}), 404
    details = _decorate_sequence(seq, opr.upper())
    summary = _bid_sequence_summary(seq, row)
    details.update(qualification_tier=summary["qualification_tier"], qualifications=summary["qualifications"])
    return jsonify(details)


@app.route("/pbs/layers/<layer_id>/schedule", methods=["POST"])
def schedule_bid_draft(layer_id):
    # Serialize draft submissions for one pilot, including the first import.
    User.query.filter_by(id=current_user.id).with_for_update().one()
    layer = _bid_layer(layer_id)
    if not layer:
        return jsonify(error="Bid not found"), 404
    entries = (request.get_json(silent=True) or {}).get("entries")
    if not isinstance(entries, list) or not entries or len(entries) > 62:
        return jsonify(error="Add between 1 and 62 pairings to the draft"), 400
    row = _pbs_row()
    existing = copy.deepcopy(row.sequences or []) if row else []
    by_number = {seq["seq"]: seq for seq in existing}
    additions, spans, seen = [], [], set()
    scoped = _scope_sequences(layer["opr"], layer["base"], layer["fleet"]) or []
    sources = {(summary["opr"], summary["base"], summary["fleet"], str(summary["seq"])): (seq, summary)
               for seq, summary in scoped}
    for entry in entries:
        if not isinstance(entry, dict):
            return jsonify(error="Invalid draft pairing"), 400
        key = tuple(str(entry.get(field) or "").upper() for field in ("opr", "base", "fleet", "seq"))
        source = sources.get(key)
        if not source:
            return jsonify(error="A draft pairing is no longer in this bid's scope"), 409
        seq, summary = source
        if not _layer_matches_any(seq, summary, layer):
            return jsonify(error="SEQ " + key[3] + " no longer meets this bid's rules"), 409
        raw = entry.get("start")
        try:
            start = datetime.strptime(raw, "%Y-%m-%d").date()
            if start.isoformat() != raw:
                raise ValueError()
            end = start + timedelta(days=summary["days"] - 1)
        except (ValueError, TypeError, OverflowError):
            return jsonify(error="Choose a valid start date for each pairing"), 400
        if key[3] in seen:
            return jsonify(error="The same sequence can only be scheduled once in My Trip"), 409
        seen.add(key[3])
        for other_start, other_end in spans:
            if start <= other_end and end >= other_start:
                return jsonify(error="Draft pairing dates overlap"), 409
        spans.append((start, end))
        prior = by_number.get(key[3])
        if prior:
            prior_key = tuple(str(prior.get(field) or "").upper()
                              for field in ("_pack_opr", "_pack_base", "_pack_fleet"))
            if prior_key != key[:3] or prior.get("start_date") != raw:
                return jsonify(error="SEQ " + key[3] + " is already in My Trip with another date or source"), 409
            continue
        for other in existing:
            if not other.get("start_date"):
                continue
            other_start = datetime.strptime(other["start_date"], "%Y-%m-%d").date()
            other_end = other_start + timedelta(days=pbs_parser.sequence_calendar_days(other) - 1)
            if start <= other_end and end >= other_start:
                return jsonify(error="Draft dates overlap SEQ " + str(other["seq"]) + " in My Trip"), 409
        promoted = copy.deepcopy(seq)
        promoted.update(_pack_opr=key[0], _pack_base=key[1], _pack_fleet=key[2], start_date=raw)
        for day in promoted.get("duty_days") or []:
            day["date"] = (start + timedelta(days=_trip_calendar_day(day) - 1)).isoformat()
        additions.append(promoted)
    if not row:
        row = PbsImport(user_id=current_user.id, meta={})
        db.session.add(row)
    row.sequences = existing + additions
    db.session.commit()
    return jsonify(ok=True, added=len(additions), scheduled=len(entries))


@app.route("/pbs/packs/<opr>/<base>/<path:fleet>/sequences/<seq_number>/promote", methods=["POST"])
def promote_pack_sequence(opr, base, fleet, seq_number):
    pack = _pack_row(opr, base, fleet)
    if not pack:
        return jsonify({"error": "pack not found"}), 404
    seq = next((s for s in (pack.sequences or []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "not found"}), 404

    row = _pbs_row()
    if not row:
        row = PbsImport(user_id=current_user.id, meta={"operator": opr.upper(), "base": base.upper()})
        db.session.add(row)
    elif not row.meta:
        row.meta = {"operator": opr.upper(), "base": base.upper()}

    # Stamp this copy with the pack it actually came from — PbsImport.meta
    # is one shared operator/base/fleet for the whole pool, which goes
    # stale the moment a second promote comes from a *different* pack (the
    # airline code shown on a generated leg was silently inheriting
    # whichever pack happened to set row.meta first, not the one this
    # sequence was actually promoted from).
    stamped = {**seq, "_pack_opr": opr.upper(), "_pack_base": base.upper(), "_pack_fleet": fleet.upper()}
    # Re-promoting an already-present seq overwrites it rather than no-op —
    # deliberately, so re-promoting after the pack itself gets refreshed
    # (a newer pbs_parser fix, corrected upstream data, etc.) is how a
    # pilot un-stales a pairing they already promoted, not a dead end.
    existing = row.sequences or []
    row.sequences = [s for s in existing if s["seq"] != seq_number] + [stamped]
    db.session.commit()
    return jsonify(seq)


@app.route("/pbs/sequences/<seq_number>/generate", methods=["POST"])
def generate_from_pbs(seq_number):
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found — POST /import-pbs first"}), 404

    body = request.get_json(silent=True) or {}
    duty_day = int(body.get("duty_day", 1))
    leg_index = int(body.get("leg_index", 0))
    position = body.get("position") or (seq["positions"][0] if seq["positions"] else "")

    day = next((d for d in seq["duty_days"] if d["duty_day"] == duty_day), None)
    if not day or leg_index >= len(day["legs"]):
        return jsonify({"error": "duty_day/leg_index out of range"}), 400
    leg = day["legs"][leg_index]

    # Prefer this sequence's own pack stamp (promote_pack_sequence) over
    # PbsImport.meta — see get_pbs_sequence's identical fix for why a
    # single pool-wide meta goes stale once sequences from more than one
    # operator/pack sit in the same active pool.
    meta = dict(_pbs_meta() or {})
    if seq.get("_pack_opr"):
        meta["operator"] = seq["_pack_opr"]
        meta["base"] = seq.get("_pack_base") or meta.get("base")
        meta["fleet"] = seq.get("_pack_fleet") or meta.get("fleet")
    fos_leg = pbs_parser.pbs_leg_to_fos_leg(meta, seq, day, leg, position)
    if seq.get("start_date"):
        departure = datetime.strptime(seq["start_date"], "%Y-%m-%d").date() + timedelta(days=_trip_calendar_day(day, leg) - 1)
        fos_leg["dep_date"] = departure.strftime("%m/%d/%y")
        fos_leg["date"] = fos_leg["dep_date"]
    fos_leg["pbs_duty_day"] = duty_day
    fos_leg["pbs_leg_index"] = leg_index
    # Operational status belongs to this published sequence leg and must
    # survive generation into the standalone flight record.
    for key in ("status", "flight_status", "est_out", "est_out_z", "est_in",
                "delay_minutes", "delay_code", "delay_code_alpha", "delay_reason",
                "delay_authorized_at", "delay_authorized_by", "delay_history"):
        if key in leg:
            fos_leg[key] = copy.deepcopy(leg[key])

    existing = _find(
        fos_leg.get("flight_number"), fos_leg.get("dep_date"),
        fos_leg.get("origin"), fos_leg.get("destination"), fos_leg.get("seq"), duty_day,
    )

    # Before touching anything, check whether the pilot's CURRENT SimBrief
    # OFP genuinely *is* this pairing leg (same flight number + city pair
    # — "part of the sequence", not some unrelated flight sitting on the
    # account) rather than blindly trusting the raw bid-pack baseline.
    # This catches a redispatch done straight on SimBrief's own site
    # (never routed back through this app's own Generate button) even
    # when clicking in through the pairing/pill strip. _cached_ofp_fields
    # avoids re-fetching per leg during "Generate & Cache All Legs".
    simbrief_user = body.get("simbrief_user") or current_user.default_simbrief_user
    ofp_match = None
    if simbrief_user:
        try:
            ofp_fields = _cached_ofp_fields(simbrief_user)
        except Exception as e:
            ofp_fields = None
            LOG.warning(f"SimBrief OFP check failed for {simbrief_user}: {e}")
        if (
            ofp_fields
            and ofp_fields.get("flight_number") == fos_leg.get("flight_number")
            and _airport_icao(ofp_fields.get("origin", "")) == _airport_icao(fos_leg.get("origin", ""))
            and _airport_icao(ofp_fields.get("destination", "")) == _airport_icao(fos_leg.get("destination", ""))
            and (not seq.get("start_date") or ofp_fields.get("dep_date") == fos_leg.get("dep_date"))
        ):
            ofp_match = ofp_fields

    if ofp_match:
        fos_leg = {**fos_leg, **ofp_match}
        fos_leg["signed_in"] = True
    elif existing:
        # No fresher SimBrief data for this specific leg right now — don't
        # let the raw pairing baseline (which pbs_leg_to_fos_leg always
        # emits non-blank) stomp whatever richer data this leg already
        # has via _store_leg's non-blank-always-wins merge. Reported bug:
        # switching to a sibling pill and back (or re-running "Generate &
        # Cache All Legs") silently reverted an already-redispatched leg
        # to its original pre-delay schedule.
        existing.data = {**existing.data, "pbs_duty_day": duty_day, "pbs_leg_index": leg_index}
        if seq.get("start_date") and not existing.dep_date:
            existing.dep_date = fos_leg["dep_date"]
            existing.data = {**existing.data, "dep_date": fos_leg["dep_date"], "date": fos_leg["date"]}
        _refresh_turn_estimates(seq_number)
        current_user.current_leg_id = existing.id
        db.session.commit()
        return jsonify({"fos_url": f"/fos/{existing.id}", "id": existing.id})

    fos_leg.pop("_ofp_error", None)
    record = _store_leg(fos_leg)
    return jsonify({"fos_url": f"/fos/{record['id']}", "id": record["id"]})


# ---------------------------------------------------------------------------
# In-app pairing generation — searches the NAC route network for legal
# pairings (pairing_engine, ported from the standalone nac_pairings.py
# builder) instead of only importing a PBS bid-pack text export. Generation
# is a two-step propose/accept: /generate runs the (budget-limited) search
# and returns candidates without persisting anything; /accept re-verifies
# the chosen candidate and appends it to PbsImport.sequences via the same
# to_pbs() -> pbs_format text -> pbs_parser.parse_pbs() round trip a real
# PBS import goes through, so a generated sequence is byte-for-byte the same
# shape as an imported one everywhere downstream.
# ---------------------------------------------------------------------------
def _chain_routing(legs, chain):
    stations = [legs[chain[0]]["o"]]
    for i in chain:
        stations.append(legs[i]["d"])
    return stations


def _next_generated_seq_number(existing_seqs):
    """First free integer >= 9001 — visually distinct from a real bid pack's
    1-999 sequence numbers."""
    used = {int(s["seq"]) for s in existing_seqs if str(s.get("seq", "")).isdigit()}
    n = 9001
    while n in used:
        n += 1
    return str(n)


_GENERATED_PAIRING_FLEETS = {"NAC": "320", "CARGO": "B756"}


def _generated_pairing_network(body):
    operator = str(body.get("operator", "NAC")).strip().upper()
    fleet = _GENERATED_PAIRING_FLEETS.get(operator)
    if fleet is None:
        raise ValueError("Choose a supported pairing operator")
    legs, airports = pairing_engine.get_route_data(fleet=fleet, opr=operator)
    revision = hashlib.sha256(json.dumps(legs, sort_keys=True).encode()).hexdigest()
    return operator, fleet, legs, airports, revision


@app.route("/pairings/generate", methods=["POST"])
def generate_pairings():
    body = request.get_json(silent=True) or {}
    base = (body.get("base") or "").strip().upper()
    if not base:
        return jsonify({"error": "base is required"}), 400
    try:
        days = int(body.get("days", 4))
    except (TypeError, ValueError):
        return jsonify({"error": "days must be an integer"}), 400
    if days < 1:
        return jsonify({"error": "days must be at least 1"}), 400
    try:
        budget = min(float(body.get("budget", 5)), 10.0)
    except (TypeError, ValueError):
        budget = 5.0
    try:
        limit = min(int(body.get("limit", 5)), 8)
    except (TypeError, ValueError):
        limit = 5

    try:
        operator, fleet, legs, ap, revision = _generated_pairing_network(body)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if not any(l["o"] == base for l in legs):
        return jsonify({"error": f"no departures from {base} in the route network"}), 400

    search = pairing_engine.Search(legs, ap, days, budget)
    chains = search.run(base, exact_days=True)
    candidates = []
    for chain in chains:
        if pairing_engine.verify(legs, ap, chain, base, days):
            continue
        steps, _ = pairing_engine.walk(legs, ap, chain)
        block = sum(legs[i]["blk"] for i in chain)
        lpd = pairing_engine.legs_per_day(steps)
        candidates.append({
            "chain": list(chain),
            "block": round(block, 2),
            "dacv": round(block / days, 3) if days else 0,
            "legs_per_day": lpd,
            "routing": _chain_routing(legs, chain),
            "shape_ok": pairing_engine.shape_ok(lpd),
        })
    # Score by efficiency (block/day), not raw block — maximizing raw block
    # is the diagnosed bug that made an older version of this builder always
    # pick the longest constructible trip regardless of how much dead time
    # it carried.
    candidates.sort(key=lambda c: -c["dacv"])
    return jsonify({"base": base, "days": days, "operator": operator, "revision": revision, "candidates": candidates[:limit]})


@app.route("/pairings/accept", methods=["POST"])
def accept_pairing():
    body = request.get_json(silent=True) or {}
    base = (body.get("base") or "").strip().upper()
    chain = body.get("chain")
    if not base or not isinstance(chain, list) or not chain:
        return jsonify({"error": "base and chain are required"}), 400
    try:
        chain = [int(i) for i in chain]
    except (TypeError, ValueError):
        return jsonify({"error": "chain must be a list of leg indices"}), 400

    try:
        operator, fleet, legs, ap, revision = _generated_pairing_network(body)
    except ValueError as error:
        return jsonify({"error": str(error)}), 400
    if (operator != "NAC" or "revision" in body) and body.get("revision") != revision:
        return jsonify({"error": "The schedule changed. Generate the pairing again."}), 409
    if any(index < 0 or index >= len(legs) for index in chain):
        return jsonify({"error": "Chain references an unknown leg"}), 400
    try:
        steps, _ = pairing_engine.walk(legs, ap, chain)
    except (IndexError, KeyError):
        return jsonify({"error": "chain references an unknown leg — route network may have changed"}), 400
    days_walked = steps[-1]["day"]
    problems = pairing_engine.verify(legs, ap, chain, base, days_walked)
    if problems:
        return jsonify({"error": "candidate failed re-verification: " + "; ".join(problems)}), 400

    row = _pbs_row()
    if not row:
        row = PbsImport(user_id=current_user.id, meta={"operator": operator, "fleet": fleet, "base": base})
        db.session.add(row)
    elif not row.meta:
        row.meta = {"operator": operator, "fleet": fleet, "base": base}

    seq_no = _next_generated_seq_number(row.sequences or [])
    now = datetime.now(timezone.utc)
    period = pbs_format.bid_period(now.year, now.month)
    lines, _ops = pbs_build.to_pbs(legs, ap, chain, base, int(seq_no), 0, period)
    text = pbs_format.build_text(
        [lines], base, ap.city(base).upper(), now.strftime("%B %Y").upper(), period,
    )
    parsed = pbs_parser.parse_pbs(text)
    if not parsed:
        return jsonify({"error": "internal error: could not build sequence text"}), 500
    new_sequence = {**parsed[0], "_pack_opr": operator, "_pack_fleet": fleet, "_pack_base": base}
    row.sequences = (row.sequences or []) + [new_sequence]
    db.session.commit()
    return jsonify(new_sequence)


def _pairing_edit_revision(seq):
    return hashlib.sha256(json.dumps(seq, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _logged_pairing_positions(seq):
    positions = set()
    for row in Leg.query.filter_by(user_id=current_user.id).all():
        data = row.data or {}
        if not _sequence_keeps_row(seq, row) or not any(_ffd_instant(v) for v in _history_oooi(data).values()):
            continue
        number = str(data.get("flight_number") or row.flight_number or "").strip()
        matches = [(day, i, leg) for day in seq.get("duty_days") or []
                   for i, leg in enumerate(day.get("legs") or [])
                   if str(leg.get("flight_number") or "").strip() == number
                   and _airport_icao(leg.get("origin", "")) == _airport_icao(data.get("origin", ""))
                   and _airport_icao(leg.get("destination", "")) == _airport_icao(data.get("destination", ""))
                   and (data.get("pbs_duty_day") is None or day["duty_day"] == data["pbs_duty_day"])]
        if len(matches) > 1 and seq.get("start_date"):
            try:
                start = datetime.strptime(seq["start_date"], "%Y-%m-%d").date()
                stamp = data.get("dep_date") or row.dep_date or ""
                date = next((datetime.strptime(stamp, fmt).date() for fmt in ("%m/%d/%y", "%Y-%m-%d")
                             if re.fullmatch(r"\d{2}/\d{2}/\d{2}" if fmt == "%m/%d/%y" else r"\d{4}-\d{2}-\d{2}", stamp)), None)
                dated = [(day, i, leg) for day, i, leg in matches
                         if start + timedelta(days=_trip_calendar_day(day, leg)-1) == date]
                if dated:
                    matches = dated
            except (TypeError, ValueError):
                pass
        # Ambiguous old records lock every candidate, rather than permit loss.
        positions.update((day["duty_day"], i) for day, i, _ in matches)
    return positions


def _protect_logged_pairing(seq, replacement):
    """Keep the entire flown prefix in place; never rewrite saved OOOI rows."""
    positions = _logged_pairing_positions(seq)
    if not positions:
        return None
    last = max(positions)
    if replacement.get("start_date") != seq.get("start_date"):
        return "Recorded legs are locked. Keep the trip start date and edit only upcoming legs."
    def prefix(trip):
        return [(day["duty_day"], i, _trip_calendar_day(day, leg), tuple(str(leg.get(k) or "") for k in
                 ("flight_number", "origin", "destination", "dep_local", "arr_local")))
                for day in trip.get("duty_days") or []
                for i, leg in enumerate(day.get("legs") or []) if (day["duty_day"], i) <= last]
    if prefix(seq) != prefix(replacement):
        return "Recorded legs are locked. This change would replace or remove logged flying. Edit after the last recorded leg."
    return None


@app.post("/pbs/sequences/<seq_number>/layovers/<int:duty_day>/propose-edit")
def propose_layover_edit(seq_number, duty_day):
    row = _pbs_row()
    seq = next((s for s in (row.sequences if row else []) if s.get("seq") == seq_number), None)
    if not seq:
        return jsonify(error="Sequence not found"), 404
    body = request.get_json(silent=True) or {}
    try:
        updated, meta = pairing_edit.extend_layover(seq, duty_day, body.get("resume_date"))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    problem = _protect_logged_pairing(seq, updated)
    if problem:
        return jsonify(error=problem), 409
    future_keys = {(d["duty_day"], i) for d in seq.get("duty_days") or []
                   if d["duty_day"] > duty_day for i, _ in enumerate(d.get("legs") or [])}
    groups = _mot_rows_for_sequence(seq)
    if any(_ffd_instant((r.data or {}).get("ffd_signed_at")) for k, rows in groups.items()
           if k in future_keys for r in rows):
        return jsonify(error="A later duty has already started. Keep its dates and correct actual records in HI117."), 409
    preview_id = hashlib.sha256(os.urandom(32)).hexdigest()
    pending = dict(row.pending_edits or {})
    pending[seq_number] = dict(preview_id=preview_id, sequence=updated, violations=[], meta=meta,
                               source_revision=_pairing_edit_revision(seq))
    row.pending_edits = pending
    db.session.commit()
    return jsonify(preview_id=preview_id, preview=_decorate_sequence(updated, seq.get("_pack_opr") or ""), meta=meta)


@app.route("/pbs/sequences/<seq_number>/legs/<int:duty_day>/<int:leg_index>/propose-edit", methods=["POST"])
def propose_leg_edit(seq_number, duty_day, leg_index):
    row = _pbs_row()
    seq = next((s for s in (row.sequences if row else []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    locked = _logged_pairing_positions(seq)
    if locked and (duty_day, leg_index) <= max(locked):
        return jsonify(error="Recorded legs are locked. Edit an upcoming leg; actual-time corrections remain in HI117."), 409
    body = request.get_json(silent=True) or {}
    new_destination = body.get("new_destination")
    flight_number = body.get("flight_number") or None
    manual = body.get("manual") or None
    if not new_destination:
        return jsonify({"error": "new_destination is required"}), 400

    legs, ap = _recovery_route_data(seq)
    first_day = seq["duty_days"][0] if seq["duty_days"] else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day["legs"] else ""

    new_seq, violations, meta = pairing_edit.apply_leg_edit(
        seq, dom, ap, legs, duty_day, leg_index,
        new_destination=new_destination, flight_number=flight_number, manual=manual,
    )
    if new_seq is None:
        return jsonify({"error": "; ".join(violations) or "could not apply that edit"}), 400

    problem = _protect_logged_pairing(seq, new_seq)
    if problem:
        return jsonify(error=problem), 409
    pending = dict(row.pending_edits or {})
    preview_id = hashlib.sha256(os.urandom(32)).hexdigest()
    pending[seq_number] = {"preview_id": preview_id, "sequence": new_seq, "violations": violations, "meta": meta,
                           "source_revision": _pairing_edit_revision(seq)}
    row.pending_edits = pending
    db.session.commit()
    return jsonify({"preview_id": preview_id, "legal": not violations, "violations": violations, "preview": new_seq, "meta": meta})


@app.route("/pbs/sequences/<seq_number>/legs/resolve-edit", methods=["POST"])
def resolve_leg_edit(seq_number):
    row = _pbs_row()
    if not row:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    action = body.get("action")
    if action not in ("confirm", "reject"):
        return jsonify({"error": "action must be 'confirm' or 'reject'"}), 400
    staged = (row.pending_edits or {}).get(seq_number)
    if not staged:
        return jsonify({"error": "no pending edit for this sequence"}), 404

    if action == "confirm":
        if body.get("preview_id") and body["preview_id"] != staged.get("preview_id"):
            return jsonify(error="A newer preview replaced this edit. Review changes again."), 409
        current = next((s for s in row.sequences or [] if s["seq"] == seq_number), None)
        if not current or staged.get("source_revision") != _pairing_edit_revision(current):
            return jsonify(error="The pairing changed. Preview the edit again before applying it."), 409
        problem = _protect_logged_pairing(current, staged["sequence"])
        if problem:
            return jsonify(error=problem), 409
        row.sequences = [
            staged["sequence"] if s["seq"] == seq_number else s
            for s in (row.sequences or [])
        ]
    pending = dict(row.pending_edits or {})
    pending.pop(seq_number, None)
    row.pending_edits = pending
    db.session.commit()
    return jsonify(staged["sequence"] if action == "confirm" else {"ok": True})


def _delay_minutes_between(start_hhmm, end_hhmm):
    """Forward clock minutes from start to end, allowing a midnight delay."""
    start = round(pairing_edit._hhmm_to_dec(start_hhmm) * 60)
    end = round(pairing_edit._hhmm_to_dec(end_hhmm) * 60)
    return int((end - start) % (24 * 60))


def _delay_zulu(hhmm, station, airports):
    return pairing_edit._dec_to_hhmm(
        pairing_edit._hhmm_to_dec(hhmm) - airports.off(station))


def _recommended_crew_delay(day, leg_index, leg, airports):
    """Smallest delay needed to make the inbound-crew MCT, capped at 15."""
    if leg_index <= 0:
        return 0
    previous = (day.get("legs") or [])[leg_index - 1]
    if previous.get("destination") != leg.get("origin"):
        return 0
    arrival = _recovery_clock(previous.get("est_in") or previous.get("arr_local"))
    departure = _recovery_clock(leg.get("est_out") or leg.get("dep_local"))
    if not arrival or not departure:
        return 0
    gap = _delay_minutes_between(arrival, departure)
    mct = round(pairing_engine.mct_after_arrival(
        airports, previous.get("origin") or previous.get("destination"),
        previous.get("destination"), operational=True,
        regional=pairing_edit._regional_equipment(previous.get("equipment")),
    ) * 60)
    needed = max(0, mct - gap)
    return needed if needed <= 15 else 0


@app.route("/pbs/sequences/<seq_number>/legs/<int:duty_day>/<int:leg_index>/delay", methods=["POST"])
def delay_sequence_leg(seq_number, duty_day, leg_index):
    """Preview, then permanently authorize, a schedule-originated delay."""
    pbs_row = _pbs_row()
    seq = next((s for s in (pbs_row.sequences if pbs_row else [])
                if s.get("seq") == seq_number), None)
    if not seq:
        return jsonify(error="sequence not found"), 404
    day = next((d for d in (seq.get("duty_days") or [])
                if d.get("duty_day") == duty_day), None)
    if not day or not 0 <= leg_index < len(day.get("legs") or []):
        return jsonify(error="flight not found in this trip"), 404

    body = request.get_json(silent=True) or {}
    leg = day["legs"][leg_index]
    code = str(body.get("delay_code") or "").strip().zfill(2)
    code_info = delay_codes.BY_CODE.get(code)
    if not code_info:
        return jsonify(error="Choose a valid IATA delay code"), 400
    details = " ".join(str(body.get("details") or "").split())
    if len(details) > 240:
        return jsonify(error="Delay details must be 240 characters or fewer"), 400

    _network, airports = _recovery_route_data(seq)
    old_local = _recovery_clock(leg.get("est_out") or leg.get("dep_local"))
    published_local = _recovery_clock(leg.get("dep_local"))
    if not old_local or not published_local:
        return jsonify(error="This flight has no valid published departure time"), 400
    proposed_local = _recovery_clock(body.get("new_departure"))
    recommended = _recommended_crew_delay(day, leg_index, leg, airports)
    if not proposed_local and recommended:
        proposed_local = pairing_edit._dec_to_hhmm(
            pairing_edit._hhmm_to_dec(old_local) + recommended / 60.0)
    if not proposed_local:
        return jsonify(error="Enter the new local departure time"), 400

    incremental = _delay_minutes_between(old_local, proposed_local)
    total_delay = _delay_minutes_between(published_local, proposed_local)
    if incremental <= 0:
        return jsonify(error="The new departure must be later than the current departure"), 400
    if incremental > 12 * 60:
        return jsonify(error="The delay must be less than 12 hours"), 400

    old_z = _delay_zulu(old_local, leg["origin"], airports)
    new_z = _delay_zulu(proposed_local, leg["origin"], airports)
    arrival_base = _recovery_clock(leg.get("est_in") or leg.get("arr_local"))
    new_arrival = (pairing_edit._dec_to_hhmm(
        pairing_edit._hhmm_to_dec(arrival_base) + incremental / 60.0)
        if arrival_base else "")
    reason = code_info["label"] + (f" — {details}" if details else "")
    authorization_text = (
        f"Authorize delay of {old_local} to {proposed_local} L / "
        f"{old_z} to {new_z} Z due to {code_info['code']} "
        f"{code_info['alpha']} — {reason}?"
    )
    preview = {
        "flight_number": leg.get("flight_number"),
        "old_dep_local": old_local, "new_dep_local": proposed_local,
        "old_dep_z": old_z, "new_dep_z": new_z,
        "new_arr_local": new_arrival, "delay_minutes": total_delay,
        "incremental_delay_minutes": incremental,
        "recommended_delay_minutes": recommended,
        "delay_code": code_info["code"], "delay_code_alpha": code_info["alpha"],
        "delay_reason": reason, "authorization_text": authorization_text,
    }
    if not body.get("confirm"):
        return jsonify(preview)

    authorized_at = datetime.now(timezone.utc).isoformat()
    event = {
        **preview,
        "authorized_at": authorized_at,
        "authorized_by": current_user.username,
    }
    new_sequences = copy.deepcopy(pbs_row.sequences or [])
    saved_seq = next(s for s in new_sequences if s.get("seq") == seq_number)
    saved_day = next(d for d in saved_seq.get("duty_days") or []
                     if d.get("duty_day") == duty_day)
    saved_leg = saved_day["legs"][leg_index]
    history = list(saved_leg.get("delay_history") or [])
    history.append(event)
    saved_leg.update({
        "status": "Delayed", "flight_status": "Delayed",
        "est_out": proposed_local, "est_out_z": new_z,
        "est_in": new_arrival, "delay_minutes": total_delay,
        "delay_code": code_info["code"], "delay_code_alpha": code_info["alpha"],
        "delay_reason": reason, "delay_authorized_at": authorized_at,
        "delay_authorized_by": current_user.username, "delay_history": history,
    })
    pbs_row.sequences = new_sequences

    generated = _find(
        leg.get("flight_number"), day.get("date") or "",
        leg.get("origin"), leg.get("destination"), seq_number, duty_day)
    if generated:
        generated_history = list(generated.data.get("delay_history") or [])
        generated_history.append(event)
        generated.data = {**generated.data,
            "status": "Delayed", "flight_status": "Delayed",
            "est_out": proposed_local, "est_out_z": new_z,
            "est_in": new_arrival, "delay_minutes": total_delay,
            "delay_code": code_info["code"], "delay_code_alpha": code_info["alpha"],
            "delay_reason": reason, "delay_authorized_at": authorized_at,
            "delay_authorized_by": current_user.username,
            "delay_history": generated_history,
        }
        ReleaseCache.query.filter_by(leg_id=generated.id).delete()

    _refresh_turn_estimates(seq_number)
    db.session.commit()
    return jsonify({**preview, "saved": True, "flight_status": "Delayed",
                    "delay_authorized_at": authorized_at,
                    "delay_authorized_by": current_user.username})


@app.route("/fos/<int:leg_id>")
def view_fos(leg_id):
    record = _get_leg(leg_id)
    if not record:
        return Response(
            f"No leg with id {leg_id}. POST a leg to /generate first.",
            status=404, mimetype="text/plain",
        )
    # Viewing a leg (not just generating one) makes it "current" too —
    # matches the old fos_last_leg-on-every-page-load localStorage behavior.
    current_user.current_leg_id = leg_id
    _refresh_turn_estimates(record.get("seq"))
    db.session.commit()
    record = _get_leg(leg_id)
    return Response(render_fos_html(record), mimetype="text/html",
                    headers={"Cache-Control": "no-store"})


@app.route("/fos/<int:leg_id>/signin", methods=["POST"])
def toggle_signin(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    data = _save_leg(row, {**row.data, "signed_in": not row.data.get("signed_in", False)})
    return jsonify({"signed_in": data["signed_in"]})


@app.route("/fos/<int:leg_id>/fit-for-duty", methods=["POST"])
def toggle_ffd(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    data = _save_leg(row, {**row.data, "fit_for_duty": not row.data.get("fit_for_duty", False)})
    return jsonify({"fit_for_duty": data["fit_for_duty"]})


@app.route("/fos/<int:leg_id>/unsign-ffd", methods=["POST"])
def unsign_ffd(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    # Lock the same sequence record as signing before changing its day anchor.
    pbs = PbsImport.query.filter_by(user_id=current_user.id).with_for_update().first()
    sequences = copy.deepcopy(pbs.sequences or []) if pbs else []
    seq = next((s for s in sequences if s["seq"] == row.data.get("seq")), None)
    data = dict(row.data)
    data["fit_for_duty"] = False
    for key in ("ffd_signature", "ffd_signed_at", "ffd_signed_by", "ffd_first_signed_at",
                "ffd_source", "ffd_packet"):
        data.pop(key, None)
    # Acceptance depends on FFD. Preserve its audit ledger, but require fresh acceptance.
    state = copy.deepcopy(data.get("aircraft_state") or {})
    state.pop("acceptance", None)
    if "aircraft_state" in data:
        data["aircraft_state"] = state
    row.data = data
    if seq:
        dn, _ = _duty_day_for_leg(seq, row)
        day = next((d for d in seq.get("duty_days", []) if d["duty_day"] == dn), None)
        if day is not None:
            day.pop("ffd_started_at", None)
            rows = [r for (n, _), group in _mot_rows_for_sequence(seq).items()
                    if n == dn for r in group]
            first = _day_ffd_start(day, rows)
            if first:
                day["ffd_started_at"] = first.isoformat()
            pbs.sequences = sequences
    _save_leg(row, data)
    LOG.info("UNSIGN FFD leg=%s by=%s", leg_id, current_user.username)
    return jsonify({"fit_for_duty": False})


@app.route("/fos/<int:leg_id>/gates", methods=["POST"])
def set_gates(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    changes = {}
    if "dep_gate" in body:
        changes["dep_gate"] = body["dep_gate"]
    if "arr_gate" in body:
        changes["arr_gate"] = body["arr_gate"]
    for key in ("dep_gate", "arr_gate"):
        if key in changes:
            changes[key + "_assigned"] = True
    # Stored so the panel can be repainted later without another lookup —
    # see DEFAULT_LEG["aero_suggestion"]. Guarded to a dict so a malformed
    # body can't put a string or a list where the page expects an object.
    if isinstance(body.get("suggestion"), dict):
        changes["aero_suggestion"] = body["suggestion"]
    data = _save_leg(row, {**row.data, **changes})
    return jsonify({"dep_gate": data.get("dep_gate", ""), "arr_gate": data.get("arr_gate", "")})


@app.route("/fos/<int:leg_id>/bookmark", methods=["POST"])
def toggle_bookmark(leg_id):
    """Preflight Docs' bookmark toggle — persisted per leg in Leg.data
    (no dedicated table; this app already keeps a leg's whole state in
    that JSON blob, same as signed_in/fit_for_duty above)."""
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    doc = (body.get("doc") or "").strip()
    if not doc:
        return jsonify({"error": "doc code required"}), 400
    bookmarked = list(row.data.get("bookmarked_docs") or [])
    cabin_zone_allowed = True
    if doc == "CZR" or "CZR" in bookmarked:
        cached = ReleaseCache.query.filter_by(leg_id=leg_id).first()
        cabin_zone_allowed = _cabin_zone_allowed(row.data, (cached.payload or {}) if cached else {})
        if doc == "CZR" and not cabin_zone_allowed:
            return jsonify(error="Document not found"), 404
    if doc in bookmarked:
        bookmarked.remove(doc)
    else:
        bookmarked.append(doc)
    _save_leg(row, {**row.data, "bookmarked_docs": bookmarked})
    return jsonify(bookmarked_docs=[code for code in bookmarked if code != "CZR" or cabin_zone_allowed])


@app.route("/fos/<int:leg_id>/resolve-date-slip", methods=["POST"])
def resolve_date_slip(leg_id):
    """Acknowledge a redispatch date change without rewriting the schedule."""
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    body = request.get_json(silent=True) or {}
    action = body.get("action")
    if action not in ("confirm", "reject"):
        return jsonify({"error": "action must be 'confirm' or 'reject'"}), 400
    new_data = dict(row.data)
    new_data["pending_date_slip"] = None
    data = _save_leg(row, new_data)
    return jsonify({"id": data["id"], "pairing_sched_out": data.get("pairing_sched_out"), "pairing_sched_in": data.get("pairing_sched_in")})


# ---------------------------------------------------------------------------
# Mid-trip recovery — the leg currently being viewed diverted/overran and the
# rest of its pairing is no longer trustworthy. Finds a legal way back to
# base from wherever the pilot actually ended up (pairing_edit.py, built on
# pairing_engine.Search.run_from), instead of the only previous option —
# hand-editing the raw PBS text and re-importing it.
# ---------------------------------------------------------------------------
def _duty_day_for_leg(seq, leg_row):
    """Which (duty_day, leg_index) in `seq` this flown Leg row came from —
    matched the same ICAO-normalized way _find()/carry_from already compare
    a PBS-pairing leg's raw station codes against a SimBrief-enriched leg's
    OFP codes, since Leg rows don't carry their duty_day/leg_index directly."""
    flight_number = str(leg_row.data.get("flight_number") or getattr(leg_row, "flight_number", "") or "").strip()
    origin_icao = _airport_icao(leg_row.data.get("origin", ""))
    dest_icao = _airport_icao(leg_row.data.get("destination", ""))
    for day in seq.get("duty_days") or []:
        if leg_row.data.get("pbs_duty_day") is not None and day["duty_day"] != leg_row.data["pbs_duty_day"]:
            continue
        for i, leg in enumerate(day.get("legs") or []):
            if (
                leg.get("flight_number") == flight_number
                and _airport_icao(leg.get("origin", "")) == origin_icao
                and _airport_icao(leg.get("destination", "")) == dest_icao
            ):
                return day["duty_day"], i
    return None, None


@app.route("/fos/<int:leg_id>/recover", methods=["POST"])
def recover_leg(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    seq_number = row.data.get("seq")
    if not seq_number:
        return jsonify({"error": "this leg has no SEQ — nothing to recover into"}), 400
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found — it may have been deleted"}), 404

    body = request.get_json(silent=True) or {}
    actual_destination = (body.get("actual_destination") or "").strip().upper()
    actual_arrival_local = body.get("actual_arrival_local")
    if not actual_destination or not actual_arrival_local:
        return jsonify({"error": "actual_destination and actual_arrival_local are required"}), 400

    duty_day, leg_index = _duty_day_for_leg(seq, row)
    if duty_day is None:
        return jsonify({"error": "couldn't match this flight to a leg in its own sequence"}), 400

    first_day = seq["duty_days"][0] if seq["duty_days"] else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day["legs"] else ""
    if not dom:
        return jsonify({"error": "sequence has no origin to recover back to"}), 400

    legs, ap = pairing_engine.get_route_data()
    try:
        budget = min(float(body.get("budget", 8)), 10.0)
    except (TypeError, ValueError):
        budget = 8.0
    candidates, violations = pairing_edit.recover_from_disruption(
        seq, dom, ap, legs, duty_day, leg_index, actual_destination, actual_arrival_local, budget=budget,
    )
    if not candidates:
        return jsonify({"error": "; ".join(violations) or "no legal recovery found"}), 400
    return jsonify({
        "seq": seq_number, "duty_day": duty_day, "leg_index": leg_index,
        "actual_destination": actual_destination, "actual_arrival_local": actual_arrival_local,
        "candidates": candidates,
    })


@app.route("/fos/<int:leg_id>/recover/accept", methods=["POST"])
def recover_leg_accept(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    seq_number = row.data.get("seq")
    pbs_row = _pbs_row()
    seq = next((s for s in (pbs_row.sequences if pbs_row else []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    body = request.get_json(silent=True) or {}
    required = ("actual_destination", "actual_arrival_local", "chain", "day_number",
                "dlegs_today", "dblk_today", "duty_report_utc", "total_days")
    if any(body.get(k) is None for k in required):
        return jsonify({"error": f"missing one of: {', '.join(required)}"}), 400

    duty_day, leg_index = _duty_day_for_leg(seq, row)
    if duty_day is None:
        return jsonify({"error": "couldn't match this flight to a leg in its own sequence"}), 400

    legs, ap = pairing_engine.get_route_data()
    first_day = seq["duty_days"][0] if seq["duty_days"] else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day["legs"] else ""
    day = next((d for d in seq["duty_days"] if d["duty_day"] == duty_day), None)
    disrupted_leg = day["legs"][leg_index] if day else None
    actual_destination = (body.get("actual_destination") or "").strip().upper()
    chain = [int(i) for i in body["chain"]]

    # Defense in depth: re-verify the chosen chain before splicing it in —
    # same reasoning as /pairings/accept re-verifying a freshly generated
    # candidate — the client only sent back seed data from a prior stateless
    # /recover response, don't trust it blindly.
    try:
        _, actual_arrival_utc, _ = pairing_edit.anchor_arrival(
            ap, disrupted_leg, actual_destination, body["actual_arrival_local"],
        )
    except (ValueError, KeyError, TypeError) as e:
        return jsonify({"error": f"invalid disruption data: {e}"}), 400
    problems = pairing_engine.verify_from(
        legs, ap, chain, dom, actual_destination, actual_arrival_utc,
        int(body["day_number"]), int(body["dlegs_today"]), float(body["dblk_today"]),
        float(body["duty_report_utc"]), int(body["total_days"]),
    )
    if problems:
        return jsonify({"error": "candidate failed re-verification: " + "; ".join(problems)}), 400

    new_seq, errs = pairing_edit.apply_recovery(
        seq, dom, ap, legs, duty_day, leg_index,
        actual_destination, body["actual_arrival_local"],
        chain, int(body["day_number"]), int(body["dlegs_today"]),
        float(body["dblk_today"]), float(body["duty_report_utc"]), int(body["total_days"]),
    )
    if new_seq is None:
        return jsonify({"error": "; ".join(errs) or "could not apply recovery"}), 400

    problem = _protect_logged_pairing(seq, new_seq)
    if problem:
        return jsonify(error=problem), 409
    pbs_row.sequences = [new_seq if s["seq"] == seq_number else s for s in pbs_row.sequences]
    db.session.commit()
    return jsonify(new_seq)


# ---------------------------------------------------------------------------
# "Timed out into rest" — the other common disruption shape: nothing
# diverted, a delay just pushed the rest of a duty day past legal limits, so
# the remainder gets pushed to the next day instead. Distinct from
# /recover above (which is for "ended up somewhere different"): this only
# needs to know when duty actually ended, not a different destination.
# Tries the cheapest fix first (replay the exact original plan, just
# later); falls back to a day-scoped search that still tries to reach the
# original day's own planned destination, preserving every day after it.
# ---------------------------------------------------------------------------
@app.route("/pbs/sequences/<seq_number>/recover-options", methods=["POST"])
def recover_options(seq_number):
    """Recovery options for one leg of one duty day, worked in priority
    order and labelled with which priority answered.

    Body: {duty_day, leg_index, kind, at, station?}. `kind` is the
    disruption — late_departure / late_arrival / diverted / cancelled — and
    `at` is the one time that kind implies (new departure, actual arrival,
    or when you are available again). `station` only matters for a
    diversion, where you are somewhere the pairing never planned for.

    Priorities, first one that yields anything wins:

      day_intact  reach this day's own planned destination, so every later
                  day reattaches exactly as printed
      same_length rebuild through to domicile without adding a day
      get_home    domicile, extra days allowed

    Whether the duty clock has started is NOT asked — it is read from FFD.
    Unsigned means the day has not begun and the crew can be fully
    reassigned off a fresh report; signed means duty is running from
    ffd_signed_at and only what fits the remaining period is offered.
    """
    seq = next((x for x in _pbs_sequences() if x["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    body = request.get_json(silent=True) or {}
    try:
        duty_day = int(body.get("duty_day"))
        leg_index = int(body.get("leg_index"))
    except (TypeError, ValueError):
        return jsonify({"error": "duty_day and leg_index are required"}), 400
    kind = (body.get("kind") or "").strip() or "late_departure"
    if kind not in _DISRUPTION_LABELS:
        return jsonify({"error": f"unknown disruption type {kind!r}"}), 400
    at_hhmm = _recovery_clock(body.get("at"))
    if not at_hhmm:
        return jsonify({"error": "a time in HHMM is required"}), 400

    days = seq.get("duty_days") or []
    day = next((d for d in days if d.get("duty_day") == duty_day), None)
    if not day:
        return jsonify({"error": f"sequence has no duty day {duty_day}"}), 404
    day_legs = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(day_legs):
        return jsonify({"error": "no such leg on that day"}), 404
    leg = day_legs[leg_index]

    first_day = days[0] if days else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day.get("legs") else ""
    if not dom:
        return jsonify({"error": "sequence has no origin to recover back to"}), 400

    # FFD state decides the constraint. Read off whichever Leg row belongs to
    # this sequence and this flight — a day the pilot never generated a leg
    # for simply has no signature, which is itself the answer.
    signed, report_hhmm = False, (day.get("report") or "")
    for row in Leg.query.filter_by(user_id=current_user.id).all():
        if not _sequence_keeps_row(seq, row):
            continue
        if (row.data.get("flight_number") or "").strip() == (leg.get("flight_number") or "").strip():
            signed = bool(row.data.get("fit_for_duty"))
            break
    originated = leg_index > 0 or duty_day > (days[0].get("duty_day") if days else 1)

    legs_net, ap = _recovery_route_data(seq)

    # Where the crew is and from when, which is all the engine needs. A late
    # departure or a cancellation leaves them at the leg's ORIGIN; a late
    # arrival puts them at the planned destination; a diversion somewhere
    # else entirely.
    #
    # Two shapes, not four. A cancellation and a departure going late both
    # leave the crew standing at the ORIGIN with the planned leg not flown
    # as planned — what they actually fly next has to be searched for, so
    # the leg is dropped rather than rewritten. A late arrival or a
    # diversion did fly: the leg happened, it just ended somewhere or
    # sometime other than planned.
    drop_disrupted = kind in ("late_departure", "cancelled", "reassigned")
    if drop_disrupted:
        at_station = leg.get("origin")
    elif kind == "late_arrival":
        at_station = leg.get("destination")
    else:
        at_station = (body.get("station") or "").strip().upper() or leg.get("destination")

    tiers = []
    try:
        # 1. Day intact — everything after this day survives untouched.
        # FFD unsigned: the day has not begun, so `at` IS the report time.
        # Signed: duty is already running, so `at` is when it ended and the
        # engine adds minimum rest as it always has.
        cands, target, reached = pairing_edit.day_scoped_recovery(
            seq, dom, ap, legs_net, duty_day, leg_index,
            at_hhmm if signed else None,
            report_local=None if signed else at_hhmm,
        )
        # Only offer what can actually be accepted. day_scoped_recovery
        # searches the disrupted day in isolation; apply_day_patch then
        # re-checks that the patch's later release still leaves legal rest
        # before the first reattached day, and can legitimately refuse.
        # Filtering here rather than at accept time means the pilot never
        # taps an option that turns out to be illegal.
        applicable = []
        for c in cands[:_REC_TRY_MAX]:
            if len(applicable) >= _REC_SHOW_MAX:
                break
            try:
                patched, _errs = pairing_edit.apply_day_patch(
                    seq, dom, ap, legs_net, duty_day, leg_index,
                    at_hhmm if signed else None,
                    c["chain"], c["day_number"], c["dlegs_today"],
                    c["dblk_today"], c["duty_report_utc"], c["total_days"],
                    reattach=reached,
                    report_local=None if signed else at_hhmm,
                )
            except Exception as e:
                LOG.warning(f"day patch trial failed for {seq_number}: {e}")
                continue
            if patched is not None:
                # The trial apply already built the repaired trip, so the
                # legs it would give are free to carry along.
                c = dict(c, days=_candidate_days(patched, duty_day))
                applicable.append(c)
        if applicable:
            tiers.append({"tier": "day_intact", "target": target,
                          "reached_target": reached, "candidates": applicable})
    except Exception as e:
        LOG.warning(f"day_scoped_recovery failed for {seq_number} d{duty_day}: {e}")

    if not tiers:
        for tier_name, extra in (("same_length", 0), ("get_home", 2)):
            try:
                cands, violations = pairing_edit.recover_from_disruption(
                    seq, dom, ap, legs_net, duty_day, leg_index,
                    at_station, at_hhmm, max_extra_days=extra,
                    drop_disrupted=drop_disrupted, availability_same_day=kind in ("cancelled", "reassigned"),
                )
            except Exception as e:
                LOG.warning(f"recover_from_disruption({extra}) failed: {e}")
                cands, violations = [], [str(e)]
            applicable = []
            for c in cands[:_REC_TRY_MAX]:
                if len(applicable) >= _REC_SHOW_MAX:
                    break
                try:
                    rebuilt, _errs = pairing_edit.apply_recovery(
                        seq, dom, ap, legs_net, duty_day, leg_index,
                        at_station, at_hhmm,
                        c["chain"], c["day_number"], c["dlegs_today"],
                        c["dblk_today"], c["duty_report_utc"], c["total_days"],
                        drop_disrupted=drop_disrupted, availability_same_day=kind in ("cancelled", "reassigned"),
                    )
                except Exception as e:
                    LOG.warning(f"recovery trial failed for {seq_number}: {e}")
                    continue
                if rebuilt is not None:
                    applicable.append(dict(c, days=_candidate_days(rebuilt, duty_day)))
            if applicable:
                tiers.append({"tier": tier_name, "target": dom,
                              "reached_target": True, "candidates": applicable})
                break

    return jsonify({
        "seq": seq_number, "duty_day": duty_day, "leg_index": leg_index,
        "kind": kind, "at": at_hhmm, "station": at_station,
        "ffd_signed": signed, "originated": originated,
        "report": report_hhmm,
        "repair_window_end": _repair_window_end(at_hhmm, report_hhmm, originated),
        "leg": {"flight_number": leg.get("flight_number"), "origin": leg.get("origin"),
                "destination": leg.get("destination"), "dep_local": leg.get("dep_local")},
        "options": tiers,
    })


def _disruption_start(ap, days, day, leg, leg_index, kind, at_hhmm, station_hint):
    """Where the disruption leaves the crew, and in what duty state.

    Returns (start, prefix_steps, error). `prefix_steps` is whatever they
    genuinely flew before the repair begins — the legs earlier in the day,
    plus the disrupted leg itself when it actually operated (a diversion or
    an overrun) and not when it never left the gate.
    """
    day_legs = day.get("legs") or []
    kept = day_legs[:leg_index]
    drop = kind in ("late_departure", "cancelled", "reassigned")
    try:
        if drop:
            station, avail = pairing_edit.anchor_available(
                ap, leg, kept, at_hhmm, cancelled=kind in ("cancelled", "reassigned"))
            legs_flown = len(kept)
            block_flown = sum(pairing_edit._bid_or_hhmm_span_to_dec(l) for l in kept)
            disrupted_step = None
        else:
            station = (station_hint or leg.get("destination")) if kind == "diverted" \
                else leg.get("destination")
            dep_utc, avail, blk = pairing_edit.anchor_arrival(ap, leg, station, at_hhmm)
            legs_flown = len(kept) + 1
            block_flown = sum(pairing_edit._bid_or_hhmm_span_to_dec(l) for l in kept) + blk
            disrupted_step = dict(
                day=day["duty_day"],
                leg=dict(f=leg.get("flight_number", ""), o=leg["origin"], d=station,
                          blk=blk, fleet=leg.get("equipment", "")),
                dep=dep_utc, arr=avail,
            )
    except (ValueError, KeyError) as e:
        return None, None, f"invalid disruption data: {e}"

    if kept:
        first = kept[0]
        report_utc = (pairing_edit._hhmm_to_dec(first["dep_local"])
                      - ap.off(first["origin"]) - pairing_engine.Rules.BRIEF)
    else:
        report_utc = (dep_utc if disrupted_step else avail) - pairing_engine.Rules.BRIEF

    prefix_steps = [dict(
        day=day["duty_day"],
        leg=dict(f=l["flight_number"], o=l["origin"], d=l["destination"],
                  blk=pairing_edit._bid_or_hhmm_span_to_dec(l), fleet=l.get("equipment", "")),
        dep=pairing_edit._hhmm_to_dec(l["dep_local"]) - ap.off(l["origin"]),
        arr=pairing_edit._hhmm_to_dec(l["arr_local"]) - ap.off(l["destination"]),
    ) for l in kept]
    if disrupted_step:
        prefix_steps.append(disrupted_step)

    last_flown = (dict(origin=leg.get("origin"), equipment=leg.get("equipment"))
                  if disrupted_step else kept[-1] if kept else {})

    return {
        "station": station, "avail": avail, "legs_flown": legs_flown,
        "block_flown": block_flown, "report_utc": report_utc,
        "day_number": day["duty_day"], "hbt": ap.off(days[0]["legs"][0]["origin"]),
        "last_origin": last_flown.get("origin"),
        "last_equipment": last_flown.get("equipment"),
    }, prefix_steps, None


def _recovery_clock(value):
    raw = str(value or "").strip()
    if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):?[0-5][0-9]", raw):
        return ""
    return raw.replace(":", "")


@app.route("/pbs/sequences/<seq_number>/disruptions", methods=["POST"])
def report_disruption(seq_number):
    """Record an event in this pilot's messages without replacing the trip."""
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify(error="sequence not found"), 404
    body = request.get_json(silent=True) or {}
    try:
        duty_day, leg_index = int(body.get("duty_day")), int(body.get("leg_index"))
    except (ValueError, TypeError):
        return jsonify(error="Select the affected flight"), 400
    day = next((d for d in seq.get("duty_days", []) if d.get("duty_day") == duty_day), None)
    if not day or not 0 <= leg_index < len(day.get("legs", [])):
        return jsonify(error="Flight not found in this trip"), 404
    kind, at = body.get("kind"), _recovery_clock(body.get("at"))
    if kind not in _DISRUPTION_LABELS or not at:
        return jsonify(error="Choose a disruption type and a valid time from 0000 to 2359"), 400
    leg = day["legs"][leg_index]
    station = (str(body.get("station") or "").strip().upper() if kind == "diverted"
               else leg.get("destination") if kind == "late_arrival" else leg.get("origin"))
    if not station or not re.fullmatch(r"[A-Z]{3,4}", station):
        return jsonify(error="Enter a three- or four-letter arrival airport"), 400
    if kind == "diverted":
        if station == leg.get("destination"):
            return jsonify(error="For arrival at the planned destination, choose Late Arrival"), 400
        _, airports = pairing_engine.get_route_data()
        if not airports.known(station):
            return jsonify(error="Airport is not in this pairing network"), 400
    record = {"flight_number": leg.get("flight_number"), "dep_date": day.get("date") or ""}
    key = f"recover:{seq_number}:{duty_day}:{leg_index}:{kind}:{at}:{station}:reported"
    message = (f"{_msg_prefix(record)} [DISRUPTION] SEQ {seq_number}\n"
               f"TYPE   {_DISRUPTION_LABELS[kind]}\n"
               f"LEG    {leg.get('origin', '')}-{leg.get('destination', '')}  DAY {duty_day}\n"
               f"TIME   {at} LOCAL AT {station}\n"
               "STATUS REPORTED — REASSIGNMENT NOT YET ACCEPTED")
    created = _add_message(current_user.id, "disruption", message, key, record=record)
    return jsonify(reported=True, already_reported=created is None,
                   unacknowledged=_unacked_message_count())


def _remaining_recovery_plan(days, duty_day, leg_index, kind, steps):
    """Follow the published chronology; never re-offer an already flown leg."""
    remaining = []
    for day in days:
        if day["duty_day"] < duty_day:
            continue
        first = leg_index + (kind not in ("late_departure", "reassigned")) if day["duty_day"] == duty_day else 0
        remaining.extend(dict(leg, _duty_day=day["duty_day"])
                         for leg in (day.get("legs") or [])[first:])
    for step in steps:
        flown = step["leg"]
        match = next((i for i, leg in enumerate(remaining)
                      if (str(leg.get("flight_number")), leg.get("origin"), leg.get("destination"))
                      == (str(flown["f"]), flown["o"], flown["d"])), None)
        if match is not None:
            remaining = remaining[match + 1:]
    return remaining


def _next_planned_recovery_leg(days, duty_day, leg_index, kind, steps, station):
    remaining = _remaining_recovery_plan(days, duty_day, leg_index, kind, steps)
    return next((leg for leg in remaining if leg.get("origin") == station), None)


def _recovery_flight_options(ap, legs, state, planned, exclude, body):
    sort = body.get('flight_sort') or 'departure'
    if not isinstance(sort, str) or sort not in {'departure', 'clock', 'flight', 'destination', 'block'}:
        raise ValueError('Unknown flight sort order')
    query = str(body.get('flight_search') or '').strip().upper()
    if len(query) > 80:
        raise ValueError('Flight search must be 80 characters or fewer')
    options = pairing_edit.step_options(ap, legs, state, planned=planned, exclude=exclude, limit=None, manual=True)
    def matches(option):
        city = getattr(ap, 'city', lambda station: station)
        return not query or query in ' '.join(str(option.get(key) or '') for key in
            ('flight_number','origin','destination')).upper() or query in str(city(option['destination'])).upper()
    def key(option):
        if sort == 'clock':
            return option['dep_local'], option['dep_utc']
        if sort == 'destination':
            return option['destination'], option['dep_utc']
        if sort == 'block':
            return option['block'], option['dep_utc']
        if sort == 'flight':
            number = str(option['flight_number'])
            digits = re.search(r'[0-9]+', number)
            return re.sub(r'[0-9]+','',number), int(digits.group()) if digits else 0, number, option['dep_utc']
        return option['dep_utc'], str(option['flight_number'])
    for name in ('same_day', 'after_rest'):
        rows = sorted((option for option in options[name] if matches(option)),
                      key=lambda option: (option.get('cci_delay_minutes', 0) > 180, key(option)))
        options[name + '_total'] = len(rows)
        options[name] = rows[:100]
    if options['planned'] and not matches(options['planned']['as_planned']):
        options['planned'] = None
    return options


def _recovery_include(body, ap):
    raw = body.get('include') or []
    if isinstance(raw, str):
        raw = re.split(r'[,\s]+', raw.strip()) if raw.strip() else []
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError('Include up to 12 airport codes, separated by spaces or commas')
    result = []
    for code in raw:
        if not isinstance(code, str) or not re.fullmatch(r'[A-Za-z]{3,4}', code.strip()):
            raise ValueError('Include airport codes such as DFW or KDFW')
        station = _airport_iata(code)
        if not ap.known(station):
            raise ValueError('Unknown Include airport: ' + code.strip().upper())
        if station not in result:
            result.append(station)
    return result


@app.route("/pbs/sequences/<seq_number>/recover-step", methods=["POST"])
def recover_step(seq_number):
    """One step of building the repair by hand.

    The pilot picks every leg; this only replays what they have picked so
    far and says what the rules allow next. Nothing is ranked, nothing is
    chosen, and no chain is searched for — the compute is theirs.

    `picks` is the network leg indices chosen so far, in order. Replaying
    them each time keeps this stateless, the same way every other route
    here works, and means a Back is just a shorter list.
    """
    seq = next((x for x in _pbs_sequences() if x["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    body = request.get_json(silent=True) or {}
    try:
        duty_day = int(body.get("duty_day"))
        leg_index = int(body.get("leg_index"))
        # Each pick says which list it came from. Inferring it here instead
        # would let the replay disagree with what was actually offered —
        # a leg can be legal only after a rest, and guessing "same day"
        # because its clock time is earlier would rebuild a different trip
        # from the one the pilot chose.
        picks = [{"index": int(p["index"]), "after_rest": bool(p.get("after_rest")),
                  "cci_delay_minutes": int(p.get("cci_delay_minutes") or 0)}
                 for p in (body.get("picks") or [])]
    except (TypeError, ValueError, KeyError):
        return jsonify({"error": "duty_day, leg_index and picks are required"}), 400
    kind = (body.get("kind") or "").strip() or "late_departure"
    if kind not in _DISRUPTION_LABELS:
        return jsonify({"error": f"unknown disruption type {kind!r}"}), 400
    at_hhmm = _recovery_clock(body.get("at"))
    if not at_hhmm:
        return jsonify({"error": "a time in HHMM is required"}), 400

    days = seq.get("duty_days") or []
    day = next((d for d in days if d.get("duty_day") == duty_day), None)
    if not day:
        return jsonify({"error": f"sequence has no duty day {duty_day}"}), 404
    day_legs = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(day_legs):
        return jsonify({"error": "no such leg on that day"}), 404
    leg = day_legs[leg_index]
    dom = days[0]["legs"][0]["origin"] if days and days[0].get("legs") else ""

    legs_net, ap = _recovery_route_data(seq)
    try:
        required = _recovery_include(body, ap)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    drop = kind in ("late_departure", "cancelled", "reassigned")

    startstate, _prefix, err = _disruption_start(
        ap, days, day, leg, leg_index, kind, at_hhmm,
        (body.get("station") or "").strip().upper())
    if err:
        return jsonify({"error": err}), 400

    cancelled = ((str(leg.get("flight_number") or "").strip(), leg["origin"], leg["destination"]),) if kind == "cancelled" else ()
    steps, _rests, endstate, err = pairing_edit.replay_picks(
        ap, legs_net, startstate, picks, exclude=cancelled, manual=True)
    if err:
        return jsonify({"error": err}), 400
    visited = {startstate['station']} | {st['leg']['d'] for st in steps}
    missing_include = [station for station in required if station not in visited]
    station = endstate["station"]
    avail = endstate["avail"]
    legs_flown = endstate["legs_flown"]
    block_flown = endstate["block_flown"]
    report_utc = endstate["report_utc"]
    day_number = endstate["day_number"]
    # Label the trail with the day numbers the trip will actually end up
    # with. replay_picks counts duty periods from the disrupted day, but a
    # day left with no flying at all simply ceases to exist once the repair
    # is rendered — so a preview that counted it would be one ahead of the
    # trip the pilot gets.
    _seen = sorted({st["day"] for st in steps} | ({duty_day} if startstate["legs_flown"] else set()))
    _label = {d: duty_day + i for i, d in enumerate(_seen)}
    trail = [{
        "index": p["index"], "flight_number": st["leg"]["f"],
        "origin": st["leg"]["o"], "destination": st["leg"]["d"],
        "dep_local": pairing_edit._dec_to_hhmm(st["dep"] + ap.off(st["leg"]["o"])),
        "arr_local": pairing_edit._dec_to_hhmm(st["arr"] + ap.off(st["leg"]["d"])),
        "day": _label[st["day"]], "after_rest": bool(p.get("after_rest")),
        "cci_delay_minutes": int(p.get("cci_delay_minutes") or 0),
        "turn_reduced": st.get("turn_reduced", False),
        "recovery_warnings": st.get("recovery_warnings") or [],
    } for p, st in zip(picks, steps)]

    # The leg the pairing said to fly next, if the original trip still has
    # one to offer from where they now stand.
    # A cancelled flight is not flying, so it is neither the next planned
    # leg nor an option anywhere else in this duty day — offering it back
    # as "delay it" was reporting a cancellation and being told to take
    # the cancelled flight. A late departure is the opposite case: that is
    # the same flight, later, which is exactly what delay means.
    cancelled_key = None
    if kind == "cancelled":
        cancelled_key = ((leg.get("flight_number") or "").strip(),
                         leg.get("origin"), leg.get("destination"))
    # Only until the day ends. After a rest it is a new duty day, and that
    # flight number operates again.
    exclude = () if (not cancelled_key or any(p["after_rest"] for p in picks)) \
        else (cancelled_key,)

    planned = _next_planned_recovery_leg(days, duty_day, leg_index, kind, steps, station)

    # Rebuild every remaining published duty day, preserving layovers.
    remaining_plan = [dict(l, _duty_day=d["duty_day"])
                   for d in days if d["duty_day"] >= duty_day
                   for i, l in enumerate(d.get("legs") or [])
                   if d["duty_day"] > duty_day or
                   i >= (leg_index if (drop and kind != "cancelled") else leg_index + 1)]
    cascade = None
    if remaining_plan and not picks and not body.get('options_only'):
        c_picks, placed, stopped = pairing_edit.cascade_delay(
            ap, legs_net, startstate, remaining_plan, picks, exclude=exclude)
        if placed:
            cascade = {
                "picks": c_picks,
                "legs": [{"flight_number": o["flight_number"], "origin": o["origin"],
                          "destination": o["destination"], "dep_local": o["dep_local"],
                          "arr_local": o["arr_local"], "after_rest": o["after_rest"],
                          "cci_delay_minutes": o.get("cci_delay_minutes", 0),
                          "turn_reduced": o.get("turn_reduced", False),
                          "instead_of": o.get("instead_of")}
                         for o in placed],
                "covers": len(placed), "of": len(remaining_plan),
                "stopped_because": stopped,
            }

    rejoin = None
    if picks and not body.get("options_only"):
        remaining = _remaining_recovery_plan(days, duty_day, leg_index, kind, steps)
        # Try each remaining occurrence of this station, preserving the longest
        # legal published suffix that reaches base and required stations.
        for index, next_leg in enumerate(remaining):
            if next_leg.get("origin") != station:
                continue
            suffix = remaining[index:]
            joined_picks, placed, stopped = pairing_edit.cascade_delay(
                ap, legs_net, startstate, suffix, picks, exclude=exclude)
            if stopped or len(placed) != len(suffix) or not placed or placed[-1]["destination"] != dom:
                continue
            if not set(missing_include) <= {flight["destination"] for flight in placed}:
                continue
            rejoin = {"picks": joined_picks, "legs": placed, "kept": len(placed),
                      "skipped": index, "from_day": next_leg["_duty_day"]}
            break

    # Compare complete recoveries for every disruption, alongside the
    # existing planned-flight and manual next-leg choices.
    route = None
    if not body.get("options_only") and (station != dom or day_number <= max(d["duty_day"] for d in days)):
        try:
            rh = pairing_edit.rebuild_pairing(
                seq, dom, ap, legs_net, endstate, exclude=exclude, limit=8, include=missing_include)
        except Exception as e:
            LOG.warning(f"rebuild_pairing failed for {seq_number} d{duty_day}: {e}")
            rh = []
        route = []
        for opt in (rh or []):
            _lbl = {i: duty_day + n for n, i in enumerate(sorted(
                {st["day"] for st in steps + opt["steps"]} | ({duty_day} if startstate["legs_flown"] else set())))}
            route.append({
                "picks": picks + opt["picks"],
                "extra_days": max(0, _lbl[opt["steps"][-1]["day"]] - opt["original_days"]),
                "ends_day": _lbl[opt["steps"][-1]["day"]],
                "original_days": opt["original_days"],
                "objective": opt.get("objective", "fill_pairing"),
                "block": opt["block"],
                "legs_count": opt["legs_count"],
                "routing": [opt["steps"][0]["leg"]["o"]] + [st["leg"]["d"] for st in opt["steps"]],
                "legs": [{
                    "flight_number": st["leg"]["f"], "origin": st["leg"]["o"],
                    "destination": st["leg"]["d"], "day": _lbl[st["day"]],
                    "source_pairings": st["leg"].get("source_pairings") or [],
                    "cci_delay_minutes": st.get("cci_delay_minutes", 0),
                    "turn_reduced": st.get("turn_reduced", False),
                    "dep_local": pairing_edit._dec_to_hhmm(st["dep"] + ap.off(st["leg"]["o"])),
                    "arr_local": pairing_edit._dec_to_hhmm(st["arr"] + ap.off(st["leg"]["d"])),
                } for st in opt["steps"]],
            })
        route = route or None

    state = {"station": station, "avail": avail, "dlegs_today": legs_flown,
             "dblk_today": block_flown, "duty_report_utc": report_utc,
             "day_number": day_number, "hbt": endstate["hbt"],
             "last_origin": endstate.get("last_origin"),
             "last_equipment": endstate.get("last_equipment")}
    try:
        options = _recovery_flight_options(ap, legs_net, state, planned, exclude, body)
    except ValueError as error:
        return jsonify(error=str(error)), 400

    return jsonify({
        "seq": seq_number, "duty_day": duty_day, "leg_index": leg_index,
        "kind": kind, "at": at_hhmm, "domicile": dom,
        "station": station, "at_home": station == dom and bool(picks) and not missing_include,
        "include": required, "include_missing": missing_include,
        "avail_local": pairing_edit._dec_to_hhmm(avail + ap.off(station)),
        "day_number": _label.get(day_number, duty_day), "legs_today": legs_flown,
        "block_today": round(block_flown, 2),
        "trail": trail, "options": options, "cascade": cascade,
        "route_home": route, "rejoin": rejoin,
        "repair_window_end": _repair_window_end(
            at_hhmm, day.get("report") or "",
            leg_index > 0 or duty_day > (days[0].get("duty_day") if days else 1)),
    })


@app.route("/pbs/sequences/<seq_number>/recover-accept", methods=["POST"])
def recover_accept(seq_number):
    """Takes one option from /recover-options and makes it the trip.

    The client sends back the disruption it reported plus the candidate it
    picked. Which engine applies it depends on the tier: `day_intact` came
    from day_scoped_recovery, so it splices onto just the disrupted day and
    every later day reattaches unchanged; the other two came from
    recover_from_disruption, which rebuilds from the disruption point all
    the way to domicile and discards what the original trip had planned
    after it.

    Two messages get written, in the order they'd really arrive: what
    happened, then the reassignment itself.
    """
    pbs_row = _pbs_row()
    seq = next((s for s in (pbs_row.sequences if pbs_row else []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    body = request.get_json(silent=True) or {}
    cand = body.get("candidate") or {}
    tier = (body.get("tier") or "").strip()
    if tier not in ("manual", "day_intact", "same_length", "get_home"):
        return jsonify({"error": f"unknown tier {tier!r}"}), 400
    picks, chain = [], []
    day_number = dlegs_today = duty_report_utc = total_days = 0
    dblk_today = 0.0
    try:
        duty_day = int(body.get("duty_day"))
        leg_index = int(body.get("leg_index"))
        if tier == "manual":
            picks = [{"index": int(p["index"]), "after_rest": bool(p.get("after_rest")),
                      "cci_delay_minutes": int(p.get("cci_delay_minutes") or 0)}
                     for p in (body.get("picks") or [])]
            if not picks:
                return jsonify({"error": "nothing picked yet"}), 400
        else:
            chain = [int(i) for i in cand["chain"]]
            day_number = int(cand["day_number"])
            dlegs_today = int(cand["dlegs_today"])
            dblk_today = float(cand["dblk_today"])
            duty_report_utc = float(cand["duty_report_utc"])
            total_days = int(cand["total_days"])
    except (TypeError, ValueError, KeyError) as e:
        return jsonify({"error": f"incomplete candidate: {e}"}), 400
    kind = (body.get("kind") or "").strip() or "late_departure"
    if kind not in _DISRUPTION_LABELS:
        return jsonify({"error": f"unknown disruption type {kind!r}"}), 400
    at_hhmm = _recovery_clock(body.get("at"))
    if not at_hhmm:
        return jsonify({"error": "a time in HHMM is required"}), 400

    days = seq.get("duty_days") or []
    day = next((d for d in days if d.get("duty_day") == duty_day), None)
    if not day:
        return jsonify({"error": f"sequence has no duty day {duty_day}"}), 404
    day_legs = day.get("legs") or []
    if leg_index < 0 or leg_index >= len(day_legs):
        return jsonify({"error": "no such leg on that day"}), 404
    leg = day_legs[leg_index]

    first_day = days[0] if days else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day.get("legs") else ""
    if not dom:
        return jsonify({"error": "sequence has no origin to recover back to"}), 400

    # Same FFD read as /recover-options — the options were generated under
    # this constraint, so applying one has to honor the same reading of it.
    signed = False
    for row in Leg.query.filter_by(user_id=current_user.id).all():
        if not _sequence_keeps_row(seq, row):
            continue
        if (row.data.get("flight_number") or "").strip() == (leg.get("flight_number") or "").strip():
            signed = bool(row.data.get("fit_for_duty"))
            break
    # Same two-shape reading as /recover-options — the option was searched
    # under it, so applying it has to honor it.
    drop_disrupted = kind in ("late_departure", "cancelled", "reassigned")
    if drop_disrupted:
        at_station = leg.get("origin")
    elif kind == "late_arrival":
        at_station = leg.get("destination")
    else:
        at_station = (body.get("station") or "").strip().upper() or leg.get("destination")

    legs_net, ap = _recovery_route_data(seq)
    try:
        required = _recovery_include(body, ap)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    if required and tier != 'manual':
        return jsonify(error='Include airports requires a fresh or manually built reassignment'), 400
    if tier == "manual":
        startstate, prefix_steps, err = _disruption_start(
            ap, days, day, leg, leg_index, kind, at_hhmm,
            (body.get("station") or "").strip().upper())
        if err:
            return jsonify({"error": err}), 400
        steps, rests, _end, err = pairing_edit.replay_picks(
            ap, legs_net, startstate, picks,
            exclude=((str(leg.get("flight_number") or "").strip(), leg["origin"], leg["destination"]),) if kind == "cancelled" else (), manual=True)
        if err:
            return jsonify({"error": err}), 400
        if not steps or steps[-1]["leg"]["d"] != dom:
            return jsonify({"error": "recovery must finish at your base"}), 400
        visited = {startstate['station']} | {st['leg']['d'] for st in steps}
        missing_include = sorted(set(required) - visited)
        if missing_include:
            return jsonify(error='Reassignment must include: ' + ', '.join(missing_include)), 400
        new_seq, errs = pairing_edit.apply_steps(
            seq, dom, ap, duty_day, leg_index, prefix_steps, steps, rests)
    elif tier == "day_intact":
        new_seq, errs = pairing_edit.apply_day_patch(
            seq, dom, ap, legs_net, duty_day, leg_index,
            at_hhmm if signed else None,
            chain, day_number, dlegs_today, dblk_today, duty_report_utc, total_days,
            reattach=bool(body.get("reached_target", True)),
            report_local=None if signed else at_hhmm,
        )
    else:
        new_seq, errs = pairing_edit.apply_recovery(
            seq, dom, ap, legs_net, duty_day, leg_index,
            at_station, at_hhmm,
            chain, day_number, dlegs_today, dblk_today, duty_report_utc, total_days,
            drop_disrupted=drop_disrupted, availability_same_day=kind in ("cancelled", "reassigned"),
        )
    if new_seq is None:
        return jsonify({"error": "; ".join(errs) or "could not apply this option"}), 400

    problem = _protect_logged_pairing(seq, new_seq)
    if problem:
        return jsonify(error=problem), 409

    # The repaired trip is a NEW sequence, marked with a trailing asterisk,
    # and the pairing as published stays exactly as it was. Overwriting it
    # in place left no way back once accepted — and a trip that has been
    # rebuilt around a disruption is not the trip that was bid, so it
    # should not go on wearing its number unqualified. Recovering an
    # already-repaired trip replaces that repair rather than starring the
    # star.
    base_seq = seq_number[:-1] if seq_number.endswith("*") else seq_number
    starred = base_seq + "*"
    new_seq = dict(new_seq, seq=starred)
    source_groups = _mot_rows_for_sequence(seq)
    for rebuilt_day in new_seq.get("duty_days") or []:
        dn = rebuilt_day["duty_day"]
        old_day = next((d for d in seq.get("duty_days") or [] if d["duty_day"] == dn), None)
        if old_day and dn <= duty_day:
            started = _day_ffd_start(old_day, [r for (day_no, _), rows in source_groups.items()
                                             if day_no == dn for r in rows])
            if started:
                rebuilt_day["ffd_started_at"] = started.isoformat()
    pbs_row.sequences = ([x for x in pbs_row.sequences if x["seq"] != starred]
                         + [new_seq])
    if (current_user.active_seq or "") in (seq_number, base_seq):
        current_user.active_seq = starred
    db.session.commit()

    # Messages, in the order they would really land. The dedupe key carries
    # the disruption itself so reporting a *different* disruption on the
    # same leg still speaks up, while a double-tap on Accept does not.
    record = {"flight_number": leg.get("flight_number"), "dep_date": day.get("date") or ""}
    key = f"recover:{seq_number}:{duty_day}:{leg_index}:{kind}:{at_hhmm}:{at_station}"
    originated = leg_index > 0 or duty_day > (days[0].get("duty_day") if days else 1)
    position = (seq["positions"][0] if seq.get("positions") else "")
    _add_message(current_user.id, "disruption",
                 _disruption_message(record, seq_number, duty_day, leg, kind, at_hhmm,
                                     day.get("report") or "", originated,
                                     ap=ap, station=at_station, base=dom),
                 key + ":reported", record=record)
    _add_message(current_user.id, "reassignment",
                 _reassignment_message(record, starred, kind,
                                       new_seq.get("duty_days") or [], position,
                                       ap=ap, base=dom),
                 key + ":assigned", record=record)

    return jsonify({"sequence": new_seq, "seq": starred,
                    "unacknowledged": _unacked_message_count()})


@app.route("/pbs/sequences/restore", methods=["POST"])
def restore_sequences():
    """Add sequences from a PBS file WITHOUT replacing the ones already
    imported — the difference between this and /import-pbs, which swaps the
    whole bid pack. A trip that was dropped by accident is restored by
    feeding back just its own text, and anything else in the list is left
    alone. A sequence already present by number is replaced by the incoming
    one rather than duplicated."""
    text = request.get_data(as_text=True)
    if not text or not text.strip():
        return jsonify({"error": "empty body — POST the PBS text"}), 400
    try:
        incoming = pbs_parser.parse_pbs(text)
    except Exception as e:
        return jsonify({"error": f"could not parse that as PBS text: {e}"}), 400
    if not incoming:
        return jsonify({"error": "no sequences found in that text"}), 400

    row = _pbs_row()
    if not row:
        row = PbsImport(user_id=current_user.id, meta=pbs_parser.parse_pbs_meta(text))
        db.session.add(row)
    numbers = {x["seq"] for x in incoming}
    kept = [x for x in (row.sequences or []) if x["seq"] not in numbers]
    row.sequences = kept + incoming
    db.session.commit()
    return jsonify({
        "restored": sorted(numbers),
        "sequences": len(row.sequences),
        "legs": sum(len(d["legs"]) for s in incoming for d in s["duty_days"]),
    })


@app.route("/pbs/sequences/<seq_number>/revert", methods=["POST"])
def revert_sequence(seq_number):
    """Undo a recovery: drop the starred repair and leave the pairing as
    published.

    Also repairs the older damage. Before repairs were starred, accepting
    one overwrote the sequence in place, so the original is simply gone
    from the trip list — but a promoted sequence keeps a pristine copy in
    the pack library it came from, and that copy is what gets restored.
    """
    pbs_row = _pbs_row()
    if not pbs_row:
        return jsonify({"error": "no imported pairings"}), 404
    base_seq = seq_number[:-1] if seq_number.endswith("*") else seq_number
    starred = base_seq + "*"

    kept = [x for x in (pbs_row.sequences or []) if x["seq"] != starred]
    dropped = len(pbs_row.sequences or []) - len(kept)

    # A repair overwritten in place still carries the original's number, so
    # its presence in the list proves nothing about whether it is the
    # pairing as published. Reverting one therefore REPLACES it with the
    # library's copy rather than checking whether something by that name is
    # already there.
    original = None
    for pack in PairingPack.query.filter_by(user_id=current_user.id).all():
        for cand in (pack.sequences or []):
            if cand.get("seq") == base_seq:
                original = cand
                break
        if original:
            break

    restored = False
    have_base = any(x["seq"] == base_seq for x in kept)
    if original is not None and (not dropped or not have_base):
        kept = [x for x in kept if x["seq"] != base_seq]
        kept.append(copy.deepcopy(original))
        restored = True
    elif not have_base and not dropped:
        return jsonify({"error": f"nothing to restore SEQ {base_seq} from — "
                                 "it is not in any imported pack"}), 404

    if not dropped and not restored:
        return jsonify({"error": f"SEQ {base_seq} has no recovery to revert, and no "
                                 "library copy to restore it from"}), 400

    pbs_row.sequences = kept
    if (current_user.active_seq or "") in (starred, base_seq):
        current_user.active_seq = base_seq
    db.session.commit()
    return jsonify({"seq": base_seq, "dropped_repair": bool(dropped),
                    "restored_from_pack": restored})


@app.route("/fos/<int:leg_id>/shift-day", methods=["POST"])
def shift_day(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    seq_number = row.data.get("seq")
    if not seq_number:
        return jsonify({"error": "this leg has no SEQ — nothing to shift"}), 400
    seq = next((s for s in _pbs_sequences() if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found — it may have been deleted"}), 404

    body = request.get_json(silent=True) or {}
    rest_start_local = body.get("rest_start_local")
    if not rest_start_local:
        return jsonify({"error": "rest_start_local is required"}), 400

    duty_day, leg_index = _duty_day_for_leg(seq, row)
    if duty_day is None:
        return jsonify({"error": "couldn't match this flight to a leg in its own sequence"}), 400

    first_day = seq["duty_days"][0] if seq["duty_days"] else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day["legs"] else ""
    if not dom:
        return jsonify({"error": "sequence has no origin to recover back to"}), 400

    legs, ap = pairing_engine.get_route_data()
    new_seq, failure = pairing_edit.retry_shifted_plan(seq, dom, ap, legs, duty_day, leg_index, rest_start_local)
    if new_seq is not None:
        return jsonify({"mode": "shifted", "seq": seq_number, "duty_day": duty_day,
                        "leg_index": leg_index, "rest_start_local": rest_start_local, "preview": new_seq})

    try:
        budget = min(float(body.get("budget", 8)), 10.0)
    except (TypeError, ValueError):
        budget = 8.0
    candidates, target_station, reached_target = pairing_edit.day_scoped_recovery(
        seq, dom, ap, legs, duty_day, leg_index, rest_start_local, budget=budget,
    )
    if not candidates:
        return jsonify({"error": "no legal way to continue from there, even settling for base"}), 400
    return jsonify({
        "mode": "day_patch", "seq": seq_number, "duty_day": duty_day, "leg_index": leg_index,
        "rest_start_local": rest_start_local, "target_station": target_station,
        "reached_target": reached_target, "candidates": candidates,
    })


@app.route("/fos/<int:leg_id>/shift-day/accept-shift", methods=["POST"])
def shift_day_accept_shift(leg_id):
    """Commits retry_shifted_plan's own (single, deterministic) result —
    re-run rather than trusting a client-cached copy, since it's cheap and
    the sequence may have changed since /shift-day was called."""
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    seq_number = row.data.get("seq")
    pbs_row = _pbs_row()
    seq = next((s for s in (pbs_row.sequences if pbs_row else []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    body = request.get_json(silent=True) or {}
    rest_start_local = body.get("rest_start_local")
    if not rest_start_local:
        return jsonify({"error": "rest_start_local is required"}), 400

    duty_day, leg_index = _duty_day_for_leg(seq, row)
    if duty_day is None:
        return jsonify({"error": "couldn't match this flight to a leg in its own sequence"}), 400
    first_day = seq["duty_days"][0] if seq["duty_days"] else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day["legs"] else ""

    legs, ap = pairing_engine.get_route_data()
    new_seq, failure = pairing_edit.retry_shifted_plan(seq, dom, ap, legs, duty_day, leg_index, rest_start_local)
    if new_seq is None:
        return jsonify({"error": "the shifted plan is no longer valid — search again"}), 400

    pbs_row.sequences = [new_seq if s["seq"] == seq_number else s for s in pbs_row.sequences]
    db.session.commit()
    return jsonify(new_seq)


@app.route("/fos/<int:leg_id>/shift-day/accept-patch", methods=["POST"])
def shift_day_accept_patch(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    seq_number = row.data.get("seq")
    pbs_row = _pbs_row()
    seq = next((s for s in (pbs_row.sequences if pbs_row else []) if s["seq"] == seq_number), None)
    if not seq:
        return jsonify({"error": "sequence not found"}), 404

    body = request.get_json(silent=True) or {}
    required = ("rest_start_local", "chain", "day_number", "dlegs_today",
                "dblk_today", "duty_report_utc", "total_days", "target_station")
    if any(body.get(k) is None for k in required):
        return jsonify({"error": f"missing one of: {', '.join(required)}"}), 400
    reached_target = bool(body.get("reached_target"))

    duty_day, leg_index = _duty_day_for_leg(seq, row)
    if duty_day is None:
        return jsonify({"error": "couldn't match this flight to a leg in its own sequence"}), 400
    first_day = seq["duty_days"][0] if seq["duty_days"] else None
    dom = first_day["legs"][0]["origin"] if first_day and first_day["legs"] else ""

    legs, ap = pairing_engine.get_route_data()
    chain = [int(i) for i in body["chain"]]

    # Defense in depth, same reasoning as /recover/accept — the client only
    # sent back seed data from a prior stateless /shift-day response, don't
    # trust it blindly. Re-derive the resume point the same way
    # day_scoped_recovery itself did and re-verify against it.
    try:
        day_idx = next(i for i, d in enumerate(seq["duty_days"]) if d["duty_day"] == duty_day)
        _kept, resume_station, earliest_report_utc = pairing_edit._prefix_rest_state(
            seq["duty_days"], day_idx, duty_day, leg_index, ap, body["rest_start_local"],
        )
    except (ValueError, KeyError, StopIteration) as e:
        return jsonify({"error": f"invalid disruption data: {e}"}), 400
    resume_utc = earliest_report_utc + pairing_engine.Rules.BRIEF
    problems = pairing_engine.verify_from(
        legs, ap, chain, body["target_station"], resume_station, resume_utc,
        int(body["day_number"]), int(body["dlegs_today"]), float(body["dblk_today"]),
        float(body["duty_report_utc"]), int(body["total_days"]),
    )
    if problems:
        return jsonify({"error": "candidate failed re-verification: " + "; ".join(problems)}), 400

    new_seq, errs = pairing_edit.apply_day_patch(
        seq, dom, ap, legs, duty_day, leg_index, body["rest_start_local"],
        chain, int(body["day_number"]), int(body["dlegs_today"]),
        float(body["dblk_today"]), float(body["duty_report_utc"]), int(body["total_days"]),
        reattach=reached_target,
    )
    if new_seq is None:
        return jsonify({"error": "; ".join(errs) or "could not apply patch"}), 400

    pbs_row.sequences = [new_seq if s["seq"] == seq_number else s for s in pbs_row.sequences]
    db.session.commit()
    return jsonify(new_seq)


@app.route("/fos/<int:leg_id>/prefile")
def get_prefile_links(leg_id):
    """VATSIM/IVAO prefile forms straight from the pilot's current SimBrief
    OFP (see simbrief_ofp.fetch_prefile_links) — fetched fresh on demand
    rather than cached on the leg, since a prefile is tied to whatever OFP
    is live on the account right now, not to whenever this leg was last
    dispatched."""
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    simbrief_user = current_user.default_simbrief_user
    if not simbrief_user:
        return jsonify({"error": "Set your SimBrief username in Settings first"}), 400
    try:
        links = simbrief_ofp.fetch_prefile_links(simbrief_user)
    except (requests.RequestException, ET.ParseError) as e:
        return jsonify({"error": f"Could not fetch SimBrief OFP: {e}"}), 502
    return jsonify(links)


@app.route("/aeroapi/suggest", methods=["POST"])
def aeroapi_suggest():
    """Gate/route suggestion for an origin/destination city pair, using the
    caller's own AeroAPI key — we never store it, just relay it to
    FlightAware for this one request (see aeroapi.py for the per-city-pair
    response cache)."""
    body = request.get_json(silent=True) or {}
    api_key = (body.get("api_key") or "").strip()
    orig = (body.get("orig") or "").strip().upper()
    dest = (body.get("dest") or "").strip().upper()
    if not api_key:
        return jsonify({"error": "FlightAware AeroAPI key required"}), 400
    if not orig or not dest:
        return jsonify({"error": "origin and destination (ICAO) required"}), 400
    try:
        aircraft_type = body.get("aircraft_type")
        airline = body.get("airline")
        result = aeroapi.get_suggestions(
            api_key, orig, dest, aircraft_type if isinstance(aircraft_type, str) else "",
            airline if isinstance(airline, str) else "",
        )
    except aeroapi.AeroApiError as e:
        return jsonify({"error": str(e)}), 502
    return jsonify(result)


@app.route("/fos/<int:leg_id>/sign", methods=["POST"])
def sign_leg(leg_id):
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404

    body = request.get_json(silent=True) or {}
    signature = body.get("signature")
    if not signature or not signature.startswith("data:image/"):
        return jsonify({"error": "no signature image given"}), 400

    # FFD and eFlight Plan each get their own signature/signed_at/signed_by
    # trio — they used to share one signature/signed_at pair, so signing
    # either one silently marked BOTH "signed" and clobbered whichever had
    # signed first with the other's time.
    kind = "ffd" if body.get("kind") == "ffd" else "eflightplan"
    signed_at = datetime.now(timezone.utc).isoformat()
    signed_by = current_user.username
    new_data = {
        **row.data,
        f"{kind}_signature": signature,
        f"{kind}_signed_at": signed_at,
        f"{kind}_signed_by": signed_by,
    }
    if kind in ('eflightplan','ffd'):
        _cache=ReleaseCache.query.filter_by(leg_id=leg_id).first()
        _release=(_cache.payload or {}).get('aircraft_release') if _cache else None
        if _release and (new_data.get('fit_for_duty') or kind=='ffd') and new_data.get('eflightplan_signature'):
            from aircraft_exchange import apply_update
            new_data['aircraft_state']=apply_update(row.data.get('aircraft_state') or {},
                {'kind':'acceptance','empId':_release['empId'],'revision':_release['revision'],
                 'releaseToken':_release['token'],'fit':True},_release,now=signed_at)
    # Fit for Duty is a real attestation, not a bare checkbox — signing it
    # here sets the flag directly (not toggle_ffd's flip) so re-signing
    # can never accidentally turn an already-true declaration back off.
    if kind == "ffd":
        new_data["fit_for_duty"] = True
        new_data["ffd_first_signed_at"] = (row.data.get("ffd_first_signed_at")
                                           or row.data.get("ffd_signed_at") or signed_at)
        # Serialize updates to the user's sequence JSON on PostgreSQL.
        # A new dict is assigned so SQLAlchemy persists nested changes.
        pbs = PbsImport.query.filter_by(user_id=current_user.id).with_for_update().first()
        sequences = copy.deepcopy(pbs.sequences or []) if pbs else []
        seq = next((s for s in sequences if s["seq"] == row.data.get("seq")), None)
        if seq:
            dn, _ = _duty_day_for_leg(seq, row)
            day = next((d for d in seq.get("duty_days", []) if d["duty_day"] == dn), None)
            if day is not None:
                all_rows = _mot_rows_for_sequence(seq)
                day_rows = [r for (n, _), group in all_rows.items() if n == dn for r in group]
                first = _day_ffd_start(day, day_rows) or _ffd_instant(signed_at)
                day["ffd_started_at"] = first.isoformat()
                pbs.sequences = sequences
    data = _save_leg(row, new_data)

    db.session.add(SignatureLog(
        user_id=current_user.id, leg_id=leg_id,
        flight_number=data.get("flight_number"), dep_date=data.get("dep_date"),
        signed_at=signed_at,
    ))
    db.session.commit()
    LOG.info(f"SIGNATURE leg={leg_id} kind={kind} by={signed_by} at={signed_at}")

    response = {"signed_at": signed_at, "signed_by": signed_by, "kind": kind}
    if kind == "ffd" and seq and day is not None:
        _, index = _duty_day_for_leg(seq, row)
        report = _day_report_override(day, lambda leg: None)
        mot = pbs_parser.mot_for_leg(day, index, report_override=report)
        response["mot_display"] = _mot_display(mot or "", row.data.get("origin", ""), current_user.timezone)
        details = _signed_mot_details(seq, day, index, _mot_rows_for_sequence(seq))
        if details:
            response["mot_display"] = details["mot_display"]
            response["mot_overview_display"] = details["mot_overview_display"]
    return jsonify(response)


@app.route("/signatures")
def list_signatures():
    """Audit log of every signing event this pilot has seen — separate
    from the leg records themselves, so it survives a leg being regenerated
    (re-signing overwrites the leg's own signature field but not this
    history)."""
    rows = SignatureLog.query.filter_by(user_id=current_user.id).order_by(SignatureLog.id.desc()).all()
    return jsonify([
        {"leg_id": r.leg_id, "flight_number": r.flight_number, "dep_date": r.dep_date, "signed_at": r.signed_at}
        for r in rows
    ])


@app.route("/fos/<int:leg_id>/weather", methods=["POST"])
def leg_weather(leg_id):
    record = _get_leg(leg_id)
    if not record:
        return jsonify({"error": "not found"}), 404

    body = request.get_json(silent=True) or {}
    user_id = body.get("user_id") or os.environ.get("SIMBRIEF_USER")
    if not user_id:
        return jsonify({"error": "no SimBrief user id — pass \"user_id\" or set SIMBRIEF_USER"}), 400

    try:
        briefing = simbrief_ofp.fetch_weather_briefing(user_id)
    except Exception as e:
        return jsonify({"error": f"couldn't load weather: {e}"}), 502

    return jsonify(briefing)


@app.route("/simbrief-api/generated-at")
def simbrief_api_generated_at():
    """Freshness probe for the pilot's current OFP — see
    simbrief_ofp.fetch_ofp_generated_at for why this replaces the old
    signed-request/deterministic-ofp_id check."""
    user_id = request.args.get("user", "")
    if not user_id:
        return jsonify({"error": "user required"}), 400
    # The identity rides along because a timestamp alone cannot say WHICH
    # flight it belongs to. An account holds one OFP — whichever flight was
    # dispatched last — so a caller comparing only timestamps would read the
    # next flight's plan as a replan of the one it is looking at. Same leak
    # _ofp_is_this_leg() closes on the generation path.
    fields = {}
    try:
        fields = _cached_ofp_fields(user_id) or {}
    except Exception as exc:
        LOG.warning(f"OFP identity unavailable for freshness probe: {type(exc).__name__}")
    return jsonify({"time_generated": simbrief_ofp.fetch_ofp_generated_at(user_id),
                    "flight_number": fields.get("flight_number", ""),
                    "origin": _airport_icao(fields.get("origin", "")),
                    "destination": _airport_icao(fields.get("destination", ""))})


@app.route("/release/status")
def release_status():
    return jsonify({
        "available": release_engine.is_available(),
        "error": release_engine.import_error(),
    })


def _gate_release_payload(payload, record):
    """A soft gate, not a hard block — the PDF still generates, caches,
    and can be VIEWED in-app either way (per the original "banner, not a
    block on generation" design). Only the fit_for_duty flag rides along;
    the frontend uses it to lock the actual Export/Download actions and
    show the floating warning banner, while the PDF bytes themselves stay
    in the payload so viewDoc() can still render the document."""
    result = {**payload, "fit_for_duty": bool(record.get("fit_for_duty"))}
    if not _cabin_zone_allowed(record, payload):
        result.pop("cabin_zone_pdf_b64", None)
    return result


def _ofp_is_this_leg(simbrief_user, record):
    """Is the OFP sitting on this pilot's SimBrief account right now
    genuinely THIS leg? Same flight number + city pair check
    generate_from_pbs already uses — an account only ever holds one OFP,
    and it belongs to whichever flight was dispatched last, not to
    whichever leg the app happens to be showing.

    Returns (True, "") when it matches, (False, <reason>) otherwise.
    A fetch that fails is a "no", not a "yes": generate_release_pdfs()
    pulls the same OFP from the same API a moment later, so waving it
    through on a network hiccup wouldn't rescue the generation anyway —
    it would only reopen the leak this check exists to close."""
    try:
        ofp_fields = _cached_ofp_fields(simbrief_user)
    except Exception as e:
        LOG.warning(f"SimBrief OFP identity check failed for {simbrief_user}: {e}")
        return False, f"couldn't reach SimBrief to confirm which flight is on the account: {e}"
    if not ofp_fields:
        return False, "no OFP on that SimBrief account yet"
    if (
        ofp_fields.get("flight_number") == record.get("flight_number")
        and _airport_icao(ofp_fields.get("origin", "")) == _airport_icao(record.get("origin", ""))
        and _airport_icao(ofp_fields.get("destination", "")) == _airport_icao(record.get("destination", ""))
    ):
        return True, ""
    on_account = "{} {}-{}".format(
        ofp_fields.get("flight_number") or "?",
        ofp_fields.get("origin") or "?", ofp_fields.get("destination") or "?",
    )
    return False, (
        f"SimBrief currently holds {on_account}, not this flight — send this leg "
        "to SimBrief first, then generate its release"
    )


# ---------------------------------------------------------------------------
# Flight-deck messages
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Rescheduling messages
#
# Modelled on how a real ECS reschedule notification is structured (APFA
# Contract Implementation Update #58, 25 APR 2026): a disruption produces
# TWO messages, not one. The first acknowledges the disruption and states
# how long the crew must stay contactable; the second carries the repaired
# sequence once it exists.
#
# Times are Sequence Base Time — the timezone of the base the sequence
# originated from — which is what the real notification uses and what a
# crew member reads their own bid pack in.
# ---------------------------------------------------------------------------

# CBA 10.J.3.d — disrupted after report, before the sequence originates.
# Dropping a cancelled or delayed leg frees the duty day enough that the
# search can return dozens of legal paths — more than anyone scrolls, and
# each one costs a trial apply to price. Both tiers are already sorted
# best-first, so the tail is what gets cut.
_REC_SHOW_MAX = 8
_REC_TRY_MAX = 24

_REPAIR_AFTER_REPORT_H = 4.0
_REPAIR_AFTER_DISRUPTION_H = 3.0


def _hhmm_add(hhmm, hours):
    """"1445" + 4.0 -> "1845", wrapping past midnight. Returns "" on junk
    rather than raising: a message is worth sending even if one of its
    times cannot be computed."""
    try:
        raw = str(hhmm).strip()
        total = (int(raw[:2]) * 60 + int(raw[2:4])) + int(round(hours * 60))
    except (ValueError, IndexError, TypeError):
        return ""
    total %= 24 * 60
    return f"{total // 60:02d}{total % 60:02d}"


def _hhmm_to_min(hhmm):
    try:
        raw = str(hhmm).strip()
        return int(raw[:2]) * 60 + int(raw[2:4])
    except (ValueError, IndexError, TypeError):
        return None


def _repair_window_end(disruption_hhmm, report_hhmm, originated):
    """When Crew Scheduling's window to repair the sequence closes.

    Before origination it is the LATER of report+4h and disruption+3h —
    "whichever is later" in the CBA, so a disruption early in a duty day
    does not shorten the window. After origination it is disruption+3h.

    Both candidates are measured as minutes AFTER REPORT, not as clock
    faces and not relative to the disruption. Report is the one fixed point
    the duty day hangs off, and everything after it runs forward from
    there. Comparing any other way mis-ranks the pair as soon as one of
    them crosses midnight, or whenever report+4h lands before the
    disruption itself — a 0500 report disrupted at 1445 has a window to
    1745, not to 0900.
    """
    d = _hhmm_to_min(disruption_hhmm)
    if d is None:
        return ""
    if originated or not report_hhmm:
        return f"{((d + 180) % 1440) // 60:02d}{((d + 180) % 1440) % 60:02d}"
    r = _hhmm_to_min(report_hhmm)
    if r is None:
        return f"{((d + 180) % 1440) // 60:02d}{((d + 180) % 1440) % 60:02d}"
    # Minutes from report to the disruption, wrapped forward: a duty day
    # can start before midnight and be disrupted after it.
    d_off = (d - r) % 1440
    end_off = max(int(_REPAIR_AFTER_REPORT_H * 60), d_off + int(_REPAIR_AFTER_DISRUPTION_H * 60))
    end = (r + end_off) % 1440
    return f"{end // 60:02d}{end % 60:02d}"


_DISRUPTION_LABELS = {
    "late_departure": "LATE DEPARTURE",
    "late_arrival": "LATE ARRIVAL",
    "diverted": "DIVERTED",
    "cancelled": "CANCELLED",
    "reassigned": "REASSIGNED",
}


def _candidate_days(new_seq, from_day):
    """The legs an accepted option would actually give you, from the
    disrupted day onward — days before it are untouched, so listing them
    back would only bury the part that changed."""
    out = []
    for day in (new_seq.get("duty_days") or []):
        if day.get("duty_day", 0) < from_day:
            continue
        out.append({
            "duty_day": day.get("duty_day"),
            "report": day.get("report") or "",
            "release": day.get("release") or "",
            "legs": [{
                "flight_number": l.get("flight_number") or "",
                "origin": l.get("origin") or "",
                "destination": l.get("destination") or "",
                "dep_local": l.get("dep_local") or "",
                "arr_local": l.get("arr_local") or "",
                "equipment": l.get("equipment") or "",
                "deadhead": bool(l.get("deadhead")),
            } for l in (day.get("legs") or [])],
        })
    return out


def _lcl_hbt(ap, hhmm, station, base):
    """"1445/1745" — the station's own clock and the pilot's base clock, the
    LCL/HBT pair every PBS line is already written in. A bare time is
    ambiguous the moment the trip leaves the domicile, and stamping it SBT
    (Scheduled Base Time) when it was typed in station-local — which is
    what the field asks for — was worse than ambiguous."""
    if not hhmm or len(hhmm) != 4:
        return hhmm or ""
    try:
        utc = pairing_edit._hhmm_to_dec(hhmm) - ap.off(station)
        return f"{hhmm}/{pairing_edit._dec_to_hhmm(utc + ap.off(base))}"
    except (ValueError, KeyError, TypeError):
        return hhmm


def _disruption_message(record, seq_number, duty_day, leg, kind, at_hhmm,
                        report_hhmm, originated, ap=None, station=None, base=None):
    """The first message: what happened, and how long to stay contactable."""
    window = _repair_window_end(at_hhmm, report_hhmm, originated)
    if ap is not None and station and base:
        at_hhmm = _lcl_hbt(ap, at_hhmm, station, base)
        window = _lcl_hbt(ap, window, station, base)
    leg_txt = f"{(leg or {}).get('origin','?')}-{(leg or {}).get('destination','?')}"
    lines = [
        f"{_msg_prefix(record)} [DISRUPTION] SEQ {seq_number}",
        f"TYPE   {_DISRUPTION_LABELS.get(kind, str(kind).upper())}",
        f"LEG    {leg_txt}  DAY {duty_day}",
        f"START  {at_hhmm}  LCL/HBT",
    ]
    if window:
        lines.append(f"REMAIN CONTACTABLE UNTIL {window} LCL/HBT")
    lines.append("STATUS RELEASED PENDING REPAIR")
    return "\n".join(lines)


def _reassignment_message(record, seq_number, kind, days, position, ap=None, base=None):
    """The second message: the repaired sequence itself.

    Field order follows the real notification — flight number, date,
    departure, city pair, position, and 'dhd' on a deadhead — with duty
    days separated by a blank line, which is how a crew member scans it.
    """
    # No name. The real notification does not carry one -- it is delivered
    # to one crew member's own device, so addressing them by name says
    # nothing the header does not, and it would need a crew-name field the
    # account does not have.
    #
    # Position IS in the spec. Our packs carry one position for the whole
    # sequence rather than per leg, so it is stated once here instead of
    # repeated on every line.
    lines = [
        f"{_msg_prefix(record)} [REASSIGNED] SEQ {seq_number}",
        "YOU HAVE BEEN REASSIGNED",
        f"TYPE   {_DISRUPTION_LABELS.get(kind, str(kind).upper())}",
    ]
    pos = (position or "").strip().upper()
    if pos:
        lines.append(f"POS    {pos}")
    lines.append("NEW PAIRING IS AS FOLLOWS:   (DEP LCL/HBT)")
    for day in days or []:
        lines.append("")
        lines.append(f"DAY {day.get('duty_day', '?')}")
        for leg in day.get("legs") or []:
            dhd = "  dhd" if leg.get("deadhead") else ""
            dep = leg.get("dep_local") or "----"
            if ap is not None and base and leg.get("origin"):
                dep = _lcl_hbt(ap, dep, leg["origin"], base)
            lines.append(
                "  {:<6} {:<11} {}-{}{}".format(
                    leg.get("flight_number") or "----",
                    dep,
                    leg.get("origin") or "???",
                    leg.get("destination") or "???",
                    dhd,
                )
            )
    lines.append("")
    lines.append("STATUS REPAIRED")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Which release an operator gets
#
# The generator and the performance sheet are chosen per operator, because
# that is how the airlines themselves differ — not a preference. A pilot can
# still override either in Settings; these are only what happens when they
# have not.
#
# FOS is deliberately absent: no operator uses it by default any more. It
# stays selectable in Settings so an old-format release can still be
# produced on request.
# ---------------------------------------------------------------------------
OPERATOR_RELEASE_DEFAULTS = {
    "NAC": ("masterlog", "TPS"),
    "EMY": ("masterlog", "TLR"),
    "SSX": ("jetplan", "TLR"),
    "RBD": ("jetplan", "TLR"),
    "CRD": ("delta", "TLR"),
    "PFT": ("jetplan", "TLR"),
}
_RELEASE_FALLBACK = ("masterlog", "TPS")
# The sheet a format is built around, used when the pilot picks a format but
# leaves the sheet on "follow the operator". MASTERLOG renders either, so it
# keeps whatever the operator asked for.
FORMAT_REPORT_TYPES = {"jetplan": "TLR", "fos": "TPS", "hawaiian": "TPS", "northjet": "TLR", "midwestern": "TPS", "delta": "TLR"}


def _fil_schedule(record):
    """Resolve crew and aircraft separately, scoped to the signed-in pilot."""
    from fil_apax import details

    others = [data for (data,) in db.session.query(Leg.data).filter(
        Leg.user_id == current_user.id, Leg.id != record["id"]) if data]

    def timezone_name(code):
        return (_AIRPORT_TZ.get(_airport_icao(code)) or {}).get("tz")

    info = details(record, [record, *others], _pbs_sequences(), _airport_iata, timezone_name)
    return {**record, "fil_apax": info}


def _release_choice(record):
    """(ofp_format, report_type) for this leg — the pilot's Settings when
    they have set one, otherwise the operator's own default.

    Pairing legs normally carry their operator code in `airline_iata`.
    Imported OFPs also retain the flight's explicit ICAO airline code.

    A front end that produces one fixed layout (Aviobook) sets
    g.release_choice, which wins over both.
    """
    forced = g.get("release_choice") if has_app_context() else None
    if forced:
        return forced
    # airline_iata carries whichever code its source used: a PBS-sourced leg
    # has the pack's operator ("RBD"), a SimBrief-sourced one has the airline
    # IATA ("YC"). Keyed on the operator code alone, every SimBrief leg fell
    # through to the fallback. The Cardinal release is specific to CRD,
    # which can be stored as the explicit ICAO code on imported OFPs.
    code = (record.get("airline_iata") or "").strip().upper()
    icao = (record.get("airline_icao") or "").strip().upper()
    if icao == "CRD":
        code = icao
    opr = code if code in OPERATOR_RELEASE_DEFAULTS else _IATA_TO_ICAO.get(code, code)
    fmt, rpt = OPERATOR_RELEASE_DEFAULTS.get(opr, _RELEASE_FALLBACK)
    chosen_fmt = (getattr(current_user, "ofp_format", "") or "").strip().lower()
    if chosen_fmt and chosen_fmt != "auto":
        fmt = chosen_fmt
        # A format carries its own sheet: JetPlan is a TLR layout, FOS a TPS
        # one. Choosing JetPlan while the report type stayed on "follow the
        # operator" left a NAC leg on TPS, so JetPlan rendered the WBD-headed
        # weight-and-balance standalone — FOS pages, from the format picked
        # to get away from them. Overriding the report type explicitly still
        # wins, below.
        rpt = FORMAT_REPORT_TYPES.get(fmt, rpt)
    chosen_rpt = (getattr(current_user, "report_type", "") or "").strip().upper()
    if chosen_rpt and chosen_rpt != "AUTO":
        rpt = chosen_rpt
    return fmt, rpt


def _ofp_time_generated(user_id):
    """SimBrief's own timestamp for the OFP currently on an account, or "".
    Never raises: this is recorded alongside a release that has already been
    built, and failing to label it must not throw that work away."""
    try:
        return str(simbrief_ofp.fetch_ofp_generated_at(user_id) or "")
    except Exception as e:
        LOG.warning(f"Could not read SimBrief generation time for {user_id}: {e}")
        return ""


def _msg_prefix(record):
    """"FLT 1234 31AUG" — the flight this message is about, in the form a
    crew reads it off a release."""
    flt = (record.get("flight_number") or "").strip() or "----"
    raw = (record.get("dep_date") or record.get("date") or "").strip()
    day = ""
    for fmt in ("%Y-%m-%d", "%m/%d/%y", "%m/%d/%Y", "%d%b%y", "%d%b"):
        try:
            day = datetime.strptime(raw, fmt).strftime("%d%b").upper()
            break
        except (ValueError, TypeError):
            continue
    if not day:
        day = raw.upper()
    return f"FLT {flt} {day}".strip()


def _add_message(user_id, kind, body, dedupe, record=None, leg_id=None):
    """Writes one message unless one already carries the same dedupe key.

    This is what makes it safe to call from the 3-minute sync tick. The
    check deliberately counts ACKNOWLEDGED messages too: an earlier version
    ignored them, which meant acknowledging a drift got it re-posted on the
    very next tick and every three minutes after that. A condition the
    pilot has already seen and dealt with must stay quiet.

    Saying something new therefore requires a new key, which is why the
    drift key includes the flight SimBrief actually holds — drifting to a
    *different* flight is a different key and does speak up."""
    existing = Message.query.filter_by(user_id=user_id, dedupe=dedupe).first()
    if existing:
        return None
    record = record or {}
    msg = Message(
        user_id=user_id, leg_id=leg_id, kind=kind,
        flight_number=(record.get("flight_number") or "")[:16],
        dep_date=(record.get("dep_date") or "")[:16],
        body=body, dedupe=dedupe[:200],
    )
    db.session.add(msg)
    db.session.commit()
    return msg


def _unacked_message_count():
    try:
        return Message.query.filter_by(user_id=current_user.id, acknowledged_at=None).count()
    except Exception:
        return 0


@app.route("/messages")
def list_messages():
    rows = (Message.query.filter_by(user_id=current_user.id)
            .order_by(Message.created_at.desc(), Message.id.desc()).limit(100).all())
    return jsonify({
        "unacknowledged": _unacked_message_count(),
        "messages": [{
            "id": m.id, "kind": m.kind, "body": m.body,
            "leg_id": m.leg_id, "flight_number": m.flight_number,
            "created_at": _iso(m.created_at), "acknowledged_at": m.acknowledged_at,
        } for m in rows],
    })


@app.route("/messages/<int:msg_id>/ack", methods=["POST"])
def ack_message(msg_id):
    m = Message.query.filter_by(id=msg_id, user_id=current_user.id).first()
    if not m:
        return jsonify({"error": "not found"}), 404
    if not m.acknowledged_at:
        m.acknowledged_at = datetime.now(timezone.utc).isoformat()
        db.session.commit()
    return jsonify({"ok": True, "unacknowledged": _unacked_message_count()})


@app.route("/messages/check", methods=["POST"])
def check_messages():
    """Called from the auto-sync tick. Asks one question: does the release
    we hold for this leg still describe what SimBrief has on the account?

    The FIRST message for a leg is posted when its release is generated
    ("[NEW] RLS AVAILABLE" — see generate_release). Everything after that
    is drift: the pilot re-dispatched on SimBrief and what is in the app is
    now stale. Nothing is posted for a leg with no release, because there
    is nothing yet to be out of date.
    """
    body = request.get_json(silent=True) or {}
    try:
        leg_id = int(body.get("leg_id") or 0)
    except (TypeError, ValueError):
        leg_id = 0
    if not leg_id:
        return jsonify({"unacknowledged": _unacked_message_count()})
    record = _get_leg(leg_id)
    if not record:
        return jsonify({"unacknowledged": _unacked_message_count()})
    if not ReleaseCache.query.filter_by(leg_id=leg_id).first():
        return jsonify({"unacknowledged": _unacked_message_count()})

    simbrief_user = (body.get("simbrief_user") or "").strip() or current_user.default_simbrief_user
    if not simbrief_user:
        return jsonify({"unacknowledged": _unacked_message_count()})

    matches, _why = _ofp_is_this_leg(simbrief_user, record)
    if not matches:
        fields = {}
        try:
            fields = _cached_ofp_fields(simbrief_user) or {}
        except Exception:
            fields = {}
        on_account = "{} {}-{}".format(
            (fields.get("flight_number") or "?"),
            (fields.get("origin") or "?"), (fields.get("destination") or "?"))
        _add_message(
            current_user.id, "rls_drift",
            f"{_msg_prefix(record)} [UPD] RLS DIFFERS FROM SIMBRIEF - NOW {on_account}",
            # Keyed on what SimBrief holds, so drifting to a different
            # flight later is a NEW message rather than a silenced repeat.
            f"rls-drift:{leg_id}:{on_account}", record=record, leg_id=leg_id)
    return jsonify({"unacknowledged": _unacked_message_count()})


def _cg_target_packet(record, payload=None):
    """The one CCI aim-CG / load packet for a leg (cg_fleets registry)."""
    return _cci_load_packet(dict(record, origin=_airport_icao(record.get('origin')),
        destination=_airport_icao(record.get('destination'))), payload)


@app.route('/fos/<int:leg_id>/load-target', methods=['GET'])
def load_target(leg_id):
    record = _get_leg(leg_id)
    if not record:
        return jsonify(error='not found'), 404
    cache = ReleaseCache.query.filter_by(leg_id=leg_id).first()
    try:
        packet = _cg_target_packet(dict(record, id=leg_id), cache.payload if cache else None)
    except ValueError as exc:
        return jsonify(error=str(exc)), 422
    response = jsonify(packet=packet)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


@app.route('/api/plugin/aim-cg', methods=['GET'])
def plugin_load_target():
    # This test service computes a target only from supplied flight identity.
    # It never reads a user's flight records or exposes private account data.
    try:
        aircraft = request.args.get('aircraft', '').upper()
        number = request.args.get('flight_number', '').upper()
        origin = request.args.get('origin', '').upper()
        destination = request.args.get('destination', '').upper()
        departure = request.args.get('departure_date', '')
        if not re.fullmatch(r'[A-Z]{0,3}[0-9]{1,6}', number):
            raise ValueError('valid flight number required')
        if not all(re.fullmatch(r'[A-Z]{4}', code) for code in (origin,destination)):
            raise ValueError('ICAO origin and destination required')
        departure = datetime.strptime(departure, '%Y-%m-%d').date().isoformat()
        # No release here: MD80 (master TPS) and MD-11 (loadplan) come back
        # as "no target"; their packets come from the leg's release.
        packet = _cci_load_packet(dict(id=None, icaocode=aircraft, flight_number=number, origin=origin,
            destination=destination, dep_date=departure,
            **({key:request.args.get(key) for key in ('planned_cargo_lbs','planned_pax',
                'pax_weight_lbs','planned_zfw_lbs')} if 'planned_cargo_lbs' in request.args else {})))
    except ValueError as exc:
        return jsonify(error=str(exc)), 422
    response = jsonify(packet)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['Referrer-Policy'] = 'no-referrer'
    return response


# Flight pairing is session-authenticated; exchange validates its own flight capability.
from aircraft_exchange import register as register_aircraft_exchange
register_aircraft_exchange(app, db, Leg, ReleaseCache, _get_leg_row, _airport_icao, _cg_target_packet)

# Aviobook's own front end at /avio, on this app's accounts, database and legs.
from aviobook import register as register_aviobook
register_aviobook(app, db, User, Leg, AvioFlight, _airport_icao, lambda: _archive_rows(),
                  lambda leg_id: generate_release(leg_id),
                  sequences=lambda: _pbs_sequences(), summarize=lambda s: _summarize_sequence(s))

def _takeoff_departure_options(origin):
    from write_tps_section import load_full_runway_index, load_runway_index
    full = load_full_runway_index().get(origin, {})
    index = load_runway_index()
    options = [
        dict(runway=runway, taxiway=entry["taxiway"], tora_ft=round(entry["tora_ft"]))
        for (airport, runway), entries in sorted(index.items())
        if airport == origin
        for entry in sorted(entries, key=lambda entry: entry["taxiway"])
    ]
    runways = sorted(set(full) | {option["runway"] for option in options})
    # Full TORA per runway, so the preview can show the intersection length
    # against the whole runway rather than leaving the pilot to do the
    # subtraction. Keyed by runway; absent when the airport is unindexed.
    full_lengths = {runway: round(data["tora_ft"]) for runway, data in full.items()
                    if isinstance(data, dict) and data.get("tora_ft")}
    return runways, options, full_lengths


def _takeoff_pastes(text, origin, runway=None, taxiway=None):
    """Every pasted calculator result, each resolved to its own TPS row.

    A pilot computing several runways pastes several results at once, so the
    selector only constrains a single result — with more than one, each paste
    names its own runway and is resolved on its own. Two results aimed at the
    same row are refused rather than silently letting the last one win.
    """
    scenarios = parse_many_dispatch_tps_overrides(text)
    if len(scenarios) > 1:
        runway = taxiway = None
    resolved = [_takeoff_paste(scenario, origin, runway, taxiway) for scenario in scenarios]
    seen = {}
    for scenario in resolved:
        target = scenario.get("intersection_identifier") or scenario["runway"]
        if target in seen:
            raise OverrideError(
                f"Two pasted results both apply to {target}. Paste one result per runway.")
        seen[target] = scenario
    # A TPS is a single-thrust-rating document: the header names one rating and
    # every runway on the sheet is presented at it, which is why a runway with
    # no solution at that rating reads RQST NEW TPS rather than falling back to
    # another. Results at different ratings therefore cannot share a sheet —
    # and the renderer would silently take whichever was pasted last. Request a
    # separate TPS per rating instead.
    ratings = {_thrust_rating_label(scenario["thrust"]) for scenario in resolved}
    if len(ratings) > 1:
        raise OverrideError(
            "These results use different thrust ratings (" + ", ".join(sorted(ratings))
            + "). A TPS carries one rating, so paste results from a single rating "
              "and request a separate TPS for the others.")
    return resolved


def _thrust_rating_label(thrust):
    """Normalise a pasted thrust setting to its rating, so D-TO1 == TO-1."""
    label = (thrust or "").strip().upper().replace(" ", "")
    if label.startswith("D-"):
        label = label[2:]
    return label.replace("-", "")


def _takeoff_paste(scenario, origin, runway=None, taxiway=None):
    if not scenario:
        return None
    if scenario["airport"] != origin:
        raise OverrideError(f"The pasted airport must match this flight's departure ({origin}).")
    if runway and runway != scenario["runway"]:
        raise OverrideError(f"The pasted runway must match the selected runway ({runway}).")
    if taxiway:
        if not runway or not isinstance(taxiway, str) or not re.fullmatch(r"[A-Z0-9]{1,8}", taxiway):
            raise OverrideError("Select a valid departure intersection.")
        if scenario.get("taxiway") and scenario["taxiway"] != taxiway:
            raise OverrideError("The pasted taxiway must match the selected intersection.")
    # Resolve the departure point whether or not a taxiway was picked. Doing
    # this only under `if taxiway` meant a paste that identifies its own
    # intersection — SimBrief writes the displacement into the RWY field, as
    # in "RWY 08R/-1316" for KMIA 08RX — was parsed, shown in the preview as
    # plain "08R", and then silently given the full-length row. The resolver
    # is the same one the TPS uses, so the preview now agrees with the packet
    # and a bad paste is refused here rather than at generation.
    from write_tps_section import calculator_intersection, load_full_runway_index, load_runway_index
    resolve_rwy = runway or scenario["runway"]
    full = load_full_runway_index().get(origin, {}).get(resolve_rwy, {}).get("tora_ft", 0)
    if taxiway:
        scenario["taxiway"] = taxiway
    resolved = calculator_intersection(scenario, full, load_runway_index())
    if resolved:
        scenario["intersection_identifier"], resolved_taxiway = resolved
        # Carry the taxiway the resolver settled on, so the card can say
        # "08RX via L2" instead of leaving the pilot to infer it.
        scenario.setdefault("taxiway", resolved_taxiway)
    return scenario


@app.post("/fos/<int:leg_id>/takeoff-preview")
def takeoff_preview(leg_id):
    leg = Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()
    if leg is None:
        return jsonify(error="Flight not found."), 404
    origin = _airport_icao(leg.data.get("origin"))
    runways, options, full_lengths = _takeoff_departure_options(origin)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="Paste a takeoff calculator result."), 400
    try:
        scenarios = _takeoff_pastes(body.get("text", ""), origin,
                                    body.get("runway"), body.get("taxiway"))
    except OverrideError as exc:
        return jsonify(error=str(exc), runways=runways, intersections=options,
                       full_lengths=full_lengths), 422
    # `scenario` stays for a single result so nothing downstream has to care
    # about the common case; `scenarios` carries all of them.
    response = jsonify(scenario=scenarios[0] if len(scenarios) == 1 else None,
                       scenarios=scenarios, runways=runways, intersections=options,
                       full_lengths=full_lengths)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/fos/<int:leg_id>/release-summary")
def release_summary(leg_id):
    record = _get_leg(leg_id)
    if not record:
        return jsonify(error="not found"), 404
    user_id = current_user.default_simbrief_user or os.environ.get("SIMBRIEF_USER")
    if not user_id:
        return jsonify({})
    from aircraft_exchange import identity
    try:
        fields = _cached_ofp_fields(user_id)
        if identity(fields, _airport_icao) != identity(record, _airport_icao):
            return jsonify({})
    except (requests.RequestException, ValueError, ET.ParseError):
        return jsonify({})
    keys = ("route", "planned_zfw_lbs", "planned_tow_lbs", "planned_ldw_lbs")
    response = jsonify({key: fields[key] for key in keys if fields.get(key)})
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/fos/<int:leg_id>/release/download/<kind>")
def download_release_document(leg_id, kind):
    leg = Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()
    fields = {
        "rls": "rls_pdf_b64", "wb": "wb_pdf_b64", "fi": "fi_pdf_b64",
        "fil": "fil_pdf_b64", "cabin_zone": "cabin_zone_pdf_b64",
        "loadplan": "loadplan_pdf_b64", "weather": "weather_pdf_b64",
        "notams": "notams_pdf_b64", "field_report": "field_report_pdf_b64",
        "wbr": "wbr_pdf_b64",
    }
    if leg is None or kind not in fields:
        return jsonify(error="Document not found"), 404
    if not leg.data.get("fit_for_duty"):
        return jsonify(error="Sign Fit for Duty first to export"), 403
    cached = ReleaseCache.query.filter_by(leg_id=leg_id).first()
    payload = (cached.payload or {}) if cached else {}
    if kind == "cabin_zone" and not _cabin_zone_allowed(leg.data, payload):
        return jsonify(error="Document not found"), 404
    encoded = payload.get(fields[kind])
    if not encoded:
        return jsonify(error="Document not found"), 404

    release_name = payload.get("filename") or "Release.pdf"
    if kind == "loadplan":
        name = payload.get("loadplan_filename") or "Loadplan.pdf"
    elif kind == "rls":
        name = release_name
    else:
        name = release_name.removesuffix(".pdf").removesuffix("-RLS") + f"-{kind.upper()}.pdf"
    if not name.lower().endswith(".pdf"):
        name += ".pdf"
    response = send_file(io.BytesIO(base64.b64decode(encoded)), mimetype="application/pdf",
                         as_attachment=True, download_name=name)
    response.headers["Cache-Control"] = "no-store"
    return response


@app.route("/fos/<int:leg_id>/release", methods=["POST"])
def generate_release(leg_id):
    """Generates (or, by far the common case, just returns) this leg's
    release PDFs. generate_release_pdfs() is a real SimBrief OFP fetch +
    PDF render that takes up to a minute — both the Confirm view's
    "Generate Release" button and the Documents PDF viewer hit this same
    route/cache now, instead of each independently re-running it on every
    click or page load. Pass {"force": true} to regenerate anyway (e.g.
    gates changed since the cached copy, or the weather's gone stale).

    Two things scope this to the leg in the URL, and both matter — the
    reported "a leg with nothing generated shows another leg's OFP and
    documents" bug was this route having neither:

      cached_only — read-only. Serves this leg's cached release or 404s.
        The Documents view (viewDoc -> ensureRelease) uses it, because
        merely LOOKING at a leg's document list must never mint a release
        for it. There is deliberately no "most recent release" fallback:
        a leg with nothing generated has nothing to show, full stop.
      identity check — generate_release_pdfs() renders whatever OFP is on
        the pilot's SimBrief ACCOUNT; it takes a username, not a leg, and
        cannot tell one leg from another. Generating without first
        confirming the account actually holds THIS flight is what wrote
        another leg's release into this leg's cache."""
    record = _get_leg(leg_id)
    if not record:
        return jsonify({"error": "not found"}), 404

    body = request.get_json(silent=True) or {}
    cached = ReleaseCache.query.filter_by(leg_id=leg_id).first()
    read_only = body.get("cached_only") or body.get("metadata_only")
    try:
        override = None if read_only else (_takeoff_pastes(
            body.get("dispatch_tps_override", ""), _airport_icao(record.get("origin")),
            body.get("dispatch_tps_runway"), body.get("dispatch_tps_taxiway")) or None)
    except OverrideError as exc:
        return jsonify(error=str(exc)), 422
    # A cached release in another layout (CCI's operator default, when this
    # request is pinned to one) is not this request's release.
    forced = g.get("release_choice")
    if cached and forced and tuple(cached.payload.get("release_format") or ()) != tuple(forced):
        cached_matches = False
    else:
        cached_matches = bool(cached)
    if cached_matches and (read_only or not (body.get("force") or override)):
        if body.get("metadata_only"):
            response = jsonify({
                "generated_at": cached.generated_at.isoformat(),
                "generation": cached.payload.get("generation", 0),
                "fit_for_duty": bool(record.get("fit_for_duty")),
            })
            response.headers["Cache-Control"] = "no-store"
            return response
        return jsonify({
            **_gate_release_payload(cached.payload, record),
            "cached": True, "generated_at": cached.generated_at.isoformat(),
        })
    if body.get("cached_only") or body.get("metadata_only"):
        return jsonify({"error": "no release has been generated for this flight yet"}), 404

    # Housekeeping on the slow path only — generation already takes a minute,
    # and a read must never be the thing that removes a release.
    _prune_expired_releases()

    if not release_engine.is_available():
        return jsonify({"error": release_engine.import_error()}), 503

    user_id = (body.get("user_id") or current_user.default_simbrief_user
               or os.environ.get("SIMBRIEF_USER"))
    if not user_id:
        return jsonify({"error": "no SimBrief user id — pass \"user_id\" or set SIMBRIEF_USER"}), 400

    matches, why_not = _ofp_is_this_leg(user_id, record)
    if not matches:
        return jsonify({"error": why_not}), 409

    # The digit after the point in the page header's "RELEASE 6.7": how many
    # times this leg has been generated, wrapping 9 -> 0. Kept in the cached
    # payload rather than its own column — it is one small int that belongs
    # to exactly the row already being written, so it needs no migration.
    # First generation is 0, which is what the header printed before this
    # existed, so an unregenerated release reads the same as it always did.
    generation = ((cached.payload.get("generation", -1) + 1) % 10) if cached else 0
    try:
        _fmt, _rpt = _release_choice(record)
        LOG.info(f"[RELEASE] operator={record.get('airline_iata') or '?'} "
                 f"format={_fmt} report={_rpt}")
        loadplan_pdf = None
        loadplan_filename = None
        loadplan_kwargs = {}
        loadplan_balance = {}
        if loadplan_engine.supports(_FLEET_TYPE_ICAO.get(
                str(record.get("fleet_type") or "").upper(),
                str(record.get("fleet_type") or "").upper())):
            ofp_xml, loadplan_pdf, loadplan_filename = loadplan_engine.generate_for_leg(
                user_id, record, airport_icao=_airport_icao, balance=loadplan_balance)
            loadplan_kwargs["ofp_xml"] = ofp_xml
        takeoff_output = {}
        release_extras = {}
        if override:
            loadplan_kwargs["dispatch_tps_override"] = override
        with loadplan_engine.using_md11_balance(loadplan_balance):
            rls_bytes, wb_bytes, filename = release_engine.generate_release_pdfs(
                user_id, gate=record.get("dep_gate", ""), arr_gate=record.get("arr_gate", ""),
                generation=generation, ofp_format=_fmt, report_type=_rpt,
                pairing_seq=record.get("seq", ""), mot=_release_mot_display(record),
                schedule=_fil_schedule(record) if _fmt == "masterlog" else record,
                takeoff_output=takeoff_output, extras=release_extras, **loadplan_kwargs)
    except OverrideError as e:
        return jsonify(error=str(e)), 422
    except RuntimeError as e:
        return jsonify({"error": str(e)}), 502

    payload = {
        "filename": filename,
        "generation": generation,
        # SimBrief's own generation timestamp for the OFP this was built
        # from. Our generated_at is a wall clock and says nothing about
        # whether the PLAN changed; this is what Refresh OFP compares.
        "ofp_time_generated": _ofp_time_generated(user_id),
        "rls_pdf_b64": base64.b64encode(rls_bytes).decode("ascii"),
    }
    if loadplan_pdf:
        payload["loadplan_pdf_b64"] = base64.b64encode(loadplan_pdf).decode("ascii")
        payload["loadplan_filename"] = loadplan_filename
    if release_extras.get("wbr"):
        payload["wbr_pdf_b64"] = base64.b64encode(release_extras["wbr"]).decode("ascii")
    if wb_bytes:
        payload["wb_pdf_b64"] = base64.b64encode(wb_bytes).decode("ascii")
        from pypdf import PdfReader
        _master_pages=PdfReader(io.BytesIO(wb_bytes)).pages
        payload['master_tps_text']='\n'.join(page.extract_text(extraction_mode='layout') or '' for page in _master_pages)


    try:
        named_pages = release_engine.extract_named_pages(rls_bytes)
    except Exception as e:
        LOG.warning(f"Named-page extraction failed: {e}")
        named_pages = {}
    for kind, field in (("fi", "fi_pdf_b64"), ("fil", "fil_pdf_b64"), ("weather", "weather_pdf_b64"),
                         ("notams", "notams_pdf_b64"), ("field_report", "field_report_pdf_b64")):
        if named_pages.get(kind):
            payload[field] = base64.b64encode(named_pages[kind]).decode("ascii")

    # Bind acceptance to the exact OFP revision used by this cached release.
    try:
        import hashlib
        source_xml = loadplan_kwargs.get('ofp_xml')
        if source_xml:
            source_root = ET.fromstring(source_xml)
        else:
            _response = requests.get('https://www.simbrief.com/api/xml.fetcher.php',
                params={'userid' if str(user_id).isdigit() else 'username':str(user_id)}, timeout=15)
            _response.raise_for_status();source_root=ET.fromstring(_response.content)
        source_time=(source_root.findtext('params/time_generated') or '').strip()
        if str(source_time)!=str(payload.get('ofp_time_generated')):
            raise ValueError('OFP changed during release generation')
        _number=lambda v:str(v or '').strip().lstrip('0') or '0'
        if (_number(source_root.findtext('general/flight_number'))!=_number(record.get('flight_number'))
            or source_root.findtext('origin/icao_code')!=_airport_icao(record.get('origin'))
            or source_root.findtext('destination/icao_code')!=_airport_icao(record.get('destination'))):
            raise ValueError('OFP identity mismatch')
        from aircraft_exchange import identity as aircraft_flight_identity
        _source_date=datetime.fromtimestamp(int(source_root.findtext('times/sched_out')),tz=timezone.utc).date().isoformat()
        if _source_date!=aircraft_flight_identity(record,_airport_icao)['date']:raise ValueError('OFP departure date mismatch')
        _revision=(source_root.findtext('general/release') or '').strip()
        _emp=(source_root.findtext('fetch/userid') or '').strip()
        if not _revision or not _emp:raise ValueError('Release identity incomplete')
        _source='|'.join((_revision,source_root.findtext('params/request_id') or '',source_root.findtext('params/time_generated') or ''))
        factor=2.20462262 if (source_root.findtext('params/units') or '').lower() in ('kg','kgs') else 1
        weights=lambda path:round(float(source_root.findtext(path))*factor)
        payload['aircraft_load_inputs']={'planned_cargo_lbs':weights('weights/cargo'),
            'planned_pax':int(source_root.findtext('weights/pax_count')),
            'pax_weight_lbs':weights('weights/pax_weight'),'planned_zfw_lbs':weights('weights/est_zfw'),
            'planned_fuel_lbs':weights('fuel/plan_ramp')}
        if (source_root.findtext('aircraft/icaocode') or '').upper().replace('-','').startswith('MD8'):
            from md80_master import from_ofp
            payload['aircraft_master_load']=from_ofp(source_root)
        if loadplan_balance:
            payload['loadplan_balance'] = {key: loadplan_balance[key] for key in ('zfw_mac', 'tow_mac')}
        payload['aircraft_release']={'revision':_revision,'empId':_emp,'token':hashlib.sha256(_source.encode()).hexdigest()}
        from fmc_uplink import build_fmc_uplink
        try:
            payload['fmc_uplink'] = build_fmc_uplink(source_root,
                aircraft_flight_identity(record, _airport_icao), payload['aircraft_release'])
        except (ValueError, TypeError, OverflowError) as exc:
            LOG.warning('FMC uplink snapshot unavailable: %s', type(exc).__name__)
        if (takeoff_output and str(takeoff_output.get('ofp_time_generated')) == str(source_time)
            and takeoff_output.get('origin') == source_root.findtext('origin/icao_code')
            and takeoff_output.get('destination') == source_root.findtext('destination/icao_code')
            and _number(takeoff_output.get('flight_number')) == _number(source_root.findtext('general/flight_number'))):
            payload['takeoff_performance'] = dict(takeoff_output,
                release_id=payload['aircraft_release']['token'], revision=_revision,
                flight_date=_source_date)
        payload["release_aircraft_icao"] = _fleet_type_icao(source_root.findtext("aircraft/icaocode"))
        if _cabin_zone_allowed(record, payload):
            try:
                from cabin_zone_report import build_cabin_zone_report
                payload['cabin_zone_pdf_b64'] = base64.b64encode(
                    build_cabin_zone_report(source_root, "PFT" if _is_pioneer(record)
                                            else _fleet_operator_code(record))).decode('ascii')
            except Exception as exc:
                LOG.warning('Cabin report unavailable: %s', type(exc).__name__)
    except Exception as exc:
        LOG.warning('Aircraft release identity unavailable: %s',type(exc).__name__)
    # EVERY pasted result has to be traceable to a row in the packet, not just
    # one of them — a paste carries up to five, each landing on its own runway.
    # This compared the whole list against a single row's scenario, so the
    # moment a paste was used the comparison could never match and the release
    # was refused outright.
    _packet_rows = payload.get('takeoff_performance', {}).get('runways', [])
    _linked = [row.get('tps_values', {}).get('dispatch_override') for row in _packet_rows]
    if override and not all(scenario in _linked for scenario in override):
        return jsonify(error="The overridden TPS could not be linked to this release's packet. Refresh the SimBrief plan and try again."), 409
    payload["release_format"] = [_fmt, _rpt]
    generated_at = datetime.now(timezone.utc)
    if cached:
        cached.filename, cached.payload, cached.generated_at = filename, payload, generated_at
    else:
        db.session.add(ReleaseCache(leg_id=leg_id, filename=filename, payload=payload, generated_at=generated_at))
    db.session.commit()

    _add_message(
        current_user.id, "rls_new",
        f"{_msg_prefix(record)} [NEW] RLS AVAILABLE",
        f"rls-new:{leg_id}", record=record, leg_id=leg_id)
    return jsonify({
        **_gate_release_payload(payload, record),
        "cached": False, "generated_at": generated_at.isoformat(),
    })


def _archive_rows():
    """This pilot's legs, newest first, as plain dicts (each with "id")."""
    rows = Leg.query.filter_by(user_id=current_user.id).order_by(Leg.created_at.desc()).all()
    return [{**r.data, "id": r.id} for r in rows if not r.data.get("recent_hidden")]


@app.route("/archive")
def archive():
    slim = [
        {
            "id": r["id"], "flight_number": r.get("flight_number"),
            "origin": r.get("origin"), "destination": r.get("destination"),
            "dep_date": r.get("dep_date"), "signed_in": r.get("signed_in"),
            "fit_for_duty": r.get("fit_for_duty"),
            "actual_times": r.get("actual_times") or {},
        }
        for r in _archive_rows()
    ]
    return jsonify(slim)


@app.route("/fos/<int:leg_id>", methods=["DELETE"])
def delete_leg(leg_id):
    """Removes one archived flight. Its cached release (tied 1:1 to this
    leg) goes with it; the signature log is a separate audit trail and is
    deliberately left alone — same reasoning as it already surviving a
    leg being regenerated."""
    row = _get_leg_row(leg_id)
    if not row:
        return jsonify({"error": "not found"}), 404
    if row.data.get("completed_flight"):
        return jsonify(error="This flight is in your flight-time history. Clear its completion in HI117 before deleting it."), 409
    cached = ReleaseCache.query.filter_by(leg_id=leg_id).first()
    if cached:
        db.session.delete(cached)
    if current_user.current_leg_id == leg_id:
        current_user.current_leg_id = None
    db.session.delete(row)
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/archive", methods=["DELETE"])
def clear_archive():
    """Clear Recent Flights while retaining completed HI117 history."""
    rows = Leg.query.filter_by(user_id=current_user.id).all()
    removable = [row.id for row in rows if not row.data.get("completed_flight")]
    retained = 0
    for row in rows:
        if row.data.get("completed_flight"):
            row.data = {**row.data, "recent_hidden": True}
            retained += 1
    ReleaseCache.query.filter(ReleaseCache.leg_id.in_(
        removable
    )).delete(synchronize_session=False)
    Leg.query.filter(Leg.id.in_(removable)).delete(synchronize_session=False)
    current_user.current_leg_id = None
    db.session.commit()
    return jsonify({"ok": True, "removed": len(removable), "history_retained": retained})


@app.route("/health")
def health():
    # Unauthenticated (Railway healthcheck) — a DB-wide count, not scoped to
    # any one pilot, just proves the process is up and the DB is reachable.
    return jsonify({"status": "ok", "version": APP_VERSION, "archived_legs": Leg.query.count(),
                    "features": ["hi117_completed_flights", "minimum_turn_30", "zulu_times_overnight_cascade", "station_timezone_cascade", "dated_signed_mot"]})


@app.route("/settings/simbrief-user", methods=["POST"])
def set_default_simbrief_user():
    """Persists the pilot's SimBrief username on their account — the
    Settings view's release-user input is the only place this lives now,
    server-rendered from here on every page load."""
    body = request.get_json(silent=True) or {}
    current_user.default_simbrief_user = (body.get("simbrief_user") or "").strip() or None
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/settings/aeroapi-key", methods=["POST"])
def set_aeroapi_key():
    """Persists the pilot's FlightAware AeroAPI key on their account, at
    their explicit request — see the note on models.User.aeroapi_key."""
    body = request.get_json(silent=True) or {}
    current_user.aeroapi_key = (body.get("aeroapi_key") or "").strip() or None
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/settings/timezone", methods=["POST"])
def set_timezone():
    """Which clock face MOT (and any other local-time display) renders in
    — an IANA name, or blank to fall back to the bid pack's own local
    time with no conversion."""
    body = request.get_json(silent=True) or {}
    current_user.timezone = (body.get("timezone") or "").strip() or None
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/settings/release-format", methods=["POST"])
def set_release_format():
    """Override the operator's own release defaults for every flight on this
    account. "auto" (or blank) hands the choice back to the operator — which
    is what almost everyone should leave it on."""
    body = request.get_json(silent=True) or {}
    fmt = (body.get("ofp_format") or "").strip().lower()
    rpt = (body.get("report_type") or "").strip().upper()
    if fmt and fmt != "auto" and fmt not in release_engine.OFP_FORMATS:
        return jsonify({"error": f"unknown OFP format {fmt!r}"}), 400
    if rpt and rpt not in ("AUTO", "TPS", "TLR"):
        return jsonify({"error": f"unknown report type {rpt!r}"}), 400
    if "ofp_format" in body:
        current_user.ofp_format = None if fmt in ("", "auto") else fmt
    if "report_type" in body:
        current_user.report_type = None if rpt in ("", "AUTO") else rpt
    db.session.commit()
    return jsonify({"ok": True, "ofp_format": current_user.ofp_format or "auto",
                    "report_type": current_user.report_type or "AUTO"})


@app.route("/settings/password", methods=["POST"])
def set_password():
    """Requires the current password (not just being logged in — a
    session cookie left signed-in on a shared/unlocked device shouldn't
    be enough on its own to take over the account) before setting a new
    one via the same set_password()/check_password() the login/register
    routes already use."""
    body = request.get_json(silent=True) or {}
    current = body.get("current_password") or ""
    new = body.get("new_password") or ""
    if not current_user.check_password(current):
        return jsonify({"error": "Current password is incorrect"}), 400
    if len(new) < 8:
        return jsonify({"error": "New password must be at least 8 characters"}), 400
    current_user.set_password(new)
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/settings/bid-shortcut")
def get_bid_shortcut():
    return jsonify(current_user.bid_shortcut or None)


@app.route("/settings/bid-shortcut", methods=["POST"])
def set_bid_shortcut():
    """Saves a default opr/base/fleet for the Pairing Library to jump
    straight to — e.g. "LGA 320/I". DELETE clears it back to no default."""
    body = request.get_json(silent=True) or {}
    opr = (body.get("opr") or "").strip().upper()
    base = (body.get("base") or "").strip().upper()
    fleet = (body.get("fleet") or "").strip().upper()
    if not opr or not base or not fleet:
        return jsonify({"error": "opr, base, and fleet are all required"}), 400
    label = (body.get("label") or "").strip() or f"{base} {fleet}"
    current_user.bid_shortcut = {"opr": opr, "base": base, "fleet": fleet, "label": label}
    db.session.commit()
    return jsonify(current_user.bid_shortcut)


@app.route("/settings/bid-shortcut", methods=["DELETE"])
def clear_bid_shortcut():
    current_user.bid_shortcut = None
    db.session.commit()
    return jsonify({"ok": True})


@app.route("/settings/saved-pairings")
def get_saved_pairings():
    return jsonify(current_user.saved_pairings or [])


@app.route("/settings/saved-pairings/toggle", methods=["POST"])
def toggle_saved_pairing():
    """Stars/unstars one pairing from the Library — same toggle-in-place
    shape as /docs/bookmark. Identity is (opr, base, fleet, seq); returns
    the updated list so the frontend can re-derive every star's state from
    one response, the same pattern toggleBookmark already uses."""
    body = request.get_json(silent=True) or {}
    opr = (body.get("opr") or "").strip().upper()
    base = (body.get("base") or "").strip().upper()
    fleet = (body.get("fleet") or "").strip().upper()
    seq = (body.get("seq") or "").strip()
    if not opr or not base or not fleet or not seq:
        return jsonify({"error": "opr, base, fleet, and seq are all required"}), 400
    saved = list(current_user.saved_pairings or [])
    key = {"opr": opr, "base": base, "fleet": fleet, "seq": seq}
    existing = next((p for p in saved if p["opr"] == opr and p["base"] == base and p["fleet"] == fleet and p["seq"] == seq), None)
    if existing:
        saved.remove(existing)
    elif body.get("remove") is not True:
        saved.append(key)
    current_user.saved_pairings = saved
    db.session.commit()
    return jsonify(current_user.saved_pairings)


@app.route("/airport-timezone/<icao>")
def airport_timezone(icao):
    """IANA timezone name for an ICAO airport code — lets the browser
    convert a PBS leg's bare local departure time to zulu (via
    Intl.DateTimeFormat, client-side) before sending it to SimBrief,
    without needing a timezone library over there."""
    code = (icao or "").strip().upper()
    airport = _AIRPORT_TZ.get(code)
    if not airport and len(code) == 3:
        airport = next((item for item in _AIRPORT_TZ.values() if item.get("iata") == code), None)
    if not airport or not airport.get("tz"):
        return jsonify({"error": "Unknown airport or timezone. Enter a three-letter IATA or four-letter ICAO code."}), 404
    return jsonify({"tz": airport["tz"], "icao": airport.get("icao") or code,
                    "iata": airport.get("iata") or "", "name": airport.get("name") or code,
                    "city": airport.get("city") or ""})


@app.route("/")
def index():
    return Response(render_launcher_html(), mimetype="text/html")


@app.route("/schedule")
def schedule_root():
    """The Schedule tab's own root — reachable from the bottom nav on every
    page (Home included), independent of any one leg. Reuses render_fos_html
    with an empty leg (id="") purely as a rendering vehicle: DEFAULT_LEG
    fills in every field, and the FOS_TEMPLATE JS checks `!LEG_ID` to know
    it's in this leg-independent mode — defaulting to the Schedule view,
    hiding the back chevron, and routing every other tab back to Home
    instead of trying to show some specific leg's Overview."""
    return Response(render_fos_html({"id": ""}), mimetype="text/html")


@app.route("/more")
def more_root():
    """Leg-independent More (Station Clocks, Fleet Directory)."""
    return Response(render_fos_html({"id": ""}, default_view="more"), mimetype="text/html")


@app.route("/fleet")
def fleet_root():
    """Leg-independent Fleet Directory, reachable directly from Home."""
    return Response(render_fos_html({"id": ""}, default_view="fleet"), mimetype="text/html")


# ---------------------------------------------------------------------------
# Rendering — string.Template so the CSS's { } never fights Python's
# ---------------------------------------------------------------------------
_TRASH_ICON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2m3 0-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/></svg>'


# FOS-era terminal pages a JetPlan release never produces.
_DECS_ONLY_DOCS = ["FI", "FIL", "AL*", "FR", "WX*", "G*L/SS"]


def _saved_docs_count(leg):
    """The bookmarked documents Saved docs will actually list for `leg`."""
    if not leg:
        return 0
    hidden = _DECS_ONLY_DOCS if _release_choice(leg)[0] == "jetplan" else []
    return sum(1 for code in leg.get("bookmarked_docs") or [] if code not in hidden)


def _trip_signin_banner():
    """Home's "you haven't signed in to your trip yet" call-to-action.

    Pick Up (POST /pbs/sequences/<seq>/pick-up) IS the trip check-in, but it
    only ever existed as one button inside a sequence's detail view — three
    taps deep, under a name that doesn't say "sign in". Pilots couldn't find
    where to sign in to their trip. This puts it where it can't be missed on
    the one screen everyone starts from, and only while there's actually
    something to sign in to: a sequence in the pool and no active trip.
    Rendered server-side (like Current Flight above) rather than fetched —
    the server already knows both halves of that.

    Deliberately a link to Schedule, not a one-tap check-in from Home: Pick
    Up is a real logged event (TripCheckIn), and the pilot should see which
    trip they're signing in to before it happens."""
    if current_user.active_seq:
        return ""
    seqs = _pbs_sequences()
    if not seqs:
        return ""
    if len(seqs) == 1:
        s = _summarize_sequence(seqs[0])
        routing = f'{s.get("origin") or ""}→{s.get("final_destination") or ""}'.strip("→")
        detail = f'SEQ {s["seq"]}' + (f' · {routing}' if routing else "") + f' · {s["days"]} day{"" if s["days"] == 1 else "s"}'
    else:
        detail = f"{len(seqs)} trips in My Trips · pick the one you're flying"
    return (
        '<div class="trip-signin-banner" onclick="window.location.href=\'/schedule\'">'
        '<div class="tsb-title">Sign in to your trip</div>'
        f'<div class="tsb-sub">{html.escape(detail)}</div>'
        '</div>'
    )


def _home_flight_summary(leg):
    """The current flight on Overview: the sequence page's own flight card.

    Uses the same time/date/gate renderers as that page, so an estimate or a
    recorded OUT reads the same in both places."""
    if not leg:
        return ""

    def esc(value):
        return html.escape(str(value or ""))

    def station(cls, date, code, time_html, gate):
        return (f'<div class="station{cls}"><div class="station-date">{esc(_fmt_display_date(date))}</div>'
                f'<div class="station-code">{esc(_airport_iata(code or ""))}</div>'
                f'<div>{time_html}</div><div class="station-gate">{esc(gate)}</div></div>')

    prefix = _display_airline_iata(leg.get("airline_iata") or leg.get("airline_icao") or "")
    designator = f'{prefix} {leg.get("flight_number") or ""}'.strip()
    seq = f'<span class="val">SEQ {esc(leg["seq"])}</span>' if leg.get("seq") else ""
    return (
        f'<a class="home-card ov-flight" href="/fos/{int(leg["id"])}" aria-label="Open flight {esc(designator)}">'
        f'<h2>{esc(designator)}{seq}</h2>'
        '<div class="flight-card">'
        + station("", leg.get("dep_date"), leg.get("origin"), _departure_time_html(leg), leg.get("dep_gate"))
        + '<div class="flight-card-dur"><svg class="dur-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>'
        f'<span>{esc(_fmt_duration_hm(leg.get("flight_time")))}</span>'
        '<svg class="dur-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></div>'
        + station(" dest", _arrival_card_date(leg), leg.get("destination"), _arrival_time_html(leg), leg.get("arr_gate"))
        + '</div></a>'
    )


def _home_today(current_leg):
    """The signed-in trip's flights, grouped by date, for Overview's day card.

    Every dated duty day is rendered and the page shows the one matching the
    pilot's own calendar: "today" on the server is a UTC date, which is
    already tomorrow for a pilot on an evening departure.

    A leg is addressed by duty day + index, never by flight number: the same
    number is flown out and back within a day."""
    seq = next((s for s in _pbs_sequences() if s["seq"] == current_user.active_seq), None)
    if not seq or not seq.get("start_date"):
        return ""

    def esc(value):
        return html.escape(str(value or ""))

    # Legs already opened carry live estimates; the rest show the pairing.
    records = {}
    for row in Leg.query.filter_by(user_id=current_user.id).order_by(Leg.id):
        data = row.data or {}
        if data.get("seq") == seq["seq"] and data.get("pbs_leg_index") is not None:
            records[(data.get("pbs_duty_day"), data["pbs_leg_index"])] = {**data, "dep_date": row.dep_date}

    current = None
    if current_leg and current_leg.get("seq") == seq["seq"]:
        current = (current_leg.get("pbs_duty_day"), current_leg.get("pbs_leg_index"))
    start = datetime.strptime(seq["start_date"], "%Y-%m-%d").date()
    total = pbs_parser.sequence_calendar_days(seq)
    groups = []
    for day in seq.get("duty_days") or []:
        number, calendar_day = day["duty_day"], _trip_calendar_day(day)
        rows = []
        for index, leg in enumerate(day.get("legs") or []):
            record = records.get((number, index)) or {
                "sched_out": leg.get("dep_local"), "origin": leg.get("origin"),
            }
            rows.append(
                f'<button type="button" class="home-row ov-leg"{" aria-current=true" if (number, index) == current else ""} '
                f'data-ov-leg="{index}" data-day="{number}"><b>{esc(leg.get("flight_number"))}</b>'
                f'<span>{esc(leg.get("origin"))} \u2192 {esc(leg.get("destination"))}</span>'
                f'<span class="ov-leg-time">{_departure_time_html({**record, "auto_turn": None})}</span></button>')
        groups.append(
            f'<div class="ov-day" data-date="{(start + timedelta(days=calendar_day - 1)).isoformat()}" hidden>'
            f'<a class="home-row" href="/schedule"><span>SEQ {esc(seq["seq"])}</span>'
            f'<span class="val">Day {calendar_day} of {total}</span></a>{"".join(rows)}</div>')
    return (f'<div data-seq="{esc(seq["seq"])}" data-position="{esc((seq.get("positions") or [""])[0])}">'
            f'{"".join(groups)}</div>')


def _trip_calendar_strip(seq):
    """One entry per duty day, all the Schedule calendar needs to draw a
    trip: when it starts and ends, and where the crew sleeps."""
    if not seq.get("start_date"):
        return []
    start = datetime.strptime(seq["start_date"], "%Y-%m-%d").date()
    return [{
        "date": (start + timedelta(days=_trip_calendar_day(day) - 1)).isoformat(),
        "report": day.get("report"), "release": day.get("release"),
        "station": day["legs"][-1]["destination"] if day.get("legs") else "",
    } for day in seq.get("duty_days") or []]


def render_launcher_html():
    archive_rows = _archive_rows()
    rows = "".join(
        f'<div class="arow"><a class="arow-link" href="/fos/{r["id"]}">{html.escape(r.get("flight_number") or "")} '
        f'{html.escape(r.get("origin") or "")}\u2192{html.escape(r.get("destination") or "")} '
        f'<span>{html.escape(r.get("dep_date") or "")}</span>'
        + "".join(f'<span>{event.upper()} {stamp:%H%MZ}</span>'
                  for event in ("out", "off", "on", "in")
                  if (stamp := _ffd_instant((r.get("actual_times") or {}).get(event))))
        + '</a>'
        f'<button class="arow-del" title="Delete this flight" onclick="deleteLeg({r["id"]})">{_TRASH_ICON_SVG}</button></div>'
        for r in archive_rows
    )
    clear_flights_link = '<button class="home-row act" onclick="clearAllFlights()">Clear All</button>' if archive_rows else ''

    current_leg = _get_leg(current_user.current_leg_id) if current_user.current_leg_id else None
    request_data_button = (
        f'<a class="home-row" href="/fos/{current_leg["id"]}?view=release"><span>Send to SimBrief</span>'
        '<span class="home-chevron" aria-hidden="true">›</span></a>') if current_leg else ""

    unread = _unacked_message_count()
    return Template(LAUNCHER_TEMPLATE).safe_substitute(
        rows=rows, request_data_button=request_data_button,
        home_flight_summary=_home_flight_summary(current_leg),
        home_today=_home_today(current_leg),
        flight_root=f'/fos/{current_leg["id"]}' if current_leg else "/schedule",
        messages_badge=f'<span class="msg-badge">{unread if unread < 10 else "9+"}</span>' if unread else "",
        saved_docs_count=str(_saved_docs_count(current_leg)), recent_count=str(len(archive_rows)),
        username=html.escape(current_user.username[:1].upper() + current_user.username[1:]), clear_flights_link=clear_flights_link,
        default_simbrief_user=_js_str(current_user.default_simbrief_user),
        current_leg_id=str(current_leg["id"]) if current_leg else "",
        unacked_docs=str(_unacked_doc_count()),
        trip_signin_banner=_trip_signin_banner(),
        app_version=APP_VERSION,
    )


# A short, curated list rather than every IANA zone (airportsdata alone
# has thousands) — this is a per-pilot display preference, not an
# airport lookup, so a manageable picker matters more than completeness.
_TIMEZONE_CHOICES = [
    ("America/New_York", "Eastern"), ("America/Chicago", "Central"),
    ("America/Denver", "Mountain"), ("America/Phoenix", "Arizona"),
    ("America/Los_Angeles", "Pacific"), ("America/Anchorage", "Alaska"),
    ("Pacific/Honolulu", "Hawaii"), ("UTC", "UTC"),
]


def _select_options_html(pairs, selected):
    """<option> list with `selected` marked — same job _timezone_options_html
    does for its own list, kept generic so the release-format selects do not
    each grow their own copy."""
    out = []
    for value, label in pairs:
        sel = " selected" if value == selected else ""
        out.append(f'<option value="{html.escape(value)}"{sel}>{html.escape(label)}</option>')
    return "".join(out)


def _timezone_options_html(selected):
    opts = ['<option value=""' + (' selected' if not selected else '') + '>As Computed</option>']
    for tz_name, label in _TIMEZONE_CHOICES:
        sel = ' selected' if tz_name == selected else ''
        opts.append(f'<option value="{tz_name}"{sel}>{html.escape(label)} ({tz_name})</option>')
    return ''.join(opts)


def _hhmmz(iso_str):
    """'HH:MMZ' from a stored *_signed_at ISO8601 UTC timestamp."""
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str)
    except ValueError:
        return ""
    return dt.strftime("%H:%M") + "Z"


def _sign_row_html(ctx, kind, elem_id, unsigned_desc, signed):
    """Renders one FFD/EFLIGHT PLAN doc-row's desc + primary action —
    "Signed by <user> at HH:MMZ" plus a Re-sign link once signed, instead
    of just leaving a checkmark as the only trace of who actually signed
    and when. Falls back to a plain "Signed" (no by-line) for legs signed
    before this per-kind signed_by/signed_at existed."""
    signed_at = ctx.get(f"{kind}_signed_at")
    signed_by = ctx.get(f"{kind}_signed_by")
    check_svg = (
        f'<svg id="{elem_id}" class="check{" signed" if signed else ""}" viewBox="0 0 24 24" '
        f'fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" '
        f'onclick="openSignPad(\'{kind}\')"><path d="M20 6L9 17l-5-5"/></svg>'
    )
    if not signed:
        return html.escape(unsigned_desc), check_svg
    if signed_by and signed_at:
        desc_html = f'Signed by <b>{html.escape(signed_by)}</b> at <b>{_hhmmz(signed_at)}</b>'
    elif signed_at:
        desc_html = f'Signed at <b>{_hhmmz(signed_at)}</b>'
    else:
        desc_html = 'Signed'
    action_html = check_svg + '<a href="#" class="resign-link" onclick="openSignPad(\'' + kind + '\');return false;">Re-sign</a>'
    if kind == "ffd":
        action_html += '<a href="#" class="resign-link" onclick="unsignFFD();return false;">Unsign</a>'
    return desc_html, action_html


def _mot_display(mot_raw, origin, pilot_tz):
    """MOT as HH:MM (L), shifted into the pilot's saved timezone when one's
    set. mot_raw is wall-clock local to `origin` (no real date exists in
    this data — see pbs_leg_to_fos_leg's own known-gap note — so this
    shifts by each zone's CURRENT utcoffset rather than doing full
    date-aware conversion; same reference-time approximation
    pairing_engine.Airports already uses for its own offset table)."""
    if len(mot_raw) != 4 or not mot_raw.isdigit():
        return "XX:XX (L)"
    if not pilot_tz:
        return f"{mot_raw[:2]}:{mot_raw[2:]} (L)"
    try:
        from datetime import datetime, timezone as dt_timezone
        from zoneinfo import ZoneInfo
        origin_tz_name = (_AIRPORT_TZ.get(_airport_icao(origin)) or {}).get("tz")
        if not origin_tz_name:
            return f"{mot_raw[:2]}:{mot_raw[2:]} (L)"
        now = datetime.now(dt_timezone.utc)
        origin_offset = ZoneInfo(origin_tz_name).utcoffset(now.replace(tzinfo=None))
        pilot_offset = ZoneInfo(pilot_tz).utcoffset(now.replace(tzinfo=None))
        shift_hours = (pilot_offset - origin_offset).total_seconds() / 3600
        shifted = (int(mot_raw[:2]) + int(mot_raw[2:]) / 60.0 + shift_hours) % 24
        h, m = int(shifted), round((shifted - int(shifted)) * 60)
        if m == 60:
            h, m = (h + 1) % 24, 0
        return f"{h:02d}:{m:02d} (L)"
    except Exception:
        return f"{mot_raw[:2]}:{mot_raw[2:]} (L)"


def _release_mot_display(record):
    """The same crew-list MOT clock shown on this leg's Overview.

    The release generator only receives SimBrief XML, which has neither the
    pairing's FFD anchor nor its adjusted duty calculation. Resolve those
    here before rendering the NSC page, so a printed list cannot quietly
    fall back to ``estimated out + 11 hours`` after the UI has shown a more
    precise value.
    """
    mot = str(record.get("mot") or "")
    try:
        seq = next((x for x in _pbs_sequences() if x["seq"] == record.get("seq")), None)
        row = _get_leg_row(record.get("id")) if record.get("id") else None
        if seq and row:
            duty_number, index = _duty_day_for_leg(seq, row)
            day = next((d for d in seq.get("duty_days", []) if d.get("duty_day") == duty_number), None)
            if day is not None:
                rows = _mot_rows_for_sequence(seq)
                current_day = dict(day)
                started = _day_ffd_start(
                    current_day, [r for (dn, _), group in rows.items() if dn == duty_number for r in group])
                if started:
                    current_day["ffd_started_at"] = started.isoformat()
                report = _day_report_override(
                    current_day,
                    lambda leg: (rows.get((duty_number, next(i for i, candidate in enumerate(current_day["legs"])
                                                              if candidate is leg))) or [None])[-1])
                mot = pbs_parser.mot_for_leg(current_day, index, report_override=report) or mot
                details = _signed_mot_details(seq, current_day, index, rows)
                if details:
                    return details["mot_overview_display"]
    except Exception as exc:
        LOG.warning("Could not resolve release MOT for leg %s: %s", record.get("id"), exc)
    return _mot_display(mot, record.get("origin") or "", current_user.timezone)


def _fdp_remaining_display(fdp_end_dec, origin, started_at=None, report=None):
    """"Xh Ym remaining" / "Xh Ym over" against this duty day's own FDP
    deadline, compared to the current time at `origin`. Same no-real-date
    caveat as _mot_display — wraps the raw difference into the nearest
    +/-12h window around now rather than doing full date-aware math, since
    this data never carries a real calendar date to anchor against."""
    if fdp_end_dec is None:
        return None
    try:
        from datetime import datetime
        from zoneinfo import ZoneInfo
        origin_tz_name = (_AIRPORT_TZ.get(_airport_icao(origin)) or {}).get("tz")
        if not origin_tz_name:
            return None
        now_local = datetime.now(ZoneInfo(origin_tz_name))
        if started_at and report:
            deadline = started_at + timedelta(hours=fdp_end_dec - pbs_parser._hhmm_to_dec(report))
            diff = (deadline - now_local).total_seconds() / 3600.0
        else:
            now_dec = now_local.hour + now_local.minute / 60.0 + now_local.second / 3600.0
            diff = ((fdp_end_dec - now_dec + 12) % 24) - 12
        h, m = int(abs(diff)), round((abs(diff) - int(abs(diff))) * 60)
        if m == 60:
            h, m = h + 1, 0
        return f"{h}h {m:02d}m {'remaining' if diff >= 0 else 'over'}"
    except Exception:
        return None


def render_fos_html(leg, default_view=""):
    ctx = {**DEFAULT_LEG, **leg}
    ctx["release_route_summary"] = html.escape(str(ctx.get("route") or "—"))
    for key in ("planned_zfw_lbs", "planned_tow_lbs", "planned_ldw_lbs"):
        ctx[key] = html.escape(str(ctx.get(key) or "—"))
    ctx["customer_load"] = str(ctx.get("customer_load") or "")
    crew = ctx.get("crew")
    crew_list = crew if isinstance(crew, list) else ([crew] if crew else [])
    # Purser is not part of the operational roster/crew-count model in this
    # app. Filter it before either the visible roster or any downstream CCI
    # representation is assembled, even when a legacy leg still stores PU.
    crew_list = [entry for entry in crew_list
                 if str(entry).strip().split(" ", 1)[0].upper() != "PU"]
    ctx["crew_display"] = ", ".join(crew_list)
    # Use the same leg identity and domicile as the printed FlightKeys list.
    roster = cci_roster(ctx)
    # Overview's Crew accordion shows the full roster (CA/FO/FA — real
    # SimBrief names when this leg's been dispatched) with DOM (crew
    # domicile/base) and employee number columns, same shape as the
    # printed NSC crew-list page.
    rows = []
    for member in roster:
        rows.append(
            f'<div class="stat-detail-row"><span class="lbl">{html.escape(member["seat"])} '
            f'{html.escape(member["name"])}</span>'
            f'<span class="val">DOM {html.escape(member["dom"])} &middot; EMP {html.escape(member["emp"])}</span></div>'
        )
    ctx["crew_rows"] = "".join(rows)
    # The displayed roster excludes Purser, so its count needs no special
    # exception: it is simply the exact roster shown to the pilot.
    working_crew = roster
    ctx["crew_count"] = f"{len(working_crew)}/{len(working_crew)}" if roster else "—"
    ctx["leg_id"] = str(leg.get("id", ""))
    ctx["origin_icao"] = _airport_icao(ctx.get("origin", ""))
    ctx["destination_icao"] = _airport_icao(ctx.get("destination", ""))
    ctx["origin_display"] = _airport_iata(ctx.get("origin", ""))
    ctx["destination_display"] = _airport_iata(ctx.get("destination", ""))
    # Small labels always show sched_out/in, falling back to the pairing
    # schedule. Actuals and estimates affect only the prominent time.
    ctx["dep_time_html"] = _departure_time_html(ctx)
    ctx["arr_time_html"] = _arrival_time_html(ctx)
    ctx["dep_date_display"] = _fmt_display_date(ctx.get("dep_date"))
    ctx["arr_date_display"] = _fmt_display_date(_arrival_card_date(ctx))
    ctx["flight_time_display"] = _fmt_duration_hm(ctx.get("flight_time"))
    # IATA prefix on the flight number wherever it's displayed (especially
    # the Schedule pill strip — see initOverviewPills()); ICAO is the
    # fallback when SimBrief never reported an IATA code (fetch_ofp_leg_
    # fields' comment on why that happens), and a bare flight number is
    # the last resort for a leg with no known operator at all.
    _airline_prefix = _display_airline_iata(ctx.get("airline_iata") or ctx.get("airline_icao") or "")
    ctx["flight_designator"] = f"{_airline_prefix} {ctx.get('flight_number', '')}".strip() if _airline_prefix else ctx.get("flight_number", "")
    ctx["dispatch_airline_json"] = json.dumps(
        ctx.get("airline_icao") or _IATA_TO_ICAO.get(ctx.get("airline_iata"), ctx.get("airline_iata")) or ""
    ).replace("</", "<\\/")
    ctx["fleet_type_icao"] = _fleet_type_icao(ctx.get("fleet_type", ""))
    # Overview shows two parallel readings of the same aircraft: Fleet Type
    # stays the raw PBS sub-fleet code (e.g. "32A"), Equipment Type is the
    # decoded ICAO type (e.g. "A320") — previously equipment_type held the
    # bid pack's own coarse "OPERATOR / FLEET" family string instead, which
    # is what was showing the internal code here rather than a real type.
    ctx["equipment_type"] = ctx["fleet_type_icao"] or ctx.get("equipment_type", "")
    ctx["booked_pax"] = _booked_pax(ctx)
    ctx["booked_pax_display"] = ctx["booked_pax"] or "—"
    # Overview's Aircraft stat row wants one glanceable value — the real
    # tail number if this leg's actually been dispatched (SimBrief-sourced),
    # falling back to the decoded type when only a PBS pairing exists yet.
    ctx["aircraft_display"] = ctx.get("fin") or ctx.get("tail_number") or ctx["equipment_type"] or "—"
    ctx["aircraft_name_html"] = html.escape(ctx.get("aircraft_name") or "") or "—"
    ctx["fin_html"] = html.escape(ctx.get("fin") or "") or "—"
    ctx["tail_number_html"] = html.escape(ctx.get("tail_number") or "") or "—"
    ctx["engines_html"] = html.escape(ctx.get("engines") or "") or "—"
    ctx["selcal_html"] = html.escape(ctx.get("selcal") or "") or "—"
    ctx["selcal_js"] = _js_str(ctx.get("selcal") or "")
    ctx["foreflight_route_js"] = _js_str(str(ctx.get("foreflight_route") or ""))
    ctx["cruise_tas_js"] = _js_str(str(ctx.get("cruise_tas") or ""))
    ctx["avg_fuel_flow_js"] = _js_str(str(ctx.get("avg_fuel_flow") or ""))
    ctx["fuel_flow_units_js"] = _js_str(str(ctx.get("fuel_flow_units") or "pph"))
    ctx["cruise_altitude_js"] = _js_str(str(ctx.get("cruise_altitude") or ""))
    ctx["etd_zulu_js"] = _js_str(str(ctx.get("etd_zulu") or ""))
    ctx["oew_html"] = html.escape(ctx.get("oew") or "") or "—"
    ctx["max_zfw_html"] = html.escape(ctx.get("max_zfw") or "") or "—"
    ctx["max_tow_struct_html"] = html.escape(ctx.get("max_tow_struct") or "") or "—"
    ctx["max_ldw_html"] = html.escape(ctx.get("max_ldw") or "") or "—"
    ctx["fleet_operator"] = _fleet_operator_code(ctx)
    ctx["fleet_detail_style"] = "" if ctx["fleet_operator"] else "display:none;"
    ctx["fleet_lookup_code"] = ctx.get("pairing_fleet_type") or ctx.get("fleet_type") or ""
    raw_seat_capacity = ctx.get("seat_capacity") or ""
    ctx["pax_display"] = (
        f'{ctx["customer_load"]} / {raw_seat_capacity}'
        if ctx["customer_load"] and raw_seat_capacity
        else (ctx["customer_load"] or "—")
    )
    ctx["seat_capacity"] = raw_seat_capacity or "—"
    bookmarked = ctx.get("bookmarked_docs") or []
    bookmarked = bookmarked if isinstance(bookmarked, list) else []
    ctx["pending_date_slip_json"] = json.dumps(ctx.get("pending_date_slip") or None)
    ctx["ffd_banner_style"] = "" if not ctx.get("fit_for_duty") else "display:none;"
    # Neither PBS nor a SimBrief OFP ever carries a flight "status" — it's
    # not data either source has. Derive one locally from what this app
    # actually tracks rather than leaving it permanently blank.
    if not ctx.get("status"):
        if ctx.get("eflightplan_signed_at"):
            ctx["status"] = "Released & Signed"
        elif ctx.get("signed_in") and ctx.get("fit_for_duty"):
            ctx["status"] = "Ready for Departure"
        elif ctx.get("signed_in") or ctx.get("fit_for_duty"):
            ctx["status"] = "Checking In"
        else:
            ctx["status"] = "Scheduled"
    ctx["signed_in_class"] = "" if ctx.get("signed_in") else "inactive"
    ctx["ffd_class"] = "" if ctx.get("fit_for_duty") else "inactive"
    # FFD and eFlight Plan each get their own doc-row desc/action markup —
    # a plain checkmark was the only trace that either had been signed at
    # all, with no record of who or when visible anywhere on the row. Once
    # signed, the row shows "Signed by <user> at HH:MMZ" plus an explicit
    # Re-sign action instead of just relying on the check going green.
    ctx["ffd_desc_html"], ctx["ffd_action_html"] = _sign_row_html(
        ctx, "ffd", "ffd-doc-check", "Fit for Duty Declaration", bool(ctx.get("fit_for_duty")))
    ctx["eflightplan_desc_html"], ctx["eflightplan_action_html"] = _sign_row_html(
        ctx, "eflightplan", "sign-check", "eFlight Plan", bool(ctx.get("eflightplan_signed_at")))
    # Raw user-typed account settings, not OFP/PBS data — escaped before
    # landing in an HTML attribute since, unlike the rest of ctx, a pilot
    # can type anything here.
    ctx["default_simbrief_user"] = html.escape(current_user.default_simbrief_user or "")
    ctx["aeroapi_key"] = html.escape(current_user.aeroapi_key or "")
    ctx["app_version"] = APP_VERSION
    # Embedded as JSON so the AeroAPI panel can paint itself on first load
    # from what's already on the leg. json.dumps also makes this safe to
    # drop straight into a <script>: the value is inserted by
    # safe_substitute AFTER the template is scanned, so a $ inside it is
    # never treated as a placeholder.
    # The "</" split is not cosmetic: a literal </script> anywhere inside
    # this JSON ends the <script> block early and silently kills every
    # function after it. "<\\/" is a legal JSON escape for "/", so the
    # parsed value is unchanged. ensure_ascii (the default) already takes
    # care of U+2028/U+2029, the other two characters that can break out.
    ctx["aero_suggestion_json"] = json.dumps(
        ctx.get("aero_suggestion") or None).replace("</", "<\\/")
    # MOT is stored on the leg at generation time, so on its own it never
    # moves. Recompute it here against the day as it now stands: a first
    # leg planned later pushes report, and every MOT in that day, later
    # with it — which is the whole point of the number.
    _mot = ctx.get("mot") or ""
    _mot_details = None
    try:
        _seq = next((x for x in _pbs_sequences() if x["seq"] == ctx.get("seq")), None)
        _row = _get_leg_row(ctx.get("id")) if ctx.get("id") else None
        if _row and current_user.active_seq:
            _active = next((x for x in _pbs_sequences() if x["seq"] == current_user.active_seq), None)
            if _active and _sequence_keeps_row(_active, _row):
                _seq = _active
                # Use the same pairing for the displayed sequence, leg pills,
                # and MOT log while keeping the flight record on its source.
                ctx["seq"] = _active["seq"]
        if _seq and _row:
            _dd, _li = _duty_day_for_leg(_seq, _row)
            if _dd is not None:
                _day = next((d for d in _seq["duty_days"] if d["duty_day"] == _dd), None)
                if _day:
                    _rows = _mot_rows_for_sequence(_seq)
                    _day = dict(_day)
                    _started = _day_ffd_start(_day, [r for (dn, _), group in _rows.items() if dn == _dd for r in group])
                    if _started:
                        _day["ffd_started_at"] = _started.isoformat()
                    _shift = _day_report_override(
                        _day, lambda l: (_rows.get((_dd, next(i for i, candidate in enumerate(_day["legs"]) if candidate is l))) or [None])[-1])
                    _mot = pbs_parser.mot_for_leg(_day, _li, report_override=_shift) or _mot
                    _mot_details = _signed_mot_details(_seq, _day, _li, _rows)
    except Exception as e:
        LOG.warning(f"Could not recompute MOT for leg {ctx.get('id')}: {e}")
    ctx["mot_display"] = _mot_display(_mot, ctx.get("origin") or "", current_user.timezone)
    if _mot_details:
        ctx["mot_display"] = _mot_details["mot_overview_display"]
    ctx["timezone_options"] = _timezone_options_html(current_user.timezone)
    ctx["ofp_format_options"] = _select_options_html(
        [("auto", "Follow the operator")]
        + [(k, v["label"] + ("" if v["available"] else " — unavailable"))
           for k, v in release_engine.format_status().items()],
        current_user.ofp_format or "auto")
    ctx["sb_ofp_format_options"] = _select_options_html(
        [("auto", "Operator")]
        + [(k, v["label"]) for k, v in release_engine.format_status().items() if v["available"]],
        current_user.ofp_format or "auto")
    ctx["sb_report_type_options"] = _select_options_html(
        [("AUTO", "Operator"), ("TPS", "TPS + W&B"), ("TLR", "TLR")],
        current_user.report_type or "AUTO")
    ctx["report_type_options"] = _select_options_html(
        [("AUTO", "Follow the operator"), ("TPS", "TPS — performance sheet + W&B"),
         ("TLR", "TLR — ops release only")],
        current_user.report_type or "AUTO")
    # JetPlan is not a DECS product: FI/FIL/AL*/FR/WX*/G*L-SS are FOS-era
    # terminal pages, and queueing them under a JetPlan release offers the
    # pilot documents that release will never produce. Under JetPlan the
    # command list keeps only what the format actually issues — the eFlight
    # Plan and the TLR — plus FFD, which is this app's own attestation and
    # gates the downloads rather than being a DECS page at all.
    _decs_fmt, _decs_rpt = _release_choice(ctx)
    _jp = _decs_fmt == "jetplan"
    cached_release = (ReleaseCache.query.filter_by(leg_id=ctx.get("id")).first()
                      if ctx.get("id") else None)
    cached_payload = (cached_release.payload or {}) if cached_release else {}
    available_fields = set(cached_payload)

    def _command_style(field, format_allows=True, last=False):
        if not format_allows or field not in available_fields:
            return "display:none;"
        return "border-bottom:none;" if last else ""

    # All Commands is an inventory of files actually on this leg, not a
    # catalogue of every command the app has ever heard of. Named pages are
    # optional extraction results, so format alone cannot prove a file exists.
    ctx["eflightplan_row_style"] = _command_style("rls_pdf_b64")
    ctx["fi_row_style"] = _command_style("fi_pdf_b64", not _jp)
    ctx["fil_row_style"] = _command_style("fil_pdf_b64", not _jp)
    ctx["notams_row_style"] = _command_style("notams_pdf_b64", not _jp)
    ctx["field_report_row_style"] = _command_style("field_report_pdf_b64", not _jp)
    ctx["weather_row_style"] = _command_style("weather_pdf_b64", not _jp)
    # The same row serves both sheets (the release globs -WB.pdf or
    # -TLR.pdf); only its label follows the report type.
    ctx["wb_code"] = "TLR" if _decs_rpt == "TLR" else "WBD"
    ctx["wb_desc"] = ("Takeoff &amp; Landing Report" if _decs_rpt == "TLR"
                      else "Weight &amp; Balance Data (TPS)")
    # With the FOS pages hidden this is the last visible row, so it has to
    # carry the closing edge the hidden G*L/SS row would have.
    ctx["loadplan_row_style"] = _command_style("loadplan_pdf_b64")
    ctx["wb_row_style"] = _command_style("wb_pdf_b64")
    ctx["wbr_row_style"] = _command_style("wbr_pdf_b64")
    cabin_zone_allowed = _cabin_zone_allowed(ctx, cached_payload)
    ctx["cabin_zone_row_style"] = _command_style("cabin_zone_pdf_b64", cabin_zone_allowed, last=_jp)
    if not cabin_zone_allowed:
        bookmarked = [doc for doc in bookmarked if doc != "CZR"]
    ctx["bookmarked_docs_json"] = json.dumps(bookmarked)
    _decs_hidden = _DECS_ONLY_DOCS if _jp else []
    ctx["decs_hidden_json"] = json.dumps(_decs_hidden)
    ctx["delay_codes_json"] = json.dumps(delay_codes.as_json()).replace("</", "<\\/")
    # Saved Docs is filtered client-side too, but the Overview count is
    # server-rendered — left alone it would advertise documents the list
    # then refuses to show.
    ctx["saved_docs_count"] = str(len([d for d in bookmarked if d not in _decs_hidden]))
    ctx["default_view"] = default_view
    ctx["is_admin"] = "1" if bool(getattr(current_user, "is_admin", False)) else ""
    # Server-rendered rather than fetched, so the banner is on screen with
    # the first paint instead of appearing a moment later on every page.
    ctx["unacked_docs"] = str(_unacked_doc_count())
    ctx["unacked_messages"] = str(_unacked_message_count())
    _SIG_IMAGE_KEYS = {"signature", "ffd_signature", "eflightplan_signature"}
    str_ctx = {k: ("" if v is None else str(v)) for k, v in ctx.items() if k not in _SIG_IMAGE_KEYS}
    return Template(FOS_TEMPLATE).safe_substitute(**str_ctx)


LAUNCHER_TEMPLATE = """<!DOCTYPE html><html><head><meta charset="UTF-8">
<script>(function(){var t=localStorage.getItem('fos_theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);})();</script>
<!-- No viewport-fit=cover. That is what makes the layout viewport span
     the WHOLE screen, status bar included, and it is the actual reason
     content sat under the frosted bar — the status-bar style only
     decides how iOS paints over whatever is up there. Without it the
     web view is laid out inside the safe area, so nothing is beneath
     the bar to blur. It also means env(safe-area-inset-*) reports 0,
     which every use here already handles by adding it to something. -->
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<script>/* no pinch or double-tap zoom (iOS ignores user-scalable) */document.addEventListener("gesturestart",function(e){e.preventDefault()},{passive:false});document.addEventListener("touchmove",function(e){if(e.touches.length>1)e.preventDefault()},{passive:false});</script><style>html,body{touch-action:pan-x pan-y}</style>
<!-- ONE tag, no media attribute, and it is never removed or replaced —
     only its content is rewritten. iOS samples theme-color when a
     home-screen app launches; a tag that script deletes and recreates
     can leave it with no colour at all, at which point it falls back to
     its own material and the status bar reads as frosted rather than a
     flat colour matching the app. -->
<meta name="theme-color" id="theme-color-tag" content="#ffffff">
<script>
// theme-color has to follow the theme the app is ACTUALLY showing. The two
// media-keyed tags above only track the OS, and this app has its own
// Light/Auto/Dark override — so with the OS light and the app set to dark,
// iOS painted the light grouped background over a black page, and vice versa.
// Resolving it here to a single tag removes that whole class of mismatch.
function _syncThemeColor(){
  var t = localStorage.getItem('fos_theme');
  var dark = (t === 'dark') || (t !== 'light' &&
    window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  var m = document.getElementById('theme-color-tag');
  if (m) m.setAttribute('content', dark ? '#1c1c1e' : '#ffffff');
}
_syncThemeColor();
if (window.matchMedia) {
  try { window.matchMedia('(prefers-color-scheme: dark)')
          .addEventListener('change', _syncThemeColor); } catch (e) {}
}
</script>

<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<!-- NOT black-translucent. That asks iOS to draw its status bar OVER the
     page, which is what put a frosted band across the top of every
     screen. "default" makes iOS reserve the space instead, so the app
     starts below the bar and nothing is drawn on top of it. Paired with
     --status-bar-min below, which drops to 0 because there is no longer
     an overlay to sit clear of. -->
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="MobileCCI">
<script>
// How much of the top of the window iOS is covering, which is NOT the same
// as env(safe-area-inset-top).
//
// An iPad has no notch, so that inset is 0 — including in landscape, and
// including when the app is installed to the home screen. But
// apple-mobile-web-app-status-bar-style=black-translucent means iOS still
// draws its translucent status bar OVER the page there. Trusting env()
// alone is why the acknowledgement banner kept ending up underneath it: the
// padding computed to 11px against a ~24pt overlay.
//
// So: take the inset when there is one (a notched phone reports 44-59), and
// otherwise reserve a status bar's worth, but only in standalone — in a
// normal browser tab nothing is overlaid and reserving space would just
// waste it. Every top offset in the stylesheet reads this one value.
(function(){
  var standalone = window.navigator.standalone === true ||
    (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
  var root = document.documentElement;
  // Reserved again, and this time not on a theory about which meta tag
  // controls the overlay. Observed behaviour on iOS 26 is that a
  // home-screen web app's content sits under the status bar regardless of
  // apple-mobile-web-app-status-bar-style or viewport-fit, so the only
  // reliable fix is for the page to keep its own content out of that band.
  // .topbar's padding absorbs it, which leaves the strip painted in
  // .topbar's own flat background — the solid colour-matched bar other PWAs
  // show, rather than the system blurring our content through it.
  root.style.setProperty('--status-bar-min', standalone ? '24px' : '0px');
  root.style.setProperty('--status-bar',
    'max(env(safe-area-inset-top), var(--status-bar-min, 0px))');
})();
</script>
<link rel="manifest" href="/static/manifest.json">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<link rel="icon" href="/static/icon-192.png">
<title>MobileCCI</title>
<style>
  :root{
    --bg:#f2f2f7; --card:#fff; --border:#c6c6c8; --label:#8e8e93; --value:#1c1c1e;
    --blue:#0062e0; --blue-dark:#0062e0; --red:#ff3b30; --green:#34c759; --inactive:#aeaeb2;
    /* iOS was falling all the way through to the generic monospace,
       which is Courier: ui-monospace is not honoured everywhere and a
       bare "Menlo" does not match on iOS. SFMono-Regular is the name
       Safari actually resolves, so it goes first among the real
       families and Courier stays what it should be — the last
       resort. */
    --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas,
            "Liberation Mono", "Courier New", monospace;
  }
  @media (prefers-color-scheme: dark){
    :root{ --bg:#000; --card:#1c1c1e; --border:#38383a; --label:#8e8e93; --value:#fff; --inactive:#636366; --blue:#0a84ff; --blue-dark:#0a84ff; }
  }
  :root[data-theme="dark"]{ --bg:#000; --card:#1c1c1e; --border:#38383a; --label:#8e8e93; --value:#fff; --inactive:#636366; --blue:#0a84ff; --blue-dark:#0a84ff; }
  :root[data-theme="light"]{ --bg:#f2f2f7; --card:#fff; --border:#c6c6c8; --label:#8e8e93; --value:#1c1c1e; --inactive:#aeaeb2; --blue:#0062e0; --blue-dark:#0062e0; }
  html,body{height:100%;overscroll-behavior:none;background:var(--bg);}
  /* The body is the scroller, not the page, so the fixed tab bar never moves. */
  html{overflow:hidden;}
  body{overflow-y:auto;box-sizing:border-box;-webkit-overflow-scrolling:touch;}
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;margin:0;padding:24px 24px calc(88px + env(safe-area-inset-bottom));color:var(--value);padding-left:calc(24px + env(safe-area-inset-left));padding-right:calc(24px + env(safe-area-inset-right));}
  .tabbar{position:fixed;left:env(safe-area-inset-left);right:env(safe-area-inset-right);bottom:0;display:flex;justify-content:center;background:var(--card);border-top:none;padding:5px 0 calc(5px + env(safe-area-inset-bottom));z-index:20;}
  .navtab{flex:1;max-width:110px;display:flex;flex-direction:column;align-items:center;gap:3px;background:transparent;border:none;color:var(--label);cursor:pointer;padding:4px 2px;position:relative;margin:0;}
  .navtab svg{width:26px;height:26px;stroke-width:2.3;}
  .navtab span{font-size:10px;font-weight:600;}
  .navtab.active{color:var(--blue-dark);}
  .navtab:disabled{opacity:.4;cursor:default;}
  /* Same fixed gear as FOS_TEMPLATE (see its own .settings-fab comment) —
     Home has no topbar of its own to hang a per-page icon off of. */
  /* Same treatment as the FOS template's copy: pinned, and it owns the
     safe-area inset because it is the topmost element. */
  /* Blocking, not advisory: opaque rather than the loading overlay's 50%,
     because there is nothing behind it worth reading until the documents
     are acknowledged. Same top/bottom geometry though, so the header and
     the tab bar stay visible and tappable. z-index 17 puts it over the
     loading overlay (15) — a load finishing must not reveal the app. */
  #doc-lock{position:fixed;left:env(safe-area-inset-left);right:env(safe-area-inset-right);
    z-index:17;display:flex;align-items:center;justify-content:center;padding:24px;}
  #doc-lock[hidden]{display:none;}
  .dl-scrim{position:absolute;inset:0;background:var(--bg);}
  .dl-card{position:relative;max-width:420px;text-align:center;display:flex;
    flex-direction:column;align-items:center;gap:14px;}
  .dl-mark{width:76px;height:76px;background:var(--nac-red);display:flex;align-items:center;
    justify-content:center;box-shadow:0 2px 10px rgba(0,0,0,.18);flex-shrink:0;}
  .dl-mark img{width:56px;height:56px;object-fit:contain;}
  .dl-card h2{margin:0;font-size:19px;font-weight:700;color:var(--value);}
  .dl-card p{margin:0;font-size:14px;line-height:1.45;color:var(--label);}
  .dl-card button{margin:4px 0 0;padding:12px 22px;font-size:15px;font-weight:600;
    background:var(--blue);color:#fff;border:none;border-radius:7px;cursor:pointer;}
  .settings-fab{position:fixed;top:calc(var(--ack-h,0px) + var(--safe-top, var(--status-bar, 0px)) + var(--topbar-lead, 14px));right:calc(env(safe-area-inset-right) + 16px);z-index:25;background:var(--card);border:1px solid var(--border);border-radius:50%;width:34px;height:34px;display:flex;align-items:center;justify-content:center;color:var(--blue-dark);cursor:pointer;box-shadow:0 1px 3px rgba(0,0,0,.12);}
  .settings-fab svg{width:18px;height:18px;flex-shrink:0;}
  /* ···, reload and settings share one rounded capsule, as in mobileCCI. */
  .fab-capsule{width:auto;height:36px;border-radius:18px;padding:0 6px;gap:2px;}
  .fab-capsule button{background:none;border:none;color:inherit;cursor:pointer;display:flex;align-items:center;justify-content:center;width:34px;height:34px;padding:0;}
  .fab-capsule button svg{width:19px;height:19px;}
  .fab-capsule .syncing svg{animation:spin .8s linear infinite;}
  h1{font-size:18px;color:var(--blue-dark);margin:0 0 16px;}
  label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px;color:var(--value);}
  textarea, select, input[type=text]{width:100%;max-width:640px;font-family:inherit;font-size:13.5px;padding:9px 10px;border:1px solid var(--border);border-radius:5px;box-sizing:border-box;background:var(--card);color:var(--value);}
  textarea{height:160px;font-family:var(--mono);font-size:12.5px;}
  button{margin-top:10px;background:var(--blue);color:#fff;border:none;padding:10px 18px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;}
  button.secondary{background:var(--green);}
  .arow{display:flex;align-items:center;justify-content:space-between;gap:10px;background:var(--card);border:1px solid var(--border);border-radius:6px;padding:10px 14px;margin-bottom:8px;max-width:640px;}
  .arow-link{flex:1;min-width:0;text-decoration:none;color:var(--value);font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  .arow-del{flex:0 0 auto;background:none;border:none;color:var(--inactive);cursor:pointer;padding:6px;margin:-6px;display:flex;}
  .arow-del svg{width:16px;height:16px;}
  .arow-del:hover{color:var(--red);}
  .clear-all-link{float:right;color:var(--blue);font-size:12.5px;font-weight:600;background:none;border:none;cursor:pointer;padding:0;}
  .arow span{color:var(--label);float:right;}
  .empty{color:var(--label);font-style:italic;}
  .msg{margin-top:8px;font-size:13px;color:var(--value);}
  .panel{max-width:640px;padding:14px;background:var(--card);border:1px solid var(--border);border-radius:6px;margin-top:10px;}
  .standalone-fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px 12px;}
  #standalone-flight-form input[type=date],#standalone-flight-form input[type=time]{
    width:100%;min-width:0;box-sizing:border-box;font:inherit;font-size:13.5px;padding:9px 10px;
    border:1px solid var(--border);border-radius:5px;background:var(--card);color:var(--value);}
  @media(max-width:360px){.standalone-fields{grid-template-columns:minmax(0,1fr);}}
  .tabs{display:flex;gap:8px;max-width:640px;border-bottom:1px solid var(--border);margin-bottom:16px;}
  .tab-btn{margin:0;background:none;color:var(--label);border:none;border-bottom:2px solid transparent;border-radius:0;padding:10px 4px;font-size:14px;font-weight:600;cursor:pointer;}
  .tab-btn.active{color:var(--blue-dark);border-bottom-color:var(--blue);}
  .tab-panel{display:none;}
  .tab-panel.active{display:block;}
  hr{max-width:640px;margin:14px 0;border:none;border-top:1px solid var(--border);}

  .sub-view{display:none;}
  .sub-view.active{display:block;}
  .subview-topbar{display:flex;align-items:center;gap:14px;margin-bottom:16px;max-width:640px;}
  .subview-topbar h1{margin:0;}
  .back-link{color:var(--blue);font-size:14px;font-weight:600;text-decoration:none;background:none;border:none;padding:0;margin:0;cursor:pointer;}
  .home-tiles{display:flex;flex-direction:column;gap:12px;max-width:640px;}
  .home-tile{display:flex;align-items:center;gap:14px;width:100%;text-align:left;background:var(--card);border:1px solid var(--border);border-radius:10px;padding:16px;margin:0;cursor:pointer;box-shadow:0 1px 2px rgba(0,0,0,.04);}
  .home-tile:disabled{opacity:.55;cursor:default;}
  .home-tile svg{width:26px;height:26px;color:var(--blue);flex:0 0 auto;}
  .home-tile .tile-title{font-size:15px;font-weight:700;color:var(--value);}
  .home-tile .tile-sub{font-size:12.5px;color:var(--label);margin-top:2px;}
  /* Trip check-in call-to-action — blue, not the doc-ack banner's red: this
     is "here's the thing you're looking for", not a compliance warning. */
  .trip-signin-banner{max-width:640px;background:var(--blue);color:#fff;border-radius:10px;padding:14px 16px;margin:0 0 14px;cursor:pointer;}
  .trip-signin-banner .tsb-title{font-size:15px;font-weight:700;}
  .trip-signin-banner .tsb-sub{font-size:12.5px;opacity:.9;margin-top:3px;}
</style><link rel="stylesheet" href="/static/overview.css?v=17"><link rel="stylesheet" href="/static/cci-shell.css?v=3"></head><body class="launcher">
<!-- Styled inline rather than via .ffd-banner: that class lives only in
     FOS_TEMPLATE's stylesheet, and this template has its own. -->
<div id="doc-lock" hidden role="alertdialog" aria-labelledby="doc-lock-title-home">
  <div class="dl-scrim"></div>
  <div class="dl-card">
    <div class="dl-mark"><img src="/static/nac-bear.png" alt="" onerror="this.remove()"></div>
    <h2 id="doc-lock-title-home">Acknowledgement Required</h2>
    <p id="doc-lock-body"></p>
    <button type="button" onclick="window.location.href='/docs'">Review Documents</button>
  </div>
</div>

<div class="settings-fab fab-capsule">
  <button type="button" title="More" onclick="homeNavTab('more')"><svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg></button>
  <button type="button" title="Reload" onclick="location.reload()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6"/><path d="M1 20v-6h6"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg></button>
  <button type="button" title="Settings" onclick="window.location.href='/schedule?view=settings'">
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.34 1.87l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.7 1.7 0 00-1.87-.34 1.7 1.7 0 00-1 1.55V21a2 2 0 11-4 0v-.09A1.7 1.7 0 009 19.4a1.7 1.7 0 00-1.87.34l-.06.06a2 2 0 11-2.83-2.83l.06-.06A1.7 1.7 0 004.6 15a1.7 1.7 0 00-1.55-1H3a2 2 0 110-4h.09A1.7 1.7 0 004.6 9a1.7 1.7 0 00-.34-1.87l-.06-.06a2 2 0 112.83-2.83l.06.06A1.7 1.7 0 009 4.6a1.7 1.7 0 001-1.55V3a2 2 0 114 0v.09a1.7 1.7 0 001 1.55 1.7 1.7 0 001.87-.34l.06-.06a2 2 0 112.83 2.83l-.06.06A1.7 1.7 0 0019.4 9a1.7 1.7 0 001.55 1H21a2 2 0 110 4h-.09a1.7 1.7 0 00-1.55 1z"/></svg>
  </button>
</div>
<div id="home-view" class="sub-view active">
  <header class="home-header topbar root-header"><button type="button" class="profile-btn" aria-label="Account" onclick="window.location.href='/schedule?view=settings'"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.700" aria-hidden="true"><circle cx="12" cy="12" r="11"/><circle cx="12" cy="9.300" r="3.400" fill="currentColor" stroke="none"/><path d="M5.800 17.600c.8-3 3.200-4.200 6.200-4.200s5.400 1.200 6.200 4.200z" fill="currentColor" stroke="none"/></svg></button><h1>Hi $username</h1></header>
  <main class="home-layout">
    <div class="home-column">
      <section class="home-card ov-today">
        <h2 id="ov-date"></h2>
        $home_today
        <p id="ov-none">No events today</p>
      </section>
      $trip_signin_banner
      $home_flight_summary
    </div>
    <div class="home-column">
      <div class="shortcuts-title"><span>Shortcuts to</span></div>
      <a class="home-card shortcut" href="$flight_root?view=saveddocs"><span>All saved docs</span><span class="val">$saved_docs_count</span></a>
      <a class="home-card shortcut" href="$flight_root?view=allcommands"><span>HI commands</span></a>
      <details class="home-card shortcut" data-shortcut="websites"><summary><span>Websites</span><svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
        <a class="home-row" href="https://dispatch.simbrief.com/" target="_blank" rel="noopener"><span>SimBrief</span><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></a>
        <a class="home-row" href="https://my.vatsim.net/" target="_blank" rel="noopener"><span>VATSIM</span><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></a>
        <a class="home-row" href="https://www.ivao.aero/" target="_blank" rel="noopener"><span>IVAO</span><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></a>
        <a class="home-row" href="https://www.flightaware.com/" target="_blank" rel="noopener"><span>FlightAware</span><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></a>
      </details>
      <details class="home-card shortcut" data-shortcut="planning"><summary><span>Flight planning</span><svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
        $request_data_button
        <button class="home-row" type="button" onclick="openStandaloneFlight()"><span>Create flight</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button class="home-row" type="button" onclick="showHomeView('import-simbrief')"><span>Import flight plan</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button class="home-row" type="button" onclick="showHomeView('load-sequence');showTab('pbs');"><span>Import or restore trip</span><span class="home-chevron" aria-hidden="true">›</span></button>
      </details>
      <details class="home-card shortcut" data-shortcut="tools"><summary><span>Tools</span><svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
        <a class="home-row" href="/schedule?tab=library"><span>Pairing library</span><span class="home-chevron" aria-hidden="true">›</span></a>
        <a class="home-row" href="/schedule?tab=layers"><span>Bid layers</span><span class="home-chevron" aria-hidden="true">›</span></a>
        <a class="home-row" href="/schedule?tab=network"><span>Network</span><span class="home-chevron" aria-hidden="true">›</span></a>
        <a class="home-row" href="/schedule?view=station-clocks"><span>Station clocks</span><span class="home-chevron" aria-hidden="true">›</span></a>
        <a class="home-row" href="/fleet"><span>Fleet</span><span class="home-chevron" aria-hidden="true">›</span></a>
      </details>
      <details class="home-card shortcut" data-shortcut="recent"><summary><span>Recent flights</span><span class="val">$recent_count</span><svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>
        <div id="archive-list">$rows</div>
        $clear_flights_link
      </details>
    </div>
  </main>
</div>

<div id="standalone-flight-view" class="sub-view">
  <div class="subview-topbar">
    <button class="back-link" type="button" onclick="showHomeView('home')">Back</button>
    <h1>Create flight</h1>
  </div>
  <form class="panel" id="standalone-flight-form" onsubmit="submitManualEntry(event)">
    <div class="standalone-fields">
      <div><label for="manual-orig">Departure</label>
      <input id="manual-orig" type="text" name="origin" required maxlength="4" placeholder="PHX or KPHX" autocapitalize="characters"></div>
      <div><label for="manual-dest">Arrival</label>
      <input id="manual-dest" type="text" name="destination" required maxlength="4" placeholder="LAX or KLAX" autocapitalize="characters"></div>
      <div><label for="manual-fltnum">Flight number</label>
      <input id="manual-fltnum" type="text" name="flight_number" required maxlength="5" placeholder="123"></div>
      <div><label for="manual-airline">Airline (optional)</label>
      <input id="manual-airline" type="text" name="airline" maxlength="3" placeholder="ICAO or IATA" autocapitalize="characters"></div>
      <div><label for="manual-date">Departure date</label>
      <input id="manual-date" name="dep_date" type="date" required></div>
      <div><label for="manual-time">Local departure time (optional)</label>
      <input id="manual-time" name="sched_out" type="time"></div>
      <div><label for="manual-type">Aircraft type</label>
      <input id="manual-type" type="text" name="fleet_type" required maxlength="4" placeholder="MD11" autocapitalize="characters"></div>
      <div><label for="manual-tail">Registration (optional)</label>
      <input id="manual-tail" type="text" name="tail_number" maxlength="12" placeholder="N123AB" autocapitalize="characters"></div>
    </div>
    <label for="manual-route">Route (optional)</label>
    <input id="manual-route" type="text" name="route" maxlength="1024" placeholder="DCT or airway and waypoint sequence" autocapitalize="characters">
    <p style="font-size:13px;color:var(--label);">Save the flight now. Open dispatch to generate a flight plan with the details you entered.</p>
    <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:14px;">
      <button type="submit" value="release">Save and open dispatch</button>
      <button type="submit" value="overview">Save and open flight</button>
    </div>
    <div id="manual-msg" class="msg" role="status"></div>
  </form>
</div>

<div id="load-sequence-view" class="sub-view">
  <div class="subview-topbar">
    <button class="back-link" onclick="showHomeView('home')">Back</button>
    <h1>Load New Sequence</h1>
  </div>
  <div class="tabs">
    <button class="tab-btn active" id="tab-pbs-btn" onclick="showTab('pbs')">Import PBS</button>
    <button class="tab-btn" id="tab-generate-btn" onclick="showTab('generate')">Generate</button>
  </div>

  <div id="tab-pbs" class="tab-panel active">
    <label for="pbs-file">Import from file</label>
    <input type="file" id="pbs-file" accept=".txt,text/plain" onchange="loadPbsFile(event)">
    <details style="margin-top:12px;"><summary>Or paste pairing text</summary>
      <label for="pbs-text">PBS export text</label>
      <textarea id="pbs-text" rows="8" style="width:100%;" placeholder="Paste your pairing export here"></textarea>
      <button onclick="importPbs(document.getElementById('pbs-text').value)">Import pasted pairings</button>
    </details>
    <p>Import replaces the current pairing list. Use Restore below to add a trip.</p>
    <div id="import-msg" class="msg" role="status"></div>

    <label for="pbs-restore" style="margin-top:18px;display:block;">Restore a trip (adds, doesn't replace)</label>
    <input type="file" id="pbs-restore" accept=".txt,text/plain" onchange="loadRestoreFile(event)">
    <div id="restore-msg" class="msg"></div>

    <h1 style="margin-top:28px;">Sequences <button class="clear-all-link" onclick="clearAllSequences()">Clear All</button></h1>
    <div id="seq-list"><p class="empty">No sequences imported yet.</p></div>
    <div id="seq-open-msg" class="msg"></div>
  </div>

  <div id="tab-generate" class="tab-panel">
    <div class="panel">
      <div style="font-size:13px;color:var(--label);margin-bottom:4px;">Searches the selected operator’s schedule for trips starting and ending at your base.</div>
      <label for="gen-operator">Operator and fleet</label>
      <select id="gen-operator">
        <option value="NAC">NAC · 320</option>
        <option value="CARGO">Northern Air Cargo · B756</option>
      </select>
      <label for="gen-base">Base</label>
      <input id="gen-base" type="text" placeholder="e.g. PHX">
      <label for="gen-days">Trip Length (days)</label>
      <input id="gen-days" type="text" value="4">
      <br><button onclick="submitGeneratePairing()">Generate</button>
      <div id="generate-msg" class="msg"></div>
      <div id="generate-candidates" style="margin-top:12px;"></div>
    </div>
  </div>
</div>

<div id="pick-leg-view" class="sub-view">
  <div class="subview-topbar">
    <button class="back-link" onclick="showHomeView('load-sequence')">Back</button>
    <h1>Pick a Leg</h1>
  </div>
  <div id="pick-leg-summary" style="font-size:13px;color:var(--label);margin-bottom:10px;max-width:640px;"></div>
  <div id="pick-leg-list" style="max-width:640px;"></div>
  <div id="pick-leg-msg" class="msg"></div>
</div>

<div id="import-simbrief-view" class="sub-view">
  <div class="subview-topbar">
    <button class="back-link" onclick="showHomeView('home')">Back</button>
    <h1>Import from SimBrief</h1>
  </div>
  <div class="panel">
    <div style="font-size:13px;color:var(--label);margin-bottom:4px;">Loads whatever OFP is currently on this SimBrief account right now — for dispatching the flight you're on today, not for browsing a schedule.</div>
    <label for="sb-user">SimBrief Username</label>
    <input id="sb-user" type="text" placeholder="Your SimBrief username">
    <br><button onclick="loadFromSimbrief()">Load Current Flight</button>
    <div id="sb-msg" class="msg"></div>
  </div>
</div>

<nav class="tabbar" aria-label="Primary">
  <button class="navtab active" id="tab-overview" onclick="showHomeView('home')">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0z"/><path d="M9 10l2 2 4-4"/></svg>
    <span>Overview</span>
  </button>
  <button class="navtab" id="tab-schedule" onclick="window.location.href='/schedule'">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16.5" rx="3"/><path d="M3 7.2h18" stroke-width="4"/><path d="M7.5 12.6h.01M12 12.6h.01M16.5 12.6h.01M7.5 16.6h.01M12 16.6h.01M16.5 16.6h.01"/></svg>
    <span>Schedule</span>
  </button>
  <button class="navtab" id="tab-messages" onclick="homeNavTab('messages')">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2h-8l-4 4v-4H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M7.5 8h9M7.5 12h6"/></svg>
    <span>Messages</span>
    $messages_badge
  </button>
  <button class="navtab" id="tab-docs" onclick="window.location.href='/docs'">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/><path d="M9.5 13h5M9.5 16h5"/></svg>
    <span>Docs</span>
  </button>
  <button class="navtab" id="tab-more" onclick="homeNavTab('more')">
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>
    <span>More</span>
  </button>
</nav>

<script>
const SERVER_SIMBRIEF_USER = "$default_simbrief_user";
const CURRENT_LEG_ID = "$current_leg_id";
// Home is itself the Overview-equivalent root when no leg is loaded, so
// its tabbar's Messages/Docs/More jump into the current leg's own page
// when one exists (mirrors FOS_TEMPLATE's navTab()) — those views have
// nothing to show without a real leg, so the buttons are server-rendered
// disabled in that case rather than silently no-op-ing here.
function homeNavTab(view){
  if(view === 'more' && !CURRENT_LEG_ID){ window.location.href = '/more'; return; }
  if(!CURRENT_LEG_ID){ window.location.href = '/schedule?view=' + view; return; }
  window.location.href = '/fos/' + CURRENT_LEG_ID + '?view=' + view;
}
// Company documents need acknowledging whether or not a leg is loaded, so
// Home carries the same lock (FOS_TEMPLATE renders its own copy). There is
// no exempt view here — Docs is a page of its own, and the button goes to
// it, so the lock always has an exit.
function _positionDocLock(){
  const el = document.getElementById('doc-lock');
  if(!el || el.hidden) return;
  const topbar = document.querySelector('.view.active .topbar') || document.querySelector('.topbar');
  const tabbar = document.querySelector('.tabbar');
  el.style.top = Math.max(0, topbar ? topbar.getBoundingClientRect().bottom : 0) + 'px';
  el.style.bottom = (tabbar ? tabbar.getBoundingClientRect().height : 0) + 'px';
}
(function(){
  const n = parseInt("$unacked_docs", 10) || 0;
  if(!n) return;
  const el = document.getElementById('doc-lock');
  if(!el) return;
  document.getElementById('doc-lock-body').textContent =
    n + ' company document' + (n === 1 ? '' : 's') + ' need' + (n === 1 ? 's' : '') +
    ' your acknowledgement before you can use the app.';
  el.hidden = false;
  _positionDocLock();
  window.addEventListener('resize', _positionDocLock);
  window.addEventListener('scroll', _positionDocLock, {passive: true});
})();
// Which root the pilot opened a sequence from; its back arrow returns there.
sessionStorage.setItem('cci_root', '/');
(function(){
  const now = new Date();
  const iso = now.getFullYear() + '-' + String(now.getMonth() + 1).padStart(2, '0') + '-' + String(now.getDate()).padStart(2, '0');
  document.getElementById('ov-date').textContent = now.toLocaleDateString('en-US', {weekday:'short', month:'short', day:'numeric'});
  const today = document.querySelector('.ov-day[data-date="' + iso + '"]');
  if(today) today.hidden = false;
  document.getElementById('ov-none').hidden = !!today;
  // Shortcut groups stay the way the pilot left them.
  document.querySelectorAll('details[data-shortcut]').forEach(group => {
    const key = 'cci_shortcut_' + group.dataset.shortcut;
    group.open = localStorage.getItem(key) === '1';
    group.addEventListener('toggle', () => localStorage.setItem(key, group.open ? '1' : '0'));
  });
})();
document.querySelectorAll('[data-ov-leg]').forEach(row => row.onclick = async () => {
  const trip = row.closest('[data-seq]');
  row.setAttribute('aria-busy', 'true');
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(trip.dataset.seq) + '/generate', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({duty_day:Number(row.dataset.day), leg_index:Number(row.dataset.ovLeg), position:trip.dataset.position}),
    });
    const data = await r.json();
    if(!r.ok) throw new Error(data.error || 'Could not open flight');
    window.location.href = data.fos_url;
  } catch(e) { alert(e.message || e); }
  finally { row.removeAttribute('aria-busy'); }
});
function showHomeView(view){
  document.getElementById('home-view').classList.toggle('active', view==='home');
  document.getElementById('standalone-flight-view').classList.toggle('active', view==='standalone-flight');
  document.getElementById('load-sequence-view').classList.toggle('active', view==='load-sequence');
  document.getElementById('import-simbrief-view').classList.toggle('active', view==='import-simbrief');
  document.getElementById('pick-leg-view').classList.toggle('active', view==='pick-leg');
  document.getElementById('tab-overview').classList.toggle('active', view==='home');
}
function showTab(tab){
  document.getElementById('tab-pbs').classList.toggle('active', tab==='pbs');
  document.getElementById('tab-generate').classList.toggle('active', tab==='generate');
  document.getElementById('tab-pbs-btn').classList.toggle('active', tab==='pbs');
  document.getElementById('tab-generate-btn').classList.toggle('active', tab==='generate');
}

function loadArchive(){
  fetch('/archive').then(r=>r.json()).then(rows=>{
    document.getElementById('archive-list').innerHTML = rows.map(r =>
      `<a class="arow" href="/fos/${r.id}">${r.flight_number||''} ${r.origin||''}→${r.destination||''} <span>${r.dep_date||''}</span></a>`
    ).join('') || '<p class="empty">No legs generated yet.</p>';
  });
}

function loadPbsFile(e){
  const file = e.target.files[0];
  if(!file) return;
  const el = document.getElementById('import-msg');
  const reader = new FileReader();
  reader.onload = () => importPbs(reader.result);
  reader.onerror = () => {
    el.textContent = 'Could not read that file.';
    el.style.color = 'var(--red)';
  };
  reader.readAsText(file);
}
// Same picker, opposite intent: /import-pbs swaps the whole bid pack,
// this puts one trip back beside whatever is already there.
function loadRestoreFile(e){
  const file = e.target.files[0];
  if(!file) return;
  const el = document.getElementById('restore-msg');
  const reader = new FileReader();
  reader.onload = () => {
    fetch('/pbs/sequences/restore', {method:'POST', headers:{'Content-Type':'text/plain'}, body: reader.result})
      .then(r => r.json().then(data => ({ok:r.ok, data})))
      .then(({ok, data}) => {
        if(!ok){ el.textContent = data.error || 'Restore failed'; el.style.color = 'var(--red)'; return; }
        el.textContent = 'Restored SEQ ' + data.restored.join(', ') + ' (' + data.legs + ' legs).';
        el.style.color = 'var(--green)';
        loadSequences();
      })
      .catch(err => { el.textContent = 'Request failed: ' + err; el.style.color = 'var(--red)'; });
  };
  reader.onerror = () => { el.textContent = 'Could not read that file.'; el.style.color = 'var(--red)'; };
  reader.readAsText(file);
}

function importPbs(text){
  const el = document.getElementById('import-msg');
  if(!text || !text.trim()){ el.textContent = 'That file was empty.'; el.style.color = 'var(--red)'; return; }
  fetch('/import-pbs', {method:'POST', headers:{'Content-Type':'text/plain'}, body: text})
    .then(r => r.json().then(data => ({ok:r.ok, data})))
    .then(({ok, data}) => {
      if(!ok){ el.textContent = data.error || 'Import failed'; el.style.color = 'var(--red)'; return; }
      el.textContent = `Imported ${data.sequences_parsed} sequence(s), ${data.legs_parsed} legs.`;
      el.style.color = 'var(--green)';
      loadSequences();
    })
    .catch(e=>{ el.textContent = 'Request failed: ' + e; el.style.color = 'var(--red)'; });
}

// Inline SVG rather than literal star/cross/triangle characters. A glyph
// renders in the system font — it ignores currentColor, so it cannot
// follow the theme, and it sits on a different baseline from the text
// beside it.
const ACTIVE_DOT_SVG = '<svg viewBox="0 0 24 24" fill="currentColor" style="width:9px;height:9px;vertical-align:1px;color:var(--green);"><circle cx="12" cy="12" r="7"/></svg>';
function _escHtml(v){ return String(v == null ? '' : v).replace(/[&<>"']/g, function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
const STAR_ICON_SVG = '<svg viewBox="0 0 24 24" fill="currentColor" style="width:14px;height:14px;vertical-align:-2px;"><path d="M12 2.6l2.9 5.9 6.5.9-4.7 4.6 1.1 6.5-5.8-3.1-5.8 3.1 1.1-6.5L2.6 9.4l6.5-.9z"/></svg>';
const X_ICON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" style="width:11px;height:11px;"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const CHEVRON_UP_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="width:11px;height:11px;"><path d="M6 15l6-6 6 6"/></svg>';
const CHEVRON_DOWN_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="width:11px;height:11px;"><path d="M6 9l6 6 6-6"/></svg>';
const TRASH_ICON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2m3 0-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/></svg>';
function loadSequences(){
  fetch('/pbs/sequences').then(r=>r.json()).then(seqs=>{
    const list = document.getElementById('seq-list');
    list.innerHTML = seqs.map(s => `<div class="arow">
      <a class="arow-link" href="#" onclick="openSequence('${s.seq}');return false;">SEQ ${s.seq} — ${(s.routing||[]).join('-')} <span>${s.days} day(s)</span></a>
      <button class="arow-del" title="Delete this sequence" onclick="deleteSequence('${s.seq}')">${TRASH_ICON_SVG}</button>
    </div>`).join('') || '<p class="empty">No sequences imported yet.</p>';
  });
}
function deleteSequence(seq){
  if(!confirm('Delete SEQ ' + seq + '? This cannot be undone.')) return;
  fetch('/pbs/sequences/' + encodeURIComponent(seq), {method:'DELETE'}).then(loadSequences);
}
function clearAllSequences(){
  if(!confirm('Delete every imported sequence? This cannot be undone.')) return;
  fetch('/pbs/sequences', {method:'DELETE'}).then(loadSequences);
}
function deleteLeg(id){
  if(!confirm('Delete this flight? This cannot be undone.')) return;
  fetch('/fos/' + id, {method:'DELETE'}).then(() => window.location.reload());
}
async function clearAllFlights(){
  if(!confirm('Clear Recent Flights? Uncompleted flight records will be deleted. Completed flights stay in HI117 history.')) return;
  try {
    const response = await fetch('/archive', {method:'DELETE'});
    const data = await response.json();
    if(!response.ok) throw new Error(data.error || 'Could not clear recent flights');
    window.location.reload();
  } catch(error){ alert(error.message); }
}

// Day cards label themselves by CALENDAR day, off each leg's own "da"
// ("duty/calendar"), because a long layover can swallow a calendar day
// that never gets a duty number. FOS_TEMPLATE has its own copy: the two
// templates are separate documents and share no scope, so a function
// defined in one is simply absent in the other.
function _dayCalendarNumber(day){
  const leg = (day.legs || [])[0];
  const da = leg && leg.da;
  if(da && da.indexOf('/') !== -1){
    const n = parseInt(da.split('/')[1], 10);
    if(!isNaN(n)) return n;
  }
  return day.duty_day;
}

async function openSequence(seq){
  const el = document.getElementById('seq-open-msg');
  el.textContent = 'Opening…';
  el.style.color = '';
  try {
    const seqR = await fetch('/pbs/sequences/' + seq);
    const seqData = await seqR.json();
    if(!seqR.ok){ el.textContent = seqData.error || 'Sequence not found'; el.style.color = 'var(--red)'; return; }
    el.textContent = '';
    renderLegPicker(seqData);
    showHomeView('pick-leg');
  } catch(e) {
    el.textContent = 'Request failed: ' + e;
    el.style.color = 'var(--red)';
  }
}

function renderLegPicker(seqData){
  const position = (seqData.positions && seqData.positions[0]) || '';
  const stations = [];
  (seqData.duty_days || []).forEach(day => (day.legs || []).forEach(leg => {
    if(!stations.length) stations.push(leg.origin);
    stations.push(leg.destination);
  }));
  document.getElementById('pick-leg-summary').textContent =
    'SEQ ' + seqData.seq + '  ·  ' + stations.join('-') +
    '  ·  ' + (seqData.positions || []).join('/');
  const list = document.getElementById('pick-leg-list');
  list.innerHTML = '';
  (seqData.duty_days || []).forEach(day => {
    const heading = document.createElement('div');
    heading.style.cssText = 'font-size:13px;font-weight:600;color:var(--blue-dark);margin:14px 0 6px;';
    heading.textContent = 'Day ' + _dayCalendarNumber(day) + ' — RPT ' + (day.report || '');
    list.appendChild(heading);
    (day.legs || []).forEach((leg, i) => {
      const row = document.createElement('a');
      row.className = 'arow';
      row.href = '#';
      // fleet_type_icao falls back to the raw PBS code when unmapped, so
      // it only ever differs from leg.equipment when it actually decoded
      // to something (e.g. "A319" for "19E") — showing both here means
      // you know the real aircraft type before picking a leg, not just
      // its internal sub-fleet code.
      const fleet = leg.fleet_type_icao
        ? ' · ' + leg.fleet_type_icao + (leg.equipment && leg.equipment !== leg.fleet_type_icao ? ' (' + leg.equipment + ')' : '')
        : '';
      row.innerHTML = (leg.flight_number || '—') + ' ' + (leg.origin || '') + '→' + (leg.destination || '') + fleet +
        ' <span>' + (leg.dep_local || '') + '/' + (leg.arr_local || '') + '</span>';
      row.onclick = (e) => { e.preventDefault(); generateFromSequence(seqData.seq, day.duty_day, i, position); };
      list.appendChild(row);
    });
  });
  if(!list.children.length){
    list.innerHTML = '<p class="empty">No duty days on this sequence.</p>';
  }
}

async function generateFromSequence(seq, dutyDay, legIndex, position){
  const el = document.getElementById('pick-leg-msg');
  el.textContent = 'Starting…';
  el.style.color = '';
  try {
    const genR = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/generate', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({duty_day: dutyDay, leg_index: legIndex, position: position}),
    });
    const genData = await genR.json();
    if(!genR.ok){ el.textContent = genData.error || 'Generate failed'; el.style.color = 'var(--red)'; return; }
    window.location.href = genData.fos_url + '?view=release';
  } catch(e) {
    el.textContent = 'Request failed: ' + e;
    el.style.color = 'var(--red)';
  }
}

function openStandaloneFlight(){
  showHomeView('standalone-flight');
  const date = document.getElementById('manual-date');
  if(!date.value){
    const now = new Date();
    date.value = [now.getFullYear(), now.getMonth() + 1, now.getDate()]
      .map(part => String(part).padStart(2, '0')).join('-');
  }
}

async function submitManualEntry(event){
  event.preventDefault();
  const form = event.currentTarget;
  const dispatch = event.submitter?.value !== 'overview';
  const buttons = form.querySelectorAll('button[type="submit"]');
  const el = document.getElementById('manual-msg');
  buttons.forEach(button => button.disabled = true);
  el.textContent = 'Saving flight…';
  el.style.color = '';
  try {
    const response = await fetch('/flights/standalone', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify(Object.fromEntries(new FormData(form))),
    });
    const data = await response.json();
    if(!response.ok) throw new Error(data.error || 'Could not save this flight.');
    window.location.assign(data.fos_url + (dispatch ? '?view=release' : ''));
  } catch(error) {
    el.textContent = error.message || 'Could not save this flight.';
    el.style.color = 'var(--red)';
    buttons.forEach(button => button.disabled = false);
  }
}

async function submitGeneratePairing(){
  const el = document.getElementById('generate-msg');
  const list = document.getElementById('generate-candidates');
  list.innerHTML = '';
  const base = document.getElementById('gen-base').value.trim().toUpperCase();
  const days = parseInt(document.getElementById('gen-days').value, 10);
  if(!base){ el.textContent = 'Enter a base station.'; el.style.color = 'var(--red)'; return; }
  if(!days || days < 1){ el.textContent = 'Trip length must be a positive number of days.'; el.style.color = 'var(--red)'; return; }
  el.textContent = 'Searching…';
  el.style.color = '';
  try {
    const r = await fetch('/pairings/generate', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({base, days, operator: document.getElementById('gen-operator').value}),
    });
    const data = await r.json();
    if(!r.ok){ el.textContent = data.error || 'Generate failed'; el.style.color = 'var(--red)'; return; }
    if(!data.candidates.length){
      el.textContent = 'No legal pairings found for that base/trip length.';
      el.style.color = 'var(--red)';
      return;
    }
    el.textContent = `Found ${data.candidates.length} candidate(s).`;
    el.style.color = 'var(--green)';
    list.innerHTML = data.candidates.map((c, i) => `<div class="arow" style="flex-direction:column;align-items:stretch;">
      <div style="display:flex;justify-content:space-between;font-size:13.5px;color:var(--value);">
        <span>${c.routing.join('-')}</span><span>${c.block.toFixed(2)}h block</span>
      </div>
      <div style="display:flex;justify-content:space-between;font-size:12px;color:var(--label);margin-top:2px;">
        <span>${c.legs_per_day.join('-')} legs/day</span><span>${c.dacv.toFixed(2)}h/day</span>
      </div>
      <button onclick="acceptGeneratedPairing('${base}', ${i})" style="margin-top:8px;">Accept</button>
    </div>`).join('');
    window._genCandidates = data.candidates;
    window._genNetwork = {operator: data.operator, revision: data.revision};
  } catch(e) {
    el.textContent = 'Request failed: ' + e;
    el.style.color = 'var(--red)';
  }
}

async function acceptGeneratedPairing(base, i){
  const el = document.getElementById('generate-msg');
  const chain = (window._genCandidates || [])[i] && window._genCandidates[i].chain;
  if(!chain){ el.textContent = 'That candidate is no longer available — generate again.'; el.style.color = 'var(--red)'; return; }
  el.textContent = 'Accepting…';
  el.style.color = '';
  try {
    const r = await fetch('/pairings/accept', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({base, chain, ...window._genNetwork}),
    });
    const data = await r.json();
    if(!r.ok){ el.textContent = data.error || 'Accept failed'; el.style.color = 'var(--red)'; return; }
    document.getElementById('generate-candidates').innerHTML = '';
    el.textContent = '';
    showTab('pbs');
    loadSequences();
    openSequence(data.seq);
  } catch(e) {
    el.textContent = 'Request failed: ' + e;
    el.style.color = 'var(--red)';
  }
}

function loadFromSimbrief(){
  const el = document.getElementById('sb-msg');
  const user = document.getElementById('sb-user').value.trim();
  if(!user){ el.textContent = 'Enter a SimBrief username first.'; el.style.color = 'var(--red)'; return; }
  localStorage.setItem('fos_simbrief_user', user);
  fetch('/settings/simbrief-user', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({simbrief_user: user})});
  el.textContent = 'Loading current flight…';
  el.style.color = '';
  fetch('/generate', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({simbrief_user: user})})
    .then(r => r.json().then(data => ({ok:r.ok, data})))
    .then(({ok, data}) => {
      if(!ok){ el.textContent = data.error || 'Load failed'; el.style.color = 'var(--red)'; return; }
      window.location.href = data.fos_url + '?view=confirm';
    })
    .catch(e=>{ el.textContent = 'Request failed: ' + e; el.style.color = 'var(--red)'; });
}

// Current Flight / Request New Data are rendered server-side now (see
// render_launcher_html / current_user.current_leg_id) instead of a client
// fetch('/archive') + localStorage lookup — the server already knows which
// pilot is asking, so it can just say whether there's something to resume.

(function(){
  const saved = localStorage.getItem('fos_simbrief_user') || SERVER_SIMBRIEF_USER;
  if(saved) document.getElementById('sb-user').value = saved;
})();

// Deep link from Schedule's empty-state ("Load New Sequence" / "Generate
// a Pairing" now live there, not as Home tiles — see /schedule) straight
// into this page's own existing load-sequence sub-view/tab, unchanged.
(function(){
  const open = new URLSearchParams(window.location.search).get('open');
  if(open === 'load-sequence'){ showHomeView('load-sequence'); }
  else if(open === 'generate'){ showHomeView('load-sequence'); showTab('generate'); }
})();

loadSequences();
</script>
</body></html>"""


FOS_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<script>(function(){var t=localStorage.getItem('fos_theme');if(t==='light'||t==='dark')document.documentElement.setAttribute('data-theme',t);})();</script>
<!-- No viewport-fit=cover. That is what makes the layout viewport span
     the WHOLE screen, status bar included, and it is the actual reason
     content sat under the frosted bar — the status-bar style only
     decides how iOS paints over whatever is up there. Without it the
     web view is laid out inside the safe area, so nothing is beneath
     the bar to blur. It also means env(safe-area-inset-*) reports 0,
     which every use here already handles by adding it to something. -->
<meta name="viewport" content="width=device-width, initial-scale=1.0, maximum-scale=1.0, user-scalable=no">
<script>/* no pinch or double-tap zoom (iOS ignores user-scalable) */document.addEventListener("gesturestart",function(e){e.preventDefault()},{passive:false});document.addEventListener("touchmove",function(e){if(e.touches.length>1)e.preventDefault()},{passive:false});</script><style>html,body{touch-action:pan-x pan-y}</style>
<!-- ONE tag, no media attribute, and it is never removed or replaced —
     only its content is rewritten. iOS samples theme-color when a
     home-screen app launches; a tag that script deletes and recreates
     can leave it with no colour at all, at which point it falls back to
     its own material and the status bar reads as frosted rather than a
     flat colour matching the app. -->
<meta name="theme-color" id="theme-color-tag" content="#ffffff">
<script>
// theme-color has to follow the theme the app is ACTUALLY showing. The two
// media-keyed tags above only track the OS, and this app has its own
// Light/Auto/Dark override — so with the OS light and the app set to dark,
// iOS painted the light grouped background over a black page, and vice versa.
// Resolving it here to a single tag removes that whole class of mismatch.
function _syncThemeColor(){
  var t = localStorage.getItem('fos_theme');
  var dark = (t === 'dark') || (t !== 'light' &&
    window.matchMedia && window.matchMedia('(prefers-color-scheme: dark)').matches);
  var m = document.getElementById('theme-color-tag');
  if (m) m.setAttribute('content', dark ? '#1c1c1e' : '#ffffff');
}
_syncThemeColor();
if (window.matchMedia) {
  try { window.matchMedia('(prefers-color-scheme: dark)')
          .addEventListener('change', _syncThemeColor); } catch (e) {}
}
</script>

<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<!-- NOT black-translucent. That asks iOS to draw its status bar OVER the
     page, which is what put a frosted band across the top of every
     screen. "default" makes iOS reserve the space instead, so the app
     starts below the bar and nothing is drawn on top of it. Paired with
     --status-bar-min below, which drops to 0 because there is no longer
     an overlay to sit clear of. -->
<meta name="apple-mobile-web-app-status-bar-style" content="default">
<meta name="apple-mobile-web-app-title" content="MobileCCI">
<script>
// How much of the top of the window iOS is covering, which is NOT the same
// as env(safe-area-inset-top).
//
// An iPad has no notch, so that inset is 0 — including in landscape, and
// including when the app is installed to the home screen. But
// apple-mobile-web-app-status-bar-style=black-translucent means iOS still
// draws its translucent status bar OVER the page there. Trusting env()
// alone is why the acknowledgement banner kept ending up underneath it: the
// padding computed to 11px against a ~24pt overlay.
//
// So: take the inset when there is one (a notched phone reports 44-59), and
// otherwise reserve a status bar's worth, but only in standalone — in a
// normal browser tab nothing is overlaid and reserving space would just
// waste it. Every top offset in the stylesheet reads this one value.
(function(){
  var standalone = window.navigator.standalone === true ||
    (window.matchMedia && window.matchMedia('(display-mode: standalone)').matches);
  var root = document.documentElement;
  // Reserved again, and this time not on a theory about which meta tag
  // controls the overlay. Observed behaviour on iOS 26 is that a
  // home-screen web app's content sits under the status bar regardless of
  // apple-mobile-web-app-status-bar-style or viewport-fit, so the only
  // reliable fix is for the page to keep its own content out of that band.
  // .topbar's padding absorbs it, which leaves the strip painted in
  // .topbar's own flat background — the solid colour-matched bar other PWAs
  // show, rather than the system blurring our content through it.
  root.style.setProperty('--status-bar-min', standalone ? '24px' : '0px');
  root.style.setProperty('--status-bar',
    'max(env(safe-area-inset-top), var(--status-bar-min, 0px))');
})();
</script>
<link rel="manifest" href="/static/manifest.json">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<link rel="icon" href="/static/icon-192.png">
<script src="https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.min.js"></script>
<title>Flight $flight_designator \u2013 MobileCCI</title>
<style>
  :root{
    --navy:#1c1c1e; --blue:#0062e0; --blue-dark:#0062e0;
    --bg:#f2f2f7; --card:#fff; --border:#c6c6c8; --label:#8e8e93; --value:#1c1c1e;
    --red:#ff3b30; --green:#34c759; --inactive:#aeaeb2; --radius:10px;
    /* Reserved for explicitly requested non-Apple content. */
    --font-non-apple:Arial,sans-serif;
    /* iOS was falling all the way through to the generic monospace,
       which is Courier: ui-monospace is not honoured everywhere and a
       bare "Menlo" does not match on iOS. SFMono-Regular is the name
       Safari actually resolves, so it goes first among the real
       families and Courier stays what it should be — the last
       resort. */
    --mono: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas,
            "Liberation Mono", "Courier New", monospace;
    /* NAC's brand maroon, sampled from static/nac-bear.png. Distinct from
       --red, which is the UI ALERT red and has nothing to do with the
       livery -- keep the two apart. */
    --nac-red:#640019;
  }
  @media (prefers-color-scheme: dark){
    :root{
      /* Use Apple's brighter semantic tint on dark surfaces. */
      --navy:#2c2c2e;
      --bg:#000; --card:#1c1c1e; --border:#38383a; --label:#8e8e93; --value:#fff;
      --inactive:#636366; --blue:#0a84ff; --blue-dark:#0a84ff;
    }
    /* PDF pages are rendered bitmaps (real document ink), not styled
       content — inverting is a deliberate reading-comfort choice here,
       not a byproduct of the token swap above. hue-rotate after invert
       keeps a NOTAM's red/weather-map colors closer to their original
       hue instead of a flat color-swap. */
    .pdf-page{filter:invert(1) hue-rotate(180deg);}
  }
  :root[data-theme="dark"]{
    --navy:#2c2c2e; --bg:#000; --card:#1c1c1e; --border:#38383a; --label:#8e8e93; --value:#fff; --inactive:#636366; --blue:#0a84ff; --blue-dark:#0a84ff;
  }
  :root[data-theme="light"]{
    --navy:#1c1c1e; --bg:#f2f2f7; --card:#fff; --border:#c6c6c8; --label:#8e8e93; --value:#1c1c1e; --inactive:#aeaeb2; --blue:#0062e0; --blue-dark:#0062e0;
  }
  :root[data-theme="dark"] .pdf-page{filter:invert(1) hue-rotate(180deg);}
  :root[data-theme="light"] .pdf-page{filter:none;}
  *{box-sizing:border-box;}
  html,body{margin:0;padding:0;height:100%;overscroll-behavior:none;background:var(--bg);}
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;color:var(--value);-webkit-font-smoothing:antialiased;}
  .non-apple-ui{font-family:var(--font-non-apple);}
  #fleet-view,.fleet-modal,.fleet-lightbox{font-family:inherit;}
  button{font-family:inherit;}
  :focus-visible{outline:2px solid var(--blue-dark);outline-offset:2px;}
  @media (prefers-reduced-motion: reduce){ *{transition:none !important;animation:none !important;} }
  .app-shell{display:flex;flex-direction:column;min-height:100vh;min-height:100dvh;width:100%;padding-left:env(safe-area-inset-left);padding-right:env(safe-area-inset-right);}
  .main{flex:1;min-width:0;padding:14px 16px calc(72px + env(safe-area-inset-bottom));}
  /* Only .main scrolls (as in /avio): the page itself never moves, so
     iOS cannot drag or rubber-band the fixed tab bar with it. */
  html,body{overflow:hidden;}
  .app-shell{height:100vh;height:100dvh;min-height:0;}
  .main{min-height:0;overflow-y:auto;overscroll-behavior:contain;-webkit-overflow-scrolling:touch;}
  .tabbar{position:fixed;left:env(safe-area-inset-left);right:env(safe-area-inset-right);bottom:0;display:flex;justify-content:center;background:var(--card);border-top:none;padding:5px 0 calc(5px + env(safe-area-inset-bottom));z-index:20;}
  .navtab{flex:1;max-width:110px;display:flex;flex-direction:column;align-items:center;gap:3px;background:transparent;border:none;color:var(--label);cursor:pointer;padding:4px 2px;position:relative;}
  .navtab svg{width:26px;height:26px;stroke-width:2.3;}
  .navtab span{font-size:10px;font-weight:600;}
  .navtab.active{color:var(--blue-dark);}
  .navtab:disabled{opacity:.4;cursor:default;}
  .navtab .badge{position:absolute;top:0;left:50%;margin-left:6px;width:15px;height:15px;border-radius:50%;background:var(--red);color:#fff;font-size:9px;font-weight:700;display:flex;align-items:center;justify-content:center;}
  .flight-card{display:flex;align-items:stretch;padding:22px 20px 18px;gap:12px;}
  .flight-card .station{flex:1;display:flex;flex-direction:column;gap:4px;min-width:0;}
  .flight-card .station.dest{align-items:flex-end;text-align:right;}
  .flight-card .station-date{font-size:12px;color:var(--label);text-transform:uppercase;letter-spacing:.02em;}
  .flight-card .station-code{font-size:27px;font-weight:800;}
  .flight-card .est-time{font-size:18px;font-weight:700;color:var(--green);}
  .flight-card .est-time.late{color:var(--red);}
  .flight-card .sched-time{display:block;font-size:15px;color:var(--value);opacity:.72;}
  .flight-card .sched-time.superseded{text-decoration:line-through;}
  .flight-card .station-gate{font-size:17px;font-weight:700;color:var(--blue);margin-top:auto;padding-top:4px;}
  .flight-card-dur{flex:0 0 auto;align-self:center;display:flex;align-items:center;gap:4px;font-size:15px;font-weight:500;color:var(--value);opacity:.8;white-space:nowrap;padding:0 8px;}
  .flight-card-dur .dur-chevron{width:11px;height:11px;color:var(--inactive);flex:0 0 auto;}
  .pill-strip{display:flex;gap:8px;overflow-x:auto;padding:8px 0 12px;scrollbar-width:none;}
  .pill-strip::-webkit-scrollbar{display:none;}
  .leg-pill{flex:0 0 auto;font-family:inherit;font-size:13px;font-weight:400;padding:3px 9px;border-radius:20px;border:none;background:transparent;color:var(--value);cursor:pointer;white-space:nowrap;}
  .leg-pill.selected{background:var(--blue);color:#fff;font-weight:500;}
  .split{display:flex;gap:0;align-items:flex-start;}
  .split-left{flex:0 0 auto;width:340px;display:flex;flex-direction:column;gap:20px;min-width:0;}
  .split-right{flex:1;min-width:0;display:flex;flex-direction:column;gap:12px;margin-left:44px;}
  .panel-card{background:var(--card);border-radius:18px;overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.05);border:1px solid var(--border);}
  .panel-card-hdr{padding:16px 18px 13px;font-size:19px;font-weight:700;color:var(--value);background:var(--card);border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;}
  /* Fleet artwork is supplied at poster-like source dimensions. Constrain it
     here rather than relying on the files' intrinsic size; without these
     rules each thumbnail expands to a full-screen image and covers the row
     copy in production browsers. */
  .fleet-detail-link{display:flex;align-items:center;justify-content:center;gap:6px;width:calc(100% - 30px);margin:10px 15px 14px;padding:11px 14px;border:1px solid var(--blue);border-radius:9px;background:transparent;color:var(--blue-dark);font-size:14px;font-weight:600;text-align:center;cursor:pointer;}
  .fleet-controls{display:inline-flex;margin:4px 0 10px;padding:3px;border-radius:9px;background:var(--border);gap:2px;}
  .fleet-segment{min-width:72px;margin:0;padding:7px 14px;border:0;border-radius:7px;background:transparent;color:var(--label);font-size:13px;font-weight:700;cursor:pointer;}
  .fleet-segment.active{background:var(--card);color:var(--value);box-shadow:0 1px 3px rgba(0,0,0,.16);}
  .fleet-search{display:block;box-sizing:border-box;width:100%;height:42px;margin:0 0 12px;padding:9px 12px;border:1px solid var(--border);border-radius:10px;background:var(--card);color:var(--value);font:inherit;font-size:15px;}
  .fleet-empty{padding:22px 16px;color:var(--label);font-size:14px;text-align:center;}
  .fleet-entry{position:relative;display:flex;align-items:center;gap:13px;width:100%;min-height:78px;margin:0;padding:9px 42px 9px 12px;border:0;border-bottom:1px solid var(--border);border-radius:0;background:var(--card);color:var(--value);font:inherit;text-align:left;cursor:pointer;overflow:hidden;}
  .fleet-entry:last-child{border-bottom:0;}
  .fleet-entry:active{background:var(--bg);}
  .fleet-thumb{display:block;flex:0 0 104px;width:104px;height:58px;max-width:104px;max-height:58px;object-fit:contain;object-position:center;background:transparent;}
  .fleet-entry-copy{flex:1 1 auto;min-width:0;}
  .fleet-entry-title{font-size:15px;font-weight:700;line-height:1.25;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
  .fleet-entry-sub{margin-top:4px;color:var(--label);font-size:12.5px;line-height:1.25;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;}
  .fleet-entry-chevron{position:absolute;right:14px;width:15px;height:15px;color:var(--inactive);}
  .aircraft-hero{display:flex;align-items:center;gap:18px;padding:18px;background:var(--card);border:1px solid var(--border);border-radius:18px;overflow:hidden;}
  .aircraft-hero-image{display:flex;align-items:center;justify-content:center;flex:0 0 min(42%,300px);height:150px;min-width:0;border:0;border-radius:12px;background:transparent;overflow:hidden;cursor:zoom-in;padding:0;}
  .aircraft-hero-image img{display:block;width:100%;height:100%;max-width:100%;max-height:100%;object-fit:contain;}
  .aircraft-hero-copy{min-width:0;}
  .aircraft-hero-copy h2{margin:0 0 6px;color:var(--blue);font-size:24px;font-weight:800;}
  .aircraft-hero-copy p{margin:0;color:var(--blue-dark);font-size:14px;font-weight:700;line-height:1.4;}
  .aircraft-table-wrap{margin-top:12px;border:1px solid var(--border);border-radius:14px;background:var(--card);overflow-x:auto;-webkit-overflow-scrolling:touch;}
  .aircraft-table{width:100%;border-collapse:collapse;font-size:13px;font-variant-numeric:tabular-nums;}
  .aircraft-table th,.aircraft-table td{padding:11px 13px;border-right:1px solid var(--border);white-space:nowrap;text-align:left;}
  .aircraft-table th:last-child,.aircraft-table td:last-child{border-right:0;}
  .aircraft-table th{color:var(--label);font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.03em;border-bottom:1px solid var(--border);}
  .aircraft-table td{color:var(--value);font-weight:600;vertical-align:top;}
  .aircraft-notes{margin-top:12px;padding:13px 15px;border:1px solid var(--border);border-radius:12px;background:var(--card);font-size:14px;line-height:1.4;}
  .aircraft-notes .label{display:block;margin-bottom:4px;color:var(--label);font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.03em;}
  .fleet-type-summary{display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 0 10px;padding:11px 13px;border-radius:11px;background:var(--card);border:1px solid var(--border);}
  .fleet-type-summary strong{font-size:15px;}
  .fleet-type-summary span{color:var(--label);font-size:12.5px;}
  .fleet-type-back{flex:0 0 auto;border:0;background:transparent;color:var(--blue-dark);font:inherit;font-size:13px;font-weight:600;cursor:pointer;padding:4px;}
  .fleet-modal{position:fixed;inset:0;z-index:60;display:flex;align-items:center;justify-content:center;padding:20px;box-sizing:border-box;}
  .fleet-modal[hidden],.fleet-lightbox[hidden]{display:none;}
  .fleet-modal-scrim{position:absolute;inset:0;background:rgba(0,0,0,.42);backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);}
  .fleet-modal-sheet{position:relative;width:min(760px,100%);max-height:min(88vh,820px);overflow:auto;background:var(--bg);border:1px solid var(--border);border-radius:22px;box-shadow:0 20px 60px rgba(0,0,0,.34);padding:18px;box-sizing:border-box;}
  .fleet-modal-header{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px;}
  .fleet-modal-header h2{margin:0;font-size:19px;color:var(--value);}
  .fleet-modal-close{display:flex;align-items:center;justify-content:center;width:30px;height:30px;margin:0;padding:0;border:0;border-radius:50%;background:var(--border);color:var(--label);font-size:21px;line-height:1;cursor:pointer;}
  .aircraft-attributes-title{margin:18px 4px 9px;color:var(--blue);font-size:14px;font-weight:900;text-transform:uppercase;letter-spacing:.055em;}
  .aircraft-attributes{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:1px;overflow:hidden;border:1px solid var(--border);border-radius:14px;background:var(--border);}
  .aircraft-attribute-row{min-width:0;min-height:68px;padding:13px 15px;background:var(--card);font-size:14px;line-height:1.25;box-sizing:border-box;}
  .aircraft-attribute-row.wide{grid-column:1 / -1;}
  .aircraft-attribute-label{display:block;color:var(--blue);font-size:11px;font-weight:900;text-transform:uppercase;letter-spacing:.045em;}
  .aircraft-attribute-value{display:block;margin-top:6px;color:var(--blue-dark);font-size:16px;font-weight:800;font-variant-numeric:tabular-nums;overflow-wrap:anywhere;}
  .fleet-lightbox{position:fixed;inset:0;z-index:70;display:flex;align-items:center;justify-content:center;background:rgba(0,0,0,.88);padding:24px;box-sizing:border-box;cursor:zoom-out;}
  .fleet-lightbox img{display:block;max-width:96vw;max-height:90vh;object-fit:contain;}
  .fleet-lightbox-close{position:absolute;top:calc(env(safe-area-inset-top) + 16px);right:calc(env(safe-area-inset-right) + 16px);width:38px;height:38px;border:0;border-radius:50%;background:rgba(255,255,255,.18);color:#fff;font-size:27px;line-height:1;cursor:pointer;}
  body.fleet-modal-open{overflow:hidden;}
  @media (max-width: 560px){
    .fleet-entry{min-height:70px;padding-left:9px;gap:10px;}
    .fleet-thumb{flex-basis:82px;width:82px;height:50px;max-width:82px;max-height:50px;}
    .aircraft-hero{display:block;padding:12px;}
    .aircraft-hero-image{width:100%;height:128px;margin-bottom:13px;}
    .aircraft-hero-copy h2{font-size:19px;}
    .fleet-modal{align-items:flex-end;padding:0;}
    .fleet-modal-sheet{width:100%;max-height:90vh;border-radius:22px 22px 0 0;border-bottom:0;padding:16px 14px calc(18px + env(safe-area-inset-bottom));}
    .aircraft-hero-copy h2{font-size:21px;}
    .aircraft-attributes-title{font-size:12px;}
    .aircraft-attribute-row{min-height:63px;padding:11px 12px;}
    .aircraft-attribute-value{font-size:14px;}
  }
  .lead-icon{width:19px;height:19px;color:var(--label);flex:0 0 auto;}
  .mot-row{padding:14px 17px;display:flex;justify-content:space-between;align-items:center;}
  .mot-time{font-size:18px;font-weight:500;}
  /* Overview cards as on the mobileCCI reference: soft shadow instead of an
     outline, inset dividers, medium-weight rows under bold headers. */
  #overview-view .panel-card,#overview-view .stat-row{border:none;box-shadow:0 1px 4px rgba(0,0,0,.10),0 0 0 .5px rgba(0,0,0,.05);}
  #overview-view .panel-card-hdr{border-bottom:none;position:relative;}
  #overview-view .panel-card-hdr::after{content:'';position:absolute;left:0;right:0;bottom:0;height:1px;background:var(--border);}
  #overview-view .doc-row:not(:last-child)::after{left:0;right:0;}
  #overview-view .mot-scorecard{border-top:none;}
  #ov-docs-card .doc-row .code{font-weight:500;}
  #ov-docs-card .ov-fav-row .code{font-weight:700;}
  .ov-more-dots{color:var(--blue);font-size:15px;letter-spacing:1px;}
  .mot-scorecard{padding:12px 17px;border-top:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;color:var(--inactive);}
  .mot-scorecard .code{font-weight:700;font-size:15px;color:var(--value);}
  .mot-scorecard .desc{font-size:15px;color:var(--value);}
  .mot-scorecard .back-link{color:var(--blue);font-weight:500;}
  .actual-time-form{max-width:660px;padding:20px 17px;}
  .actual-time-form label{display:block;font-size:12px;font-weight:600;color:var(--label);}
  .actual-time-form input{display:block;box-sizing:border-box;width:100%;height:46px;margin-top:6px;padding:10px 12px;border:1px solid var(--border);border-radius:9px;background:var(--bg);color:var(--value);font:inherit;font-size:17px;}
  .actual-time-form button{min-height:44px;padding:10px 16px;border:0;border-radius:9px;font:inherit;cursor:pointer;}
  .actual-time-form button[type=submit]{background:var(--blue);color:white;font-weight:600;margin-right:12px;}
  .actual-time-form button:disabled{opacity:.55;cursor:wait;}
  .actual-time-form [role=status]{font-size:14px;color:var(--value);}
  .mot-view{font-size:15px;font-weight:600;color:var(--inactive);}
  .stat-row{background:var(--card);border-radius:18px;border:1px solid var(--border);overflow:hidden;}
  .stat-hdr{display:flex;justify-content:space-between;align-items:center;padding:15px 16px;cursor:pointer;font-size:17px;font-weight:700;background:none;border:none;width:100%;text-align:left;color:var(--value);}
  .stat-hdr .val{color:var(--label);font-weight:500;display:flex;align-items:center;gap:6px;font-size:17px;}
  .stat-hdr svg{width:15px;height:15px;color:var(--inactive);transition:transform .15s ease;}
  .stat-row.open .stat-hdr svg{transform:rotate(180deg);}
  .stat-body{display:none;border-top:1px solid var(--border);}
  .stat-row.open .stat-body{display:block;}
  .stat-detail-row{position:relative;display:flex;justify-content:space-between;padding:11px 15px;font-size:14.5px;}
  .stat-detail-row:not(:last-child)::after{content:'';position:absolute;left:15px;right:15px;bottom:0;height:1px;background:var(--border);}
  .stat-detail-row:last-child{border-bottom:none;}
  .stat-detail-row .lbl{color:var(--label);}
  .stat-detail-row .val{font-weight:600;font-variant-numeric:tabular-nums;}
  .weight-grid{display:grid;grid-template-columns:repeat(2,1fr);gap:8px;}
  .weight-grid>div{display:flex;flex-direction:column;align-items:center;gap:2px;background:var(--bg);border-radius:8px;padding:7px 4px;}
  .weight-grid .wg-lbl{font-size:10.5px;color:var(--label);text-transform:uppercase;letter-spacing:.03em;}
  .weight-grid .wg-val{font-size:13.5px;font-weight:700;color:var(--value);font-variant-numeric:tabular-nums;}
  .topbar{display:flex;flex-wrap:wrap;align-items:center;margin-bottom:10px;position:sticky;top:var(--ack-h,0px);z-index:10;background:var(--bg);padding-top:calc(var(--safe-top, var(--status-bar, 0px)) + var(--topbar-lead, 14px));margin-top:-14px;margin-left:-16px;margin-right:-16px;padding-left:16px;padding-right:16px;}
  /* Tablet-width browsers (iPadOS Safari's tabbed mode among them) draw
     their own chrome — tab-strip controls, a floating "stoplight" cluster
     — over the top-left/top-right of the page that safe-area-inset can't
     account for (it only reports hardware notch/home-indicator, not
     browser UI). Extra clearance here is a defensive guess, not measured
     against a real device — right height still needs confirming there. */
  /* --status-bar now guarantees clearance of the overlaid iOS status bar,
     so the 42px this used to carry on tablets was doing that job twice
     and made the header noticeably tall. The lead is just breathing
     room now, and 18px is enough of it. */
  @media (min-width: 768px){ :root{ --topbar-lead:18px; } }
  .back-link{order:1;display:flex;align-items:center;color:var(--value);background:none;border:none;cursor:pointer;padding:6px 4px;text-decoration:none;}
  .topbar{position:sticky;}
  .topbar-actions{order:3;display:flex;align-items:center;gap:14px;padding-right:118px;}
  #pdf-pages{overflow-x:auto;align-items:stretch!important;touch-action:pan-x pan-y;}
  #pdf-pages .pdf-slot{flex-shrink:0;margin:0 auto;}
  #pdf-view{touch-action:pan-x pan-y;}
  #pdf-view .topbar{position:sticky;}
  #pdf-view .topbar-actions{gap:2px;}
  /* The title used to be flex:1 1 100%, which forced it onto a SECOND row
     under the back arrow and the actions and made the header about 30px
     taller than it needed to be. It now shares the row, taking the space
     between them; min-width:0 lets a long title ellipsise rather than
     pushing the actions off the edge, and .topbar still wraps if a really
     narrow screen leaves it no room. */
  .topbar-title{order:2;flex:1 1 auto;min-width:0;text-align:center;}
  .topbar-title h1{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  .topbar-title h1{font-size:19px;margin:0;font-weight:600;color:var(--blue-dark);}
  .topbar-title p{font-size:12px;margin:2px 0 0;color:var(--label);}
  /* Same blue as the PDF viewer's Download/Print/Share, so every icon
     action in a header reads as the same kind of control. */
  .icon-btn{background:none;border:none;color:var(--blue-dark);cursor:pointer;padding:2px;display:flex;}
  .icon-btn svg{width:19px;height:19px;}
  .icon-btn.syncing svg{animation:spin .8s linear infinite;}
  @keyframes spin{to{transform:rotate(360deg);}}
  /* One settings gear, fixed above every view (not per-topbar) — the only
     way to guarantee it's on every single page without duplicating it
     into all 14 view sections. Sits clear of the topbar's own
     actions/title since it's positioned independently. */
  .settings-fab{position:fixed;top:calc(var(--ack-h,0px) + var(--safe-top, var(--status-bar, 0px)) + var(--topbar-lead, 14px));right:calc(env(safe-area-inset-right) + 16px);z-index:25;background:var(--card);border:1px solid var(--border);border-radius:50%;width:34px;height:34px;display:flex;align-items:center;justify-content:center;color:var(--blue-dark);cursor:pointer;box-shadow:0 1px 3px rgba(0,0,0,.12);}
  .settings-fab svg{width:18px;height:18px;flex-shrink:0;}
  /* ···, reload and settings share one rounded capsule, as in mobileCCI. */
  .fab-capsule{width:auto;height:36px;border-radius:18px;padding:0 6px;gap:2px;}
  .fab-capsule button{background:none;border:none;color:inherit;cursor:pointer;display:flex;align-items:center;justify-content:center;width:34px;height:34px;padding:0;}
  .fab-capsule button svg{width:19px;height:19px;}
  .fab-capsule .syncing svg{animation:spin .8s linear infinite;}
  .status-bar{background:var(--navy);color:#fff;display:flex;align-items:center;justify-content:space-between;padding:8px 14px;border-radius:var(--radius) var(--radius) 0 0;font-size:13px;font-weight:600;}
  .flight-summary{background:var(--card);display:flex;align-items:center;padding:12px 14px;border-bottom:1px solid var(--border);font-size:13px;gap:18px;flex-wrap:wrap;}
  .flight-summary .fnum{font-size:15px;font-weight:700;}
  .flight-summary .col{display:flex;flex-direction:column;line-height:1.5;}
  .flight-summary .col.highlight{color:var(--blue-dark);font-weight:600;}
  .release-review{display:grid;gap:16px;padding:16px 14px;background:var(--card);}
  .release-weights{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:0;}
  .release-weights div{padding:10px;border:1px solid var(--border);border-radius:8px;}
  .release-weights dt,.release-review .release-hint{color:var(--label);font-size:12px;line-height:1.4;}
  .release-weights dd{margin:4px 0 0;font-weight:650;font-variant-numeric:tabular-nums;}
  .release-review label,.release-route strong{display:block;font-size:13px;font-weight:650;}
  .release-route p{margin:5px 0 0;font:13px/1.5 var(--mono,monospace);overflow-wrap:anywhere;}
  .release-review .release-hint{margin:5px 0 8px;}
  #dispatch-tps-override{display:block;width:100%;box-sizing:border-box;min-height:136px;resize:vertical;padding:12px;
    border:1px solid var(--border);border-radius:8px;color:var(--value);background:var(--bg);font:13px/1.55 var(--mono,monospace);}
  #dispatch-tps-override:focus-visible{outline:2px solid var(--blue);outline-offset:2px;}
  .takeoff-heading{font-size:16px;margin:0 0 10px;}
  .takeoff-actions{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:8px;}
  /* Takeoff scenario preview.
     The departure point is the one field that silently went wrong before, so
     it gets its own header with the length it actually uses measured against
     the full runway, instead of sitting in a flat grid at the same weight as
     the registration. Everything else is grouped by the question it answers:
     how heavy, how fast, in what configuration. */
  .takeoff-preview:not([hidden]){display:flex;flex-direction:column;gap:8px;margin:8px 0 0;}
  /* Each pasted result is its own card, so several stack readably. */
  .tko-card{border:1px solid var(--border);border-radius:10px;overflow:hidden;background:var(--card);}
  .tko-hd{padding:12px 13px;border-bottom:1px solid var(--border);}
  .tko-pt{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap;}
  .tko-rwy{font-size:22px;font-weight:700;letter-spacing:.5px;font-variant-numeric:tabular-nums;}
  .tko-via{font-size:12.5px;color:var(--label);font-weight:600;}
  .tko-len{display:flex;align-items:baseline;gap:6px;margin-top:3px;font-variant-numeric:tabular-nums;}
  .tko-len b{font-size:14px;font-weight:650;}
  .tko-len span{font-size:12px;color:var(--label);}
  /* A bar, not just two numbers: 9,190 of 10,486 ft is the whole point of an
     intersection departure and it should be visible without arithmetic. */
  .tko-bar{position:relative;height:4px;margin-top:8px;border-radius:2px;background:var(--border);overflow:hidden;}
  .tko-bar i{position:absolute;inset:0 auto 0 0;border-radius:2px;background:var(--blue);}
  .tko-note{margin:9px 0 0;font-size:12px;line-height:1.45;color:var(--label);}
  .tko-note b{color:var(--value);font-weight:650;}
  .tko-groups{display:grid;grid-template-columns:repeat(auto-fit,minmax(142px,1fr));gap:1px;background:var(--border);}
  .tko-grp{background:var(--card);padding:11px 13px;}
  .tko-grp h4{margin:0 0 7px;font-size:10.5px;font-weight:700;letter-spacing:.7px;
    text-transform:uppercase;color:var(--label);}
  .tko-row{display:flex;justify-content:space-between;align-items:baseline;gap:10px;margin-top:4px;}
  .tko-row:first-of-type{margin-top:0;}
  .tko-row dt{font-size:12px;color:var(--label);}
  .tko-row dd{margin:0;font-size:13.5px;font-weight:650;font-variant-numeric:tabular-nums;}
  .tko-row dd.tko-tight{color:var(--red);}
  /* Declared TORA per intersection, readable before leaving for SimBrief. */
  .tora-list:not([hidden]){margin:8px 0 10px;border:1px solid var(--border);border-radius:10px;overflow:hidden;}
  .tora-hd{padding:8px 11px;background:var(--card);border-bottom:1px solid var(--border);
    font-size:11px;font-weight:700;letter-spacing:.5px;text-transform:uppercase;color:var(--label);}
  .tora-rows{margin:0;display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:1px;background:var(--border);}
  .tora-row{display:flex;justify-content:space-between;align-items:baseline;gap:8px;
    padding:7px 11px;background:var(--card);}
  .tora-row dt{margin:0;font-size:12.5px;font-weight:650;}
  .tora-row dd{margin:0;font-size:12.5px;font-variant-numeric:tabular-nums;color:var(--label);}
  .tora-row.tora-on{background:color-mix(in srgb,var(--blue) 12%,var(--card));}
  .tora-row.tora-on dt,.tora-row.tora-on dd{color:var(--blue);}
  .duty-badges{display:flex;justify-content:flex-end;gap:22px;padding:10px 14px 8px;background:var(--card);font-size:12px;font-weight:600;}
  .duty-badges span{display:flex;align-items:center;gap:5px;color:var(--blue-dark);}
  .duty-badges span.inactive{color:var(--inactive);}
  .duty-badges svg{width:15px;height:15px;}
  .docs-btn{display:block;width:100%;background:var(--blue);color:#fff;border:none;padding:11px;font-size:14px;font-weight:600;cursor:pointer;}
  .docs-btn:hover{background:var(--blue-dark);}
  .card{background:var(--card);border-radius:0 0 var(--radius) var(--radius);overflow:hidden;box-shadow:0 1px 2px rgba(0,0,0,.04);}
  .content-grid{display:grid;grid-template-columns:1fr 1fr;}
  .col-divider{border-right:1px solid var(--border);}
  .info-row{display:flex;justify-content:space-between;align-items:center;padding:12px 14px;border-bottom:1px solid var(--border);font-size:14.5px;gap:10px;}
  .info-row .lbl{color:var(--label);}
  .info-row .val{color:var(--value);font-weight:500;text-align:right;word-break:break-word;}
  .search-block{background:var(--card);padding:12px 14px;border-bottom:1px solid var(--border);}
  .search-block label{display:block;font-size:13px;font-weight:600;margin-bottom:6px;}
  .theme-opt{flex:1;font-family:inherit;font-size:14px;font-weight:600;padding:9px 0;border-radius:8px;border:1px solid var(--border);background:var(--bg);color:var(--value);cursor:pointer;}
  .theme-opt.active{background:var(--blue);border-color:var(--blue);color:#fff;}
  .search-block input,.search-block select{width:100%;padding:9px 10px;border:1px solid var(--border);border-radius:5px;font-size:13.5px;background:var(--card);color:var(--value);}
  .search-row{display:flex;gap:10px;background:var(--card);padding:12px 14px;border-bottom:1px solid var(--border);}
  .search-row .search-block{flex:1;border-bottom:none;padding:0;background:none;}
  /* Send to SimBrief: grouped cards in the Overview style. */
  .sb-grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px;padding:0 16px;align-items:start;}
  .sb-row select{flex:1 1 auto;min-width:0;border:none;background:none;text-align:right;text-align-last:right;font:inherit;font-weight:400;color:var(--blue);padding:10px 0;outline:none;-webkit-appearance:none;appearance:none;cursor:pointer;}
  .sb-col{display:flex;flex-direction:column;gap:16px;min-width:0;}
  #release-view .sb-card{border:none;box-shadow:0 1px 4px rgba(0,0,0,.10),0 0 0 .5px rgba(0,0,0,.05);}
  #release-view .panel-card-hdr{min-height:22px;padding:12px 18px 10px;font-size:18px;border-bottom:none;}
  .sb-row{display:flex;align-items:center;justify-content:space-between;gap:12px;min-height:44px;padding:0 18px;border-top:1px solid var(--border);font-size:16px;font-weight:500;color:var(--value);cursor:text;}
  .sb-row > span:first-child{flex:0 0 auto;display:flex;flex-direction:column;}
  .sb-row small{font-size:13px;font-weight:400;color:var(--label);}
  .sb-row input{flex:1 1 auto;min-width:0;border:none;background:none;text-align:right;font:inherit;font-weight:400;color:var(--value);padding:10px 0;outline:none;-webkit-appearance:none;appearance:none;}
  .sb-row input[type=date],.sb-row input[type=time]{display:flex;justify-content:flex-end;}
  .sb-row input::-webkit-date-and-time-value{text-align:right;}
  .sb-static{cursor:default;}
  .sb-val{font-weight:400;text-align:right;min-width:0;overflow-wrap:anywhere;}
  .sb-route{border-top:1px solid var(--border);padding:10px 18px;}
  .sb-route textarea{width:100%;box-sizing:border-box;border:none;background:none;resize:none;font:inherit;font-size:16px;line-height:1.4;color:var(--value);outline:none;text-transform:uppercase;}
  #release-view .sb-link{width:auto;min-height:0;background:none;border:none;padding:0;margin:0;color:var(--blue);font:inherit;font-size:16px;font-weight:500;line-height:22px;cursor:pointer;}
  .sb-msg{font-size:14px;color:var(--label);padding:0 18px;}
  .sb-msg:not(:empty){padding:8px 18px;}
  .sb-applied{font-size:14px;font-weight:500;color:var(--label);}
  .sb-actions{padding:16px 16px 24px;display:grid;grid-template-columns:1fr;gap:12px;}
  .sb-actions .sb-msg:empty{display:none;}
  .sb-actions .sb-msg{grid-column:1/-1;order:3;padding:0 4px;text-align:center;}
  .sb-primary{width:100%;border:none;border-radius:999px;padding:12px;font:inherit;font-size:16px;font-weight:600;cursor:pointer;}
  .sb-primary{background:var(--blue);color:#fff;}
  .sb-primary:disabled{opacity:.5;}
  @media (max-width:1000px){ .sb-grid{grid-template-columns:1fr 1fr;} .sb-grid > .sb-col:last-child{grid-column:1/-1;display:grid;grid-template-columns:1fr 1fr;} }
  @media (max-width:760px){ .sb-grid,.sb-actions,.sb-grid > .sb-col:last-child{grid-template-columns:1fr;} }
  .tabs{display:flex;gap:8px;padding:0 14px;border-bottom:1px solid var(--border);margin-bottom:10px;}
  .tab-btn{margin:0;background:none;color:var(--label);border:none;border-bottom:2px solid transparent;border-radius:0;padding:10px 4px;font-size:14px;font-weight:600;cursor:pointer;}
  .tab-btn.active{color:var(--blue-dark);border-bottom-color:var(--blue);}
  .tab-panel{display:none;}
  .tab-panel.active{display:block;}
  .panel{padding:14px;background:var(--card);border:1px solid var(--border);border-radius:6px;margin:10px 14px;box-sizing:border-box;}
  .panel label{display:block;font-size:13px;font-weight:600;margin:10px 0 4px;color:var(--value);}
  .panel input[type=text],.panel input[type=time],.panel input[type=date],.panel textarea,.panel select{width:100%;font-family:inherit;font-size:13.5px;padding:9px 10px;border:1px solid var(--border);border-radius:5px;box-sizing:border-box;background:var(--card);color:var(--value);}
  .panel button{margin-top:10px;background:var(--blue);color:#fff;border:none;padding:10px 18px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;}
  .msg{margin-top:8px;font-size:13px;color:var(--value);}
  .arow{display:flex;align-items:center;justify-content:space-between;gap:10px;background:var(--card);border:1px solid var(--border);border-radius:6px;padding:10px 14px;margin:0 14px 8px;}
  .arow-link{flex:1;min-width:0;text-decoration:none;color:var(--value);font-size:13.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  .arow-del{flex:0 0 auto;background:none;border:none;color:var(--inactive);cursor:pointer;padding:6px;margin:-6px;display:flex;}
  .arow-del svg{width:16px;height:16px;}
  .arow-del:hover{color:var(--red);}
  .arow span{color:var(--label);}
  .arow button:not(.arow-del){margin-top:10px;background:var(--blue);color:#fff;border:none;padding:10px 18px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;width:100%;}
  .section-bar{display:flex;align-items:center;justify-content:space-between;background:var(--blue);color:#fff;padding:10px 14px;font-size:14px;font-weight:600;cursor:pointer;border:none;width:100%;text-align:left;}
  .section-bar svg{width:16px;height:16px;transition:transform .15s ease;}
  .section-bar.collapsed svg.chevron{transform:rotate(180deg);}
  .no-prefs{padding:10px 14px;color:var(--label);font-size:13px;font-style:italic;background:var(--card);border-bottom:1px solid var(--border);}
  .doc-list{background:var(--card);}
  .doc-row{position:relative;display:flex;align-items:center;justify-content:space-between;padding:15px 17px;gap:12px;}
  .doc-row:not(:last-child)::after{content:'';position:absolute;left:17px;right:17px;bottom:0;height:1px;background:var(--border);}
  .doc-row .code{font-weight:700;font-size:16.5px;}
  .doc-row .desc{font-size:15px;color:var(--label);margin-top:2px;}
  .doc-row .actions{display:flex;align-items:center;gap:26px;flex:0 0 auto;}
  .doc-row .actions svg{width:19px;height:19px;color:var(--label);cursor:pointer;padding:7px;margin:-7px;box-sizing:content-box;}
  .doc-row .check{color:var(--inactive,#aeaeb2);cursor:pointer;}
  .ffd-banner{background:var(--red);color:#fff;font-size:13px;font-weight:600;line-height:1.4;padding:11px 17px;}
  /* The doc-ack banner sits ABOVE .topbar in the document and used to be
     static, so it scrolled away and came back — which reads as the header
     growing and shrinking as you scroll. Pinning it keeps the header one
     constant height, and keeps an unacknowledged-documents notice on screen
     rather than only when you happen to be at the top.
     It also has to outrank the loading overlay (15), or a load buries the
     notice behind the translucent scrim. */
  /* Topmost element on the page, so it owns the safe-area inset: pinned
     at top:0, its text would otherwise sit underneath the iOS status
     bar. When it is showing, script zeroes --safe-top so .topbar stops
     adding the same inset a second time, and trims --topbar-lead --
     the bar is no longer the thing holding the header off the screen
     edge. Both of those were double-counted on a real iPad and are
     invisible in a desktop emulator, where the inset is 0. */
  /* Blocking, not advisory: opaque rather than the loading overlay's 50%,
     because there is nothing behind it worth reading until the documents
     are acknowledged. Same top/bottom geometry though, so the header and
     the tab bar stay visible and tappable. z-index 17 puts it over the
     loading overlay (15) — a load finishing must not reveal the app. */
  #doc-lock{position:fixed;left:env(safe-area-inset-left);right:env(safe-area-inset-right);
    z-index:17;display:flex;align-items:center;justify-content:center;padding:24px;}
  #doc-lock[hidden]{display:none;}
  .dl-scrim{position:absolute;inset:0;background:var(--bg);}
  .dl-card{position:relative;max-width:420px;text-align:center;display:flex;
    flex-direction:column;align-items:center;gap:14px;}
  .dl-mark{width:76px;height:76px;background:var(--nac-red);display:flex;align-items:center;
    justify-content:center;box-shadow:0 2px 10px rgba(0,0,0,.18);flex-shrink:0;}
  .dl-mark img{width:56px;height:56px;object-fit:contain;}
  .dl-card h2{margin:0;font-size:19px;font-weight:700;color:var(--value);}
  .dl-card p{margin:0;font-size:14px;line-height:1.45;color:var(--label);}
  .dl-card button{margin:4px 0 0;padding:12px 22px;font-size:15px;font-weight:600;
    background:var(--blue);color:#fff;border:none;border-radius:7px;cursor:pointer;}
  .doc-row .check.signed{color:var(--blue-dark);}
  .doc-row .resign-link{font-size:12.5px;font-weight:600;color:var(--blue);cursor:pointer;text-decoration:none;white-space:nowrap;}
  .doc-row .primary-action{display:inline-flex;align-items:center;gap:10px;}
  .doc-row .actions svg.bookmark-icon.bookmarked{color:var(--blue);fill:var(--blue);}
  .doc-row .actions svg.ext-link{color:var(--blue);}
  .lib-crumb{padding:0 14px 10px;font-size:12.5px;color:var(--label);display:flex;flex-wrap:wrap;gap:4px;align-items:center;}
  .lib-crumb a{color:var(--blue);text-decoration:none;}
  .lib-crumb .current{color:var(--value);font-weight:600;}
  .section-bar.lib-bar{cursor:default;justify-content:flex-start;gap:9px;}
  .lib-back{cursor:pointer;display:flex;align-items:center;flex:0 0 auto;padding:2px;margin:-2px;}
  .lib-back svg{width:10px;height:15px;display:block;}
  /* A small action living in the same blue bar as the pane's own title —
     white-on-translucent-white so it reads as part of that bar, not a
     plain-background link (like .clear-all-link) mismatched onto it. */
  .lib-bar-action{flex:0 0 auto;color:#fff;background:rgba(255,255,255,.18);border:none;border-radius:6px;padding:5px 10px;font-size:12px;font-weight:600;cursor:pointer;}
  .lib-bar-action:active{background:rgba(255,255,255,.3);}
  .doc-row.lib-row{cursor:pointer;}
  .doc-row .code.seq-code{color:var(--blue);}
  .doc-row .desc.lib-routing{color:var(--value);}
  .doc-row .desc.lib-routing b{font-weight:700;}
  .lib-stats{text-align:right;font-size:12px;color:var(--label);flex:0 0 auto;line-height:1.45;white-space:nowrap;}
  /* .panel button (0,1,1) outranks a bare .layer-move-btn (0,1,0), so the
     in-panel copy needs the extra qualifier or these render as full-size
     blue primary buttons inside the layer stack. */
  .layer-move-btn,.panel .layer-move-btn{margin:0;padding:4px 6px;line-height:0;display:inline-flex;align-items:center;justify-content:center;background:var(--bg);color:var(--blue-dark);border:1px solid var(--border);border-radius:4px;cursor:pointer;}
  .layer-move-btn:disabled,.panel .layer-move-btn:disabled{opacity:.3;cursor:default;}
  /* One criterion layer inside a bid — numbered header with its running
     match count, then that layer's own field/op/value controls. */
  .lf-layer-row{border:1px solid var(--border);border-radius:8px;padding:9px 10px;margin-top:8px;background:var(--bg);}
  .lf-scope{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:8px 12px;}
  .lf-layer-hdr{display:flex;align-items:center;gap:8px;margin-bottom:7px;}
  .panel .lf-layer-hdr select{width:auto;margin:0;padding:4px 6px;font-size:12px;}
  .lf-layer-num{font-size:12px;font-weight:700;color:var(--blue);letter-spacing:.02em;}
  .lf-layer-count{font-size:11.5px;color:var(--label);font-variant-numeric:tabular-nums;}
  .lf-layer-tools{margin-left:auto;display:flex;gap:3px;}
  .lf-layer-controls{display:flex;gap:6px;flex-wrap:wrap;}
  /* width:auto overrides .panel select's own width:100%, which would
     otherwise force each control onto its own line inside this flex row. */
  .lf-layer-controls select,.lf-layer-controls input[type=text],.lf-layer-controls input[type=time]{flex:1 1 90px;width:auto;min-width:0;margin:0;}
  .lib-stats .days{color:var(--value);font-weight:600;font-size:12.5px;}
  .lib-total{padding:0 14px 10px;font-size:12.5px;color:var(--label);}
  .fly-row{display:flex;gap:8px;padding:0 14px 12px;}
  .fly-btn{flex:1;margin:0;background:var(--blue);color:#fff;border:none;padding:11px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;}
  .save-btn{flex:0 0 auto;width:46px;margin:0;background:var(--card);border:1px solid var(--border);border-radius:5px;color:var(--inactive);cursor:pointer;display:flex;align-items:center;justify-content:center;}
  .save-btn svg{width:19px;height:19px;}
  .save-btn.saved{color:var(--blue);border-color:var(--blue);}
  .save-btn.saved svg{fill:var(--blue);}

  /* Duty-day card — reads like a web version of the bid pack's own leg
     table (DP/D-A/Flt·Eq/Dep/Arr/Blk·Gnd), not a list of app rows. One
     font size throughout (--dd-fs) — weight and color carry the
     hierarchy, not size. RPT lives stacked inside the first leg's own Dep
     cell, RLS inside the last leg's own Arr cell — both genuinely part of
     that leg's row, not a separate banner. HOTEL/rest sits outside the
     card entirely, between one day and the next, like an actual layover.
  */
  .dd-card{--dd-fs:14.5px;border-radius:12px;overflow:hidden;border:1px solid var(--border);background:var(--card);margin-bottom:2px;}
  .dd-hdr{padding:10px 14px 8px;font-size:17px;font-weight:700;color:var(--value);}
  /* Real iPhone widths clip this table (SF Pro's real metrics run wider
     than whatever this was last measured against) — .dd-card's own
     overflow:hidden was silently cropping the Blk/Gnd column off-screen
     with no way to reach it. This wrapper scrolls internally instead, and
     the narrow-viewport rule below shrinks things enough that scrolling
     usually isn't even needed. */
  .dd-table-wrap{overflow-x:auto;-webkit-overflow-scrolling:touch;}
  table.dd-table{width:100%;border-collapse:collapse;font-size:var(--dd-fs);font-variant-numeric:tabular-nums;}
  table.dd-table th{
    font-size:calc(var(--dd-fs) - 1px);font-weight:600;color:var(--label);text-align:left;line-height:1.3;
    text-transform:uppercase;letter-spacing:.02em;
    padding:4px 8px;border-bottom:1px solid var(--border);white-space:nowrap;
  }
  /* Uniform column padding — narrow columns (Dp/D-A/Flt-Eq/Blk-Gnd) don't
     get extra room just for being near an edge; only the very first/last
     column keeps a bit more to clear the card's own rounded corner. */
  table.dd-table th:first-child, table.dd-table td:first-child{padding-left:12px;}
  table.dd-table th:last-child, table.dd-table td:last-child{padding-right:12px;text-align:right;}
  table.dd-table td{padding:6px 8px;white-space:nowrap;vertical-align:top;position:relative;}
  @media (max-width: 400px){
    .dd-card{--dd-fs:13px;}
    table.dd-table th:first-child, table.dd-table td:first-child{padding-left:9px;}
    table.dd-table th:last-child, table.dd-table td:last-child{padding-right:9px;}
    table.dd-table th, table.dd-table td{padding-left:5px;padding-right:5px;}
  }
  table.dd-table tbody tr:first-child td{padding-top:8px;}
  table.dd-table tbody tr:last-child td{padding-bottom:8px;}
  table.dd-table .dp-cell{display:flex;align-items:center;gap:4px;color:var(--label);}
  table.dd-table .edit-icon{width:13px;height:13px;color:var(--inactive);cursor:pointer;flex:0 0 auto;}
  table.dd-table .delay-leg-action{display:block;margin:4px 0 0;padding:3px 7px;border:1px solid var(--blue-dark);border-radius:5px;background:transparent;color:var(--blue-dark);font:inherit;font-size:11px;font-weight:600;cursor:pointer;}
  table.dd-table .delay-status{color:var(--red);font-weight:700;}
  table.dd-table .flt{font-weight:700;color:var(--value);}
  table.dd-table .sta{font-weight:700;color:var(--value);}
  table.dd-table .sub{color:var(--label);margin-top:1px;}
  table.dd-table .blk{font-weight:600;color:var(--value);}
  /* RPT/RLS are genuine rows of their own, spanning the full table width —
     not squeezed into a leg's own departure/arrival cell. */
  table.dd-table tr.marker-row td:last-child{
    padding-top:7px;padding-bottom:7px;white-space:normal;
    color:var(--label);font-weight:600;text-align:left;
    background:var(--bg);
  }
  table.dd-table .marker-row b{color:var(--value);font-weight:700;}
  table.dd-table .marker-row + tr td{padding-top:8px;}
  .dd-summary{display:flex;justify-content:flex-end;gap:6px;padding:7px 14px 9px;font-size:var(--dd-fs);color:var(--label);border-top:1px solid var(--border);}
  .dd-summary b{color:var(--value);font-weight:700;}
  /* Hotel/rest is the one thing between two duty days worth noticing at a
     glance — bigger and bolder than the muted card chrome around it. */
  .layover{display:flex;justify-content:space-between;align-items:baseline;padding:9px 14px;font-size:calc(var(--dd-fs, 14.5px) + 1.5px);font-weight:600;color:var(--value);}
  .layover b{font-weight:700;}
  .layover .rest{font-variant-numeric:tabular-nums;color:var(--blue);font-weight:700;}
  .layover .rest b{color:var(--blue);}
  #sign-pad{touch-action:none;background:#fff;border:1px solid var(--border);border-radius:6px;width:100%;height:220px;}
  .placeholder-note{padding:12px 14px;color:var(--label);font-style:italic;font-size:13px;background:var(--card);}
  /* One loading overlay for the whole app — replaces the copies of
     <p class="placeholder-note">Loading…</p> that used to be scattered
     through the JS. It covers ONLY the content area: top/bottom are set in
     _positionLoadOverlay() from the active view's own .topbar and the
     .tabbar, and z-index 15 sits between .topbar (10) and .tabbar (20) so
     the header and the nav stay fully visible, undimmed, and still tappable
     while something is in flight. */
  #load-overlay{position:fixed;left:env(safe-area-inset-left);right:env(safe-area-inset-right);z-index:15;display:flex;align-items:center;justify-content:center;}
  /* Needed explicitly: display:flex above would otherwise beat [hidden]. */
  #load-overlay[hidden]{display:none;}
  /* The dimming is its own layer so the 50% applies to the content showing
     through and never to the mark and spinner sitting on top of it. */
  .lo-scrim{position:absolute;inset:0;background:var(--bg);opacity:.5;}
  .lo-center{position:relative;display:flex;flex-direction:column;align-items:center;gap:14px;}
  /* NAC red square behind the bear. Its own element with a fixed size, so
     the square and the spinner below it sit in exactly the same place
     whether or not the artwork loads — see #lo-bear, which is removed
     outright when it doesn't rather than rendering a broken image.
     The colour must stay --nac-red: nac-bear.png carries that same maroon as
     its own ground, so frame and artwork read as a single mark. Using --red
     here instead frames the maroon in bright alert red. */
  .lo-mark{width:88px;height:88px;background:var(--nac-red);display:flex;align-items:center;justify-content:center;box-shadow:0 2px 10px rgba(0,0,0,.18);}
  #lo-bear{width:64px;height:64px;object-fit:contain;}
  .lo-spinner{width:22px;height:22px;border:2.5px solid var(--border);border-top-color:var(--nac-red);border-radius:50%;animation:lo-spin .8s linear infinite;}
  @keyframes lo-spin{to{transform:rotate(360deg);}}
  /* The global reduce rule near the top already kills this; stated again so
     the spinner's own behavior is readable where the spinner is defined. */
  @media (prefers-reduced-motion: reduce){ .lo-spinner{animation:none;} }
  /* Tab strip for the shared PDF viewer. Hidden at one tab: on a phone the
     title bar already names a lone document, and a strip holding a single
     chip is pure vertical cost. Scrolls sideways rather than wrapping, so
     the pages below never shift down as tabs are opened. */
  /* Browser-style tabs rather than pills: seated ON the divider with the
     active one carrying the page colour up out of it, so the tab reads as
     the top edge of the document rather than as a filter chip floating
     above it. */
  /* Sticky directly beneath .topbar, which is itself sticky at
     var(--ack-h). Tabs that scroll away with the document are only
     usable at the top of page one, which for a 60-page release means
     scrolling back up just to switch documents.
     z-index 9 keeps it under .topbar (10) so it slides beneath the
     header rather than over it. */
  .pdf-tabs{display:none;gap:1px;overflow-x:auto;padding:6px 10px 0;background:var(--card);
    position:sticky;top:calc(var(--ack-h,0px) + var(--topbar-h,0px));z-index:9;
    border-bottom:1px solid var(--border);-webkit-overflow-scrolling:touch;scrollbar-width:none;}
  .pdf-tabs::-webkit-scrollbar{display:none;}
  .pdf-tab{position:relative;flex:0 0 auto;display:flex;align-items:center;gap:8px;margin:0;
    padding:8px 12px 9px;background:transparent;color:var(--label);border:none;
    border-radius:9px 9px 0 0;font-size:12.5px;font-weight:600;max-width:200px;cursor:pointer;}
  /* Hairline separators BETWEEN inactive tabs only, the way a browser does
     it — and never beside the active one, which owns both its edges. */
  .pdf-tab:not(.active) + .pdf-tab:not(.active)::before{content:'';position:absolute;left:-1px;
    top:8px;bottom:8px;width:1px;background:var(--border);}
  .pdf-tab.active{background:var(--bg);color:var(--value);}
  /* Squares off the join to the page below, so the tab and the document
     read as one surface. */
  .pdf-tab.active::after{content:'';position:absolute;left:0;right:0;bottom:-1px;height:2px;
    background:var(--bg);}
  .pdf-tab > span:first-child{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  /* A real hit target on a touch screen without making the tab taller. */
  .pdf-tab-x{flex:0 0 auto;display:flex;align-items:center;justify-content:center;
    width:17px;height:17px;border-radius:50%;font-size:14px;line-height:1;opacity:.55;}
  .pdf-tab.active .pdf-tab-x{opacity:.8;}
  .pdf-tab-x:hover{opacity:1;background:var(--border);}
  .pdf-act{display:flex;align-items:center;justify-content:center;width:30px;height:30px;
    padding:0;margin:0;background:none;border:none;border-radius:7px;color:var(--blue-dark);
    cursor:pointer;text-decoration:none;}
  .pdf-act svg{width:19px;height:19px;}
  .pdf-act:hover{background:var(--border);}
  .pdf-act[hidden]{display:none;}
  #pdf-more-menu{position:absolute;top:100%;right:16px;z-index:30;background:var(--card);
    border:1px solid var(--border);border-radius:9px;box-shadow:0 6px 20px rgba(0,0,0,.28);
    padding:5px;display:flex;flex-direction:column;min-width:180px;}
  #pdf-more-menu[hidden]{display:none;}
  #pdf-more-menu button{margin:0;padding:10px 12px;background:none;border:none;text-align:left;
    font-size:13.5px;font-weight:600;color:var(--value);border-radius:6px;cursor:pointer;}
  #pdf-more-menu button:hover{background:var(--bg);}
  /* Messages read like ACARS lines: monospace, one flight per card, with
     the acknowledgement kept as a record rather than dismissing the card. */
  .pf-hdr{display:flex;align-items:center;justify-content:space-between;gap:10px;}
  .pf-more{margin:0;padding:2px 6px;background:none;border:none;color:var(--blue);
    font-weight:600;font-size:12px;line-height:1.3;cursor:pointer;text-align:right;}
  .docs-refresh-actions{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 14px;}
  .docs-refresh-actions button{margin:0;padding:10px 12px;border:1px solid var(--border);
    border-radius:7px;background:var(--card);color:var(--blue);font-size:13px;cursor:pointer;}
  .pairing-filters{display:flex;flex-wrap:wrap;gap:8px 12px;padding:10px 14px 4px;}
  .pairing-filters label{display:flex;flex:1 1 125px;flex-direction:column;gap:4px;color:var(--label);font-size:12px;font-weight:600;min-width:0;}
  .pairing-filters select{width:100%;box-sizing:border-box;padding:8px;border:1px solid var(--border);border-radius:6px;background:var(--card);color:var(--value);font:inherit;font-size:14px;}
  .pairing-search{padding:8px 14px 10px;border-bottom:1px solid var(--border);}
  .pairing-search input{width:100%;box-sizing:border-box;padding:9px 12px;font-size:14px;
    border:1px solid var(--border);border-radius:7px;background:var(--bg);color:var(--value);
    -webkit-appearance:none;}
  /* Mail-style list: unread dot, subject, two-line preview, time on the
     right. A reassignment message carries a whole rebuilt pairing, far too
     much to sit in a list — the list says what arrived, the reading pane
     holds the body. */
  .msg-row{display:flex;gap:10px;padding:11px 14px 12px;border-bottom:1px solid var(--border);
    background:var(--card);cursor:pointer;align-items:flex-start;}
  .msg-row:active{background:var(--bg);}
  .msg-dot{flex:0 0 9px;width:9px;height:9px;border-radius:50%;background:var(--blue);margin-top:6px;}
  .msg-dot.read{background:transparent;}
  .msg-main{flex:1;min-width:0;}
  .msg-top{display:flex;align-items:baseline;gap:8px;}
  .msg-subject{flex:1;min-width:0;font-size:14.5px;font-weight:700;color:var(--value);
    overflow:hidden;text-overflow:ellipsis;white-space:nowrap;}
  .msg-when{flex:0 0 auto;font-size:12px;color:var(--label);}
  /* Two lines then ellipsis, the Mail convention — it stops a 40-line
     pairing taking over the list. */
  .msg-preview{margin-top:3px;font-size:12.5px;line-height:1.35;color:var(--label);
    display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;}
  .msg-empty{padding:40px 20px;text-align:center;color:var(--label);font-size:14px;}
  /* Reading pane. The message is text and is shown as written — never
     reformatted into HTML — but text does not mean teletype: it reads in
     the same face as the rest of the app. pre-wrap keeps the line breaks
     and indentation the format itself carries, and tabular figures keep
     the flight numbers and times lining up without monospacing the prose
     along with them. */
  .msg-detail{padding:16px;}
  .msg-detail-hdr{font-size:12px;color:var(--label);margin-bottom:12px;}
  .msg-body{font-size:14.5px;line-height:1.55;color:var(--value);
    white-space:pre-wrap;word-break:break-word;
    font-variant-numeric:tabular-nums;}
  .msg-ackbar{margin-top:18px;}
  .msg-ackbar button{margin:0;padding:11px 18px;font-size:14px;font-weight:600;
    background:var(--blue);color:#fff;border:none;border-radius:7px;cursor:pointer;}
  .msg-acked{margin-top:18px;font-size:12.5px;color:var(--label);}
  .msg-badge{position:absolute;top:3px;right:calc(50% - 22px);min-width:16px;height:16px;
    padding:0 4px;border-radius:8px;background:var(--red);color:#fff;font-size:10px;
    font-weight:700;line-height:16px;text-align:center;}
  .view{display:none;}
  .view.active{display:block;}
  #toast{position:fixed;bottom:22px;left:50%;transform:translateX(-50%) translateY(12px);background:#1a1f29;color:#fff;padding:9px 16px;border-radius:20px;font-size:13px;opacity:0;pointer-events:none;transition:opacity .18s ease, transform .18s ease;box-shadow:0 4px 14px rgba(0,0,0,.25);z-index:10;}
  #toast.show{opacity:1;transform:translateX(-50%) translateY(0);}
  #date-slip-modal{display:none;position:fixed;inset:0;z-index:50;background:var(--bg);align-items:center;justify-content:center;padding:24px;}
  #date-slip-modal.show{display:flex;}
  .date-slip-card{max-width:400px;width:100%;background:var(--card);border-radius:18px;border:1px solid var(--border);padding:28px 24px;text-align:center;box-shadow:0 8px 30px rgba(0,0,0,.25);}
  .date-slip-card .ds-icon{width:44px;height:44px;color:var(--red);margin-bottom:14px;}
  .date-slip-card h2{font-size:19px;margin:0 0 10px;color:var(--value);}
  .date-slip-card p{font-size:14.5px;color:var(--label);margin:0 0 22px;line-height:1.5;}
  .date-slip-card .ds-actions{display:flex;gap:10px;}
  .date-slip-card button{flex:1;font-family:inherit;font-size:15px;font-weight:700;padding:13px 0;border-radius:10px;border:none;cursor:pointer;}
  .date-slip-card .ds-reject{background:var(--bg);color:var(--value);border:1px solid var(--border);}
  .date-slip-card .ds-confirm{background:var(--blue);color:#fff;}
  @media (max-width:640px){
    .content-grid{grid-template-columns:1fr;}
    .col-divider{border-right:none;border-bottom:6px solid var(--bg);}
    .flight-summary{gap:12px;font-size:12px;}
    .flight-card .station-code{font-size:24px;}
    .split{flex-direction:column;}
    .split-left{width:100%;}
    .split-right{margin-left:0;margin-right:0;margin-top:2px;width:100%;}
  }
</style>
<link rel="stylesheet" href="/static/overview.css?v=17"><link rel="stylesheet" href="/static/cci-shell.css?v=3">
<link rel="stylesheet" href="/static/flight_log.css?v=4">
<script src="/static/flight_log.js?v=4" defer></script>
<link rel="stylesheet" href="/static/network-map.css?v=3">
<script src="/static/network-map.js?v=5" defer></script>
<script src="/static/network.js?v=6" defer></script>
<script src="/static/station_clocks.js?v=1" defer></script>
</head>
<body>
<div id="date-slip-modal">
  <div class="date-slip-card">
    <svg class="ds-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"/><path d="M12 8v5"/><path d="M12 16h.01"/></svg>
    <h2 id="ds-title">Flight delayed</h2>
    <p id="ds-body"></p>
    <div class="ds-actions">
      <button type="button" class="ds-reject" onclick="_modalAction('reject')">Reject</button>
      <button type="button" class="ds-confirm" onclick="_modalAction('confirm')">Confirm</button>
    </div>
  </div>
</div>
<div class="settings-fab fab-capsule">
  <button type="button" title="More" onclick="navTab('more')"><svg viewBox="0 0 24 24" fill="currentColor"><circle cx="5" cy="12" r="2"/><circle cx="12" cy="12" r="2"/><circle cx="19" cy="12" r="2"/></svg></button>
  <button type="button" id="sync-btn" title="Reload" onclick="LEG_ID &amp;&amp; document.getElementById('overview-view').classList.contains('active') ? syncOverview() : location.reload()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6"/><path d="M1 20v-6h6"/><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"/></svg></button>
  <button type="button" title="Settings" onclick="showView('settings')">
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 00.34 1.87l.06.06a2 2 0 11-2.83 2.83l-.06-.06a1.7 1.7 0 00-1.87-.34 1.7 1.7 0 00-1 1.55V21a2 2 0 11-4 0v-.09A1.7 1.7 0 009 19.4a1.7 1.7 0 00-1.87.34l-.06.06a2 2 0 11-2.83-2.83l.06-.06A1.7 1.7 0 004.6 15a1.7 1.7 0 00-1.55-1H3a2 2 0 110-4h.09A1.7 1.7 0 004.6 9a1.7 1.7 0 00-.34-1.87l-.06-.06a2 2 0 112.83-2.83l.06.06A1.7 1.7 0 009 4.6a1.7 1.7 0 001-1.55V3a2 2 0 114 0v.09a1.7 1.7 0 001 1.55 1.7 1.7 0 001.87-.34l.06-.06a2 2 0 112.83 2.83l-.06.06A1.7 1.7 0 0019.4 9a1.7 1.7 0 001.55 1H21a2 2 0 110 4h-.09a1.7 1.7 0 00-1.55 1z"/></svg>
  </button>
</div>
<div class="app-shell">
  <!-- Sits between the header and the tab bar exactly like the loading
       overlay, so both stay visible and usable — the pilot has to be able
       to REACH Docs to clear it. Suppressed on the Docs list and the PDF
       viewer for the same reason. -->
  <div id="doc-lock" hidden role="alertdialog" aria-labelledby="doc-lock-title">
    <div class="dl-scrim"></div>
    <div class="dl-card">
      <div class="dl-mark"><img src="/static/nac-bear.png" alt="" onerror="this.remove()"></div>
      <h2 id="doc-lock-title">Acknowledgement Required</h2>
      <p id="doc-lock-body"></p>
      <button type="button" onclick="showView('doclocker')">Review Documents</button>
    </div>
  </div>
  <main class="main">
    <section id="overview-view" class="view active">
      <div class="topbar">
        <a class="back-link" id="seq-back" href="/" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></a>
        <div class="topbar-actions">
        </div>
        <div class="topbar-title">
          <h1 style="color:var(--value);">SEQ $seq</h1>
        </div>
      </div>
      <div class="pill-strip" id="ov-pill-strip"></div>
      <div class="split">
        <div class="split-left">
          <div class="panel-card">
            <div class="flight-card">
              <div class="station">
                <div class="station-date">$dep_date_display</div>
                <div class="station-code">$origin_display</div>
                <div id="ov-dep-time">$dep_time_html</div>
                <div class="station-gate" id="ov-dep-gate">$dep_gate</div>
              </div>
              <div class="flight-card-dur"><svg class="dur-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M15 6l-6 6 6 6"/></svg><span>$flight_time_display</span><svg class="dur-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M9 6l6 6-6 6"/></svg></div>
              <div class="station dest">
                <div class="station-date" id="ov-arr-date">$arr_date_display</div>
                <div class="station-code">$destination_display</div>
                <div id="ov-arr-time">$arr_time_html</div>
                <div class="station-gate" id="ov-arr-gate">$arr_gate</div>
              </div>
            </div>
          </div>
          <div class="panel-card" id="ov-docs-card">
            <div class="panel-card-hdr pf-hdr">
              <span>Preflight docs</span>
            </div>
            <div class="doc-row" style="cursor:pointer;" onclick="showView('saveddocs')">
              <div style="display:flex;align-items:center;gap:10px;">
                <svg class="lead-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><path d="M12 11v6"/><path d="M9 14l3 3 3-3"/></svg>
                <div class="code">Saved docs</div>
              </div>
              <div class="actions"><span class="val" id="ov-saved-count" style="color:var(--label);font-size:13px;">$saved_docs_count</span><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg></div>
            </div>
            <div class="doc-row" style="cursor:pointer;" onclick="openOvAllCommands()">
              <div style="display:flex;align-items:center;gap:10px;">
                <svg class="lead-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><circle cx="10.5" cy="14.5" r="2.5"/><path d="M12.3 16.3L14 18"/></svg>
                <div class="code">All commands</div>
              </div>
              <div class="actions"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg></div>
            </div>
            <div class="doc-row ov-fav-row" style="cursor:pointer;" onclick="openOvAllCommands()">
              <div class="code">Favorite groups</div>
              <div class="actions"><span class="ov-more-dots" aria-label="Favorite groups">&bull;&bull;&bull;</span></div>
            </div>
          </div>
          <div class="panel-card">
            <div class="panel-card-hdr" style="cursor:pointer;" onclick="showMotLog()"><span>Mandatory off time</span><span class="mot-time" id="overview-mot-time">$mot_display</span></div>
            <div class="mot-scorecard"><svg class="lead-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h8"/></svg><div class="mot-scorecard-text"><div class="code">HI117</div><div class="desc">FAR 117 scorecard</div></div><button class="back-link" onclick="showMotLog()">View</button></div>
          </div>
          <div class="panel-card" id="ov-ext-card">
            <div class="panel-card-hdr">External Apps</div>
            <div class="doc-row" style="cursor:pointer;" onclick="showView('release')">
              <div><div class="code">SimBrief</div></div>
              <div class="actions"><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></div>
            </div>
            <div class="doc-row" style="cursor:pointer;" onclick="exportToForeFlight()">
              <div><div class="code">ForeFlight</div></div>
              <div class="actions"><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></div>
            </div>
            <div class="doc-row" style="cursor:pointer;" onclick="prefileVatsim()">
              <div><div class="code">VATSIM</div></div>
              <div class="actions"><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></div>
            </div>
            <div class="doc-row" style="border-bottom:none;cursor:pointer;" onclick="prefileIvao()">
              <div><div class="code">IVAO</div></div>
              <div class="actions"><svg class="ext-link" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3.500" y="3.500" width="17" height="17" rx="2"/><path d="M9.500 8.500h6v6"/><path d="M8.500 15.500l7-7"/></svg></div>
            </div>
          </div>
        </div>
        <div class="split-right">
          <div class="stat-row" id="stat-timediff">
            <button class="stat-hdr" onclick="toggleStatRow('timediff')">
              <span>Time difference</span><span class="val">$tz_diff <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></span>
            </button>
            <div class="stat-body">
              <div class="stat-detail-row"><span class="lbl">$origin Local &middot; Departure</span><span class="val" id="td-orig-local">$sched_out</span></div>
              <div class="stat-detail-row"><span class="lbl">$origin Zulu &middot; Departure</span><span class="val" id="td-orig-zulu">&mdash;</span></div>
              <div class="stat-detail-row"><span class="lbl">$destination Local &middot; Arrival</span><span class="val" id="td-dest-local">$sched_in</span></div>
              <div class="stat-detail-row"><span class="lbl">$destination Zulu &middot; Arrival</span><span class="val" id="td-dest-zulu">&mdash;</span></div>
            </div>
          </div>
          <div class="stat-row" id="stat-crew">
            <button class="stat-hdr" onclick="toggleStatRow('crew')">
              <span>Crew</span><span class="val">$crew_count <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></span>
            </button>
            <div class="stat-body">$crew_rows</div>
          </div>
          <div class="stat-row" id="stat-aircraft">
            <button class="stat-hdr" onclick="toggleStatRow('aircraft')">
              <span>Aircraft</span><span class="val">$aircraft_display <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></span>
            </button>
            <div class="stat-body">
              <div class="stat-detail-row"><span class="lbl">Tail Number</span><span class="val">$tail_number_html</span></div>
              <div class="stat-detail-row"><span class="lbl">Fleet Number</span><span class="val">$fin_html</span></div>
              <div class="stat-detail-row"><span class="lbl">ICAO Type</span><span class="val">$fleet_type_icao</span></div>
              <div class="stat-detail-row"><span class="lbl">Aircraft</span><span class="val">$aircraft_name_html</span></div>
              <div class="stat-detail-row"><span class="lbl">Engine</span><span class="val">$engines_html</span></div>
              <div class="stat-detail-row"><span class="lbl">SELCAL</span><span class="val">$selcal_html</span></div>
              <div class="stat-detail-row" style="display:block;">
                <div class="lbl" style="margin-bottom:6px;">Weights (Structural)</div>
                <div class="weight-grid">
                  <div><span class="wg-lbl">EOW</span><span class="wg-val">$oew_html</span></div>
                  <div><span class="wg-lbl">MZFW</span><span class="wg-val">$max_zfw_html</span></div>
                  <div><span class="wg-lbl">MTOW</span><span class="wg-val">$max_tow_struct_html</span></div>
                  <div><span class="wg-lbl">MLW</span><span class="wg-val">$max_ldw_html</span></div>
                </div>
              </div>
              <button type="button" class="fleet-detail-link" style="$fleet_detail_style" onclick="openCurrentAircraftDetails()">
                <span>View aircraft details</span>
                <svg width="16" height="16" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M9 18l6-6-6-6"/></svg>
              </button>
            </div>
          </div>
          <div class="stat-row" id="stat-pax">
            <button class="stat-hdr" onclick="toggleStatRow('pax')">
              <span>Passengers</span><span class="val">$pax_display <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></span>
            </button>
            <div class="stat-body">
              <div class="stat-detail-row"><span class="lbl">Booked</span><span class="val">$customer_load</span></div>
              <div class="stat-detail-row"><span class="lbl">Capacity</span><span class="val">$seat_capacity</span></div>
            </div>
          </div>
        </div>
      </div>
    </section>
    <section id="allcommands-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('overview')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1>All Commands</h1></div>
      </div>
            <div style="padding:12px;">
              <button type="button" class="back-link" style="margin-bottom:8px;" onclick="viewDoc('rls','Release')">Open Saved Release</button>
              <button type="button" class="docs-btn release-action-bar" onclick="showView('confirm')">Generate / Regenerate Release</button>
            </div>
      <div class="panel-card">
        <div class="doc-row">
          <div><div class="code">DECS Packet</div><div class="desc">Shared CCI ↔ WebACARS flight packet</div></div>
          <div class="actions"><button type="button" class="back-link" onclick="showView('decs')">View</button></div>
        </div>
        <div id="allcommands-ffd-banner" class="ffd-banner" style="$ffd_banner_style">Sign Fit for Duty to unlock downloads.</div>
        <div class="doc-row">
          <div><div class="code">FFD</div><div class="desc" id="ffd-desc">$ffd_desc_html</div></div>
          <div class="actions">
            <span id="ffd-primary-action" class="primary-action">$ffd_action_html</span>
            <svg class="bookmark-icon" data-doc="FFD" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('FFD', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg>
          </div>
        </div>
        <div class="doc-row command-file-row" data-release-field="rls_pdf_b64" style="$eflightplan_row_style">
          <div><div class="code">EFLIGHT PLAN</div><div class="desc" id="eflightplan-desc">$eflightplan_desc_html</div></div>
          <div class="actions">
            <span id="eflightplan-primary-action" class="primary-action">$eflightplan_action_html</span>
            <svg class="bookmark-icon" data-doc="EFLIGHT PLAN" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('EFLIGHT PLAN', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg>
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('rls','eFlight Plan')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg>
          </div>
        </div>
        <div class="doc-row command-file-row" data-release-field="fi_pdf_b64" style="$fi_row_style">
          <div><div class="code">FI</div><div class="desc">Flight Details \u2013 GMT</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="FI" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('FI', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('fi','Flight Details \u2013 GMT')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="fil_pdf_b64" style="$fil_row_style">
          <div><div class="code">FIL</div><div class="desc">Flight Details \u2013 Local</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="FIL" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('FIL', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('fil','Flight Details \u2013 Local')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="loadplan_pdf_b64" style="$loadplan_row_style">
          <div><div class="code">LOADPLAN</div><div class="desc">Loadsheet &amp; Loadplan</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="LOADPLAN" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('LOADPLAN', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('loadplan','Loadsheet &amp; Loadplan')"><path d="M1 12s4-7 11-7 11 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="wb_pdf_b64" style="$wb_row_style">
          <div><div class="code">$wb_code</div><div class="desc">$wb_desc</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="WBD" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('WBD', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('wb','Weight &amp; Balance Data')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="wbr_pdf_b64" style="$wbr_row_style">
          <div><div class="code">WB</div><div class="desc">Weight &amp; Balance</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="WB" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('WB', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('wbr','Weight &amp; Balance')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="cabin_zone_pdf_b64" style="$cabin_zone_row_style">
          <div><div class="code">CZR</div><div class="desc">Cabin Zone Report</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="CZR" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('CZR', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('cabin_zone','Cabin Zone Report')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="notams_pdf_b64" style="$notams_row_style">
          <div><div class="code">AL*</div><div class="desc">Field Condition Report &amp; NOTAMs</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="AL*" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('AL*', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('notams','NOTAMs')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="field_report_pdf_b64" style="$field_report_row_style">
          <div><div class="code">FR</div><div class="desc">Field Reports</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="FR" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('FR', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('field_report','Field Reports')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row command-file-row" data-release-field="weather_pdf_b64" style="$weather_row_style">
          <div><div class="code">WX*</div><div class="desc">Winds &amp; Weather</div></div>
          <div class="actions"><svg class="bookmark-icon" data-doc="WX*" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="toggleBookmark('WX*', this)"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="viewDoc('weather','Winds &amp; Weather')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
        <div class="doc-row" style="display:none;">
          <div><div class="code">G*L/SS</div><div class="desc">Customers Requiring Special Services</div></div>
          <div class="actions"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" onclick="showToast('Not available \u2014 no data source for this document yet')"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg></div>
        </div>
      </div>
    </section>
    <section id="weather-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('allcommands')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1>Winds &amp; Weather</h1>
          <p>WX*$origin / WX*$destination</p>
        </div>
      </div>
      <div id="weather-body"></div>
    </section>

    <section id="saveddocs-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('overview')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1>Saved Docs</h1></div>
      </div>
        <div class="docs-refresh-actions">
          <button type="button" onclick="syncReleaseDocs(true)">Sync</button>
        </div>
      <div id="saveddocs-body"><p class="placeholder-note">No saved documents yet.</p></div>
    </section>

    <section id="doclocker-view" class="view ui-page">
      <div class="topbar root-header">
        <button type="button" class="profile-btn" aria-label="Account" onclick="showView('settings')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.700" aria-hidden="true"><circle cx="12" cy="12" r="11"/><circle cx="12" cy="9.300" r="3.400" fill="currentColor" stroke="none"/><path d="M5.800 17.600c.8-3 3.200-4.200 6.200-4.200s5.400 1.200 6.200 4.200z" fill="currentColor" stroke="none"/></svg></button>
        <div class="topbar-title"><h1>Docs</h1></div>
      </div>
      <div id="doclocker-body"></div>
    </section>

    <section id="messages-view" class="view ui-page">
      <div class="topbar root-header">
        <button type="button" class="profile-btn" aria-label="Account" onclick="showView('settings')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.700" aria-hidden="true"><circle cx="12" cy="12" r="11"/><circle cx="12" cy="9.300" r="3.400" fill="currentColor" stroke="none"/><path d="M5.800 17.600c.8-3 3.200-4.200 6.200-4.200s5.400 1.200 6.200 4.200z" fill="currentColor" stroke="none"/></svg></button>
        <div class="topbar-title"><h1>Messages</h1></div>
      </div>
      <div id="messages-body"></div>
      <div id="messages-pane"></div>
    </section>

    <section id="msgdetail-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('messages')" aria-label="Back to Messages"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1>Message</h1></div>
      </div>
      <div id="msgdetail-body"></div>
    </section>

    <section id="pdf-view" class="view">
      <div class="topbar">
        <button class="back-link" onclick="closePdfView()" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-actions" id="pdf-actions">
          <!-- The anchor still carries the download: it is the only one of
               these that has to BE a link, since a data:/blob: href is what
               actually saves the file. -->
          <a id="pdf-export-link" class="pdf-act" title="Download" aria-label="Download"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 01-2 2H5a2 2 0 01-2-2v-4"/><path d="M7 10l5 5 5-5"/><path d="M12 15V3"/></svg></a>
          <button type="button" id="pdf-print-btn" class="pdf-act" title="Print" aria-label="Print" onclick="printCurrentPdf()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9V2h12v7"/><path d="M6 18H4a2 2 0 01-2-2v-5a2 2 0 012-2h16a2 2 0 012 2v5a2 2 0 01-2 2h-2"/><path d="M6 14h12v8H6z"/></svg></button>
          <button type="button" id="pdf-share-btn" class="pdf-act" title="Share" aria-label="Share" onclick="shareCurrentPdf()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 16V3"/><path d="M8 7l4-4 4 4"/><path d="M4 14v5a2 2 0 002 2h12a2 2 0 002-2v-5"/></svg></button>
          <button type="button" id="pdf-more-btn" class="pdf-act" title="More" aria-label="More" aria-expanded="false" onclick="togglePdfMore()"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg></button>
        </div>
        <div id="pdf-more-menu" hidden>
          <button type="button" onclick="closeAllPdfTabs()">Close All Tabs</button>
          <button type="button" onclick="reloadCurrentPdf()">Reload Document</button>
        </div>
        <div class="topbar-title">
          <h1 id="pdf-view-title"></h1>
        </div>
      </div>
      <div id="pdf-tabs" class="pdf-tabs"></div>
      <div id="pdf-ffd-banner" class="ffd-banner" style="display:none;">Sign Fit for Duty to unlock downloads.</div>
      <div id="pdf-ack-bar" style="display:none;padding:11px 14px;background:var(--card);border-bottom:1px solid var(--border);align-items:center;gap:10px;">
        <span id="pdf-ack-text" style="font-size:12.5px;color:var(--label);flex:1;"></span>
        <button type="button" id="pdf-ack-btn" style="margin:0;padding:8px 14px;font-size:13px;">Acknowledge</button>
      </div>
      <div id="pdf-pages" style="background:#525659;margin:0 -16px;padding:12px 12px 32px;display:flex;flex-direction:column;align-items:center;gap:12px;"></div>
    </section>
    <section id="motlog-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('overview')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1>HI117 Scorecard</h1>
          
        </div>
      </div>
      <div id="hi117-log"><header><nav aria-label="Flight log"><button data-view="home">Home</button><button data-view="flights" aria-current="page">Flights</button></nav><button id="refresh">Refresh flights</button></header><main><h1 id="heading">Flights</h1><p id="notice" role="status" aria-live="polite"></p><section id="home" hidden></section><section id="flights"></section></main><dialog id="detail"><form method="dialog"><button class="close">Close</button></form><div id="flight-detail"></div></dialog></div>
      <details class="panel-card hi117-duty-panel"><summary>Limits &amp; duty</summary><div id="motlog-body"></div></details>
    </section>

    <section id="sign-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('allcommands')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1 id="sign-title">Sign eFlight Plan</h1>
          <p id="sign-status-line">Acknowledges receipt of the current release</p>
        </div>
      </div>
      <div class="search-block">
        <label>Sign below</label>
        <canvas id="sign-pad"></canvas>
        <div style="display:flex;gap:10px;margin-top:10px;">
          <button onclick="clearSignPad()" style="margin:0;background:var(--label);color:#fff;border:none;padding:10px 16px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;flex:0 0 auto;">Clear</button>
          <button id="sign-submit-btn" onclick="submitSignature()" style="margin:0;background:var(--blue);color:#fff;border:none;padding:10px 16px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;flex:1;">Sign &amp; Submit</button>
        </div>
        <div id="sign-msg" style="margin-top:10px;font-size:13px;color:var(--label);"></div>
      </div>
    </section>
    <section id="pairing-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="backToCalendar()" aria-label="Back to calendar"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1 id="schedule-title">Schedule</h1></div>
      </div>
      <div class="tabs">
        <button class="tab-btn" id="tab-library-btn" onclick="showScheduleTab('library')">Pairing Library</button>
        <button class="tab-btn" id="tab-layers-btn" onclick="showScheduleTab('layers')">Bid Layers</button>
        <button class="tab-btn" id="tab-network-btn" onclick="showScheduleTab('network')">Network</button>
      </div>
      <div id="tab-mytrip" class="tab-panel active">
        <div id="pairing-body"></div>
      </div>
      <div id="tab-library" class="tab-panel">
        <div id="library-crumb" style="padding:10px 14px;font-size:12.5px;color:var(--label);"></div>
        <div id="library-body"></div>
      </div>
      <div id="tab-layers" class="tab-panel">
        <div id="layers-body"></div>
      </div>
      <div id="tab-network" class="tab-panel"><div id="network-body"></div></div>
    </section>
    <section id="recovery-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="closeRecovery()" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1>Disruption &amp; Recovery</h1>
        </div>
      </div>
      <div id="recovery-body"></div>
    </section>

    <section id="release-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('overview')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1>Send to SimBrief</h1>
        </div>
      </div>
      <div class="sb-grid">
        <div class="sb-col">
          <div class="panel-card sb-card">
            <div class="panel-card-hdr">Flight</div>
            <label class="sb-row"><span>Airline</span><input id="sbgen-airline" type="text" autocapitalize="characters"></label>
            <label class="sb-row"><span>Flight number</span><input id="sbgen-fltnum" type="text" inputmode="numeric"></label>
            <label class="sb-row"><span>Origin</span><input id="sbgen-orig" type="text" placeholder="ZZZZ" autocapitalize="characters"></label>
            <label class="sb-row"><span>Destination</span><input id="sbgen-dest" type="text" placeholder="ZZZZ" autocapitalize="characters"></label>
            <label class="sb-row"><span>Date</span><input id="sbgen-date" type="date"></label>
            <label class="sb-row"><span>Departure (L)</span><input id="sbgen-time" type="time"></label>
          </div>
        </div>
        <div class="sb-col">
          <div class="panel-card sb-card">
            <div class="panel-card-hdr">Aircraft</div>
            <label class="sb-row"><span>Type<small id="sbgen-type-hint"></small></span><input id="sbgen-type" type="text" placeholder="B738" autocapitalize="characters"></label>
            <label class="sb-row"><span>Tail number</span><input id="sbgen-reg" type="text" autocapitalize="characters"></label>
            <label class="sb-row"><span>Passengers</span><input id="sbgen-pax" type="text" inputmode="numeric" value="$booked_pax"></label>
          </div>
          <div class="panel-card sb-card">
            <div class="panel-card-hdr">Planning</div>
            <label class="sb-row"><span>Alternate</span><input id="sbgen-altn" type="text" placeholder="Auto" autocapitalize="characters"></label>
            <label class="sb-row"><span>Cruise level</span><input id="sbgen-fl" type="text" placeholder="Auto" autocapitalize="characters"></label>
            <label class="sb-row"><span>Cost index</span><input id="sbgen-ci" type="text" placeholder="Auto" autocapitalize="characters"></label>
          </div>
        </div>
        <div class="sb-col">
          <div class="panel-card sb-card">
            <div class="panel-card-hdr"><span>Route</span><button id="aero-btn" class="sb-link" onclick="fetchAeroSuggestions()">FlightAware</button></div>
            <div class="sb-route"><textarea id="sbgen-route" rows="3" autocapitalize="characters" spellcheck="false"></textarea></div>
            <div id="aero-msg" class="sb-msg"></div>
            <div id="aero-results" style="display:none;">
              <div class="sb-row sb-static"><span>Suggested</span><span class="sb-val" id="aero-route-val">—</span></div>
              <div class="sb-row sb-static"><span>Gates</span><span class="sb-val"><span id="aero-gate-orig">—</span> / <span id="aero-gate-dest">—</span></span></div>
              <div class="sb-row sb-static"><span id="aero-applied" class="sb-applied"></span><button class="sb-link" onclick="applyAeroRoute()">Use route</button></div>
              <div id="aero-basis" class="sb-msg"></div>
            </div>
          </div>
          <div class="panel-card sb-card">
            <div class="panel-card-hdr">Release</div>
            <label class="sb-row"><span>Release format</span><select id="sb-ofp-format" onchange="saveSbReleaseFormat()">$sb_ofp_format_options</select></label>
            <label class="sb-row"><span>Performance</span><select id="sb-report-type" onchange="saveSbReleaseFormat()">$sb_report_type_options</select></label>
          </div>
        </div>
      </div>
      <div class="sb-actions">
        <button id="sbgen-btn" class="sb-primary" onclick="submitSimbriefGen()">Open in SimBrief Dispatch</button>
        <div id="sbgen-msg" class="sb-msg"></div>
      </div>
    </section>
    <section id="settings-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="backFromSettings()" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1>Settings</h1>
          
        </div>
      </div>
      <div class="search-block">
        <label for="release-user">SimBrief Username</label>
        <input id="release-user" type="text" placeholder="Your SimBrief username" value="$default_simbrief_user" onchange="saveSimbriefUser(this.value)">
      </div>
      <div class="search-block">
        <label>Auto-Sync with SimBrief</label>
        <div style="display:flex;gap:8px;">
          <button type="button" class="theme-opt" data-autosync-opt="on" onclick="setAutoSyncPref(true)">On</button>
          <button type="button" class="theme-opt" data-autosync-opt="off" onclick="setAutoSyncPref(false)">Off</button>
        </div>
        
      </div>
      <div class="search-block">
        <label for="aero-key">FlightAware AeroAPI Key</label>
        <input id="aero-key" type="password" placeholder="Your AeroAPI key" value="$aeroapi_key" onchange="saveAeroApiKey(this.value)">
      </div>
      <div class="search-block">
        <label for="tz-select">Timezone (for MOT)</label>
        <select id="tz-select" onchange="saveTimezone(this.value)">$timezone_options</select>
        
      </div>
      <div class="search-block">
        <label for="ofp-format-select">Release Format</label>
        <select id="ofp-format-select" onchange="saveReleaseFormat()">$ofp_format_options</select>
        
        <label for="report-type-select" style="margin-top:14px;display:block;">Performance Sheet</label>
        <select id="report-type-select" onchange="saveReleaseFormat()">$report_type_options</select>
        
      </div>
      <div class="search-block">
        <label>Appearance</label>
        <div style="display:flex;gap:8px;">
          <button type="button" class="theme-opt" data-theme-opt="light" onclick="setThemePref('light')">Light</button>
          <button type="button" class="theme-opt" data-theme-opt="auto" onclick="setThemePref('auto')">Auto</button>
          <button type="button" class="theme-opt" data-theme-opt="dark" onclick="setThemePref('dark')">Dark</button>
        </div>
      </div>
      <div class="search-block">
        <label for="pw-current">Change Password</label>
        <input id="pw-current" type="password" placeholder="Current password" autocomplete="current-password">
        <input id="pw-new" type="password" placeholder="New password (min. 8 characters)" autocomplete="new-password" style="margin-top:8px;">
        <button type="button" onclick="changePassword()" style="margin-top:10px;width:100%;background:var(--blue);color:#fff;border:none;padding:10px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;">Update Password</button>
        <div id="password-msg" style="margin-top:8px;font-size:12.5px;color:var(--label);"></div>
      </div>
      <div id="admin-entry" class="search-block" style="display:none;">
        <label>Admin</label>
        <button type="button" onclick="showView('admin')" style="margin-top:4px;width:100%;background:var(--bg);color:var(--blue);border:1px solid var(--border);padding:10px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;">Crew &amp; Document Stats</button>
      </div>
      <form method="POST" action="/logout" class="panel-card settings-signout"><button type="submit" class="trip-row destructive">Sign Out</button></form>
      <div id="settings-msg" class="placeholder-note"></div>
      <div style="text-align:center;padding:18px 0 4px;font-size:12px;color:var(--label);">Version $app_version</div>
    </section>
    <section id="admin-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('settings')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1>Crew &amp; Documents</h1></div>
      </div>
      <div id="admin-body"></div>
    </section>
    <section id="confirm-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="showView('overview')" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title">
          <h1>Flight $flight_designator</h1>
          
        </div>
      </div>
      <div class="status-bar"><span>SEQ $seq</span><span>$date</span></div>
      <div class="flight-summary">
        <div class="fnum">$flight_designator</div>
        <div class="col"><span>$origin</span><span>$destination</span></div>
        <div class="col"><span>$dep_date</span><span>$arr_date</span></div>
        <div class="col"><strong>Scheduled</strong><span>Out $sched_out</span><span>In $sched_in</span></div>
        <div class="col highlight"><strong>Estimated</strong><span>Out $est_out</span><span>In $est_in</span></div>
      </div>
      <div class="release-review">
        <dl class="release-weights" aria-label="Planned weights in pounds">
          <div><dt>Zero fuel · lb</dt><dd data-release-summary="planned_zfw_lbs">$planned_zfw_lbs</dd></div>
          <div><dt>Takeoff · lb</dt><dd data-release-summary="planned_tow_lbs">$planned_tow_lbs</dd></div>
          <div><dt>Landing · lb</dt><dd data-release-summary="planned_ldw_lbs">$planned_ldw_lbs</dd></div>
        </dl>
        <div class="release-route"><strong>Route</strong><p data-release-summary="route">$release_route_summary</p></div>
        <section aria-labelledby="dispatch-tps-heading">
          <h2 id="dispatch-tps-heading" class="takeoff-heading">Takeoff performance</h2>
          <div class="search-row">
            <div class="search-block"><label for="dispatch-tps-runway">Departure runway</label>
              <select id="dispatch-tps-runway" disabled><option value="">Detect from result</option></select>
            </div>
            <div class="search-block"><label for="dispatch-tps-taxiway">Intersection</label>
              <select id="dispatch-tps-taxiway" disabled><option value="">Detect from result</option></select>
            </div>
          </div>
          <div id="dispatch-tora-list" class="tora-list" hidden></div>
          <p id="dispatch-intersection-status" class="release-hint" role="status">Loading departure options…</p>
          <label for="dispatch-tps-override">Calculator result (optional)</label>
          <p class="release-hint" id="dispatch-tps-hint">Paste the complete SimBrief Takeoff Performance result in thousands of pounds. CCI applies it to the matching TPS runway when you generate the release.</p>
          <textarea id="dispatch-tps-override" aria-describedby="dispatch-tps-hint dispatch-tps-draft" maxlength="8192"
                    spellcheck="false" autocomplete="off" placeholder="TAKEOFF PERFORMANCE"></textarea>
          <div class="takeoff-actions">
            <button class="docs-btn" type="button" id="dispatch-tps-paste">Paste result</button>
            <button class="docs-btn" type="button" id="dispatch-tps-clear">Clear draft</button>
            <span id="dispatch-tps-draft" class="release-hint" role="status"></span>
          </div>
          <p id="dispatch-tps-preview-status" class="release-hint" role="status"></p>
          <div id="dispatch-tps-preview" class="takeoff-preview" hidden></div>
        </section>
      </div>
      <div style="padding:14px;background:var(--card);">
        <button class="docs-btn" id="release-gen-btn" style="border-radius:5px;" onclick="generateRelease(_releaseOnFile)">Generate Release</button>
        <div id="release-status" role="status" style="margin-top:10px;font-size:13px;color:var(--label);"></div>
        <div id="release-downloads" style="display:none;margin-top:10px;gap:10px;flex-wrap:wrap;">
          <a id="release-rls-link" style="display:none;background:var(--blue);color:#fff;text-decoration:none;padding:9px 14px;border-radius:5px;font-size:13px;font-weight:600;">Download RLS PDF</a>
          <a id="release-wb-link" style="display:none;background:var(--blue-dark);color:#fff;text-decoration:none;padding:9px 14px;border-radius:5px;font-size:13px;font-weight:600;">Download W&amp;B PDF</a>
        </div>
        <!-- Regenerating used to be a text link buried mid-sentence in the
             status line, and only rendered on the branch where FFD was
             already signed — so the one time you most want a fresh release,
             with the paperwork not yet signed, it was not on screen at all.
             It is its own control now, shown whenever a release exists. -->
        <button id="confirm-continue-btn" style="display:none;margin-top:10px;width:100%;background:var(--label);color:#fff;border:none;padding:11px;border-radius:5px;font-size:14px;font-weight:600;cursor:pointer;" onclick="showView('overview')">Continue to Flight</button>
      </div>
    </section>
    <section id="more-view" class="view ui-page">
      <div class="topbar root-header">
        <button type="button" class="profile-btn" aria-label="Account" onclick="showView('settings')"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.700" aria-hidden="true"><circle cx="12" cy="12" r="11"/><circle cx="12" cy="9.300" r="3.400" fill="currentColor" stroke="none"/><path d="M5.800 17.600c.8-3 3.200-4.200 6.200-4.200s5.400 1.200 6.200 4.200z" fill="currentColor" stroke="none"/></svg></button>
        <div class="topbar-title"><h1>More</h1></div>
      </div>
      <div class="panel-card">
        <button type="button" class="fleet-entry" onclick="showView('station-clocks')"><span class="fleet-entry-title">Station clocks</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button type="button" class="fleet-entry" onclick="showView('fleet')"><span class="fleet-entry-title">Fleet directory</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button type="button" class="fleet-entry" onclick="window.location.href='/schedule?tab=library'"><span class="fleet-entry-title">Pairing library</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button type="button" class="fleet-entry" onclick="window.location.href='/schedule?tab=layers'"><span class="fleet-entry-title">Bid layers</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button type="button" class="fleet-entry" onclick="window.location.href='/schedule?tab=network'"><span class="fleet-entry-title">Network</span><span class="home-chevron" aria-hidden="true">›</span></button>
        <button type="button" class="fleet-entry" onclick="showView('settings')"><span class="fleet-entry-title">Settings</span><span class="home-chevron" aria-hidden="true">›</span></button>
      </div>
    </section>
    <section id="station-clocks-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="backFromStationClocks()" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1>Station Clocks</h1></div>
      </div>
      <div id="station-clocks-body"></div>
    </section>
    <section id="fleet-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="backFromFleet()" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1 id="fleet-title">Fleet</h1></div>
      </div>
      <div class="fleet-controls" role="group" aria-label="Operator">
        <button type="button" class="fleet-segment active" data-fleet-operator="NAC" onclick="selectFleetOperator('NAC')">NAC</button>
        <button type="button" class="fleet-segment" data-fleet-operator="EMY" onclick="selectFleetOperator('EMY')">EMY</button>
      </div>
      <input id="fleet-search" class="fleet-search" type="search" aria-label="Search fleet directory" placeholder="Search tail, registration, type, or fleet code" autocomplete="off" oninput="queueFleetSearch()">
      <div id="fleet-results" class="panel-card"><div class="fleet-empty">Loading fleet…</div></div>
    </section>
    <section id="decs-view" class="view ui-page">
      <div class="topbar">
        <button type="button" class="back-link" onclick="showView('allcommands')" aria-label="Back">Back</button>
        <div class="topbar-title"><h1>DECS Packet</h1></div>
      </div>
      <div class="panel-card" style="padding:16px;">
        <p>Shared flight data from CCI and WebACARS.</p>
        <p id="decs-status" role="status" aria-live="polite">Loading packet…</p>
        <dl id="decs-summary"></dl>
        <button type="button" class="docs-btn" onclick="loadDecsPacket()">Refresh Packet</button>
        <a id="decs-download" style="display:none;" href="#">Download DECS Packet XML</a>
        <details><summary>Full packet XML</summary><pre id="decs-json" style="white-space:pre-wrap;overflow-wrap:anywhere;max-height:60vh;overflow:auto;"></pre></details>
      </div>
    </section>
    <section id="aircraft-view" class="view ui-page">
      <div class="topbar">
        <button class="back-link" onclick="backFromAircraft()" aria-label="Back"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round" style="width:13px;height:20px;"><path d="M15 18l-6-6 6-6"/></svg></button>
        <div class="topbar-title"><h1>Aircraft Details</h1></div>
      </div>
      <div id="aircraft-detail"><div class="fleet-empty">Loading aircraft…</div></div>
    </section>
  </main>
  <nav class="tabbar" aria-label="Primary">
    <button class="navtab active" id="tab-overview" onclick="navTab('overview')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 10c0 6-8 12-8 12s-8-6-8-12a8 8 0 0 1 16 0z"/><path d="M9 10l2 2 4-4"/></svg>
      <span>Overview</span>
    </button>
    <button class="navtab" id="tab-schedule" onclick="navTab('pairing')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16.5" rx="3"/><path d="M3 7.2h18" stroke-width="4"/><path d="M7.5 12.6h.01M12 12.6h.01M16.5 12.6h.01M7.5 16.6h.01M12 16.6h.01M16.5 16.6h.01"/></svg>
      <span>Schedule</span>
    </button>
    <button class="navtab" id="tab-messages" onclick="navTab('messages')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15a2 2 0 0 1-2 2h-8l-4 4v-4H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/><path d="M7.5 8h9M7.5 12h6"/></svg>
      <span>Messages</span>
    </button>
    <button class="navtab" id="tab-docs" onclick="navTab('doclocker')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 3h7l5 5v13H7z"/><path d="M14 3v5h5"/><path d="M9.5 13h5M9.5 16h5"/></svg>
      <span>Docs</span>
    </button>
    <button class="navtab" id="tab-more" onclick="navTab('more')">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/></svg>
      <span>More</span>
    </button>
  </nav>
</div>
<div id="aircraft-modal" class="fleet-modal" hidden role="dialog" aria-modal="true" aria-labelledby="aircraft-modal-title">
  <div class="fleet-modal-scrim" onclick="closeAircraftModal()"></div>
  <div class="fleet-modal-sheet">
    <div class="fleet-modal-header">
      <h2 id="aircraft-modal-title">Aircraft Details</h2>
      <button type="button" class="fleet-modal-close" onclick="closeAircraftModal()" aria-label="Close">&times;</button>
    </div>
    <div id="aircraft-modal-detail"><div class="fleet-empty">Loading aircraft…</div></div>
  </div>
</div>
<div id="fleet-lightbox" class="fleet-lightbox" hidden role="dialog" aria-modal="true" aria-label="Aircraft image" onclick="closeFleetImage()">
  <button type="button" class="fleet-lightbox-close" onclick="closeFleetImage()" aria-label="Close image">&times;</button>
  <img id="fleet-lightbox-image" alt="" onclick="event.stopPropagation()">
</div>
<!-- onerror still removes the <img> outright rather than painting a broken
     image, and .lo-mark's size is its own, so a missing asset costs the bear
     and nothing else — no layout shift. It starts hidden and is revealed on
     load, so the broken state is never painted even for a frame. -->
<div id="load-overlay" hidden role="status" aria-live="polite" aria-label="Loading">
  <div class="lo-scrim"></div>
  <div class="lo-center">
    <div class="lo-mark"><img id="lo-bear" src="/static/nac-bear.png" alt="" hidden onload="this.hidden=false" onerror="this.remove()"></div>
    <div class="lo-spinner"></div>
  </div>
</div>
<div id="toast"></div>
<script>
const LEG_ID = "$leg_id";
// The AeroAPI lookup already stored on this leg, or null. Present so
// opening a leg -- or coming back to one after a regenerate -- repaints
// the panel for free instead of calling a paid API again.
const AERO_SUGGESTION = $aero_suggestion_json;
const LEG_FLIGHT_NUMBER = "$flight_number";
const LEG_FLIGHT_DESIGNATOR = "$flight_designator";
const LEG_DISPATCH_AIRLINE = $dispatch_airline_json;
const LEG_ORIGIN = "$origin";
const LEG_DESTINATION = "$destination";
const LEG_ROUTE = "$route";
const LEG_FORE_FLIGHT_ROUTE = "$foreflight_route_js";
const LEG_TAIL_NUMBER = "$tail_number";
const LEG_CRUISE_TAS = "$cruise_tas_js";
const LEG_AVG_FUEL_FLOW = "$avg_fuel_flow_js";
const LEG_FUEL_FLOW_UNITS = "$fuel_flow_units_js";
const LEG_CRUISE_ALTITUDE = "$cruise_altitude_js";
const LEG_ETD_ZULU = "$etd_zulu_js";
const LEG_FIN = "$fin";
const LEG_SELCAL = "$selcal_js";
const LEG_FLEET_OPERATOR = "$fleet_operator";
const LEG_SCHED_OUT = "$sched_out";
const LEG_EST_OUT = "$est_out";
const LEG_FLEET_TYPE = "$fleet_lookup_code";
const LEG_FLEET_TYPE_ICAO = "$fleet_type_icao";
const LEG_BOOKED_PAX = "$booked_pax";
const LEG_EQUIPMENT_TYPE = "$equipment_type";
const LEG_ORIGIN_ICAO = "$origin_icao";
const LEG_DESTINATION_ICAO = "$destination_icao";
const LEG_DEP_DATE = "$dep_date";
const LEG_ARR_DATE = "$arr_date";
const LEG_SCHED_IN = "$sched_in";
const LEG_BOOKMARKED_DOCS = $bookmarked_docs_json;
// DECS pages this release format never issues. Hiding the All Commands
// rows alone was not enough: a page bookmarked while the leg was on
// MASTERLOG stays in Saved Docs, so the pilot could still open a document
// a JetPlan release will never generate.
const DECS_HIDDEN_DOCS = $decs_hidden_json;
const DELAY_CODES = $delay_codes_json;
const LEG_PENDING_DATE_SLIP = $pending_date_slip_json;
// Settings is now reachable from every view (the global gear, not just
// Overview's own topbar) — its own back chevron needs to return to
// whichever view was actually active, not a hardcoded 'overview'. Simple
// one-slot memory rather than a real history stack: fine since Settings
// is always a dead-end detour, never itself a jumping-off point to a
// third view.
let _preSettingsView = 'overview';
// iPad landscape: External Apps starts just below the tab bar, so the
// first screen ends with Mandatory off time as on mobileCCI.
function placeExtApps(){
  const c = document.getElementById('ov-ext-card');
  if(!c) return;
  c.style.marginTop = '';
  if(!c.offsetParent || !matchMedia('(orientation: landscape) and (min-width: 900px)').matches) return;
  const pane = c.closest('.split-left');
  const tab = document.querySelector('.tabbar');
  const fold = tab ? tab.getBoundingClientRect().top : window.innerHeight;
  const top = c.getBoundingClientRect().top;
  const gap = fold + 8 - top - pane.scrollTop;
  if(gap > 0) c.style.marginTop = gap + 'px';
}
// Back from a sequence returns to whichever root opened it.
if(!LEG_ID) sessionStorage.setItem('cci_root', '/schedule');
document.getElementById('seq-back').href = sessionStorage.getItem('cci_root') || '/';
if(LEG_ID && document.getElementById('overview-view').classList.contains('active')){
  document.getElementById('tab-overview').classList.remove('active');
  document.getElementById('tab-schedule').classList.add('active');
}
window.addEventListener('resize', placeExtApps);
window.addEventListener('load', placeExtApps);
function showView(view){
  if(!document.getElementById(view + '-view')) view = LEG_ID ? 'overview' : 'pairing';
  const sectionHeading = document.getElementById(view + '-view').querySelector('.topbar h1');
  document.title = (sectionHeading ? sectionHeading.textContent.trim() + ' – ' : '') + 'MobileCCI';
  if(view === 'settings'){
    const activeSection = document.querySelector('.view.active');
    if(activeSection && activeSection.id !== 'settings-view'){
      _preSettingsView = activeSection.id.replace('-view', '');
    }
  }
  document.getElementById('overview-view').classList.toggle('active', view==='overview');
  document.getElementById('allcommands-view').classList.toggle('active', view==='allcommands');
  document.getElementById('release-view').classList.toggle('active', view==='release');
  document.getElementById('confirm-view').classList.toggle('active', view==='confirm');
  if(view === 'confirm' && LEG_ID) refreshReleaseSummary();
  document.getElementById('pdf-view').classList.toggle('active', view==='pdf');
  document.getElementById('motlog-view').classList.toggle('active', view==='motlog');
  document.getElementById('msgdetail-view').classList.toggle('active', view==='msgdetail');
  document.getElementById('sign-view').classList.toggle('active', view==='sign');
  document.getElementById('pairing-view').classList.toggle('active', view==='pairing');
  document.getElementById('recovery-view').classList.toggle('active', view==='recovery');
  document.getElementById('weather-view').classList.toggle('active', view==='weather');
  document.getElementById('doclocker-view').classList.toggle('active', view==='doclocker');
  document.getElementById('saveddocs-view').classList.toggle('active', view==='saveddocs');
  document.getElementById('messages-view').classList.toggle('active', view==='messages');
  document.getElementById('settings-view').classList.toggle('active', view==='settings');
  document.getElementById('admin-view').classList.toggle('active', view==='admin');
  document.getElementById('more-view').classList.toggle('active', view==='more');
  document.getElementById('fleet-view').classList.toggle('active', view==='fleet');
  document.getElementById('station-clocks-view').classList.toggle('active', view==='station-clocks');
  if(view === 'overview') requestAnimationFrame(placeExtApps);
  document.getElementById('aircraft-view').classList.toggle('active', view==='aircraft');
  document.getElementById('decs-view').classList.toggle('active', view==='decs');
  // An open sequence, and everything reached from it, belongs to Schedule.
  document.getElementById('tab-overview').classList.remove('active');
  document.getElementById('tab-schedule').classList.toggle('active', view==='pairing' || view==='recovery' ||
    (!!LEG_ID && ['overview','allcommands','saveddocs','weather','motlog','sign','decs','pdf'].includes(view)));
  document.getElementById('tab-docs').classList.toggle('active', view==='doclocker');
  document.getElementById('tab-messages').classList.toggle('active', view==='messages');
  // Release/Confirm are still only reached through the More tab; Settings
  // moved to the topbar gear icon (mobileCCI's five-tab bar has no
  // dedicated Release icon, but does put settings at top right, not
  // under More).
  document.getElementById('tab-more').classList.toggle('active', view==='release' || view==='confirm' || view==='more' || view==='fleet' || view==='aircraft' || view==='station-clocks');
  (document.querySelector('.main') || window).scrollTo(0,0);
  if(view === 'release') initReleaseView();
  if(view === 'confirm') initConfirmView();
  if(view === 'decs') loadDecsPacket();
  if(view === 'sign') initSignPad();
  if(view === 'settings'){
    updateThemeButtons(); updateAutoSyncButtons();
    // Entry point only exists for admins — hidden by default so a
    // non-admin never sees a control that would 403 on them.
    const ae = document.getElementById('admin-entry');
    if(ae) ae.style.display = IS_ADMIN ? '' : 'none';
  }
  if(view === 'admin') initAdminView();
  if(view === 'saveddocs') initSavedDocs();
  if(view === 'messages') initMessages();
  // Exempt on Docs and the PDF viewer, so every view change has to
  // re-evaluate — leaving those puts the lock back up.
  paintDocAckBanner();
  if(view === 'doclocker') initDocLocker();
  if(view === 'pairing') initPairingView();
  if(view === 'overview') initOverviewPills();
  if(view === 'fleet') initFleetDirectory();
  if(view === 'station-clocks'){
    if(document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => initStationClocks(), {once:true});
    else initStationClocks();
  }
  if(view === 'weather' && !_weatherLoaded) loadWeather();
}
// Schedule is now a leg-independent root (see /schedule) — its tabbar
// button always navigates there via a real page load, never an in-page
// showView() toggle, so its own back chevron never has a specific leg to
// dump you back into. The other tabs stay in-page IF this page already
// has a real leg loaded; from the leg-independent /schedule page itself
// (LEG_ID empty) they fall back to Home, which is schedule-independent
// and leg-aware (Current Flight tile) — there's nothing sensible for
// Overview/Messages/Docs to show without a leg.
function navTab(view){
  if(view === 'pairing'){ window.location.href = '/schedule'; return; }
  if(view === 'overview'){ window.location.href = '/'; return; }
  // Company docs aren't scoped to a leg — Docs has its own root, so this
  // tab works with no leg loaded instead of bouncing to Home like the
  // genuinely leg-scoped tabs do.
  if(view === 'doclocker' && !LEG_ID){ window.location.href = '/docs'; return; }
  // More (Station Clocks, Fleet) and Messages are not scoped to a leg either.
  if(view === 'more') _moreVisited = true;
  showView(view);
}
let _moreVisited = (new URLSearchParams(location.search).get("view") || "$default_view") === "more";
function backFromStationClocks(){
  if(!LEG_ID && !_moreVisited){ window.location.href = '/'; return; }
  showView('more');
}
function backFromFleet(){
  if(_fleetTypeCode){
    _fleetTypeCode = '';
    const search = document.getElementById('fleet-search');
    if(search) search.value = '';
    loadFleetDirectory();
    return;
  }
  if(!LEG_ID && !_moreVisited){ window.location.href = '/'; return; }
  showView('more');
}
// Settings' own back chevron — go to whichever view was actually active
// before Settings (see _preSettingsView, set in showView()), not a fixed
// 'overview'. The one case _preSettingsView can't capture is arriving
// straight into Settings on page load (Home's gear links to
// /schedule?view=settings) — nothing was "active" yet to remember, so
// that still defaults to 'overview', which only makes sense with a real
// leg; on the leg-independent page it means Home instead.
function backFromSettings(){
  if(!LEG_ID && _preSettingsView === 'overview'){ window.location.href = '/'; return; }
  showView(_preSettingsView);
}

let _fleetOperator = (LEG_FLEET_OPERATOR === 'EMY') ? 'EMY' : 'NAC';
let _fleetSearchTimer = null;
let _fleetTypeCode = '';
let _fleetDirectoryRevision = 0, _aircraftDetailRevision = 0, _fleetDirectoryReady = false;
let _fleetModalReturnFocus = null, _fleetImageReturnFocus = null;

function fleetEsc(value){
  return String(value === null || value === undefined || value === '' ? '—' : value)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}

function fleetImageUrl(filename){
  return filename ? '/fleet/images/' + encodeURIComponent(filename) : '';
}

function backFromAircraft(){ showView('fleet'); }

function openCurrentAircraftDetails(){
  if(!LEG_FLEET_OPERATOR){ showToast('Fleet details are available for NAC and EMY flights.'); return; }
  openAircraftDetails({
    operator: LEG_FLEET_OPERATOR,
    fin: LEG_FIN,
    registration: LEG_TAIL_NUMBER,
    fleet_code: LEG_FLEET_TYPE,
    icao_type: LEG_FLEET_TYPE_ICAO,
    selcal_code: LEG_SELCAL,
  });
}

async function openAircraftDetails(params){
  const revision = ++_aircraftDetailRevision;
  _fleetModalReturnFocus = document.activeElement;
  const modal = document.getElementById('aircraft-modal');
  const target = document.getElementById('aircraft-modal-detail');
  modal.hidden = false;
  document.body.classList.add('fleet-modal-open');
  target.innerHTML = '<div class="fleet-empty">Loading aircraft…</div>';
  modal.querySelector('.fleet-modal-close').focus();
  try{
    const query = new URLSearchParams(params);
    const response = await fetch('/fleet/match?' + query.toString());
    const data = await response.json();
    if(revision !== _aircraftDetailRevision || modal.hidden) return;
    if(!response.ok){ target.innerHTML = '<div class="fleet-empty">' + fleetEsc(data.error || 'Aircraft not found.') + '</div>'; return; }
    renderAircraftDetail(data);
  }catch(error){
    if(revision !== _aircraftDetailRevision || modal.hidden) return;
    target.innerHTML = '<div class="fleet-empty">Could not load aircraft details.</div>';
  }
}

function renderAircraftDetail(data){
  const target = document.getElementById('aircraft-modal-detail');
  const fleetOnly = data.match_scope === 'fleet';
  const identity = fleetOnly
    ? fleetEsc(data.operator) + ' fleet ' + fleetEsc(data.fleet_code)
    : 'Tail ' + fleetEsc(data.tail) + ' · ' + fleetEsc(data.registration);
  const image = data.image_file
    ? '<img src="' + fleetImageUrl(data.image_file) + '" alt="' + fleetEsc(data.aircraft_name) + '" onerror="this.remove()">'
    : '<span class="fleet-empty">No fleet image available</span>';
  const notes = [data.notes, data.notes_2].filter(Boolean).join(' · ');
  const attributes = fleetOnly
    ? [['Fleet',data.fleet_name],['Sub Fleet',data.sub_fleet],['DECS EQ CODE',data.fleet_code],['Sceptre Fleet',data.sceptre_fleet],['ICAO Type',data.icao_type],['Variant',data.variant],['Configuration',data.configuration],['Engine',data.engine],['Aircraft',data.aircraft_count]]
    : [['Total Ship Cycles',data.total_ship_cycles],['Total Ship Time',data.total_ship_time],['Registration',data.registration],['SELCAL Code',data.selcal_code],['Fleet',data.fleet_name],['Sub Fleet',data.sub_fleet],['Sceptre Fleet',data.sceptre_fleet],['DECS EQ CODE',data.fleet_code],['Tail',data.tail],['MSN',data.msn],['ICAO Type',data.icao_type],['Variant',data.variant],['Configuration',data.configuration],['Engine',data.engine]];
  target.innerHTML =
    '<div class="aircraft-hero">' +
      '<button type="button" class="aircraft-hero-image" id="aircraft-modal-image"' + (data.image_file ? '' : ' disabled') + '>' + image + '</button>' +
      '<div class="aircraft-hero-copy"><h2>' + fleetEsc(data.aircraft_name) + '</h2>' +
      '<p>' + identity + (fleetOnly ? ' · Fleet information' : '') + '</p></div>' +
    '</div>' +
    '<div class="aircraft-attributes-title">Additional Aircraft Attributes</div>' +
    '<div class="aircraft-attributes">' + attributes.map(pair =>
      '<div class="aircraft-attribute-row"><span class="aircraft-attribute-label">' + fleetEsc(pair[0]) + '</span>' +
      '<span class="aircraft-attribute-value">' + fleetEsc(pair[1] || '—') + '</span></div>'
    ).join('') +
    (notes ? '<div class="aircraft-attribute-row wide"><span class="aircraft-attribute-label">Notes</span><span class="aircraft-attribute-value">' + fleetEsc(notes) + '</span></div>' : '') +
    '</div>';
  const imageButton = document.getElementById('aircraft-modal-image');
  if(imageButton && data.image_file){
    imageButton.onclick = () => openFleetImage(data.image_file, data.aircraft_name);
  }
}

function closeAircraftModal(){
  ++_aircraftDetailRevision;
  document.getElementById('aircraft-modal').hidden = true;
  document.body.classList.remove('fleet-modal-open');
  if(_fleetModalReturnFocus && _fleetModalReturnFocus.isConnected) _fleetModalReturnFocus.focus();
}

function openFleetImage(filename, alt){
  if(!filename) return;
  _fleetImageReturnFocus = document.activeElement;
  const lightbox = document.getElementById('fleet-lightbox');
  const image = document.getElementById('fleet-lightbox-image');
  image.src = fleetImageUrl(filename);
  image.alt = alt || 'Aircraft';
  lightbox.hidden = false;
  document.body.classList.add('fleet-modal-open');
  lightbox.querySelector('.fleet-lightbox-close').focus();
}

function closeFleetImage(){
  const lightbox = document.getElementById('fleet-lightbox');
  lightbox.hidden = true;
  document.getElementById('fleet-lightbox-image').removeAttribute('src');
  if(_fleetImageReturnFocus && _fleetImageReturnFocus.isConnected) _fleetImageReturnFocus.focus();
  if(document.getElementById('aircraft-modal').hidden){
    document.body.classList.remove('fleet-modal-open');
  }
}

function selectFleetOperator(operator){
  clearTimeout(_fleetSearchTimer);
  _fleetOperator = operator === 'EMY' ? 'EMY' : 'NAC';
  _fleetTypeCode = '';
  const search = document.getElementById('fleet-search');
  if(search) search.value = '';
  document.querySelectorAll('[data-fleet-operator]').forEach(button => {
    button.classList.toggle('active', button.dataset.fleetOperator === _fleetOperator);
    button.setAttribute('aria-pressed', String(button.dataset.fleetOperator === _fleetOperator));
  });
  loadFleetDirectory();
}

function queueFleetSearch(){
  ++_fleetDirectoryRevision;
  _fleetTypeCode = '';
  clearTimeout(_fleetSearchTimer);
  _fleetSearchTimer = setTimeout(loadFleetDirectory, 250);
}

function initFleetDirectory(){
  if(!_fleetDirectoryReady){ _fleetDirectoryReady = true; selectFleetOperator(_fleetOperator); }
  else loadFleetDirectory();
}

async function loadFleetDirectory(){
  clearTimeout(_fleetSearchTimer);
  const revision = ++_fleetDirectoryRevision;
  const results = document.getElementById('fleet-results');
  const search = document.getElementById('fleet-search');
  if(!results || !search) return;
  results.innerHTML = '<div class="fleet-empty">Loading fleet…</div>';
  try{
    const query = new URLSearchParams({operator:_fleetOperator, q:search.value.trim()});
    if(_fleetTypeCode) query.set('fleet_code', _fleetTypeCode);
    const response = await fetch('/fleet/catalog?' + query.toString());
    const data = await response.json();
    if(revision !== _fleetDirectoryRevision) return;
    if(!response.ok){ results.innerHTML = '<div class="fleet-empty">' + fleetEsc(data.error || 'Fleet unavailable.') + '</div>'; return; }
    renderFleetResults(data.items || [], data.mode, data.fleet_code || '');
  }catch(error){
    if(revision !== _fleetDirectoryRevision) return;
    results.innerHTML = '<div class="fleet-empty">Could not load the fleet directory.</div>';
  }
}

function renderFleetResults(items, mode, fleetCode){
  const results = document.getElementById('fleet-results');
  results.replaceChildren();
  const title = document.getElementById('fleet-title');
  if(title) title.textContent = fleetCode ? fleetCode + ' Aircraft' : 'Fleet';
  if(fleetCode){
    const summary = document.createElement('div');
    summary.className = 'fleet-type-summary';
    summary.innerHTML = '<div><strong>DECS EQ CODE ' + fleetEsc(fleetCode) + '</strong><br><span>' + items.length + ' aircraft</span></div>' +
      '<button type="button" class="fleet-type-back">All fleet types</button>';
    summary.querySelector('button').onclick = () => { _fleetTypeCode = ''; loadFleetDirectory(); };
    results.appendChild(summary);
  }
  if(!items.length){ results.innerHTML = '<div class="fleet-empty">No aircraft matched that search.</div>'; return; }
  items.forEach(item => {
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'fleet-entry';
    if(item.image_file){
      const image = document.createElement('img');
      image.className = 'fleet-thumb';
      image.src = fleetImageUrl(item.image_file);
      image.alt = item.aircraft_name || 'Aircraft';
      image.onerror = () => image.remove();
      image.onclick = event => { event.stopPropagation(); openFleetImage(item.image_file, item.aircraft_name); };
      button.appendChild(image);
    }
    const copy = document.createElement('div');
    copy.className = 'fleet-entry-copy';
    const title = document.createElement('div');
    title.className = 'fleet-entry-title';
    title.textContent = mode === 'groups'
      ? item.fleet_code + ' · ' + item.aircraft_name
      : (item.tail || '—') + ' · ' + (item.registration || item.aircraft_name);
    const sub = document.createElement('div');
    sub.className = 'fleet-entry-sub';
    sub.textContent = mode === 'groups'
      ? item.aircraft_count + ' aircraft · ' + (item.configuration || item.icao_type)
      : item.fleet_code + ' · ' + item.variant + ' · ' + item.configuration;
    copy.append(title, sub);
    button.appendChild(copy);
    const chevron = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    chevron.setAttribute('class', 'fleet-entry-chevron');
    chevron.setAttribute('viewBox', '0 0 24 24');
    chevron.setAttribute('fill', 'none');
    chevron.setAttribute('stroke', 'currentColor');
    chevron.setAttribute('stroke-width', '2.5');
    const path = document.createElementNS('http://www.w3.org/2000/svg', 'path');
    path.setAttribute('d', 'M9 18l6-6-6-6');
    chevron.appendChild(path);
    button.appendChild(chevron);
    button.onclick = () => {
      if(mode === 'groups'){
        _fleetTypeCode = item.fleet_code;
        const search = document.getElementById('fleet-search');
        if(search) search.value = '';
        loadFleetDirectory();
      }else{
        openAircraftDetails({operator:item.operator, fin:item.tail || '', registration:item.registration || '', fleet_code:item.fleet_code, icao_type:item.icao_type || ''});
      }
    };
    results.appendChild(button);
  });
}

document.addEventListener('keydown', event => {
  const lightbox = document.getElementById('fleet-lightbox');
  const aircraft = document.getElementById('aircraft-modal');
  const modal = !lightbox.hidden ? lightbox : !aircraft.hidden ? aircraft : null;
  if(!modal) return;
  if(event.key === 'Escape'){
    event.preventDefault();
    if(modal === lightbox) closeFleetImage(); else closeAircraftModal();
  }
  if(event.key === 'Tab'){
    const buttons = Array.from(modal.querySelectorAll('button:not([disabled]), a[href], input, select, [tabindex="0"]')).filter(el => el.getClientRects().length);
    if(!buttons.length) return;
    const first = buttons[0], last = buttons[buttons.length - 1];
    if(event.shiftKey && (document.activeElement === first || !modal.contains(document.activeElement))){ event.preventDefault(); last.focus(); }
    else if(!event.shiftKey && (document.activeElement === last || !modal.contains(document.activeElement))){ event.preventDefault(); first.focus(); }
  }
});

function saveSimbriefUser(value){
  const user = value.trim();
  fetch('/settings/simbrief-user', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({simbrief_user: user})})
    .then(()=>{ document.getElementById('settings-msg').textContent = 'Saved.'; })
    .catch(()=>{ document.getElementById('settings-msg').textContent = 'Could not save — try again.'; });
}
function saveAeroApiKey(value){
  const key = value.trim();
  fetch('/settings/aeroapi-key', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({aeroapi_key: key})})
    .then(()=>{ document.getElementById('settings-msg').textContent = 'Saved.'; })
    .catch(()=>{ document.getElementById('settings-msg').textContent = 'Could not save — try again.'; });
}
function saveSbReleaseFormat(){
  document.getElementById('ofp-format-select').value = document.getElementById('sb-ofp-format').value;
  document.getElementById('report-type-select').value = document.getElementById('sb-report-type').value;
  saveReleaseFormat();
}
async function saveReleaseFormat(){
  const fmt = document.getElementById('ofp-format-select').value;
  const rpt = document.getElementById('report-type-select').value;
  const sbF = document.getElementById('sb-ofp-format'), sbR = document.getElementById('sb-report-type');
  if(sbF) sbF.value = fmt;
  if(sbR) sbR.value = rpt;
  try {
    const r = await fetch('/settings/release-format', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({ofp_format: fmt, report_type: rpt}),
    });
    const d = await readJson(r);
    showToast(r.ok ? 'Release format saved' : (d.error || 'Could not save'));
  } catch(e) { showToast(e.message); }
}

function saveTimezone(value){
  fetch('/settings/timezone', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({timezone: value})})
    .then(()=>{ document.getElementById('settings-msg').textContent = 'Saved.'; })
    .catch(()=>{ document.getElementById('settings-msg').textContent = 'Could not save — try again.'; });
}
async function changePassword(){
  const el = document.getElementById('password-msg');
  const currentEl = document.getElementById('pw-current');
  const newEl = document.getElementById('pw-new');
  const current = currentEl.value;
  const next = newEl.value;
  if(!current || !next){ el.textContent = 'Enter both your current and new password.'; el.style.color = 'var(--red)'; return; }
  if(next.length < 8){ el.textContent = 'New password must be at least 8 characters.'; el.style.color = 'var(--red)'; return; }
  el.textContent = 'Updating…'; el.style.color = '';
  try {
    const r = await fetch('/settings/password', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({current_password: current, new_password: next})});
    const data = await r.json();
    if(!r.ok){ el.textContent = data.error || 'Could not update password'; el.style.color = 'var(--red)'; return; }
    currentEl.value = ''; newEl.value = '';
    el.textContent = 'Password updated.'; el.style.color = 'var(--blue-dark)';
  } catch(e) { el.textContent = 'Request failed: ' + e; el.style.color = 'var(--red)'; }
}
function setThemePref(pref){
  if(pref === 'auto'){
    localStorage.removeItem('fos_theme');
    document.documentElement.removeAttribute('data-theme');
  } else {
    localStorage.setItem('fos_theme', pref);
    document.documentElement.setAttribute('data-theme', pref);
  }
  if (typeof _syncThemeColor === 'function') _syncThemeColor();
  updateThemeButtons();
}
function updateThemeButtons(){
  const current = localStorage.getItem('fos_theme') || 'auto';
  document.querySelectorAll('[data-theme-opt]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.themeOpt === current);
  });
}

// Auto-Sync: periodically checks the pilot's SimBrief account for a newer
// OFP than the one this leg was last built from, and silently pulls it in
// via the same /generate path "Import from SimBrief" already uses — no
// popup, no visit to SimBrief's own dispatch page (that's a separate,
// explicit action under Release). Defaults on; toggle lives in Settings.
let _autoSyncTimer = null;
let _lastKnownOfpTs = '';
function isAutoSyncOn(){
  return localStorage.getItem('fos_autosync') !== 'off';
}
function setAutoSyncPref(on){
  localStorage.setItem('fos_autosync', on ? 'on' : 'off');
  updateAutoSyncButtons();
  if(on) startAutoSync(); else stopAutoSync();
}
function updateAutoSyncButtons(){
  const current = isAutoSyncOn() ? 'on' : 'off';
  document.querySelectorAll('[data-autosync-opt]').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.autosyncOpt === current);
  });
}
function _simbriefUser(){
  const el = document.getElementById('release-user');
  return ((el && el.value) || localStorage.getItem('fos_simbrief_user') || '').trim();
}
async function syncFromSimbrief(manual, reloadPage = true){
  const user = _simbriefUser();
  if(!user){ if(manual) showToast('Add a SimBrief username in Settings first'); return; }
  const btn = document.getElementById('sync-btn');
  if(btn) btn.classList.add('syncing');
  try {
    const r = await fetch('/generate', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({simbrief_user: user, carry_gates_from: LEG_ID})});
    const data = await r.json();
    if(!r.ok){ if(manual) showToast(data.error || 'Sync failed'); return; }
    if(String(data.id) === String(LEG_ID)){
      showToast('Synced updated SimBrief data');
      if(reloadPage) setTimeout(() => window.location.reload(), 700);
      return true;
    } else if(manual){
      // _find() couldn't match this to the same flight — a different
      // pairing/date is on the account right now, not an update to this one.
      showToast('Current SimBrief plan is for a different flight — check Current Flight on Home');
    }
  } catch(e) {
    if(manual) showToast('Sync failed: ' + e);
  } finally {
    if(btn) btn.classList.remove('syncing');
  }
}
let _overviewSyncBusy = false;
async function syncOverview(){
  if(_overviewSyncBusy || _ofpRefreshBusy || _releaseSyncBusy) return;
  _overviewSyncBusy = true;
  const btn = document.getElementById('sync-btn');
  if(btn){ btn.disabled = true; btn.classList.add('syncing'); }
  try {
    const updated = await syncFromSimbrief(true, false);
    if(updated) await refreshOfp(true);
  } finally {
    _overviewSyncBusy = false;
    if(btn){ btn.disabled = false; btn.classList.remove('syncing'); }
  }
}
async function checkForSimbriefUpdate(){
  if(!isAutoSyncOn()) return;
  const user = _simbriefUser();
  if(!user) return;
  try {
    const r = await fetch('/simbrief-api/generated-at?user=' + encodeURIComponent(user));
    const ts = (await r.json()).time_generated || '';
    if(!ts) return;
    if(_lastKnownOfpTs && ts !== _lastKnownOfpTs){
      await syncFromSimbrief(false);
      return;
    }
    _lastKnownOfpTs = ts;
  } catch(e) { /* best-effort — try again next interval */ }
  // Same tick asks whether the release we hold still matches what SimBrief
  // has. Kept separate from the block above deliberately: that one only
  // fires when the OFP TIMESTAMP moves, and a pilot who re-dispatches a
  // different flight onto the account is exactly the case where our
  // release goes stale without this leg's own timestamp telling us.
  try {
    const mr = await fetch('/messages/check', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({leg_id: LEG_ID ? Number(LEG_ID) : 0, simbrief_user: user}),
    });
    if(mr.ok) paintMessageBadge((await mr.json()).unacknowledged || 0);
  } catch(e) { /* best-effort */ }
}

// The nav tab carries the unacknowledged count, so a message posted by the
// background tick is visible without opening Messages to look.
function paintMessageBadge(n){
  _unackedMessages = n;
  ['tab-messages'].forEach(id => {
    const tab = document.getElementById(id);
    if(!tab) return;
    let dot = tab.querySelector('.msg-badge');
    if(!n){ if(dot) dot.remove(); return; }
    if(!dot){
      dot = document.createElement('span');
      dot.className = 'msg-badge';
      tab.appendChild(dot);
    }
    dot.textContent = n > 9 ? '9+' : String(n);
  });
}
let _unackedMessages = 0;

// A message's first line is its subject and the rest is its body — the
// format writes them that way, so the list needs no separate field.
function _msgSubject(body){ return String(body || '').split('\\n')[0]; }
function _msgPreview(body){
  return String(body || '').split('\\n').slice(1).join(' ').replace(/\\s+/g, ' ').trim();
}

// Today shows a time, anything older shows a date — the Mail convention,
// and on a flight deck "1445" is more use than "9/1/2026" for something
// that arrived an hour ago.
function _msgWhen(iso){
  if(!iso) return '';
  const d = new Date(iso);
  if(isNaN(d)) return '';
  const now = new Date();
  const sameDay = d.toDateString() === now.toDateString();
  if(sameDay) return d.toLocaleTimeString([], {hour: '2-digit', minute: '2-digit'});
  const days = (now - d) / 86400000;
  if(days < 7) return d.toLocaleDateString([], {weekday: 'short'});
  return d.toLocaleDateString([], {month: 'numeric', day: 'numeric'});
}

let _messagesCache = [];

async function initMessages(){
  const body = document.getElementById('messages-body');
  showLoading(body);
  let data;
  try {
    const r = await fetch('/messages');
    data = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (data.error || 'Failed to load') + '</p>'; return; }
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; return; }
  _messagesCache = data.messages || [];
  paintMessageBadge(data.unacknowledged || 0);
  body.innerHTML = '';
  // A message that is gone, or just acknowledged, leaves the reading pane.
  const open = _messagesCache.find(m => String(m.id) === _openMessageId);
  if(!open || open.acknowledged_at){ _openMessageId = ''; paintNoMessage(); }
  if(_messageBox) showMessageBox(_messageBox); else showMessageBoxes();
}
// How each kind of message ranks. A disruption or a reassignment changes the
// flying itself; a release that no longer matches SimBrief needs a look; a
// new release is routine. Anything unrecognised ranks highest, not lowest.
const MESSAGE_BOXES = [
  {key:'high', label:'Read & Acknowledge', color:'var(--cci-late)', icon:'<path d="M8 2.500h8L21.500 8v8L16 21.500H8L2.500 16V8z"/><path d="M12 7v6M12 16.500h.01"/>'},
  {key:'medium', label:'Medium', color:'#f0a020', icon:'<path d="M12 3.500l9.500 17h-19z"/><path d="M12 10v5M12 17.500h.01"/>'},
  {key:'low', label:'Low', color:'var(--blue)', icon:'<circle cx="12" cy="12" r="9.500"/><path d="M12 7v6M12 16.500h.01"/>'},
  {key:'saved', label:'Saved', color:'var(--value)', icon:'<path d="M4 22V4c4-3 8 2 16-1v11c-8 3-12-2-16 1"/>'},
];
let _messageBox = '', _openMessageId = '';
function _messageBoxOf(m){
  if(m.acknowledged_at) return 'saved';
  return {rls_drift:'medium', rls_new:'low'}[m.kind] || 'high';
}
function _messagesSplit(){ return matchMedia('(min-width:768px)').matches; }
function paintNoMessage(){
  document.getElementById('messages-pane').innerHTML = '<p class="msg-select">Select a message</p>';
}
function _messagesHeader(title, back){
  const view = document.getElementById('messages-view');
  view.querySelector('h1').textContent = title;
  view.querySelector('.profile-btn').hidden = !!back;
  let button = view.querySelector('.box-back');
  if(!button){
    button = document.createElement('button');
    button.type = 'button'; button.className = 'back-link box-back'; button.setAttribute('aria-label', 'Back to Messages');
    button.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>';
    button.onclick = showMessageBoxes;
    view.querySelector('.topbar').prepend(button);
  }
  button.hidden = !back;
}
function showMessageBoxes(){
  _messageBox = '';
  _messagesHeader('Messages', false);
  const body = document.getElementById('messages-body');
  body.innerHTML = '<h2 class="msg-group">CCI messages</h2>';
  MESSAGE_BOXES.forEach(box => {
    const n = _messagesCache.filter(m => _messageBoxOf(m) === box.key).length;
    const row = document.createElement('button');
    row.type = 'button'; row.className = 'msg-box' + (box.key === 'saved' ? ' ruled' : '');
    row.dataset.box = box.key;
    row.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="color:' + box.color + '">' + box.icon + '</svg>' +
      '<span>' + _escHtml(box.label) + '</span><span class="val">' + (n || '') + '</span><span class="home-chevron" aria-hidden="true"></span>';
    row.onclick = () => showMessageBox(box.key);
    body.appendChild(row);
  });
}
function showMessageBox(key){
  _messageBox = key;
  _messagesHeader(MESSAGE_BOXES.find(box => box.key === key).label, true);
  const body = document.getElementById('messages-body');
  body.innerHTML = '';
  const shown = _messagesCache.filter(m => _messageBoxOf(m) === key);
  if(!shown.length){
    const none = document.createElement('p');
    none.className = 'msg-empty';
    none.textContent = 'No Messages';
    body.appendChild(none);
    return;
  }
  shown.forEach(m => {
    const row = document.createElement('div');
    row.className = 'msg-row' + (String(m.id) === _openMessageId ? ' selected' : '');
    row.dataset.msg = m.id;
    row.onclick = () => openMessage(m.id);

    const main = document.createElement('div');
    main.className = 'msg-main';
    const top = document.createElement('div');
    top.className = 'msg-top';
    const subj = document.createElement('div');
    subj.className = 'msg-subject';
    subj.textContent = _msgSubject(m.body);
    const when = document.createElement('div');
    when.className = 'msg-when';
    when.textContent = _msgWhen(m.created_at);
    top.appendChild(subj); top.appendChild(when);
    main.appendChild(top);

    const prev = _msgPreview(m.body);
    if(prev){
      const p = document.createElement('div');
      p.className = 'msg-preview';
      p.textContent = prev;
      main.appendChild(p);
    }
    row.appendChild(main);
    body.appendChild(row);
  });
}

function openMessage(id){
  const m = _messagesCache.find(x => String(x.id) === String(id));
  if(!m) return;
  const split = _messagesSplit() && document.getElementById('messages-view').classList.contains('active');
  const body = document.getElementById(split ? 'messages-pane' : 'msgdetail-body');
  _openMessageId = String(m.id);
  document.querySelectorAll('#messages-body .msg-row').forEach(row => row.classList.toggle('selected', split && row.dataset.msg === _openMessageId));
  body.innerHTML = '';
  const wrap = document.createElement('div');
  wrap.className = 'msg-detail';

  const hdr = document.createElement('div');
  hdr.className = 'msg-detail-hdr';
  hdr.textContent = m.created_at ? new Date(m.created_at).toLocaleString() : '';
  wrap.appendChild(hdr);

  const pre = document.createElement('div');
  pre.className = 'msg-body';
  pre.textContent = m.body;          // textContent: the body is teletype text, not markup
  wrap.appendChild(pre);

  if(m.acknowledged_at){
    const done = document.createElement('div');
    done.className = 'msg-acked';
    done.textContent = 'Acknowledged ' + new Date(m.acknowledged_at).toLocaleString();
    wrap.appendChild(done);
  } else {
    const bar = document.createElement('div');
    bar.className = 'msg-ackbar';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.textContent = 'Acknowledge';
    btn.onclick = () => acknowledgeMessage(m.id, btn);
    bar.appendChild(btn);
    wrap.appendChild(bar);
  }
  body.appendChild(wrap);
  if(!split) showView('msgdetail');
}

async function acknowledgeMessage(id, btn){
  btn.disabled = true;
  try {
    const r = await fetch('/messages/' + id + '/ack', {method: 'POST'});
    const data = await r.json();
    if(!r.ok){ btn.disabled = false; showToast(data.error || 'Could not acknowledge'); return; }
    paintMessageBadge(data.unacknowledged || 0);
    // Back to the list, the way Mail leaves you after acting on a message.
    showView('messages');
  } catch(e) { btn.disabled = false; showToast('Request failed: ' + e); }
}
function startAutoSync(){
  if(_autoSyncTimer || !isAutoSyncOn()) return;
  checkForSimbriefUpdate();
  _autoSyncTimer = setInterval(checkForSimbriefUpdate, 3 * 60 * 1000);
}
function stopAutoSync(){
  if(_autoSyncTimer){ clearInterval(_autoSyncTimer); _autoSyncTimer = null; }
}

// Date-slip lockout: _store_leg (server.py) flags this leg when a sync
// actually moves dep_date off what it was — a real day slip like a
// diversion pushing a leg into the next morning, not just a same-day
// delay. Blocks the page until the pilot explicitly confirms (accepts the
// new day as the pairing's schedule going forward) or rejects (dismisses
// without changing the pairing baseline — see resolve_date_slip's own
// docstring for exactly what each does server-side).
function _fmtDateMDY(mmddyy){
  const months = ['JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'];
  const parts = (mmddyy || '').split('/');
  if(parts.length !== 3) return mmddyy || '';
  const mi = parseInt(parts[0], 10) - 1;
  return (months[mi] || parts[0]) + ' ' + parts[1];
}
// Generalized confirm/reject modal — reuses #date-slip-modal's DOM/CSS for
// any "stage a risky change, let the user confirm or reject" flow, not just
// the date-slip lockout it was originally built for (see also the leg-edit
// propose/resolve flow in initPairingView()).
let _modalOnConfirm = null, _modalOnReject = null;
function showConfirmModal(title, body, onConfirm, onReject, confirmLabel, rejectLabel){
  document.getElementById('ds-title').textContent = title;
  document.getElementById('ds-body').textContent = body;
  document.querySelector('#date-slip-modal .ds-confirm').textContent = confirmLabel || 'Confirm';
  document.querySelector('#date-slip-modal .ds-reject').textContent = rejectLabel || 'Reject';
  _modalOnConfirm = onConfirm;
  _modalOnReject = onReject;
  document.getElementById('date-slip-modal').classList.add('show');
}
function _modalAction(action){
  document.getElementById('date-slip-modal').classList.remove('show');
  const handler = action === 'confirm' ? _modalOnConfirm : _modalOnReject;
  _modalOnConfirm = null; _modalOnReject = null;
  if(handler) handler();
}
function showDateSlipModalIfPending(){
  if(!LEG_PENDING_DATE_SLIP) return;
  const slip = LEG_PENDING_DATE_SLIP;
  showConfirmModal(
    'FLT ' + (LEG_FLIGHT_DESIGNATOR || LEG_FLIGHT_NUMBER) + ' delayed',
    'Now departing ' + (slip.new_sched_out || '?') + ' on ' + _fmtDateMDY(slip.new_dep_date) +
      ". Confirm to acknowledge the updated dispatch date/time, or reject to dismiss. The published schedule stays unchanged.",
    () => resolveDateSlip('confirm'),
    () => resolveDateSlip('reject'),
  );
}
async function resolveDateSlip(action){
  try {
    await fetch('/fos/' + LEG_ID + '/resolve-date-slip', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({action})});
  } catch(e) { /* best-effort — reload either way rather than leaving a stuck lockout */ }
  window.location.reload();
}
function initReleaseView(){
  prefillSimbriefGen();
}
let _releaseStatusChecked = false;
let decsRequest = 0;
async function loadDecsPacket(){
  const request = ++decsRequest;
  const status = document.getElementById('decs-status');
  const summary = document.getElementById('decs-summary');
  const download = document.getElementById('decs-download');
  const raw = document.getElementById('decs-json');
  status.textContent = 'Loading packet…';
  summary.replaceChildren(); raw.textContent = ''; download.style.display = 'none';
  try {
    const response = await fetch('/fos/' + LEG_ID + '/decs-packet?format=viewer', {cache:'no-store'});
    const result = await readJson(response);
    const packet = result.packet || {};
    if(request !== decsRequest) return;
    if(!response.ok) throw new Error(result.error || 'Unable to load packet');
    const add = (label, value) => {
      const term = document.createElement('dt'); term.textContent = label;
      const detail = document.createElement('dd'); detail.textContent = value;
      summary.append(term, detail);
    };
    const stamp = value => value ? new Date(value).toLocaleString() : 'Not recorded';
    const flight = packet.flight || {};
    add('Flight', [flight.flight, flight.orig, '→', flight.dest, flight.date].filter(Boolean).join(' '));
    const gates = packet.gates || {};
    add('Departure gate', gates.departure || 'Not assigned');
    add('Arrival gate', gates.arrival || 'Not assigned');
    add('CCI release', packet.release ? 'Revision ' + packet.release.revision : 'Not generated');
    add('CCI release generated', stamp((packet.sync || {}).cciReleaseGeneratedAt));
    add('Last aircraft update received', stamp((packet.sync || {}).lastAircraftUpdateAt));
    add('Release acceptance', packet.acceptance ? 'Accepted via ' + (packet.acceptance.source || 'Unknown') + ' · ' + stamp(packet.acceptance.signedAt) : 'Not accepted for this release');
    add('Takeoff performance', packet.takeoffData ? 'Included' : packet.identityError ? 'Unavailable until the departure date is set' : 'Unavailable — regenerate release to populate available data');
    const balance = packet.takeoffData?.balance;
    if(Number.isFinite(balance?.plannedTakeoffCgPercentMac)){
      add('Planned takeoff CG', balance.plannedTakeoffCgPercentMac.toFixed(1) + '% MAC');
    }
    add('FMC uplink', packet.fmcUplink ? 'Included' : packet.identityError
      ? 'Unavailable until the departure date is set' : 'Unavailable for this release — regenerate the CCI release');
    if(packet.fmcUplink){
      add('FMC route', (packet.fmcUplink.route || {}).text || 'Not provided');
    }
    add('Aircraft state', packet.aircraft ? 'Received' : 'Not received');
    add('Aircraft reports', String(Object.keys(packet.reports || {}).length));
    add('OOOI events', Object.keys(packet.oooi || {}).join(', ') || 'Not received');
    status.textContent = packet.identityError || 'Packet loaded. Refresh to retrieve the latest shared state.';
    raw.textContent = result.xml;
    download.href = '/fos/' + LEG_ID + '/decs-packet?download=1';
    download.style.display = 'inline-block';
  } catch(error) {
    if(request === decsRequest) status.textContent = 'Packet unavailable: ' + error.message;
  }
}

function initConfirmView(){
  if(!LEG_ID) return;
  initTakeoffEditor();
  // Load the cached release so its regeneration control appears on entry.
  generateRelease(false, true);
  if(_releaseStatusChecked) return;
  _releaseStatusChecked = true;
  fetch('/release/status').then(r=>r.json()).then(data=>{
    if(!data.available){
      const status = document.getElementById('release-status');
      status.textContent = 'Release generation unavailable: ' + (data.error || 'unknown error');
      status.style.color = '#c0392b';
      document.getElementById('release-gen-btn').disabled = true;
    }
  }).catch(()=>{});
}
async function prefillSimbriefGen(){
  // Always hand back a live button. It gets disabled while waiting for a
  // flight plan to appear on SimBrief, and only the poller re-enables it —
  // which can be fifteen minutes away. Anyone who opened SimBrief, changed
  // their mind, and came back found a button that did nothing and said
  // nothing about why.
  const _b = document.getElementById('sbgen-btn');
  if(_b) setSbgenBusy(false);
  _sbgenPoll += 1;   // any poll still running belongs to a previous attempt
  // aero-key and release-user are pre-filled server-side (Settings, under
  // current_user) via the input's value attribute — nothing to do here.
  // Leg-specific aircraft data wins over the last-remembered one: a
  // SimBrief-loaded leg's fleet_type is already a real ICAO type code
  // (aircraft/icaocode); a PBS-pairing leg's raw equipment token gets
  // decoded server-side (_fleet_type_icao) against the real sub-fleet
  // table and passed through unchanged if unmapped.
  document.getElementById('sbgen-type').value = LEG_FLEET_TYPE_ICAO || LEG_EQUIPMENT_TYPE || localStorage.getItem('fos_simbrief_airframe') || '';
  // "A319" alone doesn't say which A319 (e.g. 19E/19F/19S are all
  // different sub-fleets with different winglet/config variants) — show
  // the raw PBS code alongside the decoded type when they actually
  // differ, so that's visible before sending.
  document.getElementById('sbgen-type-hint').textContent =
    (LEG_FLEET_TYPE && LEG_FLEET_TYPE_ICAO && LEG_FLEET_TYPE !== LEG_FLEET_TYPE_ICAO) ? 'PBS ' + LEG_FLEET_TYPE : '';
  document.getElementById('sbgen-fltnum').value = LEG_FLIGHT_NUMBER || '';
  document.getElementById('sbgen-date').value = LEG_DEP_DATE ? mmddyyToISO(LEG_DEP_DATE) : todayZuluISO();
  const dispatchClock = value => /^[0-9]{4}$/.test(value || '') ? value.slice(0, 2) + ':' + value.slice(2) : value;
  document.getElementById('sbgen-time').value = dispatchClock(LEG_EST_OUT || LEG_SCHED_OUT || '');
  document.getElementById('sbgen-reg').value = LEG_TAIL_NUMBER || '';
  document.getElementById('sbgen-pax').value = (LEG_ID && localStorage.getItem('fos_pax_' + LEG_ID)) || LEG_BOOKED_PAX || '';
  const _fl = document.getElementById('sbgen-fl');
  if(_fl && !_fl.value && /^[0-9]{4,5}$/.test(String(LEG_CRUISE_ALTITUDE).trim())) _fl.value = 'FL' + String(Math.round(Number(LEG_CRUISE_ALTITUDE) / 100)).padStart(3, '0');
  const route = document.getElementById('sbgen-route');
  if(!route.value) route.value = LEG_ROUTE || '';

  let orig = LEG_ORIGIN, dest = LEG_DESTINATION, airline = LEG_DISPATCH_AIRLINE;
  if(LEG_SEQ){
    try {
      const r = await fetch('/pbs/sequences/' + encodeURIComponent(LEG_SEQ));
      if(r.ok){
        const seqData = await r.json();
        airline = seqData.operator || airline;
        outer:
        for(const day of (seqData.duty_days || [])){
          for(const l of (day.legs || [])){
            // Match on ICAO-normalized codes, not the raw origin/destination
            // strings: a PBS-pairing leg's own l.origin is the pairing's
            // 3-letter station code, but LEG_ORIGIN can already be a
            // SimBrief-overwritten ICAO code (4-letter) once this leg's
            // been regenerated once before — a raw string match silently
            // fails forever after that, same bug as initOverviewPills().
            if(l.flight_number === LEG_FLIGHT_NUMBER && (l.origin_icao || l.origin) === LEG_ORIGIN_ICAO && (l.destination_icao || l.destination) === LEG_DESTINATION_ICAO){
              orig = l.origin_icao || l.origin;
              dest = l.destination_icao || l.destination;
              if(l.est_out || (!document.getElementById('sbgen-time').value && l.dep_local)){
                document.getElementById('sbgen-time').value = dispatchClock(l.est_out || l.dep_local);
              }
              break outer;
            }
          }
        }
      }
    } catch(e) { /* best-effort — leave the leg's own fields in place */ }
  }
  document.getElementById('sbgen-orig').value = orig || '';
  document.getElementById('sbgen-dest').value = dest || '';
  document.getElementById('sbgen-airline').value = airline || '';

  // Fetched now (well before the send button can be clicked) rather than
  // at submit time — submitSimbriefGen() has to open the SimBrief tab
  // synchronously with the click or Safari blocks it as not user-
  // initiated, so there's no room for an awaited fetch there.
  _origTzName = '';
  if(orig){
    try {
      const tzR = await fetch('/airport-timezone/' + encodeURIComponent(orig));
      if(tzR.ok) _origTzName = (await tzR.json()).tz || '';
    } catch(e) { /* best-effort — submit falls back to sending local time as-is */ }
  }
  // Now that the origin's real timezone is known, replace the zulu
  // placeholder date with "today" in that zone.
  if(_origTzName && !LEG_DEP_DATE) document.getElementById('sbgen-date').value = localDateISO(_origTzName);
}

let _aeroSuggestion = null;

// Paints the results panel from a suggestion object. Shared by a live
// lookup and by the copy already stored on the leg, so those two paths
// cannot drift apart in what they show.
function paintAeroSuggestion(data, applied){
  if(!data) return;
  _aeroSuggestion = data;
  const orig = data.orig || "", dest = data.dest || "";
  document.getElementById('aero-route-val').textContent =
    data.route_found ? (data.route || "(no filed route on record)")
                     : ("AA does not fly " + orig + "\u2192" + dest + " nonstop \u2014 no route suggestion");
  document.getElementById('aero-gate-orig').textContent = data.gate_origin || "\u2014";
  document.getElementById('aero-gate-dest').textContent = data.gate_destination || "\u2014";
  document.getElementById('aero-basis').textContent =
    "Gates based on " + data.sample_size_origin + " " + (data.carrier || "AA") + " departure(s) at " + orig +
    " and " + data.sample_size_destination + " " + (data.carrier || "AA") + " arrival(s) at " + dest + " in the last 10 days.";
  document.getElementById('aero-applied').textContent = applied || "";
  document.getElementById('aero-results').style.display = 'block';
}

// Writes the gates onto the leg AND stores the suggestion that produced
// them. Called automatically by a lookup rather than from a button: the
// pilot asked for gates by running the lookup, so a second click was a
// step with no decision in it.
async function applyAeroGates(){
  if(!_aeroSuggestion) return false;
  const dep = _aeroSuggestion.gate_origin || "", arr = _aeroSuggestion.gate_destination || "";
  if(!dep && !arr){
    document.getElementById('aero-applied').textContent = "No gate data to apply.";
    return false;
  }
  try {
    const r = await fetch('/fos/' + LEG_ID + '/gates', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        ...(dep ? {dep_gate: dep} : {}),
        ...(arr ? {arr_gate: arr} : {}),
        suggestion: _aeroSuggestion,
      }),
    });
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not apply gates'); return false; }
    const depGateEl = document.getElementById('ov-dep-gate'); if(depGateEl) depGateEl.textContent = data.dep_gate || "";
    const arrGateEl = document.getElementById('ov-arr-gate'); if(arrGateEl) arrGateEl.textContent = data.arr_gate || "";
    return true;
  } catch(e) { showToast('Request failed: ' + e); return false; }
}

async function fetchAeroSuggestions(){
  const msg = document.getElementById('aero-msg');
  const btn = document.getElementById('aero-btn');
  const key = document.getElementById('aero-key').value.trim();
  const orig = document.getElementById('sbgen-orig').value.trim().toUpperCase();
  const dest = document.getElementById('sbgen-dest').value.trim().toUpperCase();
  document.getElementById('aero-results').style.display = 'none';
  if(!key){ msg.textContent = 'Enter your AeroAPI key first.'; msg.style.color = '#c0392b'; return; }
  if(!orig || !dest){ msg.textContent = "Origin and Destination are required \u2014 set those in Generate Flight Plan below first."; msg.style.color = '#c0392b'; return; }

  btn.disabled = true;
  const formType = document.getElementById('sbgen-type').value.trim().toUpperCase();
  const aircraftType = /^[A-Z][A-Z0-9]{2,6}$/.test(formType)
    ? formType : (LEG_FLEET_TYPE_ICAO || LEG_EQUIPMENT_TYPE || '');
  msg.textContent = 'Looking up ' + (document.getElementById('sbgen-airline').value.trim().toUpperCase() === 'PFT' ? 'F9' : 'AA') + ' at ' + orig + ' / ' + dest + "\u2026";
  msg.style.color = '';
  try {
    const r = await fetch('/aeroapi/suggest', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({api_key: key, orig, dest, aircraft_type: aircraftType, airline: document.getElementById('sbgen-airline').value.trim().toUpperCase()}),
    });
    const data = await r.json();
    btn.disabled = false;
    if(!r.ok){ msg.textContent = data.error || 'Lookup failed'; msg.style.color = '#c0392b'; return; }
    // Carried on the object so the stored copy can repaint the panel later
    // without the Generate form still holding these two values.
    data.orig = orig; data.dest = dest;
    paintAeroSuggestion(data, "");
    if(await applyAeroGates()) document.getElementById('aero-applied').textContent = "Gates applied to this flight.";
    msg.textContent = '';
  } catch(e) {
    btn.disabled = false;
    msg.textContent = 'Request failed: ' + e;
    msg.style.color = '#c0392b';
  }
}
function applyAeroRoute(){
  if(_aeroSuggestion && _aeroSuggestion.route) document.getElementById('sbgen-route').value = _aeroSuggestion.route;
}
// readOnly re-reads what is already on file and repaints, without ever
// generating — used by the post-FFD refresh, which only needs to pick up
// the now-true fit_for_duty flag and must not manufacture a release for a
// leg that never had one.
function togglePreflightMore(){
  const el = document.getElementById('preflight-more');
  const btn = document.querySelector('.pf-more');
  if(!el) return;
  const open = el.style.display === 'none';
  el.style.display = open ? 'block' : 'none';
  if(btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
}

// Checks whether SimBrief has a NEWER plan than the one this release was
// built from, and only regenerates if so. Comparing SimBrief's own
// time_generated rather than our generated_at: ours is a wall clock and
// says nothing about whether the PLAN changed, so it would rebuild on
// every press.
// A release either exists for this leg or it does not, and that single fact
// decides both what the button says and whether pressing it forces a rebuild.
// There used to be two buttons: "Generate Release", which did nothing once a
// release existed because an unforced request just returns the cached one,
// and "Regenerate Release & TPS" beside it. One control, two states.
let _releaseOnFile = false;
function _setReleaseOnFile(exists){
  _releaseOnFile = !!exists;
  const btn = document.getElementById('release-gen-btn');
  if(btn) btn.textContent = exists ? 'Regenerate Release & TPS' : 'Generate Release';
}

let _ofpRefreshBusy = false;
async function refreshOfp(forceRebuild = false){
  if(_ofpRefreshBusy) return;
  const user = _simbriefUser();
  if(!user){ showToast('Add a SimBrief username in Settings first'); return; }
  _ofpRefreshBusy = true;
  const el = document.getElementById('ov-release-state');
  const was = el ? el.textContent : '';
  if(el) el.textContent = 'Checking SimBrief\u2026';
  try {
    const [liveR, mineR] = await Promise.all([
      fetch('/simbrief-api/generated-at?user=' + encodeURIComponent(user)),
      fetch('/fos/' + LEG_ID + '/release', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({cached_only: true}),
      }),
    ]);
    const live = liveR.ok ? String((await liveR.json()).time_generated || '') : '';
    // 404 here is "nothing generated for this leg yet", the normal state of
    // a fresh flight — there is no comparison to make, so just build it.
    const mine = mineR.ok ? String((await mineR.json()).ofp_time_generated || '') : null;

    // Same plan on both sides. That answers "has SimBrief moved on", which
    // is not the only reason to rebuild: the documents are also rendered by
    // THIS app, so a fix to the performance code changes the output while
    // the OFP behind it stays put. Dead-ending on a toast left no way to
    // rebuild from Overview at all — the only force path was the Regenerate
    // button over on Confirm & Generate Release. So say what's true and
    // offer the rebuild instead of refusing it.
    let _force = forceRebuild || mine !== null;
    if(!forceRebuild && live && mine !== null && mine && live === mine){
      if(el) el.textContent = was;
      if(!confirm('SimBrief has no newer plan than this release was built from.\\n\\nRebuild the documents anyway? This can take up to a minute.')) return;
      _force = true;
    }
    // Either nothing is on file yet, SimBrief has moved on, or one side has
    // no timestamp to compare — rebuild rather than guess, since a stale
    // release is the worse error.
    //
    // Done in place, deliberately. This used to showView('release') first,
    // which dumps you on Confirm & Generate Release — the send-to-SimBrief
    // page — when all you asked for was a refresh. Refreshing from Overview
    // should leave you on Overview.
    if(el) el.textContent = mine === null ? 'Generating\u2026' : 'Rebuilding\u2026';
    const gen = await fetch('/fos/' + LEG_ID + '/release', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({user_id: user, force: _force}),
    });
    const data = await gen.json().catch(() => ({}));
    if(!gen.ok){
      if(el) el.textContent = was;
      showToast(data.error || 'Could not refresh the OFP');
      return;
    }
    // Anything already holding the old release has to let go of it.
    await _replaceReleaseDocs(data);
    await paintReleaseState();
    showToast(mine === null ? 'Release generated' : 'OFP refreshed');
  } catch(e) {
    if(el) el.textContent = was;
    showToast('Could not check SimBrief: ' + e);
  } finally {
    _ofpRefreshBusy = false;
  }
}

// Says which OFP the release on file was built from, so whether it is stale
// is visible before pressing anything. Uses the read-only path — looking
// must never generate.
async function paintReleaseState(){
  const el = document.getElementById('ov-release-state');
  if(!el || !LEG_ID) return;
  try {
    const r = await fetch('/fos/' + LEG_ID + '/release', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({cached_only: true}),
    });
    if(r.status === 404){ _setReleaseOnFile(false); el.textContent = 'Not generated yet'; return; }
    if(!r.ok){ el.textContent = ''; return; }
    const data = await r.json();
    _setReleaseOnFile(true);
    const when = data.generated_at ? new Date(data.generated_at) : null;
    const rev = (data.generation === undefined || data.generation === null)
      ? '' : (' \u00b7 rev .' + data.generation);
    el.textContent = when ? ('Generated ' + when.toLocaleString() + rev) : ('On file' + rev);
    _flagSupersededRelease(data);
  } catch(e) { el.textContent = ''; }
}

// When the SAME leg has been replanned in SimBrief, the release on file was
// built from the previous OFP. Keeping it (rather than deleting it on sight,
// which is what used to make releases vanish) means staleness has to be
// surfaced instead — so say so and offer the page that fixes it, which is the
// paste-perf / regenerate view rather than a document the pilot would read as
// current. Only ever a prompt: nothing is regenerated or discarded here.
let _supersededPrompted = false;
async function _flagSupersededRelease(cached){
  if(_supersededPrompted || !cached || !cached.ofp_time_generated) return;
  const user = _simbriefUser();
  if(!user) return;
  try {
    const r = await fetch('/simbrief-api/generated-at?user=' + encodeURIComponent(user));
    if(!r.ok) return;
    const ofp = await r.json();
    const live = String(ofp.time_generated || '');
    if(!live || live === String(cached.ofp_time_generated)) return;
    // Only this leg's own replan counts. The account holds one OFP, so a
    // newer timestamp usually just means the pilot has dispatched the NEXT
    // flight — which says nothing about the release on this one.
    if(ofp.flight_number && (ofp.flight_number !== LEG_FLIGHT_NUMBER
        || ofp.origin !== LEG_ORIGIN_ICAO || ofp.destination !== LEG_DESTINATION_ICAO)) return;
    _supersededPrompted = true;
    const el = document.getElementById('ov-release-state');
    if(el){
      el.textContent = 'SimBrief has replanned this flight — release is out of date';
      el.style.color = 'var(--red)';
    }
    showToast('SimBrief has a newer plan for this flight');
    showView('release');
  } catch(error) { /* offline or SimBrief unreachable: leave the release alone */ }
}

let _takeoffEditorReady = false;
const _takeoffDepartureSelection = {runway: '', taxiway: ''};
function initTakeoffEditor(){
  if(_takeoffEditorReady) return;
  _takeoffEditorReady = true;
  const input = document.getElementById('dispatch-tps-override');
  if(!input) return;
  const draftStatus = document.getElementById('dispatch-tps-draft');
  const previewStatus = document.getElementById('dispatch-tps-preview-status');
  const preview = document.getElementById('dispatch-tps-preview');
  const runway = document.getElementById('dispatch-tps-runway');
  const taxiway = document.getElementById('dispatch-tps-taxiway');
  const intersectionStatus = document.getElementById('dispatch-intersection-status');
  const toraList = document.getElementById('dispatch-tora-list');
  const draftKey = ['cci-takeoff-draft', LEG_ID, LEG_ORIGIN_ICAO, LEG_DESTINATION_ICAO, LEG_FLIGHT_NUMBER].join(':');
  let sequence = 0;
  let timer;

  let choices;
  const selection = _takeoffDepartureSelection;

  function updateTaxiways(){
    const options = (choices?.intersections || []).filter(option => option.runway === runway.value);
    taxiway.replaceChildren(new Option('Detect from result', ''), ...options.map(option =>
      new Option(option.taxiway + ' · ' + option.tora_ft.toLocaleString() + ' ft', option.taxiway)));
    taxiway.value = options.some(option => option.taxiway === selection.taxiway) ? selection.taxiway : '';
    taxiway.disabled = !options.length;
    primeResult(options);
  }

  // The TORA list is the thing needed BEFORE leaving for SimBrief's takeoff
  // performance calculator, so it is on the page as a readable table rather
  // than hidden inside the Intersection dropdown. Lengths come from CCI's
  // runway index; deliberately no displacement is offered, because CCI's
  // full-length figure and SimBrief's disagree by about 20 ft at KMIA 08R and
  // a displacement computed from the wrong one returns a TORA outside the
  // match tolerance.
  function renderToraList(){
    toraList.replaceChildren();
    const all = choices?.intersections || [];
    const options = runway.value ? all.filter(o => o.runway === runway.value) : all;
    if(!options.length){ toraList.hidden = true; return; }
    const full = (choices?.full_lengths || {})[runway.value];
    const head = document.createElement('div');
    head.className = 'tora-hd';
    head.textContent = runway.value
      ? (full ? runway.value + ' · full length ' + full.toLocaleString() + ' ft'
              : runway.value + ' intersections')
      : 'Intersection lengths';
    toraList.append(head);
    const rows = document.createElement('dl');
    rows.className = 'tora-rows';
    for(const option of options){
      const row = document.createElement('div');
      row.className = 'tora-row' + (option.taxiway === taxiway.value ? ' tora-on' : '');
      const dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = runway.value ? option.taxiway : option.runway + ' ' + option.taxiway;
      dd.textContent = option.tora_ft.toLocaleString() + ' ft';
      row.append(dt, dd);
      rows.append(row);
    }
    toraList.append(rows);
    toraList.hidden = false;
  }

  function primeResult(options = choices?.intersections || []){
    const selected = options.find(option => option.runway === runway.value && option.taxiway === taxiway.value);
    const departure = selected ? 'Runway ' + runway.value + ' via ' + selected.taxiway
      + ' · TORA ' + selected.tora_ft.toLocaleString() + ' ft' : runway.value ? 'Runway ' + runway.value : '';
    input.placeholder = departure
      ? 'Paste TAKEOFF PERFORMANCE for ' + departure
      : 'TAKEOFF PERFORMANCE — up to 5 results, pasted one after another';
    intersectionStatus.textContent = departure || (choices?.runways?.length
      ? 'Choose a runway to see its intersections.' : 'CCI has no indexed departure options for this airport.');
    renderToraList();
  }

  function showIntersections(data){
    if(choices) return;
    choices = data;
    runway.replaceChildren(new Option('Detect from result', ''), ...data.runways.map(id => new Option(id, id)));
    runway.value = data.runways.includes(selection.runway) ? selection.runway : '';
    runway.disabled = !data.runways.length;
    updateTaxiways();
  }

  function tkoGroup(title, rows){
    const visible = rows.filter(row => row[1] !== null && row[1] !== undefined && row[1] !== '');
    if(!visible.length) return null;
    const group = document.createElement('div');
    group.className = 'tko-grp';
    const head = document.createElement('h4');
    head.textContent = title;
    group.append(head);
    const list = document.createElement('dl');
    for(const [label, value, tight] of visible){
      const row = document.createElement('div');
      row.className = 'tko-row';
      const dt = document.createElement('dt'), dd = document.createElement('dd');
      dt.textContent = label;
      dd.textContent = value;
      if(tight) dd.className = 'tko-tight';
      row.append(dt, dd);
      list.append(row);
    }
    group.append(list);
    return group;
  }

  // The departure point gets its own header because it is the field that
  // silently went wrong: a result for an intersection used to render as the
  // bare runway and then take the full-length row. Showing the identifier,
  // every taxiway that reaches it, and the length it uses against the whole
  // runway makes a wrong match visible before the packet is built.
  function renderScenario(data, result = data.scenario){
    const full = (data.full_lengths || {})[result.runway] || 0;
    // Same TORA on the same runway means the same point — that is what an
    // intersection group is — so list every taxiway that reaches it.
    const sameLength = (data.intersections || []).filter(option =>
      option.runway === result.runway && Math.abs(option.tora_ft - result.tora_ft) <= 1);
    const identifier = result.intersection_identifier || result.runway;
    const isIntersection = Boolean(result.intersection_identifier);

    const card = document.createElement('div');
    card.className = 'tko-card';
    const head = document.createElement('div');
    head.className = 'tko-hd';
    const point = document.createElement('div');
    point.className = 'tko-pt';
    const rwy = document.createElement('span');
    rwy.className = 'tko-rwy';
    rwy.textContent = result.airport + ' ' + identifier;
    point.append(rwy);
    const taxiways = sameLength.map(option => option.taxiway);
    const via = taxiways.length ? taxiways : (result.taxiway ? [result.taxiway] : []);
    if(via.length){
      const label = document.createElement('span');
      label.className = 'tko-via';
      label.textContent = 'via ' + via.join(' · ');
      point.append(label);
    }
    head.append(point);

    const len = document.createElement('div');
    len.className = 'tko-len';
    const used = document.createElement('b');
    used.textContent = result.tora_ft.toLocaleString() + ' ft';
    len.append(used);
    if(full && full > result.tora_ft){
      const whole = document.createElement('span');
      whole.textContent = 'of ' + full.toLocaleString() + ' ft available';
      len.append(whole);
    }
    head.append(len);
    if(full && full >= result.tora_ft){
      const bar = document.createElement('div');
      bar.className = 'tko-bar';
      const fill = document.createElement('i');
      fill.style.width = Math.max(2, Math.min(100, result.tora_ft / full * 100)) + '%';
      bar.append(fill);
      head.append(bar);
    }

    // Say which TPS row this lands on. That was never stated, so a result
    // that quietly replaced the full-length row looked correct.
    const note = document.createElement('p');
    note.className = 'tko-note';
    const target = document.createElement('b');
    target.textContent = identifier;
    note.append('Applies to the ', target, ' row. ');
    note.append(isIntersection
      ? 'Runway ' + result.runway + ' keeps the plan’s full-length data.'
      : 'This is the full-length runway.');
    note.append(' Aircraft ' + result.registration + '.');
    head.append(note);
    card.append(head);

    const margin = result.limit_lb - result.weight_lb;
    const groups = document.createElement('div');
    groups.className = 'tko-groups';
    for(const group of [
      tkoGroup('Weights', [
        ['Takeoff', result.weight_lb.toLocaleString() + ' lb'],
        ['Runway limit', result.limit_lb.toLocaleString() + ' lb'],
        ['Margin', (margin >= 0 ? '' : '−')
          + Math.abs(margin).toLocaleString() + ' lb', margin <= 0],
        ['Limit code', result.limit_code],
      ]),
      tkoGroup('Speeds', [
        ['V1', result.v1 + ' kt'],
        ['VR', result.vr + ' kt'],
        ['V2', result.v2 + ' kt'],
        ['VREF40', result.vref40 ? result.vref40 + ' kt' : ''],
      ]),
      tkoGroup('Configuration', [
        ['Flaps', result.flaps],
        ['Thrust', result.thrust],
        ['Assumed temp', result.assumed_temp_c === null || result.assumed_temp_c === undefined
          ? 'None' : result.assumed_temp_c + ' °C'],
        ['Bleeds', result.bleeds],
        ['Anti-ice', result.anti_ice],
      ]),
      tkoGroup('Conditions', [
        ['Wind', result.wind],
        ['OAT', result.oat_c + ' °C'],
        ['QNH', result.qnh],
        ['Surface', result.condition],
        ['Stop margin', result.stop_margin_ft ? result.stop_margin_ft.toLocaleString() + ' ft' : ''],
      ]),
    ]) if(group) groups.append(group);
    card.append(groups);
    preview.append(card);
    preview.hidden = false;
  }

  async function refresh(request, value){
    try {
      const response = await fetch('/fos/' + LEG_ID + '/takeoff-preview', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({text: value, runway: selection.runway, taxiway: selection.taxiway}),
      });
      const data = await readJson(response);
      if(request !== sequence) return;
      if(data.runways) showIntersections(data);
      if(!response.ok) throw new Error(data.error || 'Could not check this result.');
      const results = data.scenarios || (data.scenario ? [data.scenario] : []);
      previewStatus.textContent = results.length
        ? (results.length === 1 ? 'Calculator result ready to review'
                                : results.length + ' calculator results ready to review')
        : '';
      if(!results.length) return;
      for(const result of results) renderScenario(data, result);
    } catch(error) {
      if(request !== sequence) return;
      previewStatus.textContent = error.message || 'Could not check this result.';
      if(!choices){
        intersectionStatus.textContent = 'Intersection list unavailable.';
      }
    }
  }

  function queuePreview(){
    clearTimeout(timer);
    const request = ++sequence;
    const value = input.value.trim();
    preview.hidden = true;
    preview.replaceChildren();
    previewStatus.textContent = value ? 'Checking calculator result…' : '';
    timer = setTimeout(() => refresh(request, value), 280);
  }

  function saveDraft(){
    try {
      const hasDraft = input.value.trim() || selection.runway;
      if(hasDraft) localStorage.setItem(draftKey, JSON.stringify({
        text: input.value, runway: selection.runway, taxiway: selection.taxiway,
      }));
      else localStorage.removeItem(draftKey);
      draftStatus.textContent = hasDraft ? 'Draft saved on this browser.' : '';
    } catch(error) {
      draftStatus.textContent = 'Browser storage unavailable.';
    }
    queuePreview();
  }

  try {
    const stored = localStorage.getItem(draftKey) || '';
    if(stored.startsWith('{')){
      const draft = JSON.parse(stored);
      input.value = draft.text || '';
      selection.runway = draft.runway || '';
      selection.taxiway = draft.taxiway || '';
    } else {
      input.value = stored;
    }
    if(input.value || selection.runway) draftStatus.textContent = 'Draft restored from this browser.';
  } catch(error) {
    draftStatus.textContent = 'Browser storage unavailable.';
  }
  input.addEventListener('input', saveDraft);
  runway.addEventListener('change', () => {
    selection.runway = runway.value;
    selection.taxiway = '';
    updateTaxiways();
    saveDraft();
  });
  taxiway.addEventListener('change', () => {
    selection.taxiway = taxiway.value;
    primeResult();
    saveDraft();
  });
  document.getElementById('dispatch-tps-clear').addEventListener('click', () => {
    input.value = '';
    runway.value = selection.runway = selection.taxiway = '';
    updateTaxiways();
    saveDraft();
    input.focus();
  });
  document.getElementById('dispatch-tps-paste').addEventListener('click', async () => {
    try {
      const pasted = await navigator.clipboard.readText();
      if(!pasted.trim()) throw new Error('Clipboard is empty');
      if(pasted.length > input.maxLength){
        previewStatus.textContent = 'Paste one calculator result of up to 8,192 characters.';
        return;
      }
      input.value = pasted;
      saveDraft();
    } catch(error) {
      previewStatus.textContent = 'Use your browser’s Paste command in the calculator result field.';
    } finally {
      input.focus();
    }
  });
  queuePreview();
}

async function refreshReleaseSummary(){
  try {
    const response = await fetch('/fos/' + LEG_ID + '/release-summary');
    if(!response.ok) return;
    const summary = await response.json();
    document.querySelectorAll('[data-release-summary]').forEach(el => {
      const value = summary[el.dataset.releaseSummary];
      if(value) el.textContent = value;
    });
  } catch(e) {
    // The saved flight summary is already displayed.
  }
}

function generateRelease(force, readOnly){
  if(_ofpRefreshBusy) return;
  const btn = document.getElementById('release-gen-btn');
  const status = document.getElementById('release-status');
  const override = document.getElementById('dispatch-tps-override')?.value.trim() || '';
  const userId = document.getElementById('release-user').value.trim();
  if(!readOnly && !userId){ status.textContent = 'No SimBrief username on file — set one in Settings first.'; status.style.color = '#c0392b'; return; }
  _ofpRefreshBusy = true;
  btn.disabled = true;
  status.style.color = '';
  status.textContent = force ? 'Regenerating — this can take up to a minute…' : 'Generating release — this can take up to a minute…';
  document.getElementById('release-downloads').style.display = 'none';
  // Both branches POST. readOnly used to GET, from a version of the route
  // that had a GET; the merged one is POST-only with a cached_only flag, so
  // that GET fell through to a 404 HTML page and the JSON parse blew up with
  // "Unexpected token '<'". Its only caller is the refresh after signing
  // FFD, which is why this went unnoticed.
  fetch('/fos/' + LEG_ID + '/release', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(readOnly ? {cached_only: true} : {
      user_id: userId, force: !!force, dispatch_tps_override: override,
      dispatch_tps_runway: _takeoffDepartureSelection.runway,
      dispatch_tps_taxiway: _takeoffDepartureSelection.taxiway,
    }),
  })
    .then(r => readJson(r).then(data => ({ok:r.ok, data})))
    .then(async ({ok, data}) => {
      btn.disabled = false;
      // cached_only 404s when nothing is on file, which is the normal state
      // of a fresh flight rather than a failure worth a red line.
      if(readOnly && !ok){ status.textContent = ''; return; }
      if(!ok){ status.textContent = 'Failed: ' + (data.error || 'unknown error'); status.style.color = '#c0392b'; return; }
      await _replaceReleaseDocs(data);
      _applyCommandAvailability(data);
      // Generation itself is never blocked (soft gate) — the PDF renders
      // fine via viewDoc() either way. Only the Download links here stay
      // locked until FFD is signed, same as pdf-view's Export link.
      // Regenerating is possible the moment a release exists, signed or
      // not — it rebuilds the OFP and the TPS together.
      _setReleaseOnFile(true);
      const updatedRunway = data.takeoff_performance?.runways?.find(row => row.tps_values?.dispatch_override);
      const overrideStatus = updatedRunway ? ' · TPS override applied to runway ' + updatedRunway.identifier : '';
      if(!data.fit_for_duty){
        status.textContent = 'Release generated' + overrideStatus + '. Sign Fit for Duty (All Commands > FFD) to unlock downloads.';
        status.style.color = 'var(--red)';
        document.getElementById('release-rls-link').style.display = 'none';
        document.getElementById('release-wb-link').style.display = 'none';
        return;
      }
      // The generation counter is the digit after the point in the PDF's
      // own "RELEASE 6.7" header, so showing it here lets a pilot match the
      // printout in front of them to what the app currently holds.
      const _gen = (data.generation === undefined || data.generation === null) ? '' : (' \u00b7 rev .' + data.generation);
      status.textContent = (data.cached
        ? 'Release on file, generated ' + new Date(data.generated_at).toLocaleString()
        : 'Release generated') + _gen + overrideStatus;
      status.style.color = 'var(--blue-dark)';
      const rlsLink = document.getElementById('release-rls-link');
      rlsLink.href = '/fos/' + LEG_ID + '/release/download/rls';
      rlsLink.style.display = 'inline-block';
      const wbLink = document.getElementById('release-wb-link');
      if(data.wb_pdf_b64){
        wbLink.href = '/fos/' + LEG_ID + '/release/download/wb';
        wbLink.style.display = 'inline-block';
      } else {
        wbLink.style.display = 'none';
      }
      document.getElementById('release-downloads').style.display = 'flex';
      document.getElementById('confirm-continue-btn').style.display = 'block';
      paintReleaseState();
      // Once the release exists the generation form has nothing left to do,
      // and its documents are all reachable from Overview — so go there
      // instead of leaving the pilot on the form to tap Continue to Flight.
      // The button stays for anyone who navigates back. Not on the read-only
      // path: that one runs in the background after signing and must not
      // move the view out from under whatever is on screen.
      if(!readOnly){
        showToast(force ? 'Release regenerated' : 'Release generated');
        showView('overview');
      }
    })
    .catch(e => { btn.disabled = false;
                  status.textContent = 'Request failed: ' + e; status.style.color = '#c0392b'; })
    .finally(() => { _ofpRefreshBusy = false; });
}
function toggleSection(name){
  const bar = document.getElementById(name+'-bar');
  const body = document.getElementById(name+'-body');
  const collapsed = bar.classList.toggle('collapsed');
  body.style.display = collapsed ? 'none' : 'block';
}
function toggleStatus(kind, elId){
  fetch('/fos/' + LEG_ID + '/' + kind, {method:'POST'})
    .then(r=>r.json())
    .then(data=>{
      const key = kind === 'signin' ? 'signed_in' : 'fit_for_duty';
      const badgeId = kind === 'signin' ? 'signin-badge' : 'ffd-badge';
      // Two elements can show this same status (the Overview badge, now
      // read-only, and wherever it's actually toggled from) — keep both
      // in sync rather than just the one that was tapped. They use
      // opposite CSS conventions though: the badge defaults green and
      // needs "inactive" to grey out, while a .doc-row .check (like
      // ffd-doc-check) defaults grey and needs "signed" to go green,
      // same as the sign-pad check — toggling "inactive" on that one
      // just left it permanently grey regardless of actual state.
      const badge = document.getElementById(badgeId);
      if(badge) badge.classList.toggle('inactive', !data[key]);
      if(elId !== badgeId){
        const check = document.getElementById(elId);
        if(check) check.classList.toggle('signed', !!data[key]);
      }
    })
    .catch(()=>showToast('Update failed'));
}
function exportToForeFlight(){
  if(!LEG_ORIGIN || !LEG_DESTINATION){ showToast('No route on this flight yet'); return; }
  // ForeFlight Mobile's maps/search deep link takes a space-separated
  // station string (orig, enroute waypoints, dest) — spaces become '+' in
  // the URL, same convention as https://foreflightmobile://maps/search.
  // LEG_ROUTE is SimBrief's general/route (enroute waypoints only, no
  // orig/dest), so orig + route + dest gets the full routing.
  //
  const parts = [LEG_ORIGIN, LEG_FORE_FLIGHT_ROUTE || LEG_ROUTE, LEG_DESTINATION].filter(Boolean);
  const numeric = value => /^\d+(?:\.\d+)?$/.test(String(value || '').trim());
  if(numeric(LEG_CRUISE_TAS)) parts.push(String(LEG_CRUISE_TAS).trim() + 'kts');
  const flowUnits = LEG_FUEL_FLOW_UNITS === 'kgph' ? 'kgph' : 'pph';
  if(numeric(LEG_AVG_FUEL_FLOW)) parts.push(String(LEG_AVG_FUEL_FLOW).trim() + flowUnits);
  if(numeric(LEG_CRUISE_ALTITUDE)) parts.push(String(LEG_CRUISE_ALTITUDE).trim() + 'ft');
  // Do not send the registration. ForeFlight treats it as an aircraft-profile
  // selector; a SimBrief dispatch tail that is absent from this device's
  // profiles can make ForeFlight fall back to the wrong/default aircraft.
  const etd = String(LEG_ETD_ZULU || '').trim();
  if(/^\d{8}T\d{2}:\d{2}:\d{2}Z$/.test(etd)) parts.push(etd);
  const url = 'foreflightmobile://maps/search?q=' + encodeURIComponent(parts.join(' ')).replace(/%20/g, '+');
  const link = document.createElement('a');
  link.href = url;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  showToast('Opening in ForeFlight…');
}
// ---------------------------------------------------------------------------
// Loading overlay — the one loading state in this app, in place of the copies
// of <p class="placeholder-note">Loading…</p> that each load site used to
// write into its own container. Sits between the header and the bottom nav
// (see #load-overlay's CSS) and leaves both fully visible.
//
// showLoading(el) takes the element whose content is being loaded and takes
// itself down again as soon as that element's content changes — so each site
// is one call with no hideLoading() to forget on an error path. Every one of
// them writes into that same element either way, content or error message.
// ---------------------------------------------------------------------------
let _loadObserver = null;
let _loadTimer = null;
function _positionLoadOverlay(){
  const overlay = document.getElementById('load-overlay');
  if(!overlay) return;
  // Measured, not assumed: .topbar is sticky and its height moves with its
  // own title and the device's safe-area inset, and the doc-ack banner can
  // sit above it.
  const topbar = document.querySelector('.view.active .topbar');
  const tabbar = document.querySelector('.tabbar');
  overlay.style.top = Math.max(0, topbar ? topbar.getBoundingClientRect().bottom : 0) + 'px';
  overlay.style.bottom = (tabbar ? tabbar.getBoundingClientRect().height : 0) + 'px';
}
function showLoading(el){
  const overlay = document.getElementById('load-overlay');
  if(!overlay) return;
  hideLoading();
  _positionLoadOverlay();
  overlay.hidden = false;
  if(el && window.MutationObserver){
    _loadObserver = new MutationObserver(hideLoading);
    _loadObserver.observe(el, {childList: true, subtree: true, characterData: true});
  }
  // Backstop — nothing should stay covered forever if a load somehow neither
  // renders nor reports.
  _loadTimer = setTimeout(hideLoading, 45000);
}
function hideLoading(){
  const overlay = document.getElementById('load-overlay');
  if(overlay) overlay.hidden = true;
  if(_loadObserver){ _loadObserver.disconnect(); _loadObserver = null; }
  if(_loadTimer){ clearTimeout(_loadTimer); _loadTimer = null; }
}
window.addEventListener('resize', () => {
  const overlay = document.getElementById('load-overlay');
  if(overlay && !overlay.hidden) _positionLoadOverlay();
});
// The overlay is positioned from the header's measured bottom edge, and a
// sticky header's bottom edge moves while the browser chrome collapses on
// scroll. Without this it keeps a stale top and creeps over the header.
document.addEventListener('scroll', () => {
  const overlay = document.getElementById('load-overlay');
  if(overlay && !overlay.hidden) _positionLoadOverlay();
  const lock = document.getElementById('doc-lock');
  if(lock && !lock.hidden) _positionDocLock();
}, {passive: true, capture: true});

let toastTimer;
function showToast(msg){
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(()=>t.classList.remove('show'), 1600);
}

// This leg's release, held for the life of the page. Keyed by leg id, not a
// bare object: LEG_ID is server-rendered per page load so today a leg switch
// is a full navigation and this can't outlive it — but this cache has already
// caused one stale-data bug (a saved FFD signature reading as unsaved, see
// submitSignature), and "it can't hold another leg's release" should be a
// property of the cache itself rather than of how the page happens to be
// reached.
let _releaseCache = null;
let _releaseCacheLeg = null;
let _releaseCacheEpoch = 0;
function _setReleaseCache(data){
  _releaseCacheEpoch++;
  _releaseCache = data;
  _releaseCacheLeg = data ? String(LEG_ID) : null;
}
function _getReleaseCache(){
  if(_releaseCache && _releaseCacheLeg === String(LEG_ID)) return _releaseCache;
  _releaseCache = null; _releaseCacheLeg = null;
  return null;
}
// READ-ONLY on purpose (cached_only). Opening a document must only ever show
// what was actually generated FOR THIS LEG — generating on demand here is what
// leaked another leg's OFP onto a leg nothing had been generated for, because
// the generator renders whatever OFP is on the SimBrief account, not this leg.
// Generating stays where the pilot asks for it explicitly: Release > Generate.
// quiet suppresses the toasts — restorePdfTabs() runs on every page load and
// must say nothing on a leg that simply has no release yet.
async function ensureRelease(quiet){
  const held = _getReleaseCache();
  if(held){
    await syncReleaseDocs();
    return _getReleaseCache();
  }
  const say = (m) => { if(!quiet) showToast(m); };
  if(!LEG_ID){ say('Open a flight first'); return null; }
  let r, data;
  const epoch = _releaseCacheEpoch;
  try {
    r = await fetch('/fos/' + LEG_ID + '/release', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({cached_only: true})});
    data = await r.json();
  } catch(e) { say('Request failed: ' + e); return null; }
  if(r.status === 404){ say('No release generated for this flight yet — generate one under Release'); return null; }
  if(!r.ok){ say('Failed: ' + (data.error || 'unknown error')); return null; }
  if(epoch !== _releaseCacheEpoch) return _getReleaseCache();
  _setReleaseCache(data);
  return data;
}
function b64ToBytes(b64){
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for(let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

// Refresh every open release tab from the same server snapshot. Keep its
// position and label, and never mix new metadata with old PDF bytes.
async function _replaceReleaseDocs(data){
  _setReleaseCache(data);
  const fields = {rls:'rls_pdf_b64', fi:'fi_pdf_b64', fil:'fil_pdf_b64',
    wb:'wb_pdf_b64', wbr:'wbr_pdf_b64', cabin_zone:'cabin_zone_pdf_b64', loadplan:'loadplan_pdf_b64', weather:'weather_pdf_b64',
    notams:'notams_pdf_b64', field_report:'field_report_pdf_b64'};
  _pdfTabs = _pdfTabs.filter(tab => {
    if(tab.kind !== 'release') return true;
    const kind = tab.key.replace(/^rel:/, '');
    const b64 = data && data[fields[kind]];
    if(!b64) return false;
    tab.bytes = b64ToBytes(b64);
    tab.meta = {fitForDuty: !!data.fit_for_duty,
      exportName: kind === 'loadplan' ? data.loadplan_filename : kind === 'rls' ? data.filename
        : (data.filename || 'release.pdf').replace('-RLS.pdf', '-' + kind.toUpperCase() + '.pdf')};
    return true;
  });
  if(_activePdfTab && _pdfTabIndex(_activePdfTab) < 0) _activePdfTab = null;
  _savePdfTabs();
  renderPdfTabs();
  const viewer = document.getElementById('pdf-view');
  if(viewer && viewer.classList.contains('active')){
    if(_activePdfTab) await activatePdfTab(_activePdfTab);
    else if(!data) closePdfView();
  }
  if(data) _applyCommandAvailability(data);
}

let _releaseSyncBusy = false;
let _releaseLastCheck = 0;
async function syncReleaseDocs(manual = false){
  if(!LEG_ID || _releaseSyncBusy || _ofpRefreshBusy) return;
  if(!manual && Date.now() - _releaseLastCheck < 15000) return;
  _releaseSyncBusy = true;
  const epoch = _releaseCacheEpoch;
  try {
    const r = await fetch('/fos/' + LEG_ID + '/release', {
      method:'POST', cache:'no-store', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({cached_only:true, metadata_only:true}),
    });
    if(epoch !== _releaseCacheEpoch || _ofpRefreshBusy) return;
    if(r.status === 404){
      await _replaceReleaseDocs(null);
      const el = document.getElementById('ov-release-state');
      if(el) el.textContent = 'Not generated yet';
      if(manual) showToast('No saved release for this flight yet');
      return;
    }
    if(!r.ok) throw new Error('Could not sync documents');
    const meta = await r.json();
    if(epoch !== _releaseCacheEpoch || _ofpRefreshBusy) return;
    const held = _getReleaseCache();
    const changed = held && (held.generated_at !== meta.generated_at ||
      held.generation !== meta.generation || !!held.fit_for_duty !== !!meta.fit_for_duty);
    let shown = meta;
    if(manual || changed){
      const full = await fetch('/fos/' + LEG_ID + '/release', {
        method:'POST', cache:'no-store', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({cached_only:true}),
      });
      if(!full.ok) throw new Error('Could not download updated documents');
      const data = await full.json();
      if(epoch !== _releaseCacheEpoch || _ofpRefreshBusy) return;
      await _replaceReleaseDocs(data);
      shown = data;
    }
    _releaseLastCheck = Date.now();
    const el = document.getElementById('ov-release-state');
    if(el) el.textContent = 'Generated ' + new Date(shown.generated_at).toLocaleString() +
      ' · rev .' + shown.generation;
    if(manual) showToast('Documents synced');
  } catch(e) {
    if(manual) showToast('Could not sync documents — try again');
  } finally {
    _releaseSyncBusy = false;
  }
}

document.addEventListener('visibilitychange', () => {
  if(document.visibilityState === 'visible') syncReleaseDocs();
});
window.addEventListener('pageshow', () => syncReleaseDocs());
window.addEventListener('focus', () => syncReleaseDocs());
setInterval(() => {
  if(document.visibilityState === 'visible' &&
     document.getElementById('pdf-view')?.classList.contains('active') &&
     _pdfTabs.some(tab => tab.kind === 'release')){
    syncReleaseDocs();
  }
}, 15000);
if(window.pdfjsLib){
  pdfjsLib.GlobalWorkerOptions.workerSrc = 'https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js';
}
let _pdfRenderToken = 0;
// Every page gets a correctly-sized placeholder up front, but only the
// pages near the viewport are ever rasterised, and they are released again
// once they scroll well clear. Rendering the whole document eagerly is what
// crashed the tab on the bigger company manuals: a page at device pixel
// ratio is roughly 2.7 MB of canvas, so a 200-page FOM asked the browser
// for gigabytes in one go.
//
// The placeholders carry each page's real aspect ratio, so the scrollbar is
// honest from the first paint and nothing jumps around as pages fill in.
let _pdfObserver = null;
let _pdfZoom = 'fit';
let _pdfApplyZoom = null;
// Own the two-finger gesture inside the PDF; never scale the app chrome.
function bindPdfPinch(container){
  if(container.dataset.pinchBound) return;
  container.dataset.pinchBound = '1';
  let pinch = null;
  const measure = touches => ({
    distance: Math.hypot(touches[0].clientX - touches[1].clientX,
                         touches[0].clientY - touches[1].clientY),
    x: (touches[0].clientX + touches[1].clientX) / 2,
    y: (touches[0].clientY + touches[1].clientY) / 2,
  });
  container.addEventListener('touchstart', e => {
    if(e.touches.length !== 2) return;
    e.preventDefault();
    if(!_pdfApplyZoom) return;
    pinch = {...measure(e.touches), scale: _pdfApplyZoom.scale, apply: _pdfApplyZoom};
  }, {passive:false, capture:true});
  container.addEventListener('touchmove', e => {
    if(e.touches.length !== 2) return;
    e.preventDefault();
    if(!pinch) return;
    if(pinch.apply !== _pdfApplyZoom){ pinch = null; return; }
    const point = measure(e.touches);
    const scale = pinch.scale * point.distance / Math.max(pinch.distance, 1);
    pinch.apply(scale, {x:pinch.x, y:pinch.y, nextX:point.x, nextY:point.y}, true);
    pinch.distance = point.distance;
    pinch.scale = pinch.apply.scale;
    pinch.x = point.x;
    pinch.y = point.y;
  }, {passive:false, capture:true});
  const finish = e => {
    if(!pinch || e.touches.length >= 2) return;
    const apply = pinch.apply;
    pinch = null;
    if(apply === _pdfApplyZoom) apply(apply.scale);
  };
  container.addEventListener('touchend', finish);
  container.addEventListener('touchcancel', finish);
  // Safari also emits gesture events; block its page-level zoom while
  // touch events above provide the document's scale and focal point.
  ['gesturestart','gesturechange','gestureend'].forEach(type =>
    container.addEventListener(type, e => e.preventDefault(), {passive:false, capture:true}));
  container.addEventListener('wheel', e => {
    if(!e.ctrlKey || !_pdfApplyZoom) return;
    e.preventDefault();
    _pdfApplyZoom(_pdfApplyZoom.scale * Math.exp(-e.deltaY * 0.01),
      {x:e.clientX, y:e.clientY, nextX:e.clientX, nextY:e.clientY});
  }, {passive:false, capture:true});
}

function _pageScroller(){ return document.querySelector('.main') || window; }

function _teardownPdfObserver(){
  if(_pdfObserver){ _pdfObserver.disconnect(); _pdfObserver = null; }
}

async function renderPdfInline(bytes, fitPage = false){
  const token = ++_pdfRenderToken;
  const container = document.getElementById('pdf-pages');
  // Capture on the whole viewer: a pinch can start on the unsigned
  // banner or toolbar, or straddle the banner and page.
  bindPdfPinch(document.getElementById('pdf-view'));
  _pdfZoom = 'fit';
  _teardownPdfObserver();
  _pdfApplyZoom = null;
  container.innerHTML = '<p style="color:#fff;">Rendering…</p>';
  const pdf = await pdfjsLib.getDocument({data: bytes}).promise;
  if(token !== _pdfRenderToken) return; // a newer open superseded this one
  container.innerHTML = '';
  const availableWidth = Math.max(container.clientWidth - 24, 1);
  let targetWidth;
  let layoutVersion = 0;
  // Render the bitmap at the screen's real device pixel ratio, not just
  // the CSS width — a canvas sized 1:1 to CSS pixels looks soft once the
  // browser upscales it on a Retina/high-DPI iPad. Same DPR-scaling
  // pattern the signature pad canvas already uses.
  const dpr = window.devicePixelRatio || 1;

  // Every slot is sized from page 1 rather than from its own page. getPage
  // is per-page work even though it rasterises nothing, and asking for all
  // of them up front is what made a 200-page manual sit blank for the best
  // part of a minute before the first page appeared. Documents are
  // overwhelmingly uniform, and the rare page that is not corrects its own
  // slot when it renders — a late nudge on one page beats a stall on all
  // of them. Opening is now O(1) in page count.
  const first = await pdf.getPage(1);
  if(token !== _pdfRenderToken) return;
  const nominal = first.getViewport({scale: 1});
  const availableHeight = Math.max(window.innerHeight - container.getBoundingClientRect().top - 44, 1);
  const fitWidth = fitPage
    ? Math.min(availableWidth, availableHeight * nominal.width / nominal.height)
    : Math.max(availableWidth, 280);
  targetWidth = _pdfZoom === 'fit' ? fitWidth : nominal.width * _pdfZoom;
  const slots = [];
  for(let n = 1; n <= pdf.numPages; n++){
    const slot = document.createElement('div');
    slot.className = 'pdf-slot';
    slot.style.width = targetWidth + 'px';
    // Reserve the height this page is expected to occupy, so the scrollbar
    // is honest from the first paint.
    slot.style.aspectRatio = nominal.width + ' / ' + nominal.height;
    slot.style.background = '#fff';
    slot.style.boxShadow = '0 1px 4px rgba(0,0,0,.35)';
    slot.dataset.page = String(n);
    container.appendChild(slot);
    slots.push({slot, page: (n === 1 ? first : null), rendered: false, rendering: false});
  }
  if(!slots.length) return;

  async function fill(entry){
    if(entry.rendered || entry.rendering || token !== _pdfRenderToken) return;
    entry.rendering = true;
    const version = layoutVersion;
    try {
      // Fetched here, not up front — this is the per-page cost that used to
      // be paid for the whole document before anything was shown.
      if(!entry.page) entry.page = await pdf.getPage(Number(entry.slot.dataset.page));
      if(token !== _pdfRenderToken) return;
      const base = entry.page.getViewport({scale: 1});
      // A page that is not the nominal size fixes its own slot.
      const want = base.width + ' / ' + base.height;
      if(entry.slot.style.aspectRatio.replace(/\s/g, '') !== want.replace(/\s/g, '')){
        entry.slot.style.aspectRatio = want;
      }
      const scale = (targetWidth / base.width) * dpr;
      const viewport = entry.page.getViewport({scale});
      const canvas = document.createElement('canvas');
      canvas.className = 'pdf-page';
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      canvas.style.width = '100%';
      canvas.style.display = 'block';
      await entry.page.render({canvasContext: canvas.getContext('2d'), viewport}).promise;
      if(token !== _pdfRenderToken || version !== layoutVersion){ canvas.width = 0; canvas.height = 0; return; }
      entry.slot.innerHTML = '';
      entry.slot.appendChild(canvas);
      entry.rendered = true;
    } catch(e) {
      if(token !== _pdfRenderToken || version !== layoutVersion) return;
      // A page that will not render should not take the document with it.
      entry.slot.innerHTML = '<p style="color:#900;padding:12px;font-size:12px;">page ' +
        entry.slot.dataset.page + ' failed to render</p>';
      entry.rendered = true;
    } finally {
      entry.rendering = false;
      if(token === _pdfRenderToken && version !== layoutVersion && nearby(entry)) fill(entry);
    }
  }

  function release(entry){
    if(!entry.rendered) return;
    // Zero the canvas before dropping it: some browsers hold the backing
    // store until the element is collected otherwise.
    const c = entry.slot.querySelector('canvas');
    if(c){ c.width = 0; c.height = 0; }
    entry.slot.innerHTML = '';
    entry.rendered = false;
  }

  function nearby(entry){
    const rect = entry.slot.getBoundingClientRect();
    return rect.bottom > -window.innerHeight && rect.top < window.innerHeight * 2;
  }
  _pdfApplyZoom = (scale, focal, preview = false) => {
    if(token !== _pdfRenderToken) return;
    const y = focal ? focal.y : 0;
    const anchor = slots.find(e => e.slot.getBoundingClientRect().bottom > y);
    const before = anchor ? anchor.slot.getBoundingClientRect() : null;
    const fractionX = before && focal ? (focal.x - before.left) / before.width : 0;
    const fractionY = before && focal ? (focal.y - before.top) / before.height : 0;
    _pdfZoom = Math.max(fitWidth / nominal.width, Math.min(fitWidth * 4 / nominal.width, scale));
    targetWidth = nominal.width * _pdfZoom;
    _pdfApplyZoom.scale = _pdfZoom;
    // Stretch existing canvases during the gesture, then rasterise once
    // fingers lift. Do not blank pages or start a render on every move.
    if(!preview) layoutVersion++;
    slots.forEach(e => {
      if(!preview) release(e);
      e.slot.style.width = targetWidth + 'px';
    });
    if(anchor && before){
      let after = anchor.slot.getBoundingClientRect();
      if(focal){
        container.scrollLeft += after.left + fractionX * after.width - focal.nextX;
        _pageScroller().scrollBy(0, after.top + fractionY * after.height - focal.nextY);
      } else _pageScroller().scrollBy(0, after.top - before.top);
    }
    if(!preview) slots.filter(nearby).forEach(fill);
  };
  _pdfApplyZoom.scale = targetWidth / nominal.width;

  // Without IntersectionObserver there is no way to know what is on screen,
  // and a viewer stuck on page 1 forever is worse than a heavy one. Fall
  // back to the old eager render — correct, just costly, and only on
  // browsers old enough to lack an API iOS has had since 12.2.
  if(typeof IntersectionObserver === 'undefined'){
    for(const e of slots){
      if(token !== _pdfRenderToken) return;
      await fill(e);
    }
    return;
  }

  // rootMargin renders a screen ahead and behind, so scrolling at a normal
  // speed never catches a blank page; anything further out is released.
  _pdfObserver = new IntersectionObserver((entries) => {
    if(token !== _pdfRenderToken) return;
    entries.forEach(e => {
      const entry = slots[Number(e.target.dataset.page) - 1];
      if(!entry) return;
      if(e.isIntersecting) fill(entry); else release(entry);
    });
  }, {root: null, rootMargin: '150% 0px', threshold: 0.01});
  slots.forEach(e => _pdfObserver.observe(e.slot));

  // The observer only fires on the next frame; paint page 1 immediately so
  // the viewer is never briefly blank.
  await fill(slots[0]);
}
// ---------------------------------------------------------------------
// Tabbed PDF viewer. One #pdf-view is shared by release paperwork and by
// company documents, so the strip covers both kinds at once and a release,
// its W&B and a manual can all be held open together.
//
// A tab keeps the PDF BYTES and re-renders when selected; only the ACTIVE
// tab has canvases in the DOM. That split is deliberate. Bytes are a few
// hundred KB, but a rendered page at device pixel ratio is roughly 2.7 MB,
// so an OFP is ~50 MB of canvas — keeping several tabs' pages alive is how
// you get iOS Safari to evict the whole app mid-flight.
let _pdfTabs = [];
let _activePdfTab = null;

// Which documents are open, and which one was showing, kept across reloads.
// Only the KEYS are stored — never the PDF bytes. Those are megabytes, they
// go stale the moment the release is regenerated, and localStorage is the
// wrong place for a document. The bytes are re-fetched from the release the
// tab is reopened against, so a restored tab always shows current paperwork
// rather than a snapshot from before the last refresh.
const _PDF_TABS_KEY = 'fos_pdf_tabs_' + (typeof LEG_ID !== 'undefined' ? LEG_ID : '');

function _savePdfTabs(){
  try {
    localStorage.setItem(_PDF_TABS_KEY, JSON.stringify({
      keys: _pdfTabs.filter(t => t.kind === 'release').map(t => t.key),
      active: _activePdfTab,
    }));
  } catch(e) { /* private mode, quota — losing tab state is not worth an error */ }
}

function _readSavedPdfTabs(){
  try {
    const raw = localStorage.getItem(_PDF_TABS_KEY);
    if(!raw) return null;
    const v = JSON.parse(raw);
    return (v && Array.isArray(v.keys)) ? v : null;
  } catch(e) { return null; }
}

// Reopens whatever was open last time, and failing that seeds from Saved
// Docs — the documents the pilot bookmarked are exactly the ones they want
// waiting for them. Silent: it must never steal the view or toast on a
// leg whose release has since been regenerated away.
async function restorePdfTabs(){
  if(typeof LEG_ID === 'undefined' || !LEG_ID) return;
  if(_pdfTabs.length) return;
  const saved = _readSavedPdfTabs();
  let keys = saved ? saved.keys : [];
  if(!keys.length){
    keys = (LEG_BOOKMARKED_DOCS || [])
      .map(code => DOC_CODE_TO_KIND[code])
      .filter(Boolean)
      .map(m => 'rel:' + m[0]);
  }
  if(!keys.length) return;
  const data = await ensureRelease(true);
  if(!data) return;                        // nothing on file — nothing to reopen
  const byKind = {rls:'rls_pdf_b64', fi:'fi_pdf_b64', fil:'fil_pdf_b64', wb:'wb_pdf_b64', wbr:'wbr_pdf_b64', cabin_zone:'cabin_zone_pdf_b64', loadplan:'loadplan_pdf_b64',
                  weather:'weather_pdf_b64', notams:'notams_pdf_b64',
                  field_report:'field_report_pdf_b64'};
  const labelFor = {};
  Object.keys(DOC_CODE_TO_KIND).forEach(code => {
    const m = DOC_CODE_TO_KIND[code];
    labelFor['rel:' + m[0]] = m[1];
  });
  keys.forEach(key => {
    const kind = key.replace(/^rel:/, '');
    const b64 = data[byKind[kind]];
    if(!b64) return;                       // not in this release any more
    _pdfTabs.push({
      key: key, label: labelFor[key] || kind.toUpperCase(), kind: 'release',
      bytes: b64ToBytes(b64),
      meta: {
        fitForDuty: !!data.fit_for_duty,
        exportName: kind === 'loadplan' ? data.loadplan_filename : kind === 'rls' ? data.filename
                  : (data.filename || 'release.pdf').replace('-RLS.pdf', '-' + kind.toUpperCase() + '.pdf'),
      },
    });
  });
  if(!_pdfTabs.length) return;
  const want = saved && saved.active && _pdfTabIndex(saved.active) >= 0
    ? saved.active : _pdfTabs[0].key;
  _activePdfTab = want;
  // Persist the seeded set too, so closing one of the Saved-Docs tabs
  // sticks instead of being re-seeded on the next load.
  _savePdfTabs();
  renderPdfTabs();
}

function _pdfTabIndex(key){ return _pdfTabs.findIndex(t => t.key === key); }

// The tab strip pins under the header, so it needs the header's real height
// — which moves with the safe-area inset and with the title wrapping.
function _syncTopbarHeight(){
  const tb = document.querySelector('#pdf-view .topbar');
  if(!tb) return;
  document.documentElement.style.setProperty(
    '--topbar-h', Math.round(tb.getBoundingClientRect().height) + 'px');
}

function renderPdfTabs(){
  _syncTopbarHeight();
  const strip = document.getElementById('pdf-tabs');
  strip.innerHTML = '';
  // Shown from the FIRST tab. It used to wait for a second one, on the
  // reasoning that the title bar already names a lone document and a strip
  // holding one chip is wasted height — but that made opening a single
  // saved doc look like the tabs were missing entirely, with no hint that
  // opening another would keep this one. One chip is the affordance.
  //
  // Still hidden while an untabbed company document is showing:
  // _activePdfTab is null then, so no chip matches what is on screen.
  strip.style.display = (_pdfTabs.length >= 1 && _activePdfTab) ? 'flex' : 'none';
  _pdfTabs.forEach(t => {
    const el = document.createElement('button');
    el.type = 'button';
    el.className = 'pdf-tab' + (t.key === _activePdfTab ? ' active' : '');
    el.onclick = () => activatePdfTab(t.key);
    const name = document.createElement('span');
    name.textContent = t.label;
    el.appendChild(name);
    const x = document.createElement('span');
    x.className = 'pdf-tab-x';
    x.textContent = "\u00d7";
    x.setAttribute('aria-label', 'Close ' + t.label);
    x.onclick = (e) => { e.stopPropagation(); closePdfTab(t.key); };
    el.appendChild(x);
    strip.appendChild(el);
  });
  const active = strip.querySelector('.pdf-tab.active');
  if(active && active.scrollIntoView) active.scrollIntoView({block:'nearest', inline:'nearest'});
}

// Opens a document, or focuses it if it is already open. Re-opening also
// refreshes the stored copy, so a regenerated release replaces its tab
// instead of leaving a stale one beside a new one.
async function openPdfTab(tab){
  const i = _pdfTabIndex(tab.key);
  if(i >= 0) _pdfTabs[i] = tab; else _pdfTabs.push(tab);
  // Coming back from an untabbed company document.
  _currentCompanyDoc = null;
  showView('pdf');
  _savePdfTabs();
  await activatePdfTab(tab.key);
}

// Download, Print and Share are release-document controls. A company manual
// is read in the app and never leaves it, so they are hidden rather than
// disabled there — a greyed control invites a question about why it does
// not work.
function _setPdfActions(on){
  ['pdf-export-link', 'pdf-print-btn', 'pdf-share-btn', 'pdf-more-btn'].forEach(id => {
    const el = document.getElementById(id);
    if(el) el.hidden = !on;
  });
  if(!on){
    closePdfMore();
    const a = document.getElementById('pdf-export-link');
    if(a){ a.removeAttribute('href'); a.removeAttribute('download'); }
  }
}

function togglePdfMore(){
  const m = document.getElementById('pdf-more-menu');
  const b = document.getElementById('pdf-more-btn');
  if(!m) return;
  const open = m.hidden;
  m.hidden = !open;
  if(b) b.setAttribute('aria-expanded', open ? 'true' : 'false');
}
function closePdfMore(){
  const m = document.getElementById('pdf-more-menu');
  if(m && !m.hidden){ m.hidden = true;
    const b = document.getElementById('pdf-more-btn');
    if(b) b.setAttribute('aria-expanded', 'false'); }
}
document.addEventListener('click', (e) => {
  if(!e.target.closest('#pdf-more-menu') && !e.target.closest('#pdf-more-btn')) closePdfMore();
});

function _activePdfBytes(){
  const t = _pdfTabs[_pdfTabIndex(_activePdfTab)];
  if(t) return {bytes: t.bytes, name: (t.meta && t.meta.exportName) || (t.label + '.pdf')};
  // A company document is untabbed and read-in-app only — no bytes handed
  // out, which is what keeps Download/Print/Share off it.
  return null;
}

function printCurrentPdf(){
  closePdfMore();
  const cur = _activePdfBytes();
  if(!cur){ showToast('Nothing to print'); return; }
  // A hidden iframe rather than window.open: iOS Safari blocks the popup
  // when it is not the direct result of the tap, and an iframe prints the
  // PDF itself rather than a screenshot of the canvas.
  const url = URL.createObjectURL(new Blob([cur.bytes.slice()], {type: 'application/pdf'}));
  const frame = document.createElement('iframe');
  frame.style.cssText = 'position:fixed;right:0;bottom:0;width:1px;height:1px;border:0;opacity:0;';
  frame.src = url;
  frame.onload = () => {
    try { frame.contentWindow.focus(); frame.contentWindow.print(); }
    catch(e) { showToast('Printing is not available here'); }
    // Left in the DOM until the print dialog is done with it; revoking or
    // removing immediately cancels the job on some browsers.
    setTimeout(() => { URL.revokeObjectURL(url); frame.remove(); }, 60000);
  };
  document.body.appendChild(frame);
}

async function shareCurrentPdf(){
  closePdfMore();
  const cur = _activePdfBytes();
  if(!cur){ showToast('Nothing to share'); return; }
  const file = new File([cur.bytes.slice()], cur.name, {type: 'application/pdf'});
  // canShare with the actual file, not just a feature check: iOS reports
  // navigator.share on desktop Safari too, where sharing a FILE fails.
  if(navigator.canShare && navigator.canShare({files: [file]})){
    try { await navigator.share({files: [file], title: cur.name}); }
    catch(e) { if(e && e.name !== 'AbortError') showToast('Share failed: ' + e.message); }
    return;
  }
  showToast('Sharing is not available on this device — use Download');
}

async function reloadCurrentPdf(){
  closePdfMore();
  const tab = _pdfTabs[_pdfTabIndex(_activePdfTab)];
  if(tab && tab.kind === 'release') await syncReleaseDocs(true);
  else if(_activePdfTab) activatePdfTab(_activePdfTab);
  else showToast('Nothing open');
}

function closeAllPdfTabs(){
  closePdfMore();
  _pdfTabs = [];
  _activePdfTab = null;
  _savePdfTabs();
  renderPdfTabs();
  closePdfView();
}

async function activatePdfTab(key){
  const tab = _pdfTabs[_pdfTabIndex(key)];
  if(!tab) return;
  _activePdfTab = key;
  _savePdfTabs();
  renderPdfTabs();
  document.getElementById('pdf-view-title').textContent = tab.label;
  const exportLink = document.getElementById('pdf-export-link');
  const banner = document.getElementById('pdf-ffd-banner');
  if(tab.kind === 'company'){
    // The same object the tab holds, so acknowledging updates both at once.
    _currentCompanyDoc = tab.meta;
    banner.style.display = 'none';
    // Company documents are read-in-app only: no Download/Print/Share, and
    // no blob URL minted for them either.
    _setPdfActions(false);
    paintCompanyDocAckBar();
  } else {
    _currentCompanyDoc = null;
    document.getElementById('pdf-ack-bar').style.display = 'none';
    _setPdfActions(true);
    // Soft gate — viewing always works; Download locks until FFD is signed.
    // Print and Share stay available: both are ways of READING the document,
    // which the gate has never blocked.
    if(tab.meta.fitForDuty){
      exportLink.href = '/fos/' + LEG_ID + '/release/download/' + encodeURIComponent(tab.key.slice(4));
      exportLink.style.opacity = '';
      exportLink.onclick = null;
      banner.style.display = 'none';
    } else {
      exportLink.removeAttribute('href');
      exportLink.style.opacity = '0.4';
      exportLink.onclick = (e) => { e.preventDefault(); showToast('Sign Fit for Duty first to export'); };
      banner.style.display = '';
    }
  }
  try {
    // .slice() is load-bearing: PDF.js takes ownership of the buffer it is
    // handed and detaches it, which would leave this tab holding an empty
    // array the second time it is selected.
    await renderPdfInline(tab.bytes.slice(), tab.key === 'rel:cabin_zone');
  } catch(e) {
    document.getElementById('pdf-pages').innerHTML = '<p style="color:#fff;padding:20px;">Failed to render this PDF: ' + e + '</p>';
  }
}

function closePdfTab(key){
  const i = _pdfTabIndex(key);
  if(i < 0) return;
  _pdfTabs.splice(i, 1);
  _savePdfTabs();
  if(key !== _activePdfTab){ renderPdfTabs(); return; }
  _pdfRenderToken++; // whatever is rendering belongs to a tab that is gone
  if(!_pdfTabs.length){
    _activePdfTab = null;
    renderPdfTabs();
    closePdfView();
    return;
  }
  activatePdfTab(_pdfTabs[Math.min(i, _pdfTabs.length - 1)].key);
}

async function viewDoc(kind, label){
  const data = await ensureRelease();
  if(!data) return;
  const field = {rls:'rls_pdf_b64', fi:'fi_pdf_b64', fil:'fil_pdf_b64', wb:'wb_pdf_b64', wbr:'wbr_pdf_b64', cabin_zone:'cabin_zone_pdf_b64', loadplan:'loadplan_pdf_b64', weather:'weather_pdf_b64', notams:'notams_pdf_b64', field_report:'field_report_pdf_b64'}[kind];
  const b64 = data[field];
  if(!b64){ showToast(label + ' not available in this release'); return; }
  await openPdfTab({
    key: 'rel:' + kind,
    label: label,
    kind: 'release',
    bytes: b64ToBytes(b64),
    meta: {
      fitForDuty: !!data.fit_for_duty,
      exportName: kind === 'loadplan' ? data.loadplan_filename : kind === 'rls' ? data.filename
                : (data.filename || 'release.pdf').replace('-RLS.pdf', '-' + kind.toUpperCase() + '.pdf'),
    },
  });
}

// Leaves the viewer without discarding the tabs — reopening any document
// brings the whole set back, which is the point of having them. Only
// closing the last tab tears the viewer down.
function closePdfView(){
  _pdfRenderToken++; // cancel any render still in flight
  _teardownPdfObserver();
  _pdfApplyZoom = null;
  document.getElementById('pdf-pages').innerHTML = '';
  // pdf-view is shared: a release PDF backs out to All Commands, but a
  // company doc came from the Docs tab — and All Commands is leg-scoped,
  // so on /docs (no leg) backing out there lands on an empty view.
  const active = _pdfTabs[_pdfTabIndex(_activePdfTab)];
  const wasCompanyDoc = active ? active.kind === 'company' : !!_currentCompanyDoc;
  _currentCompanyDoc = null;
  showView(wasCompanyDoc ? 'doclocker' : 'allcommands');
}
// Refresh received aircraft times without replacing an edited HI117 form.
let _aircraftCompletionKey = null;
let _aircraftFfdKey = null;
setInterval(async () => {
  if(typeof LEG_ID === 'undefined' || !LEG_ID || document.hidden) return;
  try {
    const response = await fetch('/fos/' + LEG_ID + '/completion', {cache:'no-store'});
    if(!response.ok) return;
    const data = await response.json();
    const key = JSON.stringify([data.completion, data.flight_status]);
    const ffdKey = JSON.stringify([data.fit_for_duty, data.ffd_signed_at, data.ffd_signed_by]);
    if(ffdKey !== _aircraftFfdKey && data.fit_for_duty && data.ffd_signed_at){
      _applySignedRow('ffd', data.ffd_signed_by || '', data.ffd_signed_at);
      const badge = document.getElementById('ffd-badge');
      if(badge) badge.classList.remove('inactive');
      const banner = document.getElementById('allcommands-ffd-banner');
      if(banner) banner.style.display = 'none';
      const cached = _getReleaseCache();
      if(cached) _setReleaseCache({...cached, fit_for_duty:true});
      _pdfTabs.forEach(tab => { if(tab.kind === 'release') tab.meta.fitForDuty = true; });
      const active = _pdfTabs[_pdfTabIndex(_activePdfTab)];
      if(active?.kind === 'release' && document.getElementById('pdf-view')?.classList.contains('active')) await activatePdfTab(_activePdfTab);
    }
    _aircraftFfdKey = ffdKey;
    for(const [id, value] of [['ov-dep-time',data.departure_time_html], ['ov-arr-time',data.arrival_time_html]]){
      const element = document.getElementById(id);
      if(element && typeof value === 'string') element.innerHTML = value;
    }
    const arrivalDate = document.getElementById('ov-arr-date');
    if(arrivalDate && typeof data.arrival_date_display === 'string') arrivalDate.textContent = data.arrival_date_display;
    const form = document.querySelector('#motlog-body form');
    if(key !== _aircraftCompletionKey && document.getElementById('motlog-view')?.classList.contains('active') && !form?.dataset.dirty && !form?.contains(document.activeElement)) await showMotLog();
    _aircraftCompletionKey = key;
  } catch(e) { /* Keep the current display during a connection interruption. */ }
}, 10000);
let _oooiLegId = LEG_ID;
async function showMotLog(notice='', selectedLegId=_oooiLegId){
  _oooiLegId = selectedLegId;
  showView('motlog');
  const body = document.getElementById('motlog-body');
  showLoading(body);
  body.innerHTML = '';
    const hhmm = minutes => Math.floor(minutes / 60) + ':' + String(minutes % 60).padStart(2, '0');
  try {
    const response = await fetch('/fos/' + selectedLegId + '/completion');
    const history = await response.json();
    if(!response.ok) throw new Error(history.error || 'Could not load flight time');
    const choicesResponse = await fetch('/flight-time/legs', {cache:'no-store'});
    const choices = await choicesResponse.json();
    if(!choicesResponse.ok) throw new Error(choices.error || 'Could not load saved flights');
    const picker = document.createElement('label');
    picker.className = 'recovery-context-note hi117-flight-picker';
    picker.textContent = 'Flight to correct';
    const select = document.createElement('select');
    select.setAttribute('aria-label', 'Flight to correct');
    (choices.legs || []).forEach(leg => {
      const option = document.createElement('option');
      option.value = leg.id;
      option.textContent = leg.date + ' · ' + (leg.flight_number || '—') + ' ' + leg.origin + ' → ' + leg.destination +
        (leg.seq ? ' · SEQ ' + leg.seq : '') + (leg.duty_day ? ' · Day ' + leg.duty_day : '') +
        (leg.recorded ? ' · Recorded' : '');
      option.selected = Number(leg.id) === Number(selectedLegId);
      select.appendChild(option);
    });
    select.onchange = () => showMotLog('', Number(select.value));
    picker.appendChild(select);
    body.appendChild(picker);
    const card = document.createElement('div');
    card.className = 'panel-card hi117-card';
    card.innerHTML = '<div class="panel-card-hdr">Flight time</div>';
    const metrics = document.createElement('div'); metrics.className = 'hi117-metrics';
    history.scorecard.windows.forEach(w => {
      const row = document.createElement('div');
      row.className = 'hi117-metric' + (w.exceeded_minutes ? ' over-limit' : '');
      const title = document.createElement('span'); title.className = 'hi117-period';
      title.textContent = w.days === 28 ? '28 days · 672 hours' : w.days + ' days';
      const used = document.createElement('strong'); used.textContent = hhmm(w.used_minutes);
      const unit = document.createElement('span'); unit.textContent = 'hours flown';
      const available = document.createElement('span'); available.className = 'hi117-available';
      available.textContent = w.limit_minutes === null ? 'Informational' : w.exceeded_minutes ? hhmm(w.exceeded_minutes) + ' over limit' : hhmm(w.available_minutes) + ' available';
      row.append(title, used, unit, available);
      if(w.limit_minutes !== null){
        const progress = document.createElement('progress'); progress.max = w.limit_minutes; progress.value = w.used_minutes;
        progress.setAttribute('aria-label', title.textContent + ' flight time used');
        const limit = document.createElement('span'); limit.className = 'hi117-limit'; limit.textContent = hhmm(w.limit_minutes) + ' hour limit';
        row.append(progress, limit);
      }
      metrics.appendChild(row);
    });
    card.appendChild(metrics);
    const note = document.createElement('p');
    note.className = 'recovery-context-note';
    note.textContent = history.scorecard.completed_legs + ' recorded completed legs. Availability uses only recorded flying; planned, cancelled and deadhead legs must not be logged. Annual window uses UTC calendar days. Duty/rest history is not inferred from flight time.';
    card.appendChild(note);
    const form = document.createElement('form');
    form.className = 'actual-time-form';
    form.addEventListener('input', () => { form.dataset.dirty = 'true'; });
    form.addEventListener('change', () => { form.dataset.dirty = 'true'; });
    form.addEventListener('click', event => { if(event.target.closest('[data-now]')) form.dataset.dirty = 'true'; });
    form.innerHTML = '<strong>Actual OUT / OFF / ON / IN · Zulu</strong><p class="recovery-context-note">HHMM · UTC date for each event.</p>' +
      ['out','off','on','in'].map(key => '<div class="hi117-time-row"><label>' + key.toUpperCase() + ' (Z)<input name="' + key + '" type="text" inputmode="numeric" maxlength="4" pattern="[0-9]{4}" placeholder="HHMM" ' + (key === 'out' ? 'required' : '') + '></label><label>Date (UTC)<input type="date" name="' + key + '_date" required></label><button type="button" data-now="' + key + '" class="back-link">Now</button></div>').join('') +
      '<p data-preview class="recovery-context-note"></p><button type="submit">Save times</button> <button type="button" data-clear class="back-link">Clear times</button><p role="status" aria-live="polite"></p>';
    const today = new Date().toISOString().slice(0,10);
    ['out', 'off', 'on', 'in'].forEach(key => {
      const value = history.completion && history.completion[key];
      form.elements[key].value = value ? new Date(value).toISOString().slice(11,16).replace(':','') : '';
      form.elements[key + '_date'].value = value ? new Date(value).toISOString().slice(0,10) : (history.completion?.out ? new Date(history.completion.out).toISOString().slice(0,10) : today);
    });
    const timeValue = key => {
      const value = form.elements[key].value.trim();
      if(!/^[0-2][0-9][0-5][0-9]$/.test(value) || Number(value.slice(0,2)) > 23) return null;
      return value.slice(0,2) + ':' + value.slice(2);
    };
    const preview = () => {
      const out = timeValue('out'), incoming = timeValue('in');
      const target = form.querySelector('[data-preview]');
      if(!out || !incoming){ target.textContent = 'Only flights with both OUT and IN count toward completed flight time.'; return; }
      const arrival = new Date(form.elements.in_date.value + 'T' + incoming + ':00Z');
      const duration = (arrival - Date.parse(form.elements.out_date.value + 'T' + out + ':00Z')) / 60000;
      if(!(duration > 0)){ target.textContent = 'IN must be later than OUT. Check the arrival date.'; return; }
      target.textContent = 'Block ' + hhmm(duration) + ' · IN ' + form.elements.in_date.value + ' at ' + incoming + 'Z';
      if(history.arrival_timezone){
        const localArrival = new Intl.DateTimeFormat('en-US', {
          timeZone: history.arrival_timezone, month: 'short', day: 'numeric',
          year: 'numeric', hour: 'numeric', minute: '2-digit', hour12: true
        }).format(arrival);
        target.textContent += ' · Destination local ' + localArrival;
      }
    };
    ['out','off','on','in'].forEach(key => {
      [key, key + '_date'].forEach(name => {
        form.elements[name].addEventListener('input', preview);
        form.elements[name].addEventListener('change', preview);
      });
    });
    form.querySelectorAll('[data-now]').forEach(button => { button.onclick = () => {
      const key = button.dataset.now, now = new Date().toISOString();
      form.elements[key].value = now.slice(11,16).replace(':','');
      form.elements[key + '_date'].value = now.slice(0,10);
      preview();
    }; });
    form.querySelector('[role="status"]').textContent = notice;
    preview();
    const save = async method => {
      const status = form.querySelector('[role="status"]');
      const buttons = form.querySelectorAll('button');
      try {
        const out = timeValue('out'), incoming = timeValue('in');
        if(method === 'POST' && (!out || (form.elements.in.value.trim() && !incoming))) throw new Error('Choose an OUT time and check the IN time. All dates and times are UTC (Zulu).');
        buttons.forEach(button => { button.disabled = true; });
        status.textContent = 'Saving times and updating following legs…';
        const r = await fetch('/fos/' + selectedLegId + '/completion', {method, headers:{'Content-Type':'application/json'},
          body: method === 'POST' ? JSON.stringify(Object.fromEntries(['out','off','on','in'].map(key => { const time = timeValue(key); if(form.elements[key].value.trim() && !time) throw new Error('Check ' + key.toUpperCase() + ' time.'); return [key, time ? form.elements[key + '_date'].value + 'T' + time + ':00Z' : '']; }))) : undefined});
        const result = await r.json();
        if(!r.ok) throw new Error(result.error || 'Could not save');
        const departureTime = Number(selectedLegId) === Number(LEG_ID) && document.getElementById('ov-dep-time');
        if(departureTime && typeof result.departure_time_html === 'string') departureTime.innerHTML = result.departure_time_html;
        const arrivalTime = Number(selectedLegId) === Number(LEG_ID) && document.getElementById('ov-arr-time');
        if(arrivalTime && typeof result.arrival_time_html === 'string') arrivalTime.innerHTML = result.arrival_time_html;
        const arrivalDate = Number(selectedLegId) === Number(LEG_ID) && document.getElementById('ov-arr-date');
        if(arrivalDate && typeof result.arrival_date_display === 'string') arrivalDate.textContent = result.arrival_date_display;
        const count = (result.adjusted_legs || []).length;
        const outDelay = Number(result.out_delay_minutes || 0);
        let noticeText = method === 'DELETE' ? 'Times cleared.' : 'Dates and times saved. Flight time recalculated.';
        if(method === 'POST' && outDelay > 0) noticeText += ' Actual OUT delays this flight ' + outDelay + ' minute(s).';
        noticeText += count ? ' ' + count + ' following leg(s) adjusted for turn or rest.' : ' Following legs checked; no additional turn or rest delay required.';
        await showMotLog(noticeText, selectedLegId);
      } catch(e) { status.textContent = e.message; }
      finally { buttons.forEach(button => { button.disabled = false; }); }
    };
    form.onsubmit = event => { event.preventDefault(); save('POST'); };
    form.querySelector('[data-clear]').onclick = () => save('DELETE');
    const flightStatus = document.createElement('p');
    flightStatus.className = 'hi117-status';
    flightStatus.textContent = 'Flight status: ' + history.flight_status;
    card.appendChild(flightStatus);
    card.appendChild(form);
    if((history.adjusted_legs || []).length){
      const heading = document.createElement('div');
      heading.className = 'panel-card-hdr';
      heading.textContent = 'Following legs · updated estimates (airport local)';
      card.appendChild(heading);
      history.adjusted_legs.forEach(leg => {
        const line = document.createElement('div');
        line.className = 'doc-row';
        line.textContent = 'Day ' + leg.duty_day + ' · Leg ' + (leg.leg_index+1) + ' · ' + leg.est_out +
          (leg.departure_day_offset ? ' (+' + leg.departure_day_offset + ' day)' : '') + ' → ' + leg.est_in +
          (leg.arrival_day_offset ? ' (+' + leg.arrival_day_offset + ' day)' : '') + ' · ' + leg.turn_reason;
        card.appendChild(line);
      });
    }
    body.appendChild(card);
  } catch(e) { body.textContent = e.message; return; }
  if(!LEG_SEQ){ const note = document.createElement('p'); note.textContent = 'No sequence duty information for this flight.'; body.appendChild(note); return; }
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(LEG_SEQ) + '/mot-log');
    const data = await r.json();
    if(!r.ok){ const note = document.createElement('p'); note.textContent = data.error || 'Duty information unavailable'; body.appendChild(note); return; }
    if(!data.legs.length){ const note = document.createElement('p'); note.textContent = 'No legs in this sequence.'; body.appendChild(note); return; }
    let lastDay = null;
    data.legs.forEach(leg => {
      if(leg.duty_day !== lastDay){
        lastDay = leg.duty_day;
        const hdr = document.createElement('div');
        hdr.className = 'panel-card-hdr';
        hdr.style.cssText = 'padding:14px 17px 6px;';
        hdr.textContent = 'Day ' + _dayCalendarNumber({legs: [leg], duty_day: leg.duty_day});
        body.appendChild(hdr);
        const anchor = document.createElement('p');
        anchor.className = 'recovery-context-note';
        anchor.textContent = leg.duty_started_at
          ? ('Duty clock started with first FFD: ' + new Date(leg.duty_started_at).toLocaleString())
          : 'No FFD signature recorded for this day; MOT is provisional.';
        if(leg.mot_basis){
          const basis = leg.mot_basis;
          anchor.textContent = 'First FFD: ' + basis.duty_start_display + ' · ' + basis.fdp_limit_hours +
            'h FDP · Final IN deadline: ' + basis.deadline_display +
            '. Each MOT counts back remaining block time and 30-minute turns.';
        }
        body.appendChild(anchor);
      }
      const row = document.createElement('div');
      row.className = 'doc-row';
      row.style.cssText = 'display:block;';
      const signedText = leg.generated
        ? (leg.fit_for_duty
            ? ('FFD signed' + (leg.signed_by ? (' by ' + leg.signed_by) : '') + (leg.signed_at ? (' at ' + new Date(leg.signed_at).toLocaleString()) : ''))
            : 'Generated — FFD not signed')
        : 'Not generated yet';
      row.innerHTML =
        '<div style="display:flex;justify-content:space-between;align-items:baseline;">' +
          '<span style="font-weight:700;font-size:15px;">' + (leg.flight_number || '—') + ' ' + leg.origin + '→' + leg.destination + '</span>' +
          '<span class="mot-time" style="font-size:15px;">' + leg.mot_display + '</span>' +
        '</div>' +
        '<div style="font-size:12.5px;color:' + (leg.fit_for_duty ? 'var(--label)' : 'var(--red)') + ';margin-top:3px;">' + signedText + '</div>' +
        (leg.fdp_remaining ? '<div style="font-size:12.5px;color:var(--label);margin-top:2px;">FDP ' + leg.fdp_remaining + '</div>' : '');
      body.appendChild(row);
    });
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}

// Fit for Duty and the eFlight Plan share the same canvas/signature slot
// on the leg (there's only ever one "current" signature, not one per
// document) — _signKind just tracks which check icon and which follow-up
// effect (fit_for_duty=True server-side, see sign_leg) this particular
// signing session is for.
let _signKind = 'eflightplan';
const _SIGN_KIND_COPY = {
  ffd: {title: 'Sign Fit for Duty Declaration', line: 'Attests you are fit for duty on this flight'},
  eflightplan: {title: 'Sign eFlight Plan', line: 'Acknowledges receipt of the current release'},
};
// Same "Signed by <user> at HH:MMZ" + Re-sign markup _sign_row_html()
// renders server-side — kept in sync so a fresh sign updates the row
// in place (no reload needed) with exactly what a reload would show.
const _SIGN_ROW_IDS = {ffd: 'ffd-doc-check', eflightplan: 'sign-check'};
function _applySignedRow(kind, signedBy, signedAtIso){
  const desc = document.getElementById(kind + '-desc');
  const action = document.getElementById(kind + '-primary-action');
  if(!desc || !action) return;
  const d = new Date(signedAtIso);
  const hhmm = String(d.getUTCHours()).padStart(2, '0') + ':' + String(d.getUTCMinutes()).padStart(2, '0');
  desc.innerHTML = signedBy
    ? ('Signed by <b>' + signedBy.replace(/</g, '&lt;') + '</b> at <b>' + hhmm + '</b>Z')
    : ('Signed at <b>' + hhmm + '</b>Z');
  const elemId = _SIGN_ROW_IDS[kind] || (kind + '-doc-check');
  // Template literal deliberately, not quote-concatenation — this file's
  // standing rule (a bare \' inside a Python triple-quoted string silently
  // collapses to a literal ', breaking a JS string boundary) makes nested
  // single/double quoting in these onclick attributes an easy way to
  // corrupt this exact script block.
  action.innerHTML =
    `<svg id="${elemId}" class="check signed" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round" onclick="openSignPad('${kind}')"><path d="M20 6L9 17l-5-5"/></svg>` +
    `<a href="#" class="resign-link" onclick="openSignPad('${kind}');return false;">Re-sign</a>` +
    (kind === 'ffd' ? `<a href="#" class="resign-link" onclick="unsignFFD();return false;">Unsign</a>` : '');
}
async function unsignFFD(){
  if(!confirm('Clear Fit for Duty for this flight? The duty clock will be recalculated from remaining signatures.')) return;
  try {
    const r = await fetch('/fos/' + LEG_ID + '/unsign-ffd', {method: 'POST'});
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not clear FFD'); return; }
    _setReleaseCache(null);
    window.location.reload();
  } catch(e){ showToast('Could not clear FFD. Please try again.'); }
}
function _applyCommandAvailability(data){
  document.querySelectorAll('.command-file-row[data-release-field]').forEach(row => {
    row.style.display = data && data[row.dataset.releaseField] ? '' : 'none';
  });
}
function openSignPad(kind){
  _signKind = kind || 'eflightplan';
  const copy = _SIGN_KIND_COPY[_signKind] || _SIGN_KIND_COPY.eflightplan;
  document.getElementById('sign-title').textContent = copy.title;
  document.getElementById('sign-status-line').textContent = copy.line;
  showView('sign');
}
let _signCtx = null, _signDrawing = false, _signHasStrokes = false;
function initSignPad(){
  const canvas = document.getElementById('sign-pad');
  const rect = canvas.getBoundingClientRect();
  const dpr = window.devicePixelRatio || 1;
  canvas.width = rect.width * dpr;
  canvas.height = rect.height * dpr;
  _signCtx = canvas.getContext('2d');
  _signCtx.scale(dpr, dpr);
  _signCtx.lineWidth = 2.2;
  _signCtx.lineCap = 'round';
  _signCtx.lineJoin = 'round';
  _signCtx.strokeStyle = '#1a1f29';
  _signHasStrokes = false;
  document.getElementById('sign-msg').textContent = '';

  const pos = (e) => {
    const r = canvas.getBoundingClientRect();
    return {x: e.clientX - r.left, y: e.clientY - r.top};
  };
  canvas.onpointerdown = (e) => {
    _signDrawing = true;
    _signHasStrokes = true;
    const p = pos(e);
    _signCtx.beginPath();
    _signCtx.moveTo(p.x, p.y);
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if(!_signDrawing) return;
    const p = pos(e);
    _signCtx.lineTo(p.x, p.y);
    _signCtx.stroke();
  };
  const stop = () => { _signDrawing = false; };
  canvas.onpointerup = stop;
  canvas.onpointercancel = stop;
  canvas.onpointerleave = stop;
}
function clearSignPad(){
  const canvas = document.getElementById('sign-pad');
  _signCtx.clearRect(0, 0, canvas.width, canvas.height);
  _signHasStrokes = false;
}
async function submitSignature(){
  const el = document.getElementById('sign-msg');
  if(!_signHasStrokes){ el.textContent = 'Sign in the box first.'; el.style.color = '#c0392b'; return; }
  const btn = document.getElementById('sign-submit-btn');
  btn.disabled = true;
  el.textContent = 'Submitting…';
  el.style.color = '';
  const dataUrl = document.getElementById('sign-pad').toDataURL('image/png');
  try {
    const r = await fetch('/fos/' + LEG_ID + '/sign', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({signature: dataUrl, kind: _signKind})});
    const data = await r.json();
    btn.disabled = false;
    if(!r.ok){ el.textContent = data.error || 'Sign failed'; el.style.color = '#c0392b'; return; }
    _applySignedRow(_signKind, data.signed_by, data.signed_at);
    if(data.mot_overview_display || data.mot_display){
      const mot = document.getElementById('overview-mot-time');
      if(mot) mot.textContent = data.mot_overview_display || data.mot_display;
    }
    if(_signKind === 'ffd'){
      const banner = document.getElementById('allcommands-ffd-banner');
      if(banner) banner.style.display = 'none';
      // The signature itself always persists server-side (sign_leg sets
      // fit_for_duty=True unconditionally) — the "signature doesn't save,
      // downloads stay locked" reports were this stale client cache: once
      // a release had been generated/viewed BEFORE signing, _releaseCache
      // (and the Confirm view's already-rendered download links) kept
      // serving that pre-sign fit_for_duty=false forever, since nothing
      // ever invalidated them after a later sign. Dropping the cache and
      // re-pulling the release (server-side still instant — it's already
      // cached, this just re-reads the now-true flag) unlocks downloads
      // immediately instead of requiring a page reload to notice.
      //
      // Only re-pull when this leg actually HAS a release — generateRelease()
      // is the explicit "generate" path and now refuses (409) when SimBrief
      // isn't holding this flight, so firing it after every FFD signature on a
      // leg nothing was ever generated for would just raise a confusing error.
      const hadRelease = !!_getReleaseCache();
      _setReleaseCache(null);
      // Any release tab already open still holds the pre-sign flag;
      // without this its Export stays greyed until the tab is reopened.
      _pdfTabs.forEach(t => { if(t.kind === 'release') t.meta.fitForDuty = true; });
      if(hadRelease && document.getElementById('release-user')) generateRelease();
    }
    showToast('Signed');
    showView('allcommands');
  } catch(e) {
    btn.disabled = false;
    el.textContent = 'Request failed: ' + e;
    el.style.color = '#c0392b';
  }
}

const PROFILE_ICON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.700" aria-hidden="true"><circle cx="12" cy="12" r="11"/><circle cx="12" cy="9.300" r="3.400" fill="currentColor" stroke="none"/><path d="M5.800 17.600c.8-3 3.200-4.200 6.200-4.200s5.400 1.200 6.200 4.200z" fill="currentColor" stroke="none"/></svg>';
const LEG_SEQ = "$seq";
const LEG_POSITION = "$position";
if(!LEG_SEQ){
  const btn = document.getElementById('pairing-btn');
  if(btn) btn.style.display = 'none';
}
// Inline SVG rather than literal star/cross/triangle characters. A glyph
// renders in the system font — it ignores currentColor, so it cannot
// follow the theme, and it sits on a different baseline from the text
// beside it.
const ACTIVE_DOT_SVG = '<svg viewBox="0 0 24 24" fill="currentColor" style="width:9px;height:9px;vertical-align:1px;color:var(--green);"><circle cx="12" cy="12" r="7"/></svg>';
function _escHtml(v){ return String(v == null ? '' : v).replace(/[&<>"']/g, function(c){
  return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }
const STAR_ICON_SVG = '<svg viewBox="0 0 24 24" fill="currentColor" style="width:14px;height:14px;vertical-align:-2px;"><path d="M12 2.6l2.9 5.9 6.5.9-4.7 4.6 1.1 6.5-5.8-3.1-5.8 3.1 1.1-6.5L2.6 9.4l6.5-.9z"/></svg>';
const X_ICON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" style="width:11px;height:11px;"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const CHEVRON_UP_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="width:11px;height:11px;"><path d="M6 15l6-6 6 6"/></svg>';
const CHEVRON_DOWN_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" style="width:11px;height:11px;"><path d="M6 9l6 6 6-6"/></svg>';
const TRASH_ICON_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 6h18"/><path d="M8 6V4a2 2 0 012-2h4a2 2 0 012 2v2m3 0-1 14a2 2 0 01-2 2H8a2 2 0 01-2-2L5 6"/></svg>';
let _libraryLoaded = false;
let _libraryLoading;
// Schedule is one section showing one of: the calendar (its root), a trip's
// HSS, the list of all trips, or the pairing browser with its own tabs.
let _tripMode = 'calendar', _tripTitle = 'Schedule';
function setScheduleMode(mode, title){
  if(mode !== 'browse'){
    _tripMode = mode; _tripTitle = title;
    // The calendar loads in the background when a link opens another tab.
    if(!document.getElementById('tab-mytrip').classList.contains('active')) return;
  }
  document.getElementById('pairing-view').dataset.mode = mode;
  document.getElementById('schedule-title').textContent = title;
}
function backToCalendar(){ showScheduleTab('mytrip'); initPairingView(); }
function showScheduleTab(tab){
  if(tab !== 'library'){ _librarySort = ''; _librarySortCategory = ''; _librarySearch = ''; }
  document.getElementById('tab-network').classList.toggle('active', tab==='network');
  document.getElementById('tab-network-btn').classList.toggle('active', tab==='network');
  if(tab === 'network') initNetworkSearch();
  document.getElementById('tab-mytrip').classList.toggle('active', tab==='mytrip');
  document.getElementById('tab-library').classList.toggle('active', tab==='library');
  document.getElementById('tab-layers').classList.toggle('active', tab==='layers');
  setScheduleMode(tab === 'mytrip' ? _tripMode : 'browse', tab === 'mytrip' ? _tripTitle : 'Pairings');
  document.getElementById('tab-library-btn').classList.toggle('active', tab==='library');
  document.getElementById('tab-layers-btn').classList.toggle('active', tab==='layers');
  if(tab === 'library' && !_libraryLoaded){
    _libraryLoaded = true;
    _libraryLoading = initLibraryView();
  }
  if(tab === 'layers' && !_layersLoaded){
    _layersLoaded = true;
    layerShowList();
  }
}
// My Trip — the pilot's own active sequence pool (PbsImport.sequences),
// not scoped to whichever leg (if any) this page happened to be reached
// through. Zero sequences shows the Load/Generate empty-state (relocated
// here from Home); exactly one goes straight to its full duty-day view
// (the common case); two or more show a pickable list first, matching the
// Pairing Library's own Sequences list look.
async function initPairingView(){
  const body = document.getElementById('pairing-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/sequences');
    const seqs = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (seqs.error || 'Failed to load') + '</p>'; return; }
    renderScheduleCalendar(body, seqs);
  } catch(e) {
    body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>';
  }
}
// "1005", "10:05" and "1005/1005" all mean 10:05 at the station.
function _schedClock(value){
  const m = /^([0-9]{1,2}):?([0-9]{2})/.exec(String(value || ''));
  return m ? m[1].padStart(2, '0') + ':' + m[2] : '';
}
function _schedDuration(value){
  const m = /^([0-9]+)[.:]([0-9]{2})$/.exec(String(value || ''));
  return m ? Number(m[1]) + 'h ' + Number(m[2]) + 'm' : String(value || '');
}
function _isoDate(d){ return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0'); }
// Noon, so stepping across a clock change can never skip or repeat a date.
function _dateAt(iso, add){ const d = new Date(iso + 'T12:00:00'); d.setDate(d.getDate() + (add || 0)); return d; }
let _calendarMonth = '', _calendarDay = '';

function renderScheduleCalendar(body, seqs){
  setScheduleMode('calendar', 'Schedule');
  const today = _isoDate(new Date());
  const trips = seqs.filter(s => s.start_date).map(s => {
    const strip = s.calendar || [];
    const last = Math.max(Number(s.days) || 1, Number(s.release_day) || 1);
    return {...s, strip, first: s.start_date, last: _isoDate(_dateAt(s.start_date, last - 1))};
  }).sort((a, b) => a.first < b.first ? -1 : a.first > b.first ? 1 : (b.active ? 1 : 0) - (a.active ? 1 : 0));
  // Trips on the same dates stack in lanes instead of hiding each other.
  const laneEnds = [];
  trips.forEach(t => {
    let lane = laneEnds.findIndex(end => end < t.first);
    if(lane < 0) lane = laneEnds.length;
    laneEnds[lane] = t.last; t.lane = lane;
  });
  const covering = iso => trips.filter(t => t.first <= iso && iso <= t.last);
  if(!_calendarDay){
    const next = trips.find(t => t.active && t.last >= today) || trips.find(t => t.last >= today);
    _calendarDay = covering(today).length || !next ? today : next.first;
  }
  if(!_calendarMonth) _calendarMonth = _calendarDay.slice(0, 7);

  body.innerHTML = '';
  const wrap = document.createElement('div'); wrap.className = 'cal';
  const head = document.createElement('div'); head.className = 'cal-head';
  head.innerHTML = '<div class="cal-tools"><button type="button" class="profile-btn" aria-label="Account">' + PROFILE_ICON_SVG + '</button>' +
    '<details class="cal-menu"><summary aria-label="Schedule options"><svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><circle cx="4.500" cy="12" r="2.100"/><circle cx="12" cy="12" r="2.100"/><circle cx="19.500" cy="12" r="2.100"/></svg></summary><div></div></details></div>' +
    '<div class="cal-month"><h2 aria-live="polite"></h2>' +
    '<button type="button" aria-label="Previous month"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.800" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="11"/><path d="M13.500 7.500L9 12l4.500 4.500"/></svg></button>' +
    '<button type="button" aria-label="Next month"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.800" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="11"/><path d="M10.500 7.500L15 12l-4.500 4.500"/></svg></button></div>' +
    '<div class="cal-week">' + ['S','M','T','W','T','F','S'].map(d => '<span>' + d + '</span>').join('') + '</div>';
  head.querySelector('.profile-btn').onclick = () => showView('settings');
  const menu = head.querySelector('.cal-menu');
  [['All trips', () => myTripShowList(seqs)],
   ['Pairing library', () => showScheduleTab('library')],
   ['Bid layers', () => showScheduleTab('layers')],
   ['Network', () => showScheduleTab('network')],
   ['Load a sequence', () => { window.location.href = '/?open=load-sequence'; }],
   ['Generate a pairing', () => { window.location.href = '/?open=generate'; }]].forEach(([label, action]) => {
    const item = document.createElement('button');
    item.type = 'button'; item.textContent = label;
    item.onclick = () => { menu.open = false; action(); };
    menu.querySelector('div').appendChild(item);
  });
  const grid = document.createElement('div'); grid.className = 'cal-grid';
  const agendaHead = document.createElement('div'); agendaHead.className = 'agenda-head';
  const agenda = document.createElement('div'); agenda.className = 'agenda';
  wrap.append(head, grid, agendaHead, agenda); body.appendChild(wrap);

  const select = iso => {
    _calendarDay = iso;
    grid.querySelectorAll('.cal-cell').forEach(c => c.setAttribute('aria-pressed', String(c.dataset.date === iso)));
    renderAgenda(agendaHead, agenda, iso, covering(iso), seqs.filter(s => !s.start_date), goToday);
  };
  const paint = () => {
    const month = _dateAt(_calendarMonth + '-01');
    head.querySelector('h2').textContent = month.toLocaleDateString('en-US', {month:'long'}) +
      (month.getFullYear() === new Date().getFullYear() ? '' : ' ' + month.getFullYear());
    grid.replaceChildren();
    const first = new Date(month); first.setDate(1 - first.getDay());
    for(let w = 0; w < 10; w++){
      const week = document.createElement('div'); week.className = 'cal-row';
      const from = _isoDate(_dateAt(_isoDate(first), w * 7)), to = _isoDate(_dateAt(from, 6));
      for(let d = 0; d < 7; d++){
        const day = _dateAt(from, d), iso = _isoDate(day), number = String(day.getDate()).padStart(2, '0');
        const cell = document.createElement('button');
        cell.type = 'button'; cell.dataset.date = iso;
        cell.className = 'cal-cell' + (iso.slice(0, 7) === _calendarMonth ? '' : ' outside') + (iso === today ? ' today' : '') + (day.getDate() === 1 ? ' first' : '');
        cell.setAttribute('aria-pressed', String(iso === _calendarDay));
        const here = covering(iso);
        cell.setAttribute('aria-label', day.toLocaleDateString('en-US', {weekday:'long', month:'long', day:'numeric'}) + here.map(t => ', SEQ ' + t.seq).join(''));
        const label = document.createElement('span'); label.className = 'cal-date';
        label.textContent = day.getDate() === 1 ? day.toLocaleDateString('en-US', {month:'short'}) + ' ' + number : number;
        const foot = document.createElement('span'); foot.className = 'cal-foot';
        if(here[0]){
          // Where that night is spent, or when the trip releases.
          const slept = here[0].strip.filter(x => x.date <= iso).pop();
          foot.textContent = iso === here[0].last ? _schedClock(here[0].release) : slept ? slept.station : '';
        }
        cell.append(label, foot); cell.onclick = () => select(iso);
        week.appendChild(cell);
      }
      trips.filter(t => t.first <= to && t.last >= from && t.lane < 2).forEach(t => {
        const at = (iso, clock) => {
          const c = _schedClock(clock);
          return Math.round((_dateAt(iso) - _dateAt(from)) / 86400000) + (c ? (Number(c.slice(0,2)) + Number(c.slice(3)) / 60) / 24 : 0);
        };
        const starts = t.first >= from, ends = t.last <= to;
        const left = starts ? at(t.first, t.report) : 0, right = ends ? at(t.last, t.release) : 7;
        const bar = document.createElement('span');
        bar.className = 'cal-bar' + (t.last < today ? ' flown' : '') + (starts ? '' : ' from-left') + (ends ? '' : ' to-right') + (t.lane ? ' second' : '');
        bar.style.left = (left / 7 * 100) + '%';
        bar.style.width = (Math.max(right - left, .45) / 7 * 100) + '%';
        bar.textContent = starts ? _schedClock(t.report) : '\u27e8';
        week.appendChild(bar);
      });
      grid.appendChild(week);
    }
  };
  const goToday = () => { _calendarMonth = today.slice(0, 7); _calendarDay = today; paint(); select(today); };
  head.querySelectorAll('.cal-month button').forEach((button, i) => button.onclick = () => {
    const m = _dateAt(_calendarMonth + '-01'); m.setMonth(m.getMonth() + (i ? 1 : -1));
    _calendarMonth = _isoDate(m).slice(0, 7); grid.scrollTop = 0; paint();
  });
  paint(); select(_calendarDay);
}

let _agendaRevision = 0;
async function renderAgenda(head, agenda, iso, trips, undated, goToday){
  const revision = ++_agendaRevision;
  head.innerHTML = '<h2></h2><button type="button">Today</button>';
  head.querySelector('h2').textContent = _dateAt(iso).toLocaleDateString('en-US', {weekday:'long', month:'short', day:'numeric'});
  head.querySelector('button').onclick = goToday;
  let details;
  try {
    details = await Promise.all(trips.map(t => fetch('/pbs/sequences/' + encodeURIComponent(t.seq)).then(async r => {
      const data = await readJson(r);
      if(!r.ok) throw new Error(data.error || 'Failed to load');
      return data;
    })));
  } catch(e) {
    if(revision === _agendaRevision) agenda.innerHTML = '<p class="placeholder-note">' + _escHtml(e.message || e) + '</p>';
    return;
  }
  if(revision !== _agendaRevision) return;   // another day was tapped meanwhile
  agenda.replaceChildren();
  const card = (time, cls, markup) => {
    if(time !== null){
      const stamp = document.createElement('div'); stamp.className = 'agenda-time'; stamp.textContent = time; agenda.appendChild(stamp);
    }
    const el = document.createElement('div'); el.className = 'agenda-card ' + cls; el.innerHTML = markup; agenda.appendChild(el);
    return el;
  };
  details.forEach((seq, n) => {
    const trip = trips[n], days = seq.duty_days || [], day = days.find(d => d.date === iso);
    const dayNumber = Math.round((_dateAt(iso) - _dateAt(trip.first)) / 86400000) + 1;
    const position = (seq.positions && seq.positions[0]) || '';
    const prefix = seq.operator_iata || seq.operator || '';
    const open = () => myTripShowDetail(seq.seq);
    const header = card(day ? _schedClock(day.report) : '', 'agenda-seq',
      '<div class="agenda-seq-hdr"><span>SEQ ' + _escHtml(seq.seq) + '</span><span>Day ' + dayNumber + ' of ' + trip.days + '</span></div>' +
      '<button type="button" class="agenda-hss"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.900" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><path d="M14 2v6h6"/><path d="M8 13h8M8 17h8"/></svg><span>HSS</span><b>View</b></button>');
    header.querySelector('.agenda-hss').onclick = open;
    if(!seq.active){
      const signIn = document.createElement('button');
      signIn.type = 'button'; signIn.className = 'agenda-signin'; signIn.textContent = 'Check In to Trip';
      signIn.onclick = async () => { signIn.disabled = true; try { await pickUpTrip(seq.seq); } finally { signIn.disabled = false; } };
      header.appendChild(signIn);
    }
    (day ? day.legs || [] : []).forEach((leg, i) => {
      const flight = card(_schedClock(leg.dep_local), 'agenda-flight',
        '<button type="button"><b class="agenda-link">' + _escHtml((prefix + ' ' + leg.flight_number).trim()) + '</b>' +
        '<span><b>' + _escHtml(leg.origin) + '</b> \u2022 ' + _schedClock(leg.dep_local) + '</span>' +
        '<span class="agenda-block"><i></i>' + _schedDuration(leg.block) + ' flight time</span>' +
        '<span><b>' + _escHtml(leg.destination) + '</b> \u2022 ' + _schedClock(leg.arr_local) + '</span></button>');
      flight.firstElementChild.onclick = () => generatePairingLeg(seq.seq, day.duty_day, i, position);
    });
    const slept = days.filter(d => d.date && d.date <= iso).pop();
    if(iso < trip.last && slept && (slept.legs || []).length){
      const layover = card(day ? _schedClock(slept.legs[slept.legs.length - 1].arr_local) : '', 'agenda-layover',
        '<button type="button"><b class="agenda-link">Layover in ' + _escHtml(slept.legs[slept.legs.length - 1].destination) + '</b><span>' + _schedDuration(slept.hotel_rest) + '</span></button>');
      layover.firstElementChild.onclick = open;
    }
  });
  if(!trips.length){
    const none = document.createElement('p'); none.className = 'agenda-none'; none.textContent = 'No events'; agenda.appendChild(none);
  }
  if(undated.length){
    const title = document.createElement('div'); title.className = 'agenda-time'; title.textContent = 'No start date'; agenda.appendChild(title);
    undated.forEach(s => {
      const row = card(null, 'agenda-layover', '<button type="button"><b class="agenda-link">SEQ ' + _escHtml(s.seq) + '</b><span>' + s.days + (s.days === 1 ? ' day' : ' days') + '</span></button>');
      row.firstElementChild.onclick = () => myTripShowDetail(s.seq);
    });
  }
}
function myTripShowList(seqs, group){
  setScheduleMode('trips', 'All Trips');
  group = group || (seqs.some(s => s.active) ? 'active' : 'inactive');
  const body = document.getElementById('pairing-body');
  body.innerHTML = '';
  // Lives inside the pane's own blue title bar (via libraryBar's actionEl
  // slot), not floating above it as an orphan link — .clear-all-link is a
  // blue-text-on-plain-background style meant to sit next to a plain <h1>
  // (see Home's "Clear All"), which would be invisible against this bar's
  // own blue background.
  const tidyBtn = document.createElement('button');
  tidyBtn.className = 'lib-bar-action';
  tidyBtn.textContent = 'Tidy Up';
  tidyBtn.title = 'Remove every trip you promoted but never flew or saved';
  tidyBtn.onclick = (e) => { e.stopPropagation(); tidyMyTrips(); };
  const {pane, list} = libraryPane('My Trips', null, tidyBtn);
  const tabs = document.createElement('div');
  tabs.className = 'trip-nav';
  ['active', 'inactive'].forEach(kind => {
    const button = document.createElement('button');
    button.textContent = (kind === 'active' ? 'Active' : 'Inactive') + ' (' + seqs.filter(s => !!s.active === (kind === 'active')).length + ')';
    button.setAttribute('aria-pressed', String(group === kind));
    button.onclick = () => myTripShowList(seqs, kind);
    tabs.appendChild(button);
  });
  body.appendChild(tabs);
  const filtered = seqs.filter(s => !!s.active === (group === 'active'));
  filtered.forEach(s => list.appendChild(sequenceListRow(s, () => myTripShowDetail(s.seq))));
  if(!filtered.length) list.textContent = 'No ' + group + ' trips.';
  body.appendChild(pane);
}
async function tidyMyTrips(){
  if(!confirm("Remove every trip in My Trips that you haven't flown a leg of or saved? Saved and in-progress trips are kept.")) return;
  try {
    const r = await fetch('/pbs/sequences/tidy', {method: 'POST'});
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Tidy failed'); return; }
    showToast(data.removed ? `Removed ${data.removed} trip${data.removed === 1 ? '' : 's'}` : 'Nothing to remove');
    initPairingView();
  } catch(e) { showToast('Request failed: ' + e); }
}
async function myTripShowDetail(seqNumber){
  setScheduleMode('trip', 'SEQ ' + seqNumber);
  const body = document.getElementById('pairing-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seqNumber));
    const data = await readJson(r);
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + _escHtml(data.error || 'Failed to load') + '</p>'; return; }
    renderPairing(data);
  } catch(e) {
    body.innerHTML = '<p class="placeholder-note">' + _escHtml(e.message || e) + '</p>';
  }
}
// Duty-day card — shared by My Trip (renderPairing, interactive: tap a
// leg to fly it, pencil icon to edit it) and the Pairing Library's
// sequence detail (read-only preview of a not-yet-promoted pairing).
// Renders as a real <table> mirroring the bid pack's own column grid —
// DP / D-A / Flt·Eq / Dep / Arr / Blk·Gnd — not a list of app rows. RPT
// and RLS are each a genuine full-width row of their own (spanning every
// column), sitting right before the first leg and right after the last
// leg — not stacked inside a leg's own cell, which read as crowding the
// leg's own departure/arrival next to it. HOTEL/rest renders separately,
// between two day cards, never inside one.
//
// NOTE: string concatenation throughout, not template literals — see the
// Pairing Library comment above initLibraryView for why (Python's
// string.Template silently eats a bare ${identifier} that collides with a
// real template context key).
// Real calendar-day number for a duty-day header — day.duty_day is the
// sequential duty-PERIOD index (1, 2, 3, ...) and stays that way on
// purpose (it's the identifier every /generate, /sign, and edit route
// keys off), but a 24+ hour layover can swallow a whole calendar day with
// no duty at all, which never gets its own duty_day number — so labeling
// the card strictly by duty_day silently skips a day (e.g. "Day 2", "Day
// 3" when the trip is really on calendar day 2, then day 4). Each leg's
// own "da" field ("duty_day/calendar_day", e.g. "3/4") already carries
// the real calendar day the airline assigned it — same source used
// server-side by pbs_parser.sequence_calendar_days for the trip's overall
// day count.
function _dayCalendarNumber(day){
  const leg = (day.legs || [])[0];
  const da = leg && leg.da;
  if(da && da.indexOf('/') !== -1){
    const n = parseInt(da.split('/')[1], 10);
    if(!isNaN(n)) return n;
  }
  return day.duty_day;
}
function tripDateLabel(value){
  if(!/^[0-9]{4}-[0-9]{2}-[0-9]{2}$/.test(value || '')) return value || '';
  return new Date(value + 'T12:00:00').toLocaleDateString(undefined, {weekday:'short',month:'short',day:'numeric'});
}
function dutyDayCardHtml(day, withEditIcons){
  const legs = day.legs || [];
  const colCount = 6;
  const rptRow = day.report
    ? '<tr class="marker-row"><td colspan="' + colCount + '">RPT <b>' + day.report + '/' + (day.report_hbt || day.report) + '</b></td></tr>'
    : '';
  let rows = rptRow;
  legs.forEach((leg, i) => {
    const gndLine = leg.ground ? ('<div class="sub">' + leg.ground + '</div>') : '';
    // No operator prefix here — it's the same operator for every leg in
    // the trip, so it's shown once in the summary line above instead of
    // repeated on every single row.
    const fltText = leg.flight_number || '—';
    const editIcon = withEditIcons
      ? '<svg class="edit-icon" data-leg-index="' + i + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><title>Edit this leg</title><path d="M12 20h9"/><path d="M16.5 3.5a2.121 2.121 0 013 3L7 19l-4 1 1-4L16.5 3.5z"/></svg>'
      : '';
    const delayAction = withEditIcons && !leg.edit_locked
      ? '<button type="button" class="delay-leg-action" data-leg-index="' + i + '">Delay</button>'
      : '';
    const delayed = (leg.flight_status || leg.status) === 'Delayed';
    const actualOutDelayed = leg.actual_out_recorded && Number(leg.departure_delay_minutes || 0) > 0;
    const delayLine = delayed
      ? '<div class="sub delay-status">Est ' + (leg.est_out || leg.dep_local) + ' · DELAYED ' + (leg.delay_code || '') + (leg.delay_code_alpha ? (' ' + leg.delay_code_alpha) : '') + '</div>'
      : (actualOutDelayed ? '<div class="sub delay-status">Actual OUT ' + (leg.est_out || leg.dep_local) + ' · DELAYED ' + leg.departure_delay_minutes + ' min</div>'
      : (leg.turn_delay_minutes ? '<div class="sub">Est ' + leg.est_out + (leg.departure_day_offset ? ' (+' + leg.departure_day_offset + ' day)' : '') + ' · ' + (leg.turn_reason === 'Rest after previous duty day' ? 'Rest adjustment' : '30-min turn') + '</div>' : ''));
    rows += '<tr data-leg-index="' + i + '">' +
      '<td><div class="dp-cell">' + (i + 1) + editIcon + '</div></td>' +
      '<td>' + (leg.da || '') + '</td>' +
      '<td><div class="flt">' + fltText + '</div><div class="sub">' + (leg.equipment || '') + '</div></td>' +
      '<td><div class="sta">' + leg.origin + '</div><div class="sub">' + (leg.dep_local || '—') + (leg.dep_z ? '/' + leg.dep_z : '') + '</div>' + delayLine + delayAction + '</td>' +
      '<td><div class="sta">' + leg.destination + '</div><div class="sub">' + (leg.arr_local || '—') + (leg.arr_z ? '/' + leg.arr_z : '') + '</div>' + (leg.turn_delay_minutes ? '<div class="sub">Est ' + leg.est_in + '</div>' : '') + '</td>' +
      '<td><div class="blk">' + (leg.block || '') + '</div>' + gndLine + '</td>' +
      '</tr>';
  });
  if(day.release){
    rows += '<tr class="marker-row"><td colspan="' + colCount + '">RLS <b>' + day.release + '/' + (day.release_hbt || day.release) + '</b>'
      + (day.release_day && day.release_day !== _dayCalendarNumber(day) ? ' · Calendar day ' + day.release_day : '')
      + '</td></tr>';
  }
  // No per-day TAFB — it's only a whole-pairing figure (see pbs_parser's
  // RLS_RE comment); the real cumulative one shows on the TOTAL card below.
  const summaryBits = [
    day.block ? ('Blk <b>' + day.block + '</b>') : '',
    day.duty ? ('Duty <b>' + day.duty + '</b>') : '',
  ].filter(Boolean).join(' &middot; ');
  return '<div class="dd-card">' +
    '<div class="dd-hdr">Day ' + _dayCalendarNumber(day) + (day.date ? ' · ' + _escHtml(tripDateLabel(day.date)) : '') + '</div>' +
    '<div class="dd-table-wrap"><table class="dd-table"><thead><tr>' +
      '<th>Dp</th><th>D/A</th><th>Flt/Eq</th>' +
      '<th>STA<br>DLCL/DHBT</th><th>STA<br>ALCL/AHBT</th><th>Blk/Gnd</th>' +
    '</tr></thead><tbody>' + rows + '</tbody></table></div>' +
    (summaryBits ? ('<div class="dd-summary">' + summaryBits + '</div>') : '') +
    '</div>';
}
function layoverHtml(day){
  if(!day.hotel) return '';
  const spaceIdx = day.hotel.indexOf(' ');
  const sta = spaceIdx === -1 ? day.hotel : day.hotel.slice(0, spaceIdx);
  const name = spaceIdx === -1 ? '' : day.hotel.slice(spaceIdx + 1);
  return '<div class="layover"><span><b>' + sta + '</b> HOTEL ' + name + '</span>' +
    (day.hotel_rest ? ('<span class="rest">REST: <b>' + day.hotel_rest + '</b></span>') : '') + '</div>';
}
function totalCardHtml(seqData){
  const bits = [
    seqData.block ? ('Block <b>' + seqData.block + '</b>') : '',
    seqData.tpay ? ('TPAY <b>' + seqData.tpay + '</b>') : '',
    seqData.tafb ? ('TAFB <b>' + seqData.tafb + '</b>') : '',
  ].filter(Boolean).join(' &middot; ');
  if(!bits) return '';
  return '<div class="dd-card"><div class="dd-hdr">Total</div><div class="dd-summary" style="justify-content:center;border-top:none;">' + bits + '</div></div>';
}
// opts: {interactive, onRowClick, onEditClick, onDelayClick, onLongPress}
function renderDutyDayCards(container, seqData, opts){
  opts = opts || {};
  const dutyDays = seqData.duty_days || [];
  dutyDays.forEach(day => {
    const wrap = document.createElement('div');
    wrap.innerHTML = dutyDayCardHtml(day, !!opts.interactive);
    const cardEl = wrap.firstElementChild;
    cardEl.id = 'trip-day-' + day.duty_day;
    if(opts.interactive){
      cardEl.querySelectorAll('tbody tr[data-leg-index]').forEach((row) => {
        const i = Number(row.dataset.legIndex);
        const leg = (day.legs || [])[i];
        row.style.cursor = 'pointer';
        row.onclick = () => opts.onRowClick(day, i, leg);
        if(opts.onLongPress){
          // Long-press the leg that went wrong. A plain tap already means
          // "generate this leg", so recovery needs its own gesture rather
          // than a second tap target squeezed into the row.
          //
          // Tracked by hand instead of using contextmenu: iOS fires that
          // inconsistently in a standalone web app, and a moved finger has
          // to cancel or every scroll that starts on a row opens recovery.
          let timer = null, moved = false;
          const start = () => {
            moved = false;
            timer = setTimeout(() => {
              if(moved) return;
              // Cancel the click that would otherwise follow the release.
              row.dataset.longpressed = '1';
              if(navigator.vibrate) navigator.vibrate(12);
              opts.onLongPress(day, i, leg);
            }, 500);
          };
          const cancel = () => { moved = true; clearTimeout(timer); };
          row.addEventListener('touchstart', start, {passive: true});
          row.addEventListener('touchmove', cancel, {passive: true});
          row.addEventListener('touchend', cancel);
          row.addEventListener('mousedown', start);
          row.addEventListener('mousemove', cancel);
          row.addEventListener('mouseup', cancel);
          row.addEventListener('mouseleave', cancel);
          row.addEventListener('click', (e) => {
            if(row.dataset.longpressed){ delete row.dataset.longpressed; e.stopPropagation(); }
          }, true);
        }
        const editIcon = row.querySelector('.edit-icon');
        if(leg.edit_locked){row.classList.add('trip-leg-locked');row.title='Recorded flying · pairing edit locked';}
        if(editIcon && leg.edit_locked){editIcon.setAttribute('aria-label','Recorded flying locked');editIcon.style.opacity='.35';}
        if(editIcon) editIcon.onclick = (e) => { e.stopPropagation(); opts.onEditClick(row, day, i, leg); };
        const delayButton = row.querySelector('.delay-leg-action');
        if(delayButton) delayButton.onclick = (e) => { e.stopPropagation(); opts.onDelayClick(row, day, i, leg); };
      });
    }
    container.appendChild(cardEl);
    const layoverWrap = document.createElement('div');
    layoverWrap.innerHTML = layoverHtml(day);
    if(layoverWrap.firstElementChild) container.appendChild(layoverWrap.firstElementChild);
    const nextDay=dutyDays[dutyDays.indexOf(day)+1];
    if(opts.interactive && nextDay && (day.legs||[]).length && (nextDay.legs||[]).length){
      const station=day.legs[day.legs.length-1].destination;
      if(station===nextDay.legs[0].origin){
        const gap=document.createElement('div');gap.className='trip-layover-editor';
        const label=document.createElement('div');const title=document.createElement('strong');title.textContent='Layover · '+station;const dates=document.createElement('span');dates.textContent='Next duty '+(nextDay.date||'undated');label.append(title,dates);
        const button=document.createElement('button');button.type='button';button.textContent='Add day off / edit layover';button.disabled=(nextDay.legs||[]).some(leg=>leg.edit_locked);button.onclick=()=>openLayoverEditor(seqData,day,nextDay,station);
        gap.append(label,button);container.appendChild(gap);
      }
    }
  });
  if(!dutyDays.length){
    container.innerHTML = '<p class="placeholder-note">No duty days on this sequence.</p>';
    return;
  }
  const totalWrap = document.createElement('div');
  totalWrap.innerHTML = totalCardHtml(seqData);
  if(totalWrap.firstElementChild) container.appendChild(totalWrap.firstElementChild);
}
function renderTripNavigator(body, seqData, position){
  const panel = document.createElement('div');
  panel.className = 'trip-navigator';
  const calendarCard = document.createElement('section');
  calendarCard.className = 'trip-calendar-card';
  const dateRow = document.createElement('div'); dateRow.className = 'trip-date-row';
  const label = document.createElement('label');
  label.textContent = 'Starts'; label.htmlFor = 'trip-start-date';
  const date = document.createElement('input');
  date.id = 'trip-start-date'; date.setAttribute('aria-label', 'Trip start date');
  date.type = 'date'; date.value = seqData.start_date || '';
  date.disabled = (seqData.duty_days || []).some(day => (day.legs || []).some(leg => leg.edit_locked));
  dateRow.appendChild(label); dateRow.appendChild(date);
  const save = document.createElement('button');
  save.textContent = 'Save'; save.className = 'trip-date-save';
  save.setAttribute('aria-label', 'Save start date');
  save.disabled = true;
  date.onchange = () => { save.disabled = !date.value || date.value === seqData.start_date; };
  const status = document.createElement('p'); status.className = 'trip-calendar-status';
  status.setAttribute('role', 'status');
  save.onclick = async () => {
    save.disabled = true;
    status.textContent = 'Saving…';
    try {
      const response = await fetch('/pbs/sequences/' + encodeURIComponent(seqData.seq) + '/start-date', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({start_date:date.value}),
      });
      const data = await readJson(response);
      if(!response.ok) throw new Error(data.error || 'Could not save date');
      await myTripShowDetail(seqData.seq);
    } catch(error){ status.textContent = error.message; }
    finally { save.disabled = !date.value || date.value === seqData.start_date; }
  };
  dateRow.appendChild(save); calendarCard.appendChild(dateRow);
  const days = seqData.duty_days || [];
  let selectedDay = days[0] && days[0].duty_day;
  const jump = day => {
    selectedDay = day.duty_day;
    panel.querySelectorAll('[data-trip-day]').forEach(button => {
      button.setAttribute('aria-pressed', String(Number(button.dataset.tripDay) === selectedDay));
    });
    const card = document.getElementById('trip-day-' + day.duty_day);
    if(card) card.scrollIntoView({behavior:'smooth', block:'start'});
  };
  const nav = document.createElement('section'); nav.className = 'trip-day-list';
  const dayHeading = document.createElement('h2'); dayHeading.textContent = 'Duty days';
  nav.appendChild(dayHeading);
  days.forEach(day => {
    const button = document.createElement('button');
    button.type = 'button'; button.dataset.tripDay = day.duty_day;
    button.setAttribute('aria-pressed', String(day.duty_day === selectedDay));
    const title = document.createElement('span'); title.className = 'trip-day-title';
    title.textContent = 'Day ' + _dayCalendarNumber(day);
    const detail = document.createElement('span'); detail.className = 'trip-day-detail';
    const legs = day.legs || [];
    detail.textContent = (day.date ? new Date(day.date + 'T12:00:00').toLocaleDateString(undefined, {weekday:'short',month:'short',day:'numeric'}) + ' · ' : '')
      + legs.length + (legs.length === 1 ? ' flight' : ' flights');
    const text = document.createElement('span'); text.append(title, detail);
    const arrow = document.createElement('span'); arrow.className = 'trip-disclosure';
    arrow.textContent = '›'; arrow.setAttribute('aria-hidden','true');
    button.append(text, arrow);
    button.onclick = () => jump(day); nav.appendChild(button);
  });
  calendarCard.appendChild(status);
  panel.append(calendarCard, nav);
  body.appendChild(panel);
}
function openLegActions(row, seqData, day, i, leg){
  const previous = row.parentNode.querySelector('.leg-action-review');
  if(previous) previous.remove();
  const review = document.createElement('tr'); review.className = 'leg-action-review';
  const cell = document.createElement('td'); cell.colSpan = 6;
  const note = document.createElement('p');
  note.textContent = leg.flight_number + ' · ' + leg.origin + ' → ' + leg.destination + (leg.edit_locked ? ' · Recorded flying locked' : '');
  cell.appendChild(note);
  [['Report a Disruption', () => openRecovery(seqData, day, i, leg)],
   ['Edit flight', () => { review.remove(); toggleLegEditForm(row, seqData.seq, day.duty_day, i, leg); }],
   ['Cancel', () => review.remove()]].forEach(([title, action]) => {
    const button = document.createElement('button'); button.textContent = title;
    button.type = 'button'; button.disabled = !!leg.edit_locked && title !== 'Cancel';
    button.onclick = event => { event.stopPropagation(); action(); }; cell.appendChild(button);
  });
  review.appendChild(cell); row.after(review);
}
function renderPairing(seqData){
  const body = document.getElementById('pairing-body');
  body.innerHTML = '';
  const position = LEG_POSITION || (seqData.positions && seqData.positions[0]) || '';
  const flightPrefix = seqData.operator_iata || seqData.operator || '';

  const dutyDays = seqData.duty_days || [];
  const totalLegs = dutyDays.reduce((n, d) => n + (d.legs || []).length, 0);
  const firstLeg = dutyDays[0] && dutyDays[0].legs && dutyDays[0].legs[0];
  const lastDay = dutyDays[dutyDays.length - 1];
  const lastLeg = lastDay && lastDay.legs && lastDay.legs[lastDay.legs.length - 1];
  const tripDays = seqData.days || dutyDays.length;
  const facts = [
    flightPrefix,
    firstLeg && lastLeg ? firstLeg.origin + ' → ' + lastLeg.destination : '',
    tripDays + ' day' + (tripDays === 1 ? '' : 's'),
    totalLegs + ' leg' + (totalLegs === 1 ? '' : 's'),
    (seqData.positions || []).join('/'),
  ].filter(Boolean).join('  ·  ');
  const workspace = document.createElement('div'); workspace.className = 'trip-workspace';
  const sidebar = document.createElement('aside'); sidebar.className = 'trip-sidebar';
  const content = document.createElement('div'); content.className = 'trip-content';
  workspace.append(sidebar, content); body.appendChild(workspace);

  const actionRow = (label, cls, onclick) => {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'trip-row' + (cls ? ' ' + cls : '');
    row.textContent = label;
    row.onclick = () => onclick(row);
    return row;
  };
  const tripCard = document.createElement('section'); tripCard.className = 'trip-card';
  const tripHdr = document.createElement('div'); tripHdr.className = 'panel-card-hdr';
  const tripName = document.createElement('span'); tripName.textContent = 'SEQ ' + seqData.seq;
  const tripState = document.createElement('span'); tripState.className = 'val';
  tripState.textContent = !seqData.active ? '' : seqData.checked_in_at
    ? 'In ' + new Date(seqData.checked_in_at).toISOString().slice(11, 16) + 'Z' : 'Active';
  tripHdr.append(tripName, tripState);
  const tripFacts = document.createElement('div'); tripFacts.className = 'trip-facts'; tripFacts.textContent = facts;
  tripCard.append(tripHdr, tripFacts);
  // Check-in and preparing flights are independent, usable in either order.
  if(!seqData.active){
    tripCard.appendChild(actionRow('Check In to Trip', 'act', async row => {
      row.disabled = true;
      try { await pickUpTrip(seqData.seq); }
      finally { row.disabled = false; }
    }));
  } else if(firstLeg){
    tripCard.appendChild(actionRow('Go to Flight', 'act',
      () => generatePairingLeg(seqData.seq, dutyDays[0].duty_day, 0, position)));
  }
  const cacheMsg = document.createElement('div'); cacheMsg.className = 'trip-msg';
  tripCard.appendChild(actionRow('Prepare Upcoming Flights', 'act',
    () => cacheAllPairingLegs(seqData, position, cacheMsg)));
  tripCard.appendChild(cacheMsg);
  sidebar.appendChild(tripCard);
  renderTripNavigator(sidebar, seqData, position);

  const cardsWrap = document.createElement('div');
  cardsWrap.className = 'trip-duty-cards';
  renderDutyDayCards(cardsWrap, seqData, {
    interactive: true,
    onRowClick: (day, i, leg) => generatePairingLeg(seqData.seq, day.duty_day, i, position),
    onEditClick: (row, day, i, leg) => openLegActions(row, seqData, day, i, leg),
    onDelayClick: (row, day, i, leg) => openDelayForm(row, seqData, day, i, leg),
    onLongPress: (day, i, leg) => openRecovery(seqData, day, i, leg),
  });
  content.appendChild(cardsWrap);

  const more = document.createElement('section'); more.className = 'trip-card';
  // The long-press is the fast path; this is the discoverable one. It asks
  // which leg, because nothing about the button says which one you meant.
  more.appendChild(actionRow('Report a Disruption', 'act', () => openRecovery(seqData, null, null, null)));
  // A repaired trip wears a trailing asterisk, and the pairing as
  // published is still in the list beside it — so reverting is offered on
  // the repair rather than buried as an undo.
  if(String(seqData.seq || '').endsWith('*')){
    more.appendChild(actionRow('Revert to the Published Pairing', 'act', () => revertTrip(seqData.seq)));
  }
  if(seqData.active) more.appendChild(actionRow('Close Trip', 'act', () => closeTrip(seqData.seq)));
  more.appendChild(actionRow('Drop Trip', 'destructive', () => dropTrip(seqData.seq)));
  content.appendChild(more);
}
async function dropTrip(seq){
  if(!confirm('Drop SEQ ' + seq + ' from My Trips? Any flights you already generated from it stay in your archive — this only removes it from the active list.')) return;
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seq), {method: 'DELETE'});
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not drop this trip'); return; }
    showToast('Trip dropped');
    initPairingView();
  } catch(e) { showToast('Request failed: ' + e); }
}
async function revertTrip(seq){
  const base = seq.endsWith('*') ? seq.slice(0, -1) : seq;
  if(!confirm('Revert to SEQ ' + base + ' as published? The repaired version is discarded.')) return;
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/revert', {method: 'POST'});
    const data = await readJson(r);
    if(!r.ok){ showToast(data.error || 'Could not revert'); return; }
    showToast(data.restored_from_pack ? ('SEQ ' + base + ' restored from the pack')
                                      : ('Reverted to SEQ ' + base));
    myTripShowDetail(base);
  } catch(e) { showToast(e.message); }
}

async function pickUpTrip(seq){
  // A plain one-tap check-in — no signature. Independent of Generate &
  // Cache, which stays its own separate button: either can be done first.
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/pick-up', {method: 'POST'});
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not sign in to this trip'); return; }
    showToast('Signed in to SEQ ' + seq);
    myTripShowDetail(seq);
  } catch(e) { showToast('Request failed: ' + e); }
}
async function closeTrip(seq){
  if(!confirm('Close SEQ ' + seq + '? You can pick it back up later, or pick up a different trip once it’s closed.')) return;
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/close', {method: 'POST'});
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not close this trip'); return; }
    showToast('Trip closed');
    myTripShowDetail(seq);
  } catch(e) { showToast('Request failed: ' + e); }
}

// Pairing Library — bulk-imported bid-pack files, browsed
// opr -> base -> fleet -> sequence. Picking one promotes it into this
// pilot's own active sequence pool (same as accepting a generated
// pairing), then hands off to the existing Pick-a-Leg flow to start
// flying it.
//
// NOTE: dynamic strings below use concatenation, not JS template
// literals — Python's string.Template (rendering this whole page) treats
// bare ${word} as ITS OWN substitution syntax and will silently eat one
// that happens to match a real template context key (e.g. ${base} was
// getting replaced with this leg's own base — cost real debugging time to
// track down). String concatenation sidesteps it entirely.
let _libraryPath = {opr: null, base: null, fleet: null};
let _libraryShortcut = null;
let _savedPairings = [];

async function initLibraryView(){
  const [scRes, savedRes] = await Promise.all([
    fetch('/settings/bid-shortcut'),
    fetch('/settings/saved-pairings'),
  ]);
  _libraryShortcut = scRes.ok ? await scRes.json() : null;
  _savedPairings = savedRes.ok ? await savedRes.json() : [];
  renderLibraryShortcutBar();
  await libraryShowOprs();
}
function isPairingSaved(opr, base, fleet, seq){
  return _savedPairings.some(p => p.opr === opr && p.base === base && p.fleet === fleet && p.seq === seq);
}
function renderLibraryShortcutBar(){
  const crumb = document.getElementById('library-crumb');
  crumb.innerHTML = '';
  if(_libraryShortcut){
    const row = document.createElement('div');
    row.className = 'arow';
    row.innerHTML = '<a class="arow-link" href="#">' + STAR_ICON_SVG + ' ' + _libraryShortcut.label + '</a>' +
      '<button class="arow-del" title="Clear saved bid">' + TRASH_ICON_SVG + '</button>';
    row.querySelector('.arow-link').onclick = (e) => { e.preventDefault(); libraryJumpToShortcut(); };
    row.querySelector('.arow-del').onclick = (e) => { e.stopPropagation(); clearBidShortcut(); };
    crumb.appendChild(row);
  }
  if(_savedPairings.length){
    const label = document.createElement('div');
    label.textContent = 'SAVED PAIRINGS';
    label.style.cssText = 'font-size:11px;font-weight:700;color:var(--label);letter-spacing:.04em;padding:2px 14px 6px;';
    crumb.appendChild(label);
    _savedPairings.forEach(p => {
      const row = document.createElement('div');
      row.className = 'arow';
      const link = document.createElement('a');
      link.className = 'arow-link';
      link.href = '#';
      link.textContent = 'SEQ ' + p.seq + ' · ' + p.opr + ' ' + p.base + '/' + p.fleet;
      link.onclick = (event) => {
        event.preventDefault();
        _libraryPath = {opr: p.opr, base: p.base, fleet: p.fleet};
        libraryShowSequenceDetail(p.seq);
      };
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'arow-del';
      remove.title = 'Remove saved pairing';
      remove.setAttribute('aria-label', 'Remove saved pairing ' + p.seq);
      remove.innerHTML = TRASH_ICON_SVG;
      remove.onclick = () => toggleSavedPairing(p.opr, p.base, p.fleet, p.seq, remove, true);
      row.append(link, remove);
      crumb.appendChild(row);
    });
  }
}
async function libraryJumpToShortcut(){
  if(!_libraryShortcut) return;
  _libraryPath = {opr: _libraryShortcut.opr, base: _libraryShortcut.base, fleet: _libraryShortcut.fleet};
  await libraryShowSequences();
}
async function clearBidShortcut(){
  await fetch('/settings/bid-shortcut', {method: 'DELETE'});
  _libraryShortcut = null;
  renderLibraryShortcutBar();
}
async function saveBidShortcut(opr, base, fleet){
  const r = await fetch('/settings/bid-shortcut', {
    method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({opr, base, fleet}),
  });
  const data = await r.json();
  if(r.ok){ _libraryShortcut = data; renderLibraryShortcutBar(); showToast('Saved as your bid'); }
}
let _savedPairingUpdating = false;
async function toggleSavedPairing(opr, base, fleet, seq, btnEl, remove = false){
  if(_savedPairingUpdating) return;
  _savedPairingUpdating = true;
  if(btnEl) btnEl.disabled = true;
  try {
    const r = await fetch('/settings/saved-pairings/toggle', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({opr, base, fleet, seq, remove}),
    });
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not update saved pairings'); return; }
    _savedPairings = data;
    const nowSaved = isPairingSaved(opr, base, fleet, seq);
    const key = JSON.stringify([opr, base, fleet, seq]);
    document.querySelectorAll('.save-btn[data-saved-pairing]').forEach(button => {
      if(button.dataset.savedPairing === key) button.classList.toggle('saved', nowSaved);
    });
    renderLibraryShortcutBar();
    showToast(nowSaved ? 'Pairing saved' : 'Removed from saved');
  } catch(e) { showToast('Request failed: ' + e); }
  finally {
    _savedPairingUpdating = false;
    if(btnEl) btnEl.disabled = false;
  }
}
// Breadcrumb for jumping several levels at once. extraLabel (e.g. "SEQ
// 149764") is appended as the non-clickable current level, pushing the
// deepest real path segment (fleet) into a clickable link instead.
function libraryCrumb(extraLabel){
  const p = _libraryPath;
  const parts = [{label: 'Operators', fn: libraryShowOprs}];
  if(p.opr) parts.push({label: p.opr, fn: libraryShowBases});
  if(p.base) parts.push({label: p.base, fn: libraryShowFleets});
  if(p.fleet) parts.push({label: p.eqp ? p.eqp + (p.division ? ' · /' + p.division : '') : p.fleet, fn: libraryShowSequences});
  const el = document.createElement('div');
  el.className = 'lib-crumb';
  const lastIsCurrent = !extraLabel;
  parts.forEach((part, i) => {
    if(i > 0){ const sep = document.createElement('span'); sep.textContent = '/'; el.appendChild(sep); }
    if(lastIsCurrent && i === parts.length - 1){
      const cur = document.createElement('span'); cur.className = 'current'; cur.textContent = part.label;
      el.appendChild(cur);
    } else {
      const a = document.createElement('a'); a.href = '#'; a.textContent = part.label;
      a.onclick = (e) => { e.preventDefault(); part.fn(); };
      el.appendChild(a);
    }
  });
  if(extraLabel){
    const sep = document.createElement('span'); sep.textContent = '/'; el.appendChild(sep);
    const cur = document.createElement('span'); cur.className = 'current'; cur.textContent = extraLabel;
    el.appendChild(cur);
  }
  return el;
}
// A single, obvious "go up one level" link — the crumb above still lets
// you jump multiple levels, this is the fast one-tap path back.
function libraryBackLink(label, fn){
  const wrap = document.createElement('div');
  wrap.style.cssText = 'padding:0 14px 8px;';
  const a = document.createElement('a');
  a.href = '#';
  a.style.cssText = 'color:var(--blue);font-size:13px;text-decoration:none;display:inline-flex;align-items:center;gap:4px;';
  a.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" style="width:9px;height:13px;"><path d="M15 18l-6-6 6-6"/></svg> ' + label;
  a.onclick = (e) => { e.preventDefault(); fn(); };
  wrap.appendChild(a);
  return wrap;
}
function libraryBar(title, backFn, actionEl){
  const bar = document.createElement('div');
  bar.className = 'section-bar lib-bar';
  if(backFn){
    const back = document.createElement('span');
    back.className = 'lib-back';
    back.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"><path d="M15 18l-6-6 6-6"/></svg>';
    back.onclick = (e) => { e.stopPropagation(); backFn(); };
    bar.appendChild(back);
  }
  const label = document.createElement('span');
  label.textContent = title;
  bar.appendChild(label);
  // Pushed to the far right regardless of the bar's own flex-start layout —
  // margin-left:auto does this in any flex row, no separate right-aligned
  // wrapper needed.
  if(actionEl){ actionEl.style.marginLeft = 'auto'; bar.appendChild(actionEl); }
  return bar;
}
function libraryPane(title, backFn, actionEl){
  const pane = document.createElement('div');
  pane.className = 'lib-pane';
  pane.appendChild(libraryBar(title, backFn, actionEl));
  const list = document.createElement('div');
  list.className = 'doc-list';
  pane.appendChild(list);
  return {pane, list};
}
function libraryDisclosureIcon(){
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '2');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.innerHTML = '<path d="M9 18l6-6-6-6"/>';
  return svg;
}
// One "opr" or "base" drill-down row — a plain count + disclosure chevron,
// plus an optional extra action icon (the fleet level's save-as-bid star).
function libraryGroupRow(name, count, onClick, extraActionEl){
  const row = document.createElement('div');
  row.className = 'doc-row lib-row';
  const left = document.createElement('div');
  const code = document.createElement('div'); code.className = 'code'; code.textContent = name;
  const desc = document.createElement('div'); desc.className = 'desc';
  desc.textContent = count + ' pairing' + (count === 1 ? '' : 's');
  left.appendChild(code); left.appendChild(desc);
  const actions = document.createElement('div'); actions.className = 'actions';
  if(extraActionEl) actions.appendChild(extraActionEl);
  actions.appendChild(libraryDisclosureIcon());
  row.appendChild(left); row.appendChild(actions);
  row.onclick = onClick;
  return row;
}
// Renders a sequence's station chain with layover stations bolded (where
// this pairing actually overnights) so it reads at a glance, distinct
// from stations the pairing only touches down/up at same-day.
function libraryRoutingHtml(routing, layoverIndices){
  const layovers = {};
  (layoverIndices || []).forEach(i => { layovers[i] = true; });
  return (routing || []).map((sta, i) => layovers[i] ? ('<b>' + sta + '</b>') : sta).join('-');
}
function libraryFleetBrowser(packs){
  const form = document.createElement('form');
  form.className = 'panel library-browse';
  form.innerHTML = '<h2>Browse pairings</h2><div class="library-scope">'
    + '<label>EQP<select name="fleet"></select></label>'
    + '<label>Division<select name="division"></select></label></div>'
    + '<button type="submit">Show Pairings</button>';
  const fleet = form.elements.namedItem('fleet');
  const division = form.elements.namedItem('division');
  const families = [...new Set(packs.map(pack => pack.eqp))].sort();
  fleet.add(new Option('All EQP', 'ALL'));
  for(const family of families) fleet.add(new Option(family, family));
  const refreshDivisions = () => {
    const selected = division.value;
    division.replaceChildren(new Option('All divisions', 'ALL'));
    const divisions = new Set(packs
      .map(pack => [pack.eqp, pack.division])
      .filter(([family, code]) => code && (fleet.value === 'ALL' || family === fleet.value))
      .map(([, code]) => code));
    for(const code of [...divisions].sort()) division.add(new Option('/' + code, code));
    if(divisions.has(selected)) division.value = selected;
  };
  fleet.onchange = refreshDivisions;
  refreshDivisions();
  form.onsubmit = event => {
    event.preventDefault();
    libraryShowFleetMatches({fleet:fleet.value, division:division.value});
  };
  return form;
}
async function libraryShowFleetMatches(scope, sort='', days='', q='', page=1){
  const body = document.getElementById('library-body');
  const revision = ++_pairingSearchRevision;
  if(!body.querySelector('.library-browse-results')) showLoading(body);
  const previousPane = body.firstChild;
  const params = new URLSearchParams({...scope, sort, days, q, page});
  try {
    const response = await fetch('/pbs/library/pairings?' + params);
    const data = await response.json();
    if(revision !== _pairingSearchRevision || body.firstChild !== previousPane) return;
    if(!response.ok) throw Error('Pairings could not be loaded.');
    const restoreSearch = body.contains(document.activeElement) && document.activeElement.type === 'search';
    body.replaceChildren(libraryBackLink('Back to Pairing Library', libraryShowOprs));
    const fleet = scope.fleet === 'ALL' ? 'All EQP' : scope.fleet;
    const division = scope.division === 'ALL' ? 'All divisions' : '/' + scope.division;
    const {pane, list} = libraryPane(fleet + ' · ' + division, libraryShowOprs);
    pane.classList.add('library-browse-results');
    pane.insertBefore(_pairingSortControl(sort, value => libraryShowFleetMatches(scope, value, days, q),
      days, value => libraryShowFleetMatches(scope, sort, value, q)), list);
    pane.insertBefore(_pairingSearchControl(q, value => libraryShowFleetMatches(scope, sort, days, value)), list);
    for(const match of data.pairings){
      list.appendChild(sequenceListRow(match, () => libraryShowSequenceDetail(
        match.seq, match, () => libraryShowFleetMatches(scope, sort, days, q, page))));
    }
    const footer = document.createElement('div');
    footer.className = 'library-pagination';
    const count = document.createElement('span');
    count.textContent = data.total ? ((page - 1) * 100 + 1) + '–'
      + ((page - 1) * 100 + data.pairings.length) + ' of ' + data.total : 'No matching pairings';
    footer.appendChild(count);
    for(const [label, next, disabled] of [['Previous', page - 1, page === 1], ['Next', page + 1, page * 100 >= data.total]]){
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = label;
      button.disabled = disabled;
      button.onclick = () => libraryShowFleetMatches(scope, sort, days, q, next);
      footer.appendChild(button);
    }
    pane.appendChild(footer);
    body.appendChild(pane);
    if(restoreSearch){
      const input = pane.querySelector('input[type=search]');
      input.focus();
      input.setSelectionRange(input.value.length, input.value.length);
    }
  } catch(error) {
    if(revision !== _pairingSearchRevision || body.firstChild !== previousPane) return;
    const note = document.createElement('p');
    note.className = 'placeholder-note';
    note.textContent = error.message;
    body.replaceChildren(libraryBackLink('Back to Pairing Library', libraryShowOprs), note);
  }
}
async function libraryShowOprs(){
  _librarySort = ''; _librarySortCategory = ''; _librarySearch = '';
  _libraryPath = {opr: null, base: null, fleet: null};
  const body = document.getElementById('library-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/packs');
    const packs = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (packs.error || 'Failed to load') + '</p>'; return; }
    const oprs = {};
    packs.forEach(p => { oprs[p.opr] = (oprs[p.opr] || 0) + p.seq_count; });
    body.innerHTML = '';
    body.appendChild(libraryFleetBrowser(packs));
    body.appendChild(libraryCrumb());
    const names = Object.keys(oprs).sort();
    if(!names.length){
      body.innerHTML += '<p class="placeholder-note">No pairing packs imported yet.</p>';
      return;
    }
    const {pane, list} = libraryPane('Operators', null);
    names.forEach(oprName => {
      list.appendChild(libraryGroupRow(oprName, oprs[oprName], () => { _libraryPath.opr = oprName; libraryShowBases(); }));
    });
    body.appendChild(pane);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}
async function libraryShowBases(){
  _librarySort = ''; _librarySortCategory = ''; _librarySearch = '';
  const body = document.getElementById('library-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/packs');
    const packs = (await r.json()).filter(p => p.opr === _libraryPath.opr);
    const bases = {};
    packs.forEach(p => { bases[p.base] = (bases[p.base] || 0) + p.seq_count; });
    body.innerHTML = '';
    body.appendChild(libraryCrumb());
    const {pane, list} = libraryPane('Bases', libraryShowOprs);
    Object.keys(bases).sort().forEach(baseName => {
      list.appendChild(libraryGroupRow(baseName, bases[baseName], () => { _libraryPath.base = baseName; libraryShowFleets(); }));
    });
    body.appendChild(pane);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}
async function libraryShowFleets(){
  _librarySort = ''; _librarySortCategory = ''; _librarySearch = '';
  const body = document.getElementById('library-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/packs');
    const packs = (await r.json()).filter(p => p.opr === _libraryPath.opr && p.base === _libraryPath.base);
    body.innerHTML = '';
    body.appendChild(libraryCrumb());
    const {pane, list} = libraryPane('EQP and Division', libraryShowBases);
    packs.sort((a,b) => a.fleet.localeCompare(b.fleet)).forEach(p => {
      const star = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
      star.setAttribute('viewBox', '0 0 24 24');
      star.setAttribute('fill', 'none');
      star.setAttribute('stroke', 'currentColor');
      star.setAttribute('stroke-width', '2');
      star.setAttribute('stroke-linecap', 'round');
      star.setAttribute('stroke-linejoin', 'round');
      const titleEl = document.createElementNS('http://www.w3.org/2000/svg', 'title');
      titleEl.textContent = 'Save as my bid';
      star.appendChild(titleEl);
      star.innerHTML += '<path d="M12 2l3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/>';
      star.style.color = 'var(--blue)';
      star.onclick = (e) => { e.stopPropagation(); saveBidShortcut(_libraryPath.opr, _libraryPath.base, p.fleet); };
      list.appendChild(libraryGroupRow(p.eqp + (p.division ? ' · /' + p.division : ''), p.seq_count, () => { Object.assign(_libraryPath, {fleet:p.fleet, eqp:p.eqp, division:p.division}); libraryShowSequences(); }, star));
    });
    body.appendChild(pane);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}
// Shared by the Pairing Library's Sequences list and My Trip's own list —
// SEQ in blue, layover stations bold, a plain touched airport in neither,
// TAFB/TPAY (when known) above the day-count badge.
function sequenceListRow(s, onClick){
  const row = document.createElement('div');
  row.className = 'doc-row lib-row';
  const left = document.createElement('div');
  const code = document.createElement('div'); code.className = 'code seq-code';
  // innerHTML, not textContent, so the dot can be an icon. s.seq comes
  // from a parsed bid pack, so it is escaped rather than trusted.
  code.innerHTML = (s.active ? ACTIVE_DOT_SVG + ' ' : '') + 'SEQ ' + _escHtml(s.seq)
    + (s.active ? ' (ACTIVE \u2014 picked up)' : '');
  const desc = document.createElement('div'); desc.className = 'desc lib-routing';
  desc.innerHTML = libraryRoutingHtml(s.routing, s.layover_indices);
  left.appendChild(code); left.appendChild(desc);
  const stats = document.createElement('div'); stats.className = 'lib-stats';
  // Raw HHMM, no colon inserted — matches the RPT/RLS convention already
  // used on the duty-day cards themselves (e.g. "RPT 1705").
  const timeBits = [s.report ? ('RPT ' + s.report) : '', s.release ? ('RLS ' + s.release) : ''].filter(Boolean);
  if(timeBits.length){
    const timeLine = document.createElement('div');
    timeLine.textContent = timeBits.join(' · ');
    stats.appendChild(timeLine);
  }
  const payBits = [s.tafb ? ('TAFB ' + s.tafb) : '', s.tpay ? ('TPAY ' + s.tpay) : ''].filter(Boolean);
  if(payBits.length){
    const payLine = document.createElement('div');
    payLine.textContent = payBits.join(' · ');
    stats.appendChild(payLine);
  }
  const daysLine = document.createElement('div'); daysLine.className = 'days';
  daysLine.textContent = s.days + ' day' + (s.days === 1 ? '' : 's')
    + (s.legs == null ? '' : ' · ' + s.legs + (s.legs === 1 ? ' leg' : ' legs'));
  if(s.fleet && s.base && s.opr){
    const scope = document.createElement('div');
    scope.className = 'desc';
    scope.textContent = [s.opr, s.base, s.eqp || s.fleet, s.division_code ? '/' + s.division_code : ''].filter(Boolean).join(' · ');
    left.appendChild(scope);
    if(s.qualification_tier || (s.qualifications || []).length){
      const quals = document.createElement('div');
      quals.className = 'desc';
      quals.textContent = 'Qual ' + [s.qualification_tier, (s.qualifications || []).join(', ')].filter(Boolean).join(' > ');
      left.appendChild(quals);
    }
  }
  stats.appendChild(daysLine);
  row.appendChild(left); row.appendChild(stats);
  row.onclick = onClick;
  return row;
}
let _librarySearch = '';
let _libraryDays = '';
let _pairingSearchRevision = 0;
let _librarySort = '', _librarySortCategory = '';
async function libraryShowSequences(sort, q, days){
  const category = [_libraryPath.opr, _libraryPath.base, _libraryPath.fleet].join('/');
  if(category !== _librarySortCategory){ _librarySort = ''; _librarySearch = ''; _librarySortCategory = category; _libraryDays = ''; }
  if(days !== undefined) _libraryDays = days;
  if(typeof sort === 'string') _librarySort = sort;
  sort = _librarySort;
  if(q !== undefined) _librarySearch = q;
  const {opr, base, fleet} = _libraryPath;
  const body = document.getElementById('library-body');
  const revision = ++_pairingSearchRevision;
  if(q === undefined) showLoading(body);
  const previousPane = body.firstChild;
  try {
    const params = [];
    if(sort) params.push('sort=' + encodeURIComponent(sort));
    if(_librarySearch) params.push('q=' + encodeURIComponent(_librarySearch));
    if(_libraryDays) params.push('days=' + encodeURIComponent(_libraryDays));
    const r = await fetch('/pbs/packs/' + opr + '/' + base + '/' + fleet + '/sequences'
                          + (params.length ? ('?' + params.join('&')) : ''));
    const seqs = await r.json();
    if(revision !== _pairingSearchRevision || body.firstChild !== previousPane) return;
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (seqs.error || 'Failed to load') + '</p>'; return; }
    body.innerHTML = '';
    body.appendChild(libraryCrumb());
    const {pane, list} = libraryPane('Sequences', libraryShowFleets);
    // Search and sort stay on screen even with no results — otherwise a
    // search that matches nothing removes the box you would clear it in.
    list.parentNode.insertBefore(_pairingSortControl(sort, (v) => libraryShowSequences(v),
        _libraryDays, (v) => libraryShowSequences(sort, undefined, v)), list);
    list.parentNode.insertBefore(
      _pairingSearchControl(_librarySearch, (v) => libraryShowSequences(sort, v)), list);
    if(!seqs.length){
      const none = document.createElement('p');
      none.className = 'placeholder-note';
      none.textContent = _librarySearch
        ? ('Nothing matches \u201c' + _librarySearch + '\u201d in this pack.')
        : (_libraryDays ? 'No ' + _libraryDays + '-day sequences in this pack.' : 'No sequences in this pack.');
      list.appendChild(none);
    }
    seqs.forEach(s => list.appendChild(sequenceListRow(s, () => libraryShowSequenceDetail(s.seq))));
    body.appendChild(pane);
    const inp = pane.querySelector('.pairing-search input');
    // Typing re-fetches and rebuilds the pane, so put the caret back.
    if(inp && q !== undefined && _librarySearch){ inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
  } catch(e) {
    if(revision !== _pairingSearchRevision || body.firstChild !== previousPane) return;
    body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>';
  }
}
async function libraryShowSequenceDetail(seqNumber, pack=_libraryPath, back=libraryShowSequences){
  const {opr, base, fleet} = pack;
  const body = document.getElementById('library-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/packs/' + opr + '/' + base + '/' + fleet + '/sequences/' + encodeURIComponent(seqNumber));
    const seqData = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (seqData.error || 'Failed to load') + '</p>'; return; }
    body.innerHTML = '';
    if(pack === _libraryPath) body.appendChild(libraryCrumb('SEQ ' + seqNumber));
    body.appendChild(libraryBackLink('Back to Sequences', back));

    // Block/TPAY/TAFB moved to the Total card at the bottom (below every
    // duty day, via renderDutyDayCards' own totalCardHtml) — this line is
    // just operator + crew position now.
    const totalBits = [
      opr,
      (seqData.positions || []).join('/'),
      (seqData.qualifications || []).join(', '),
    ].filter(Boolean);
    if(totalBits.length){
      const totalEl = document.createElement('div');
      totalEl.className = 'lib-total';
      totalEl.textContent = totalBits.join(' · ');
      body.appendChild(totalEl);
    }

    const flyRow = document.createElement('div');
    flyRow.className = 'fly-row';
    const flyBtn = document.createElement('button');
    flyBtn.className = 'fly-btn';
    flyBtn.textContent = 'Fly This Pairing';
    flyBtn.onclick = () => promoteAndFly(opr, base, fleet, seqNumber);
    const saveBtn = document.createElement('button');
    saveBtn.className = 'save-btn';
    saveBtn.title = 'Save this pairing';
    saveBtn.dataset.savedPairing = JSON.stringify([opr, base, fleet, seqNumber]);
    saveBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M19 21l-7-5-7 5V5a2 2 0 012-2h10a2 2 0 012 2z"/></svg>';
    if(isPairingSaved(opr, base, fleet, seqNumber)) saveBtn.classList.add('saved');
    saveBtn.onclick = () => toggleSavedPairing(opr, base, fleet, seqNumber, saveBtn);
    flyRow.appendChild(flyBtn);
    flyRow.appendChild(saveBtn);
    body.appendChild(flyRow);

    const cardsWrap = document.createElement('div');
    cardsWrap.style.cssText = 'padding:0 14px 14px;';
    renderDutyDayCards(cardsWrap, seqData, {interactive: false});
    body.appendChild(cardsWrap);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}
async function promoteAndFly(opr, base, fleet, seqNumber){
  // FOS_TEMPLATE has no leg-picker UI of its own (that lives on Home) — so
  // rather than promote-then-redirect-to-Home-then-pick-a-leg, promote and
  // immediately generate day 1 leg 0, landing straight on its FOS page,
  // the same way tapping a leg in renderPairing's own duty-day cards does.
  try {
    const r = await fetch('/pbs/packs/' + opr + '/' + base + '/' + fleet + '/sequences/' + encodeURIComponent(seqNumber) + '/promote', {method: 'POST'});
    const seqData = await r.json();
    if(!r.ok){ showToast(seqData.error || 'Could not promote this pairing'); return; }
    const position = (seqData.positions && seqData.positions[0]) || '';
    const genR = await fetch('/pbs/sequences/' + encodeURIComponent(seqNumber) + '/generate', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({duty_day: 1, leg_index: 0, position}),
    });
    const genData = await genR.json();
    if(!genR.ok){ showToast(genData.error || 'Promoted, but could not start flying it'); return; }
    window.location.href = genData.fos_url + '?view=release';
  } catch(e) { showToast('Request failed: ' + e); }
}

// Bid Layers — saved bids over the Pairing Library, for sorting through
// hundreds of sequences instead of scrolling all of them. Each saved bid
// scopes to opr/base/fleet and holds an ordered stack of single-criterion
// LAYERS (see _CRITERION_FIELDS below and _criterion_matches() in
// server.py). Every route lives under /pbs/layers. Reuses libraryPane/
// libraryGroupRow/sequenceListRow/renderDutyDayCards — only the list/form/
// matches rendering here is new.
let _layersLoaded = false;
async function layerShowList(){
  const body = document.getElementById('layers-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/layers?counts=0');
    const layers = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (layers.error || 'Failed to load') + '</p>'; return; }
    body.innerHTML = '';
    const newBtn = document.createElement('button');
    newBtn.className = 'lib-bar-action';
    newBtn.textContent = '+ New';
    newBtn.onclick = (e) => { e.stopPropagation(); layerShowForm(null); };
    const {pane, list} = libraryPane('Bid Layers', null, newBtn);
    if(!layers.length){
      list.innerHTML = '<p class="placeholder-note" style="padding:14px;">No layers yet — save a filter to start sorting a pack’s pairings.</p>';
    }
    layers.forEach(layer => list.appendChild(layerRow(layer)));
    body.appendChild(pane);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}
// One saved bid in the list. No ordering controls and no "Layer N" label
// here on purpose: the numbered, reorderable layers live INSIDE a bid
// (its criterion stack), and priority only means anything there. Saved
// bids are just independent saved searches — ordering them would imply a
// precedence between whole bids that nothing in this app acts on.
function layerRow(layer){
  const row = document.createElement('div');
  row.className = 'doc-row lib-row';
  const left = document.createElement('div');
  const code = document.createElement('div'); code.className = 'code'; code.textContent = layer.name;
  const desc = document.createElement('div'); desc.className = 'desc';
  const layerCount = (layer.criteria || _criteriaFromLegacyProperties(layer.properties)).length;
  desc.textContent = [layer.opr, layer.base, layer.eqp === 'ALL' ? 'All EQP' : layer.eqp,
    layer.division ? '/' + layer.division : 'All divisions'].filter(Boolean).join(' · ')
    + ' · ' + layerCount + ' layer' + (layerCount === 1 ? '' : 's');
  left.appendChild(code); left.appendChild(desc);
  const stats = document.createElement('div'); stats.className = 'lib-stats';
  const countLine = document.createElement('div');
  countLine.textContent = layer.count == null ? 'View pairings' : layer.count + ' pairing' + (layer.count === 1 ? '' : 's');
  stats.appendChild(countLine);
  row.appendChild(left); row.appendChild(stats);
  row.onclick = () => layerShowPairings(layer);
  return row;
}
// Round-number dropdowns instead of free-typed numbers — less error-prone
// (no fat-fingered "45" meant to be "4.5"), and on iOS a plain <select>
// already renders as the native scroll-wheel picker, so this is both
// asks in one change.
function _rangeArray(start, end, step){
  const out = [];
  for(let v = start; v <= end; v += step) out.push(v);
  return out;
}
function _rangeOptionsHtml(values, current){
  const cur = (current === null || current === undefined) ? '' : String(current);
  let html = '<option value=""' + (cur === '' ? ' selected' : '') + '>Any</option>';
  values.forEach(v => {
    html += '<option value="' + v + '"' + (String(v) === cur ? ' selected' : '') + '>' + v + '</option>';
  });
  return html;
}
const _CRITERION_FIELDS = [
  {v: 'days',             label: 'Days',            kind: 'num',  range: [1, 10, 1]},
  {v: 'fleet_division',   label: 'Division',        kind: 'stations', ph: 'D, I, or ALL'},
  {v: 'division',         label: 'Legacy airline',  kind: 'stations', legacy: true},
  {v: 'qualification_held', label: 'Qualifications held', kind: 'qualification'},
  {v: 'qualification_tag', label: 'Pairing qualification tag', kind: 'qualification_tag'},
  {v: 'qualification_path', label: 'Legacy exact qualification', kind: 'stations', legacy: true},
  {v: 'qualification',   label: 'Legacy qualification', kind: 'stations', legacy: true},
  {v: 'block',            label: 'Block Hours',     kind: 'num',  range: [0, 60, 1]},
  {v: 'tafb',             label: 'TAFB Hours',      kind: 'num',  range: [0, 150, 5]},
  {v: 'tpay',             label: 'TPAY Hours',      kind: 'num',  range: [0, 60, 1]},
  {v: 'legs_per_day',     label: 'Legs Per Day',    kind: 'num',  range: [1, 6, 1]},
  {v: 'report',           label: 'Report Time',     kind: 'time'},
  {v: 'release',          label: 'Release Time',    kind: 'time'},
  {v: 'red_eye',          label: 'Red-Eyes',        kind: 'mode'},
  {v: 'layover_include',  label: 'Layover At',      kind: 'stations', ph: 'e.g. MIA, LAX'},
  {v: 'include_stations', label: 'Include Station', kind: 'stations', ph: 'e.g. STT'},
  {v: 'avoid_stations',   label: 'Avoid Station',   kind: 'stations', ph: 'e.g. ORD'},
  // Matched by prefix server-side, so 320 covers 320S/320N/320D rather than
  // making the pilot list every sub-fleet code.
  {v: 'include_ac',       label: 'Include AC Code', kind: 'stations', ph: 'e.g. 320S, 738'},
  {v: 'avoid_ac',         label: 'Ignore AC Code',  kind: 'stations', ph: 'e.g. E45X'},
];
const _CRITERION_OPS = {
  num:  [['min', 'at least'], ['max', 'at most'], ['exact', 'exactly']],
  time: [['max', 'by'], ['min', 'at or after'], ['exact', 'exactly']],
};
// One box for station, AC code, route (LAX-JFK), sequence number and flight
// number, because someone hunting a pairing knows the string, not which
// field it belongs to. Debounced — every keystroke otherwise re-filters a
// pack of several thousand sequences server-side.
function _pairingSearchControl(value, onChange){
  const wrap = document.createElement('div');
  wrap.className = 'pairing-search';
  const input = document.createElement('input');
  input.type = 'search';
  input.value = value || '';
  input.placeholder = 'Search station, AC code, LAX-JFK, SEQ, flight\u2026';
  input.setAttribute('aria-label', 'Search pairings');
  let t = null;
  let composing = false;
  const apply = () => {
    clearTimeout(t);
    if(input.isConnected && !composing) onChange(input.value.trim());
  };
  const queue = () => {
    clearTimeout(t);
    // Invalidate an outstanding response as soon as typing resumes.
    ++_pairingSearchRevision;
    if(!composing) t = setTimeout(apply, 700);
  };
  input.oninput = queue;
  input.oncompositionstart = () => { composing = true; queue(); };
  input.oncompositionend = () => { composing = false; queue(); };
  // Enter submits immediately; composing text must finish first.
  input.onkeydown = (e) => {
    if(e.key === 'Enter' && !e.isComposing && !composing){ e.preventDefault(); apply(); }
  };
  wrap.appendChild(input);
  return wrap;
}

function _criterionField(v){ return _CRITERION_FIELDS.find(f => f.v === v) || _CRITERION_FIELDS[0]; }
function _hhmmLabel(v){
  const s = String(v).padStart(4, '0');
  return s.slice(0, 2) + ':' + s.slice(2);
}
// One layer as a single readable line — "Block Hours at least 7",
// "Release Time before 22:40", "Include Station STT". Used by the funnel
// readout so each row names the criterion that trimmed the count.
function _criterionLabel(c){
  const f = _criterionField(c && c.field);
  if(f.kind === 'mode'){
    return f.label + ': ' + ({any: 'Any', exclude: 'Exclude', only: 'Only'}[(c || {}).value] || 'Any');
  }
  if(f.kind === 'qualification' || f.kind === 'qualification_tag'){
    const codes = Array.isArray(c.value) ? c.value.join(', ') : c.value;
    return f.label + ' ' + (codes || '—');
  }
  if(f.kind === 'stations'){
    return f.label + ' ' + (((c || {}).value || []).join('/') || '—');
  }
  const op = (_CRITERION_OPS[f.kind] || []).find(o => o[0] === ((c || {}).op || 'min'));
  const raw = (c || {}).value;
  const shown = (raw === '' || raw === null || raw === undefined)
    ? '—' : (f.kind === 'time' ? _hhmmLabel(raw) : raw);
  return f.label + ' ' + (op ? op[1] : '') + ' ' + shown;
}
// A layer saved under the old flat-properties shape opens as the
// equivalent stack, so editing one isn't a start-over. Mirrors
// _layer_matches's own field list server-side, in a stable order.
function _criteriaFromLegacyProperties(p){
  if(!p) return [];
  const out = [];
  const num = (field, op, v) => { if(v !== null && v !== undefined && v !== '') out.push({field, op, value: v}); };
  num('days', 'min', p.min_days);          num('days', 'max', p.max_days);
  num('block', 'min', p.min_block);        num('block', 'max', p.max_block);
  num('tafb', 'min', p.min_tafb);          num('tafb', 'max', p.max_tafb);
  num('tpay', 'min', p.min_tpay);          num('tpay', 'max', p.max_tpay);
  num('report', 'min', p.min_report);      num('report', 'max', p.max_report);
  num('release', 'min', p.min_release);    num('release', 'max', p.max_release);
  num('legs_per_day', 'max', p.max_legs_per_day);
  const mode = p.red_eye || (p.exclude_red_eye ? 'exclude' : null);
  if(mode && mode !== 'any') out.push({field: 'red_eye', value: mode});
  if((p.layover_include || []).length) out.push({field: 'layover_include', value: p.layover_include});
  if((p.include_stations || []).length) out.push({field: 'include_stations', value: p.include_stations});
  if((p.avoid_stations || []).length) out.push({field: 'avoid_stations', value: p.avoid_stations});
  return out;
}
async function layerShowForm(existing){
  const body = document.getElementById('layers-body');
  body.innerHTML = '';
  body.appendChild(libraryBackLink('Back to Bid Layers', layerShowList));
  const panel = document.createElement('div');
  panel.className = 'panel';
  panel.innerHTML =
    '<label>Bid Name (only needed to Save)</label>' +
    '<input class="lf-name" type="text" placeholder="Build your stack freely — name it when you’re ready to save" value="' + (existing ? existing.name.replace(/"/g, '&quot;') : '') + '">' +
    // Operator/Base/Fleet are always editable, even on a saved bid — a real
    // bid sometimes needs rescoping to a different fleet/base (or widening
    // to ALL) without recreating it and losing its layers.
    '<div class="lf-scope">' +
      '<div><label for="lf-opr">Airline</label><select id="lf-opr" class="lf-opr"></select></div>' +
      '<div><label for="lf-base">Base</label><select id="lf-base" class="lf-base"></select></div>' +
      '<div><label for="lf-fleet">EQP</label><select id="lf-fleet" class="lf-fleet"></select></div>' +
      '<div><label for="lf-division">Division</label><select id="lf-division" class="lf-division"></select></div>' +
    '</div>' +
    '<label style="margin-top:16px;">Matching rules</label><p class="placeholder-note">AND combines rules. OR starts an alternative.</p>' +
    '<div class="lf-stack"></div>' +
    '<button type="button" class="lf-add" style="margin-top:8px;width:100%;background:transparent;color:var(--blue);border:1px dashed var(--border);">+ Add Layer</button>' +
    '<div class="lf-live-count" style="margin-top:12px;padding:10px 12px;border-radius:8px;background:var(--bg);font-size:13px;font-weight:600;color:var(--label);"></div>' +
    '<div style="display:flex;gap:8px;margin-top:14px;">' +
      (existing ? '<button type="button" class="lf-delete" style="margin:0;flex:1;background:var(--red);">Delete</button>' : '') +
      '<button type="button" class="lf-save" style="margin:0;flex:2;">Save</button>' +
    '</div>' +
    '<div class="lf-msg" style="margin-top:8px;font-size:12.5px;color:var(--label);"></div>';
  body.appendChild(panel);

  const criteria = (existing && existing.criteria)
    ? existing.criteria.map(c => ({...c}))
    : _criteriaFromLegacyProperties(existing && existing.properties);

  const oprSel = panel.querySelector('.lf-opr');
  const baseSel = panel.querySelector('.lf-base');
  const fleetSel = panel.querySelector('.lf-fleet');
  const divisionSel = panel.querySelector('.lf-division');
  const savedFleet = existing ? existing.fleet.split('/') : [];
  const scopedFleet = () => {
    if(divisionSel.value !== 'ALL') return fleetSel.value + '/' + divisionSel.value;
    if(fleetSel.value === 'ALL') return 'ALL';
    return fleetSel.value + '/ALL';
  };
  const packsResp = await fetch('/pbs/packs');
  const packs = await packsResp.json();
  if(existing){
    const savedPack = packs.find(pack => pack.fleet === existing.fleet);
    if(savedPack){
      savedFleet[0] = savedPack.eqp;
      savedFleet[1] = savedPack.division;
    }
    else if(savedFleet[1] === 'ALL'){
      const variant = packs.find(pack => pack.fleet.split('/')[0] === savedFleet[0]);
      if(variant) savedFleet[0] = variant.eqp;
    }
  }
  // (ALL) is always the first option at every level — picking it drops
  // that dimension from the scope entirely (server-side: ALL_SCOPE), so a
  // bid can span every base for one operator, or genuinely every pack
  // there is, instead of being pinned to one exact pack.
  const fillSelect = (sel, values, selectedVal) => {
    sel.replaceChildren(new Option('All', 'ALL'));
    for(const value of values) sel.add(new Option(sel === divisionSel ? '/' + value : value, value));
    if(selectedVal && [...sel.options].some(o => o.value === selectedVal)) sel.value = selectedVal;
  };
  const oprs = [...new Set(packs.map(pk => pk.opr))].sort();
  fillSelect(oprSel, oprs, existing && existing.opr);
  const refreshBases = (preselect) => {
    const scoped = oprSel.value === 'ALL' ? packs : packs.filter(pk => pk.opr === oprSel.value);
    fillSelect(baseSel, [...new Set(scoped.map(pk => pk.base))].sort(), preselect);
    refreshFleets(preselect ? savedFleet[0] : null, preselect ? savedFleet[1] : null);
  };
  const refreshFleets = (preselect, division) => {
    let scoped = oprSel.value === 'ALL' ? packs : packs.filter(pk => pk.opr === oprSel.value);
    scoped = baseSel.value === 'ALL' ? scoped : scoped.filter(pk => pk.base === baseSel.value);
    fillSelect(fleetSel, [...new Set(scoped.map(pk => pk.eqp))].sort(), preselect);
    refreshDivisions(division);
  };
  const refreshDivisions = (preselect) => {
    const divisions = packs.filter(pk => (oprSel.value === 'ALL' || pk.opr === oprSel.value)
      && (baseSel.value === 'ALL' || pk.base === baseSel.value)
      && (fleetSel.value === 'ALL' || pk.eqp === fleetSel.value))
      .map(pk => pk.division).filter(Boolean);
    fillSelect(divisionSel, [...new Set(divisions)].sort(), preselect);
    queuePreview();
  };
  oprSel.onchange = () => refreshBases(null);
  baseSel.onchange = () => refreshFleets(null);
  fleetSel.onchange = () => refreshDivisions(divisionSel.value);
  divisionSel.onchange = queuePreview;
  const getScope = () => ({opr: oprSel.value, base: baseSel.value, fleet: scopedFleet()});

  const stackEl = panel.querySelector('.lf-stack');
  const countEl = panel.querySelector('.lf-live-count');
  let funnel = [];

  function criterionRow(c, i){
    const row = document.createElement('div');
    row.className = 'lf-layer-row';
    const hdr = document.createElement('div');
    hdr.className = 'lf-layer-hdr';
    const num = document.createElement('span');
    num.className = 'lf-layer-num';
    num.textContent = 'Layer ' + (i + 1);
    const cnt = document.createElement('span');
    cnt.className = 'lf-layer-count';
    const tools = document.createElement('span');
    tools.className = 'lf-layer-tools';
    const toolBtn = (svg, label, disabled, fn) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'layer-move-btn'; b.innerHTML = svg;
      b.setAttribute('aria-label', label); b.title = label;
      b.disabled = disabled; b.onclick = fn;
      return b;
    };
    tools.appendChild(toolBtn(CHEVRON_UP_SVG, 'Move up', i === 0, () => {
      [criteria[i - 1].join, criteria[i].join] = [criteria[i].join, criteria[i - 1].join];
      [criteria[i - 1], criteria[i]] = [criteria[i], criteria[i - 1]];
      renderStack(); queuePreview();
    }));
    tools.appendChild(toolBtn(CHEVRON_DOWN_SVG, 'Move down', i === criteria.length - 1, () => {
      [criteria[i + 1].join, criteria[i].join] = [criteria[i].join, criteria[i + 1].join];
      [criteria[i + 1], criteria[i]] = [criteria[i], criteria[i + 1]];
      renderStack(); queuePreview();
    }));
    tools.appendChild(toolBtn(X_ICON_SVG, 'Remove layer', false, () => {
      if(c.join === 'or' && i > 0 && criteria[i + 1]) criteria[i + 1].join = 'or';
      criteria.splice(i, 1);
      renderStack(); queuePreview();
    }));
    hdr.appendChild(num);
    hdr.appendChild(cnt); hdr.appendChild(tools);
    row.appendChild(hdr);

    const controls = document.createElement('div');
    controls.className = 'lf-layer-controls';
    const fieldSel = document.createElement('select');
    fieldSel.innerHTML = _CRITERION_FIELDS.filter(f => !f.legacy || f.v === c.field).map(f => '<option value="' + f.v + '">' + f.label + '</option>').join('');
    fieldSel.value = c.field || 'days';
    fieldSel.onchange = () => {
      const f = _criterionField(fieldSel.value);
      // Switching field resets this layer's value — an op/value from the
      // previous field (a station list under "Block Hours", say) would
      // never match anything and reads as a broken layer.
      criteria[i] = {
        field: f.v,
        join: c.join,
        op: f.kind === 'time' ? 'max' : (f.v === 'days' ? 'exact' : 'min'),
        value: f.kind === 'stations' ? [] : (f.kind === 'mode' ? 'any' : ''),
      };
      renderStack(); queuePreview();
    };
    controls.appendChild(fieldSel);

    const f = _criterionField(c.field);
    if(f.kind === 'num' || f.kind === 'time'){
      const opSel = document.createElement('select');
      opSel.innerHTML = _CRITERION_OPS[f.kind].map(o => '<option value="' + o[0] + '">' + o[1] + '</option>').join('');
      opSel.value = c.op || (f.kind === 'time' ? 'max' : 'min');
      opSel.onchange = () => { criteria[i].op = opSel.value; queuePreview(); };
      controls.appendChild(opSel);
      const valSel = document.createElement(f.kind === 'time' ? 'input' : 'select');
      valSel.setAttribute('aria-label', f.label);
      if(f.kind === 'time'){
        valSel.type = 'time';
        valSel.value = c.value === '' || c.value == null ? '' : _hhmmLabel(c.value);
      } else {
        valSel.innerHTML = _rangeOptionsHtml(_rangeArray(f.range[0], f.range[1], f.range[2]), c.value);
      }
      valSel.onchange = () => { criteria[i].value = valSel.value.replace(':', ''); queuePreview(); };
      controls.appendChild(valSel);
    } else if(f.kind === 'qualification'){
      const choices = document.createElement('fieldset');
      choices.className = 'lf-qualification-choices';
      const legend = document.createElement('legend');
      legend.textContent = 'Select all qualifications held';
      choices.appendChild(legend);
      const selected = new Set(Array.isArray(c.value) ? c.value : (c.value ? [c.value] : []));
      for(const code of ['BIQ', 'EIQ', 'LIQ', 'LA', 'LT', 'AE', 'AP', 'HI']){
        const label = document.createElement('label');
        const input = document.createElement('input');
        input.type = 'checkbox';
        input.checked = selected.has(code);
        input.onchange = () => {
          if(input.checked) selected.add(code);
          else selected.delete(code);
          c.value = [...selected];
          queuePreview();
        };
        label.append(input, code);
        choices.appendChild(label);
      }
      controls.appendChild(choices);
    } else if(f.kind === 'qualification_tag'){
      const choice = document.createElement('select');
      choice.setAttribute('aria-label', 'Pairing qualification tag');
      choice.add(new Option('Choose tag', ''));
      for(const code of ['LA', 'LT', 'AE', 'AP', 'HI']) choice.add(new Option(code, code));
      choice.value = c.value || '';
      choice.onchange = () => { c.value = choice.value; queuePreview(); };
      controls.appendChild(choice);
    } else if(f.kind === 'mode'){
      const modeSel = document.createElement('select');
      modeSel.innerHTML = '<option value="any">Any</option><option value="exclude">Exclude Red-Eyes</option><option value="only">Only Red-Eyes</option>';
      modeSel.value = c.value || 'any';
      modeSel.onchange = () => { criteria[i].value = modeSel.value; queuePreview(); };
      controls.appendChild(modeSel);
    } else {
      const txt = document.createElement('input');
      txt.type = 'text';
      txt.placeholder = f.ph || 'e.g. STT';
      txt.value = (c.value || []).join(', ');
      txt.oninput = () => { criteria[i].value = _stationList(txt.value); queuePreview(); };
      controls.appendChild(txt);
    }
    row.appendChild(controls);
    return row;
  }

  function renderStack(){
    stackEl.innerHTML = '';
    if(!criteria.length){
      const empty = document.createElement('p');
      empty.className = 'placeholder-note';
      empty.style.cssText = 'padding:10px 2px;margin:0;';
      empty.textContent = 'No layers yet — add one to start narrowing this pack.';
      stackEl.appendChild(empty);
      return;
    }
    criteria.forEach((c, i) => {
      if(i > 0){
        const connector = document.createElement('div');
        connector.className = 'lf-connector';
        const join = document.createElement('select');
        join.setAttribute('aria-label', 'Join layer ' + i + ' to layer ' + (i + 1));
        join.add(new Option('AND', 'and'));
        join.add(new Option('OR', 'or'));
        join.value = c.join || 'and';
        join.onchange = () => { c.join = join.value; queuePreview(); };
        connector.appendChild(join);
        stackEl.appendChild(connector);
      }
      stackEl.appendChild(criterionRow(c, i));
    });
    paintFunnel();
  }
  // Counts are painted onto the existing rows rather than re-rendering the
  // stack — a re-render mid-preview would destroy and rebuild the station
  // text input the pilot is actively typing into, losing focus every time
  // the debounce fires.
  function paintFunnel(){
    stackEl.querySelectorAll('.lf-layer-count').forEach((el, i) => {
      el.textContent = funnel.length > i ? (funnel[i] + ' match') : '';
      el.style.color = (funnel.length > i && funnel[i] === 0) ? 'var(--red)' : '';
    });
  }

  let previewTimer = null, previewSeq = 0;
  function queuePreview(){
    clearTimeout(previewTimer);
    countEl.textContent = 'Checking…';
    const mySeq = ++previewSeq;
    previewTimer = setTimeout(async () => {
      const scope = getScope();
      if(!scope.opr || !scope.base || !scope.fleet){ countEl.textContent = ''; return; }
      try {
        const resp = await fetch('/pbs/layers/preview', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({opr: scope.opr, base: scope.base, fleet: scope.fleet, criteria}),
        });
        const data = await resp.json();
        if(mySeq !== previewSeq) return; // a newer edit already superseded this request
        if(!resp.ok){ countEl.textContent = data.error || 'Could not check'; return; }
        funnel = data.funnel || [];
        countEl.textContent = criteria.length
          ? (data.count + ' of ' + data.total_in_scope + ' pairings match')
          : (data.total_in_scope + ' pairings in scope — add a layer to narrow it');
        paintFunnel();
      } catch(e) {
        if(mySeq === previewSeq) countEl.textContent = '';
      }
    }, 400);
  }

  panel.querySelector('.lf-add').onclick = () => {
    criteria.push({field: 'days', op: 'exact', value: ''});
    renderStack(); queuePreview();
  };
  renderStack();
  refreshBases(existing && existing.base);

  const msgEl = panel.querySelector('.lf-msg');
  panel.querySelector('.lf-save').onclick = () => layerSaveForm(panel, existing, criteria, msgEl, getScope());
  if(existing){
    panel.querySelector('.lf-delete').onclick = () => layerDeleteLayer(existing.id);
  }
}
function _stationList(v){ return (v || '').split(',').map(s => s.trim().toUpperCase()).filter(Boolean); }
async function layerSaveForm(panel, existing, criteria, msgEl, {opr, base, fleet}){
  const name = panel.querySelector('.lf-name').value.trim();
  if(!name){ msgEl.textContent = 'Name is required.'; msgEl.style.color = 'var(--red)'; return; }
  if(!opr || !base || !fleet){ msgEl.textContent = 'Choose an airline, base and EQP.'; msgEl.style.color = 'var(--red)'; return; }
  try {
    let r;
    if(existing){
      r = await fetch('/pbs/layers/' + existing.id, {
        method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name, opr, base, fleet, criteria}),
      });
    } else {
      r = await fetch('/pbs/layers', {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({name, opr, base, fleet, criteria}),
      });
    }
    const data = await r.json();
    if(!r.ok){ msgEl.textContent = data.error || 'Save failed'; msgEl.style.color = 'var(--red)'; return; }
    showToast('Layer saved');
    layerShowList();
  } catch(e) { msgEl.textContent = 'Request failed: ' + e; msgEl.style.color = 'var(--red)'; }
}
async function layerDeleteLayer(id){
  if(!confirm('Delete this layer?')) return;
  try {
    const r = await fetch('/pbs/layers/' + id, {method: 'DELETE'});
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Delete failed'); return; }
    showToast('Layer deleted');
    layerShowList();
  } catch(e) { showToast('Request failed: ' + e); }
}
// Shared by the Bid Layers pairings list and the Pairing Library's own
// Sequences list — same options, same look, same query-param contract
// against _sort_summaries() in server.py.
const _PAIRING_SORT_OPTIONS = [
  ['', 'Default'],
  ['-block', 'Block (high→low)'], ['block', 'Block (low→high)'],
  ['-tafb', 'TAFB (high→low)'], ['tafb', 'TAFB (low→high)'],
  ['-days', 'Days (high→low)'], ['days', 'Days (low→high)'],
  ['report', 'Report Time (earliest)'], ['-report', 'Report Time (latest)'],
  ['release', 'Release Time (earliest)'], ['-release', 'Release Time (latest)'],
  ['-dacv', 'DACV — Block/Day (high→low)'], ['dacv', 'DACV — Block/Day (low→high)'],
  ['legs', 'Fewest legs'], ['-legs', 'Most legs'],
  ['seq', 'SEQ'],
];
// Styled to match .panel select (server.py's global form-select rule)
// rather than a bare unstyled <select>, which read as a stray native
// control that didn't match the rest of the app's UI.
function _pairingSortControl(sort, onChange, days, onDaysChange){
  const wrap = document.createElement('div');
  wrap.className = 'pairing-filters';
  const control = (name, options, value, onSelect) => {
    const label = document.createElement('label');
    label.textContent = name;
    const select = document.createElement('select');
    options.forEach(([key, title]) => select.add(new Option(title, key)));
    select.value = value || '';
    select.onchange = () => onSelect(select.value);
    label.appendChild(select);
    wrap.appendChild(label);
  };
  if(onDaysChange){
    const lengths = _rangeArray(1, 31, 1).map(n => [String(n), n + (n === 1 ? ' day' : ' days')]);
    control('Trip length', [['', 'Any length'], ...lengths], days, onDaysChange);
  }
  control('Sort by', _PAIRING_SORT_OPTIONS, sort, onChange);
  return wrap;
}
// Imported pack patterns can lack operating dates. The pilot supplies the
// start date for each simulated award. Store the draft for this tab session.
function _bidDraft(layer){
  return JSON.parse(sessionStorage.getItem('pbs-draft:' + layer.id) || '[]');
}
function _bidDraftEntry(match, date, draft){
  if(!/^\d{4}-\d{2}-\d{2}$/.test(date) || !Number.isInteger(match.days) || match.days < 1) return null;
  const start = Date.parse(date + 'T00:00:00Z');
  if(!Number.isFinite(start) || new Date(start).toISOString().slice(0, 10) !== date) return null;
  const end = new Date(start + (match.days - 1) * 86400000).toISOString().slice(0, 10);
  if(draft.some(entry => date <= entry.end && end >= entry.start)) return null;
  const {opr, base, fleet, seq} = match;
  return {opr, base, fleet, seq, start: date, end};
}
function _bidDraftPanel(layer){
  const panel = document.createElement('details');
  panel.className = 'bid-draft';
  const render = () => {
    const draft = _bidDraft(layer);
    const summary = document.createElement('summary');
    summary.textContent = 'Draft schedule · ' + draft.length + (draft.length === 1 ? ' pairing' : ' pairings');
    panel.replaceChildren(summary);
    if(!draft.length){
      const note = document.createElement('p');
      note.textContent = 'Open a matching sequence to add it on a start date.';
      panel.appendChild(note);
    }
    draft.forEach((entry, index) => {
      const row = document.createElement('div');
      row.className = 'doc-row';
      const title = document.createElement('span');
      title.textContent = entry.start + (entry.end === entry.start ? '' : ' – ' + entry.end)
        + ' · SEQ ' + entry.seq + ' · ' + [entry.opr, entry.base, entry.fleet].join(' ');
      const remove = document.createElement('button');
      remove.type = 'button';
      remove.className = 'layer-move-btn';
      remove.textContent = 'Remove';
      remove.setAttribute('aria-label', 'Remove sequence ' + entry.seq + ' from draft');
      remove.onclick = () => {
        draft.splice(index, 1);
        sessionStorage.setItem('pbs-draft:' + layer.id, JSON.stringify(draft));
        render();
      };
      row.append(title, remove);
      panel.appendChild(row);
    });
    if(draft.length){
      const transfer = document.createElement('button');
      transfer.type = 'button';
      transfer.className = 'fly-btn';
      transfer.style.cssText = 'display:block;width:calc(100% - 28px);margin:10px 14px 14px;';
      transfer.textContent = 'Add Draft to My Trip';
      const status = document.createElement('p');
      status.setAttribute('role', 'status');
      transfer.onclick = async () => {
        transfer.disabled = true;
        status.textContent = 'Adding pairings…';
        try {
          const response = await fetch('/pbs/layers/' + layer.id + '/schedule', {
            method:'POST', headers:{'Content-Type':'application/json'},
            body:JSON.stringify({entries:draft}),
          });
          const result = await response.json();
          if(!response.ok) throw Error(result.error || 'Could not add draft');
          sessionStorage.removeItem('pbs-draft:' + layer.id);
          const tripsResponse = await fetch('/pbs/sequences');
          const trips = await tripsResponse.json();
          if(!tripsResponse.ok) throw Error('Draft added. Open My Trip to see your pairings.');
          showScheduleTab('mytrip');
          myTripShowList(trips, 'inactive');
          showToast('Draft added to My Trip');
        } catch(error){
          status.textContent = error.message;
        } finally {
          transfer.disabled = false;
        }
      };
      panel.append(transfer, status);
    }
  };
  render();
  return panel;
}

let _layerSearch = '';
async function layerShowPairings(layer, sort, q){
  sort = sort || '';
  if(q !== undefined) _layerSearch = q;
  const body = document.getElementById('layers-body');
  const revision = ++_pairingSearchRevision;
  if(q === undefined) showLoading(body);
  const previousPane = body.firstChild;
  try {
    const params = [];
    if(sort) params.push('sort=' + encodeURIComponent(sort));
    if(_layerSearch) params.push('q=' + encodeURIComponent(_layerSearch));
    const r = await fetch('/pbs/layers/' + layer.id + '/pairings'
                          + (params.length ? ('?' + params.join('&')) : ''));
    const data = await r.json();
    if(revision !== _pairingSearchRevision || body.firstChild !== previousPane) return;
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (data.error || 'Failed to load') + '</p>'; return; }
    body.innerHTML = '';
    body.appendChild(libraryBackLink('Back to Bid Layers', layerShowList));
    const editBtn = document.createElement('button');
    editBtn.className = 'lib-bar-action';
    editBtn.textContent = 'Edit';
    editBtn.onclick = (e) => { e.stopPropagation(); layerShowForm(layer); };
    body.appendChild(_bidDraftPanel(layer));
    const {pane, list} = libraryPane(layer.name + ' (' + data.pairings.length + ')', layerShowList, editBtn);
    // Show how each rule changes the match count for the current prefix.
    const criteria = layer.criteria || [];
    if(criteria.length && (data.funnel || []).length === criteria.length){
      const disclosure = document.createElement('details');
      disclosure.className = 'bid-criteria';
      const title = document.createElement('summary');
      title.textContent = 'Criteria · ' + criteria.length + (criteria.length === 1 ? ' rule' : ' rules');
      disclosure.appendChild(title);
      const funnelEl = document.createElement('div');
      funnelEl.className = 'bid-criteria-counts';
      funnelEl.appendChild(Object.assign(document.createElement('div'), {
        textContent: data.total_in_scope + ' in scope',
        style: 'font-weight:600;',
      }));
      criteria.forEach((c, i) => {
        const line = document.createElement('div');
        const n = data.funnel[i];
        const dropped = i === 0 ? (data.total_in_scope - n) : (data.funnel[i - 1] - n);
        line.textContent = 'Layer ' + (i + 1) + ' · ' + (i ? (c.join === 'or' ? 'OR ' : 'AND ') : '') + _criterionLabel(c) + ' → ' + n
          + (dropped > 0 ? ('  (−' + dropped + ')') : '');
        if(n === 0) line.style.color = 'var(--red)';
        funnelEl.appendChild(line);
      });
      disclosure.appendChild(funnelEl);
      list.parentNode.insertBefore(disclosure, list);
    }
    // Both controls stay up even with no results — a search that matches
    // nothing must not remove the box you would clear it in.
    const filters = document.createElement('div');
    filters.className = 'bid-result-filters';
    filters.appendChild(_pairingSortControl(sort, (v) => layerShowPairings(layer, v)));
    filters.appendChild(_pairingSearchControl(_layerSearch, (v) => layerShowPairings(layer, sort, v)));
    list.parentNode.insertBefore(filters, list);
    if(!data.pairings.length){
      const none = document.createElement('p');
      none.className = 'placeholder-note';
      none.style.padding = '14px';
      // Distinguish "your stack excludes everything" from "your search does",
      // since the fix is different in each case.
      none.textContent = _layerSearch
        ? ('No match for \u201c' + _layerSearch + '\u201d among this bid\u2019s pairings.')
        : 'Nothing matches every layer in this bid.';
      list.appendChild(none);
    }
    data.pairings.forEach(s => list.appendChild(sequenceListRow(s, () => layerShowSequenceDetail(layer, s))));
    body.appendChild(pane);
    const inp = pane.querySelector('.pairing-search input');
    if(inp && _layerSearch){ inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); }
  } catch(e) {
    if(revision !== _pairingSearchRevision || body.firstChild !== previousPane) return;
    body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>';
  }
}
// Structurally parallel to libraryShowSequenceDetail — same detail route,
// same Fly/Save buttons, same duty-day cards — just targeting layers-body
// and backing out to this layer's own matches list instead of the
// Library's own Sequences list. Takes the matched pairing's OWN opr/base/
// fleet (not the layer's) — a layer scoped to (ALL) spans several packs,
// so each match carries its real pack identity, tagged server-side.
async function layerShowSequenceDetail(layer, match){
  const {opr, base, fleet} = match;
  const seqNumber = match.seq;
  const body = document.getElementById('layers-body');
  showLoading(body);
  try {
    const r = await fetch('/pbs/packs/' + opr + '/' + base + '/' + fleet + '/sequences/' + encodeURIComponent(seqNumber));
    const seqData = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (seqData.error || 'Failed to load') + '</p>'; return; }
    body.innerHTML = '';
    body.appendChild(libraryBackLink('Back to ' + layer.name, () => layerShowPairings(layer)));

    const totalEl = document.createElement('div');
    totalEl.className = 'lib-total';
    totalEl.textContent = [opr, (seqData.positions || []).join('/'), (seqData.qualifications || []).join(', ')].filter(Boolean).join(' · ');
    body.appendChild(totalEl);

    const draftForm = document.createElement('form');
    draftForm.className = 'panel';
    draftForm.innerHTML = '<label for="bid-draft-date">Pairing start date</label>'
      + '<input id="bid-draft-date" type="date" required>'
      + '<button type="submit">Add to Draft Schedule</button>'
      + '<p class="placeholder-note" role="status">Use a date the sequence operates.</p>';
    const dateInput = draftForm.querySelector('input');
    dateInput.value = match.start_date || '';
    draftForm.onsubmit = (event) => {
      event.preventDefault();
      const draft = _bidDraft(layer);
      const entry = _bidDraftEntry(match, dateInput.value, draft);
      if(!entry){
        draftForm.querySelector('[role=status]').textContent = 'Choose dates that do not overlap another draft pairing.';
        return;
      }
      draft.push(entry);
      draft.sort((a, b) => a.start.localeCompare(b.start));
      sessionStorage.setItem('pbs-draft:' + layer.id, JSON.stringify(draft));
      layerShowPairings(layer);
    };
    body.appendChild(draftForm);

    const cardsWrap = document.createElement('div');
    cardsWrap.style.cssText = 'padding:0 14px 14px;';
    renderDutyDayCards(cardsWrap, seqData, {interactive: false});
    body.appendChild(cardsWrap);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}

async function generatePairingLeg(seq, dutyDay, legIndex, position, view){
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/generate', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({duty_day: dutyDay, leg_index: legIndex, position: position}),
    });
    const data = await readJson(r);
    if(!r.ok){ showToast(data.error || 'Generate failed'); return; }
    window.location.href = data.fos_url + (view ? '?view=' + view : '');
  } catch(e) { showToast('Request failed: ' + e); }
}
async function cacheAllPairingLegs(seqData, position, msgEl){
  let total = 0, ok = 0;
  const fails = [];
  for(const day of (seqData.duty_days || [])){
    for(let i = 0; i < day.legs.length; i++){
      if(day.legs[i].edit_locked) continue;
      total++;
      try {
        const r = await fetch('/pbs/sequences/' + encodeURIComponent(seqData.seq) + '/generate', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({duty_day: day.duty_day, leg_index: i, position: position}),
        });
        const data = await r.json();
        if(r.ok) ok++; else fails.push(`Day ${day.duty_day} leg ${i+1}: ${data.error}`);
      } catch(e) { fails.push(`Day ${day.duty_day} leg ${i+1}: ${e}`); }
      msgEl.textContent = `Preparing flights… ${ok}/${total}`;
      msgEl.style.color = '';
    }
  }
  msgEl.textContent = `Prepared ${ok} of ${total} flights.` + (fails.length ? ' Could not prepare: ' + fails.join('; ') : '');
  msgEl.style.color = fails.length ? '#c0392b' : 'var(--blue-dark)';
}

// A delay starts here, directly on the schedule row. Previewing calculates
// the exact local/Zulu authorization; only the second, explicit action writes
// the status, after which the disruption/recovery screen opens.
let _delayFormOpen = null;
function _delayCodeOptions(selected){
  return DELAY_CODES.map(c => '<option value="' + c.code + '"' +
    (c.code === selected ? ' selected' : '') + '>' + c.code + ' ' + c.alpha + ' — ' + c.label + '</option>').join('');
}
async function openDelayForm(row, seqData, day, legIndex, leg){
  if(_delayFormOpen){ _delayFormOpen.remove(); _delayFormOpen = null; }
  if(_legEditFormOpen){ _legEditFormOpen.remove(); _legEditFormOpen = null; }
  const tr = document.createElement('tr');
  const td = document.createElement('td');
  td.colSpan = row.children.length;
  td.style.padding = '0';
  const form = document.createElement('div');
  form.className = 'panel';
  form.style.cssText = 'margin:0;border-radius:0;border-left:none;border-right:none;';
  form.onclick = (e) => e.stopPropagation();
  form.innerHTML = `
    <label>New Departure · Local</label>
    <input type="text" class="dl-time" inputmode="numeric" maxlength="5" placeholder="HHMM" value="${leg.est_out || leg.dep_local || ''}">
    <label>Delay Code</label>
    <select class="dl-code">${_delayCodeOptions(leg.delay_code || '95')}</select>
    <label>Details (optional)</label>
    <input type="text" class="dl-details" maxlength="240" placeholder="Late inbound crew, maintenance item, weather…" value="">
    <div class="dl-hint msg">Checking minimum connection time…</div>
    <div style="display:flex;gap:8px;margin-top:10px;">
      <button type="button" class="dl-cancel" style="margin:0;flex:1;background:var(--label);">Cancel</button>
      <button type="button" class="dl-review" style="margin:0;flex:1;">Review Delay</button>
    </div>`;
  td.appendChild(form); tr.appendChild(td); row.insertAdjacentElement('afterend', tr);
  _delayFormOpen = tr;
  form.querySelector('.dl-cancel').onclick = () => { tr.remove(); _delayFormOpen = null; };
  const preview = await requestDelayPreview(seqData.seq, day.duty_day, legIndex, form, false, true);
  if(preview && preview.recommended_delay_minutes){
    form.querySelector('.dl-time').value = preview.new_dep_local;
    form.querySelector('.dl-hint').textContent = 'CCI minimum delay: +' + preview.recommended_delay_minutes + ' min to satisfy MCT.';
  } else if(preview){
    form.querySelector('.dl-hint').textContent = 'Enter the operational delay, then review the authorization.';
  } else {
    form.querySelector('.dl-hint').textContent = 'Enter the operational delay, then review the authorization.';
  }
  form.querySelector('.dl-review').onclick = () => reviewScheduleDelay(seqData, day, legIndex, form);
}
async function requestDelayPreview(seq, dutyDay, legIndex, form, confirm, recommendationOnly){
  const payload = {
    new_departure: recommendationOnly ? '' : form.querySelector('.dl-time').value.trim(),
    delay_code: form.querySelector('.dl-code').value,
    details: form.querySelector('.dl-details').value.trim(), confirm: !!confirm,
  };
  const r = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/legs/' + dutyDay + '/' + legIndex + '/delay', {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
  });
  const data = await readJson(r);
  if(!r.ok){ if(!recommendationOnly) showToast(data.error || 'Could not review delay'); return null; }
  return data;
}
async function reviewScheduleDelay(seqData, day, legIndex, form){
  const preview = await requestDelayPreview(seqData.seq, day.duty_day, legIndex, form, false, false);
  if(!preview) return;
  showConfirmModal('Authorize Flight Delay', preview.authorization_text, async () => {
    const saved = await requestDelayPreview(seqData.seq, day.duty_day, legIndex, form, true, false);
    if(!saved) return;
    showToast('Flight delayed to ' + saved.new_dep_local + ' local · ' + saved.delay_code + ' ' + saved.delay_code_alpha);
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(seqData.seq));
    const refreshed = await readJson(r);
    if(!r.ok){ initPairingView(); return; }
    const refreshedDay = (refreshed.duty_days || []).find(d => d.duty_day === day.duty_day);
    const refreshedLeg = refreshedDay && (refreshedDay.legs || [])[legIndex];
    if(_delayFormOpen){ _delayFormOpen.remove(); _delayFormOpen = null; }
    openRecovery(refreshed, refreshedDay, legIndex, refreshedLeg, saved.new_dep_local);
  }, () => {}, 'Authorize', 'Cancel');
}

// Editing a leg within a pairing — swap its destination (and optionally
// flight number), recomputed/re-validated server-side. Legs are contiguous,
// so editing one truncates the pairing at that point (see pairing_edit.py);
// an illegal result routes through the same confirm/reject modal the
// date-slip lockout uses, via showConfirmModal().
let _legEditFormOpen = null;
function openLayoverEditor(seqData, day, nextDay, station){
  if(!seqData.start_date||!nextDay.date){showToast('Set the trip start date first.');return;}
  if(_legEditFormOpen)_legEditFormOpen.remove();
  const shift=(value,days)=>{const date=new Date(value+'T12:00:00Z');date.setUTCDate(date.getUTCDate()+days);return date.toISOString().slice(0,10);};
  const minimum=shift(nextDay.date,1), releaseDate=shift(seqData.start_date,Number(day.release_day||_dayCalendarNumber(day))-1);
  const fullDay=shift(releaseDate,2)>minimum?shift(releaseDate,2):minimum;
  const sheet=document.createElement('dialog');sheet.className='pairing-editor';_legEditFormOpen=sheet;
  sheet.innerHTML='<header><div><h2>Edit layover</h2><p class="le-context"></p></div><button type="button" class="le-close">Close</button></header><form><label>Resume duty<input class="le-resume" type="date" required></label><div class="le-quick"><button type="button" class="le-add-day">Add a full day off</button><button type="button" class="le-add-extra">+1 more day</button></div><p class="le-date-note">Station-local date · remaining duty days move together.</p><div class="le-msg" role="status" aria-live="polite"></div><div class="le-preview"></div><footer><button type="submit" class="le-review">Review dates</button><button type="button" class="le-apply" disabled>Apply layover</button></footer></form>';
  sheet.querySelector('.le-context').textContent=station+' · after duty day '+day.duty_day;
  const input=sheet.querySelector('.le-resume'),review=sheet.querySelector('.le-review'),apply=sheet.querySelector('.le-apply'),preview=sheet.querySelector('.le-preview'),message=sheet.querySelector('.le-msg');
  input.value=fullDay;input.min=minimum;input.max=shift(nextDay.date,14);let revision=0,busy=false,previewId=null;
  const invalidate=()=>{revision++;apply.disabled=true;preview.replaceChildren();message.textContent='';};input.oninput=invalidate;input.onchange=invalidate;
  sheet.querySelector('.le-add-day').onclick=()=>{input.value=fullDay;invalidate();};sheet.querySelector('.le-add-extra').onclick=()=>{input.value=shift(input.value||fullDay,1);invalidate();};
  const close=()=>{revision++;sheet.close();sheet.remove();if(_legEditFormOpen===sheet)_legEditFormOpen=null;};sheet.querySelector('.le-close').onclick=close;sheet.addEventListener('cancel',event=>{event.preventDefault();close();});
  sheet.querySelector('form').onsubmit=async event=>{event.preventDefault();if(busy)return;const token=++revision;busy=true;review.disabled=true;apply.disabled=true;message.textContent='Checking dates…';preview.replaceChildren();
    try{const response=await fetch('/pbs/sequences/'+encodeURIComponent(seqData.seq)+'/layovers/'+day.duty_day+'/propose-edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({resume_date:input.value})});const data=await readJson(response);if(!response.ok)throw Error(data.error||'Could not update layover.');if(token!==revision)return;previewId=data.preview_id;
      const heading=document.createElement('h3');heading.textContent=data.meta.extra_days+' extra day'+(data.meta.extra_days===1?'':'s')+' at '+station;preview.appendChild(heading);
      for(const revised of data.preview.duty_days||[]){const original=(seqData.duty_days||[]).find(d=>d.duty_day===revised.duty_day);const line=document.createElement('div');line.className='le-flight';line.textContent='Duty '+revised.duty_day+' · '+(original?.date===revised.date?revised.date:original?.date+' → '+revised.date)+' · '+(revised.legs||[]).map(l=>l.origin+' → '+l.destination).join(' · ');preview.appendChild(line);}
      message.textContent='Flight times stay the same. Recorded flying stays logged.';apply.disabled=false;
    }catch(error){if(token===revision)message.textContent=error.message;}finally{busy=false;review.disabled=false;}
  };
  apply.onclick=async()=>{if(busy||apply.disabled)return;busy=true;apply.disabled=true;review.disabled=true;message.textContent='Saving layover…';if(!await resolveLegEdit(seqData.seq,'confirm',previewId)){busy=false;review.disabled=false;}};
  document.body.appendChild(sheet);sheet.showModal();input.focus();
}

function toggleLegEditForm(row, seq, dutyDay, legIndex, leg){
  if(leg.edit_locked){showToast('Recorded legs are locked. Correct actual times in HI117.');return;}
  if(_legEditFormOpen)_legEditFormOpen.remove();
  const sheet=document.createElement('dialog');sheet.className='pairing-editor';_legEditFormOpen=sheet;
  sheet.innerHTML='<header><div><h2>Edit pairing</h2><p class="le-context"></p></div><button type="button" class="le-close" aria-label="Close pairing editor">Close</button></header><form><div class="le-fields"><label>From<input class="le-origin" readonly></label><label>To<input class="le-dest" maxlength="4" required autocomplete="off"></label><label>Flight number<input class="le-flt" maxlength="16" autocomplete="off"></label><label>Times<select class="le-mode"><option value="network">Use timetable</option><option value="manual">Enter local times</option></select></label></div><div class="le-manual le-fields" hidden><label>Departure · station local<input class="le-dep" type="time"></label><label>Arrival · station local<input class="le-arr" type="time"></label><label>Block · hours:minutes<input class="le-block" placeholder="1:30" inputmode="numeric"></label></div><div class="le-msg" role="status" aria-live="polite"></div><div class="le-preview"></div><footer><button type="submit" class="le-review">Review changes</button><button type="button" class="le-apply" disabled>Apply edit</button></footer></form>';
  sheet.querySelector('.le-context').textContent='SEQ '+seq+' · Day '+dutyDay+' · '+leg.flight_number+' '+leg.origin+' → '+leg.destination;
  for(const [selector,value] of [['.le-origin',leg.origin],['.le-dest',leg.destination],['.le-flt',leg.flight_number],['.le-dep',(leg.dep_local||'').replace(/^(\d\d)(\d\d)$/,'$1:$2')],['.le-arr',(leg.arr_local||'').replace(/^(\d\d)(\d\d)$/,'$1:$2')]])sheet.querySelector(selector).value=value||'';
  let revision=0,busy=false,previewId=null;
  const form=sheet.querySelector('form'),message=sheet.querySelector('.le-msg'),preview=sheet.querySelector('.le-preview'),apply=sheet.querySelector('.le-apply'),review=sheet.querySelector('.le-review');
  const invalidate=()=>{revision++;apply.disabled=true;preview.replaceChildren();message.textContent='';};
  form.addEventListener('input',invalidate);form.addEventListener('change',()=>{invalidate();sheet.querySelector('.le-manual').hidden=sheet.querySelector('.le-mode').value!=='manual';});
  const close=()=>{revision++;sheet.close();sheet.remove();if(_legEditFormOpen===sheet)_legEditFormOpen=null;};
  sheet.querySelector('.le-close').onclick=close;sheet.addEventListener('cancel',event=>{event.preventDefault();close();});
  form.onsubmit=async event=>{event.preventDefault();if(busy)return;const token=++revision;busy=true;review.disabled=true;apply.disabled=true;preview.replaceChildren();message.textContent='Checking the revised pairing…';
    try{const payload={new_destination:sheet.querySelector('.le-dest').value.trim().toUpperCase(),flight_number:sheet.querySelector('.le-flt').value.trim()};
      if(!/^[A-Z]{3,4}$/.test(payload.new_destination))throw Error('Enter a three- or four-letter airport.');
      if(sheet.querySelector('.le-mode').value==='manual'){
        const block=sheet.querySelector('.le-block').value.trim();let hours=null;
        if(block){const match=block.match(/^(\d{1,2}):([0-5]\d)$/);if(!match)throw Error('Use hours:minutes for block time.');hours=Number(match[1])+Number(match[2])/60;}
        payload.manual={dep_local:sheet.querySelector('.le-dep').value.replace(':',''),arr_local:sheet.querySelector('.le-arr').value.replace(':',''),block:hours};
      }
      const response=await fetch('/pbs/sequences/'+encodeURIComponent(seq)+'/legs/'+dutyDay+'/'+legIndex+'/propose-edit',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});const data=await readJson(response);if(!response.ok)throw Error(data.error||'Could not preview this edit.');if(token!==revision)return;previewId=data.preview_id;
      const title=document.createElement('h3');title.textContent='Revised pairing';preview.appendChild(title);
      for(const day of data.preview.duty_days||[]){const heading=document.createElement('h4');heading.textContent='Day '+day.duty_day;preview.appendChild(heading);for(const item of day.legs||[]){const line=document.createElement('div');line.className='le-flight';line.textContent=item.flight_number+' · '+item.origin+' → '+item.destination+' · '+item.dep_local+'–'+item.arr_local+' local';preview.appendChild(line);}}
      const warning=document.createElement('p');warning.className='le-impact';warning.textContent='This replaces the selected leg and removes the remaining planned legs after it. Earlier recorded flying stays logged.';preview.appendChild(warning);
      if(data.violations.length){const alerts=document.createElement('ul');alerts.className='le-warnings';for(const violation of data.violations){const li=document.createElement('li');li.textContent=violation;alerts.appendChild(li);}preview.appendChild(alerts);const label=document.createElement('label');label.className='le-ack';const check=document.createElement('input');check.type='checkbox';check.onchange=()=>{apply.disabled=!check.checked;};label.append(check,document.createTextNode('Apply despite these legality warnings'));preview.appendChild(label);}else apply.disabled=false;
      message.textContent=data.legal?'Review the itinerary, then apply.':'Review the legality warnings.';
    }catch(error){if(token===revision)message.textContent=error.message;}finally{busy=false;review.disabled=false;}
  };
  apply.onclick=async()=>{if(apply.disabled||busy)return;busy=true;apply.disabled=true;review.disabled=true;message.textContent='Saving pairing…';const ok=await resolveLegEdit(seq,'confirm',previewId);if(!ok){busy=false;review.disabled=false;message.textContent+=' Review again before applying.';}};
  document.body.appendChild(sheet);sheet.showModal();sheet.querySelector('.le-dest').focus();
}
async function resolveLegEdit(seq, action, previewId){
  try {
    const response = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/legs/resolve-edit', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({action, preview_id:previewId}),
    });
    const data = await readJson(response);
    if(!response.ok) throw new Error(data.error || 'Could not save this edit');
  } catch(error) {
    const message = _legEditFormOpen && _legEditFormOpen.querySelector('.le-msg');
    if(message) message.textContent = error.message;
    else showToast(error.message);
    return false;
  }
  if(_legEditFormOpen){ _legEditFormOpen.remove(); _legEditFormOpen = null; }
  showToast(action === 'confirm' ? 'Pairing updated · recorded flights retained' : 'Edit discarded');
  await myTripShowDetail(seq);
  return true;
}


// ---------------------------------------------------------------------
// Trip recovery. Reached by long-pressing the leg that went wrong in My
// Trip, or from Report a Disruption on the same screen.
//
// The pilot is asked two things only: what happened, and when. Everything
// else is derived — where they are follows from the disruption type, and
// whether the duty clock is running is read from FFD rather than asked,
// because the pilot should not have to know that it changes the answer.
// ---------------------------------------------------------------------
let _recSeq = null, _recDay = null, _recLegIndex = null, _recKind = 'late_departure';
let _recAt = '', _recStation = '', _recInclude = [];
let _recFlightSearch = '', _recFlightSort = 'departure', recoveryFlightRevision = 0, recoveryFlightTimer = null;
const recoveryDrafts = new Map();
let recoveryRevision = 0, recoveryAccepting = false;

function recoveryDraft(){
  const key = [_recSeq.seq, _recDay, _recLegIndex].join(':');
  if(!recoveryDrafts.has(key)) recoveryDrafts.set(key, {at:'', station:'', include:''});
  return recoveryDrafts.get(key);
}
function invalidateRecovery(){
  ++recoveryRevision;
  _recStep = null;
  _recPicks = [];
  const results = document.getElementById('rec-results');
  if(results) results.replaceChildren();
}
function recoveryStation(){
  const leg = _recLeg();
  if(!leg) return '';
  return _recKind === 'diverted' ? recoveryDraft().station.trim().toUpperCase()
    : _recKind === 'late_arrival' ? leg.destination : leg.origin;
}
function recoveryPayload(){
  const draft = recoveryDraft();
  const raw = draft.at.trim();
  if(!/^(?:[01][0-9]|2[0-3]):?[0-5][0-9]$/.test(raw)){
    showToast('Enter a valid local time, 0000–2359 or HH:MM'); return null;
  }
  const station = recoveryStation();
  if(!/^[A-Z]{3,4}$/.test(station || '')){
    showToast('Enter the arrival airport, for example DFW'); return null;
  }
  if(_recKind === 'diverted' && station === _recLeg().destination){
    showToast('Choose Late Arrival for the planned destination'); return null;
  }
  return {duty_day:_recDay, leg_index:_recLegIndex, kind:_recKind,
          at:raw.replace(':',''), station, include:(draft.include || '').trim()};
}

const _REC_KINDS = [
  ['late_departure', 'Late Departure', 'Still at the gate, going later'],
  ['late_arrival',   'Late Arrival',   'Landed where planned, but late'],
  ['diverted',       'Diverted',       'Landed somewhere else'],
  ['cancelled',      'Cancelled',      'This leg is not operating'],
  ['reassigned',     'Reassignment',   'Replace upcoming flying from your current station'],
];

function openRecovery(seqData, day, legIndex, leg, authorizedAt){
  invalidateRecovery();
  _recSeq = seqData;
  _recDay = day ? day.duty_day : null;
  _recLegIndex = (legIndex === null || legIndex === undefined) ? null : legIndex;
  _recKind = 'late_departure';
  _recFlightSearch = ''; _recFlightSort = 'departure';
  if(authorizedAt && _recDay !== null && _recLegIndex !== null){
    recoveryDraft().at = authorizedAt;
  }
  showView('recovery');
  renderRecovery();
}

function closeRecovery(){
  if(recoveryAccepting) return;
  invalidateRecovery();
  showView('pairing');
  if(_recSeq) myTripShowDetail(_recSeq.seq);
}

function _recLeg(){
  if(!_recSeq || _recDay === null || _recLegIndex === null) return null;
  const day = (_recSeq.duty_days || []).find(d => d.duty_day === _recDay);
  return day ? (day.legs || [])[_recLegIndex] : null;
}

function renderRecovery(){
  invalidateRecovery();
  const body = document.getElementById('recovery-body');
  body.innerHTML = '';
  const context = document.createElement('aside');
  context.className = 'recovery-context';
  const form = document.createElement('div');
  form.className = 'recovery-form';
  form.id = 'recovery-form';
  body.appendChild(context);
  body.appendChild(form);

  // Step 1 — which leg. Skipped when a long-press already said.
  const legPanel = document.createElement('details');
  legPanel.className = 'panel recovery-flight-picker';
  legPanel.open = !_recLeg();
  const legHdr = document.createElement('summary');
  legHdr.className = 'panel-card-hdr';
  const selectedLeg = _recLeg();
  legHdr.textContent = selectedLeg
    ? 'Day ' + _recDay + ' · ' + selectedLeg.flight_number + ' · ' + selectedLeg.origin + '–' + selectedLeg.destination + ' · Change flight'
    : '1. Choose the affected flight';
  legPanel.appendChild(legHdr);
  (_recSeq.duty_days || []).forEach(day => {
    (day.legs || []).forEach((leg, i) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.className = 'doc-row';
      row.style.cursor = 'pointer';
      const chosen = day.duty_day === _recDay && i === _recLegIndex;
      row.setAttribute('aria-pressed', String(chosen));
      if(chosen) row.style.background = 'var(--bg)';
      const left = document.createElement('div');
      const code = document.createElement('div');
      code.className = 'code';
      code.textContent = 'DAY ' + day.duty_day + '   ' + (leg.flight_number || '----')
        + '  ' + leg.origin + '-' + leg.destination;
      const desc = document.createElement('div');
      desc.className = 'desc';
      desc.textContent = (leg.dep_local || '') + ' - ' + (leg.arr_local || '');
      left.appendChild(code); left.appendChild(desc);
      row.appendChild(left);
      if(chosen){
        const tick = document.createElement('div');
        tick.className = 'actions';
        tick.style.color = 'var(--blue)';
        tick.textContent = 'selected';
        tick.style.fontSize = '12px';
        row.appendChild(tick);
      }
      row.onclick = () => { _recDay = day.duty_day; _recLegIndex = i; renderRecovery(); };
      legPanel.appendChild(row);
    });
  });
  context.appendChild(legPanel);

  if(_recDay === null || _recLegIndex === null) return;

  const draft = recoveryDraft();
  const day = (_recSeq.duty_days || []).find(d => d.duty_day === _recDay);
  const contextNote = document.createElement('p');
  contextNote.className = 'recovery-context-note';
  contextNote.textContent = 'SEQ ' + _recSeq.seq + ' · Day ' + _recDay
    + (day.date ? ' · ' + day.date : ' · Published pairing day')
    + '. All times are local to the affected airport. Reports are saved in Messages.';
  context.appendChild(contextNote);

  // Step 2 — what happened, and when.
  const what = document.createElement('div');
  what.className = 'panel';
  const whatHdr = document.createElement('div');
  whatHdr.className = 'panel-card-hdr';
  whatHdr.textContent = 'What happened?';
  what.appendChild(whatHdr);
  const events = document.createElement('div');
  events.className = 'recovery-events';
  what.appendChild(events);
  _REC_KINDS.forEach(([v, label, hint]) => {
    const row = document.createElement('button');
    row.type = 'button';
    row.className = 'doc-row';
    row.style.cursor = 'pointer';
    if(v === _recKind) row.style.background = 'var(--bg)';
    row.setAttribute('aria-pressed', String(v === _recKind));
    const left = document.createElement('div');
    const c = document.createElement('div'); c.className = 'code'; c.textContent = label;
    const d = document.createElement('div'); d.className = 'desc'; d.textContent = hint;
    left.appendChild(c); left.appendChild(d);
    row.appendChild(left);
    row.onclick = () => { _recKind = v; renderRecovery(); };
    events.appendChild(row);
  });

  const timeWrap = document.createElement('div');
  timeWrap.style.cssText = 'padding:12px 14px;';
  const lbl = document.createElement('label');
  lbl.htmlFor = 'rec-at';
  lbl.style.cssText = 'font-size:12.5px;color:var(--label);margin-bottom:6px;';
  lbl.textContent = {
    late_departure: 'New departure time',
    late_arrival:   'Actual arrival time',
    diverted:       'Actual arrival time',
    cancelled:      'Available from on the cancelled flight’s date',
    reassigned:     'Available from on this flight’s date',
  }[_recKind] + ' · local at ' + (recoveryStation() || 'diversion airport');
  const input = document.createElement('input');
  input.type = 'text'; input.id = 'rec-at'; input.inputMode = 'numeric';
  input.maxLength = 5; input.placeholder = 'HHMM or HH:MM';
  input.value = draft.at;
  input.oninput = () => { draft.at = input.value; invalidateRecovery(); };
  input.style.cssText = 'width:100%;box-sizing:border-box;padding:10px 12px;font-size:15px;'
    + 'font-family:var(--mono);border:1px solid var(--border);border-radius:7px;'
    + 'background:var(--bg);color:var(--value);';
  timeWrap.appendChild(lbl); timeWrap.appendChild(input);

  if(_recKind === 'diverted'){
    const sl = document.createElement('label');
    sl.htmlFor = 'rec-station';
    sl.style.cssText = 'font-size:12.5px;color:var(--label);margin:12px 0 6px;';
    sl.textContent = 'Where you actually landed';
    const si = document.createElement('input');
    si.type = 'text'; si.id = 'rec-station'; si.maxLength = 4; si.placeholder = 'DFW';
    si.value = draft.station;
    si.oninput = () => {
      draft.station = si.value.toUpperCase();
      lbl.textContent = 'Actual arrival time · local at ' + (draft.station || 'diversion airport');
      invalidateRecovery();
    };
    si.style.cssText = input.style.cssText + 'text-transform:uppercase;';
    timeWrap.appendChild(sl); timeWrap.appendChild(si);
  }

  const includeLabel = document.createElement('label');
  includeLabel.htmlFor = 'rec-include';
  includeLabel.style.cssText = 'font-size:12.5px;color:var(--label);margin:12px 0 6px;';
  includeLabel.textContent = 'Include airports · optional';
  const includeInput = document.createElement('input');
  includeInput.id = 'rec-include'; includeInput.type = 'text'; includeInput.maxLength = 80;
  includeInput.placeholder = 'e.g. DFW, MIA'; includeInput.value = draft.include || '';
  includeInput.autocapitalize = 'characters'; includeInput.spellcheck = false;
  includeInput.style.cssText = input.style.cssText + 'text-transform:uppercase;';
  includeInput.oninput = () => { draft.include = includeInput.value.toUpperCase(); invalidateRecovery(); };
  timeWrap.appendChild(includeLabel); timeWrap.appendChild(includeInput);
  const includeHint = document.createElement('p'); includeHint.className = 'recovery-preview-note';
  includeHint.textContent = 'The rebuilt route must visit every airport listed. Separate codes with spaces or commas.';
  timeWrap.appendChild(includeHint);

  const report = document.createElement('button');
  report.type = 'button'; report.className = 'docs-btn recovery-secondary';
  report.textContent = 'Save report only';
  report.onclick = () => saveDisruptionReport(report);
  // The recovery preview is the primary action; reporting remains optional.
  const status = document.createElement('p');
  status.id = 'rec-report-status'; status.setAttribute('role','status');
  status.textContent = draft.reported ? 'A report for this flight is saved in Messages.' : '';
  timeWrap.appendChild(status);
  const go = document.createElement('button');
  go.type = 'button';
  go.className = 'docs-btn';
  go.style.cssText = 'margin-top:12px;border-radius:7px;';
  go.textContent = 'Find recovery options';
  go.onclick = submitRecovery;
  timeWrap.appendChild(go);
  timeWrap.appendChild(report);
  const previewNote = document.createElement('p');
  previewNote.className = 'recovery-preview-note';
  previewNote.textContent = 'Preview first. Your pairing changes only when you accept a reassignment.';
  timeWrap.appendChild(previewNote);
  what.appendChild(timeWrap);
  form.appendChild(what);

  const results = document.createElement('div');
  results.id = 'rec-results';
  results.setAttribute('aria-live','polite');
  form.appendChild(results);
}

async function saveDisruptionReport(button){
  const payload = recoveryPayload();
  if(!payload) return;
  const revision = recoveryRevision, draft = recoveryDraft();
  const seq = _recSeq.seq;
  const status = document.getElementById('rec-report-status');
  button.disabled = true;
  status.textContent = 'Saving report…';
  try {
    const response = await fetch('/pbs/sequences/' + encodeURIComponent(seq) + '/disruptions', {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload),
    });
    const data = await readJson(response);
    if(!response.ok) throw new Error(data.error || 'Could not save the report');
    draft.reported = true;
    paintMessageBadge(data.unacknowledged || 0);
    if(revision === recoveryRevision) status.textContent = 'Report saved in Messages. Reassignment not yet accepted.';
  } catch(error){
    if(revision === recoveryRevision) status.textContent = error.message;
  } finally { button.disabled = false; }
}

// A response that isn't JSON is the failure mode this app keeps hitting —
// a proxy error page, a redirect to the login form, a route that isn't
// deployed yet. response.json() then throws the browser's own opaque
// message ("The string did not match the expected pattern." on WebKit,
// "Unexpected token '<'" on Chrome), which says nothing about what
// actually went wrong. This reads the body as text first and reports the
// status instead, so the next occurrence is diagnosable from the screen.
async function readJson(r){
  const text = await r.text();
  try {
    return JSON.parse(text);
  } catch(e) {
    const snippet = text.replace(/<[^>]*>/g, ' ').replace(/\\s+/g, ' ').trim().slice(0, 120);
    throw new Error('Server returned ' + r.status + ' ' + (r.statusText || '')
                    + (snippet ? (' \\u2014 ' + snippet) : ' with a non-JSON response'));
  }
}

// The pilot builds the repair, one leg at a time. Nothing here ranks or
// chooses: the server says what the rules allow from where they are
// standing, and every step of the trip is a tap. `_recPicks` is the whole
// state — each entry says which network leg and whether it was taken
// after a rest, so Back is just dropping the last one.
let _recPicks = [];
let _recStep = null;

function reviewDisruption(){
  const payload = recoveryPayload();
  if(!payload) return;
  invalidateRecovery();
  const results = document.getElementById('rec-results');
  const note = document.createElement('p');
  const leg = _recLeg();
  note.textContent = 'Review: ' + leg.flight_number + ' ' + leg.origin + ' → ' + leg.destination + ' · ' + _REC_KINDS.find(k => k[0] === payload.kind)[1] + ' · ' + payload.at + ' local at ' + payload.station + '. Your pairing stays as scheduled until you explicitly accept a reassignment.';
  results.appendChild(note);
  const preview = document.createElement('button'); preview.className = 'docs-btn';
  preview.textContent = 'Preview Recovery Options'; preview.onclick = submitRecovery;
  results.appendChild(preview);
}
async function submitRecovery(){
  const payload = recoveryPayload();
  if(!payload) return;
  _recAt = payload.at;
  _recStation = payload.station;
  _recInclude = payload.include;
  _recPicks = [];
  await loadRecoveryStep();
}

async function loadRecoveryStep(){
  const revision = ++recoveryRevision;
  _recStep = null;
  const results = document.getElementById('rec-results');
  results.innerHTML = '';
  showLoading(results);
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(_recSeq.seq) + '/recover-step', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({duty_day: _recDay, leg_index: _recLegIndex, kind: _recKind,
                            at: _recAt, station: _recStation, picks: _recPicks, include:_recInclude,
                            flight_search:_recFlightSearch, flight_sort:_recFlightSort}),
    });
    const data = await readJson(r);
    if(revision !== recoveryRevision) return;
    if(!r.ok){ results.textContent = data.error || 'Could not read your options'; return; }
    _recStep = data;
    renderRecoveryStep(data);
  } catch(e){
    if(revision === recoveryRevision) results.textContent = e.message;
  }
}

function _recOptionRow(o, label, onPick){
  const row = document.createElement('button');
  row.type = 'button';
  row.className = 'doc-row';
  row.style.cursor = 'pointer';
  const left = document.createElement('div');
  const code = document.createElement('div');
  code.className = 'code';
  code.textContent = (o.flight_number || '----') + '   ' + o.origin + '-' + o.destination;
  const desc = document.createElement('div');
  desc.className = 'desc';
  const bits = [o.dep_local + ' - ' + o.arr_local];
  if(o.cci_delay_minutes) bits.push('Connection hold +' + o.cci_delay_minutes + ' min');
  if(o.turn_reduced) bits.push('Reduced turn: 30 min');
  if((o.recovery_warnings || []).length) bits.push('Warning: ' + o.recovery_warnings.join('; '));
  if(o.after_rest) bits.push('after layover · ' + Number(o.rest_hours || 0).toFixed(1) + 'h rest · next duty day');
  else bits.push('leg ' + o.legs_today + ' of the day');
  bits.push(o.fdp_used.toFixed(1) + 'h of ' + o.fdp_cap.toFixed(1) + 'h FDP');
  desc.textContent = bits.join('  \u00b7  ');
  left.appendChild(code); left.appendChild(desc);
  row.appendChild(left);
  if(label){
    const tag = document.createElement('div');
    tag.className = 'actions';
    tag.style.cssText = 'color:var(--blue);font-size:12px;font-weight:600;';
    tag.textContent = label;
    row.appendChild(tag);
  }
  row.onclick = onPick;
  return row;
}

function _recPanel(title, hint){
  const panel = document.createElement('div');
  panel.className = 'panel';
  const hdr = document.createElement('div');
  hdr.className = 'panel-card-hdr';
  hdr.textContent = title;
  panel.appendChild(hdr);
  if(hint){
    const sub = document.createElement('div');
    sub.style.cssText = 'padding:8px 14px 4px;font-size:12px;color:var(--label);';
    sub.textContent = hint;
    panel.appendChild(sub);
  }
  return panel;
}

function recoveryReview(d){
  const panel = _recPanel('Review Reassignment', 'Published flights and the replacement flying you selected. Earlier completed flying is retained.');
  const comparison = document.createElement('div');
  comparison.className = 'recovery-comparison';
  const published = [];
  (_recSeq.duty_days || []).forEach(day => {
    (day.legs || []).forEach((leg, i) => {
      if(day.duty_day > _recDay || (day.duty_day === _recDay && i >= _recLegIndex)){
        published.push({...leg, day:day.duty_day});
      }
    });
  });
  for(const [title, legs] of [['Published from affected flight', published], ['Proposed replacement flying', d.trail]]){
    const column = document.createElement('div');
    const heading = document.createElement('h3'); heading.textContent = title; column.appendChild(heading);
    legs.forEach(leg => {
      const line = document.createElement('p');
      line.textContent = 'Day ' + leg.day + ' · ' + (leg.flight_number || '—') + ' ' + leg.origin + '–' + leg.destination
        + ' · ' + (leg.dep_local || '—') + '–' + (leg.arr_local || '—')
        + (leg.after_rest ? ' · After rest' : '')
        + (leg.cci_delay_minutes ? ' · Connection hold +' + leg.cci_delay_minutes + ' min' : '')
        + (leg.turn_reduced ? ' · Reduced turn: 30 min' : '')
        + ((leg.recovery_warnings || []).length ? ' · Warning: ' + leg.recovery_warnings.join('; ') : '');
      column.appendChild(line);
    });
    comparison.appendChild(column);
  }
  panel.appendChild(comparison);
  const originalDays = Math.max(...(_recSeq.duty_days || []).map(day => day.duty_day));
  const extra = Math.max(0, d.day_number - originalDays);
  const impact = document.createElement('p'); impact.className = 'recovery-context-note';
  impact.textContent = 'Return to ' + d.domicile + ' · Day ' + d.day_number
    + (extra ? ' · Trip extended by ' + extra + (extra === 1 ? ' day' : ' days') : ' · No additional trip days')
    + '. Review the flights and rest periods before accepting.';
  panel.appendChild(impact);
  const label = document.createElement('label'); label.className = 'recovery-confirm';
  const checkbox = document.createElement('input'); checkbox.type = 'checkbox'; checkbox.id = 'rec-reviewed';
  checkbox.onchange = () => { document.getElementById('rec-accept-btn').disabled = !checkbox.checked; };
  label.appendChild(checkbox); label.appendChild(document.createTextNode('I have reviewed the revised itinerary'));
  panel.appendChild(label);
  return panel;
}

function renderRecoveryStep(d){
  const results = document.getElementById('rec-results');
  results.innerHTML = '';

  const state = document.createElement('div');
  state.style.cssText = 'padding:12px 14px;font-size:12.5px;color:var(--label);line-height:1.6;';
  state.textContent = 'You are at ' + d.station + ' from ' + d.avail_local
    + ' \u2014 day ' + d.day_number + ', ' + d.legs_today
    + (d.legs_today === 1 ? ' leg' : ' legs') + ' and ' + d.block_today.toFixed(1) + 'h block so far.'
    + (d.repair_window_end ? ' Remain contactable until ' + d.repair_window_end + '.' : '');
  results.appendChild(state);
  if((d.include || []).length){
    const note = document.createElement('p'); note.className = 'recovery-context-note';
    note.textContent = 'Include: ' + d.include.join(', ')
      + ((d.include_missing || []).length ? ' · Still needed: ' + d.include_missing.join(', ') : ' · All included');
    results.appendChild(note);
    if(!d.route_home && !d.at_home && (d.include_missing || []).length){
      const empty = document.createElement('p'); empty.className = 'recovery-context-note';
      empty.textContent = 'No matching fresh pairing found. Choose flights yourself or change Include airports.';
      results.appendChild(empty);
    }
  }

  // What has been built so far, and a way back out of it.
  if(d.trail.length){
    const built = _recPanel('Proposed Flying', 'These selections are a preview until you accept the reassignment.');
    d.trail.forEach(t => {
      const row = document.createElement('div');
      row.className = 'doc-row';
      const left = document.createElement('div');
      const code = document.createElement('div');
      code.className = 'code';
      code.textContent = 'DAY ' + t.day + '   ' + (t.flight_number || '----')
        + '   ' + t.origin + '-' + t.destination;
      const desc = document.createElement('div');
      desc.className = 'desc';
      desc.textContent = t.dep_local + ' - ' + t.arr_local + (t.after_rest ? '   after rest' : '');
      if(t.cci_delay_minutes) desc.textContent += '   Connection hold +' + t.cci_delay_minutes + ' min';
      if(t.turn_reduced) desc.textContent += '   Reduced turn: 30 min';
      if((t.recovery_warnings || []).length) desc.textContent += '   Warning: ' + t.recovery_warnings.join('; ');
      left.appendChild(code); left.appendChild(desc);
      row.appendChild(left);
      built.appendChild(row);
    });
    const undo = document.createElement('div');
    undo.style.cssText = 'padding:12px 14px;';
    const ub = document.createElement('button');
    ub.type = 'button';
    ub.className = 'docs-btn';
    ub.style.cssText = 'border-radius:7px;background:var(--card);color:var(--label);border:1px solid var(--border);';
    ub.textContent = 'Undo Last Leg';
    ub.onclick = () => { _recPicks.pop(); loadRecoveryStep(); };
    undo.appendChild(ub);
    built.appendChild(undo);
    results.appendChild(built);
  }

  // Home. Offered the moment it is true, never forced.
  if(d.at_home){
    results.appendChild(recoveryReview(d));
    const done = _recPanel('Ready to accept',
                           'Confirm the itinerary above to update your pairing.');
    const wrap = document.createElement('div');
    wrap.style.cssText = 'padding:12px 14px;';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'docs-btn';
    btn.id = 'rec-accept-btn';
    btn.textContent = 'Accept Reassignment';
    btn.disabled = true;
    btn.onclick = acceptRecoverySteps;
    wrap.appendChild(btn);
    const note = document.createElement('div');
    note.id = 'rec-accept-note';
    note.style.cssText = 'padding:8px 2px 0;font-size:12px;color:var(--label);';
    wrap.appendChild(note);
    done.appendChild(wrap);
    results.appendChild(done);
  }

  if(d.rejoin){
    const panel = _recPanel('Rejoin remaining trip',
      'Continue from ' + d.station + ' with ' + d.rejoin.kept + ' published legs from day ' + d.rejoin.from_day + '.');
    const summary = document.createElement('div');
    summary.className = 'recovery-context-note';
    summary.textContent = d.rejoin.legs.map(leg => leg.flight_number + ' ' + leg.origin + '–' + leg.destination
      + ' ' + leg.dep_local + '–' + leg.arr_local).join(' · ');
    panel.appendChild(summary);
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'docs-btn';
    button.textContent = 'Preview rejoined trip';
    button.onclick = () => { _recPicks = d.rejoin.picks.slice(); loadRecoveryStep(); };
    panel.appendChild(button);
    results.appendChild(panel);
  }

  // Fresh pairings fill the remaining duty days and maximize legal flying.
  if(d.route_home && d.route_home.length){
    const best = d.route_home[0];
    const panel = _recPanel('Build a fresh pairing · ' + d.domicile,
      best.ends_day === best.original_days
        ? 'Fill the remaining days through day ' + best.original_days
        : best.ends_day < best.original_days
          ? 'No full-length pairing found in this search. Shorter legal builds are shown.'
          : 'Return requires additional duty days, shown below.');
    const searchNote = document.createElement('p');
    searchNote.className = 'recovery-context-note';
    searchNote.textContent = 'Uses the remaining pairing days, then favors more flights and block time. Flying may come from other eligible pairings; completed flying stays in place.';
    panel.appendChild(searchNote);
    d.route_home.forEach((opt, routeIndex) => {
      const row = document.createElement('button');
      row.type = 'button';
      row.setAttribute('aria-expanded', 'false');
      row.className = 'doc-row';
      row.style.cursor = 'pointer';
      const left = document.createElement('div');
      const code = document.createElement('div');
      code.className = 'code';
      code.textContent = (opt.routing || []).join('-');
      const desc = document.createElement('div');
      desc.className = 'desc';
      const bits = [(opt.ends_day - d.day_number + 1) + ' duty days', opt.legs_count + (opt.legs_count === 1 ? ' leg' : ' legs'),
                    opt.block.toFixed(1) + 'h block'];
      bits.push(opt.extra_days === 0
        ? ('home day ' + opt.ends_day)
        : ('home day ' + opt.ends_day + ' \u2014 +' + opt.extra_days
           + (opt.extra_days === 1 ? ' day' : ' days')));
      desc.textContent = bits.join('  \u00b7  ');
      left.appendChild(code); left.appendChild(desc);
      row.appendChild(left);
      panel.appendChild(row);

      // The legs, folded away until this routing is the one being read.
      const detail = document.createElement('div');
      detail.className = 'rh-detail';
      detail.hidden = routeIndex !== 0;
      row.setAttribute('aria-expanded', String(routeIndex === 0));
      const wrap = document.createElement('div');
      wrap.style.cssText = 'padding:2px 14px 14px;';
      opt.legs.forEach(l => {
        const line = document.createElement('div');
        line.style.cssText = 'font-size:13px;padding:3px 0;display:flex;gap:10px;'
          + 'font-variant-numeric:tabular-nums;color:var(--value);';
        const dy = document.createElement('span');
        dy.style.cssText = 'color:var(--label);min-width:46px;';
        dy.textContent = 'DAY ' + l.day;
        const flt = document.createElement('span');
        flt.style.cssText = 'color:var(--blue);min-width:46px;';
        flt.textContent = l.flight_number || '----';
        const pair = document.createElement('span');
        pair.style.minWidth = '74px';
        pair.textContent = l.origin + '-' + l.destination;
        const tm = document.createElement('span');
        tm.style.color = 'var(--label)';
        tm.textContent = l.dep_local + ' - ' + l.arr_local
          + (l.cci_delay_minutes ? ' · Connection hold +' + l.cci_delay_minutes + ' min' : '')
          + (l.turn_reduced ? ' · Reduced turn: 30 min' : '')
          + ((l.source_pairings || []).length ? ' · From pairing ' + l.source_pairings.map(p => p.seq).join(', ') : '');
        line.appendChild(dy); line.appendChild(flt); line.appendChild(pair); line.appendChild(tm);
        wrap.appendChild(line);
      });
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'docs-btn';
      btn.style.marginTop = '10px';
      btn.textContent = 'Preview fresh pairing';
      btn.onclick = () => { _recPicks = opt.picks.slice(); loadRecoveryStep(); };
      wrap.appendChild(btn);
      detail.appendChild(wrap);
      panel.appendChild(detail);

      row.onclick = () => {
        const open = !detail.hidden;
        panel.querySelectorAll('.rh-detail').forEach(x => { x.hidden = true; });
        panel.querySelectorAll('button.doc-row').forEach(x => { x.style.background = ''; x.setAttribute('aria-expanded', 'false'); });
        if(!open){ detail.hidden = false; row.style.background = 'var(--bg)'; row.setAttribute('aria-expanded', 'true'); }
      };
    });
    results.appendChild(panel);
  }

  // Preview all remaining published flying across duty days in one action.
  if(d.cascade){
    const c = d.cascade;
    const panel = _recPanel('Keep planned flights',
      'Every remaining leg at its next legal slot \u2014 same flights, later');
    c.legs.forEach(l => {
      const row = document.createElement('div');
      row.className = 'doc-row';
      const left = document.createElement('div');
      const code = document.createElement('div');
      code.className = 'code';
      code.textContent = (l.flight_number || '----') + '   ' + l.origin + '-' + l.destination;
      const desc = document.createElement('div');
      desc.className = 'desc';
      desc.textContent = l.dep_local + ' - ' + l.arr_local
        + (l.after_rest ? '   after rest' : '')
        + (l.cci_delay_minutes ? ('   Connection hold +' + l.cci_delay_minutes + ' min') : '')
        + (l.turn_reduced ? '   Reduced turn: 30 min' : '')
        + (l.instead_of ? ('   in place of ' + l.instead_of) : '');
      left.appendChild(code); left.appendChild(desc);
      row.appendChild(left);
      panel.appendChild(row);
    });
    if(c.stopped_because){
      const stop = document.createElement('div');
      stop.style.cssText = 'padding:8px 14px 0;font-size:12px;color:var(--label);line-height:1.5;';
      stop.textContent = 'Covers ' + c.covers + ' of ' + c.of + ' remaining legs \u2014 '
        + c.stopped_because + '. Preview these legs, then auto-build a route home or choose flights below.';
      panel.appendChild(stop);
    }
    const wrap = document.createElement('div');
    wrap.style.cssText = 'padding:12px 14px;';
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'docs-btn';
    btn.textContent = c.covers === c.of ? 'Preview remaining pairing' : 'Preview ' + c.covers + ' Planned Legs';
    btn.onclick = () => { _recPicks = c.picks; loadRecoveryStep(); };
    wrap.appendChild(btn);
    panel.appendChild(wrap);
    results.appendChild(panel);
  }

  const manual = document.createElement('details');
  manual.className = 'recovery-manual';
  manual.open = !d.at_home && !(d.route_home && d.route_home.length) && !d.cascade;
  const manualTitle = document.createElement('summary');
  manualTitle.textContent = 'Choose flights yourself';
  manual.appendChild(manualTitle);
  results.appendChild(manual);
  const controls = document.createElement('div');
  controls.style.cssText = 'display:flex;gap:12px;flex-wrap:wrap;margin:0 2px 14px;';
  const searchLabel = document.createElement('label'); searchLabel.htmlFor = 'rec-flight-search';
  searchLabel.style.cssText = 'flex:1 1 180px;font-size:13px;color:var(--label);';
  searchLabel.textContent = 'Search flights';
  const search = document.createElement('input');
  search.id = 'rec-flight-search'; search.type = 'search'; search.maxLength = 80;
  search.placeholder = 'Flight, airport or city'; search.value = _recFlightSearch;
  search.style.cssText = 'display:block;width:100%;box-sizing:border-box;min-height:44px;margin-top:6px;padding:10px;border:1px solid var(--border);border-radius:8px;background:var(--bg);color:var(--value);font:inherit;';
  search.oninput = () => {
    _recFlightSearch = search.value; ++recoveryFlightRevision;
    clearTimeout(recoveryFlightTimer); recoveryFlightTimer = setTimeout(loadRecoveryFlights, 350);
  };
  search.onkeydown = event => {
    if(event.key === 'Enter'){ event.preventDefault(); clearTimeout(recoveryFlightTimer); loadRecoveryFlights(); }
  };
  searchLabel.appendChild(search); controls.appendChild(searchLabel);
  const sortLabel = document.createElement('label'); sortLabel.htmlFor = 'rec-flight-sort';
  sortLabel.textContent = 'Sort by'; sortLabel.style.cssText = 'flex:0 1 190px;font-size:13px;color:var(--label);';
  const sort = document.createElement('select'); sort.id = 'rec-flight-sort';
  sort.style.cssText = search.style.cssText;
  for(const [value,text] of [['departure','Soonest departure'],['clock','Departure clock time'],['flight','Flight number'],['destination','Destination'],['block','Block time']]){
    const option = document.createElement('option'); option.value = value; option.textContent = text; sort.appendChild(option);
  }
  sort.value = _recFlightSort;
  sort.onchange = () => { _recFlightSort = sort.value; clearTimeout(recoveryFlightTimer); loadRecoveryFlights(); };
  sortLabel.appendChild(sort); controls.appendChild(sortLabel); manual.appendChild(controls);
  const flightStatus = document.createElement('p'); flightStatus.id = 'rec-flight-status';
  flightStatus.className = 'recovery-context-note'; flightStatus.setAttribute('role','status'); manual.appendChild(flightStatus);
  const choices = document.createElement('div'); choices.id = 'rec-flight-choices'; manual.appendChild(choices);
  renderRecoveryFlightChoices(d, choices);
}

async function loadRecoveryFlights(){
  if(!_recStep) return;
  const revision = recoveryRevision, flightRevision = ++recoveryFlightRevision;
  const status = document.getElementById('rec-flight-status');
  if(!status) return;
  status.textContent = 'Finding flights…';
  try {
    const response = await fetch('/pbs/sequences/' + encodeURIComponent(_recSeq.seq) + '/recover-step', {
      method:'POST', headers:{'Content-Type':'application/json'},
      body:JSON.stringify({duty_day:_recDay, leg_index:_recLegIndex, kind:_recKind,
        at:_recAt, station:_recStation, picks:_recPicks, include:_recInclude,
        flight_search:_recFlightSearch, flight_sort:_recFlightSort, options_only:true}),
    });
    const data = await readJson(response);
    if(revision !== recoveryRevision || flightRevision !== recoveryFlightRevision) return;
    if(!response.ok) throw new Error(data.error || 'Could not search flights');
    _recStep.options = data.options;
    renderRecoveryFlightChoices(_recStep, document.getElementById('rec-flight-choices'));
    status.textContent = '';
  } catch(error){
    if(revision === recoveryRevision && flightRevision === recoveryFlightRevision) status.textContent = error.message;
  }
}

function appendRecoveryFlightChoices(panel, options, afterRest){
  const long = options.filter(option => (option.cci_delay_minutes || 0) > 180);
  const normal = options.filter(option => (option.cci_delay_minutes || 0) <= 180);
  const append = (target, option) => target.appendChild(_recOptionRow(option, '',
    () => pickRecoveryStep(option.index, afterRest, option.cci_delay_minutes || 0)));
  normal.forEach(option => append(panel, option));
  if(long.length){
    const disclosure = document.createElement('details');
    disclosure.className = 'recovery-manual';
    const title = document.createElement('summary');
    title.textContent = 'Holds over 3 hours · ' + long.length + (long.length === 1 ? ' flight' : ' flights');
    disclosure.appendChild(title);
    long.forEach(option => append(disclosure, option));
    panel.appendChild(disclosure);
  }
}

function renderRecoveryFlightChoices(d, manual){
  manual.innerHTML = '';
  const pl = d.options.planned;
  if(pl){
    const panel = _recPanel('Next Planned Flight', '');
    if(pl.as_planned.legal){
      panel.appendChild(_recOptionRow(pl.as_planned,
        pl.as_planned.cci_delay_minutes ? ('CCI +' + pl.as_planned.cci_delay_minutes + ' min') : 'fly it',
        () => pickRecoveryStep(pl.index, pl.as_planned.after_rest,
                               pl.as_planned.cci_delay_minutes || 0)));
    } else {
      const why = document.createElement('div');
      why.style.cssText = 'padding:10px 14px;font-size:12.5px;color:var(--red);line-height:1.5;';
      why.textContent = (pl.as_planned.flight_number || '----') + ' ' + pl.as_planned.origin
        + '-' + pl.as_planned.destination + ' as scheduled: ' + pl.as_planned.why_not + '.';
      panel.appendChild(why);
      if(pl.delayed){
        panel.appendChild(_recOptionRow(pl.delayed, 'delay',
          () => pickRecoveryStep(pl.index, pl.delayed.after_rest, pl.delayed.cci_delay_minutes || 0)));
      } else {
        const none = document.createElement('div');
        none.style.cssText = 'padding:0 14px 12px;font-size:12.5px;color:var(--label);';
        none.textContent = 'It cannot be delayed into anything legal either \u2014 reassign below.';
        panel.appendChild(none);
      }
    }
    manual.appendChild(panel);
  }

  const same = d.options.same_day || [];
  if((d.options.same_day_total || 0) > same.length || (d.options.after_rest_total || 0) > (d.options.after_rest || []).length){
    const limit = document.createElement('p'); limit.className = 'recovery-context-note';
    limit.textContent = 'Showing up to 100 flights per duty choice. Search to narrow the full timetable.';
    manual.appendChild(limit);
  }
  if(same.length){
    const panel = _recPanel((d.legs_today ? 'Continue current duty day' : 'Start duty day') + ' · ' + same.length + ' flights',
                            'Departing from ' + d.station + '. Options fit the current FDP limit.');
    appendRecoveryFlightChoices(panel, same, false);
    manual.appendChild(panel);
  }

  const rest = d.options.after_rest || [];
  if(rest.length){
    const panel = _recPanel('Start a new duty day · ' + rest.length + ' flights',
                            'Minimum rest is protected. Flights can be held up to 180 minutes to complete rest before the next report.');
    appendRecoveryFlightChoices(panel, rest, true);
    manual.appendChild(panel);
  }

  if(!pl && !same.length && !rest.length){
    const none = document.createElement('p');
    none.className = 'placeholder-note';
    none.style.padding = '14px';
    none.textContent = _recFlightSearch ? 'No matching flights. Try another flight, airport or city.' : 'No flights are available from ' + d.station + ' from ' + d.avail_local + '.';
    manual.appendChild(none);
  }
}

function pickRecoveryStep(index, afterRest, cciDelayMinutes=0){
  _recPicks.push({index: index, after_rest: !!afterRest,
                  cci_delay_minutes: cciDelayMinutes || 0});
  _recFlightSearch = '';
  loadRecoveryStep();
}

async function acceptRecoverySteps(){
  if(recoveryAccepting || !_recStep || !_recStep.at_home || !_recPicks.length
     || !document.getElementById('rec-reviewed')?.checked) return;
  recoveryAccepting = true;
  const form = document.getElementById('recovery-body');
  form.inert = true;
  const btn = document.getElementById('rec-accept-btn');
  const note = document.getElementById('rec-accept-note');
  btn.disabled = true;
  btn.textContent = 'Reassigning\u2026';
  note.textContent = '';
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(_recSeq.seq) + '/recover-accept', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({
        duty_day: _recDay, leg_index: _recLegIndex, kind: _recKind,
        at: _recAt, station: _recStation, tier: 'manual', picks: _recPicks, include:_recInclude,
      }),
    });
    const d = await readJson(r);
    if(!r.ok) throw new Error(d.error || 'could not apply this trip');
    note.textContent = 'Reassigned as SEQ ' + d.seq + '. Your new pairing is in Messages.';
    btn.textContent = 'Reassigned';
    paintMessageBadge(d.unacknowledged || 0);
    _recSeq = d.sequence || _recSeq;
    _recPicks = [];
    recoveryAccepting = false;
    form.inert = false;
    const acceptedRevision = recoveryRevision;
    setTimeout(() => {
      if(recoveryRevision === acceptedRevision) window.location.href = '/schedule';
    }, 1400);
  } catch(e){
    btn.disabled = false;
    btn.textContent = 'Accept Reassignment';
    note.style.color = 'var(--red)';
    note.textContent = e.message;
  } finally {
    recoveryAccepting = false;
    form.inert = false;
  }
}

const _DDMMMYY_MONTHS = ['JAN','FEB','MAR','APR','MAY','JUN','JUL','AUG','SEP','OCT','NOV','DEC'];
function todayZuluISO(){
  return new Date().toISOString().slice(0, 10);
}
// "Today" in a specific IANA zone, not bare UTC — a late-evening domestic
// report time (e.g. 22:40 at PHX, UTC-7) is already the next zulu
// calendar day, so defaulting the generate form's date to todayZuluISO()
// silently sent SimBrief a date a day ahead of the pairing's real local
// day. See prefillSimbriefGen() for where this replaces that default.
function localDateISO(tzName){
  const parts = new Intl.DateTimeFormat('en-US', {
    timeZone: tzName, year: 'numeric', month: '2-digit', day: '2-digit',
  }).formatToParts(new Date()).reduce((acc, p) => { acc[p.type] = p.value; return acc; }, {});
  return parts.year && parts.month && parts.day ? `${parts.year}-${parts.month}-${parts.day}` : todayZuluISO();
}
// The date input hands back "YYYY-MM-DD"; SimBrief's URL param wants
// "DDMMMYY" (e.g. "18AUG26"). Split on '-' rather than parsing as a Date
// to avoid UTC/local timezone shifting the day.
function isoDateToDDMMMYY(iso){
  const m = /^(\\d{4})-(\\d{2})-(\\d{2})$/.exec(iso || '');
  if(!m) return '';
  const [, year, month, day] = m;
  return day + _DDMMMYY_MONTHS[parseInt(month, 10) - 1] + year.slice(-2);
}

// Origin airport's IANA timezone name, fetched during prefillSimbriefGen()
// (see there for why not here — submit has to stay synchronous).
let _origTzName = '';

// Wall-clock hour/minute in an IANA zone -> zulu {h, m}, DST-aware, using
// only Intl.DateTimeFormat (every evergreen browser bundles IANA tz data
// via ICU — no timezone library needed client-side). Standard fixed-point
// trick: hold the wall-clock we WANT the zone to show as a constant
// target; guess an instant, check what wall-clock that guess actually
// shows in the target zone, and nudge the guess by exactly how far off
// that reading is from the fixed target — not from the previous guess,
// which is what a naive re-diff-each-iteration version gets wrong (it
// compounds instead of converging). Twice, to settle any edge case
// sitting exactly on a DST transition.
function localToZuluParts(dateISO, hour, minute, tzName){
  const [year, month, day] = dateISO.split('-').map(Number);
  const target = Date.UTC(year, month - 1, day, hour, minute);
  let guess = target;
  for(let i = 0; i < 2; i++){
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone: tzName, hourCycle: 'h23',
      year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    }).formatToParts(new Date(guess)).reduce((acc, p) => { acc[p.type] = p.value; return acc; }, {});
    const shown = Date.UTC(+parts.year, +parts.month - 1, +parts.day, +parts.hour, +parts.minute);
    guess = guess - (shown - target);
  }
  const result = new Date(guess);
  return {h: String(result.getUTCHours()).padStart(2, '0'), m: String(result.getUTCMinutes()).padStart(2, '0')};
}

// Leg dates come back from the server as "MM/DD/YY" (simbrief_ofp.py's
// epoch_to format), not the "YYYY-MM-DD" localToZuluParts() needs. Falls
// back to today when a leg has no real date yet (a PBS pairing never
// carries one) — best-effort for the Time Difference popup, not exact.
function mmddyyToISO(s){
  const m = /^(\d{2})\/(\d{2})\/(\d{2})$/.exec(s || '');
  if(!m) return todayZuluISO();
  const [, mo, day, yr] = m;
  return '20' + yr + '-' + mo + '-' + day;
}
let _timeViewLoaded = false;
async function initTimeDiffAccordion(){
  if(_timeViewLoaded) return;
  _timeViewLoaded = true;
  const [origTz, destTz] = await Promise.all([
    LEG_ORIGIN_ICAO ? fetch('/airport-timezone/' + encodeURIComponent(LEG_ORIGIN_ICAO)).then(r=>r.ok?r.json():null).catch(()=>null) : null,
    LEG_DESTINATION_ICAO ? fetch('/airport-timezone/' + encodeURIComponent(LEG_DESTINATION_ICAO)).then(r=>r.ok?r.json():null).catch(()=>null) : null,
  ]);
  if(origTz && origTz.tz && LEG_SCHED_OUT){
    const [h, m] = LEG_SCHED_OUT.split(':').map(Number);
    const z = localToZuluParts(mmddyyToISO(LEG_DEP_DATE), h, m, origTz.tz);
    document.getElementById('td-orig-zulu').textContent = z.h + ':' + z.m + 'Z';
  }
  if(destTz && destTz.tz && LEG_SCHED_IN){
    const [h, m] = LEG_SCHED_IN.split(':').map(Number);
    const z = localToZuluParts(mmddyyToISO(LEG_ARR_DATE), h, m, destTz.tz);
    document.getElementById('td-dest-zulu').textContent = z.h + ':' + z.m + 'Z';
  }
}
function toggleStatRow(name){
  const row = document.getElementById('stat-' + name);
  const opening = !row.classList.contains('open');
  row.classList.toggle('open');
  if(opening && name === 'timediff') initTimeDiffAccordion();
}
async function toggleBookmark(doc, el){
  try {
    const r = await fetch('/fos/' + LEG_ID + '/bookmark', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({doc}),
    });
    const data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not update bookmark'); return; }
    const bookmarked = data.bookmarked_docs || [];
    document.querySelectorAll('.bookmark-icon[data-doc="' + doc.replace(/"/g, '\\"') + '"]').forEach(icon => {
      icon.classList.toggle('bookmarked', bookmarked.includes(doc));
    });
    const countEl = document.getElementById('ov-saved-count');
    if(countEl) countEl.textContent = bookmarked.length;
    // LEG_BOOKMARKED_DOCS is a page-load snapshot initSavedDocs() reads
    // from — without syncing it here, Saved Docs kept showing "No saved
    // documents yet" after bookmarking, since the array itself never
    // changed even though the icon/count on this page did. const only
    // blocks reassignment, not mutation, so update it in place.
    LEG_BOOKMARKED_DOCS.splice(0, LEG_BOOKMARKED_DOCS.length, ...bookmarked);
  } catch(e) { showToast('Request failed: ' + e); }
}
document.querySelectorAll('.bookmark-icon').forEach(icon => {
  if(LEG_BOOKMARKED_DOCS.includes(icon.dataset.doc)) icon.classList.add('bookmarked');
});
const DOC_CODE_TO_KIND = {
  'EFLIGHT PLAN': ['rls', 'eFlight Plan'], 'FI': ['fi', 'Flight Details – GMT'],
  'FIL': ['fil', 'Flight Details – Local'], 'WBD': ['wb', 'Weight & Balance Data'],
  'AL*': ['notams', 'NOTAMs'], 'FR': ['field_report', 'Field Reports'],
  'WX*': ['weather', 'Winds & Weather'],
  'LOADPLAN': ['loadplan', 'Loadsheet & Loadplan'],
  'CZR': ['cabin_zone', 'Cabin Zone Report'],
  'WB': ['wbr', 'Weight & Balance'],
};
// Admin stats — crew roster, activity, and per-document acknowledgement
// compliance. Admin-only; the entry point in Settings stays hidden for
// everyone else and every route behind it 403s independently, so this is
// a convenience, not the access control.
function _agoText(iso){
  if(!iso) return 'never';
  const then = new Date(iso), mins = Math.floor((Date.now() - then) / 60000);
  if(isNaN(mins)) return 'never';
  if(mins < 2) return 'just now';
  if(mins < 60) return mins + 'm ago';
  const h = Math.floor(mins / 60);
  if(h < 24) return h + 'h ago';
  const d = Math.floor(h / 24);
  return d < 30 ? (d + 'd ago') : then.toLocaleDateString();
}
function _adminSection(title){
  const wrap = document.createElement('div');
  wrap.style.cssText = 'margin:0 0 16px;';
  const bar = document.createElement('div');
  bar.className = 'section-bar';
  bar.textContent = title;
  wrap.appendChild(bar);
  const body = document.createElement('div');
  body.className = 'panel-card';
  body.style.cssText = 'margin-top:0;';
  wrap.appendChild(body);
  return {wrap, body};
}
async function initAdminView(){
  const body = document.getElementById('admin-body');
  showLoading(body);
  let data;
  try {
    const r = await fetch('/admin/stats');
    data = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (data.error || 'Failed to load') + '</p>'; return; }
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; return; }
  body.innerHTML = '';

  // --- Document compliance first: it's the reason acknowledgement exists,
  // and an outstanding count is the one thing worth acting on today.
  const docs = _adminSection('Document Acknowledgement');
  if(!data.documents.length){
    docs.body.innerHTML = '<p class="placeholder-note" style="padding:14px;">No documents published yet.</p>';
  }
  data.documents.forEach(d => {
    const row = document.createElement('div');
    row.className = 'doc-row lib-row';
    const left = document.createElement('div');
    const code = document.createElement('div'); code.className = 'code'; code.textContent = d.title;
    const desc = document.createElement('div'); desc.className = 'desc';
    const missing = d.user_count - d.acked_count;
    desc.textContent = [d.category, d.revision > 1 ? ('Rev ' + d.revision) : '',
                        missing ? (d.outstanding.join(', ') + ' outstanding') : 'everyone acknowledged']
                       .filter(Boolean).join(' · ');
    if(missing) desc.style.color = 'var(--red)';
    left.appendChild(code); left.appendChild(desc);
    const stats = document.createElement('div'); stats.className = 'lib-stats';
    const n = document.createElement('div');
    n.textContent = d.acked_count + '/' + d.user_count;
    n.style.cssText = 'font-weight:700;font-size:14px;color:' + (missing ? 'var(--red)' : 'var(--value)') + ';';
    stats.appendChild(n);
    row.appendChild(left); row.appendChild(stats);
    docs.body.appendChild(row);
  });
  body.appendChild(docs.wrap);

  // --- Crew roster
  const crew = _adminSection('Crew (' + data.user_count + ')');
  data.users.forEach(u => {
    const row = document.createElement('div');
    row.className = 'doc-row lib-row';
    const left = document.createElement('div');
    const code = document.createElement('div'); code.className = 'code';
    code.textContent = u.username + (u.is_admin ? '  ·  ADMIN' : '');
    const desc = document.createElement('div'); desc.className = 'desc';
    const bits = [
      u.legs + ' leg' + (u.legs === 1 ? '' : 's'),
      u.signings + ' signing' + (u.signings === 1 ? '' : 's'),
      u.trip_checkins + ' trip' + (u.trip_checkins === 1 ? '' : 's'),
    ];
    if(u.active_seq) bits.unshift('SEQ ' + u.active_seq);
    if(u.docs_outstanding > 0) bits.push(u.docs_outstanding + ' doc' + (u.docs_outstanding === 1 ? '' : 's') + ' outstanding');
    desc.textContent = bits.join(' · ');
    left.appendChild(code); left.appendChild(desc);
    const stats = document.createElement('div'); stats.className = 'lib-stats';
    const seen = document.createElement('div');
    seen.textContent = _agoText(u.last_seen);
    stats.appendChild(seen);
    row.appendChild(left); row.appendChild(stats);
    row.onclick = () => adminShowUser(u.id);
    crew.body.appendChild(row);
  });
  body.appendChild(crew.wrap);
}
async function adminShowUser(userId){
  const body = document.getElementById('admin-body');
  showLoading(body);
  let d;
  try {
    const r = await fetch('/admin/users/' + userId);
    d = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (d.error || 'Failed to load') + '</p>'; return; }
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; return; }
  body.innerHTML = '';
  body.appendChild(libraryBackLink('Back to Crew & Documents', initAdminView));

  const hdr = document.createElement('div');
  hdr.className = 'lib-total';
  hdr.textContent = [
    d.user.username + (d.user.is_admin ? ' (admin)' : ''),
    'last seen ' + _agoText(d.user.last_seen),
    d.user.active_seq ? ('SEQ ' + d.user.active_seq) : '',
    d.user.timezone, d.user.simbrief_user ? ('SimBrief ' + d.user.simbrief_user) : '',
  ].filter(Boolean).join(' · ');
  body.appendChild(hdr);

  const simple = (title, rows, empty) => {
    const s = _adminSection(title);
    if(!rows.length){
      s.body.innerHTML = '<p class="placeholder-note" style="padding:14px;">' + empty + '</p>';
    }
    rows.forEach(([main, sub, warn]) => {
      const row = document.createElement('div');
      row.className = 'doc-row';
      const left = document.createElement('div');
      const c = document.createElement('div'); c.className = 'code'; c.textContent = main;
      const s2 = document.createElement('div'); s2.className = 'desc'; s2.textContent = sub;
      if(warn) s2.style.color = 'var(--red)';
      left.appendChild(c); left.appendChild(s2);
      row.appendChild(left);
      s.body.appendChild(row);
    });
    body.appendChild(s.wrap);
  };

  simple('Documents', d.documents.map(x => [
    x.title + (x.revision > 1 ? ('  Rev ' + x.revision) : ''),
    x.acknowledged ? ('Acknowledged ' + new Date(x.at).toLocaleString()) : 'NOT acknowledged',
    !x.acknowledged,
  ]), 'No documents published.');

  simple('Recent Legs', d.legs.map(x => [
    (x.flight_number || '—') + ' ' + x.origin + '→' + x.destination,
    [x.seq ? ('SEQ ' + x.seq) : '', new Date(x.created_at).toLocaleString(),
     x.fit_for_duty ? 'FFD signed' : 'FFD not signed'].filter(Boolean).join(' · '),
    !x.fit_for_duty,
  ]), 'No legs generated.');

  simple('Trip Check-Ins', d.trip_checkins.map(x => [
    'SEQ ' + x.seq, x.signed_at ? new Date(x.signed_at).toLocaleString() : '', false,
  ]), 'No trip check-ins.');

  simple('Signing History', d.signings.map(x => [
    (x.flight_number || '—') + (x.dep_date ? ('  ' + x.dep_date) : ''),
    x.signed_at ? new Date(x.signed_at).toLocaleString() : '', false,
  ]), 'No signatures recorded.');
}
// Company Docs — instance-wide PDFs an admin publishes, which every pilot
// has to acknowledge. Distinct from Saved Docs (this leg's own bookmarked
// release pages) and from the release PDFs in All Commands: those come out
// of a SimBrief OFP, these are uploaded manuals/bulletins.
const IS_ADMIN = "$is_admin" === "1";
let _unackedDocs = parseInt("$unacked_docs", 10) || 0;
// Blocks the app until every company document is acknowledged. Keeps the
// old name because a dozen call sites already invoke it whenever the
// unacknowledged count could have moved.
//
// Two views are exempt, and only two: the Docs list and the PDF viewer.
// Locking those would leave no way to READ the documents or press
// Acknowledge, so the lock would have no exit at all.
//
// Messages is NOT exempt, and that is a decision rather than an oversight
// (asked and confirmed 2026-08-31). It is the tempting one to add, since a
// release-drift line is operational and the documents are paperwork — but
// the lock is meant to be a lock. Outstanding acknowledgements come first,
// and a message that has waited for them is still there afterwards.
const _DOC_LOCK_EXEMPT = ['doclocker', 'pdf'];

function paintDocAckBanner(){
  const el = document.getElementById('doc-lock');
  if(!el) return;
  const active = (document.querySelector('.view.active') || {}).id || '';
  const onExemptView = _DOC_LOCK_EXEMPT.some(v => active === v + '-view');
  if(_unackedDocs > 0 && !onExemptView){
    const n = _unackedDocs;
    document.getElementById('doc-lock-body').textContent =
      n + ' company document' + (n === 1 ? '' : 's') + ' need' + (n === 1 ? 's' : '') +
      ' your acknowledgement before you can use the app.';
    _positionDocLock();
    el.hidden = false;
  } else {
    el.hidden = true;
  }
}

// Same geometry as the loading overlay: between the header's measured
// bottom edge and the tab bar, so both stay visible and usable.
function _positionDocLock(){
  const el = document.getElementById('doc-lock');
  if(!el) return;
  const topbar = document.querySelector('.view.active .topbar');
  const tabbar = document.querySelector('.tabbar');
  el.style.top = Math.max(0, topbar ? topbar.getBoundingClientRect().bottom : 0) + 'px';
  el.style.bottom = (tabbar ? tabbar.getBoundingClientRect().height : 0) + 'px';
}

function _fmtDocSize(bytes){
  if(!bytes) return '';
  const mb = bytes / (1024 * 1024);
  return mb >= 1 ? (mb.toFixed(1) + ' MB') : (Math.max(1, Math.round(bytes / 1024)) + ' KB');
}
async function initDocLocker(){
  const body = document.getElementById('doclocker-body');
  showLoading(body);
  try {
    const r = await fetch('/docs/list');
    const data = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (data.error || 'Failed to load') + '</p>'; return; }
    _unackedDocs = data.unacknowledged || 0;
    paintDocAckBanner();
    body.innerHTML = '';
    if(!data.documents.length){
      body.innerHTML = '<p class="placeholder-note">No company documents published yet.</p>';
      return;
    }
    const card = document.createElement('div');
    card.className = 'panel-card';
    data.documents.forEach(doc => {
      const row = document.createElement('div');
      row.className = 'doc-row lib-row';
      const left = document.createElement('div');
      const code = document.createElement('div'); code.className = 'code'; code.textContent = doc.title;
      const desc = document.createElement('div'); desc.className = 'desc';
      const bits = [
        doc.category,
        doc.revision > 1 ? ('Rev ' + doc.revision) : '',
        _fmtDocSize(doc.size_bytes),
      ].filter(Boolean);
      desc.textContent = bits.join(' · ');
      left.appendChild(code); left.appendChild(desc);
      const stats = document.createElement('div'); stats.className = 'lib-stats';
      const status = document.createElement('div');
      if(doc.acknowledged){
        status.textContent = 'Acknowledged';
      } else {
        status.textContent = 'Needs acknowledgement';
        status.style.color = 'var(--red)';
        status.style.fontWeight = '600';
      }
      stats.appendChild(status);
      row.appendChild(left); row.appendChild(stats);
      row.onclick = () => viewCompanyDoc(doc.id);
      card.appendChild(row);
    });
    body.appendChild(card);
  } catch(e) { body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>'; }
}
let _currentCompanyDoc = null;
async function viewCompanyDoc(docId){
  showToast("Opening\u2026");
  let data;
  try {
    const r = await fetch('/docs/' + docId + '/pdf');
    data = await r.json();
    if(!r.ok){ showToast(data.error || 'Could not open that document'); return; }
  } catch(e) { showToast('Request failed: ' + e); return; }
  // Company documents are deliberately NOT tabbed. Tabs are for the handful
  // of small release PDFs a pilot compares against each other; a manual is
  // one big thing you read on its own, and holding several of them open
  // would keep that many multi-hundred-page documents in memory at once.
  // Opening one therefore stands alone and leaves any release tabs intact
  // underneath — going back to a release brings its strip straight back.
  _activePdfTab = null;
  renderPdfTabs();
  _currentCompanyDoc = data;
  showView('pdf');
  document.getElementById('pdf-view-title').textContent = data.title;
  // No FFD gate on a company doc — that one is about a specific flight's
  // release, not a manual.
  document.getElementById('pdf-ffd-banner').style.display = 'none';
  // Read-in-app only: no Download, Print or Share, and deliberately no blob
  // URL minted either, since that would leave a downloadable handle to it.
  _setPdfActions(false);
  paintCompanyDocAckBar();
  try {
    await renderPdfInline(b64ToBytes(data.pdf_b64));
  } catch(e) {
    document.getElementById('pdf-pages').innerHTML = '<p style="color:#fff;padding:20px;">Failed to render this PDF: ' + e + '</p>';
  }
}
function paintCompanyDocAckBar(){
  const bar = document.getElementById('pdf-ack-bar');
  const doc = _currentCompanyDoc;
  if(!doc){ bar.style.display = 'none'; return; }
  const txt = document.getElementById('pdf-ack-text');
  const btn = document.getElementById('pdf-ack-btn');
  bar.style.display = 'flex';
  if(doc.acknowledged){
    txt.textContent = 'Acknowledged' + (doc.revision > 1 ? (' · Rev ' + doc.revision) : '');
    txt.style.color = 'var(--label)';
    btn.style.display = 'none';
  } else {
    txt.textContent = 'You have not acknowledged this document yet.';
    txt.style.color = 'var(--red)';
    btn.style.display = '';
    btn.disabled = false;
    btn.onclick = () => acknowledgeCompanyDoc(doc.id);
  }
}
async function acknowledgeCompanyDoc(docId){
  const btn = document.getElementById('pdf-ack-btn');
  btn.disabled = true;
  try {
    const r = await fetch('/docs/' + docId + '/ack', {method: 'POST'});
    const data = await r.json();
    if(!r.ok){ btn.disabled = false; showToast(data.error || 'Could not acknowledge'); return; }
    if(_currentCompanyDoc && _currentCompanyDoc.id === docId) _currentCompanyDoc.acknowledged = true;
    _unackedDocs = data.unacknowledged || 0;
    paintDocAckBanner();
    paintCompanyDocAckBar();
    showToast('Acknowledged');
  } catch(e) { btn.disabled = false; showToast('Request failed: ' + e); }
}
function initSavedDocs(){
  const body = document.getElementById('saveddocs-body');
  const shown = LEG_BOOKMARKED_DOCS.filter(c => !DECS_HIDDEN_DOCS.includes(c));
  if(!shown.length){
    body.innerHTML = '<p class="placeholder-note">No saved documents yet. Bookmark one under All Commands to save it here.</p>';
    return;
  }
  body.innerHTML = '<div class="doc-list">' + shown.map(code => {
    const mapped = DOC_CODE_TO_KIND[code];
    const action = mapped ? `viewDoc('${mapped[0]}','${mapped[1].replace(/'/g, "\\'")}')` : `showToast('${code} has no PDF to view')`;
    return `<div class="doc-row" style="cursor:pointer;" onclick="${action}">
      <div><div class="code">${code}</div></div>
      <div class="actions"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/></svg></div>
    </div>`;
  }).join('') + '</div>';
}
function openOvAllCommands(){
  showView('allcommands');
}
let _ovPillsLoaded = false;
async function initOverviewPills(){
  if(_ovPillsLoaded || !LEG_SEQ) return;
  _ovPillsLoaded = true;
  const strip = document.getElementById('ov-pill-strip');
  try {
    const r = await fetch('/pbs/sequences/' + encodeURIComponent(LEG_SEQ));
    if(!r.ok) return;
    const seqData = await r.json();
    const position = LEG_POSITION || (seqData.positions && seqData.positions[0]) || '';
    // Whole pairing shares one carrier — prefer its IATA code, falling
    // back to ICAO when the bid pack's operator code isn't a real IATA
    // 2-letter (rare, but _IATA_TO_ICAO passes an unmapped code through
    // unchanged server-side).
    const flightPrefix = seqData.operator_iata || seqData.operator || '';
    for(const day of (seqData.duty_days || [])){
      const legs = day.legs || [];
      // ICAO-normalized match — see prefillSimbriefGen()'s identical fix
      // for why a raw origin/destination string compare silently orphans
      // a leg from its own pairing's pill strip once it's carried a
      // SimBrief-overwritten ICAO code.
      const idx = legs.findIndex(l => l.flight_number === LEG_FLIGHT_NUMBER && (l.origin_icao || l.origin) === LEG_ORIGIN_ICAO && (l.destination_icao || l.destination) === LEG_DESTINATION_ICAO);
      if(idx === -1) continue;
      legs.forEach((l, i) => {
        const pill = document.createElement('button');
        pill.className = 'leg-pill' + (i === idx ? ' selected' : '');
        pill.textContent = (l.flight_number ? (flightPrefix ? flightPrefix + ' ' : '') + l.flight_number : '—');
        if(i !== idx) pill.onclick = () => generatePairingLeg(seqData.seq, day.duty_day, i, position);
        strip.appendChild(pill);
      });
      break;
    }
  } catch(e) { /* best-effort — leave the strip empty */ }
}
async function prefileVatsim(){
  showToast('Fetching VATSIM prefile…');
  try {
    const r = await fetch('/fos/' + LEG_ID + '/prefile');
    const data = await r.json();
    if(!r.ok || !data.vatsim){ showToast(data.error || 'VATSIM prefile not available — generate a SimBrief OFP first'); return; }
    submitPrefileForm(data.vatsim.action, {raw: data.vatsim.raw, fuel_time: data.vatsim.fuel_time});
  } catch(e) { showToast('Request failed: ' + e); }
}
async function prefileIvao(){
  showToast('Fetching IVAO prefile…');
  try {
    const r = await fetch('/fos/' + LEG_ID + '/prefile');
    const data = await r.json();
    if(!r.ok || !data.ivao){ showToast(data.error || 'IVAO prefile not available — generate a SimBrief OFP first'); return; }
    submitPrefileForm(data.ivao.action, {flightPlan: data.ivao.flight_plan});
  } catch(e) { showToast('Request failed: ' + e); }
}
function submitPrefileForm(action, fields){
  const form = document.createElement('form');
  form.method = 'GET';
  form.action = action;
  form.target = '_blank';
  for(const [name, value] of Object.entries(fields)){
    const input = document.createElement('input');
    input.type = 'hidden'; input.name = name; input.value = value || '';
    form.appendChild(input);
  }
  document.body.appendChild(form);
  form.submit();
  form.remove();
}

// A disabled button that still looks enabled reads as broken. This owns
// both halves so they cannot drift apart.
let _sbgenPoll = 0;
function setSbgenBusy(busy){
  const btn = document.getElementById('sbgen-btn');
  if(!btn) return;
  btn.disabled = !!busy;
  btn.style.opacity = busy ? '0.5' : '';
  btn.style.cursor = busy ? 'not-allowed' : 'pointer';
  btn.textContent = busy ? 'Waiting for SimBrief\u2026' : 'Open in SimBrief Dispatch';
}

async function submitSimbriefGen(){
  const el = document.getElementById('sbgen-msg');
  const btn = document.getElementById('sbgen-btn');
  const user = document.getElementById('release-user').value.trim();
  const type = document.getElementById('sbgen-type').value.trim().toUpperCase();
  const orig = document.getElementById('sbgen-orig').value.trim().toUpperCase();
  const dest = document.getElementById('sbgen-dest').value.trim().toUpperCase();
  const route = document.getElementById('sbgen-route').value.replace(/\s+/g, ' ').trim().toUpperCase();
  const airline = document.getElementById('sbgen-airline').value.trim().toUpperCase();
  const fltnum = document.getElementById('sbgen-fltnum').value.trim();
  const isoDate = document.getElementById('sbgen-date').value;
  const date = isoDateToDDMMMYY(isoDate);
  const rawTime = document.getElementById('sbgen-time').value.trim(); // "HH:MM" local wall-clock
  const reg = document.getElementById('sbgen-reg').value.trim().toUpperCase();
  let depH = '', depM = '';
  if(rawTime){
    const [h, m] = rawTime.split(':').map(Number);
    // sched_out is always local wall-clock now — simbrief_ofp.py converts
    // SimBrief's zulu epoch fields to local before they ever reach the leg
    // schema (previously it left them as zulu, which this code used to
    // treat as a signal to skip conversion for an already-dispatched leg;
    // that's no longer correct now that the field itself is fixed).
    if(_origTzName && isoDate){
      const z = localToZuluParts(isoDate, h, m, _origTzName);
      depH = z.h; depM = z.m;
    } else {
      depH = String(h).padStart(2, '0'); depM = String(m).padStart(2, '0');
    }
  }

  if(!user){ el.textContent = 'Set your SimBrief username in Settings first.'; el.style.color = '#c0392b'; return; }
  if(!orig || !dest){ el.textContent = 'Origin and destination are required.'; el.style.color = '#c0392b'; return; }
  if(!type){ el.textContent = 'Enter the SimBrief aircraft type code first.'; el.style.color = '#c0392b'; return; }
  localStorage.setItem('fos_simbrief_user', user);
  localStorage.setItem('fos_simbrief_airframe', type);
  fetch('/settings/simbrief-user', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({simbrief_user: user})});

  // Everything not listed here (fuel, alternates, crew, output options...)
  // is set by the pilot on SimBrief's own dispatch page instead of
  // reimplemented as a control here — we only pre-fill what we actually
  // know from the pairing/leg data.
  const params = new URLSearchParams();
  const set = (k, v) => { if(v) params.set(k, v); };
  set('orig', orig); set('dest', dest); set('type', type); set('route', route);
  set('airline', airline); set('fltnum', fltnum); set('date', date); set('reg', reg);
  const pax = document.getElementById('sbgen-pax').value.replace(/[^0-9]/g, '');
  if(pax && LEG_ID) localStorage.setItem('fos_pax_' + LEG_ID, pax);
  set('pax', pax);
  set('altn', document.getElementById('sbgen-altn').value.trim().toUpperCase());
  set('fl', document.getElementById('sbgen-fl').value.trim().toUpperCase());
  set('civalue', document.getElementById('sbgen-ci').value.trim().toUpperCase());
  // One SimBrief flight per CCI leg: re-sending edits it instead of adding another.
  if(LEG_ID) set('static_id', 'CCI_' + LEG_ID);
  if(depH && depM){ set('deph', depH); set('depm', depM); }
  const url = 'https://dispatch.simbrief.com/options/custom?' + params.toString();

  // Must fire synchronously, before any await — Safari (and others) stop
  // treating this as user-initiated once you're a tick removed from the
  // actual click via an awaited fetch, and silently block it. We have
  // everything we need synchronously now (no signed request to fetch
  // first), so open straight to the real URL.
  //
  // A real <a target="_blank"> click, not window.open() — on a home-screen
  // installed iPad/iPhone PWA (standalone display mode, no browser chrome
  // to open a new tab in), window.open() routinely no-ops instead of
  // handing off to Safari. WebKit's standalone-mode webview does honor a
  // genuine anchor click with target="_blank" as an external-link intent
  // the way window.open() isn't reliably treated as. This degrades to an
  // ordinary new tab everywhere else window.open() already worked.
  const link = document.createElement('a');
  link.href = url;
  link.target = '_blank';
  link.rel = 'noopener';
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);

  setSbgenBusy(true);
  const myPoll = ++_sbgenPoll;
  el.textContent = 'Complete the flight plan on SimBrief’s dispatch page — this tab will pick it up automatically once you’re done.';
  el.style.color = '';

  // No signed request means no deterministic ofp_id to poll for, and no
  // window handle to watch for .closed (an <a> click doesn't hand one
  // back the way window.open() did) — so snapshot the account's current
  // OFP generation timestamp and poll straight away for it to change,
  // rather than waiting on any "they came back" signal at all.
  let beforeTs = '';
  try {
    const r = await fetch('/simbrief-api/generated-at?user=' + encodeURIComponent(user));
    beforeTs = (await r.json()).time_generated || '';
  } catch(e) { /* best-effort */ }

  pollSimbriefReady(user, beforeTs, el, btn, 0, myPoll);
}

async function pollSimbriefReady(user, beforeTs, el, btn, attempt, poll){
  // A poll from an earlier attempt must not re-disable, re-enable, or
  // write over the message for the current one.
  if(poll !== _sbgenPoll) return;
  // Polling starts the moment the SimBrief tab opens now (no "tab closed"
  // signal to wait on — see submitSimbriefGen), so this has to cover
  // however long someone takes filling out fuel/alternates/etc. on
  // SimBrief's own page, not just a quick confirm. ~15 minutes at 5s.
  if(attempt > 180){
    el.textContent = 'No new flight plan detected — if you generated one, try Load from SimBrief manually.';
    el.style.color = '#c0392b';
    setSbgenBusy(false);
    return;
  }
  let ts = '';
  try {
    const r = await fetch('/simbrief-api/generated-at?user=' + encodeURIComponent(user));
    ts = (await r.json()).time_generated || '';
  } catch(e) { /* keep polling */ }

  if(ts && ts !== beforeTs){
    el.textContent = 'Flight plan ready — loading it…';
    el.style.color = 'var(--blue-dark)';
    try {
      const r2 = await fetch('/generate', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({simbrief_user: user, carry_gates_from: LEG_ID})});
      const data2 = await r2.json();
      if(!r2.ok){ el.textContent = data2.error || 'Generated, but could not load it into FOS'; el.style.color = '#c0392b'; setSbgenBusy(false); return; }
      // Unique URL every time: when the plan lands on this same leg, Safari
      // can otherwise treat the navigation as a no-op and leave the page
      // sitting on "loading it…".
      const target = data2.fos_url + '?view=confirm&t=' + Date.now();
      window.location.replace(target);
      setTimeout(() => { if(!location.href.includes(target)) location.href = target; }, 3000);
    } catch(e) {
      el.textContent = 'Generated, but loading it failed: ' + e;
      el.style.color = '#c0392b';
      setSbgenBusy(false);
    }
    return;
  }
  setTimeout(() => pollSimbriefReady(user, beforeTs, el, btn, attempt + 1, poll), 5000);
}

let _weatherLoaded = false;
async function loadWeather(){
  const body = document.getElementById('weather-body');
  const userId = document.getElementById('release-user').value.trim();
  if(!userId){
    body.innerHTML = '<p class="placeholder-note">Send this flight to SimBrief first to get a username on file.</p>';
    return;
  }
  showLoading(body);
  try {
    const r = await fetch('/fos/' + LEG_ID + '/weather', {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify({user_id:userId})});
    const data = await r.json();
    if(!r.ok){ body.innerHTML = '<p class="placeholder-note">' + (data.error || 'Failed to load weather') + '</p>'; return; }
    _weatherLoaded = true;
    renderWeather(data);
  } catch(e) {
    body.innerHTML = '<p class="placeholder-note">Request failed: ' + e + '</p>';
  }
}
function renderWeather(stations){
  const body = document.getElementById('weather-body');
  body.innerHTML = '';
  const refresh = document.createElement('a');
  refresh.href = '#';
  refresh.textContent = 'Refresh';
  refresh.style.cssText = 'display:block;padding:8px 14px;font-size:12px;color:var(--blue-dark);text-decoration:none;background:var(--card);border-bottom:1px solid var(--border);';
  refresh.onclick = (e) => { e.preventDefault(); loadWeather(); };
  body.appendChild(refresh);
  if(!stations.length){
    const note = document.createElement('p');
    note.className = 'placeholder-note';
    note.textContent = 'No weather data on the current OFP.';
    body.appendChild(note);
    return;
  }
  const roleLabel = {origin: 'Origin', destination: 'Destination', alternate: 'Alternate'};
  const catColor = {VFR: '#2fa355', MVFR: '#1c63b7', IFR: '#e0393e', LIFR: '#8e2de2'};
  stations.forEach(s => {
    const card = document.createElement('div');
    card.style.cssText = 'padding:11px 14px;border-bottom:1px solid var(--border);background:var(--card);';
    const header = document.createElement('div');
    header.style.cssText = 'display:flex;align-items:center;justify-content:space-between;margin-bottom:6px;';
    const title = document.createElement('div');
    title.style.cssText = 'font-weight:700;font-size:13px;';
    title.textContent = (roleLabel[s.role] || s.role) + ' — ' + s.icao + (s.name ? ' (' + s.name + ')' : '');
    header.appendChild(title);
    if(s.category){
      const badge = document.createElement('span');
      badge.textContent = s.category;
      badge.style.cssText = 'font-size:10.5px;font-weight:700;color:#fff;padding:2px 7px;border-radius:10px;background:' + (catColor[s.category] || 'var(--label)') + ';flex:0 0 auto;';
      header.appendChild(badge);
    }
    card.appendChild(header);
    if(s.visibility || s.ceiling){
      const meta = document.createElement('div');
      meta.style.cssText = 'font-size:11.5px;color:var(--label);margin-bottom:6px;';
      const bits = [];
      if(s.visibility) bits.push('Vis ' + (s.visibility >= 9999 ? '10+SM' : s.visibility + 'm'));
      if(s.ceiling && s.ceiling < 9999) bits.push('Ceiling ' + s.ceiling + 'ft');
      meta.textContent = bits.join(' · ');
      if(bits.length) card.appendChild(meta);
    }
    if(s.metar){
      const m = document.createElement('div');
      m.style.cssText = 'font-family:var(--mono);font-size:11.5px;white-space:pre-wrap;color:var(--value);margin-bottom:6px;';
      m.textContent = s.metar;
      card.appendChild(m);
    }
    if(s.taf){
      const t = document.createElement('div');
      t.style.cssText = 'font-family:var(--mono);font-size:11.5px;white-space:pre-wrap;color:var(--label);';
      t.textContent = s.taf;
      card.appendChild(t);
    }
    body.appendChild(card);
  });
}

(function(){
  const params = new URLSearchParams(window.location.search);
  const view = params.get('view') || "$default_view";
  paintDocAckBanner();
  paintMessageBadge(parseInt("$unacked_messages", 10) || 0);
  if(!LEG_ID){
    // /schedule — the leg-independent root. Nothing here is scoped to a
    // real leg, so there's no Overview to default to and no per-leg sync
    // to start. Still honor an explicit ?view= (e.g. the global settings
    // gear links here as /schedule?view=settings) — only default to
    // Schedule itself when nothing was asked for.
    showView(view || 'pairing');
    const scheduleTab = params.get('tab');
    if((view === 'pairing' || !view) && scheduleTab === 'network'){
      document.addEventListener('DOMContentLoaded', () => showScheduleTab('network'), {once:true});
    }
    if((view === 'pairing' || !view) && ['mytrip','library','layers'].includes(scheduleTab)){
      showScheduleTab(scheduleTab);
    }
    return;
  }
  // Any view that actually exists, rather than a hand-kept list. Home's tab
  // bar sends leg-scoped tabs here as /fos/<id>?view=<tab>, and 'messages'
  // was never added to the old list — so tapping Messages on Home silently
  // landed on Overview instead, which read as the release messages not
  // working at all.
  if(view === 'motlog') showMotLog();
  else if(view && view !== 'overview' && document.getElementById(view + '-view')) showView(view);
  else initOverviewPills();
  paintReleaseState();
  // Reopen whatever documents were open last time, or seed from Saved Docs.
  // Deliberately not awaited: it does a fetch, and nothing else on this page
  // should wait on it.
  restorePdfTabs();
  // Repaint the AeroAPI panel from what is already on the leg. This is the
  // half of "no second API call" the server cannot do on its own: the
  // gates survive a regenerate via carry_gates_from, but without this the
  // panel came back blank and the obvious next move was to run the lookup
  // again.
  if(AERO_SUGGESTION) paintAeroSuggestion(AERO_SUGGESTION, "Gates applied to this flight.");
  showDateSlipModalIfPending();
  startAutoSync();
})();
</script>
</body>
</html>"""


# HI117 flight log uses existing ownership, CSRF and OOOI correction workflows.
from flight_log import register as register_flight_log
register_flight_log(app, db, Leg, _history_oooi,
    lambda station: (_AIRPORT_TZ.get(_airport_icao(station)) or {}).get("tz"))


if __name__ == "__main__":
    app.run(debug=os.environ.get("FOS_ENV") == "development", port=5000)
