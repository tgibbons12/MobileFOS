"""Regression checks for same-number legs and All Commands availability."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="fos-test-"), "test.db")
os.environ.setdefault("SECRET_KEY", "test-only")
os.environ["FOS_ENV"] = "development"

import server  # noqa: E402


client = server.app.test_client()
client.get("/login")
with client.session_transaction() as session:
    client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
client.post("/register", data={"username": "tester", "password": "password123"})


def leg(origin, destination):
    return {
        **server.DEFAULT_LEG,
        "seq": "9001", "pbs_duty_day": 1, "flight_number": "77",
        "dep_date": "", "origin": origin, "destination": destination,
    }


first = client.post("/generate", json=leg("PHX", "LAX")).get_json()
second = client.post("/generate", json=leg("LAX", "SFO")).get_json()
assert first["id"] != second["id"], "same-number city pairs must remain separate legs"

first_again = client.post("/generate", json={**leg("PHX", "LAX"), "dep_gate": "A1"}).get_json()
assert first_again["id"] == first["id"]
with server.app.app_context():
    assert server.db.session.get(server.Leg, first["id"]).data["dep_gate"] == "A1"

with server.app.app_context():
    server.db.session.add(server.ReleaseCache(
        leg_id=first["id"], filename="77-RLS.pdf",
        payload={"rls_pdf_b64": "cmxz", "weather_pdf_b64": "d3g="},
    ))
    server.db.session.commit()

page = client.get(f"/fos/{first['id']}").get_data(as_text=True)
assert 'data-release-field="rls_pdf_b64" style=""' in page
assert 'data-release-field="weather_pdf_b64" style=""' in page
assert 'data-release-field="fi_pdf_b64" style="display:none;"' in page
assert '<div class="doc-row" style="display:none;">' in page
assert "banner.style.display = 'none'" in page
assert "_applyCommandAvailability(data)" in page

for index, (fleet_type, release_type, allowed) in enumerate((
    ("E7S", None, True), ("E190", None, True), ("B738", None, False),
    ("E145", None, False), ("", None, False), ("", "E75L", True),
    ("E175", "B738", False), ("B738", "E75L", False),
), start=100):
    record = {
        **leg("KPHX", "KLAX"), "flight_number": str(index),
        "fleet_type": fleet_type, "fit_for_duty": True, "bookmarked_docs": ["CZR"],
    }
    leg_id = client.post("/generate", json=record).get_json()["id"]
    payload = {"rls_pdf_b64": "cmxz", "cabin_zone_pdf_b64": "Y3py"}
    if release_type is not None:
        payload["release_aircraft_icao"] = release_type
    with server.app.app_context():
        server.db.session.add(server.ReleaseCache(
            leg_id=leg_id, filename=f"{index}-RLS.pdf", payload=payload,
        ))
        server.db.session.commit()

    url = f"/fos/{leg_id}"
    page = client.get(url).get_data(as_text=True)
    row_style = "" if allowed else "display:none;"
    assert f'data-release-field="cabin_zone_pdf_b64" style="{row_style}"' in page
    bookmarks = '["CZR"]' if allowed else "[]"
    assert f"const LEG_BOOKMARKED_DOCS = {bookmarks};" in page
    cached = client.post(f"{url}/release", json={"cached_only": True}).get_json()
    assert ("cabin_zone_pdf_b64" in cached) == allowed
    assert cached["rls_pdf_b64"] == "cmxz"
    download = client.get(f"{url}/release/download/cabin_zone")
    assert download.status_code == (200 if allowed else 404)
    updated = client.post(f"{url}/bookmark", json={"doc": "EFLIGHT PLAN"}).get_json()
    assert ("CZR" in updated["bookmarked_docs"]) == allowed

print("All duplicate-flight-number and command-availability checks passed.")
