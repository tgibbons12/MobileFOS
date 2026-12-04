"""Regression checks for NAC/EMY fleet matching and the two fleet views."""

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(
    tempfile.mkdtemp(prefix="fos-fleet-test-"), "test.db"
)
os.environ.setdefault("SECRET_KEY", "test-only")
os.environ["FOS_ENV"] = "development"

import fleet_catalog  # noqa: E402
import server  # noqa: E402


records = fleet_catalog.records()
assert sum(row["operator"] == "NAC" for row in records) == 531
assert sum(row["operator"] == "EMY" for row in records) == 99

# SimBrief FIN wins and numeric FINs tolerate omitted leading zeroes.
aircraft = fleet_catalog.match_aircraft(
    "NAC", fin="1", registration="N9001B", fleet_code="319S", icao_type="A319"
)
assert aircraft["match_scope"] == "aircraft"
assert aircraft["matched_by"] == "tail"
assert aircraft["tail"] == "001"
assert aircraft["registration"] == "N9001B"

# Reused tail numbers are resolved by registration/type instead of selecting
# whichever CSV row happens to appear first.
duplicate_tail = fleet_catalog.match_aircraft(
    "NAC", fin="940", registration="N940NH", fleet_code="321R", icao_type="A321"
)
assert duplicate_tail["registration"] == "N940NH"
assert duplicate_tail["fleet_code"] == "321R"

# Registration is the second lookup, and the replacement file's H320 code is
# available as a safe fleet-only final fallback.
by_registration = fleet_catalog.match_aircraft("EMY", registration="N202NE")
assert by_registration["matched_by"] == "registration"
assert by_registration["fleet_code"] == "E7W"
assert by_registration["image_file"] == "E75W.png"

fleet_only = fleet_catalog.match_aircraft("NAC", fleet_code="H320")
assert fleet_only["match_scope"] == "fleet"
assert fleet_only["aircraft_count"] == 19
assert fleet_only["registration"] == ""
assert fleet_only["image_file"] == "A320.png"

transcon = fleet_catalog.match_aircraft("NAC", fleet_code="321T")
assert transcon["match_scope"] == "fleet"
assert transcon["image_file"] == "321R.png"

# Combined A320 registration/tail cells are normalized at read time.
combined = fleet_catalog.match_aircraft("NAC", fin="102", registration="N102UV")
assert combined["registration"] == "N102UV"
assert combined["tail"] == "102"

# XLR fleet naming is derived from the supplied roster, while future exports
# can populate the new operational-attribute columns by header name.
xlr = fleet_catalog.match_aircraft("NAC", registration="N800NY")
assert xlr["fleet_name"] == "A321XLR"
assert xlr["sub_fleet"] == "321X"
optional_row = ["", "", "", "NAC", "A321N", "321X", "", "A321-253NY (XLR)",
                "12345", "N304NY", "304", "12J 12W 144Y", "", "", ""] + [""] * 6
optional_row[15:21] = ["14", "59:45", "KQBL", "A321XLR", "321X", "SCEPTRE-X"]
optional_record = fleet_catalog._record_from_row(optional_row, {
    "TOTALSHIPCYCLES": 15, "TOTALSHIPTIME": 16, "SELCALCODE": 17,
    "FLEET": 18, "SUBFLEET": 19, "SCEPTREFLEET": 20,
})
assert optional_record["total_ship_cycles"] == "14"
assert optional_record["total_ship_time"] == "59:45"
assert optional_record["selcal_code"] == "KQBL"
assert optional_record["sceptre_fleet"] == "SCEPTRE-X"

client = server.app.test_client()
client.get("/login")
with client.session_transaction() as session:
    client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
client.post("/register", data={"username": "fleet-tester", "password": "password123"})

catalog = client.get("/fleet/catalog?operator=EMY").get_json()
assert catalog["mode"] == "groups"
assert any(item["fleet_code"] == "E7W" for item in catalog["items"])

search = client.get("/fleet/catalog?operator=NAC&q=N9001B").get_json()
assert search["mode"] == "aircraft"
assert search["items"][0]["registration"] == "N9001B"

fleet_aircraft = client.get("/fleet/catalog?operator=NAC&fleet_code=319S").get_json()
assert fleet_aircraft["mode"] == "aircraft"
assert fleet_aircraft["fleet_code"] == "319S"
assert len(fleet_aircraft["items"]) == 19
assert all(item["fleet_code"] == "319S" for item in fleet_aircraft["items"])

matched = client.get(
    "/fleet/match?operator=NAC&fin=940&registration=N940NH&fleet_code=321R&icao_type=A321&selcal_code=KQBL"
).get_json()
assert matched["registration"] == "N940NH"
assert matched["selcal_code"] == "KQBL"

image = client.get("/fleet/images/E75W.png")
assert image.status_code == 200
assert image.mimetype == "image/png"

fleet_page = client.get("/fleet").get_data(as_text=True)
assert 'id="fleet-view" class="view"' in fleet_page
assert 'const LEG_ID = "";' in fleet_page
assert 'const view = params.get(\'view\') || "fleet";' in fleet_page
assert "if(!LEG_ID){ window.location.href = '/'; return; }" in fleet_page
home_page = client.get("/").get_data(as_text=True)
assert '<a class="home-row" href="/fleet"><span>Fleet directory</span>' in home_page
assert server.APP_VERSION
assert client.get("/health").get_json()["version"] == server.APP_VERSION
assert ".fleet-thumb{display:block;flex:0 0 104px" in server.FOS_TEMPLATE
assert "object-position:center;background:transparent" in server.FOS_TEMPLATE
assert ".aircraft-hero-image img{display:block;width:100%;height:100%" in server.FOS_TEMPLATE
assert 'id="aircraft-modal"' in server.FOS_TEMPLATE
assert 'id="fleet-lightbox"' in server.FOS_TEMPLATE
assert "Additional Aircraft Attributes" in server.FOS_TEMPLATE
assert "DECS EQ CODE" in server.FOS_TEMPLATE
assert "Total Ship Cycles" in server.FOS_TEMPLATE
assert "Total Ship Time" in server.FOS_TEMPLATE
assert "SELCAL Code" in server.FOS_TEMPLATE
assert "Sceptre Fleet" in server.FOS_TEMPLATE
assert "grid-template-columns:repeat(2,minmax(0,1fr))" in server.FOS_TEMPLATE
assert "--font-non-apple:Arial,sans-serif" in server.FOS_TEMPLATE
assert ".non-apple-ui{font-family:var(--font-non-apple);}" in server.FOS_TEMPLATE
assert "#fleet-view,.fleet-modal,.fleet-lightbox{font-family:var(--font-non-apple);}" in server.FOS_TEMPLATE
assert "openFleetImage" in server.FOS_TEMPLATE
assert "_fleetTypeCode" in server.FOS_TEMPLATE

# The pairing code remains the final fleet lookup even after SimBrief has
# replaced the live fleet_type with its decoded ICAO type.
generated = client.post("/generate", json={
    **server.DEFAULT_LEG,
    "airline_iata": "NAC",
    "flight_number": "100",
    "origin": "PHX",
    "destination": "LAX",
    "fleet_type": "A320",
    "pairing_fleet_type": "H320",
}).get_json()
page = client.get(generated["fos_url"]).get_data(as_text=True)
assert 'const LEG_FLEET_TYPE = "H320";' in page
assert 'const LEG_FLEET_OPERATOR = "NAC";' in page
assert 'class="fleet-detail-link" style=""' in page

assert 'id="fleet-view"' in server.FOS_TEMPLATE
assert 'id="aircraft-view"' in server.FOS_TEMPLATE
assert "openCurrentAircraftDetails()" in server.FOS_TEMPLATE
assert "LEG_FIN" in server.FOS_TEMPLATE
assert "data-release-field=\"rls_pdf_b64\"" in server.FOS_TEMPLATE

print("All fleet catalog and aircraft-detail checks passed.")
