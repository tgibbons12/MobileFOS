# Change log

## 2026-09-22 — iPadOS visual tokens and controls

- `server.py` and `static/overview.css`: replace the former web blue/dark-blue pair with Apple system blue (`#007AFF` in light mode, `#0A84FF` in dark mode), and align grouped backgrounds, labels, separators and inactive colors with iPadOS semantic colors. The stylesheet cache key is now `v=3` so installed/open clients fetch the update.
- Network Search now uses inset grouped fields, native-sized controls, a filled primary Search action, plain secondary action, focus rings and pressed states. Overview, Schedule check-in and disruption cards share softer grouped-card surfaces and the same semantic tint. Flight-page layout and application behavior are unchanged.
- Backups: `.backups/20260922T172453340320Z/` contains the pre-change server, stylesheet and changelog; `.backups/20260922T172843828825Z/` contains the later server and changelog snapshot. Restore those files together to roll back.
- Validation: the full regression suite, template and standalone JavaScript checks, and whitespace checks passed. Disposable browser previews verified Network Search and Overview in light and dark appearances. Changes are local and not deployed; unrelated working files remain untouched.

## 2026-09-21 — Network search and clearer trip check-in

- Added `network_search.py`, `static/network.js` and `tests/test_network_checkin.py`: search both directions of the published network across all operators/fleets, exact airport/flight filters, 100-result paging, 700 ms typing debounce, composition handling and stale-response protection. New files have no pre-change versions.
- `server.py` and `static/overview.css`: add the Schedule Network tab and Overview link; show a trip summary before check-in and recorded time afterward; disable repeated button submissions and return the existing audit record for an already-active trip. No schema migration; crew-position and trip-date selection remain outside this change. Timetable results are not live availability.
- `README.md` documents both workflows; `scripts/check_all.py` includes the new script syntax check. Backups before edits: `.backups/20260922T044813590144Z/` (server, stylesheet, README, changelog) and `.backups/20260922T045205052499Z/` (server, network script, check runner). Two prior snapshots retained per existing file where available. Restore prior source files together and remove the new files to roll back.
- Validation: full regression suite passed, including operator/direction filters, empty results, paging, account isolation, check-in retry timestamp preservation and second-trip rejection. Browser verified MIA → SAN returns two matching flights in the disposable preview. JavaScript syntax checks passed. No live deployment or production account changes; unrelated working files preserved.

## 2026-09-21 — Shared overview styling and disruption reporting

- `static/overview.css` and `server.py`: align Overview and Report a Disruption with the flight page's card radius, typography, inset separators and 340px tablet side column; stack columns on narrow screens. Version the stylesheet URL to refresh cached styling. The supplied mobileCCI screenshots guide styling; eAML is a separate interface.
- `server.py`: add user-scoped disruption reports in Messages without replacing the pairing; validate local clock times and diversion airports, and deduplicate identical reports. Preserve in-page input drafts, discard stale previews, and require itinerary review before accepting a reassignment. Guard delayed completion navigation against a newly opened report. Existing database schema is unchanged.
- New `tests/test_disruptions.py` checks account isolation, invalid input, duplicate reports, diversion identity and unchanged trip data; no previous backup applies to this new file. `README.md` documents the workflow and its limits.
- Backups: stylesheet in `.backups/20260922T042831543797Z/`; server snapshots in `.backups/20260922T043240600191Z/` and `.backups/20260922T043938569566Z/`; README and changelog in `.backups/20260922T043938569566Z/`. The backup helper retains two prior snapshots per file. Restore the relevant prior files together to roll back.
- Validation: full local check suite passed, including the new disruption regression. Browser inspection confirmed the narrow overview and saving a report in a disposable local account; tablet DOM reported no page overflow. Full iPad visual fidelity and the complete recovery acceptance journey remain unverified. Drafts last only for the page session, and recovery retains the existing pairing-day/network model.
- Local changes only; not committed or deployed. Unrelated data and working files are preserved.

## 2026-09-21 — MobileCCI-inspired overview polish

- `server.py` and new `static/overview.css`: reshaped the Home/Overview screen for iPad around the supplied MobileCCI reference: centered Overview header, current-flight summary card, Documents and Schedule cards, compact recent-flight rows, and a collapsed Flight planning section. The flight-detail page remains structurally intact.
- Removed the exposed raw SVG text in Schedule pairing summaries by rendering the active indicator as a real DOM element. Renamed technical actions such as “Generate & Cache All Legs in Sequence” to “Prepare All Flights” while preserving their behavior.
- Added support for `/schedule?tab=library` and `/schedule?tab=layers` links from the Overview cards.
- Backup: `server.py` and `CHANGELOG.md` were backed up under `.backups/20260921T225621854293Z/`; a later pre-check snapshot of `server.py` is under `.backups/20260921T225737529408Z/`. The new stylesheet has no prior version.
- Validation: embedded template JavaScript check passed (`JS OK`), the full local check suite passed, and `git diff --check` passed for the changed source. A local Flask preview server could not bind in the restricted execution environment, so visual browser inspection remains outstanding.
- This is local, uncommitted work. It has not been deployed to Railway.

## 2026-09-21 — Railway deployment and archive version identity

- User authorized pushing/deploying. GitHub rejected the saved credentials; Railway browser sign-in succeeded. Deployed a clean archive of `efb1595` directly to the existing `mobilefos` production service, without including unrelated working changes.
- Deployment `6622e8af-3e34-4e53-b644-322965f7e519` started successfully and `/health` returned `ok`, but its version was `dev`: direct uploads omit GitHub's commit environment metadata and the `.git` directory.
- `server.py`, new `.gitattributes` and `.build-revision`: add an archive revision fallback, expanded automatically by `git archive`. No application workflow or database schema changes.
- New `tests/test_build_version.py`: verify Railway metadata, local Git, archive fallback and missing/unexpanded archive revisions. `README.md` documents the direct-upload procedure.
- Existing files backed up before this change under the timestamped `.backups/` directory; new files have no previous versions. The deployed prior version remains available in Railway deployment history.
- Follow-up deployment and verification will be recorded in `DEPLOYMENT.md`. GitHub authentication remains unresolved; direct deployment does not push the local commits to GitHub.

## 2026-09-21 — First stabilization pass and pairing search

- `server.py`: pairing-library and bid-layer searches wait for a 700 ms pause, support immediate Enter, and wait for text composition. Preserve the existing search pane while fetching; discard outdated responses after new typing or pane navigation. Wire in security initialization and local-only login destinations; enable the direct-run debugger only in explicit development mode.
- New `security.py` and `static/csrf.js`: require a configured production session secret, set HTTPS session/remember-cookie protections, inject session tokens into forms/pages, and validate tokens on mutations. Browser requests attach tokens only to the same origin. HTML is marked no-store.
- New `auth_client.py`; updated `upload_docs.py` and `bulk_import_packs.py`: obtain the token and cookies before CLI login so uploads continue to work with request protection.
- `tests/test_release_leak.py`: update generator doubles to the current arguments and stub the timestamp lookup. `tests/test_reimport_seq.py`: use the same token handshake as authenticated requests. Both use explicit development mode with isolated temporary databases.
- New `tests/test_security.py`: checks rejected production defaults, cookie settings, redirects, missing/invalid/other-session CSRF tokens, valid requests, and cross-account flight/cache read, mutation and deletion rejection.
- New `tests/pairing_search.cjs` and `tests/csrf_client.cjs`: exercise typing pause, Enter, composition, clearing, removed inputs, stale responses, navigation, header preservation and external-origin token isolation.
- `scripts/check_template_js.py`: isolate its database before importing the app so validation cannot migrate or initialize the user's local database.
- New `scripts/check_all.py` and `.github/workflows/checks.yml`: one local/CI command for Python regressions, template checks and JavaScript behavior checks.
- New `scripts/backup_files.py`: timestamped local snapshots, private backup file permissions and rotation to the latest two prior snapshots per file. A newly edited file has only one prior snapshot until another revision exists.
- New `README.md`: setup, required deployment configuration, upload client compatibility, validation, search behavior and backup/rollback procedures. Updated `IMPROVEMENTS.md` with completed and pending work.
- Backups: initial existing-file snapshots at `.backups/20260921T222420695386Z/`; `server.py` also has a pre-search snapshot at `.backups/20260921T222600085925Z/server.py`. A pre-adjustment snapshot of new `security.py` is at `.backups/20260921T222706709063Z/security.py`. Other new files had no earlier versions. Backup contents are Git-ignored.
- Validation: `.venv/bin/python scripts/check_all.py` passed all four Python test scripts, embedded JavaScript checks, standalone CSRF syntax and both JavaScript behavior suites. Scoped `git diff --check` passed for changed tracked source. Existing SQLAlchemy legacy-query warnings remain. No browser visual inspection, live upstream release generation, external upload, or hosted CI execution was performed.
- Compatibility: production now requires `SECRET_KEY` and HTTPS; local HTTP requires `FOS_ENV=development`. Reload open pages after updating so they receive CSRF tokens. Cookie-authenticated external clients must obtain a token first. No deployment, schema migration or edits to existing user data were performed.
- Rollback: select the initial snapshots for changed pre-existing files; preserve a copy of any desired older snapshot before another rotation. Back up the working versions before restoring, and remove the new runtime modules/workflow only after restoring their callers. Documentation records the rollback. The longer-term roadmap remains in `IMPROVEMENTS.md`.

## 2026-09-21 — Working rules and improvement roadmap

- Created `AGENTS.md` to persist the user's requirement to retain two prior backups and document every change.
- Created `.backups/.gitignore` so future local backup contents are excluded from Git.
- Created `IMPROVEMENTS.md` with prioritized proposals and the observed validation baseline.
- Created this change log for future implementation and operating changes.
- Backups: no previous versions exist for these newly created files. No existing application files were edited.
- Validation: documentation checked against the inspected source and preceding test outputs; no application behavior changed. No new application tests were needed for these documentation additions.
- Rollback: remove these newly created documentation files if this policy is superseded; preserve any future backup contents.
