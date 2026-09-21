"""Session configuration, same-site redirects and CSRF protection."""
import hmac
import os
import re
import secrets
from urllib.parse import urlsplit

from flask import jsonify, request, session


def safe_login_destination(value):
    """Accept local absolute paths only, including their query strings."""
    if not value or not value.startswith("/") or value.startswith("//"):
        return "/"
    if "\\" in value or any(ord(c) < 32 or ord(c) == 127 for c in value):
        return "/"
    try:
        parts = urlsplit(value)
        if parts.scheme or parts.netloc:
            return "/"
    except ValueError:
        return "/"
    return value


def init_security(app):
    development = os.environ.get("FOS_ENV") == "development"
    secret = os.environ.get("SECRET_KEY")
    if not secret or secret == "dev-insecure-secret-change-me":
        if not development:
            raise RuntimeError("Set SECRET_KEY before starting FOS. For local HTTP development only, set FOS_ENV=development.")
        secret = secrets.token_hex(32)
        app.logger.warning("Using a temporary development session key; sessions expire on restart.")
    app.secret_key = secret
    app.config.update(
        SESSION_COOKIE_SECURE=not development,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        REMEMBER_COOKIE_SECURE=not development,
        REMEMBER_COOKIE_HTTPONLY=True,
        REMEMBER_COOKIE_SAMESITE="Lax",
    )

    @app.before_request
    def protect_mutations():
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return None
        expected = session.get("csrf_token", "")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
        if not expected or not supplied or not hmac.compare_digest(expected.encode(), supplied.encode()):
            return jsonify(error="Your session changed or expired. Reload the page and try again."), 403
        return None

    @app.after_request
    def add_page_token(response):
        if response.mimetype != "text/html" or response.direct_passthrough:
            return response
        page = response.get_data(as_text=True)
        if "</head>" not in page:
            return response
        token = session.setdefault("csrf_token", secrets.token_hex(32))
        # Tokens are generated hex, so safe inside these quoted attributes.
        page = page.replace("</head>",
            f'<meta name="csrf-token" content="{token}">'
            '<script src="/static/csrf.js"></script></head>', 1)
        page = re.sub(r'(<form\b[^>]*>)',
            lambda match: match.group(1) + f'<input type="hidden" name="csrf_token" value="{token}">',
            page, flags=re.IGNORECASE)
        response.set_data(page)
        response.headers["Cache-Control"] = "no-store"
        return response
