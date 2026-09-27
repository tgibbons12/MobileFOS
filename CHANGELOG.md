# Change log

## 2026-09-25 — Authorize short delays from Schedule and keep recovery on the same day

- `pairing_edit.py`, `pairing_engine.py`, and `server.py`: separate the pairing builder's three-minute scheduling tolerance from operational recovery MCT. Pairing construction uses 27 minutes for a nominal 30-minute connection and 57 minutes for a nominal 60-minute mainline international arrival; regional international arrivals retain the shorter rule. CCI evaluates the full MCT and applies only the required delay, capped at 15 minutes. An explicitly authorized estimate is treated as the planned recovery occurrence instead of rolling the published network flight forward 24 hours.
- `server.py` and new `delay_codes.py`: add a visible Delay action to each Schedule flight row. The form calculates a minimum crew-connection delay, defaults to IATA code 95 RC, previews the exact `HHMM to HHMM L / HHMM to HHMM Z` authorization, and saves only after explicit authorization. The sequence leg and any generated `Leg` record permanently retain status, estimate, numeric/two-letter code, reason, author, timestamp and append-only history; later flight generation inherits these fields, and stale release cache is removed. Recovery opens only after the write succeeds. The catalog follows standard IATA AHM 730/731 codes rather than copying an incomplete third-party flash-card list. No schema migration is required because both records already use JSON data.
- `tests/test_recovery_routes.py`: cover the reported Day 5 MIA–AUS–MEX–AUS case. A 14:39 arrival followed by flight 1586 at 15:00 becomes 15:09, completes AUS–MEX–AUS on Day 5 without rest, and rejects a shortfall beyond CCI authority. Add preview/authorization persistence, generated-record synchronization, authorized-recovery-time, and builder-versus-operational-MCT coverage.
- `README.md`: document the schedule-first authorization workflow, standard-code behavior, durable audit fields, cache invalidation, and required-only CCI delay. The supplied fleet standard-turn matrix is not applied to an arbitrary crew connection without aircraft/tail continuity; this reported case uses the 30-minute crew MCT.
- Backups: the initial rule-change snapshots are under `.backups/20260925T041428317894Z/`, with follow-up snapshots at `.backups/20260925T041940386196Z/` and `.backups/20260925T042051188700Z/`. The schedule-authorization pre-change versions of `pairing_edit.py`, `server.py`, `tests/test_recovery_routes.py`, `README.md`, and `CHANGELOG.md` are under `.backups/20260925T043328857326Z/`. `delay_codes.py` is new and has no prior version. No database schema or data migration is involved.
- Validation: all project checks passed: 15 focused recovery tests, the complete Python regression suite, template JavaScript parsing, standalone JavaScript checks, and behavioral browser-script checks. `.backups/20260925T043931580747Z/CHANGELOG.md` preserves the pre-final-validation entry. Roll back by restoring the listed files together and deleting `delay_codes.py`; delay history already authorized in user data is additive and is not automatically removed by code rollback.

## 2026-09-24 — Restore Railway startup after SQLAlchemy 2.1 driver change

- `server.py`: explicitly select the installed `psycopg2` PostgreSQL driver for Railway's generic `postgres://` and `postgresql://` database URLs. This prevents SQLAlchemy 2.1 from selecting the uninstalled `psycopg` v3 driver and crashing every Gunicorn worker at startup.
- `requirements.txt`: constrain SQLAlchemy to the compatible 2.0 release line as defense against an implicit transitive upgrade changing the database driver again. `upload_pairings.command`: wait for the production `/health` response after deployment and cancel the pairing upload if the service does not become healthy within roughly two minutes.
- Backups: `.backups/20260924T221216Z/` contains the pre-change `server.py`, `requirements.txt`, `upload_pairings.command`, and `CHANGELOG.md`; `.backups/20260924T221340Z/` preserves the first readiness-check launcher revision; `.backups/20260924T221536Z/` preserves the pre-deployment-result changelog. Restore the four files from the first directory together to roll back. No database schema or data migration is involved.
- Validation: shell syntax, Python compilation, dependency consistency, scoped whitespace checks, and the full project regression/JavaScript check suite passed. The local environment uses SQLAlchemy 2.0.52 with psycopg2 2.9.12. Railway deployment `13c324d3-6dc3-4de3-b6dc-8ad6d86b06d6` installed SQLAlchemy 2.0.54, started Gunicorn successfully, and returned `status: ok` from `/health` with the production database reachable. The protected pairing-pack import was not rerun because it requires the operator to enter the account password locally.

## 2026-09-24 — Rebuild the WATRS reference guide

- Rebuilt `data/DOCS/NAC_WATRS_REF_GUIDE.pdf` as a compact three-page crew reference plus the existing landscape AIREP form. The operating content follows the supplied POSCON A32F South (Latin) America and WATRS guide (source revision 09 Sep 2021); the visual structure follows the B777 Training Guide reference-card section beginning on PDF page 43 / printed page 41. Sample X marks in the training document are represented as blank crew-use checkboxes.
- Added `scripts/build_watrs_guide.py` so the PDF can be regenerated consistently; this is a new file with no pre-change version. The supplied B777 guide and `data/DOCS/NAC_AIREP.pdf` were read as references and were not modified.
- Backups: `.backups/20260924T154707294834Z/` contains the pre-change WATRS PDF and changelog; `.backups/20260924T155020014013Z/` contains the first rebuilt PDF and first builder revision. Restore the original WATRS PDF from the earlier directory to roll back.
- Validation: reopened the generated four-page PDF, confirmed metadata and page count, extracted and checked the guide text, and rendered all pages at 150 DPI for visual review. No clipped or overlapping text was observed; the first three pages are letter portrait and the appended AIREP is letter landscape. This is a simulator reference based on the dated source and does not replace current company manuals, charts, clearances or NOTAMs.
- Follow-up visual-match pass: replaced the generic document treatment with the reference guide's Arial Narrow typography, compact two-column page grid, adjoining square section boxes, thin rules, black all-caps title bands, alternating page/department footers, page-one blue reference arrow, and page-three red dashed contingency highlights. Blank crew checkboxes remain blank. Additional pre-change snapshots are under `.backups/20260924T155540621214Z/` and `.backups/20260924T160015056280Z/`.
- Follow-up density/font correction: body copy now uses true Arial rather than Arial Narrow, with tighter leading, padding and section heights to better match the dense source card. Backup: `.backups/20260924T161203288676Z/`.
- Final typography adjustment: increased the embedded Arial body weight slightly while retaining the compact line spacing and card geometry. Backup: `.backups/20260924T161417321556Z/`.
- Screenshot-match correction: removed the non-source arrow and red dashed markup, changed the page title to centered Arial, retained title-case section ribbons, and added matching titles to the remaining guide pages. Backup: `.backups/20260924T161720085744Z/`.
- Final screenshot review: confirmed the centered title, embedded Arial/Arial Bold fonts, title-case ribbons, blank checkboxes, no arrow and no red annotation markup in the rendered four-page output. Backup: `.backups/20260924T161720085744Z/` remains the rollback point for this pass.
- Operations/circle-and-tick correction: rebuilt the Operations checklist with the 777-787 reference's dotted-leader structure and added drawn circle-with-slash and circle-with-X waypoint marks to the Oceanic Procedures section. Backup: `.backups/20260924T162244279877Z/`.
- Final render review: confirmed the 777-787-style Operations density, visible waypoint marks, centered title, Arial fonts and clean page geometry across the four-page output.
- Leader-row correction: converted the Operations leader rows to generated right-locked dot leaders so Crew List STA and similar values cannot wrap into the left checklist column; increased the leader row spacing to prevent crowding. Backup: `.backups/20260924T165519807064Z/`.
- Final checklist spacing correction: added one point of baseline separation to regular Operations rows to prevent adjacent labels from touching at print size. Backup: `.backups/20260924T165743830393Z/`.

## 2026-09-23 — MOT anchored to the day's first Fit for Duty signature

- `server.py`: save the first FFD timestamp on each sequence duty day, reuse it for every leg's MOT in Overview and the MOT log, and preserve it across later signatures. Convert the anchor to the first departure airport's timezone, retain first-signature evidence on the leg, and use the dated anchor for the FDP countdown. Update the displayed MOT immediately after signing and show the shared start time in the log. Trip check-in and eFlight Plan signing do not start this clock.
- Generated PBS legs now retain duty-day identity so repeated flights on different days can have separate anchors; same-flight SimBrief carry-forward retains this identity. `README.md` explains the workflow and legacy limits. New `tests/test_mot_ffd.py` covers shared anchors, independent days, repeated flight numbers, re-signing, legacy timestamps, midnight/timezone conversion, provisional unsigned days and account isolation; no prior version applies to the new test.
- Backups: `.backups/20260923T211816235277Z/` contains pre-change `server.py`, `README.md` and `CHANGELOG.md`. Restore those files together and remove the new test to roll back. Existing JSON storage is used; no schema migration or bulk data rewrite.
- Validation: eight targeted FFD/MOT tests passed; full-suite validation pending. HI117's View row was located in the supplied reference screenshots; its full scorecard is not implemented by this change. Legacy overwritten signatures cannot be recovered; older undated duplicate legs retain the existing route-matching fallback. Not deployed.

## 2026-09-22 — Pairing upload deploys recovery fixes first

- `upload_pairings.command`: deploy the current application code and route network to the existing `mobilefos` production service before uploading PBS packs, so pairing-library refreshes also publish recovery and timetable fixes. The existing Python pack uploader remains unchanged.
- Backup: `.backups/20260922T202226710173Z/upload_pairings.command` and `CHANGELOG.md`.
- Validation: shell syntax checked; no database/schema change.

## 2026-09-22 — Normalize compact library fleet qualifications

- `server.py`: recovery route loading now normalizes compact library keys such as `320I` and `737D` to the route-network forms `320/I` and `737/D`. This fixes “Nothing can legally be flown” after a cancellation or disruption when the source pairing came from the uploaded library pack.
- Backup: `.backups/20260922T194748906972Z/server.py` and `CHANGELOG.md`.
- Validation: Python compilation and recovery tests passed. No database schema change.

## 2026-09-22 — Clear stale active trip after PBS replacement

- `server.py`: full `/import-pbs` uploads now clear `active_seq` when the previously selected sequence is absent from the replacement file, preventing My Trip from continuing to display the old pairing. Existing sequence replacement behavior is unchanged.
- Backup: `.backups/20260922T191141952593Z/server.py` and `CHANGELOG.md`.
- Validation: Python compilation and the existing disruption/import regression checks passed. No database schema change.

## 2026-09-22 — Broader, qualification-aware disruption recoveries

- `pairing_edit.py`: replace the active complete-route suggestion search with bounded best-first expansion of individual legal legs and explicit rest choices. Offer up to eight distinct routes, favoring fewer extra duty periods, earlier returns, simpler paths and different connections. Search all next-leg options before display limits; keep cancellation exclusions within the affected duty period. Replay validates submitted picks, starts an unreported duty at the selected flight, and retains home-base time.
- `server.py`: suggest complete routes for late departures/arrivals as well as cancellations/diversions; carry the original departure-based report after an arrival; preserve duty-day labels after rest; require manual acceptance to end at base. Active recovery preview/acceptance and the older options endpoint use the source pack's operator/fleet: 320/737 `/I` includes domestic; `/D` excludes international. Missing qualification defaults to domestic. Update suggestion wording to describe a non-exhaustive search.
- `pairing_engine.py`: parameterize network loading and its cache by fleet/operator while preserving default behavior for other callers. `README.md` documents workflow, qualification assumptions and search limits. New `tests/test_recovery_routes.py` covers final-day and early returns, domestic connections, rest, cancellation, qualifications, carried duty state, PHX timetable results, rejected illegal picks and preview/acceptance round trips; no prior file existed before this work.
- Backups: original versions of all five changed existing files are in `.backups/20260922T183812077574Z/`; intermediate source versions are in `.backups/20260922T184112206368Z/`. Test revisions are in `.backups/20260922T184239368015Z/` and `.backups/20260922T184325729739Z/`. The final changelog validation update also has a timestamped prior snapshot under `.backups/`. Two latest prior versions retained where available. Restore the five original files together and remove the new test to roll back. No database/schema changes.
- Validation: ten new recovery tests passed, including the current PHX network returning domestic routes and an isolated-account acceptance preserving the original sequence and `/I` qualification. The full regression suite, template/standalone JavaScript checks and scoped whitespace checks passed. Search remains bounded and uses the existing timetable/duty model; the original pairing builder and legacy recovery algorithms are not rewritten. No production deployment or browser visual check performed; unrelated working data and documents remain untouched.

## 2026-09-22 — iPadOS visual tokens and controls

- `server.py` and `static/overview.css`: replace the former web blue/dark-blue pair with Apple system blue (`#007AFF` in light mode, `#0A84FF` in dark mode), and align grouped backgrounds, labels, separators and inactive colors with iPadOS semantic colors. The stylesheet cache key is now `v=3` so installed/open clients fetch the update.
- Network Search now uses inset grouped fields, native-sized controls, a filled primary Search action, plain secondary action, focus rings and pressed states. Overview, Schedule check-in and disruption cards share softer grouped-card surfaces and the same semantic tint. Flight-page layout and application behavior are unchanged.
- Backups: `.backups/20260922T172453340320Z/` contains the pre-change server, stylesheet and changelog; `.backups/20260922T172843828825Z/` contains the later server and changelog snapshot. Restore those files together to roll back.
- Validation: the full regression suite, template and standalone JavaScript checks, and whitespace checks passed. Disposable browser previews verified Network Search and Overview in light and dark appearances. Commit `adca9f3` was deployed to Railway production as deployment `3d1daa94-d933-4244-bd3d-902124d07165`; Railway reported success and `/health` returned `status: ok`, version `adca9f3`. Unrelated working files remained untouched.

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
# 2026-09-23 — HI117 completed-flight scorecard

- Added HI117 View beneath MOT, completed-flight UTC OUT/IN entry and correction,
  rolling flight-time totals (7/28/365 days), and recorded available allowance
  for 672 hours and 365 UTC calendar days. Existing duty/MOT details remain.
- Files: server.py, README.md, new tests/test_hi117.py (no prior version), this log.
  Prior existing-file versions: `.backups/20260923T215640956986Z/` with matching paths;
  two prior versions retained. No database schema change or migration.
- Completion history is scoped to the pilot, excludes uncompleted/future entries,
  deduplicates identical flight records, and blocks destructive archive deletion
  until completion is explicitly cleared. No automatic inference from FFD or plans.
- Validation: three isolated database/calculation regressions passed, covering
  rolling boundaries, midnight, duplicates, annual cutoff, exceeded allowance,
  repeat saves, clearing, invalid/future times, deletion protection and ownership.
  Full `scripts/check_all.py` regression/template suite passed; template JavaScript
  was checked again after the final display adjustment. Changed-file whitespace
  checks passed. Browser visual review was not performed.
- Limits: manual actual block entry; incomplete history is labelled; 7-day flight
  time is informational. Cumulative duty/rest and recovery integration are not
  implemented. No deployment performed. Roll back code using the backup; stored
  completion JSON is additive and can remain without affecting older code.
# 2026-09-23 — Automatic minimum turns and deployment

- Added connecting-leg estimates enforcing 30 minutes after inbound arrival in
  the same duty day, cascading onward while retaining published times. Uses saved
  SimBrief/operational estimates or recorded completed arrival. Restores independent
  estimates when inbound improves; preserves completed legs and existing duty anchor.
- Updated server.py, README.md, CHANGELOG.md and deployment record; backups under
  `.backups/20260923T221201954744Z/` with matching paths. New turn_times.py,
  tests/test_turn_times.py and tests/test_turn_integration.py have no prior versions.
  No database schema migration. Roll back code from backups or prior Railway deployment.
- Validation: full existing suite and four projection tests passed; two additional
  isolated database integration tests passed (refresh/restoration and ungenerated
  projections). Final combined suite passed before deployment.
- Scope: clock-only undated PBS convention, same duty day, connected stations only;
  no background monitoring, no external flight-plan changes, no automatic extension
  of crew limits. HI117 and previous requested local recovery/network fixes included
  in the deployment bundle; unrelated local documents and PBS files excluded.
# 2026-09-24 — Production upload retry and launcher maintenance

- Rebuilt the deployment bundle excluding tracked `.backups` content; only
  application source and explicitly selected updates were uploaded. No backups,
  local database or credentials were included.
- Updated upload_pairings.command to include turn_times.py and explicitly target
  the existing production service/project IDs. Removed automatic new-project
  acceptance. Backups of launcher, this log and DEPLOYMENT.md are under
  `.backups/20260924T154004031788Z/` with matching paths.
- Validation: final full `scripts/check_all.py` passed before upload; launcher
  shell syntax and actual archive backup exclusion passed. Uploaded source files
  were compared with tested local files and matched. No database migration.
- Railway rollout details and verification are recorded in DEPLOYMENT.md.
  Rollback: previous successful Railway deployment, or restore the launcher backup.
# 2026-09-24 — Zulu OUT/IN entry and overnight cascade

- Replaced combined date/time pickers with HHMM Zulu fields, UTC dates, Now
  buttons, overnight date inference, block preview, inline save/error feedback
  and an affected-leg list. OUT-only saves do not count as completed flying.
- Extended the 30-minute connection projection across duty days using existing
  app rest rules and published report/release margins. Long rest absorbs delays;
  short rest delays the next departure and subsequent connections. Corrections
  and clearing times recalculate rather than compound delay. Completed legs and
  first-FFD anchors remain fixed; unsigned reports can follow adjusted departure.
- Changed server.py, turn_times.py, tests/test_turn_times.py,
  tests/test_turn_integration.py, README.md and this log. Backups:
  `.backups/20260924T222435713695Z/` with matching paths. No schema migration.
- Validation: six pure projection tests and four isolated database integration
  tests passed, including next-day rest, long layovers, correction/clear, OUT-only
  and malformed IN. Full suite passed before final styling. Local browser verified
  2300/0030 overnight inference, 1:30 block preview, successful save and totals.
- Limits: undated legacy patterns infer calendar alignment; app estimates are
  not external flight-plan changes or a full legality assessment. Rollback with
  file backups; additive actual_times JSON is compatible with prior code.
# 2026-09-24 — Correct home-base versus Zulu cascade error

- Reproduced PHL–SJU 1440 followed by SJU–MIA 3143 with actual OUT 1810Z,
  IN 2149Z and Central home-base columns. Legacy dep_z/arr_z fields are DHBT/AHBT,
  not UTC; treating them as UTC added five hours and produced 2319 local.
- server.py now builds planned instants from airport-local clocks and dated
  airport timezones. Correct result is SJU OUT 1819 local (2219Z), MIA IN 2119
  local. Opening an existing flight recalculates stale automatic estimates.
- Files: server.py, tests/test_turn_integration.py, README.md, CHANGELOG.md,
  DEPLOYMENT.md. Prior versions: `.backups/20260925T005529124872Z/` matching paths.
  No schema migration or historical actual-time modification.
- Validation: exact screenshot regression, repeated saves and stale-estimate
  repair on page opening; full suite passed before deployment. Railway deployment
  `55e9fe8a-2a29-44b1-8c3e-55011ca77f18` succeeded; live health confirmed the
  station-timezone feature marker. Calendar alignment
  for undated patterns remains inferred. Roll back via prior Railway deployment
  or local backup; re-open flights to recalculate derived estimates.
# 2026-09-25 — Dated MOT for signed duties

- Deployed successfully as `eae4138d-8839-47ad-9b72-6e9fb0166acb`; full local
  suite passed and live health confirmed `dated_signed_mot`. Deployment record
  updated; prior versions in `.backups/20260926T035024588567Z/`.

- Replaced signed-duty scheduled-slack MOT with a count-back from the immutable
  first FFD plus unaugmented Table B allowance. Uses actual/current estimated
  blocks and 30-minute turns; final IN is the FDP endpoint. Station timezone/date
  and Zulu are explicit. HI117 exposes the start, allowance, deadline and assumptions.
- Daily Table A overrun suppresses the displayed time. The distinct 2300 Table B
  row is handled in this calculation. Unsigned pairing estimates remain provisional.
- Changed server.py, README.md and CHANGELOG.md; backups under
  `.backups/20260925T232707808172Z/`. New tests/test_mot_absolute.py has no prior
  version. No schema migration or edit to stored signatures.
- Verified MIA–AUS–MEX–AUS starting 2026-09-25 2007Z: 12-hour FDP ends Sep 26
  0807Z; final 2:13 block gives 0554Z / Sep 25 2354 CST latest OUT. Different
  published duty totals do not move that limit. Eight first-FFD regressions passed.
- Limits: assumes home-base acclimation, unaugmented operation and 30-minute
  turns, not full contractual/reserve/extension/cumulative-duty legality. Uses
  existing recorded FFD as the user's requested report proxy. Roll back code from
  backups; no history migration required. GitHub push remains authentication-blocked.

# 2026-09-26 — Match MobileCCI Overview flight-card references

- `server.py`: show the mapped two-letter carrier IATA designator in flight tabs,
  convert ICAO-enriched stations back to three-letter IATA codes on the flight
  card, and render current/original card clocks in 12-hour time with AM/PM. Flight
  tabs now use regular/medium rather than bold text.
- The Mandatory Off Time value now sits at the right of its header in the compact
  `HH:MM (L)` form. The full dated timezone/Zulu calculation remains available in
  **HI117 → View**. HI117 labels render in normal dark text and its View action in
  blue. `README.md` documents the compact-versus-detailed presentation.
- Added `tests/test_mobilecci_reference.py` for airline/airport identifiers, clock
  conversion, font weights, scorecard colors, and MOT card structure. This file
  was new and had no pre-creation version; its first revision is preserved under
  `.backups/20260927T005052565136000Z/tests/`.
- Backups: pre-change `server.py`, `README.md`, and `CHANGELOG.md` are under
  `.backups/20260927T004837585315000Z/`. No database schema or stored data changed.
  Roll back by restoring those three files and removing the new test.
- Validation: scoped whitespace checks and Python compilation passed; four new
  reference-format tests, the dated-MOT test, and eight first-FFD/MOT regressions
  passed. The full project check suite passed, including all Python tests, template
  and standalone JavaScript parsing, and browser-script behavior checks. Visual
  requirements were compared against the supplied screenshots; no physical-iPad
  or authenticated production visual pass was performed.
- Railway deployment `e01f9ed2-e42c-4f33-8415-cb5f1c5749bd` succeeded from the
  clean `0e660fd` archive. Public health returned version `0e660fd`, status `ok`,
  all existing feature markers, and 60 archived legs. The prior deployment
  `3d72547c-22f1-4db0-b1d4-875608264c10` is the rollback point. Deployment-record
  backups are under `.backups/20260927T010151824864000Z/`.
