"""Run regressions separately so their temporary DBs and mocks cannot collide."""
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
    ["node", "tests/csrf_client.cjs"],
]
failed = []
for command in checks:
    print("Checking " + command[-1], flush=True)
    if subprocess.run(command, cwd=ROOT).returncode:
        failed.append(command[-1])
print("FAILED: " + ", ".join(failed) if failed else "All checks passed.")
sys.exit(bool(failed))
