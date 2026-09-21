"""
Publishes every PDF in data/DOCS/ to a running MobileCCI server's Docs tab
(POST /docs/import), one call per file — no redeploy needed, since the
documents live in the database, not in the deployed code.

Deliberately parallel to bulk_import_packs.py (same --url/--username/--dir
flags, same interactive getpass, same per-file OK/FAIL report), so there's
one upload idiom to remember rather than two.

By default the published set is made to MATCH this folder: anything still
published that is no longer here is listed and, once confirmed, removed.
Import on its own only ever adds or updates, which is why deleted files
used to stay in the Docs tab. Pass --no-prune to keep the old behaviour.

Two things differ from pack import, both because a document forces work on
every other pilot:
  * The account must be an admin (User.is_admin) — the server rejects
    anyone else with 403.
  * Re-uploading a file whose name matches an existing document bumps that
    document's revision and CLEARS every pilot's acknowledgement, so the
    new revision has to be acknowledged again. The script says so per file
    rather than letting that happen silently.

Title defaults to the filename without its .pdf extension; put a category
in the filename after a double underscore to group it in the Docs list,
e.g. "Ops Manual__Manuals.pdf" -> title "Ops Manual", category "Manuals".

Usage:
    .venv/bin/python3 upload_docs.py --url https://mobilefos-production.up.railway.app --username jetcentric
    .venv/bin/python3 upload_docs.py --url http://localhost:5050 --username pairingtest --dir data/DOCS

Prompts for the password interactively (getpass — never pass it on the
command line or in an env var, both leak into shell history/process
listings).
"""
import argparse
import base64
import getpass
import sys
from pathlib import Path

import requests
from auth_client import prepare_session


def parse_filename(name):
    """('Ops Manual', 'Manuals') from "Ops Manual__Manuals.pdf"; category
    is None when the double-underscore marker isn't present."""
    stem = name[:-4] if name.lower().endswith(".pdf") else name
    if "__" in stem:
        title, _, category = stem.partition("__")
        return title.strip(), (category.strip() or None)
    return stem.strip(), None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="Base URL of the running server, e.g. https://mobilefos-production.up.railway.app")
    ap.add_argument("--username", required=True, help="An admin account (User.is_admin)")
    ap.add_argument("--dir", default="data/DOCS", help="Directory of *.pdf files (default: data/DOCS)")
    ap.add_argument("--no-prune", action="store_true",
                    help="Leave published documents that are no longer in --dir. By default the "
                         "published set is made to MATCH the folder, asking first.")
    ap.add_argument("--yes", action="store_true",
                    help="Do not ask before removing documents that are no longer in --dir")
    args = ap.parse_args()

    base_url = args.url.rstrip("/")
    docs_dir = Path(args.dir)
    files = sorted(p for p in docs_dir.glob("*.pdf") if p.is_file())
    if not files:
        print(f"No *.pdf files found in {docs_dir}", file=sys.stderr)
        sys.exit(1)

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

    # Check admin rights BEFORE sending any PDF. Not just for a friendlier
    # message: the server rejects a non-admin the moment it sees the
    # request, without reading the body, and when that body is multi-MB
    # over TLS the client ends up writing into a closed socket and raises
    # a completely misleading "SSLError: EOF occurred in violation of
    # protocol" instead of surfacing the real 403. One cheap GET first
    # makes that failure mode impossible to hit.
    try:
        me = session.get(f"{base_url}/docs/list", timeout=30)
        if me.ok and not me.json().get("is_admin", False):
            print(f"{args.username!r} is not an admin, so it cannot publish documents.", file=sys.stderr)
            print("Grant it with:  python3 make_admin.py --username " + args.username, file=sys.stderr)
            sys.exit(1)
    except (requests.RequestException, ValueError):
        # Don't block on a flaky preflight — fall through and let the real
        # upload report whatever actually goes wrong.
        pass

    ok, failed = 0, 0
    for f in files:
        title, category = parse_filename(f.name)
        payload = {
            "filename": f.name,
            "title": title,
            "category": category or "",
            "pdf_b64": base64.b64encode(f.read_bytes()).decode("ascii"),
        }
        try:
            r = session.post(f"{base_url}/docs/import", json=payload, timeout=300)
        except requests.RequestException as e:
            # A torn-down connection mid-upload nearly always means the
            # server refused the request up front (auth/permission/size)
            # rather than anything being wrong with the network.
            print(f"FAIL  {f.name:44s} connection dropped mid-upload — {type(e).__name__}")
            print(f"      ({f.stat().st_size / (1024*1024):.1f} MB) — the server likely rejected it before reading the file.")
            failed += 1
            continue
        if r.ok:
            data = r.json()
            size_mb = data.get("size_bytes", 0) / (1024 * 1024)
            note = "  (revised — all acknowledgements cleared)" if data.get("acks_cleared") else ""
            print(f"OK    {f.name:44s} rev {data['revision']:<3d} {size_mb:5.1f} MB{note}")
            ok += 1
        else:
            # 403 is the common real-world failure here (non-admin account),
            # so surface the server's own message rather than just a code.
            detail = ""
            try:
                detail = r.json().get("error", "")
            except ValueError:
                detail = r.text[:200]
            print(f"FAIL  {f.name:44s} {r.status_code} {detail}")
            failed += 1

    print(f"\n{ok} document(s) published, {failed} failed.")

    # ---- make the published set match the folder ----------------------
    # Import alone is add-or-update, so a file deleted from data/DOCS stayed
    # published forever. This is the other half of "the Docs tab shows what
    # is in the folder".
    #
    # Skipped when any upload failed: the folder listing would then be a
    # claim about a state we did not actually reach, and acting on it could
    # delete a document whose replacement never landed.
    if args.no_prune:
        print("Prune skipped (--no-prune): documents no longer in the folder stay published.")
    elif failed:
        print("Prune skipped: an upload failed, so the folder is not a safe picture "
              "of what should be published. Fix the failure and re-run.")
    elif not files:
        print("Prune skipped: no PDFs found, and an empty folder is far more likely "
              "to be the wrong --dir than a request to unpublish everything.")
    else:
        try:
            r = session.post(f"{base_url}/docs/sync",
                             json={"slugs": [f.name for f in files], "dry_run": True},
                             timeout=60)
            r.raise_for_status()
            doomed = r.json().get("would_remove", [])
        except (requests.RequestException, ValueError) as e:
            print(f"Could not check for stale documents: {e}")
            sys.exit(1 if failed else 0)

        if not doomed:
            print("Nothing stale — the Docs tab already matches this folder.")
        else:
            print(f"\n{len(doomed)} published document(s) are NOT in {docs_dir}:")
            for d in doomed:
                print(f"    {d['title']}  ({d['filename']})")
            print("Removing them also deletes every pilot's acknowledgement of them,")
            print("and the PDF itself — these live in the database, not in the repo.")
            go = args.yes
            if not go:
                try:
                    go = input("Remove them? [y/N] ").strip().lower() in ("y", "yes")
                except EOFError:
                    go = False
            if not go:
                print("Left alone.")
            else:
                r = session.post(f"{base_url}/docs/sync",
                                 json={"slugs": [f.name for f in files]}, timeout=60)
                if r.ok:
                    print(f"Removed {len(r.json().get('removed', []))} stale document(s).")
                else:
                    detail = ""
                    try:
                        detail = r.json().get("error", "")
                    except ValueError:
                        detail = r.text[:200]
                    print(f"FAIL  remove: {r.status_code} {detail}")
                    failed += 1

    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
