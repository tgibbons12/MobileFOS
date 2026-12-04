"""Regression checks for the pairing-upload release bundle."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
launcher = (ROOT / "upload_pairings.command").read_text(encoding="utf-8")

# server.py imports fleet_catalog at process startup.  The pairing launcher
# overlays the working server on a Git archive, so this uncommitted runtime
# module and its data must be copied explicitly or the deployed app will crash.
assert "fleet_catalog.py" in launcher
for module in ('release_engine.py','MASTERLOG.py','MASTERLOG_FOS.py','fos_pages.py','simbrief_ofp.py','SPEEDOTHER.py','write_tps_section.py','atis_runways.py','notam_validity.py','intersection_performance.py','thrust_fallback.py'):
    assert module in launcher, module + ' must accompany the working server'
asset_copy = next(line for line in launcher.splitlines() if line.startswith('cp static/overview.css '))
for asset in ('static/overview.css','static/network.js','static/station_clocks.js','static/csrf.js'):
    assert asset in asset_copy, asset + ' must accompany the working interface'
for module in ('pdf_text_layout.py','network_search.py','aircraft_exchange.py','security.py','MASTERLOG_JetPlan.py','MASTERLOG_Hawaiian.py'):
    assert module in launcher, module + ' must accompany the working server'
assert 'assets/fonts/CourierNew-Regular.ttf' in launcher
assert "data/'FLEET IMAGES'/'NAC FLEET - full.csv'" in launcher

# Refuse to publish a bundle whose imports cannot be resolved.  This catches
# the next new runtime dependency before Railway replaces the healthy release.
assert "trap 'rm -rf \"$tmpdir\"' EXIT" in launcher

print("Pairing upload bundle checks passed.")
assert 'requirements.txt railway.json Procfile' in launcher
assert '"$project_python" scripts/check_deploy_bundle.py "$tmpdir"' in launcher
assert launcher.index('scripts/check_deploy_bundle.py "$tmpdir"') < launcher.index('railway up "$tmpdir"')

# The default path must ship the canonical workbook before importing packs.
assert 'Choose 1 or 2 [2]:' in launcher
assert 'case "${upload_mode:-2}" in' in launcher
assert 'if [ "${upload_mode:-2}" = "2" ]; then' in launcher
assert launcher.index('cp "NAC SMART ROUTES.xlsx"') < launcher.index('railway up "$tmpdir"') < launcher.index('bulk_import_packs.py --url')
