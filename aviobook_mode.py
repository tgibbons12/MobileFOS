"""Serve Aviobook as a presentation mode over the existing CCI workflows."""

from flask import redirect, request, url_for

_COOKIE = "cci_interface"
_APP_PAGES = {"index", "schedule_root", "docs_root", "fleet_root", "view_fos", "login", "register"}
_HOME_HEADING = '<h1>Overview</h1></header>'


def _set_interface(mode):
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

    response.vary.add("Cookie")
    response.cache_control.private = True
    aviobook = request.cookies.get(_COOKIE) == "aviobook"
    if not aviobook and request.endpoint != "index":
        return response
    page = response.get_data(as_text=True)

    if request.endpoint == "index":
        link = (
            '<a class="interface-switch" href="/mobilecci">Switch to MobileCCI</a>'
            if aviobook else '<a class="interface-switch" href="/aviobook">Open Aviobook</a>'
        )
        page = page.replace(_HOME_HEADING, f"<h1>Overview</h1>{link}</header>", 1)

    if aviobook:
        page = page.replace("<html", '<html data-interface="aviobook"', 1)
        page = page.replace(" – MobileCCI</title>", " – Aviobook</title>", 1)
        page = page.replace("<title>MobileCCI</title>", "<title>Aviobook</title>", 1)
        page = page.replace('name="apple-mobile-web-app-title" content="MobileCCI"',
                            'name="apple-mobile-web-app-title" content="Aviobook"', 1)
        page = page.replace('<span class="home-brand">MobileCCI</span>',
                            '<span class="home-brand">Aviobook</span>', 1)
        page = page.replace("</head>", '<link rel="stylesheet" href="/static/aviobook.css"></head>', 1)
    elif request.endpoint == "index":
        page = page.replace("</head>", '<link rel="stylesheet" href="/static/aviobook.css"></head>', 1)

    response.set_data(page)
    return response


def register_aviobook(app):
    app.add_url_rule("/aviobook", "aviobook", _aviobook)
    app.add_url_rule("/mobilecci", "mobilecci", _mobilecci)
    app.after_request(_render_interface)
