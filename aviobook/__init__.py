"""Aviobook: its own front end at /avio, on MobileCCI's accounts, database
and legs. MobileCCI's own pages are untouched by anything here.

render.py is the original Aviobook OFP renderer (Aviobook.py from the Avio
repo), carried over unchanged apart from where it is served from.
"""
import importlib
import logging
from datetime import datetime, timezone

from flask import (Blueprint, Response, abort, g, jsonify, redirect,
                   render_template, request, url_for)
from flask_login import current_user, login_user, logout_user

from security import safe_login_destination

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
    html = html.replace("</head>", css + "</head>", 1) if "</head>" in html else css + html
    return html.replace("</body>", btn + "</body>", 1) if "</body>" in html else html + btn


def _norm_flight(value):
    return str(value or "").strip().lstrip("0") or "0"


def register(app, db, User, Leg, AvioFlight, airport_icao, archive_rows, generate_release):
    bp = Blueprint("aviobook", __name__, url_prefix="/avio",
                   template_folder="templates", static_folder="static")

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

    @bp.route("/")
    def index():
        flights = (AvioFlight.query.filter_by(user_id=current_user.id)
                   .order_by(AvioFlight.created_at.desc()).all())
        opened = {f.leg_id: f.id for f in flights if f.leg_id}
        legs = [r for r in archive_rows() if not r.get("completed_flight")][:20]
        for leg in legs:
            leg["avio_flight_id"] = opened.get(leg["id"])
        return render_template("aviobook/launcher.html", flights=flights, legs=legs,
                               current_flight_id=_current_flight_id(),
                               simbrief_user=current_user.default_simbrief_user or "")

    @bp.route("/ofp")
    def current_ofp():
        fid = _current_flight_id()
        return redirect(url_for("aviobook.flight", flight_id=fid) if fid else url_for("aviobook.index"))

    @bp.route("/flight/<int:flight_id>")
    def flight(flight_id):
        f = AvioFlight.query.filter_by(id=flight_id, user_id=current_user.id).first()
        if not f:
            abort(404)
        f.opened_at = datetime.now(timezone.utc)
        db.session.commit()
        return Response(_home_button(f.html, url_for("aviobook.index")), mimetype="text/html")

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
        data = av.parse_simbrief_xml(av.fetch_xml_from_api(username))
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
                                       flight_no=flt, sched_time=sched_time).first()
        now = datetime.now(timezone.utc)
        if f:
            f.html = html
            f.opened_at = now
            if leg_id:
                f.leg_id = leg_id
        else:
            f = AvioFlight(user_id=current_user.id, leg_id=leg_id, orig=orig, dest=dest,
                           flight_no=flt, sched_date=sched_date, sched_time=sched_time,
                           html=html, opened_at=now)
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
            f = _store(av, data)
        except Exception:
            db.session.rollback()
            LOG.exception("Aviobook OFP load failed for SimBrief user %r", username)
            return jsonify({"error": _LOAD_ERROR}), 502
        if username != (current_user.default_simbrief_user or ""):
            current_user.default_simbrief_user = username
            db.session.commit()
        return jsonify({"ok": True, "ofp_url": url_for("aviobook.flight", flight_id=f.id)})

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
        return jsonify({"ok": True, "ofp_url": url_for("aviobook.flight", flight_id=f.id)})

    @bp.route("/leg/<int:leg_id>/release", methods=["POST"])
    def release(leg_id):
        """MobileCCI's release generation and cache, pinned to RELEASE_CHOICE."""
        g.release_choice = RELEASE_CHOICE
        return generate_release(leg_id)

    app.register_blueprint(bp)
