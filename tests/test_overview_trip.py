"""Overview groups the signed-in trip by date, and Schedule can draw it."""
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(prefix="fos-test-"), "test.db")
os.environ.setdefault("SECRET_KEY", "test-only")
os.environ["FOS_ENV"] = "development"

import server  # noqa: E402

client = server.app.test_client()
client.get("/login")
with client.session_transaction() as session:
    client.environ_base["HTTP_X_CSRF_TOKEN"] = session["csrf_token"]
client.post("/register", data={"username": "tester", "password": "password123"})

page = client.get("/").get_data(as_text=True)
assert "No events today" in page and "data-ov-leg=" not in page and 'aria-label="Open flight' not in page

pack = (ROOT / "data/PBS/NACAUS737DSEP-26-PBS.txt").read_text()
assert client.post("/import-pbs", data=pack, content_type="text/plain").status_code == 200
with server.app.app_context():
    seq = next(s for s in server.PbsImport.query.first().sequences if s["seq"] == "61894")
client.post("/pbs/sequences/61894/start-date", json={"start_date": "2026-12-22"})
assert client.post("/pbs/sequences/61894/pick-up", json={}).get_json()["ok"]

page = client.get("/").get_data(as_text=True)
shown = re.findall(r'data-ov-leg="(\d+)" data-day="(\d+)"', page)
wanted = [(str(i), str(d["duty_day"])) for d in seq["duty_days"] for i, _ in enumerate(d["legs"])]
assert shown == wanted, "every leg gets its own row, repeated flight numbers included"
assert re.findall(r'class="ov-day" data-date="([^"]+)" hidden', page) == ["2026-12-22", "2026-12-23", "2026-12-24"]
assert '<span>SEQ 61894</span><span class="val">Day 1 of 3</span>' in page

trips = {s["seq"]: s for s in client.get("/pbs/sequences").get_json()}
assert [(d["date"], d["report"], d["station"]) for d in trips["61894"]["calendar"]] == [
    ("2026-12-22", "1005", "IAH"), ("2026-12-23", "1110", "MCO"), ("2026-12-24", trips["61894"]["calendar"][2]["report"], "AUS")]
assert all(not s["calendar"] for s in trips.values() if not s["start_date"]), "an undated trip has no place on a calendar"
assert "aria-current=true" not in page

# 2970 flies AUS-BZN and BZN-AUS on day 1: opening the second must mark only it.
opened = client.post("/pbs/sequences/61894/generate", json={"duty_day": 1, "leg_index": 1}).get_json()
with server.app.app_context():
    leg = server.db.session.get(server.Leg, opened["id"])
    leg.data = {**leg.data, "dep_gate": "<i>9", "est_out": "14:35"}
    server.db.session.commit()
page = client.get("/").get_data(as_text=True)
assert re.findall(r'aria-current=true data-ov-leg="(\d+)" data-day="(\d+)"', page) == [("1", "1")]
assert f'href="/fos/{opened["id"]}" aria-label="Open flight' in page
assert "&lt;i&gt;9" in page and "<i>9" not in page
assert '<span class="est-time late">2:35 PM</span><span class="sched-time superseded">2:20 PM</span>' in page
print("Overview trip OK")
