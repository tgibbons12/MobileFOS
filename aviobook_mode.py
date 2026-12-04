"""Serve Aviobook as a presentation mode over the existing CCI workflows."""

import os

from flask import abort, redirect, request, url_for

_COOKIE = "cci_interface"
_APP_PAGES = {"index", "schedule_root", "docs_root", "fleet_root", "view_fos", "login", "register"}
_HOME_HEADER = '<header class="home-header topbar"><span class="home-brand">MobileCCI</span><h1>Overview</h1></header>'
_AVIO_HEADER = """<header class="av-flightdeck">
  <div class="av-title"><span>Aviobook</span><h1>Flight deck</h1></div>
  <nav aria-label="Flight planning">
    <button type="button" onclick="openStandaloneFlight()">New flight</button>
    <button type="button" onclick="showHomeView('import-simbrief')">Import OFP</button>
    <a href="/schedule?tab=library">Pairing library</a>
    <a href="/schedule?tab=network">Route network</a>
    <a href="/docs">Documents</a>
  </nav>
</header>"""


def _configured_host():
    return os.getenv("AVIOBOOK_HOST", "").strip().lower()


def is_aviobook():
    host = _configured_host()
    if host:
        return request.host.split(":", 1)[0].lower() == host
    return request.cookies.get(_COOKIE) == "aviobook"


def _set_interface(mode):
    if _configured_host():
        abort(404)
    response = redirect(url_for("index"))
    response.set_cookie(
        _COOKIE, mode, max_age=365 * 24 * 60 * 60,
        httponly=True, samesite="Lax",
        secure=request.is_secure or bool(request.environ.get("HTTP_X_FORWARDED_PROTO") == "https"),
    )
    return response


def _aviobook():
    return _set_interface("aviobook")


def _mobilecci():
    return _set_interface("mobilecci")


def _render_interface(response):
    # Only decorate the app shell. Download responses and API payloads,
    # including cached release HTML or PDFs, bypass this hook.
    if request.endpoint not in _APP_PAGES or response.status_code != 200 or response.mimetype != "text/html":
        return response

    if not _configured_host():
        response.vary.add("Cookie")
    if not is_aviobook():
        return response

    response.cache_control.private = True
    page = response.get_data(as_text=True)
    if '<html lang="en" data-avio-workspace>' in page:
        return response
    page = page.replace("<html", '<html data-interface="aviobook"', 1)
    page = page.replace(" – MobileCCI</title>", " – Aviobook</title>", 1)
    page = page.replace("<title>MobileCCI</title>", "<title>Aviobook</title>", 1)
    page = page.replace('name="apple-mobile-web-app-title" content="MobileCCI"',
                        'name="apple-mobile-web-app-title" content="Aviobook"', 1)
    if request.endpoint == "index":
        page = page.replace(_HOME_HEADER, _AVIO_HEADER, 1)
    page = page.replace("</head>", '<link rel="stylesheet" href="/static/aviobook.css?v=2"></head>', 1)

    response.set_data(page)
    return response


def register_aviobook(app):
    app.add_url_rule("/aviobook", "aviobook", _aviobook)
    app.add_url_rule("/mobilecci", "mobilecci", _mobilecci)
    app.after_request(_render_interface)
