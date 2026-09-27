# FOS backend

Flask application for a simulated airline's pairing, trip and release workflows.

## Local setup

Use Python 3.10 or newer. Node.js 22 or newer runs the JavaScript checks.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
FOS_ENV=development .venv/bin/python server.py
```

Open http://localhost:5000 and create an account. Local development defaults to SQLite at `instance/fos.db`. In development, an unset secret creates a temporary random session key; restarting signs users out. Set a persistent `SECRET_KEY` to avoid this. Never put secret values in Git or documentation.

## Configuration and deployment

- `SECRET_KEY`: required outside explicit development mode. Use a long random secret from your deployment secret store. The former known development secret is rejected.
- `FOS_ENV=development`: local HTTP development only; enables development cookies and the direct-run debugger. Omit in deployment.
- `DATABASE_URL`: deployment database connection; defaults to local SQLite. Both `postgres://` and `postgresql://` URLs are supported.
- `PORT`: used by the checked-in Gunicorn deployment command.
- `SIMBRIEF_USER`: optional fallback identifier for release generation.
- `ADMIN_USERNAMES`: existing comma-separated admin provisioning setting; restrict its values to intended administrators.

The existing Railway configuration starts Gunicorn. Production must use HTTPS: session and remember cookies are Secure, HttpOnly and SameSite=Lax. Before deploying this update, ensure `SECRET_KEY` is set and `FOS_ENV` is not `development`. This work does not deploy the application.

For direct CLI deployments, upload a clean `git archive` of the desired commit. `.gitattributes` expands `.build-revision` to that archive's commit hash, preserving the displayed version without GitHub deployment metadata. Do not upload the working directory with unrelated local changes. Version resolution uses Railway's Git metadata first, local Git second, and the archive revision last. Check `/health` after deployment to verify the version actually running.

HTML responses include a session-specific CSRF token and cannot be cached. Native forms carry a hidden token; the shared browser request helper adds it to same-origin mutations. Existing open pages should be reloaded after this update. External API clients using session cookies must first GET `/login`, retain its cookies, and send the returned `csrf-token` meta value as `X-CSRF-Token` with mutations. The bundled upload scripts do this automatically.

## Validation

```sh
.venv/bin/python scripts/check_all.py
```

Runs Python regression scripts, template JavaScript checks and behavioral JavaScript checks. Tests use isolated temporary databases rather than the local application database. CI uses the same command. Mocked release tests do not validate live SimBrief service responses or actual PDF rendering.

## Pairing search

Schedule → Network searches both directions of the published route CSV across all operators and fleets. Filter by exact airport code, flight number, operator or fleet; text filters wait 700 ms after typing, while Search submits immediately. Results are paged in groups of 100. Times are published local timetable values, not live status or date-specific availability.

Trip check-in now shows a first-flight summary before activation and the recorded check-in timestamp afterward. Repeating check-in for the active sequence returns the existing record. Close the current trip before checking into another; per-flight fit-for-duty remains separate. This does not add calendar-date or crew-position selection.

Library and bid-layer searches wait for 700 ms without typing before submitting. Enter submits immediately. Existing results and the input remain visible while the request runs, and responses from older searches are discarded if typing resumes. Text composition also finishes before the timer starts.

## Disruption reports

MOT uses the first Fit for Duty signature recorded for each sequence duty day. All legs in that day share its report anchor; re-signing FFD or signing a later leg does not restart it. The next duty day starts with its own first FFD signature. Trip check-in and eFlight Plan signatures do not start this clock. The MOT log shows the recorded duty start, and unsigned days show a provisional scheduled MOT.

The timestamp is saved in the existing sequence data and converted to the first departure airport's timezone. Legacy days use the earliest surviving FFD timestamp; an earlier signature overwritten before this update cannot be reconstructed. Newly generated legs retain their duty-day identity to distinguish recurring flight numbers. Older undated legs still use the existing flight/route matching fallback. Importing a replacement sequence creates a new schedule record; this does not migrate historical sign-ins or implement the full HI117 scorecard.

For a departure delay, start directly on the flight row in Schedule → My Trip and tap **Delay**. Enter or review the new local departure, choose the standard IATA delay code, and add optional operational detail. The confirmation states the old and new time in local and Zulu. Authorization permanently stores `Delayed` status, the estimate, numeric/two-letter code, reason, author, timestamp and append-only delay history on the sequence leg and its generated flight record. The published departure remains unchanged. The disruption/recovery screen opens only after that authorization is saved; release documents cached before the delay are invalidated.

When the preceding pairing leg leaves a crew connection below operational MCT, the form proposes only the shortfall, up to CCI's 15-minute authority. Thus a 14:39 arrival before a 15:00 departure proposes 15:09, not 15:15. Code **95 RC — Late inbound crew rotation** is the default and can be replaced before authorization. The catalog uses standard IATA AHM 730/731 codes; airline-specific subcodes can be added separately if an authoritative company list is supplied.

For other events, use Schedule → My Trip → Report a Disruption, select the affected flight and event, and enter the local clock time at the displayed airport; diversions also require a known diversion airport. Save Disruption Report records the event in your own Messages without changing the pairing. Repeated identical reports are deduplicated.

Preview Recovery Options builds a proposed route. Review the planned and replacement flying before selecting Accept Reassignment. Editing the event invalidates previous results. Input drafts survive switching flights within the current page, but are not retained after a reload. Recovery uses the existing published pairing-day model and route network; reports do not contact an airline or external crew scheduling service.

Suggested Recoveries now compares complete routes for all four disruption types. It searches individual qualified legs, favors fewer additional duty days and earlier returns, and includes simpler routes and different connections. Up to eight suggestions are shown; planned-flying and manual next-flight choices remain available. Preview and acceptance recheck the same duty, block, sit and rest rules.

For 320 and 737, the sequence's original bid-pack qualification controls recovery: `/I` allows both `/D` and `/I`; `/D` allows only `/D`. Recovery does not require an international leg in an `/I` trip. The operator and fleet remain those of the source pack. Legacy records without a qualification default to domestic; records without fleet/operator metadata retain the NAC 320 domestic fallback.

Suggestions use a bounded search (two seconds, up to 4,000 expanded states, eight recovery legs and two extra duty periods), so they are not exhaustive or guaranteed optimal. They avoid repeated intermediate airports and retain the existing published-timetable model, including the three-hour domestic sit limit. A later same-day flight outside that limit may require rest. The initial pairing builder and legacy recovery search algorithms are unchanged.

Pairing construction uses a three-minute scheduling tolerance: 27 minutes for a nominal 30-minute connection and 57 minutes for a nominal 60-minute mainline international arrival. Disruption recovery is operational and therefore checks the full 30/60-minute MCT. Before moving a planned continuation to its next daily occurrence, CCI may apply only the delay required to make the connection legal, up to 15 minutes. An already-authorized schedule delay becomes that sequence's planned recovery departure; the underlying network schedule is not rewritten. Alternate flights are not silently held.

## Backups and change records

Follow `AGENTS.md`. Before editing existing files:

```sh
.venv/bin/python scripts/backup_files.py server.py CHANGELOG.md
```

Backups are local and Git-ignored under `.backups/<UTC timestamp>/<relative path>`. The helper retains the latest two prior snapshots per file; a file with only one prior revision has only one snapshot. It does not invent extra versions. Inspect the desired snapshot, back up the current working file, then restore from the selected snapshot. If restoring the older of two snapshots, copy it to a separate temporary location before backing up again, since rotation removes the oldest version.

Do not use this helper for database backups. A consistent database backup and a tested restore procedure are still required before changing a schema; no database migration is part of this update.

See `CHANGELOG.md` for completed work and `IMPROVEMENTS.md` for the remaining roadmap.
# HI117 completed-flight scorecard

For signed duty days, MOT is a dated latest OUT calculated backward from the
first-FFD instant plus the unaugmented Table B allowance. It subtracts remaining
actual/current estimated blocks and 30-minute connecting turns, ending at final
IN (not post-flight release). Home-base acclimation and no extension are assumed.
It displays departure-airport timezone/date and Zulu together. HI117 shows the
first FFD in the first airport's timezone and Zulu, FDP allowance and final-IN
deadline. Daily flight time over Table A suppresses the time with an exceeded
message. This is still not a full regulatory/contractual legality assessment.
Unsigned days retain the provisional published-pairing calculation.

The Overview card intentionally keeps the reference application's compact
`HH:MM (L)` presentation. Open **HI117 → View** for the dated timezone/Zulu
value and calculation basis. Overview flight tabs use the carrier's two-letter
IATA designator, station cards use three-letter IATA codes, and card clocks use
12-hour time with AM/PM.

### Automatic 30-minute turns

The pairing's `DLCL/DHBT` and `ALCL/AHBT` columns are local/home-base clocks.
The legacy field names `dep_z` and `arr_z` do not mean Zulu. Actual UTC OUT/IN
is compared with planned airport-local times using the airports' dated timezones.
Opening a flight recalculates derived estimates, including older cached delays.

Updating an inbound leg's estimate (including a SimBrief refresh), or recording
its completed arrival in HI117, recalculates connecting legs through the sequence.
The next estimated departure is no earlier than inbound arrival plus 30 minutes;
its arrival moves by the same amount, and the delay continues through subsequent
short turns. Published pairing times remain visible. The trip view labels these
estimates **30-min turn**, and Overview explains the adjustment. Newly generated
legs inherit the projection; the SimBrief form uses it when prefilling an empty
departure time. An improved inbound estimate can remove the automatic delay.

Across duty days, a late arrival consumes scheduled rest before moving the next
departure. The calculation uses the existing app's 10-hour release-to-report
minimum, plus published briefing/debriefing margins (fallback: 60/30 minutes).
Long layovers can absorb the delay. Completed legs and recorded FFD anchors remain
unchanged; unsigned first-leg report/MOT can follow a rest adjustment. This adjusts
app estimates, not an already filed external flight plan, and is not a full
recovery legality determination. Actual UTC dates preserve whole-day delays when
a dated plan exists; undated legacy patterns still require inferred calendar
alignment. Updates occur when source data is saved or the trip is opened.

Open a flight, then **HI117 → View** under Mandatory Off Time. Record that
flight's actual OUT and IN in four-digit Zulu time, such as `0935`. Dates default
to today in UTC; **Now** fills a time and date. An earlier IN clock defaults to
the following date and the block preview shows that explicitly; edit dates for
older or longer flights. Save OUT alone, then add IN on arrival. Only both times
count as completed flying. Saving again corrects the same record; **Clear times**
removes it from the totals. Updated subsequent legs/days appear below the form.
Generated
flights, FFD signatures and closing a trip do not automatically count as flown.
Record operating flights only, not cancelled flights or deadheads.

The scorecard shows recorded block time for the past 168 hours (informational),
672 hours (100-hour allowance), and 365 UTC calendar days including today
(1,000-hour allowance). Flights crossing a window boundary contribute only the
time inside it. Availability subtracts recorded completed time, not future
assignments. Missing earlier flying is not reconstructed; this is not a complete
FAR 117 compliance determination or a cumulative duty/rest log. Daily MOT and
first-FFD duty information remain below the totals. The scorecard does not yet
feed cumulative limits into recovery search.

Completion records use existing per-user Leg JSON, with no schema migration.
Completed legs cannot be deleted, and clearing the archive is blocked while
completion records exist, to preserve history. Explicitly clear a completion
before deleting it if the record was entered in error. Regenerating a matched
leg preserves its completion record.
