"""Crew lists must retain full dispatched names in both release and UI data."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import fos_pages


class _Root:
    def findtext(self, path, default=None):
        values = {
            "general/icao_airline": "ENY",
            "general/flight_number": "3436",
            "origin/icao_code": "KPHX",
            "destination/icao_code": "KCRQ",
        }
        return values.get(path, default)


roster = fos_pages.synthesize_crew(
    "3436", "09/26/26", "PHX",
    ["CA Alexandra Marie Beaumont", "FO EDWIN JAMES ROBINSON", "FA JANE DOE", "PU Pat Purser"],
)
assert roster[0]["name"] == "Alexandra Marie Beaumont"
assert roster[1]["name"] == "Edwin James Robinson"
assert roster[2]["name"] == "Jane Doe"
assert all(member["seat"] != "PU" for member in roster)

context = fos_pages.build_context(_Root())
page = fos_pages.build_nsc_page(
    _Root(), context,
    cpt="Alexandra Marie Beaumont", fo="Edwin James Robinson", seq="4412", mot="23:54 (L)",
)
assert "Alexandra Marie Beaumont" in page
assert "Edwin James Robinson" in page
assert "BEAUMONT AM" not in page
assert "ROBINSON EJ" not in page
assert "4412" in page
assert "2354" in page
assert not any(name.isupper() and len(name.split()) == 2 for name in [
    line.split()[3] + " " + line.split()[4]
    for line in page.splitlines() if " 01 " in line or " 02 " in line
])

print("Crew lists retain full dispatched names.")
