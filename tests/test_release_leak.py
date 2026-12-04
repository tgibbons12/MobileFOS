"""Standalone proof for the OFP/docs leakage bug.

Two legs, a release generated for ONE of them, and the assertion that the
other one returns nothing. Run it directly (no pytest, no new dependency):

    python3 tests/test_release_leak.py

The leak it pins down: release_engine.generate_release_pdfs(user_id) renders
whatever OFP is sitting on the pilot's SimBrief ACCOUNT right now — it has no
idea which leg the request is for. /fos/<leg_id>/release used to hand that
straight back and cache it against <leg_id>, so opening Documents on a leg
nothing had ever been generated for silently minted (and then remembered)
another leg's release.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="fos-test-"), "test.db")
os.environ.setdefault("SECRET_KEY", "test-only")
os.environ["FOS_ENV"] = "development"

import release_engine  # noqa: E402
import server  # noqa: E402
import simbrief_ofp  # noqa: E402

FAILURES = []


def check(label, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {label}" + (f" — {detail}" if detail else ""))
    if not ok:
        FAILURES.append(label)


# The SimBrief account holds exactly one OFP at a time — here, leg A's.
ACCOUNT_OFP = {"flight_number": "101", "origin": "KPHX", "destination": "KLAX"}


def fake_generate_release_pdfs(user_id, gate="", arr_gate="", generation=0, ofp_format="masterlog", report_type="TPS",
                               pairing_seq="", mot=""):
    return (b"%PDF-1.4 leg-A-release", b"%PDF-1.4 leg-A-wb", "AA101-KPHX-KLAX-RLS.pdf")


release_engine.is_available = lambda: True
release_engine.import_error = lambda: None
release_engine.generate_release_pdfs = fake_generate_release_pdfs
release_engine.extract_named_pages = lambda b: {}
simbrief_ofp.fetch_ofp_leg_fields = lambda user, timeout=15: dict(ACCOUNT_OFP)
simbrief_ofp.fetch_ofp_generated_at = lambda user: "test-generation"
server._ofp_fetch_cache.clear()

client = server.app.test_client()
client.get("/login")
with client.session_transaction() as session:
    client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
client.post("/register", data={"username": "tester", "password": "password123"})

with server.app.app_context():
    user = server.User.query.filter_by(username="tester").first()
    leg_a = server.Leg(user_id=user.id, flight_number="101", dep_date="08/31/26",
                       data={**server.DEFAULT_LEG, "flight_number": "101", "origin": "KPHX",
                             "destination": "KLAX", "dep_date": "08/31/26", "fit_for_duty": True})
    leg_b = server.Leg(user_id=user.id, flight_number="202", dep_date="09/01/26",
                       data={**server.DEFAULT_LEG, "flight_number": "202", "origin": "KLAX",
                             "destination": "KSEA", "dep_date": "09/01/26", "fit_for_duty": True})
    server.db.session.add_all([leg_a, leg_b])
    server.db.session.commit()
    a_id, b_id = leg_a.id, leg_b.id

print(f"leg A = {a_id} (101 KPHX-KLAX, the flight on SimBrief)")
print(f"leg B = {b_id} (202 KLAX-KSEA, nothing ever generated for it)\n")

# 1. Generate a release for leg A. The account's OFP *is* leg A, so this is
#    the legitimate case and has to keep working.
r = client.post(f"/fos/{a_id}/release", json={"user_id": "tester"})
check("leg A generates its release", r.status_code == 200 and r.get_json().get("rls_pdf_b64"),
      f"HTTP {r.status_code} {r.get_json()}")

# 2. Leg B has had nothing generated. Asking for its release must not hand
#    back leg A's — this is the actual bug.
r = client.post(f"/fos/{b_id}/release", json={"user_id": "tester"})
body = r.get_json()
check("leg B returns no release", r.status_code != 200 and not body.get("rls_pdf_b64"),
      f"HTTP {r.status_code} {body}")

# 3. ...and nothing may have been cached against leg B as a side effect.
with server.app.app_context():
    cached_b = server.ReleaseCache.query.filter_by(leg_id=b_id).first()
    cached_a = server.ReleaseCache.query.filter_by(leg_id=a_id).first()
check("nothing cached against leg B", cached_b is None,
      "" if cached_b is None else f"cached {cached_b.filename!r}")
check("leg A's release is still cached", cached_a is not None and cached_a.filename == "AA101-KPHX-KLAX-RLS.pdf")

# 4. The read-only path the Documents view uses must report "nothing here"
#    for leg B rather than minting one.
r = client.post(f"/fos/{b_id}/release", json={"user_id": "tester", "cached_only": True})
body = r.get_json()
check("Documents view (cached_only) finds nothing on leg B", r.status_code == 404 and not body.get("rls_pdf_b64"),
      f"HTTP {r.status_code} {body}")

# 5. ...and still serves leg A's own cached release.
r = client.post(f"/fos/{a_id}/release", json={"user_id": "tester", "cached_only": True})
body = r.get_json()
check("Documents view (cached_only) serves leg A's own release",
      r.status_code == 200 and body.get("filename") == "AA101-KPHX-KLAX-RLS.pdf",
      f"HTTP {r.status_code}")

# 6. Once the pilot redispatches leg B on SimBrief, its own release generates
#    normally — the guard is an identity check, not a lockout.
ACCOUNT_OFP.update({"flight_number": "202", "origin": "KLAX", "destination": "KSEA"})
server._ofp_fetch_cache.clear()
release_engine.generate_release_pdfs = lambda user_id, gate="", arr_gate="", generation=0, ofp_format="masterlog", report_type="TPS", pairing_seq="", mot="": (
    b"%PDF-1.4 leg-B-release", None, "AA202-KLAX-KSEA-RLS.pdf")
r = client.post(f"/fos/{b_id}/release", json={"user_id": "tester"})
body = r.get_json()
check("leg B generates once SimBrief actually holds it",
      r.status_code == 200 and body.get("filename") == "AA202-KLAX-KSEA-RLS.pdf",
      f"HTTP {r.status_code} {body}")

# 7. And leg A's cached release is untouched by leg B's generation.
r = client.post(f"/fos/{a_id}/release", json={"user_id": "tester", "cached_only": True})
check("leg A still serves its own release afterwards",
      r.get_json().get("filename") == "AA101-KPHX-KLAX-RLS.pdf", str(r.get_json().get("filename")))

r = client.post(f"/fos/{a_id}/release", json={"cached_only": True, "metadata_only": True})
meta = r.get_json()
check("cross-device metadata is small and never includes PDF bytes",
      r.status_code == 200 and set(meta) == {"generated_at", "generation", "fit_for_duty"})
check("metadata is never browser-cached", r.headers.get("Cache-Control") == "no-store")
check("metadata identifies the same generated release",
      meta["generated_at"] == cached_a.generated_at.isoformat())

print("\n" + ("FAILED: " + ", ".join(FAILURES) if FAILURES else "All checks passed."))
sys.exit(1 if FAILURES else 0)
