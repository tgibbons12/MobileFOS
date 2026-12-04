"""Run regressions separately so their temporary DBs and mocks cannot collide."""
import os
import tempfile
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
checks = [
    [sys.executable, str(path)] for path in sorted((ROOT / "tests").glob("test_*.py"))
] + [
    [sys.executable, "scripts/check_template_js.py"],
    ["node", "--check", "static/csrf.js"],
    ["node", "--check", "static/network.js"],
    ["node", "tests/pairing_search.cjs"],
    ["node", "tests/pairing_edit_client.cjs"],
    ["node", "tests/disruption_controls.cjs"],
    ["node", "tests/csrf_client.cjs"],
    ["node", "tests/release_sync.cjs"],
    ["node", "tests/decs_packet.cjs"],
    ["node", "tests/takeoff_scenario_preview.cjs"],
    ["node", "tests/pdf_pinch.cjs"],
    ["node", "tests/network_browse.cjs"],
    ["node", "tests/station_clocks.cjs"],
    ["node", "tests/fleet_navigation.cjs"],
    ["node", "--check", "static/station_clocks.js"],
]
failed = []
for command in checks:
    print("Checking " + command[-1], flush=True)
    with tempfile.TemporaryDirectory(prefix="cci-check-") as directory:
        env = os.environ.copy()
        paths = [str(ROOT), str(ROOT / "scripts/xppython/nac_closeout_update")]
        if env.get("PYTHONPATH"):
            paths.append(env["PYTHONPATH"])
        env["PYTHONPATH"] = os.pathsep.join(paths)
        env["DATABASE_URL"] = "sqlite:///" + str(Path(directory) / "test.db")
        env["FOS_ENV"] = "development"
        env["SECRET_KEY"] = "isolated-regression-check-only"
        if subprocess.run(command, cwd=ROOT, env=env).returncode:
            failed.append(command[-1])
print("FAILED: " + ", ".join(failed) if failed else "All checks passed.")
sys.exit(bool(failed))
