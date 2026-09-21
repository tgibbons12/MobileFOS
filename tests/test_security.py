"""Exercise security boundaries with isolated accounts and a temporary DB."""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DATABASE_URL"] = "sqlite:///" + str(Path(tempfile.mkdtemp(prefix="fos-security-")) / "test.db")
os.environ["SECRET_KEY"] = "security-tests-only"
os.environ["FOS_ENV"] = "development"

from flask import Flask
import server
from security import init_security, safe_login_destination


def token(client):
    page = client.get("/login")
    return re.search(r'<meta name="csrf-token" content="([a-f0-9]+)">', page.get_data(as_text=True)).group(1)


class SecurityTests(unittest.TestCase):
    def test_missing_production_secret(self):
        for value in ("", "dev-insecure-secret-change-me"):
            with patch.dict(os.environ, {"SECRET_KEY": value, "FOS_ENV": "production"}):
                with self.assertRaises(RuntimeError):
                    init_security(Flask(__name__))

    def test_cookie_configuration(self):
        with patch.dict(os.environ, {"FOS_ENV": "production"}):
            app = Flask(__name__)
            init_security(app)
        for prefix in ("SESSION", "REMEMBER"):
            self.assertTrue(app.config[f"{prefix}_COOKIE_SECURE"])
            self.assertTrue(app.config[f"{prefix}_COOKIE_HTTPONLY"])
            self.assertEqual(app.config[f"{prefix}_COOKIE_SAMESITE"], "Lax")

    def test_redirect_validation(self):
        for destination in (None, "https://example.com", "//example.com", "/\\example.com", "/\n/example.com"):
            self.assertEqual(safe_login_destination(destination), "/")
        self.assertEqual(safe_login_destination("/schedule?tab=pairings"), "/schedule?tab=pairings")

    def test_csrf_and_cross_account_access(self):
        alice, bob = server.app.test_client(), server.app.test_client()
        alice_token, bob_token = token(alice), token(bob)
        self.assertNotEqual(alice_token, bob_token)
        for invalid in (None, "wrong", "é", bob_token):
            headers = {} if invalid is None else {"X-CSRF-Token": invalid}
            response = alice.post("/register", data={"username": "alice", "password": "password123"}, headers=headers)
            self.assertEqual(response.status_code, 403)
        # Native forms work without JavaScript via their hidden field.
        response = alice.post("/register", data={"username": "alice", "password": "password123", "csrf_token": alice_token})
        self.assertEqual(response.status_code, 302)
        headers = {"X-CSRF-Token": alice_token}
        with server.app.app_context():
            owner = server.User.query.filter_by(username="alice").one()
            leg = server.Leg(user_id=owner.id, data={**server.DEFAULT_LEG, "flight_number": "123"})
            server.db.session.add(leg)
            server.db.session.flush()
            leg_id = leg.id
            server.db.session.add(server.ReleaseCache(leg_id=leg_id, payload={"rls_pdf_b64": "private"}))
            server.db.session.commit()
        self.assertEqual(bob.post("/register", data={"username": "bob", "password": "password123", "csrf_token": bob_token}).status_code, 302)
        bob_headers = {"X-CSRF-Token": bob_token}
        self.assertEqual(bob.get(f"/fos/{leg_id}").status_code, 404)
        self.assertEqual(bob.post(f"/fos/{leg_id}/release", json={"cached_only": True}, headers=bob_headers).status_code, 404)
        self.assertEqual(bob.post(f"/fos/{leg_id}/gates", json={"dep_gate": "BAD"}, headers=bob_headers).status_code, 404)
        self.assertEqual(bob.delete(f"/fos/{leg_id}", headers=bob_headers).status_code, 404)
        self.assertEqual(alice.post("/settings/simbrief-user", json={"simbrief_user": "test"}).status_code, 403)
        self.assertEqual(alice.post("/settings/simbrief-user", json={"simbrief_user": "test"}, headers=headers).status_code, 200)
        with server.app.app_context():
            self.assertNotEqual(server.db.session.get(server.Leg, leg_id).data.get("dep_gate"), "BAD")
        alice.post("/logout", headers=headers)
        response = alice.post("/login?next=https://example.com", data={"username": "alice", "password": "password123"}, headers=headers)
        self.assertEqual(response.headers["Location"], "/")


if __name__ == "__main__":
    unittest.main()
