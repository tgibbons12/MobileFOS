"""Replace the latest pairing packs and sync the current CCI timetable."""
import argparse
import base64
import hashlib
from datetime import datetime
import getpass
import re
import sys
from pathlib import Path

import requests
from auth_client import prepare_session

FILENAME_RE = re.compile(r"^([A-Z]{3})([A-Z]{3})([A-Z0-9]+)([A-Z]{3})-(\d{2})-PBS\.txt$")


def parse_filename(name):
    m = FILENAME_RE.match(name)
    if not m:
        return None
    opr, base, fleet, _month, _yy = m.groups()
    return opr, base, fleet


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="Base URL of the running server, e.g. https://mobilefos-production.up.railway.app")
    ap.add_argument("--username", required=True)
    ap.add_argument("--dir", default="data/PBS", help="Directory of *-PBS.txt files (default: data/PBS)")
    ap.add_argument("--workbook", type=Path,
                    default=Path(__file__).resolve().with_name("NAC SMART ROUTES.xlsx"))
    args = ap.parse_args()
    try:
        workbook = args.workbook.read_bytes()
    except OSError as error:
        sys.exit(f"Cannot read timetable workbook: {error}")

    base_url = args.url.rstrip("/")
    pbs_dir = Path(args.dir)
    files = sorted(pbs_dir.glob("*-PBS.txt"))
    if not files:
        print(f"No *-PBS.txt files found in {pbs_dir}", file=sys.stderr)
        sys.exit(1)

    latest = {}
    candidates = []
    for path in files:
        match = FILENAME_RE.fullmatch(path.name)
        if not match:
            continue
        opr, base, fleet, month, year = match.groups()
        period = datetime.strptime(month + year, "%b%y")
        latest[opr] = max(period, latest.get(opr, period))
        candidates.append((opr, base, fleet, period, path))
    packs = [
        dict(opr=opr, base=base, fleet=fleet, text=path.read_text())
        for opr, base, fleet, period, path in candidates if period == latest[opr]
    ]
    if not packs:
        sys.exit("No recognized bid packs to upload")

    password = getpass.getpass(f"Password for {args.username} on {base_url}: ")

    session = requests.Session()
    prepare_session(session, base_url)
    login_resp = session.post(
        f"{base_url}/login",
        data={"username": args.username, "password": password},
        allow_redirects=False,
    )
    if login_resp.status_code not in (302, 303) or "/login" in login_resp.headers.get("Location", ""):
        print("Login failed — check username/password.", file=sys.stderr)
        sys.exit(1)
    print(f"Logged in as {args.username}.\n")

    response = session.post(f"{base_url}/pbs/packs/replace-with-workbook", json={"packs": packs, "workbook": base64.b64encode(workbook).decode("ascii")})
    if not response.ok:
        sys.exit(f"Upload failed ({response.status_code}): {response.text[:200]}")
    result = response.json()
    if result.get("workbook_sha256") != hashlib.sha256(workbook).hexdigest():
        sys.exit("CCI did not confirm timetable sync. Check the server version before retrying.")
    print("Timetable workbook synced.")
    print(f"{result['packs_imported']} packs imported, "
          f"{result['packs_removed']} obsolete packs removed.")


if __name__ == "__main__":
    main()
