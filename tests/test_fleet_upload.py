"""Regression checks for the double-click fleet publishing workflow."""

import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(
    tempfile.mkdtemp(prefix="fos-fleet-upload-test-"), "test.db"
)

import upload_fleet  # noqa: E402


records, errors, warnings = upload_fleet.validate()
assert not errors
counts = Counter(record["operator"] for record in records)
assert counts == {"NAC": 531, "EMY": 99}
assert not warnings

launcher = (ROOT / "upload_fleet.command").read_text(encoding="utf-8")
assert "upload_fleet.py" in launcher
for module in ('pairing_edit.py','pairing_engine.py','turn_times.py','release_engine.py','MASTERLOG_FOS.py','SPEEDOTHER.py','write_tps_section.py','atis_runways.py','notam_validity.py','intersection_performance.py','thrust_fallback.py'):
    assert module in launcher, module + ' must accompany the working server'
asset_copy = next(line for line in launcher.splitlines() if line.startswith('cp static/overview.css '))
for asset in ('static/overview.css','static/network.js','static/station_clocks.js','static/csrf.js'):
    assert asset in asset_copy, asset + ' must accompany the working interface'
for module in ('pdf_text_layout.py','network_search.py','aircraft_exchange.py','security.py','MASTERLOG_JetPlan.py','MASTERLOG_Hawaiian.py'):
    assert module in launcher, module + ' must accompany the working server'
assert 'assets/fonts/CourierNew-Regular.ttf' in launcher
assert "NAC FLEET - full.csv" in launcher
assert "data/'FLEET IMAGES'/*.png" in launcher
assert "--project 90f9cca9-e284-45ef-a2f9-d798ab1daae1" in launcher
assert 'cd "$fleet_tmp"' in launcher
assert 'railway up "$fleet_tmp"' not in launcher
assert "https://mobilefos-production.up.railway.app/health" in launcher
assert "--exclude='.backups'" in launcher

print("All fleet upload checks passed.")

assert 'requirements.txt railway.json Procfile' in launcher
assert 'scripts/check_deploy_bundle.py "$fleet_tmp"' in launcher
assert launcher.index('scripts/check_deploy_bundle.py') < launcher.index('railway up')
