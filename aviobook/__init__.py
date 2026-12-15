"""Aviobook: its own front end at /avio, on MobileCCI's accounts, database
and legs. MobileCCI's own pages are untouched by anything here.

render.py is the original Aviobook OFP renderer (Aviobook.py from the Avio
repo), carried over unchanged apart from where it is served from.
"""
import importlib
import logging
import re
from datetime import datetime, timedelta, timezone

import base64
import io
from datetime import date

from flask import (Blueprint, Response, abort, g, jsonify, redirect,
                   render_template, request, send_file, url_for)
from flask_login import current_user, login_user, logout_user

from fos_pages import operator_name
from security import safe_login_destination

from . import views

LOG = logging.getLogger("aviobook")

# Endpoints reachable without a session. server.py merges these into its
# own public set so its login gate lets them through.
# Aviobook issues one release layout: the JetPlan dispatch release with the
# TLR takeoff and landing report, whatever the operator or the pilot's
# MobileCCI setting would pick.
RELEASE_CHOICE = ("jetplan", "TLR")

PUBLIC_ENDPOINTS = {"aviobook.login", "aviobook.register_account", "aviobook.static",
                    "aviobook.manifest"}

_renderer = None


def _render():
    # Imported on first use: a broken renderer then fails one request
    # instead of taking every MobileCCI worker down with it at boot.
    global _renderer
    if _renderer is None:
        _renderer = importlib.import_module("aviobook.render")
    return _renderer


def _home_button(html, href):
    """Overlay a Home control on a rendered OFP page (from the Avio server)."""
    css = (
        "<style>"
        ":root{--home-btn-w:104px;}"
        ".top-bar-inner,.top-bar-row2,.tab-bar{padding-right:"
        "calc(var(--home-btn-w) + 16px) !important;}"
        "#av-home{position:fixed;top:calc(12px + env(safe-area-inset-top,0px));"
        "right:16px;z-index:10000;background:#1a6a9a;color:#fff;border-radius:6px;"
        "padding:9px 14px;font-weight:700;font-size:12px;letter-spacing:.5px;"
        "text-transform:uppercase;text-decoration:none;display:inline-flex;"
        "align-items:center;gap:6px;font-family:-apple-system,BlinkMacSystemFont,"
        "'SF Pro Text',Arial,sans-serif;box-shadow:0 2px 10px rgba(0,0,0,.35);}"
        "#av-home:active{background:#155a83;}"
        "@media (max-width:820px){:root{--home-btn-w:52px;}"
        "#av-home{padding:9px 11px;}#av-home .lbl{display:none;}}"
        "</style>"
    )
    btn = (
        f'<a id="av-home" href="{href}" aria-label="Home">'
        '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">'
        '<path d="M3.5 10.5 12 3.5l8.5 7"/><path d="M5.5 9.5V20h13V9.5"/>'
        '<path d="M9.75 20v-5.5h4.5V20"/></svg>'
        '<span class="lbl">Home</span></a>'
    )
    html = html.replace("href='/manifest.json'", "href='/avio/manifest.json'", 1)
    html = html.replace("black-translucent", "default")
    # The renderer's back chevron points at the Avio launcher, which was "/"
    # on its own server; here "/" is MobileCCI.
    html = html.replace("<a href='/' ", f"<a href='{href}' ")
    html = html.replace("</head>", css + "</head>", 1) if "</head>" in html else css + html
    return html.replace("</body>", btn + "</body>", 1) if "</body>" in html else html + btn


def _norm_flight(value):
    return str(value or "").strip().lstrip("0") or "0"


# MobileCCI's bookmark codes for packet documents.
_BOOKMARK_KINDS = {"EFLIGHT PLAN": "rls", "WBD": "wb", "FI": "fi", "FIL": "fil",
                   "WX*": "weather", "AL*": "notams", "LOADPLAN": "loadplan",
                   "FR": "field_report", "CZR": "cabin_zone", "WB": "wbr"}


def _leg_sort_key(rec):
    try:
        day = datetime.strptime(rec.get("dep_date") or "", "%m/%d/%y").date()
    except ValueError:
        day = date.max
    return (day, rec.get("pairing_sched_out") or rec.get("sched_out") or "")


def _minutes(clock):
    try:
        h, m = str(clock).split(":")[:2]
        return int(h) * 60 + int(m)
    except (TypeError, ValueError):
        return None


def register(app, db, User, Leg, AvioFlight, airport_icao, archive_rows, generate_release,
             sequences=lambda: [], summarize=lambda s: {}):
    from models import Message, ReleaseCache
    bp = Blueprint("aviobook", __name__, url_prefix="/avio",
                   template_folder="templates", static_folder="static")
    bp.add_app_template_filter(views.colon, "colon")
    bp.add_app_template_filter(operator_name, "opr_name")

    # --- auth: MobileCCI's accounts, Aviobook's own screens --------------

    @bp.route("/login", methods=["GET", "POST"])
    def login():
        if current_user.is_authenticated:
            return redirect(url_for("aviobook.index"))
        error = username = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            user = User.query.filter_by(username=username).first()
            if user and user.check_password(password):
                login_user(user, remember=True)
                dest = safe_login_destination(request.args.get("next"))
                return redirect(dest if dest.startswith("/avio") else url_for("aviobook.index"))
            error = "That username and password don't match."
        return render_template("aviobook/auth.html", register=False, error=error, username=username)

    @bp.route("/register", methods=["GET", "POST"])
    def register_account():
        if current_user.is_authenticated:
            return redirect(url_for("aviobook.index"))
        error = username = None
        if request.method == "POST":
            username = (request.form.get("username") or "").strip()
            password = request.form.get("password") or ""
            if len(username) < 3:
                error = "Username must be at least 3 characters."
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
                return redirect(url_for("aviobook.index"))
        return render_template("aviobook/auth.html", register=True, error=error, username=username)

    @bp.route("/logout", methods=["POST"])
    def logout():
        logout_user()
        return redirect(url_for("aviobook.login"))

    @bp.route("/manifest.json")
    def manifest():
        return bp.send_static_file("manifest.json")

    # --- launcher ---------------------------------------------------------

    def _current_flight_id():
        row = (AvioFlight.query.filter_by(user_id=current_user.id)
               .order_by(AvioFlight.opened_at.desc()).first())
        return row.id if row else None

    # --- shared screen context ---------------------------------------------

    def _leg_row(leg_id):
        row = Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()
        if not row:
            abort(404)
        return row

    def _ofp_for(leg_id):
        return (AvioFlight.query.filter_by(user_id=current_user.id, leg_id=leg_id)
                .order_by(AvioFlight.opened_at.desc()).first())

    def _view(row, flight=None):
        rec = {**(row.data or {}), "id": row.id}
        cache = ReleaseCache.query.filter_by(leg_id=row.id).first()
        return views.leg_view(rec, airport_icao, (flight.ofp if flight else None) or {},
                              views.release_view(cache, RELEASE_CHOICE))

    def _screen(template, module, leg=None, **context):
        unread = Message.query.filter_by(user_id=current_user.id, acknowledged_at=None).count()
        nav_leg = leg["id"] if leg else current_user.current_leg_id
        if nav_leg and not Leg.query.filter_by(id=nav_leg, user_id=current_user.id).first():
            nav_leg = None
        return render_template(f"aviobook/{template}.html", module=module, leg=leg,
                               nav_leg=nav_leg, unread=unread, **context)

    def _make_current(row):
        if current_user.current_leg_id != row.id:
            current_user.current_leg_id = row.id
            db.session.commit()

    # --- flights ----------------------------------------------------------

    def _trip_days(seq, recs, rows, ofps):
        """Every duty day of the active pairing, built legs and not-yet-built ones,
        with ground time between legs and the overnight between days."""
        import pbs_parser
        built, loose = {}, []
        for rec in recs:
            if rec.get("pbs_duty_day"):
                built[(int(rec["pbs_duty_day"]), int(rec.get("pbs_leg_index") or 0))] = rec
            else:
                loose.append(rec)
        start = None
        for fmt in ("%Y-%m-%d", "%m/%d/%y"):
            try:
                start = datetime.strptime(seq.get("start_date") or "", fmt).date()
                break
            except ValueError:
                pass
        prefix = next((views.airline_icao(r) for r in recs if views.airline_icao(r)), "")
        hhmm = lambda v: f"{str(v)[:2]}:{str(v)[2:4]}" if v and len(str(v)) >= 4 and ":" not in str(v) else (v or "")
        out, active_at, prev = [], None, None
        duty_days = seq.get("duty_days") or []
        for n, day in enumerate(duty_days):
            try:
                cal = list(pbs_parser.duty_leg_calendar_days(day))
            except Exception:
                cal = []
            when = None
            if start and cal:
                when = start + timedelta(days=cal[0][0] - 1)
            legs = []
            for i, pl in enumerate(day.get("legs") or []):
                rec = built.get((day["duty_day"], i))
                if rec is None and loose and airport_icao(loose[0].get("origin") or "") == airport_icao(pl.get("origin") or ""):
                    rec = loose.pop(0)
                if rec is not None:
                    leg = _view(rows[rec["id"]], ofps.get(rec["id"]))
                    if when is None and leg["dep_date"]:
                        try:
                            when = datetime.strptime(leg["dep_date"], "%m/%d/%y").date()
                        except ValueError:
                            pass
                else:
                    leg = views.leg_view({
                        "seq": seq.get("seq"), "airline_icao": prefix,
                        "flight_number": pl.get("flight_number") or pl.get("flight") or "",
                        "origin": pl.get("origin"), "destination": pl.get("destination"),
                        "pairing_sched_out": hhmm(pl.get("dep_local")), "pairing_sched_in": hhmm(pl.get("arr_local")),
                        "fleet_type": pl.get("equipment") or "", "flight_time": pl.get("block") or "",
                    }, airport_icao)
                    leg["unbuilt"] = True
                if legs:
                    a = _minutes(legs[-1]["eta"] or legs[-1]["sta"])
                    b = _minutes(leg["etd"] or leg["std"])
                    if a is not None and b is not None:
                        g_ = (b - a) % 1440
                        leg["turn"] = f"{g_ // 60}:{g_ % 60:02d}"
                if leg.get("id") and leg["id"] == current_user.current_leg_id:
                    active_at = n
                legs.append(leg)
            label = f"DAY {n + 1}"
            if when:
                label += " · " + when.strftime("%a %d %b").upper()
            rest = hhmm(day.get("hotel_rest"))
            out.append({"label": label, "legs": legs, "report": hhmm(day.get("report")), "date": when,
                        "release": hhmm(day.get("release")),
                        "overnight": (legs[-1]["destination_iata"] or legs[-1]["destination"]) if legs and n < len(duty_days) - 1 else "",
                        "rest": rest})
        for rec in loose:  # built legs the pairing no longer lists
            if out:
                out[-1]["legs"].append(_view(rows[rec["id"]], ofps.get(rec["id"])))
        if active_at is None:
            active_at = next((n for n, d in enumerate(out) if any(l.get("id") for l in d["legs"])), 0)
        for n, d in enumerate(out):
            d["future"] = n > active_at
            d["active"] = n == active_at
        return out

    @bp.route("/")
    def index():
        flights = [f for f in AvioFlight.query.filter(AvioFlight.user_id == current_user.id, AvioFlight.leg_id.isnot(None))
                   .order_by(AvioFlight.created_at.desc()).limit(40).all() if (f.ofp or {}).get("standalone")]
        rows = {r.id: r for r in Leg.query.filter_by(user_id=current_user.id).all()}
        active = current_user.active_seq
        seq = next((item for item in sequences() if item.get("seq") == active), None) if active else None
        recs = sorted(
            (r for r in archive_rows() if seq and r.get("seq") == active),
            key=_leg_sort_key,
        )
        ofps = {f.leg_id: f for f in AvioFlight.query.filter(
            AvioFlight.user_id == current_user.id, AvioFlight.leg_id.isnot(None)).all()}
        cur_id = current_user.current_leg_id
        days = _trip_days(seq, recs, rows, ofps) if seq else []
        current = rows.get(cur_id) if cur_id in {rec["id"] for rec in recs} else None
        header = _view(current, ofps.get(current.id)) if current else next(
            (leg for day in days for leg in day["legs"] if leg.get("id")), None
        )
        summary = summarize(seq) if seq else {}
        trip = {"seq": active, "base": summary.get("origin") or "", "report": summary.get("report") or ""} if seq else None
        return _screen("flights", "flights", leg=header, days=days, trip=trip,
                       current_leg=current_user.current_leg_id, flights=flights,
                       current_flight_id=_current_flight_id(),
                       simbrief_user=current_user.default_simbrief_user or "")

    @bp.route("/leg/<int:leg_id>")
    def preflight(leg_id):
        row = _leg_row(leg_id)
        _make_current(row)
        flight = _ofp_for(leg_id)
        data = (flight.ofp if flight else None) or {}
        leg = _view(row, flight)
        widgets = views.pilot_widgets(current_user.avio_widgets)
        return _screen("preflight", "flights", leg=leg, has_ofp=bool(data), brief_folder=_brief_folder(leg),
                       duty=_duty_for(leg_id) if "duty" in widgets else None,
                       has_wx=True, has_notams=bool(data.get("notams_html")),
                       widgets=widgets, catalogue=views.WIDGETS)

    def _duty_for(leg_id):
        """Part 117 duty clock for the duty day holding this leg, or None."""
        try:
            active = current_user.active_seq
            seq = next((item for item in sequences() if item.get("seq") == active), None) if active else None
            if not seq:
                return None
            recs = sorted((r for r in archive_rows() if r.get("seq") == active), key=_leg_sort_key)
            if not any(r.get("id") == leg_id for r in recs):
                return None
            rows = {r.id: r for r in Leg.query.filter_by(user_id=current_user.id).all()}
            ofps = {f.leg_id: f for f in AvioFlight.query.filter(
                AvioFlight.user_id == current_user.id, AvioFlight.leg_id.isnot(None)).all()}
            for d in _trip_days(seq, recs, rows, ofps):
                if any(l.get("id") == leg_id for l in d["legs"]):
                    first, last = d["legs"][0], d["legs"][-1]
                    when = d.get("date")
                    if when is None:
                        when = datetime.strptime(first.get("dep_date") or "", "%m/%d/%y").date() if first.get("dep_date") else None
                    return views.duty_clock(when, d.get("report"), first.get("origin_icao"), len(d["legs"]),
                                            d.get("release"), last.get("destination_icao"))
        except Exception:
            logging.getLogger(__name__).exception("duty clock")
        return None

    @bp.post("/widgets")
    def save_widgets():
        """The pilot's optional Preflight widgets, kept on their profile."""
        keys = (request.get_json(silent=True) or {}).get("widgets") or []
        current_user.avio_widgets = ["_v2"] + [k for k in dict.fromkeys(keys) if k in views.WIDGETS]
        db.session.commit()
        return jsonify(widgets=current_user.avio_widgets[1:])

    @bp.get("/datis/<icao>")
    def datis(icao):
        return jsonify(icao=icao.upper(), atis=views.datis(icao))

    @bp.route("/leg/<int:leg_id>/oooi")
    def oooi(leg_id):
        row = _leg_row(leg_id)
        _make_current(row)
        return _screen("oooi", "flights", leg=_view(row, _ofp_for(leg_id)))

    # --- OFP --------------------------------------------------------------

    def _ofp_screen(leg_id, section, template, **context):
        row = _leg_row(leg_id)
        _make_current(row)
        flight = _ofp_for(leg_id)
        leg = _view(row, flight)
        ofp = (flight.ofp if flight else None) or {}
        if not ofp and section not in ("packet", "journey"):
            template = "ofp_none"
        if template == "ofp_none":
            context["sb"] = views.simbrief_prefill(row.data, airport_icao, current_user.default_simbrief_user or "")
        if template == "ofp_navlog":
            context["navlog"] = views.navlog_progress(ofp, leg["atot"])
            context["plan_key"] = views.navlog_plan_key(ofp)
            context["checks"] = views.navlog_validations(ofp, context["navlog"], leg.get("sta"))
            context["alternates"] = [st["icao"] for st in views.flight_stations(ofp) if st.get("role") in ("ALTN", "ERA")]
        if template == "ofp_fuel":
            context["reference"] = views.preflight_reference(ofp, leg)
            if leg.get("release"):
                # Internally generated release: label rows the way that release prints them.
                context["fuel"] = views.jetplan_fuel_rows(ofp)
                context["weights"] = views.jetplan_weight_rows(ofp)
            context["fuel"] = views.add_revised(context.get("fuel") or views.fuel_rows(ofp), ofp, "fuel")
            context["weights"] = views.add_revised(context.get("weights") or views.weight_rows(ofp), ofp, "weights")
        return _screen(template, "ofp", leg=leg, ofp=ofp, section=section,
                       flight_id=flight.id if flight else None, **context)

    @bp.route("/leg/<int:leg_id>/ofp")
    def ofp(leg_id):
        flight = _ofp_for(leg_id)
        data = (flight.ofp if flight else None) or {}
        return _ofp_screen(leg_id, "fuel", "ofp_fuel",
                           fuel=views.fuel_rows(data), weights=views.weight_rows(data))

    @bp.route("/leg/<int:leg_id>/journey")
    def journey(leg_id):
        return _ofp_screen(leg_id, "journey", "ofp_journey")

    @bp.route("/leg/<int:leg_id>/navlog")
    def navlog(leg_id):
        return _ofp_screen(leg_id, "navlog", "ofp_navlog")

    @bp.post("/leg/<int:leg_id>/gates/suggest")
    def gate_suggest(leg_id):
        """MobileCCI's AeroAPI gate lookup for this leg, with the pilot's saved key.
        PFT legs look at Frontier (F9/FFT) flights; others at American's."""
        import aeroapi
        row = _leg_row(leg_id)
        key = (getattr(current_user, "aeroapi_key", None) or "").strip()
        if not key:
            return jsonify(error="Add your FlightAware AeroAPI key in MobileCCI Settings."), 400
        rec = row.data or {}
        sb = views.simbrief_prefill(rec, airport_icao)
        flight = _ofp_for(leg_id)
        ofp = (flight.ofp if flight else None) or {}
        airports = ofp.get("airports") or {}
        orig = (airports.get("origin") or {}).get("icao") or sb["orig"]
        dest = (airports.get("destination") or {}).get("icao") or sb["dest"]
        try:
            result = aeroapi.get_suggestions(key, orig, dest, sb["type"] or "", sb["airline"] or "")
        except aeroapi.AeroApiError as e:
            return jsonify(error=str(e)), 502
        return jsonify({**result, "orig": orig, "dest": dest})

    @bp.post("/leg/<int:leg_id>/gates")
    def save_gates(leg_id):
        """Saved through MobileCCI's own gate endpoint, so both apps show the same gates."""
        _leg_row(leg_id)
        return app.view_functions["set_gates"](leg_id)

    @bp.post("/leg/<int:leg_id>/ofp/revised")
    def save_revised(leg_id):
        """RVSD ramp fuel / ZFW / payload: the new baseline for this OFP."""
        _leg_row(leg_id)
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error="Reload and try again."), 400
        flight = (AvioFlight.query.filter_by(user_id=current_user.id, leg_id=leg_id)
                  .order_by(AvioFlight.opened_at.desc()).with_for_update().first())
        if not flight:
            abort(404)
        data = dict(flight.ofp or {})
        rev = dict(data.get("revised") or {})
        for key in ("ramp", "zfw", "payload"):
            if key not in body:
                continue
            v = body[key]
            if v is None or v == "":
                rev.pop(key, None)
                continue
            if type(v) not in (int, float) or v != v or not 0 <= v <= 9999999:
                return jsonify(error="Enter weights as numbers in the displayed units."), 400
            rev[key] = int(round(v))
            if key == "zfw":
                rev.pop("payload", None)
            elif key == "payload":
                rev.pop("zfw", None)
        data["revised"] = rev
        flight.ofp = data
        db.session.commit()
        return jsonify(ok=True, revised=rev)

    @bp.post("/leg/<int:leg_id>/navlog/<int:fix_index>")
    def save_navlog_fix(leg_id, fix_index):
        _leg_row(leg_id)
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or type(body.get("flight_id")) is not int:
            return jsonify(error="Reload the navlog and try again."), 400
        flight = (AvioFlight.query.filter_by(user_id=current_user.id, leg_id=leg_id)
                  .order_by(AvioFlight.opened_at.desc()).with_for_update().first())
        if not flight or flight.id != body["flight_id"]:
            return jsonify(error="The OFP changed. Reload the navlog before editing."), 409
        data = dict(flight.ofp or {})
        rows = views.navlog_rows(data)
        if not 0 <= fix_index < len(rows) or rows[fix_index].get("fir"):
            abort(404)
        if body.get("plan") != views.navlog_plan_key(data):
            return jsonify(error="The OFP changed. Reload the navlog before editing."), 409
        fuel, fl = body.get("fuel"), body.get("fl")
        utc, next_utc = body.get("utc", ""), body.get("next_utc", "")
        isnum = lambda v: type(v) in (int, float) and v == v
        if fuel is not None and (not isnum(fuel) or not 0 <= fuel <= 9999999):
            return jsonify(error="Enter fuel as a number in the displayed units."), 400
        if fl is not None and (not isnum(fl) or not 0 <= fl <= 600):
            return jsonify(error="Enter a flight level from 0 to 600."), 400
        fuel = int(fuel) if isnum(fuel) and float(fuel).is_integer() else fuel
        fl = int(fl) if isnum(fl) and float(fl).is_integer() else fl
        for value in (utc, next_utc):
            if not isinstance(value, str) or (value and not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", value)):
                return jsonify(error="Enter waypoint times in UTC (HH:MM)."), 400
        if next_utc and not any(not row.get("fir") for row in rows[fix_index + 1:]):
            return jsonify(error="This is the final waypoint."), 400

        entries = dict(data.get("navlog_actuals") or {})
        key = str(fix_index)
        if fuel is None and fl is None and not utc and not next_utc:
            entries.pop(key, None)
        else:
            entries[key] = {"fuel": fuel, "utc": utc, "fl": fl, "next_utc": next_utc}
        flight.ofp = {**data, "navlog_actuals": entries}
        db.session.commit()
        return jsonify(ok=True)

    @bp.route("/leg/<int:leg_id>/packet")
    @bp.route("/leg/<int:leg_id>/packet/<doc>")
    def packet(leg_id, doc=None):
        # The release lives under Briefing > Flightbox attachments; old links land there.
        return redirect(url_for("aviobook.briefing", leg_id=leg_id, tab="flightbox", open=doc) if doc
                        else url_for("aviobook.briefing", leg_id=leg_id, tab="flightbox"))

    @bp.route("/leg/<int:leg_id>/doc/<kind>")
    def document(leg_id, kind):
        """A packet document, inline for the viewer. Exporting stays on
        MobileCCI's download route, which needs Fit for Duty."""
        _leg_row(leg_id)
        field = views.PACKET_FIELDS.get(kind)
        cache = ReleaseCache.query.filter_by(leg_id=leg_id).first()
        if not field or not views.release_view(cache, RELEASE_CHOICE):
            abort(404)
        if kind == "cabin_zone" and not any(d["kind"] == kind for d in views.release_view(cache, RELEASE_CHOICE)["docs"]):
            abort(404)
        encoded = (cache.payload or {}).get(field)
        if not encoded:
            abort(404)
        response = send_file(io.BytesIO(base64.b64decode(encoded)), mimetype="application/pdf")
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Disposition"] = f'inline; filename="{kind}.pdf"'
        return response

    # --- briefing ---------------------------------------------------------

    # --- airports ---------------------------------------------------------

    @bp.route("/airports")
    def airports_home():
        leg_id = current_user.current_leg_id
        if leg_id and Leg.query.filter_by(id=leg_id, user_id=current_user.id).first():
            return redirect(url_for("aviobook.airports", leg_id=leg_id, **request.args))
        return _airports_screen(None, [], None, "info")

    @bp.route("/leg/<int:leg_id>/airports")
    @bp.route("/leg/<int:leg_id>/airports/<icao>")
    @bp.route("/leg/<int:leg_id>/airports/<icao>/<tab>")
    def airports(leg_id, icao=None, tab="info"):
        row = _leg_row(leg_id)
        _make_current(row)
        flight = _ofp_for(leg_id)
        stations = views.flight_stations((flight.ofp if flight else None) or {})
        if not stations:
            leg = _view(row, flight)
            stations = [s for s in ({"role": "DEP", "icao": leg.get("origin_icao")},
                                    {"role": "DEST", "icao": leg.get("destination_icao")}) if s["icao"]]
        return _airports_screen(_view(row, flight), stations, icao, tab)

    def _airports_screen(leg, stations, icao, tab):
        if tab not in ("info", "weather", "notams", "atc", "docs"):
            abort(404)
        listed = [views.airport_view(s) for s in views.with_live_wx(stations)]
        q = (request.args.get("q") or "").strip().upper()
        found = []
        if q:
            views._airport(q)
            ranked = []
            for code, a in (views._AIRPORTS or {}).items():
                iata = a.get("iata") or ""
                name, city = (a.get("name") or "").upper(), (a.get("city") or "").upper()
                if code == q or iata == q:
                    rank = 0
                elif code.startswith(q):
                    rank = 1
                elif iata and (q in name or q in city):
                    rank = 2
                else:
                    continue
                ranked.append((rank, 0 if iata else 1, code, a))
            for _, _, code, a in sorted(ranked)[:25]:
                found.append({"icao": code, "iata": a.get("iata") or "",
                              "place": ", ".join(p for p in (a.get("name"), a.get("city")) if p).upper(),
                              "elevation_ft": f"{round(a['elevation'])} ft" if a.get("elevation") is not None else ""})
        sel = next((a for a in listed if a["icao"] == (icao or "").upper()), None)
        if sel is None and icao:
            sel = views.airport_view(views.with_live_wx([{"icao": icao.upper(), "role": ""}])[0]) if views._airport(icao) else None
        if sel is None and listed and not icao:
            sel = listed[0]
        return _screen("airports", "airports", leg=leg, stations=listed, sel=sel, tab=tab, q=q, found=found)

    @bp.route("/leg/<int:leg_id>/briefing")
    @bp.route("/leg/<int:leg_id>/briefing/<tab>")
    def briefing(leg_id, tab="overview"):
        if tab not in ("overview", "flightbox", "weather", "notams", "atc", "bookmarks"):
            abort(404)
        row = _leg_row(leg_id)
        _make_current(row)
        flight = _ofp_for(leg_id)
        leg = _view(row, flight)
        data = (flight.ofp if flight else None) or {}
        messages = (Message.query.filter_by(user_id=current_user.id, leg_id=leg_id)
                    .order_by(Message.created_at.desc()).limit(50).all()) if tab == "flightbox" else []
        docs = {d["kind"]: d for d in (leg["release"] or {}).get("docs", [])}
        marks = [docs[_BOOKMARK_KINDS[c]] for c in (row.data or {}).get("bookmarked_docs") or []
                 if _BOOKMARK_KINDS.get(c) in docs]
        wx = []
        if tab == "weather":
            st = views.flight_stations(data) or [x for x in ({"role": "DEP", "icao": leg.get("origin_icao")},
                                                          {"role": "DEST", "icao": leg.get("destination_icao")}) if x["icao"]]
            wx = [x for x in views.with_live_wx(st) if x.get("wx_live")]
        return _screen("briefing", "briefing", leg=leg, ofp=data, tab=tab, messages=messages, wx=wx,
                       bookmarks=marks,
                       fuel=views.jetplan_fuel_rows(data) if leg.get("release") else views.fuel_rows(data))

    # --- library ----------------------------------------------------------
    # Documents filed as aviobook/library/<Airline>/<Fleet>/<Type>/<name>.pdf.

    import os
    LIB_ROOT = os.path.join(os.path.dirname(__file__), "library")

    def _lib_tree():
        tree = []
        if not os.path.isdir(LIB_ROOT):
            return tree
        for airline in sorted(os.listdir(LIB_ROOT)):
            a = os.path.join(LIB_ROOT, airline)
            if not os.path.isdir(a):
                continue
            fleets = []
            for fleet in sorted(os.listdir(a)):
                f = os.path.join(a, fleet)
                if not os.path.isdir(f):
                    continue
                kinds = [k for k in sorted(os.listdir(f)) if os.path.isdir(os.path.join(f, k))]
                fleets.append({"name": fleet, "types": [{"name": k, "path": f"{airline}/{fleet}/{k}"} for k in kinds]})
            tree.append({"name": airline, "fleets": fleets})
        return tree

    # Operator ICAO -> Library airline folder.
    LIB_AIRLINES = {"PFT": "Pioneer"}

    def _fleet_matches(folder, fleet):
        a, b = folder.upper().replace("-", ""), (fleet or "").upper().replace("-", "")
        if not b:
            return False
        if a == b:
            return True
        bus = re.compile(r"^F?(A?3(18|19|20|21)|A?2[01]N|3[12][019]?[NS]?|32[01])")
        return a in ("A320", "A32F") and bool(bus.match(b))

    def _brief_folder(leg):
        """The leg's airline/fleet Briefing Guides folder in the Library, if there is one."""
        name = LIB_AIRLINES.get((leg.get("operator") or "").upper())
        for a in _lib_tree():
            if a["name"] != name:
                continue
            for f in a["fleets"]:
                if _fleet_matches(f["name"], leg.get("fleet")):
                    for t in f["types"]:
                        if t["name"].lower().startswith("briefing"):
                            return t["path"]
        return ""

    @bp.route("/library")
    def library():
        tree = _lib_tree()
        paths = [t["path"] for a in tree for f in a["fleets"] for t in f["types"]]
        folder = request.args.get("f") or (paths[0] if paths else "")
        if folder and folder not in paths:
            abort(404)
        docs = []
        if folder:
            d = os.path.join(LIB_ROOT, *folder.split("/"))
            docs = [{"name": n[:-4], "file": f"{folder}/{n}"} for n in sorted(os.listdir(d)) if n.lower().endswith(".pdf")]
        return _screen("library", "library", tree=tree, folder=folder, docs=docs)

    @bp.route("/library/file/<path:name>")
    def library_file(name):
        from werkzeug.security import safe_join
        full = safe_join(LIB_ROOT, name)
        if not full or not full.lower().endswith(".pdf") or not os.path.isfile(full):
            abort(404)
        response = send_file(full, mimetype="application/pdf")
        response.headers["Content-Disposition"] = f'inline; filename="{os.path.basename(full)}"'
        return response

    # --- pairings ---------------------------------------------------------

    @bp.route("/pairings")
    def pairings():
        seqs = sequences()
        listed = [{**summarize(s), "active": s.get("seq") == current_user.active_seq} for s in seqs]
        wanted = request.args.get("seq") or current_user.active_seq or (listed[0]["seq"] if listed else None)
        seq = next((s for s in seqs if s.get("seq") == wanted), None)
        built, todo = {}, []
        if seq:
            for r in Leg.query.filter_by(user_id=current_user.id).all():
                d = r.data or {}
                if d.get("seq") == seq["seq"] and d.get("pbs_duty_day"):
                    built[(int(d["pbs_duty_day"]), int(d.get("pbs_leg_index") or 0))] = r.id
            todo = [[day["duty_day"], i] for day in seq.get("duty_days") or []
                    for i, _ in enumerate(day.get("legs") or []) if (day["duty_day"], i) not in built]
        current = Leg.query.filter_by(id=current_user.current_leg_id, user_id=current_user.id).first() \
            if current_user.current_leg_id else None
        return _screen("pairings", "pairings", leg=_view(current, _ofp_for(current.id)) if current else None,
                       sequences=listed, seq=seq, summary=summarize(seq) if seq else {},
                       built=built, todo=todo)

    @bp.get("/pairings/library")
    def pairing_library():
        packs = sorted(app.view_functions["list_packs"]().get_json(),
                       key=lambda p: (operator_name(p["opr"]), p["base"], p["fleet"]))
        chosen = next((p for p in packs if [p["opr"], p["base"], p["fleet"]] ==
                       [request.args.get("opr"), request.args.get("base"), request.args.get("fleet")]), None)
        if not chosen and packs:
            chosen = packs[0]
        matches, trip = [], None
        if chosen:
            key = {k: chosen[k] for k in ("opr", "base", "fleet")}
            result = app.view_functions["list_pack_sequences"](**key)
            matches = result.get_json() if not isinstance(result, tuple) else []
            seq_number = request.args.get("seq")
            if seq_number and any(str(item["seq"]) == seq_number for item in matches):
                result = app.view_functions["get_pack_sequence"](**key, seq_number=seq_number)
                if not isinstance(result, tuple):
                    trip = result.get_json()
        page = max(1, request.args.get("page", default=1, type=int))
        page = min(page, max(1, (len(matches) + 49) // 50))
        return _screen("pairing_library", "pairings", packs=packs, selected=chosen,
                       matches=matches[(page - 1) * 50:page * 50], total=len(matches),
                       page=page, trip=trip, saved_sequences={seq.get('seq') for seq in sequences()})

    @bp.route("/ofp")
    def current_ofp():
        row = (AvioFlight.query.filter(AvioFlight.user_id == current_user.id, AvioFlight.leg_id.isnot(None))
               .order_by(AvioFlight.opened_at.desc()).first())
        return redirect(url_for("aviobook.ofp", leg_id=row.leg_id) if row else url_for("aviobook.index"))

    @bp.route("/flight/<int:flight_id>")
    def flight(flight_id):
        f = AvioFlight.query.filter_by(id=flight_id, user_id=current_user.id).first()
        if not f:
            abort(404)
        # The original Aviobook HTML is retired: OFPs open in the leg screens.
        return redirect(url_for("aviobook.preflight", leg_id=f.leg_id) if f.leg_id else url_for("aviobook.index"))

    @bp.route("/flight/<int:flight_id>", methods=["DELETE"])
    def delete_flight(flight_id):
        f = AvioFlight.query.filter_by(id=flight_id, user_id=current_user.id).first()
        if not f:
            abort(404)
        db.session.delete(f)
        db.session.commit()
        return jsonify({"ok": True})

    # --- loading OFPs -----------------------------------------------------

    def _fetch(username):
        av = _render()
        xml = av.fetch_xml_from_api(username)
        data = av.parse_simbrief_xml(xml)
        try:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(xml)
            data["units"] = (root.findtext("params/units") or "").strip()
            data["fixes"] = views.fixes_from_xml(root)
            data["stations"] = views.stations_from_xml(root)
        except Exception:
            pass
        return av, data

    def _store(av, data, leg_id=None):
        html = av.generate_aviobook_html(data, pilot_name=current_user.username, release_folder=None)
        g = data.get("general", {}) or {}
        a = data.get("airports", {}) or {}
        orig = (a.get("origin", {}) or {}).get("icao") or "----"
        dest = (a.get("destination", {}) or {}).get("icao") or "----"
        flt = ((g.get("icao_airline") or "") + (g.get("flight_number") or "")).strip() or "FLT"
        try:
            ts = int((data.get("times", {}) or {}).get("sched_off_ts") or 0)
            dt = datetime.fromtimestamp(ts, tz=timezone.utc) if ts else datetime.now(timezone.utc)
        except (TypeError, ValueError):
            dt = datetime.now(timezone.utc)
        sched_date, sched_time = dt.strftime("%d %b %Y"), dt.strftime("%H:%M")

        # Reloading the same OFP refreshes it in place rather than stacking duplicates.
        f = AvioFlight.query.filter_by(user_id=current_user.id, orig=orig, dest=dest,
                                       flight_no=flt, sched_time=sched_time, sched_date=sched_date,
                                       leg_id=leg_id).with_for_update().first()
        now = datetime.now(timezone.utc)
        if f:
            f.html = html
            prior = f.ofp or {}
            if prior.get("navlog_actuals") and views.navlog_plan_key(prior) == views.navlog_plan_key(data):
                data = {**data, "navlog_actuals": prior["navlog_actuals"]}
            f.ofp = data
            f.opened_at = now
            if leg_id:
                f.leg_id = leg_id
        else:
            f = AvioFlight(user_id=current_user.id, leg_id=leg_id, orig=orig, dest=dest,
                           flight_no=flt, sched_date=sched_date, sched_time=sched_time,
                           html=html, ofp=data, opened_at=now)
            db.session.add(f)
        db.session.commit()
        LOG.info("Aviobook OFP for %s: %s->%s %s", current_user.username, orig, dest, flt)
        return f

    _LOAD_ERROR = ("Could not load that flight plan. Check the SimBrief username "
                   "and that it has a current OFP.")

    @bp.route("/generate", methods=["POST"])
    def generate():
        req = request.get_json(silent=True) or {}
        username = (req.get("username") or "").strip()
        if not username:
            return jsonify({"error": "SimBrief username required."}), 400
        try:
            av, data = _fetch(username)
        except Exception:
            LOG.exception("Aviobook OFP load failed for SimBrief user %r", username)
            return jsonify({"error": _LOAD_ERROR}), 502
        # A standalone OFP becomes a real leg (MobileCCI's own SimBrief import, which
        # also links it to a pairing when it belongs to one) and opens in the leg screens.
        try:
            with app.test_request_context("/generate", method="POST", json={"simbrief_user": username},
                                          headers={"Cookie": request.headers.get("Cookie", "")}):
                result = app.view_functions["generate"]()
            resp = app.make_response(result)
            leg_id = (resp.get_json(silent=True) or {}).get("id")
            if resp.status_code >= 400 or not leg_id:
                raise RuntimeError((resp.get_json(silent=True) or {}).get("error") or "no leg")
            row = Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()
            if not row:
                raise RuntimeError("leg not found")
            data["standalone"] = True
            _store(av, data, leg_id=row.id)
            _make_current(row)
        except Exception:
            db.session.rollback()
            LOG.exception("Aviobook standalone OFP failed for SimBrief user %r", username)
            return jsonify({"error": _LOAD_ERROR}), 502
        if username != (current_user.default_simbrief_user or ""):
            current_user.default_simbrief_user = username
            db.session.commit()
        return jsonify({"ok": True, "ofp_url": url_for("aviobook.preflight", leg_id=row.id)})

    @bp.route("/leg/<int:leg_id>", methods=["POST"])
    def open_leg(leg_id):
        """Open a MobileCCI leg in Aviobook from the pilot's current SimBrief OFP,
        which has to be the plan for that leg."""
        row = Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()
        if not row:
            abort(404)
        username = (current_user.default_simbrief_user or "").strip()
        if not username:
            return jsonify({"error": "SimBrief username required."}), 400
        try:
            av, data = _fetch(username)
        except Exception:
            LOG.exception("Aviobook OFP load failed for leg %s", leg_id)
            return jsonify({"error": _LOAD_ERROR}), 502

        leg = row.data or {}
        g = data.get("general", {}) or {}
        a = data.get("airports", {}) or {}
        ofp_orig = (a.get("origin", {}) or {}).get("icao") or ""
        ofp_dest = (a.get("destination", {}) or {}).get("icao") or ""
        if (_norm_flight(g.get("flight_number")) != _norm_flight(leg.get("flight_number"))
                or ofp_orig != airport_icao(leg.get("origin"))
                or ofp_dest != airport_icao(leg.get("destination"))):
            return jsonify({"error": f"Your current SimBrief OFP is {ofp_orig}-{ofp_dest} "
                                     f"{g.get('flight_number') or ''}, not this flight."}), 409
        try:
            f = _store(av, data, leg_id=row.id)
        except Exception:
            db.session.rollback()
            LOG.exception("Aviobook render failed for leg %s", leg_id)
            return jsonify({"error": _LOAD_ERROR}), 502
        return jsonify({"ok": True, "ofp_url": url_for("aviobook.ofp", leg_id=row.id)})

    @bp.route("/leg/<int:leg_id>/release", methods=["POST"])
    def release(leg_id):
        """MobileCCI's release generation and cache, pinned to RELEASE_CHOICE."""
        g.release_choice = RELEASE_CHOICE
        return generate_release(leg_id)

    app.register_blueprint(bp)
