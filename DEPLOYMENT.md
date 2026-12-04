## 2026-12-02 — One release control; stale release opens the regenerate page

- Generate Release and Regenerate Release & TPS are one control. An unforced request returns the cached release, so once one existed the Generate button did nothing while sitting beside the button that did — two controls for one decision. A single button now takes its label and its force flag from whether a release is on file ("Generate Release" / "Regenerate Release & TPS"), set on page load from the same metadata that paints the generated-at line.
- A release built from a superseded OFP now says so on Overview and opens the Release view, where the paste-perf and regenerate controls are, rather than leaving a document that reads as current. It only prompts: nothing is regenerated or discarded, which is the point of retaining releases rather than deleting them on sight. It fires at most once per page load and does nothing when SimBrief is unreachable.
- /simbrief-api/generated-at now returns the OFP's flight number, origin and destination alongside its timestamp, and the staleness prompt requires them to match this leg. A SimBrief account holds one OFP — whichever flight was dispatched last — so a timestamp-only comparison would have read the NEXT flight's plan as a replan of this one and sent the pilot to the regenerate page for every earlier leg. Same identity leak _ofp_is_this_leg() closes on the generation path.
- Changed server.py only. Backup: .backups/20261202T152725336784Z-release-retention/server.py.pre-buttons. No schema or data migration, no change to release generation, retention or invalidation.
- Validation: 18 resolver/multi-paste/packet-link checks and the CSRF client check pass locally and in the isolated production bundle; rendered template JavaScript passes; full scripts/check_all.py shows the same eleven pre-existing failures as the unmodified tree and no new ones. The freshness probe was exercised with the SimBrief fetch mocked and returns the identity fields. The merged control was verified in the rendered template: one generate button, no regenerate button, label switching present. The staleness prompt itself is NOT verified against live SimBrief state — it depends on a real replan of a leg whose release is on file, which no local test can produce.
- Stage /private/tmp/cci-onebtn-*, cci-onebtn-2026.12.02.1, over the verified cci-calendar-2026.11.30.1 baseline with task-only patches; the unfinished layover/rest editor is excluded by reverse-applying its three server.py hunks, verified by symbol.

Deployment verified: `4c7d2087-146d-4470-b412-6bb10c0f9288` Railway SUCCESS; public /health returned status ok and exact `cci-onebtn-2026.12.02.1`. Reload the app to pick up the client change. Rollback `7685a675-44ba-4a35-941c-a8a58d868a8e` restores cci-retention-2026.12.02.1 and keeps the release-retention work; `a5075042-b4c5-4aab-8407-c1b97a511753` returns to the pre-session baseline. Record backup: .backups/20261202T152725336784Z-release-retention.

## 2026-12-02 — Keep generated releases, TORA list, multi-result pastes, session-token refresh

- Generated releases no longer vanish on revisit. Rebuilding a leg onto an existing row dropped its cached release unconditionally, and opening any flight re-runs leg generation — so leaving a flight and coming back, or opening it on another device, threw away a release the pilot had already generated. Invalidation is now scoped to a change of flight IDENTITY (flight number, origin, destination, date), which is what the release is built from and what _ofp_is_this_leg() matches an OFP against; refreshed estimates, gates, turn times and signatures no longer discard it. Deliberate invalidations are unchanged: authorising a delay, Delete Flight and Clear Archive still remove the cached release. Releases already lost cannot be recovered.
- Release retention is 30 days as a FLOOR, not a read-time expiry: nothing filters what a lookup returns, so a release inside the window cannot disappear. A separate prune clears rows genuinely past the window, scoped to the signed-in pilot, and runs only on the generation path — never on a read, which is the class of bug above. It swallows its own errors so housekeeping cannot fail a generation.
- Declared TORA per intersection is listed under the runway picker and populated on load, so it is readable before leaving for SimBrief's takeoff performance calculator. No displacement is offered: CCI's full-length figure and SimBrief's differ by about 20 ft at KMIA 08R, and a displacement computed from the wrong one returns a TORA outside the 15 ft match tolerance, breaking the paste it would be setting up.
- Up to five calculator results may be pasted together, separated by their own TAKEOFF PERFORMANCE headers. Each is resolved and applied to its own row with its own thrust pass, since flex, N1/EPR and the SFP bump test all depend on that result's own OAT, QNH and assumed temperature. Each pasted intersection now claims its own TPS row; previously only the most restrictive intersection had one, so a second would have failed the release. Two results aimed at the same row are refused, as are more than five, a mismatched airport, and results at different thrust ratings — a TPS carries one rating, and without that guard the last paste silently re-rated the whole sheet.
- A full-length runway with no solution at the sheet's rating now shows its own pasted intersection's figures instead of only RQST NEW TPS, declared in AIRPORT NOTES as "RWY nn SHOWS nnX INTXN DATA". The substitution is only ever intersection to full length, never the reverse: those figures were computed on less runway and are conservative on more. A runway with no pasted intersection to borrow from still reads RQST NEW TPS, which remains correct — the rating equivalence search (equivalent N1 at a lower assumed temperature, or no assumed temperature) is unchanged, and at KMIA 22K tops out at 93.1 N1 where 08R needs 93.3 and 26R needs 94.1.
- "Your session changed or expired" is fixed. static/csrf.js captured the page token once at load, so when the session cookie lapsed and the remember-me cookie re-authenticated with a new token, every mutation from the open page failed until the pilot reloaded by hand. A stale-token 403 now fetches the live token from a new GET /csrf-token and retries once; a genuine authorization 403 is passed straight through and there is no retry loop. The endpoint is readable same-origin only — no CORS headers are set anywhere in this app.
- Generating a release now returns to Overview with a toast rather than waiting for a tap on Continue to Flight. The read-only path that runs after signing is excluded so it cannot move the view unexpectedly.
- Fixed a regression introduced with multi-result pastes: the packet-link check compared the whole list of pasted scenarios against a single row's scenario, so any paste was refused with "The overridden TPS could not be linked to this release's packet." It now requires every pasted result to be traceable to a row, which is stricter than the original single-match form.
- Changed server.py, write_tps_section.py, dispatch_tps_override.py, security.py, static/csrf.js, scripts/check_all.py and scripts/check_deploy_bundle.py. New tests/test_intersection_resolve.py, tests/takeoff_scenario_preview.cjs and the extended tests/csrf_client.cjs. Backups: .backups/20261202T014504985467Z-intersection-resolve, .backups/20261202T023244073690Z-override-link, .backups/20261202T152725336784Z-release-retention. No schema or data migration.
- scripts/check_deploy_bundle.py now refuses a bundle missing requirements.txt, Procfile or railway.json. It boot-checks against the local venv, where every dependency is installed, so it could not otherwise catch a bundle that would build an image without them — which took production down earlier (recorded below).
- Validation: 18 resolver/multi-paste/packet-link checks, the preview renderer check and the extended CSRF client check pass locally and in the isolated production bundle; rendered template JavaScript passes. Full scripts/check_all.py shows the same eleven pre-existing failures as the unmodified tree and no new ones. The release-retention behaviour was exercised directly against a temporary database: a revisit that changes only estimates, gate and FFD keeps the release; a changed city pair drops it; 29 days old survives the prune and 31 days does not. Signed-in production UI remains unexercised — no release was generated or TPS rendered against production.
- Stage /private/tmp/cci-release-retention-*, cci-retention-2026.12.02.1, built over the verified cci-calendar-2026.11.30.1 baseline with task-only patches. The unfinished layover/rest editor in the working tree is excluded: its three server.py hunks were reverse-applied out of the staged file (verified by symbol: propose_layover_edit, openLayoverEditor, trip-layover-editor and extend_layover are all absent), and the bundle's pairing_edit.py is the verified baseline copy. The release label was shortened from cci-release-retention-2026.12.02.1 because _resolve_app_version only accepts labels up to 32 characters and silently reported "dev" instead; caught by the bundle boot check before upload.

Deployment verified: `7685a675-44ba-4a35-941c-a8a58d868a8e` Railway SUCCESS; public /health returned status ok and exact `cci-retention-2026.12.02.1`. Preceded this session by `151be06e-ae65-4aa3-a6a1-588e58e9369d` (cci-tora-multi-2026.12.01.1) and `1436c668-78e7-44c5-9614-1e60036b9f28` (cci-override-link-2026.12.01.1), both SUCCESS and both verified against public /health at the time. Rollback `a5075042-b4c5-4aab-8407-c1b97a511753` restores cci-calendar-2026.11.30.1 and removes every change above; restoring source from the backup directories is the finer-grained alternative. Reload the app to pick up the client changes, and regenerate saved releases and TPS output for the intersection and multi-paste behaviour. Record backup: .backups/20261202T152725336784Z-release-retention.

## 2026-12-01 — Resolve shared-taxiway intersections and rebuild the scenario preview

- One intersection reached by several taxiways now resolves instead of reading as ambiguous. KMIA 08R has L2 and M2 entering the same point at the same 9,189.6 ft TORA, grouped as 08RX because they are interchangeable. calculator_intersection counted the (group, taxiway) pairs rather than the distinct groups, so a correct paste for that intersection looked like two candidates. Two different groups sharing a TORA (L3 in 08RY, M3 in 08RZ) still raise, and a taxiway in no group (JJ) is still refused.
- The pasted departure point is resolved whether or not a taxiway is picked. SimBrief writes the displacement into the RWY field, as "RWY 08R/-1316", which was parsed into runway_shift and then ignored because resolution only ran when the Intersection selector was set. The preview and the packet now use the same resolver, so a bad paste is refused at paste time rather than at generation.
- Consequence of both: the plan's full-length runway row is preserved. A resolved intersection scenario lands on the 08RX row and runway 08R keeps the planned 175.3T/V1 140; previously the scenario replaced the full-length row with intersection numbers while the real intersection row kept stale planned data. On production, where the binding is absent entirely, every pasted intersection silently took the full-length row.
- Scenario preview rebuilt. The departure point gets a header naming the resolved identifier, every taxiway reaching it, and the length used against the full runway with a proportional bar; remaining fields are grouped Weights/Speeds/Configuration/Conditions with a computed weight margin, and absent optional fields (VREF40, stop margin) are omitted rather than shown blank. The card states which TPS row the result applies to and that the full-length row keeps the plan — previously unstated, which is why a wrong match was invisible. Selector placeholders read "Detect from result". No change to the printed TPS sheet.
- /fos/<id>/takeoff-preview additionally returns full_lengths (TORA per runway) so the preview can show the intersection length against the whole runway without client-side arithmetic.
- Changed write_tps_section.py, server.py, dispatch_tps_override.py and scripts/check_all.py. New tests/test_intersection_resolve.py and tests/takeoff_scenario_preview.cjs have no prior version. Backups: .backups/20261202T014504985467Z-intersection-resolve (write_tps_section.py, server.py, dispatch_tps_override.py, CHANGELOG.md, DEPLOYMENT.md, .claude/launch.json). No schema or data migration. runway_index.dat is unchanged from the committed revision; production already carries the 12 KMIA 08R entries.
- Validation: 9 new resolver checks and 1 new renderer check pass locally and in the isolated production bundle; rendered template JavaScript passes. Full scripts/check_all.py run shows the same 11 pre-existing failures as the unmodified tree (10 Python suites needing untracked NACCloseout.operational_clock, plus pdf_pinch.cjs), with no new failures. Reproduced the original defect from the reported KMIA 08R paste before fixing and confirmed the corrected resolution for the bare shift and for L2 and M2 explicitly. Row-level behaviour asserted directly: full-length row retains planned MTOW and V-speeds. Signed-in production UI and on-device layout are unverified; no release was regenerated during validation.
- Stage /private/tmp/cci-intersection-sstTmChE, cci-intersection-2026.12.01.1, built over the verified cci-calendar-2026.11.30.1 baseline with task-only patches. The unfinished layover/rest editor present in the working tree is excluded: its four server.py hunks were reverse-applied out of the staged file, leaving exactly the ten in-scope hunks, and the bundle's pairing_edit.py is the verified baseline copy without extend_layover. Regenerate saved releases and TPS output to pick up the corrected intersection rows.
- Incident during this deployment: the first upload (11bc725a-57f8-44a8-b343-2b01898e24b9) CRASHED and production returned 502 for roughly four minutes. The bundle omitted requirements.txt, Procfile and railway.json because the previous stage directory was read as a complete deployable bundle; `railway up` uploads the bundle as the entire build context rather than overlaying the running image, so Railway built an image with no dependencies and gunicorn died on `import airportsdata`. check_deploy_bundle.py did not catch it: it boot-checks against the local venv, where every dependency is already installed. Recovered by copying the three build files into the bundle and redeploying as dcb97f75-6fb1-43ab-9504-faadcca73e78; all three predate the verified baseline (2026-10-25, 2026-08-17, 2026-10-19), so no build configuration changed. No data was written or lost during the outage; the database was untouched.
- scripts/check_deploy_bundle.py now refuses a bundle missing requirements.txt, Procfile or railway.json when the working tree has them, and notes when a bundled copy differs. Verified both ways: removing requirements.txt from the validated bundle raises, and the shipped bundle still passes.

Deployment verified: `dcb97f75-6fb1-43ab-9504-faadcca73e78` SUCCESS after the failed first attempt recorded above; public /health returned status ok and exact `cci-intersection-2026.12.01.1`. Nine new resolver checks and one new renderer check passed locally and in the isolated production bundle; rendered template JavaScript passed; full check_all.py showed the same eleven pre-existing failures as the unmodified tree and no new ones. Signed-in production UI was NOT exercised — the live app requires sign-in and no release was regenerated or TPS rendered on production, so the corrected intersection rows and the rebuilt preview card are unverified against a real signed-in session. Rollback `a5075042-b4c5-4aab-8407-c1b97a511753` (restores cci-calendar-2026.11.30.1 and removes this change) or restore source from .backups/20261202T014504985467Z-intersection-resolve. Record backup: .backups/20261202T014504985467Z-intersection-resolve.

Deployment verified: `a5075042-b4c5-4aab-8407-c1b97a511753` SUCCESS; public /health returned status ok and exact `cci-calendar-2026.11.30.1`. Four new regression checks passed locally and in the isolated production bundle; two existing rollover regressions and staged startup/version passed. Local preview restarted with the correction. Stage `/private/tmp/cci-calendar-release-xn9xv6g4` contains only the parser change, new tests, docs and version over the verified production baseline; unfinished rest-editor changes are excluded. No production pairing data was changed. Imported D/A text is preserved. Signed-in production UI not exercised. Rollback `97527b5f-c48e-413f-aec5-0cb299c12068`. Record backup: .backups/20261201T032614214630Z-calendar-verified.

## 2026-11-30 — Correct overnight release calendar label

- Follow station-local chronology between connected legs rather than counting an imported overnight marker and the same midnight again. Sequence 193484's MSP–TUS arrival and 01:21 release are on calendar day 2. First-leg day markers continue to preserve rest-day gaps. No pairing records, actual OOOI, rest durations or Overview UI changed.
- Changed pbs_parser.py, CHANGELOG.md and DEPLOYMENT.md; new tests/test_calendar_release.py has no prior version. Backups: .backups/20261201T032419645389Z-calendar-release. No schema migration. Restore pbs_parser.py from that backup or redeploy 97527b5f-c48e-413f-aec5-0cb299c12068 to roll back.
- Validation and deployment pending. The separate rest-duration editor remains local and is excluded from this release.

Deployment verified: `97527b5f-c48e-413f-aec5-0cb299c12068` Railway SUCCESS. Public health returned status ok and exact version `cci-pairing-n1-2026.11.30.1`. Final bundle startup and 53 focused staged checks passed; local editor review/apply retained recorded-flight count and regression tests retained exact OOOI. No signed-in production edits or release regeneration were performed. Reload the app for the editor; regenerate saved releases/TPS for the N1 correction. Existing MD-11 provisional-source limitation remains. Rollback: `7bf18e1b-43b2-42d1-96d8-f234fafaa79e`. Record backup: .backups/20261130T214939892625Z-pairing-n1-deployed/.

## 2026-11-30 — Pairing editor review and calculated A32F/MD-11 N1

- Pairing workspace adds Edit upcoming flight and Replan remaining pairing actions, recorded-flight count/locks and a responsive editor sheet. Timetable or station-local manual times lead to a revised-itinerary review, legality acknowledgement when needed, and explicit Apply. Changes invalidate the displayed preview; per-preview identity and pairing revision reject older proposals. Single-leg replacement still truncates subsequent planned flying, disclosed in the review; use Replan remaining pairing for a full replacement remainder. Upcoming-flight preparation skips locked flying. Missing home-base clocks no longer display undefined.
- Server guards preserve every recorded prefix, including partial OOOI, old records using the flight-number column, and conservative matching for ambiguous historical flights. Recheck at apply, guard both recovery-accept paths, lock trip date after recorded flying, and preserve kept-leg metadata/FFD day anchor through rebuild. No Leg history or actual OOOI is deleted or rewritten by pairing edits. Actual corrections remain in HI117.
- Performance paste now computes A32F/MD-11 thrust from pasted OAT, pressure altitude, selected temperature, bleed/APU, anti-ice and rating inputs through the existing thrust tables. Exact engine designation can be recovered from OFP XML or recognised pasted aircraft description. No pasted N1 is required or added to the parser. Provisional settings keep their star; unsupported combinations remain XXX. The existing MD-11 CF6 grid is provisional, not newly validated performance data. Regenerate saved TPS/releases to update stored output.
- Changed server.py, pairing_edit.py, dispatch_tps_override.py (provisional-format flag), write_tps_section.py, static/overview.css, tests/test_dispatch_tps_override.py, tests/pairing_edit_client.cjs, README.md, CHANGELOG.md and DEPLOYMENT.md. New tests/test_pairing_logged_edits.py has no prior version. Initial backups .backups/20261130T213519691309Z-pairing-n1/; subsequent timestamped editor-controls, pairing-validation, a32f-md11-n1, calculated-n1-only, n1-engine-resolution, legacy-log-identity and retained-leg-metadata directories preserve refinements. Docs .backups/20261130T214821579698Z-pairing-n1-docs/. No schema or data migration; no production flight mutations during verification. Overview layout remains unchanged.
- Validation: 63 local focused Python checks across separately isolated suites; 53 staged checks passed (6 log-preservation, 1 edit flow, 12 rebuild, 31 recovery, 1 trip-calendar, 2 A32F/MD-11 thrust paths). Real-table regressions cover A319/A320/A321/MD-11 without N1 in the paste; supported nonprovisional packet N1 checked. Existing provisional star handling in packet conversion is unchanged. Editor failure/success client checks and rendered JavaScript syntax passed. Local browser reviewed a 3-day sample, locked 2 recorded flights, opened manual editor, previewed and applied the final unrecorded leg, and showed both recordings retained. Physical-device layout, production edits and production regeneration are unverified.
- Stage /private/tmp/cci-pairing-n1-44u_r8wl, cci-pairing-n1-2026.11.30.1, based on verified cci-screen-style package with task-only patches. Production's earlier dispatcher signature lacks a locally pending intersection argument, so the provisional flag was added to its existing signature rather than deploy unrelated intersection changes. Pending local intersection/picker changes and timetable edits remain excluded. Staged startup/version passed. Deployment pending; rollback 7bf18e1b-43b2-42d1-96d8-f234fafaa79e or restore source backups.

Deployment verified: `7bf18e1b-43b2-42d1-96d8-f234fafaa79e` Railway SUCCESS. Public health reported status ok and `cci-screen-style-2026.11.30.1`; live overview.css matches the reviewed staged bytes. Source changes are confined to appended non-Overview CSS. Browser computed appearance of 207 flight Overview elements matched its pre-change baseline; Home/Overview launcher selectors are excluded. Local/staged checks passed as recorded below. Signed-in production layouts and physical-device breakpoints remain unverified. Rollback: `3c0e8090-49cd-4b9f-b8a1-4973d8bdd622`. Record backup: .backups/20261130T213126248940Z-screen-style-deployed/.

## 2026-11-30 — Reference controls and cards outside Overview

- Applied scoped CrewLogSync-reference styling to non-Overview screens: larger grouped cards, consistent row spacing/type, filled rounded fields, pill action buttons, and segmented Schedule/library tabs. Covers Settings, Schedule/Library/Layers/Network, Messages, Docs, More, fleet/station/recovery/release screens and rounded PDF toolbar controls. Existing HI117 design, blue release action and bottom FFD notices retain their specific styles. Theme uses existing semantic Light/Dark/Auto colours. No new subline explanations.
- Overview and the Home/Overview launcher are excluded. Existing stylesheet bytes are preserved as a prefix; all additions target non-Overview views. Browser comparison of 207 Overview elements in the same visible state found no computed appearance changes. No server logic, schema, data or navigation changes.
- Files: static/overview.css, README.md, CHANGELOG.md and DEPLOYMENT.md. Source/docs backup .backups/20261130T212811285515Z-nonoverview-ui/; refinement .backups/20261130T212905947819Z-overview-exclusion/; record backup .backups/20261130T213005668851Z-screen-style-docs/. Restore the prior CSS or redeploy 3c0e8090-49cd-4b9f-b8a1-4973d8bdd622 to roll back. No new project files.
- Validation: 11 focused Python checks, live FFD, pairing search and network client checks passed. Browser reviewed Settings, Schedule/library empty-state layouts, and dark semantic colours; original Light preference restored. Populated production trips, all responsive breakpoints and physical devices remain unverified. No production flight data was written.
- New scoped stage /private/tmp/cci-screen-style-1tbefpk4, cci-screen-style-2026.11.30.1, based on verified production package with only stylesheet and version changed. Final staged startup and deployment pending.

Final deployment verified: `3c0e8090-49cd-4b9f-b8a1-4973d8bdd622` Railway SUCCESS. Public health returned status ok and `cci-bottom-ffd-2026.11.30.1`. Isolated startup/version and eleven focused tests passed; rendered template syntax and live FFD client checks passed. Local browser confirmed the compact blue action and fixed bottom notice above navigation. Physical-device safe areas and signed-in production PDF opening remain unverified. No production flight data written. Record backup: .backups/20261130T212608350427Z-bottom-ffd-deployed/.

## 2026-11-30 — Compact blue release action; bottom FFD notices

- User refined the prior bar design: Generate / Regenerate Release is now 48px and blue. Red unsigned-FFD notices are fixed above bottom navigation in both All Commands and PDF screens. Reserved content padding keeps final rows/pages reachable. Existing signed-state visibility and download enforcement remain unchanged. Saved Release overview row remains removed.
- Changed server.py (stylesheet v17), static/overview.css, README.md, CHANGELOG.md and DEPLOYMENT.md. Backup .backups/20261130T212343876179Z-bottom-ffd/ and .backups/20261130T212453436663Z-bottom-ffd-docs/. No schema or production data changes.
- Validation: live FFD client checks passed. Browser measured blue button at 48px, red notice fixed with 16px separation above navigation, and PDF notice sharing fixed positioning. Rendered template syntax and isolated startup/focused checks recorded with final deployment. Actual PDF opening and physical-device safe areas remain unverified; prior PDF test mock limitation remains recorded above.
- Stage /private/tmp/cci-bottom-ffd-lmy4oosu, cci-bottom-ffd-2026.11.30.1, task-only patch on the prior scoped bundle. Deployment pending. Rollback to pre-bars production 45388109-a219-47be-a7cb-4497df8e2a2c or restore source backups.

## 2026-11-30 — Release action and FFD bars

- Removed the Saved Release row from Overview Preflight Docs. Saved Docs and All Commands remain; Open Saved Release remains in All Commands. Generate / Regenerate Release now uses a 64px green pill bar. Unsigned FFD notices in All Commands and the PDF viewer use matching red rounded bars and concise wording. Visibility and existing FFD/download enforcement are unchanged.
- Changed server.py, static/overview.css (cache version 16), README.md, CHANGELOG.md and DEPLOYMENT.md. Backups .backups/20261130T212140206797Z-release-bars/ and .backups/20261130T212254947467Z-release-bars-docs/. No schema or data migration.
- Validation: 11 focused Python checks, rendered template JavaScript syntax, and live FFD client checks passed. Browser confirmed removed overview row and green/red 64px rounded bars; PDF banner computed radius matches. Full PDF pinch script reports container.getBoundingClientRect missing in its render mock; reproduced against the unchanged pre-task server, so it is a pre-existing test-harness limitation. Actual PDF opening in the sample preview was not exercised. No production flight data written.
- Stage /private/tmp/cci-release-bars-gnofdg0y, cci-release-bars-2026.11.30.1, based on verified native-HI117 production package with task-only server patch and CSS. Final staged checks/deployment pending. Rollback deployment 45388109-a219-47be-a7cb-4497df8e2a2c or restore source backups.

Deployment verified: `45388109-a219-47be-a7cb-4497df8e2a2c` reached Railway SUCCESS. Public `/health` returned status ok and exact version `cci-hi117-native-2026.11.30.1`. Final isolated startup/version and 19 focused tests passed. Local browser verified the native page, appearance inheritance and aligned Limits & duty disclosure. Signed-in production visuals and physical-device scrolling were not exercised. No production flight data was written by these verification checks. Rollback: `46a05d9a-62fb-4749-8a2f-137d16aff0a5`. Final record backup: .backups/20261130T212028851589Z-hi117-native-deployed/.

## 2026-11-30 — Align the HI117 limits row

- Replaced the oversized, detached duty disclosure with a rounded “Limits & duty” row aligned to the monthly cards, smaller spacing and a chevron. Loading HI117 directly now initializes existing FAR117 metrics and correction controls as well as the monthly list.
- Changed server.py, static/flight_log.css, CHANGELOG.md and DEPLOYMENT.md. Backups .backups/20261130T211820745479Z-hi117-duty-row/ and .backups/20261130T211904664925Z-hi117-duty-record/. No schema changes. Browser verified native page, light appearance, revised label and working expanded metrics/OOOI controls. Nineteen focused tests and JavaScript syntax passed; final-stage checks/deployment pending. Physical-device layout remains unverified. Stage /private/tmp/cci-hi117-native-q38n1cs8, cci-hi117-native-2026.11.30.1. Rollback to deployment 46a05d9a-62fb-4749-8a2f-137d16aff0a5 for the prior iframe implementation, or restore source backups.

## 2026-11-30 — Keep the HI117 look; remove the embedded window

- Preserved the approved monthly-card/flight-list design and moved its markup into the normal HI117 screen. Removed the iframe, fixed viewport height and standalone HTML route/template. HI117 uses the page scroll and inherits MobileCCI Light/Dark/Auto colours. Scoped all flight-log CSS and event handling to #hi117-log; no app-wide restyling was introduced by this correction. LogTen remains absent. No schema/data migration.
- Changed server.py, flight_log.py, static/flight_log.js, static/flight_log.css, tests/test_flight_log.py, README.md, CHANGELOG.md and DEPLOYMENT.md; deleted templates/flight_log.html. Prior versions including deleted template: .backups/20261130T211613208908Z-native-hi117/; documentation: .backups/20261130T211757293005Z-hi117-native-docs/. Restore those files to roll back locally.
- Validation: 19 focused tests passed; regression asserts native markup with no HI117 iframe and no standalone logbook page. JavaScript syntax passed. Browser inspection verified one page, zero HI117 iframes, visible page overflow, light-mode background through existing Appearance controls; Auto restored. Physical-device scrolling remains unverified.
- New isolated bundle: /private/tmp/cci-hi117-native-q38n1cs8; version cci-hi117-native-2026.11.30.1. Based on the prior task bundle with only this correction overlaid; unrelated working changes and timetable remain excluded. Final staged checks and production verification pending.

## 2026-11-29 — Final HI117 reference layout; no LogTen

- User clarified that CrewLogSync is a graphical reference for MobileCCI, requested the HI117 scorecard itself use that page layout, and excluded LogTen. Replaced the extra popup launcher with the direct HI117 flight list: black background, segmented Home/Flights, month heading, rounded totals/flight cards and validation indicators. Actual/scheduled/greater-of counts show incomplete data only. OOOI detail sheets retain station-local alongside GMT, PF/PM, crew, aircraft, gates and notes. FAR 117 limits, legacy OOOI corrections and duty information remain expandable below. No separate companion navigation, LogTen controls, export routes, mappings or export-status fields remain in this implementation. Earlier rollout notes below are superseded. No production flight edits or database migrations were performed.
- Reduced explanatory sublines in Home, Settings, HI117 and release confirmation; shortened flight-log help while keeping warnings, UTC labels, limits and dynamic operational status. Files: server.py; new flight_log.py, templates/flight_log.html, static/flight_log.js, static/flight_log.css, tests/test_flight_log.py; README.md, CHANGELOG.md, DEPLOYMENT.md. Initial files have no previous project version; removed draft companion files remain locally recoverable. Source backup .backups/20261129T231732845306Z-companion/; revisions .backups/20261129T232604705687Z-remove-logten/, .backups/20261129T232734593317Z-hi117-direct-layout/, .backups/20261129T232804898494Z-concise-ui/ and latest timestamped row-polish backups; docs .backups/20261129T232901004428Z-hi117-final-docs/. Restore server and remove new files to roll back locally.
- Validation: 19 focused tests passed after removal of LogTen, including endpoint absence and account isolation. JavaScript syntax passed. Browser inspection showed the direct HI117 monthly view; detail inspection verified missing airborne/taxi values remain blank. Final staged tests/startup and deployment verification pending. Physical-device layout remains unverified; visual reference adaptation is not a pixel-for-pixel claim.
- Final stage /private/tmp/cci-hi117-reference-wn5sd9ws, version cci-hi117-ui-2026.11.29.3. Task-only server patch applied to the verified production baseline package, preserving its timetable and excluding unrelated working changes. General preflight's working-timetable comparison was intentionally not applied because this task does not change the timetable; isolated startup is checked separately. Rollback to pre-task production fc874470-f776-4eac-bd3c-f7f4319a029b.

## 2026-11-29 — HI117 flight log popup

- CrewLogSync's six supplied screenshots are UI references for MobileCCI, not a request for a separate app. Added an HI117 popup with structured account-owned flight retrieval, monthly actual/scheduled/per-leg greater-of block totals and known-count labels, editable OOOI through the existing correction endpoint, station-local dates beside GMT, PF/PM, crew, aircraft/type mappings, gates and LogTen preparation. No PDF import is required. Missing actual/airborne/taxi times stay unknown.
- Files: server.py; new flight_log.py, templates/flight_log.html, static/flight_log.css, static/flight_log.js, tests/test_flight_log.py; README.md, CHANGELOG.md, DEPLOYMENT.md. The temporary separate companion screen was removed before deployment. Original source/docs backup: .backups/20261129T231732845306Z-companion/; removed draft files and revised server: .backups/20261129T232325369425Z-hi117-scope/; record backup: .backups/20261129T232413221546Z-hi117-record/. New files have no prior project version. No schema change or migration.
- Validation: 19 focused Python tests passed, including existing OOOI/HI117 regressions, missing actuals, overnight block/air/taxi calculations, per-leg greater-of and account isolation. JavaScript syntax passed. Browser observation verified the popup inside HI117 and blank air/taxi with export disabled for missing OFF/ON. Physical-device layout and installed LogTen acceptance remain unverified.
- LogTen mechanism verified against https://github.com/Coradine/logten-api, v2.0.2: percent-encoded addEntities URL and persistent UUID flight_key for updates; autofill disabled. Saved status means prepared/unconfirmed, never confirmed imported. Export requires complete valid OOOI, crew, role, stations and aircraft. Locked LogTen flights cannot be updated. Aircraft mappings/name preferences remain browser-local; flight details are account-persisted in existing leg JSON. Gate values are editable; optional automatic gate/fuel remarks and crew-history notes are not implemented.
- Stage: /private/tmp/cci-hi117-flight-log-js6i1465, based on the currently live cci-standalone-tps-2026.11.28.1 bundle, preserving its timetable and excluding unrelated pending picker edits. The general bundle preflight rejected the older timetable versus the working workbook; we intentionally retain the production-baseline workbook rather than deploy an unrelated timetable change. Isolated final-stage checks and deployment pending. Rollback: fc874470-f776-4eac-bd3c-f7f4319a029b, or restore backed-up server and remove new files.

## 2026-11-28 — Select the departure intersection before pasting

- The takeoff editor filters taxiways by selected runway, shows the expected TORA, and validates the pasted calculator result against the choice. The same selection is used for preview and release generation. Browser drafts retain the runway, taxiway and pasted text.
- Updated `server.py`, `write_tps_section.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `DEPLOYMENT.md` and `CHANGELOG.md`. Restore prior copies from `.backups/20261128T082544Z-tps-departure-picker/` to roll back. No schema change.
- Ten TPS and release checks and dispatch prefill passed in the isolated bundle. Rendered JavaScript syntax and selector, paste, reload and clear behavior passed locally. Staged `cci-tps-departure-picker-2026.11.28.1` at `/tmp/cci-tps-picker-upload.JGKj9b`. Railway could not resolve `backboard.railway.com`, so the upload stopped before transfer. Production health remains unverified.

## 2026-11-28 — Label pasted intersection takeoff solutions

- A pasted SDF 17L result from taxiway D prints as 17LX. Airport Notes identify D and the DECS takeoff configuration carries the exact taxiway and TORA. The calculator result replaces the intersection row and preserves the independently generated full-length runway solution.
- Updated `dispatch_tps_override.py`, `write_tps_section.py`, `takeoff_payload.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Restore prior copies from `.backups/20261128T082046Z-tps-intersection-override/` to roll back. Regenerate saved releases to update their TPS. No schema change.
- Nine calculator and release checks passed locally and in staging, including the SDF MD-11 example with explicit taxiway and indexed TORA. Staged `cci-tps-intersection-2026.11.28.1` at `/tmp/cci-intersection-upload.LBuDbr`. Railway upload stopped before transfer because `backboard.railway.com` did not resolve. Live health was unverified.

## 2026-11-28 — Stage standalone flight and takeoff editor deployment

- Prepared `cci-standalone-tps-2026.11.28.1` at `/tmp/cci-standalone-upload.2FzZGU` for Railway production `mobilefos`. The isolated bundle overlays the standalone workflow and current MD-11 release dependencies onto the prior package. Eight staged Python checks and dispatch prefill passed.
- Railway uploads stopped before transfer because `backboard.railway.com` could not resolve in the agent environment. No new deployment ID was returned and live health could not be verified.
- Recorded production deployment as the default for completed runtime changes in `AGENTS.md`. Updated `AGENTS.md`, `DEPLOYMENT.md` and `CHANGELOG.md`. Restore prior copies from `.backups/20261128T075503Z-standalone-deploy/` to roll back the documentation. The stage is new.

## 2026-11-27 — Stage MD-11 TPS deployment

- Prepared `cci-md11-tps-2026.11.27.1` at `/tmp/cci-md11-upload.nVQzc9` from the current workspace runtime and timetable because the previous complete production stage was unavailable. The bundle includes current runtime changes.
- Isolated startup and health, six LOADPLAN checks, the CZR availability regression and the FMC isolation check passed. Railway upload from Codex stopped at DNS resolution. No production upload completed. Current production and rollback reference is `e5fa5199-17b4-4ba8-bd5e-32d0a892f49b`.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261128T033238Z-md11-deploy-stage/`. The temporary deployment bundle is new.

## 2026-11-22 — Preserve second-leg timetable endpoints

- Network Search, the route map, and pairing generation now use the listed second-leg airports. Blank endpoint cells fall back to the reverse route.
- Updated `pairing_engine.py`, `network_search.py`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Restore from `.backups/20261122T085340Z-triangle-legs/` to roll back.
- Verified all three segments of MIA–MAO–UIO–MIA against the saved workbook, plus seven Network tests and staged startup. Railway deployment `e5fa5199-17b4-4ba8-bd5e-32d0a892f49b` reached SUCCESS and health reported `cci-triangle-legs-2026.11.22.1`. Signed-in production behavior was not checked. Rollback is `88c05f04-d3d0-4bc4-902d-d95b89612792`.

## 2026-11-22 — Deploy saved pairing removal and route lookup

- Railway deployment `88c05f04-d3d0-4bc4-902d-d95b89612792` reached SUCCESS. Production health reported `cci-route-pairings-2026.11.22.1`, both network assets matched the verified stage, and the pairing lookup required sign-in. Signed-in checks ran locally.
- Rebuilt the runtime bundle from the workspace because the previous stage was unavailable. The bundle includes the current fallback timetable and cargo support. The first build failed because the Courier installer was missing from the stage. The retry included the installer. No workbook sync or schema change was performed.
- Rollback deployment is `395628e8-cc5a-4cad-9298-3d957df58032`. The deployment notes and changelog have prior copies in `.backups/20261122T084437Z-route-pairings-deploy/`.

## 2026-11-15 — Deploy TPS paste field fixes

- Stop margin accepts grouped digits and feet units. Unavailable optional stop margins no longer reject the paste. 757/767 engine identification can use the pasted aircraft description if the release engine is unrecognized. An explicit EPR takes precedence over the matching table for EPR-rated profiles. MTOW codes retain the first-letter fallback used by the normal TPS.
- Updated dispatch_tps_override.py, write_tps_section.py, tests/test_dispatch_tps_override.py, README.md, CHANGELOG.md and DEPLOYMENT.md. Prior copies are in `.backups/20261116T020759Z-tps-paste-fields/`. No schema changes.
- Nineteen local and eleven staged tests passed. Production health confirmed `cci-paste-fields-2026.11.15.1` after upload `395628e8-cc5a-4cad-9298-3d957df58032`. Signed-in production was not checked. Rollback is `0bbfef63-f439-458a-bdda-8d5bf07f3d94`.

## 2026-11-15 — Repair FOS releases with missing aircraft identifiers

- Railway deployment `0bbfef63-f439-458a-bdda-8d5bf07f3d94` reached SUCCESS. Public health reported OK and version `cci-fos-aircraft-id-2026.11.15.1`. Roll back to `b1c38124-f1d2-4f97-8881-ff24b7adb075`.
- The stage at `/private/tmp/cci-fos-tail.FfTP2B` derives from the verified Courier New package and adds the FOS renderer fix, regression, and build version. Nine staged checks and startup passed. No schema change or signed-in production regeneration.
- Previously cached error PDFs require **Regenerate Release & TPS**. Source and documentation backups are in `.backups/20261115T230231Z-fos-tail-id/`.

## 2026-11-14 — FOS Courier New match

- Railway deployment `b1c38124-f1d2-4f97-8881-ff24b7adb075` reached SUCCESS. Public health reported OK and version `cci-fos-courier-2026.11.14.1`. Roll back to `e2f100ef-fb48-4c25-838e-4e1e3248f422`.
- Stage `/private/tmp/cci-fos-courier-deploy.hfUcj5` derives from the verified Cardinal package and adds the FOS renderer changes, font installation build step, focused regression and version label. No database migration. Source and documentation backups are in `.backups/20261115T035418Z-fos-courier-deploy/`.
- The production build verified both archive and regular-font checksums and installed `CourierNewPSMT`. The staged release embedded the face and passed the FOS print regression and six Cardinal regressions. Signed-in production generation was not exercised. Regenerate a saved FOS release to use the face.

## 2026-11-14 — Cardinal (CRD) release format

- Railway deployment `e2f100ef-fb48-4c25-838e-4e1e3248f422` reached SUCCESS. Public health reported status OK and version `cci-cardinal-2026.11.14.1`. Rollback deployment is `04958ac1-743a-4d0b-b39a-a41285d32e6c`.
- The bundle at `/private/tmp/cci-cardinal.uwX5P9` was based on the previous production package. It adds only the Cardinal renderer, release selection, font/license, tests and version marker. Eleven staged tests and startup passed. No database migration. Signed-in production generation was not exercised.
- When Settings follows the operator, CRD flights default to Cardinal and TLR. Existing cached releases need regeneration. Source and documentation backups are in `.backups/20261114T075016Z-cardinal-deploy/`.

## 2026-11-13 — Restore EPR for generic B753 PW profiles

- Resolve a generic PW or Pratt marker on a 757-300 to its existing PW2040 EPR table when no recognized engine designation is present. WebACARS continues to use the existing EPR parameter and value.
- Updated write_tps_section.py, CHANGELOG.md and DEPLOYMENT.md. Prior copies are in `.backups/20261114T013056Z-b753-pw-profile/`. No schema changes or new project files. Rollback deployment is `abc49215-41ac-4c6d-a5ae-aea5c04c012c`.
- Eighteen staged tests passed before narrowing the generic PW match. A full TPS render after that refinement produced 1.43 EPR for a generic PW profile. Deployment `04958ac1-743a-4d0b-b39a-a41285d32e6c` reached SUCCESS and production health confirmed `cci-b753-pw-profile-2026.11.13.1`. The signed-in Mango release was not verified.

## 2026-11-13 — Deploy landing-limit display window and 757/767 fixes

- The shared TPS shows the landing-limited MTOW when planned landing weight is within twice the ATOW allowance of MLW, including 4,000 lb for a 2,000 lb allowance. Override PACKET retains the effective limit independently of the printed suffix. The build includes the PW2040 EPR and 757/767 full-TO normalization fixes.
- Updated write_tps_section.py, dispatch_tps_override.py, tests/test_dispatch_tps_override.py, README.md, CHANGELOG.md and DEPLOYMENT.md. Prior copies are in `.backups/20261114T011722Z-landing-display/`. The version marker was changed in the staging bundle only. No schema change.
- Eighteen staged tests passed including the 4,000/4,001 lb boundary. Deployment `abc49215-41ac-4c6d-a5ae-aea5c04c012c` reached SUCCESS and production health confirmed `cci-landing-window-2026.11.13.1`. Signed-in production release generation was not checked. Previous deployment was `2b469528-a69a-4a2c-9204-8c7037f2a7d0`.

## 2026-11-13 — Deploy SFP override weight rule

- Railway deployment `324dc952-16dd-438a-9e06-042b95d5637f` reached SUCCESS. Production health confirmed `cci-sfp-improved-2026.11.13.1`. Fifteen staged tests passed. Signed-in release generation was not verified. Rollback is `22c62abf-8d14-488d-9f58-1647c7ce277b`.
- Updated deployment notes and changelog. Prior copies are in `.backups/20261113T165822Z-sfp-deploy/`.

## 2026-11-12 — Deploy final IN duty history correction

- Railway deployment `22c62abf-8d14-488d-9f58-1647c7ce277b` reached SUCCESS. Production health confirmed `cci-oooi-pdf-2026.11.12.3`. Rollback is `e7b46c46-4c41-4f5b-88d3-f78695323f3e`.
- Sixteen staged tests passed, including the final-leg OOOI fallback and blank duplicate handling. Signed-in production records were not inspected. No schema change. Prior copies of these deployment notes and the changelog are in `.backups/20261112T213620Z-final-in-deploy/`.

## 2026-11-12 — Deploy HI117 saved aircraft OOOI fallback

- Railway deployment `e7b46c46-4c41-4f5b-88d3-f78695323f3e` reached SUCCESS. Production health confirmed `cci-oooi-pdf-2026.11.12.2`. Rollback is `7cad3a17-50d4-4bca-b68e-98403163d8e4`.
- Eighteen staged tests passed on the isolated production bundle. Signed-in production flight data was not inspected. No schema change. Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T211044Z-hi117-deploy/`.

## 2026-11-12 — Show saved WebACARS OOOI in flight history and deploy PDF exports

- Recent flight history displays saved OUT, OFF, ON and IN times in Zulu. The archive API includes actual times, and the flight-time scorecard counts valid saved OUT and IN when a separate completion summary is absent. WebACARS events already received by CCI can appear without re-entry.
- Deployed the PDF attachment fix with the history changes. Updated `server.py`, `tests/test_hi117.py`, `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T210259Z-oooi-history/`. The PDF change and its test have separate backups in `.backups/20261112T205408Z-release-pdf-export/`. No schema changes or new workspace files.
- Seventeen staged tests passed covering authenticated OOOI persistence, scorecard deduplication, PDF attachment export, and DECS PACKET. Production deployment `7cad3a17-50d4-4bca-b68e-98403163d8e4` reached SUCCESS, and health confirmed `cci-oooi-pdf-2026.11.12.1`. A live WebACARS device and iPad export were not exercised. Rollback is `c3d2af2b-a0ea-48b5-b1e5-a3fb54b64514`.

## 2026-11-12 — Deploy SNA full-thrust AT and 737 N1 formatting

- Full-thrust overrides at SNA and other special airports show MAX-SPCL in the existing AT column. Other airports show MAX-WT. Whole-number 737 N1 values print without .0 in the TPS runway grid and MAX block.
- Updated `write_tps_section.py`, `tests/test_dispatch_tps_override.py`, `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T205109Z-sna-tps-at/`. The pending override formatting changes use backups in `.backups/20261112T204923Z-tps-at-n1-format/`. No new project files or schema changes.
- Forty-three staged tests passed. Railway deployment `c3d2af2b-a0ea-48b5-b1e5-a3fb54b64514` reached SUCCESS and production health confirmed `cci-dispatch-tps-2026.11.12.1`. Signed-in generation was verified in staging. Regenerate an affected release once to update its saved TPS. Rollback deployment is `09458158-2327-4540-8bb2-d37392280b8b`.

## 2026-11-11 — Restore TPS layout and match runway N1 at the selected rating

- Removed the added RATE column and runway suffix from the 737 TPS. When a 737 dispatch override selects a rating, CCI uses it in the existing header and MAX block. Rows originally calculated at another rating use the closest valid N1 at or above their source N1 and its corresponding whole-degree assumed temperature. A row whose source N1 exceeds the selected rating's maximum shows RQST NEW TPS.
- Updated `SPEEDOTHER.py`, `write_tps_section.py`, `tests/test_b737_sfp_bump.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `CHANGELOG.md` and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T043217Z-tps-match-n1/`. The release marker changed in the isolated bundle only. No new project files or schema change.
- Forty-three staged Python tests, the DECS viewer check and rendered PDF text verification passed. The PHX fixture produced 89.2 N1 at 40C on 07R and an advisory on 25L, whose target of 93.0 exceeds the TO2 maximum of 92.9 in the fixture. The fallback workbook was byte-identical.
- Railway deployment `09458158-2327-4540-8bb2-d37392280b8b` from `/tmp/cci-tps-match-n1.UVAjmD` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.4`. Signed-in production release generation was not exercised. Rebuild an affected release to update the saved PDF. Railway rollback is `8fcdc6f2-52dc-4493-bef1-f0d5f1526bf0`.

## 2026-11-11 — Deploy TPS override parsing, altitude, landing limit and 737 labels

- Railway deployment `8fcdc6f2-52dc-4493-bef1-f0d5f1526bf0` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.3`. The release-summary and PACKET endpoints redirected signed-out requests to sign-in. Signed-in production generation was not exercised.
- The 737 TPS header names the planned runway. For a planned-runway override, it uses that scenario's rating and MAX N1 settings. Each usable runway row prints its own rating. This display change preserves the individual runway N1 and assumed temperature calculations.
- The isolated bundle `/tmp/cci-tps-rating.esnYN3` also includes the pending calculator paste variants, PACKET altitude fallback and landing-limited MTOW changes. Forty-three staged Python checks, the DECS viewer check and PDF text extraction passed. The fallback workbook was byte-identical. No schema change.
- Updated `write_tps_section.py`, `tests/test_b737_sfp_bump.py`, `tests/test_dispatch_tps_override.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Prior copies are in `.backups/20261112T042848Z-tps-runway-thrust-rating/`. The version marker changed in the isolated bundle only. Railway rollback is `8786bf28-c46d-493a-bd9e-6eea66ec5f9f`.

## 2026-11-11 — Deploy 737 override N1, ATOW and saved-release access

- Railway deployment `8786bf28-c46d-493a-bd9e-6eea66ec5f9f` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.2`. Flight and PACKET endpoints redirected signed-out requests to sign-in. Signed-in production generation and device retrieval were not exercised.
- The isolated bundle `/tmp/cci-dispatch-tps-refinement.SYAOy6` applied the 737 override and saved-release changes to the prior production bundle. Forty-one staged Python checks and both release-sync and DECS client checks passed. The fallback workbook was byte-identical. Rebuild an affected release once to update the TPS on file. No schema change.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior versions are in `.backups/20261111T224210Z-dispatch-tps-refinement-deploy/`. The release marker changed in the isolated bundle only. Railway rollback is `ff0403b9-209a-4e32-9f19-f270a3cbc723`.

## 2026-11-11 — Deploy Dispatch TPS Override

- Railway deployment `ff0403b9-209a-4e32-9f19-f270a3cbc723` reached SUCCESS. Production health returned `cci-dispatch-tps-2026.11.11.1`. The release-summary and PACKET endpoints redirected signed-out requests to sign-in. Signed-in production generation was not exercised.
- The isolated bundle `/tmp/cci-dispatch-tps.oiByif` applied the release review and TPS override changes to the previous production bundle. Thirty-seven staged Python checks and the DECS viewer check passed, including the DCA runway 19 PDF and PACKET round trip with a fixture. The fallback workbook was byte-identical to the prior bundle. No database migration.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior versions are in `.backups/20261111T223524Z-dispatch-tps-deploy/`. The version marker changed in the isolated bundle only. Railway rollback is `ea635a48-0041-43ab-925f-c6fa37259871`.

## 2026-11-11 — PACKET takeoff CG

- Railway deployment `ea635a48-0041-43ab-925f-c6fa37259871` reached SUCCESS. Production health reports `cci-737-packet-cg-2026.11.11.1`. Rollback is `c1e0e381-0fb6-4063-a175-1d7d70eff7a5`.
- Refresh PACKET to see Planned takeoff CG. A 737 snapshot that already contains the printed TOW CG can use it on refresh. Regenerate the release if its takeoff snapshot is missing.
- Staged viewer and export checks passed. The production PACKET endpoint redirected signed-out requests to sign-in. Signed-in production viewing was not exercised. Documentation backups are in `.backups/20261111T220416Z-737-packet-cg-deploy/`.

## 2026-11-11 — Progressive route-map filters

- Each map filter offers values that match the other selections. OPR, EQP or aircraft, airline, city, service, and directed From and To narrow one another. Clearing a selection restores compatible options.
- Updated `static/network-map.js`, `server.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Backups are in `.backups/20261111T055213Z-map-progressive-filters/`. No new project files, schema changes, or workbook upload.
- Chrome and JavaScript checks using the saved timetable passed for OPR and fleet, Aurora codeshares, cross-filtering airport options, and clearing filters. Staged startup passed.
- Railway deployment `c1e0e381-0fb6-4063-a175-1d7d70eff7a5` reached SUCCESS. Production health returned `cci-map-facets-2026.11.11.1` and the live script matched the staged hash. Signed-in production interaction was not exercised. Rollback is `183e7ec3-923a-4169-a539-7321372123cd`.

## 2026-11-11 — Read the Smart Routes CS column

- The route map now reads the optional CS header immediately after OPR. An explicit carrier takes precedence over a combined OPR suffix. Standalone OPR values and workbooks without CS keep their prior interpretation.
- Updated `schedule_source.py`, `network_search.py`, `network_map.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Backups are in `.backups/20261111T054812Z-codeshare-column/`. No new project files or schema changes.
- Ten Network and workbook tests passed. The saved local workbook produced 282 distinct SSX/Aurora departures across 90 airport pairs and all four EMY/NAC AUS–ABI legs. Staged startup and legacy fallback passed.
- Railway deployment `183e7ec3-923a-4169-a539-7321372123cd` reached SUCCESS, and production health returned `cci-cs-column-2026.11.11.1`. Rollback is `b1327b7f-4a76-4496-a986-f8658c54be03`. The release retained the production fallback workbook. No workbook upload or signed-in production data check.

## 2026-11-10 — Deploy normal 737 speeds to MobileCCI

- Railway deployment `b1327b7f-4a76-4496-a986-f8658c54be03` reached SUCCESS. Public health returned `status: ok` and `cci-737-normal-tps-2026.11.10.1`. Rollback target is `30ccee7d-a3f1-407d-ac17-45c7678ded61`.
- The isolated bundle `/tmp/cci-737-normal-tps.zKaYID` applied only the TPS renderer and normal-speed lookup changes, table data, regression test and release marker to the previous production bundle. All 77 staged checks passed, including the AUS-based TPS and PACKET JSON/XML test. Authenticated production generation was not exercised. Use Sync to regenerate cached TPS and PACKET data. No schema or production data changes.
- Updated `CHANGELOG.md` and `DEPLOYMENT.md`. Prior versions are in `.backups/20261111T033021095929Z-737-normal-tps-deploy/`. No new workspace files.

## 2026-11-10 — Map labels, deeper zoom, and regional codeshares

- Simplified the map toolbar, added independent airport and frequency labels, and replaced the 8× cap with a coordinate-precision limit. Shared CCI styles disable double-tap zoom while preserving deliberate map pinch zoom. The basemap uses fixed geographic detail.
- The map endpoint parses regional OPR values such as `SSX AUR` and `SSX NAC` into operating and marketing carriers. Airline and OPR filter independently. Duplicate rows for the same operating departure count once. Standalone regional codes keep their existing airline grouping.
- Updated `server.py`, `network_map.py`, `static/network-map.js`, `static/network-map.css`, `static/overview.css`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Backups are in `.backups/20261111T024457Z-map-labels-codeshare/`. No new project files, workbook upload, or schema changes.
- Network regression tests and signed-in staging checks passed. A synthetic codeshare fixture and mobile Chrome checked OPR/airline filtering, deduplication, labels, deeper zoom, reset, double-tap suppression, and pinch. Physical iPad behavior was not tested.
- Railway deployment `30ccee7d-a3f1-407d-ac17-45c7678ded61` reached SUCCESS from `/tmp/cci-map-labels.VSV0Yg`. Production health returned `cci-map-labels-2026.11.10.1`, all three updated assets matched their staged hashes, and the map endpoint retained sign-in. Rollback is `43339b95-0530-4df0-9c82-3e9b2200accb`.

## 2026-11-10 — Route map navigation and reciprocal routes

- Added zoom buttons, pinch and keyboard zoom, pan, reset, full screen with an expanded fallback, and color modes for service, airline, and OPR. Removed the internal PHL/RDU and IAD views. Airport pairs now share one route line, with direction-specific departure counts in route inspection and directed From/To filters.
- Updated `static/network-map.js`, `static/network-map.css`, `server.py`, `README.md`, `CHANGELOG.md`, and `DEPLOYMENT.md`. Previous versions are in `.backups/20261111T023131Z-map-navigation/`. No new project files or schema changes.
- Existing Network Python and client tests passed. Chrome checked reciprocal grouping, directed filters, all color legends, zoom, touch pinch, mouse and keyboard pan, reset, expanded full-screen fallback, and 320 px layout. Native fullscreen was not exercised. Signed-in staging checks verified the schedule and map endpoint.
- Railway deployment `43339b95-0530-4df0-9c82-3e9b2200accb` reached SUCCESS from scoped stage `/tmp/cci-map-navigation.IoFxpU`. Production health returned `cci-map-navigation-2026.11.10.1`, both versioned assets matched the stage, and the endpoint retained sign-in. Rollback is `737129f6-dc0d-4b26-94f5-5397a5340c47`.

## 2026-11-10 — Interactive timetable route map deployed

- Railway deployment `737129f6-dc0d-4b26-94f5-5397a5340c47` reached SUCCESS. Production health returned `cci-network-map-2026.11.10.1`, all four served map and Network assets matched the staged hashes, and the map endpoint redirected signed-out requests to sign-in.
- The isolated bundle `/tmp/cci-network-map.HGZphi` overlays the route-map changes on the previous production build and retains its fallback workbook. Signed-in map and Network search checks passed in staging. The signed-in production map was not exercised. No workbook upload, pack reimport, or schema migration.
- Rollback deployment is `c4f21b1b-a74b-48e2-8bdc-e37672e24ca2`. Previous `CHANGELOG.md` and `DEPLOYMENT.md` are in `.backups/20261111T022728Z-network-map-deploy/`.

## 2026-11-10 — FMC packet recovery deployed

- Deployment `c4f21b1b-a74b-48e2-8bdc-e37672e24ca2` reached SUCCESS and public health reports `cci-fmc-packet-2026.11.10.1`. Rollback is `910f76b3-58ae-4e79-9067-e19d495cdeac`.
- Cabin runtime assets are packaged. FMC identity/snapshot generation completes before isolated cabin rendering. The DECS viewer reports FMC presence. Regenerate previously affected releases to populate missing cached FMC data.
- Tests and local rollback files are recorded in CHANGELOG. Prior documentation is in `.backups/20261110T214837Z-fmc-cabin-isolation/`. No database migration.

## 2026-11-10 — Hard FDP limits and rest-completing departure holds

- Updated `pairing_edit.py`, `server.py`, README and recovery/rebuild tests. Over-limit FDP choices are excluded and replay rejects them even in manual mode. After-rest flights can be held up to 180 minutes to meet 10 hours release-to-report rest. Search, preview and acceptance use the same departure calculation.
- Staged recovery tests (31), rebuild tests (12) and client checks passed. Regression coverage includes a six-minute rest shortfall, the 180-minute boundary, rejection of submitted over-limit picks and next-duty acceptance. The root workbook-dependent recovery checks encountered existing missing saved values for flight 2110; the production-baseline workbook tests passed.
- Railway deployment `910f76b3-58ae-4e79-9067-e19d495cdeac` reached SUCCESS. Public health confirmed `cci-legal-fdp-2026.11.10.1`. Rollback is `f18cc8c4-a4f9-404c-87d2-8da66977b1a6`. Production verification used public health.
- Local backups are in `.backups/20261110T203531Z-legal-fdp-rest/`. No schema migration.

## 2026-11-10 — Reassignment and remaining-trip splice

- Updated `server.py`, `pairing_edit.py`, README and the rebuild/client regression tests. Reassignment uses origin availability without cancellation exclusion. Manual picks can reconnect to a legal published suffix and preview the entire continuation. Holds over 180 minutes are folded in manual flight choices and ranked behind shorter holds before the display limit.
- Staged rebuild tests (12), recovery tests (30) and the disruption client checks passed. The acceptance regression retains the flown prefix, rejoins day-two published flights and preserves the source trip. Rejoin supports stations already reached by the selected replacement legs; it does not search a separate bridge to every possible rejoin point.
- Railway deployment `f18cc8c4-a4f9-404c-87d2-8da66977b1a6` reached SUCCESS and public health confirmed `cci-reassign-splice-2026.11.10.1`. Rollback is `871f91ea-3599-4540-b345-bfec226da990`. Production verification used public health.
- Local backups are in `.backups/20261110T201652Z-reassignment-splice/`. No schema migration.

## 2026-11-10 — Transfer bid draft to My Trip

- Updated `server.py`, README and `tests/test_workflow_fixes.py`. Drafts have Add Draft to My Trip. The endpoint validates sources, bid rules, dates and conflicts before copying dated sequences into the pilot's schedule. Identical retries preserve existing trips. The UI opens My Trip's inactive list.
- Eight focused tests and the staged pairing JavaScript test passed. Railway deployment `871f91ea-3599-4540-b345-bfec226da990` reached SUCCESS. Public health confirmed `cci-draft-live-2026.11.10.1`. Rollback is `141ab02f-f281-40a6-a871-197e94d70a70`.
- Local backups are in `.backups/20261110T201217Z-draft-to-schedule/`. No schema migration. Production verification used public health. The current schedule model permits one dated occurrence per sequence number.

## 2026-11-10 — Pairing Builder qualification alignment

- Updated `nac_qualifications.py`, `server.py`, `static/overview.css`, README and `tests/test_workflow_fixes.py`. Synced Scheduling's position catalog with Pairing Builder. Held qualifications are selected together and checked against the tier and route tags. An independent tag filter finds AP, including HND trips carrying multiple tags. LT covers LA and EIQ.
- Local and staged workflow tests passed. Railway deployment `141ab02f-f281-40a6-a871-197e94d70a70` reached SUCCESS. Public health confirmed `cci-builder-quals-2026.11.10.1`. Rollback is `3a8e3a47-fabc-4990-a29c-98ec42f09618`.
- Local backups are in `.backups/20261110T180910Z-builder-quals/`. No schema migration. Production verification used public health.

## 2026-11-10 — HND AP and held qualification

- Updated `server.py`, `nac_qualifications.py`, README and `tests/test_workflow_fixes.py`. NAC HND pairings show AP in results and details, including older imports without the tag. A qualification dropdown applies coverage, including LT for LA and EIQ. Saved exact rules retain their semantics. No pack reimport or schema migration.
- Seven focused tests and the staged pairing JavaScript test passed. Railway deployment `3a8e3a47-fabc-4990-a29c-98ec42f09618` reached SUCCESS and public health confirmed `cci-pbs-ap-2026.11.10.1`. Rollback is `8e7868eb-cc1f-4baa-8193-9d34ca0cfdec`. Production verification used public health.
- Restore the affected files from `.backups/20261110T180311Z-pbs-ap/` for local rollback.

## 2026-11-10 — Compact bid results

- Updated `server.py`, `static/overview.css` and README. Criteria counts and the draft collapse by default. Sort and search share a row when space allows.
- Staged workflow tests passed. Chrome fixtures verified expansion and moved the first result up 145 CSS pixels at 390 pixels wide and 179 pixels at 1024 pixels wide. Production verification used public health.
- Railway deployment `8e7868eb-cc1f-4baa-8193-9d34ca0cfdec` reached SUCCESS and served `cci-bid-results-2026.11.10.1`. Rollback target is `768fe3fd-9213-40f8-8da8-b98301724380`. Local backups are in `.backups/20261110T173453Z-compact-bid-results/`. No schema migration.

## 2026-11-10 — Midnight during pairing connections

- Updated `pbs_parser.py` and `tests/test_workflow_fixes.py`. Calendar-day inference walks connected legs and carries forward midnight even when the pack repeats the prior D/A day. Verified LAX 320/I sequences 303092, 303105 and 303112 as day-six releases and 303106 as a day-five release. Six focused tests passed locally and on the staged build.
- Railway deployment `768fe3fd-9213-40f8-8da8-b98301724380` reached SUCCESS and public health returned `cci-pbs-overnight-2026.11.10.1`. Rollback is `763aa011-2c31-4591-bc1b-38a34f5e5627`. Production verification used public health.
- Restore the affected files from `.backups/20261110T173150Z-overnight-connection/` for local rollback. No schema migration or pack reimport.

## 2026-11-10 — Compact EQP variants

- Updated `eqp_codes.py`, `server.py` and `tests/test_workflow_fixes.py` to group compact and slash-delimited division codes under one EQP. Source records were preserved.
- Staged pairing and network tests passed. Railway deployment `763aa011-2c31-4591-bc1b-38a34f5e5627` reached SUCCESS. Public health confirmed `cci-compact-eqp-2026.11.10.1`. Rollback target is `106f8876-9986-4662-9923-da8a9d561418`. Authenticated production UI was not exercised.
- Prior files and notes are in `.backups/20261110T172655Z-compact-eqp/`. Restore those files for local rollback. No schema migration.

## 2026-11-10 — Scheduling EQP and Division deployed

- Railway deployment `106f8876-9986-4662-9923-da8a9d561418` reached SUCCESS. Public health confirmed `cci-schedule-eqp-2026.11.10.1`. Rollback target is `2bbb674a-37f8-46fe-9f1c-5b3fe28996b1`.
- Staged workflow and network tests passed. Production verification used public health. No database migration or pack reimport. Prior documentation is in `.backups/20261110T172536Z-eqp-deployed/`.

## 2026-11-10 — Shared workspace styling and fleet browsing deployed

- Railway deployment `2bbb674a-37f8-46fe-9f1c-5b3fe28996b1` reached SUCCESS. Public health returned `cci-ui-consistency-2026.11.10.1`. Rollback target is `8bbc5721-1843-4b43-93f0-f5464ba03d2f`.
- The earlier SwiftUI-style refresh reached SUCCESS as `8bbc5721-1843-4b43-93f0-f5464ba03d2f` and served `cci-swiftui-2026.11.10.2`. It superseded `cb9d904e-b16d-4ada-851e-de7e74e9cf6d`. Pre-refresh rollback is `72569553-1b14-4fc2-a960-6f9c1cfeb4c9`.
- Local backups are in `.backups/20261110T171237Z-ui-consistency/` and `.backups/20261110T170523Z-swiftui-views/`. Browser and workflow verification are recorded in CHANGELOG. Production verification used public health. No database migration.

## 2026-11-10 — PBS scope and release rollover deployed

- Railway deployment `72569553-1b14-4fc2-a960-6f9c1cfeb4c9` reached SUCCESS. Public health returned `cci-pbs-rollover-2026.11.10.1`. Rollback for rollover only is `1db8df00-5d1e-4d9b-a745-c5f71c089986`, which deployed the separate Airline, Fleet, Division and Qualification controls. Rollback for both is `0dd55fb3-9319-4ff0-bec9-df6b4e31074d`.
- Authenticated staged schedule rendering and inline script syntax checks passed. Production verification used public health. No database migration or pack reimport.
- Local backups are in `.backups/20261110T161454Z-pbs-rollover/` and `.backups/20261110T161326Z-pbs-scope/`.

## 2026-11-10 — PBS draft schedule deployed

- Railway deployment `0dd55fb3-9319-4ff0-bec9-df6b4e31074d` reached SUCCESS. Public health returned ok and `cci-pbs-draft-2026.11.10.1`. Rollback target is `37334aa3-c75c-49fe-8a3b-bee9e1d776a2`.
- The isolated bundle applied the bid and browser changes to the prior production release, preserving its existing AQ, split-duty and qualification priority filters. Authenticated staging tests passed. Production verification used public health. No database migration.
- Local rollback copies are in `.backups/20261110T145126Z-pbs-draft/` and the pairing filter backup listed in CHANGELOG.

## 2026-11-06 — FFD undo deployed

- Railway deployment `b48bb091-7023-4bc6-a6d0-0abdc52ba4ed` reports SUCCESS; public health confirms ok and `cci-unsign-ffd-2026.11.06.1`. Rollback: `bc7b555e-4660-440b-9618-330834195bee`.
- Scoped stage `/private/tmp/cci-unsign-ffd-20261106` adds the Unsign action without unrelated workspace changes. Open the affected flight → Preflight Docs → FFD → Unsign. No production signature or NC279 record was changed automatically.
- Validation: 13 focused tests passed locally and in stage; rendered JavaScript syntax, release-sync regression and simulated undo/cancel/cache/reload behavior passed. Live health/version verified; authenticated production undo and physical-device UI remain untested.
- Source/docs backups: `.backups/20261106T122240Z-unsign-ffd/`; prior changelog and deployment notes: `.backups/20261106T122611Z-unsign-ffd-validation/`. New regression file has no prior version. No migration. Restore source backups preserving later edits, or redeploy rollback target.

## 2026-11-05 — Free manual disruption selection deployed

- Railway deployment `bc7b555e-4660-440b-9618-330834195bee` reports SUCCESS; public health confirms ok / `cci-manual-pick-2026.11.05.1`. Rollback: `03a6893a-7dd8-4e5d-b9c6-c1409d8e7aa9`. Scoped new stage `/private/tmp/cci-manual-recovery-20261105` derives from that verified release, overlays pairing_edit.py and only this change’s server diff, release marker and tests.
- Manual choices retain flights despite delay, duty, block or sit planning issues; warnings are displayed and retained through preview/acceptance. Automatic recommendations retain strict validation. After-rest choices still place departures after minimum rest; station/source/cancellation and return-to-base checks remain.
- Validation: 30 recovery and 11 rebuild tests passed locally and in staging. Browser regression confirms a warned flight remains clickable and sends its 150-minute delay; API integration verifies the over-cap/duty-warning option, preview and accepted sequence retain matching clocks and warnings. Template JavaScript and startup/health passed. No production reassignment was accepted for testing; physical-device interaction remains unverified.
- Included latest saved shared workbook, SHA-256 `75111a302e986cda7cfa6e1f331cf17e8e5a5d516433dc13b5705c6f65d50bc2`; both NAC 737 and Airbus network loads passed, LGA–MSY remains 321R. Workbook was copied without edits. No database changes or historical trip rewrite.
- Source/docs/test backups in earlier manual-recovery entry; additional recovery and browser-test backups under `.backups/*-manual-recovery-tests/`. No new project files. Prior changelog and deployment notes: `.backups/20261105T201713Z-manual-recovery-deployed/`. Restore backups or redeploy rollback target while preserving later edits.

## 2026-11-05 — Recovery connection holds deployed

- Deployment `03a6893a-7dd8-4e5d-b9c6-c1409d8e7aa9` completed; public health returns ok / `cci-recovery-hold-2026.11.05.2`. Supersedes intermediate `b8dafac2-0c45-47be-a214-7ea850c34c28`. Rollback target `e43fa7a7-7145-4b9c-91c8-390f62f1de31`.
- Scoped final stage `/private/tmp/cci-recovery-holds-final-20261105` is based on the prior verified recovery release, with pairing_edit.py, the scoped server diff, tests and release marker. Includes the newer saved root workbook (SHA-256 `923638b38428f13b77b828b0dff1537bdc1e5f9942600479307197942addef69`) found during preflight. Both 737 and Airbus recovery networks loaded successfully; LGA–MSY remains 321R. No workbook edits performed in this implementation.
- Validation: 28 recovery tests and 11 rebuild tests passed locally and in staging; disruption-controls JavaScript and template syntax checks passed. Tests cover a negative 20-minute MIA connection requiring a 50-minute hold, normal turns, conditional 30-minute turns at the 90-minute boundary, over-cap rejection, midnight, automatic routing, acceptance persistence and already-delayed flights. Published departures remain the delay baseline; estimates cannot reset the cap.
- No production reassignment accepted, no historical trips rewritten and no database migration. User’s complete SLC–PHL–BOS / BOS–MIA–SXM–MIA itinerary was not replayed against their account; normal duty/block/rest limits still apply. Standalone Schedule delay authorization retains its existing 15-minute cap.
- Source/test/workflow backups recorded in prior entry; additional snapshots under `.backups/*-recovery-auto-hold-tests/`, `*-recovery-hold-baseline/` and `*-hold-stage-workbook/`. Previous versions of this log and deployment notes: `.backups/20261105T194720Z-recovery-hold-deployed/`. Restore those backups or redeploy the rollback target while preserving subsequent changes.

## 2026-11-05 — Disruption recovery fix deployed

- Railway deployment `e43fa7a7-7145-4b9c-91c8-390f62f1de31` reached SUCCESS; public health confirms ok / `cci-recovery-2026.11.05.1`. Rollback: `ccc4ea10-8ee4-4945-b19d-8672b6f09b6a`.
- New stage `/private/tmp/cci-recovery-empty-20261105` copies the verified workbook release and overlays only `pairing_engine.py`, the release label and regression test. Workbook unchanged. Runtime skips flight directions only when departure, arrival and block are all blank; malformed partial schedules still fail validation.
- Validation: 6 master-schedule, 25 recovery-route and 11 rebuild tests passed. Isolated staged recover-step replay with real workbook and synthetic NAC 737/I pairing returned HTTP 200. Staged startup/health passed. Live user disruption was not replayed or accepted during verification. No database migration or production trip mutation. Existing unrelated airports.json unclosed-file ResourceWarning remains.
- Previous documentation in `.backups/20261105T193448Z-recovery-empty-deployed/`; original source/test/workflow backups are in the earlier implementation entry. Restore those files or redeploy the rollback target, preserving subsequent edits.

## 2026-11-05 — Shared workbook deployment verified

- Railway deployment `ccc4ea10-8ee4-4945-b19d-8672b6f09b6a` reached SUCCESS; public `/health` returned ok and exact version `cci-workbook-2026.11.05.1`. The initial rollout `6c381da5-b270-492a-ad08-f285f84a06dc` had an overlong release label and is superseded. Rollback: `2675f301-3018-4a4a-9426-df87f77c235c`.
- Deployed current root workbook (SHA-256 `0837a109da7eae32ac02efb913b101b8059b6d61de12593fff3d3ba44dafd992`). Isolated staged Network search confirms LGA–MSY 3968 is 320/D / 321R, replacing the prior deployed workbook’s 737/D / 738K. Canonical readers are unchanged from production. Startup/health preflight passed with exact final label.
- Pairing launcher defaults to deploying the workbook/app before pack upload. No pairing reimport, database migration or existing trip mutation performed. Authenticated live Network results were not exercised; remote SSH inspection was unavailable because no SSH identity is configured.
- Previous documentation: `.backups/20261105T190855Z-workbook-pairings-deployed/`. Marker prior version is in `.backups/20261105T190715Z-workbook-release-label/`; local source backups are recorded in the earlier workflow entry.

## 2026-11-05 — Deploy shared workbook with pairing workflow

- Prepared `/private/tmp/cci-workbook-pairings-20261105` from the verified production reserve-fuel bundle, overlaying only the canonical root workbook, pairing launcher and release marker `cci-workbook-pairings-2026.11.05.1`. Runtime readers are identical to production. LGA–MSY remains 320/D / 321R. No database changes or pairing reimport.
- Local launcher now defaults to workbook/app deployment before pack import. Deployment pending; rollback target `2675f301-3018-4a4a-9426-df87f77c235c`. Prior documentation: `.backups/20261105T190526Z-workbook-pairings-deploy/`. Stage is new; source backups recorded above.

## 2026-11-05 — Verify Boeing reserve-fuel correction in production

- Public health reports ok/`cci-boeing-resv-2026.11.05.1` for deployment `2675f301-3018-4a4a-9426-df87f77c235c`. Rollback target `c8a2ac81-b7c7-426c-ba26-6c7030b78bbb`.
- Refresh the packet to obtain Boeing reserves as alternate plus final reserve fuel. For supplied flight 3019 the components total 7,177 lb. Existing cached snapshots are corrected on read. Authenticated production packet content remains unverified.
- Prior changelog and deployment notes are in `.backups/20261105T182731Z-boeing-reserves-deployed/`. Source backups and twelve passing focused tests are recorded in the implementation entry. No database migration.

## 2026-11-05 — Verify the wind/atmosphere uplink rollout

- Railway deployment `c8a2ac81-b7c7-426c-ba26-6c7030b78bbb` reached SUCCESS. Public health reports ok/`cci-wind-uplink-2026.11.05.1`. Rollback target `98abb848-d6f1-4790-97bd-3c5f3f0dd85a`.
- Regenerate the release, then refresh the aircraft packet. Read `fmcUplink.winds.waypointProfiles`, `alternateWaypointProfiles` and `fmcUplink.atmosphere`. Older caches lack the new fields until regeneration. Staged replay/test results are in the implementation entry. Authenticated production release generation and packet viewing remain unverified.
- Prior log and deployment notes are in `.backups/20261105T181902Z-weather-uplink-deployed/`. No database migration.

## 2026-11-05 — Verify the restored CG target rollout

- Public production health reports ok/`cci-packet-cg-2026.11.05.1` for Railway deployment `98abb848-d6f1-4790-97bd-3c5f3f0dd85a`. Rollback target `0aa77cc2-b31d-4864-99d0-94ee907d3635`.
- Refresh the packet. WebACARS can read `takeoffData.balance.cgTarget` and its explicit basis/units. The KSNA replay target is TOW 18.2% MAC. Authenticated production packet viewing remains unverified.
- Prior log and deployment notes are in `.backups/20261105T181157Z-packet-cg-deployed/`. Source backup and validation results are recorded in the implementation entry.

## 2026-11-05 — Verify the reorganized performance packet rollout

- Railway deployment `0aa77cc2-b31d-4864-99d0-94ee907d3635` reached SUCCESS and public health reports ok/`cci-perf-packet-2026.11.05.1`. Rollback target `baead743-e739-47f7-a421-a19643c86fdd`.
- Refresh DECS Packet for the cleaned public format. Regenerate TPS/release data to populate all new reference scenarios, airport-analysis estimates and known intersections. The supplied KSNA replay and staged tests are recorded in the implementation entry. Authenticated production packet viewing remains unverified.
- Previous changelog and deployment notes are in `.backups/20261105T180550Z-performance-packet-deployed/`. No database migration.

## 2026-11-05 — Verify the AOM ATOW correction in production

- Public health reports ok/`cci-737-bump-2026.11.05.5` for rollout `baead743-e739-47f7-a421-a19643c86fdd`. Rollback source is the verified `8446f652-ee52-4340-b300-0fdff4e0dc17` bundle (version .3). The intermediate .4 rollout is superseded.
- The staged KSNA replay shows PTOW 149.4, STD/N/A and 20R MAX-SPCL runway MTOW 151.5. Regenerate the TPS and packet. Authenticated production flight output remains unverified. Source backups and focused-test results are recorded in the implementation entry. Previous notes/log are in `.backups/20261105T175620Z-737-aom-deployed/`.

## 2026-11-05 — Verify final SFP bump and ODM N1 deployment

- Railway rollout `8446f652-ee52-4340-b300-0fdff4e0dc17` reached SUCCESS. Public health reports ok/`cci-737-bump-2026.11.05.3`. The scoped stage overlays the previously deployed bump package with the shared 737 renderer wrapper and supplied 27K N1 grid/bleed correction. Rollback target `633e389d-da72-4eee-ac74-f2119effa606`.
- All 276 published table cells match the supplied PDF. Final staged tests ran 30 cases with 29 passing and one plugin-only skip. Local 44-case 737 suite had 43 passing and one skip. Regenerate the KSNA–KAUS TPS and DECS packet for the user's live test. Authenticated live generation remains unverified.
- Prior log and deployment notes are in `.backups/20261105T174510Z-737-27k-deployed/`. Source backups and the 737-900ER-to-737-800-SFP simulator adaptation are recorded in the implementation entries. No database migration.

## 2026-11-05 — 737 bump rollout and supplied 27K table check

- Production health reports `cci-737-bump-2026.11.05.1` on rollout `633e389d-da72-4eee-ac74-f2119effa606`. Rollback target `3259cd1e-8723-457e-a219-f9a47abbd405`.
- A full OFP replay exposed a duplicate 737 TPS renderer in `write_tlr_section.py`. Local and staged code now delegate B738/B38M to the shared renderer. The staged flight 831 replay shows a 24K header, flaps 01 and N1 95.0. This follow-up is pending deployment. Backup of the wrapper is in `.backups/20261105T172825Z-737-sfp-bump/`.
- The supplied 737-900ER ODM page 4-4 specifies a different CFM56-7B27B1 full-thrust grid from the simulator's current 27K grid. At 25 C and sea level it gives 102.0 packs on and a +0.8 packs-off adjustment. Current software clips N1 to 101.5. Requested clarification of the user's desired normalization before altering the 27K grid or ceiling.
- A deployment command run from the staging folder accidentally created a separate temporary Railway project. The command was cancelled and Railway accepted deletion of that exact temporary project. The intended production project remains linked from the workspace. Prior log/notes at `.backups/20261105T174006Z-737-bump-status/`.

## 2026-11-04 — Deploy the 737 mixed-bracket fix

- Railway deployment `3259cd1e-8723-457e-a219-f9a47abbd405` serves `cci-737-brackets-2026.11.04.1` and public health reports ok. Rollback target `b535e8ef-272c-4ce0-892d-62e92d01ca9a`. The isolated bundle overlays the parser, TPS renderer, regression test and release marker.
- Staging ran 25 focused tests with 24 passing and one plugin-only skip. The staged replay renders 08R with flaps 01. Regenerate cached TPS output. Authenticated production flight generation remains unverified.
- Prior deployment notes and changelog are in `.backups/20261105T013933Z-737-brackets-deployed/`. Source backups are recorded in the implementation entry.

## 2026-11-04 — Deploy the 737 TLR parser fix

- Railway deployment `b535e8ef-272c-4ce0-892d-62e92d01ca9a` serves `cci-737-tlr-2026.11.04.1` with public health reporting ok. The isolated bundle overlays `calm_wind_tlr.py`, its regression test and the release marker on the previous production bundle. Rollback target `c5d8b861-a88a-49be-867d-ace2e427b675`.
- Staging ran 24 focused tests with 23 passing and one plugin-only skip. Regenerate the affected CCI TPS to replace cached output. Authenticated replay of the reported flight is unverified.
- Prior deployment notes and changelog are in `.backups/20261105T013215Z-737-tlr-deployed/`. Parser and test backups are recorded in the implementation entry.

## 2026-11-04 — Deploy OFP layout and CCI pairing fixes

- Railway deployment `c5d8b861-a88a-49be-867d-ace2e427b675` reached SUCCESS and public health reported ok for `cci-ofp-pairing-2026.11.04.1`. The staged release marker applies to the isolated bundle. Rollback target is `a38d8e26-2965-487d-82a9-7f0d65234619`.
- Reload MobileCCI for the pairing display and regenerate the OFP and Weight & Balance PDFs to replace cached copies. Verified the PDF layout locally and production health after deployment. Authenticated production PDF generation and the pilot's itinerary remain unverified.
- Documentation and OFP source backups are in `.backups/20261104T190908Z-ofp-layout/`. The CCI source backup is in `.backups/20261104T190604Z-cci-repaired-pairing/`.

## 2026-11-04 — Deploy same-date cancellation recovery

- Production health confirmed `cci-cancel-day-2026.11.04.1` on deployment `a38d8e26-2965-487d-82a9-7f0d65234619`. Overlaid the cancellation changes in `server.py` and `pairing_edit.py` and a staged release marker. Rollback target `72994791-8ef2-46cf-ae89-482ee4049ed7`. Documentation backups at `.backups/20261104T162937Z-cancel-deployed/`.
- 24 recovery tests and the client check passed in staging. The Phoenix route-order assertion failed identically on the previous package. Reload and run the cancellation search again. Authenticated trip results remain unverified.

## 2026-11-04 — Deploy Aircraft icon and OOOI editor fixes

- Production health confirmed `cci-oooi-icon-2026.11.04.1` on Railway deployment `72994791-8ef2-46cf-ae89-482ee4049ed7`. Staged `server.py`, `aircraft_exchange.py`, `static/overview.css` and the release marker overlay the release-sync package. Rollback target `2fa9ed5a-ac55-481b-9711-b401535350ee`. Documentation backup `.backups/20261104T162544Z-oooi-icon-deployed/`.
- Sixteen backend tests and four client checks passed in the production package. Reload MobileCCI for the compact editor, four-digit UTC entry, local preview, arrival guard and fixed chevron. Authenticated browser visuals and live OOOI editing remain unverified.

## 2026-11-04 — Deploy release PDF revision sync

- Production health reported ok and `cci-release-sync-2026.11.04.1` for Railway rollout `2fa9ed5a-ac55-481b-9711-b401535350ee`. The release package overlays the scoped `server.py` sync change and a release marker on the previous production build. Rollback target `e5ebfd64-37a7-4087-b41e-b684601f1fbd`. Documentation backups at `.backups/20261104T162156Z-release-sync-deployed/`.
- The release-sync client test passed in staging. The native release client test passed in the workspace and could not run in staging because the production package lacks its standalone builder fixture. Live authenticated cross-device verification is pending. Reload existing MobileCCI tabs to start the new revision checks.

## 2026-11-04 — Deploy emergency SimBrief overnight fix

- MobileCCI production health confirmed `cci-overnight-2026.11.04.1` on deployment `e5ebfd64-37a7-4087-b41e-b684601f1fbd`. The isolated release overlaid the reviewed `server.py` and `simbrief_ofp.py` changes and set a release marker. All 14 focused tests passed from the staged bundle.
- Reload MobileCCI and regenerate the affected leg from SimBrief to save the dated estimates and recalculate downstream legs. The live authenticated trip and original OFP remain unverified. Rollback target `34e85981-315f-43cb-a302-942541234f40`. Prior documentation at `.backups/20261104T160308Z-overnight-deployed/`.

Gate lookup and DECS packet deployed 2026-11-03. Railway 0421db64-7960-4f7a-8b26-f31fd812e75d reached SUCCESS on mobilefos production and public health reported ok/cci-gate-packet-2026.11.03.1. Re-run AeroAPI on flights with older assignments and reopen DECS Packet to view the saved gates. Gate values verified in staged JSON, XML and WebACARS endpoint fixtures. Rollback deployment: 80e333b1-fa92-4a0e-9db2-9e3cf9cceca1. Source backups: .backups/20261104T011403Z/ and .backups/20261104T011431Z/.

Custom-or-SimBrief correction deployed 2026-11-03: Railway 80e333b1-fa92-4a0e-9db2-9e3cf9cceca1 reached SUCCESS with cci-737-custom-2026.11.03.1. Local shared policy is installed/hash-verified; backup /Users/tobygibbons/Downloads/X-Plane 115/Resources/plugins/PythonPlugins/.backups/20261103T215159701310Z/. Complete custom results require all limit/context/thrust/speed checks, with no fixed weight/temperature margins. Current partial coverage therefore retains the complete SimBrief/TLR result. Installed current-flight request/direct generator bodies match, flap 05 with 153/156/163 and N1 91.4; 40 focused tests pass and 270 cloud/local numerical cases agree. Request fresh output and regenerate CCI caches. No simulator reload or source flight mutation. Cloud rollback: 90dcd71a-92b0-41ff-b271-f97fbec5bde7; preserve subsequent user data.

737 TPS deployment verified 2026-11-03: Railway 90dcd71a-92b0-41ff-b271-f97fbec5bde7 reached SUCCESS; public /health reports ok/cci-737-normal-2026.11.03.1. Clean baseline overlay /var/folders/y7/t71yw9_x4bx8p6zygj_0_gf80000gn/T/cci-737-deploy-8oi_usyq preserves the current production server, master timetable and unrelated renderers. Local NACCloseout eight-file installation is hash-verified; backup /Users/tobygibbons/Downloads/X-Plane 115/Resources/plugins/PythonPlugins/.backups/20261103T211538758340Z/. Installed WebACARS request/direct TPS bodies match; cloud/local parity holds across 270 input combinations. Saved-flight result: flap 01, 154/156/159, N1 91.4, SEL50, MTOW174.1L. Local 42 tests plus two rounding tests pass; cloud 19 pass/one local-only skip and isolated startup passes. No live authenticated CCI/GUI exercise or simulator reload. Request fresh TPS and regenerate cached CCI PDFs; native simulator modules load on next normal restart. The user-requested NG-based fake-MAX margin selection remains a simulator adaptation, without independent flap-1 runway-limit verification. Cloud rollback: d3517dcd-9a3a-48e3-961b-fe05444428ea; preserve subsequent user data. Source/document backups under timestamped .backups/ directories.

Two-row navlog verification follow-up: original rollout 21888a94-2078-439a-a48f-ee3202e3756c is now REMOVED/superseded. Current production deployment d3517dcd-9a3a-48e3-961b-fe05444428ea is SUCCESS; public /health reports status ok/version cci-nj-perf-2026.10.31.1. Its saved deployment bundle carries the exact current MASTERLOG.py with two-row step climb/descent and navaid name/identifier rules. Focused two-row geometry regression passed again. No new deployment or application/data changes were needed; newer North Jet changes were preserved. Cached PDFs still require Sync/regeneration. Prior documentation saved at .backups/20261103T025113806380Z/.

Deployment verified: d3517dcd-9a3a-48e3-961b-fe05444428ea reached Railway SUCCESS; public /health returned status ok and exact cci-nj-perf-2026.10.31.1. Staged 44 tests/startup passed; staged 16-page RLS and two-page TLR text match reviewed previews. No authenticated live pilot generation performed. Reload CCI and Sync/regenerate PDFs. Rollback target: archived 225d1708-3681-46e8-b2c4-21fd5caa723f. Verification-document backups: .backups/20261031T143649363084Z/; no schema/data migration.

Deployment verification correction: first upload f85b6d5b-d492-4667-9b70-c839a450f10d reached SUCCESS but the 39-character marker exceeded the server 32-character limit, so /health displayed dev. Shortened marker to cci-nj-perf-2026.10.31.1; redeploy pending. Prior marker/docs saved at .backups/20261031T143528406114Z/; no application behavior or data changes.

## 2026-10-31 — Deploy North Jet weight cases and compact JetPlan layout

- User-authorized rollout of reviewed compact fuel ladder, IAS two-line navlog with dashed separators, BOW/OEW fallback and 12 AFM takeoff cases. Landing has reference temperature-row layout with only supplied target result populated; other temperature corrections and VAPP unavailable. Anti-ice uses source setting with existing table-range note.
- Updated .release-version to cci-northjet-weight-cases-2026.10.31.1. Prior marker and documentation saved at .backups/20261031T143252491999Z/. Clean stage /private/tmp/cci-northjet-weight-cases-deploy clones current deployed bundle and overlays only reviewed North Jet modules/data, two test files and marker; no new files beyond deployed baseline, private flight/manual source files not included.
- Bundle startup/health and 44 focused staged tests passed. Deployment pending; rollback target 225d1708-3681-46e8-b2c4-21fd5caa723f. No schema, account or preference writes. Preserve unrelated local changes and live data when rolling back. Reload CCI and Sync/regenerate cached PDFs after rollout.

Deployment verified: 225d1708-3681-46e8-b2c4-21fd5caa723f reached Railway SUCCESS on existing mobilefos production. Public /health returned HTTP 200, status ok and exact version cci-northjet-clean-2026.10.31.1. Clean Phenom form, aligned one-page IAS navlog, profiles, editable 25.0% MAC target and manual-enhanced boxed performance tables are included. Staged startup, 42 focused tests, Hawaiian checks and actual-flight source/text/visual checks passed. No schema migration, user preference writes or authenticated live pilot generation performed. Reload CCI and Sync/regenerate cached release/TLR PDFs. Rollback: 59a31cdf-92b5-4041-beb1-b21e95150140; preserve subsequent flight/account data.

## 2026-10-31 — Clean Phenom release and prepare CCI rollout

- Removed simulator/source commentary from product pages, retained concise performance-condition notes, and replaced the Phenom navlog's concatenated ASCII stream with explicit columns and wrapped cells. Added computed ETA from scheduled OFF plus cumulative time; retained IAS, profiles, coordinates, MORA, route/frequency/FIR, actual-entry spaces and all fixes. Ten supplied KSAF–KSDL fixes now fit on one navlog page.
- Set the editable Aerobask CG target default to 25.0% MAC, preserving explicit northjet/cg values; target provenance is internal metadata. This is a selected simulator target, not station-derived CG or a verified envelope midpoint. No forward/aft envelope limits are invented.
- Changed MASTERLOG_NorthJet.py, northjet_reference.py, tests/test_northjet_generator.py, .release-version (cci-northjet-clean-2026.10.31.1), README.md and this log/DEPLOYMENT.md. New output/pdf/North-Jet-KSAF-KSDL-clean-RLS.pdf and clean-TLR.pdf have no prior versions. Initial backups: .backups/20261031T083911103718Z/. No schema/account/preference or simulator-state writes.
- Clean stage /private/tmp/cci-northjet-clean-deploy cloned from the previously deployed package, overlaying only task renderer/modules, AFM numeric dataset, tests and marker. Current server.py/release_engine.py hashes match that deployed baseline. Startup/health passed. Staged 42 focused tests passed (8 generator, 5 AFM, 6 ownership, 2 arrival, 15 schedule, 6 layout), plus Hawaiian checks. Actual-flight staged packet exactly matches reviewed local PDF text; 16-page RLS and two-page TLR. All packet pages rendered/inspected, changed pages at larger size; no text outside horizontal page bounds.
- Deployment pending. Rollback target 59a31cdf-92b5-4041-beb1-b21e95150140. No private XML, PDFs/manuals, config, database or backups are included in the upload. AFM/E1 assumptions and unimplemented runway/landing-limit corrections remain as documented; no claim of operational W&B validation. Restore task sources from backup for local rollback, preserving unrelated edits.

## 2026-10-30 — Expand all source TLR data locally after successful rollout

- Following verified CCI deployment 59a31cdf-92b5-4041-beb1-b21e95150140, expanded local MASTERLOG_NorthJet.py with complete source-field appendices for every departure/landing runway, conditions and dry/wet landing result. Source field identifiers and unknown codes retained; missing values remain dashes. No new performance calculations or AFM-derived N1. Deployed initial two-page renderer/package remains unchanged.
- Updated tests/test_northjet_generator.py and README.md; new output/pdf/North-Jet-KBNA-KCXO-177-TLR-full-data.pdf has no prior version. Backups before expansion: .backups/20261031T024616163463Z/; later module/test/PDF/doc snapshots under subsequent timestamped .backups directories. No schema/data or account changes.
- Six local generator tests passed, including preservation of unknown vendor fields and every supplied XML field/value. Actual-flight field coverage verified for all 363 TLR fields. Rendered all 15 report pages and inspected contact sheet; corrected an orphaned landing-distance row with a dedicated distance-data page and re-inspected the changed pages. Initial coverage assertion was adjusted to normalize PDF line wrapping, preserving comparison of full source values. Final compile and whitespace checks passed. This expansion is not deployed; no live authenticated generation was performed.
- Rollback local expansion by restoring the pre-expansion module/test from the backup above. Production rollback remains a0691e12-746a-4ba0-bb46-2d0ac45ba9fc; live new basic release remains cci-northjet-tlr-2026.10.30.1.

Deployment verified: 59a31cdf-92b5-4041-beb1-b21e95150140 reached Railway SUCCESS on existing mobilefos production. Public /health returned HTTP 200, status ok and exact version cci-northjet-tlr-2026.10.30.1. Staged startup, 34 focused tests and Hawaiian checks passed; both actual-flight TLR pages visually inspected and source-value checked. North Jet is selectable through existing settings; automatic companion is TLR. No authenticated live pilot generation, schema migration or preference writes. Reload CCI, select North Jet / TLR and Sync existing cached releases. Rollback: a0691e12-746a-4ba0-bb46-2d0ac45ba9fc. Further XML-performance expansion is local-only after this deployment checkpoint.

## 2026-10-30 — Prepare North Jet main release and source TLR for CCI deployment

- Added source TLR parsing and a two-page Takeoff & Landing Report to MASTERLOG_NorthJet.py. Includes conditions, all departure runway speeds/weight limits, planned-runway distances and dry/wet landing results. Main RLS includes the TLR and the normal companion response returns -TLR.pdf. Explicit TPS retains the source-WB companion. No AFM extrapolation, engine substitution or new aircraft performance calculation.
- server.py now defaults North Jet's report choice to TLR; registry from this chat exposes North Jet in existing format settings. Updated tests/test_northjet_generator.py, README.md, .release-version (cci-northjet-tlr-2026.10.30.1), CHANGELOG.md and DEPLOYMENT.md. New output/pdf/North-Jet-KBNA-KCXO-177-TLR.pdf has no prior version. Existing-file backups: .backups/20261031T024148868373Z/. No schema migration, database writes or user preference changes.
- Prepared clean /private/tmp/cci-northjet-tlr-deploy from explicit current runtime sources, dependencies, assets and current single timetable/data. Excluded local config, databases, backups, manuals, generated output and Release Studio. Current timetable hash/source-match and private-artifact scans passed. Original running deployment a0691e12-746a-4ba0-bb46-2d0ac45ba9fc is the rollback target. Deployment pending; current production /health not yet verified for new version.
- Validation passed: staged startup/health and 34 focused tests (North Jet 5, arrival 2, document ownership 6, schedule 15, reference-layout 6), plus Hawaiian rendering checks. Source-value check and visual inspection of both actual-flight TLR pages passed. No authenticated live generation or physical-device validation. Initial stage arrival check lacked its test helper; included helper and reran successfully. Rollback: restore this task's files from backups or redeploy the recorded running version, preserving unrelated edits/data.

Deployment verified: arrival fix `a0691e12-746a-4ba0-bb46-2d0ac45ba9fc` reached Railway SUCCESS; public health HTTP 200/status ok/exact version `cci-arrival-block-2026.10.29.1`. Staged 46 focused backend tests and six turn integration tests passed. The screenshot reproduction yields 18:39 + 3h20 = 21:59 destination local on Oct 29, replacing a stale Oct 30 card date; timezone-crossing/overnight checks passed. An initial broader run exposed independent inbound-arrival estimates being overwritten; correction now applies only with a departure estimate/actual OUT or existing automatic turn, preserving independent inbound updates; all six integration tests then passed. Final date-rendering regression, template JS and isolated startup/health reran successfully after the display-date amendment. Four client regressions, workbook hash/source-match/clean-artifact checks passed. No authenticated live pilot record or Apple visuals inspected; no actual OOOI edits. Reload CCI. Rollback 25bb1844-93f4-481c-85f0-e0c922d386c8 preserving event corrections. Final documentation backups .backups/20261029T230028046591Z/.

## 2026-10-29 — Preserve block duration in turn-delayed arrival

- Screenshot showed PLS 18:39 → PHL 01:57 despite a displayed 3h20 block. Turn propagation independently shifted an already delayed arrival estimate, allowing departure and arrival delays to diverge. Uncompleted arrivals now use departure delay once plus dispatch block duration (published duration/clock fallback), with station timezone conversion. Save corrected arrival estimates even if no additional turn delay is needed; actual IN/completed records remain unchanged.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T225730678269Z/. New tests/test_arrival_block.py has no prior version. No schema changes or bulk production event edits. Validation/deployment pending; live user's actual record uninspected. Rollback 25bb1844-93f4-481c-85f0-e0c922d386c8 preserving recorded corrections.

Deployment verified: MOT/block correction `25bb1844-93f4-481c-85f0-e0c922d386c8` reached Railway SUCCESS; public /health returned HTTP 200/status ok/exact version `cci-mot-block-2026.10.29.1`. Exact staged 44 backend tests passed, including PHL–PLS round-trip published blocks 3.10+3.14=384 minutes despite delayed clock spans, turns excluded from block, actual duration precedence and MOT remaining a time even if limit metadata is exceeded. Four client regressions, template JS, isolated startup/health, current master hash, source-match and clean-artifact checks passed. The 3.10/3.14 fixture reflects inspected legacy route data, not verified current production OOOI; no pilot events or workbook rows were changed. Reload CCI. Live authenticated/device visuals remain unverified. Rollback bebda269-46a3-4c25-addd-166b2bc61118 preserving user corrections. Final documentation backups .backups/20261029T225510260356Z/.

## 2026-10-29 — Restore MOT and use published block durations

- Removed projected/recorded flight-time warning text replacing MOT and the added daily flight-total label, as requested. MOT remains its dated local/Zulu time; limit metadata remains available without replacing the time.
- Unflown legs now use explicit published pairing block (H.MM), then dispatch flight_time, before paired clock fallback. Delayed estimated clock spans no longer override an existing block duration. Completed actual OUT–IN remains authoritative; 30-minute turns affect countdown only. Current master legacy row identifies PHL–PLS 3.10 and return 3.14 (6h24), matching user's approximate duration; production event totals were not directly inspected.
- Files: server.py, tests/test_fdp_history.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T225005635619Z/. No new files, schema changes or event edits. Validation/deployment pending. Rollback bebda269-46a3-4c25-addd-166b2bc61118, preserving event corrections.

Deployment verified: FDP/history fix `bebda269-46a3-4c25-addd-166b2bc61118` reached Railway SUCCESS; public /health HTTP 200/status ok/exact version `cci-fdp-history-2026.10.29.1`. Exact staged 43 backend tests passed, including completed-day IN comparisons, expired-day missing-IN status, genuine late IN, isolated delayed departure without 23-hour inflation, paired estimates, actual duration precedence and projected/recorded warning totals. Four existing client checks, template JS, isolated boot/health, master hash, source-match and clean-artifact scan passed. No production event edits or authenticated pilot record inspection; current PHL–PLS actual totals cannot be established from screenshot alone. Reload scorecard for recorded/planned breakdown. Apple visual QA remains unverified. Rollback `68b2d812-1f80-4462-8298-4c524b1010f0`, preserving event corrections. Final documentation backups .backups/20261029T224652459796Z/.

## 2026-10-29 — Correct historical FDP and explain flight-time warnings

- Screenshot showed old duty days accumulating 42h/15h over against the current clock. Signed-day scorecard now uses the same dated deadline as MOT, compares completed days to final recorded IN and labels expired days missing final IN without claiming a confirmed exceedance.
- Fixed mixed-source planned duration: a lone delayed OUT cannot combine with old scheduled IN and wrap a short flight toward 24h. Use paired estimates, paired schedules or pairing clocks. Flight warnings distinguish projected vs recorded totals and show the total/limit; day explanation shows actual plus planned components. No limits increased and no events invented.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T224502942034Z/. New tests/test_fdp_history.py has no prior version. No database/schema/migration or bulk production edits. Local/staged validation/deployment pending; screenshot alone does not establish actual current-day flight totals. Rollback 68b2d812-1f80-4462-8298-4c524b1010f0, preserving event corrections.

Deployment verified: per-leg OOOI selector `68b2d812-1f80-4462-8298-4c524b1010f0` reached Railway SUCCESS. Public /health returned HTTP 200/status ok/exact version `cci-oooi-leg-picker-2026.10.29.1`. Exact staged 39 backend tests passed, including owner-filtered choices, correction/clear of an earlier flight, no changes to the current flight and denial of another owner's record. Four client checks (leg picker, native inputs, disruption controls, DECS), template JS, isolated startup/health, master hash, source match and clean-artifact scan passed. Live authenticated selection and Apple-device visuals remain unverified; no production flight events were edited. Reload and use View scorecard → Flight to correct. Only saved flight records are selectable. Rollback `afc045f6-ae09-43a4-ac64-710dfc6d3596`, preserving later user corrections. Final documentation backups .backups/20261029T224144854449Z/.

## 2026-10-29 — Select the exact flight for OOOI correction

- Added owner-filtered /flight-time/legs and a native Flight to correct select above the scorecard. Labels include event/departure date, flight, route, sequence, duty day and recorded state. The editor loads/saves/clears the selected flight, preserves selection after save/polling and updates Overview clocks only when editing the current flight. Includes all saved owned records, including earlier flights; unsaved pairing legs must first be generated.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T223941978878Z/. New tests/test_oooi_leg_picker.py and tests/oooi_leg_picker.cjs have no prior version. No schema changes or bulk event edits. Validation/deployment pending; Apple-device visuals remain unverified. Rollback afc045f6-ae09-43a4-ac64-710dfc6d3596, preserving user event corrections.

Deployment verified: native OOOI editor `afc045f6-ae09-43a4-ac64-710dfc6d3596` reached Railway SUCCESS; public health returned HTTP 200/status ok/exact version `cci-native-oooi-2026.10.29.1`. Exact staged 38 backend tests passed, including prior-day OOOI correction replacing a 26-hour record with 2 hours without duplicate counting and rejection of invalid chronological edits. Native-editor, disruption-controls and DECS client checks passed; template JS, isolated bundle boot/health, current-workbook hash, source-match and clean-artifact checks passed. New files: tests/test_oooi_correction.py and tests/oooi_native.cjs. No authenticated live pilot events were edited; Apple-device appearance remains unverified. Reload CCI and open Flight time via MOT to correct each event's UTC day/time. Rollback `7a66c4b1-120e-4b03-80f2-83cc2631b738`; preserve user event corrections. Final documentation backups .backups/20261029T223314934955Z/.

## 2026-10-29 — Native OOOI date/time correction

- Changed server.py Flight time editor to native HTML date/time controls, providing platform pickers on Apple browsers. All four OOOI dates and times are editable and explicitly UTC; existing events load in UTC. Removed automatic IN-date rewriting so correcting yesterday cannot silently change another event's day. Unrecorded events default to the saved OUT day where available. Native change events mark edits dirty to protect them from polling refreshes. Existing owner/ordering/future validation remains enforced; save replaces actual/completed events and recalculates history.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups .backups/20261029T223113195848Z/. New focused client/backend regression files have no prior versions. No schema/migration or bulk production event edits.
- Validation and deployment pending. Apple-device visual inspection unavailable; platform-native rendering is browser controlled. Rollback prior deployment 7a66c4b1-120e-4b03-80f2-83cc2631b738 or restore backups, preserving subsequent user corrections.

Deployment verified: Railway `7a66c4b1-120e-4b03-80f2-83cc2631b738` reached SUCCESS; public /health returned HTTP 200/status ok/exact version `cci-disruption-oooi-2026.10.29.1`. Both this OOOI/MOT fix and the preceding matching-SimBrief-date fix are included. Exact staged validation: 37 focused backend tests passed; DECS/disruption controls/pairing edit client checks, template JS, isolated boot/health, current-master hash, source-match and private-artifact checks passed. Simulator-only MTOW/A339 checks remain unavailable because local NACCloseout.operational_clock is missing; unrelated simulator files were not changed. No live authenticated OOOI record or SimBrief OFP was inspected; retained original records resolve on reload, while actually deleted events cannot be reconstructed. No schema migration, bulk data edit, flight signing or recovery acceptance in production. Rollback deployment `e9c5b32f-14a2-4ae6-8b1b-8d092303ca44`. Final documentation backup `.backups/20261029T222711144765Z/`; retained implementation snapshots `.backups/20261029T222439536213Z/` and `.backups/20261029T222502354684Z/` (older versions rotated to retain two).

## 2026-10-29 — Preserve disruption OOOI and MOT history

- Inspected cause: starred recovery sequences were excluded by exact sequence-number matching, hiding original retained-flight OOOI/FFD records and allowing blank duplicate generation. No evidence of deletion in recovery acceptance.
- Changed server.py: resolve original records only across the unchanged same-day flight/route prefix of a starred repair and same trip start date; regenerate retained flights into their original record; prioritize actual-event records over old blank duplicates; use active repaired duty on Overview; preserve recorded duty start on accepted recovery. Replacement flights and unrelated trips cannot inherit events. Existing repairs resolve retained records without migration.
- Files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; new tests/test_disruption_oooi.py (no prior version). Initial backups .backups/20261029T222406490327Z/; intermediate backups .backups/20261029T222502354684Z/ and timestamped snapshots. No schema changes or bulk production data writes. Prior SimBrief-date fix remains included.
- Validation: focused retained-record, OOOI preservation, actual-block MOT, replacement/unrelated-flight exclusion and regeneration regression passed locally. Staged broader checks/deployment pending. Actual production pilot record has not been inspected; missing/deleted events are not invented. Restore prior source backup or prior deployment for rollback.

## 2026-10-29 — Use SimBrief date for undated disruption flights

- Production traceback identified a DECS viewer failure: strict flight identity raised ValueError for an undated pairing-generated flight, causing HTML 500. User requested using the SimBrief date.
- Owned-flight reads now fill a missing departure date from the configured account's matching SimBrief OFP (flight number plus normalized origin/destination). Existing dates stay intact. Only departure/date/source fields are filled; schedule clocks, assignment and signatures are preserved. Uses the existing 15-second OFP cache and briefly throttles failed lookups. No unrelated OFP date or computer-date fallback.
- DECS viewer handles genuinely undated flights as a read-only summary/XML with an explicit Sync notice and null date, suppressing takeoff/acceptance identity until dated. Aircraft connection creation validates the date before token mutation and returns 409 rather than 500; device exchange remains strict.
- Files: server.py, aircraft_exchange.py, tests/test_decs_packet.py, tests/decs_packet.cjs, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Initial prior versions `.backups/20261029T183358105670Z/`; subsequent steering snapshot retained in timestamped backups. New tests/test_simbrief_disruption_date.py has no prior version. No schema migration or bulk/administrator flight-data edits; missing-date enrichment runs only on subsequent owned-flight reads.
- Local checks: five SimBrief date integration tests and six DECS regressions passed (PHL–PLS missing-date reproduction, matching/mismatched OFP, dated-record preservation, failure throttling, owner boundary, strict device identity and no token mutation); DECS client and template JS passed. Exact staged exchange checks/deployment pending. No production signing, aircraft loading or SimBrief dispatch performed.
- New clean stage /private/tmp/fos-simbrief-date-deploy-20261029 derives from current verified disruption-controls production; preserves Include/manual picker, fresh-pairing recovery, latest single master/fleet and release format. Release cci-simbrief-date-2026.10.29.1; rollback `e9c5b32f-14a2-4ae6-8b1b-8d092303ca44`. Source rollback must preserve any subsequently enriched flight dates.

Deployment verified: disruption controls `e9c5b32f-14a2-4ae6-8b1b-8d092303ca44` reached Railway SUCCESS. Public `/health` returned HTTP 200/status ok/exact version `cci-disrupt-ui-2026.10.29.1`. Exact staged validation: all 11 fresh-builder/Include/manual-selection tests passed; 69/70 focused unittest cases passed overall, with only the previously documented legacy direct-route-order assertion failing. All 12 JavaScript regression files, template syntax, fleet/pairing launcher checks, isolated boot/health, current-master hash, source-match and private-artifact scans passed. Required-airport candidates are prioritized ahead of the bounded departure cap. No production recovery acceptance, flight-state writes, schema migration or authenticated/device visual verification performed. Reload CCI for the controls; the single updated master/fleet/release-format safeguards are retained. Rollback `1f608a65-8457-45bc-aa78-49e0a8b55929`. Final documentation backup `.backups/20261029T171239221689Z/`.

## 2026-10-29 — Include airports and searchable fresh-day flight choices

- Added optional Include airports to disruption recovery: accepts/deduplicates up to 12 IATA/ICAO codes; all requested airports must occur from the recovery start through the selected replacement flying. Required-airport progress is retained in beam profiles and enforced in fallback, preview and acceptance. Manual prefixes satisfy already visited requirements; unrelated completed flying does not. Unknown/malformed airports return a readable validation error.
- Manual choices now search the complete legal flight pool before a 100-per-duty-choice cap, with soonest departure/local clock/flight number/destination/block sorting. Options-only requests avoid rerunning the automatic rebuild. Debounced search updates the choices in place, ignores stale responses and keeps the input node. Selecting a leg clears the consumed search.
- Fresh-duty choices allow the next occurrence of every timetable departure clock after minimum rest, using a MIN_REST+24h search window instead of the old 30h heuristic cutoff. The first flight starts the new report/FDP clock; minimum rest, same-duty connection and flight/duty/block limits remain enforced. No timetable, database/schema or production flight-state edits.
- Files: server.py, pairing_edit.py, tests/test_rebuild_pairing.py, scripts/check_all.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions `.backups/20261029T170050600764Z/` and subsequent timestamped snapshots (check-runner snapshot printed during validation). New tests/disruption_controls.cjs has no prior version and is included in standard checks.
- Local validation: all eleven fresh-builder/Include/manual picker backend tests passed, including Include rejection/normalization/fallback/manual-prefix/acceptance, full-pool filtering and a 33.5h-rest fresh first flight; disruption and edit tests passed. New client regression verifies Include payloads, independent flight search, retained input, stale-response isolation, sort and acceptance payload. Template JS and prior recovery DOM harness passed. Existing large-network direct-route-order assertion remains the previously documented failure. Exact staged checks and rollout pending; no authenticated production/device UI verification.
- New clean stage /private/tmp/fos-disruption-controls-deploy-20261029 derives from current verified single-workbook production, retaining updated master/fleet/release-format and upload safeguards. Release cci-disrupt-ui-2026.10.29.1; rollback `1f608a65-8457-45bc-aa78-49e0a8b55929`. Restore source from backups or redeploy rollback while preserving subsequent edits.

Deployment verified: single-master release `1f608a65-8457-45bc-aa78-49e0a8b55929` reached Railway SUCCESS; public `/health` returned HTTP 200/status ok/exact version `cci-network-2026.10.29.1`. The uploaded root workbook exactly matches local SHA256 `3118c4330e1541d941e4e48101da8ae73b536af9f1fce41fe31ad377de8e0432`. Staged Network and route-handler checks returned 5,865 total entries and updated PHL–CMH 5454 0830–1020, PHL–SFO 3222 1100–1416, MIA–MTY 3306 1026–1153. All 22 focused unittest cases, fleet/pairing launcher checks, template JS, Network/pairing-search client checks, shell syntax, isolated boot/health, workbook hash and clean-artifact scans passed. Production container inspection via Railway SSH could not run because this host has no SSH key; no key or account permissions were changed. Live authenticated Network UI was not inspected. Reload CCI to request the updated timetable. No database/schema or live flight-state edits. Rollback: `8891cf34-b3b0-4293-a141-d68dfa689e96`. Final documentation backup: `.backups/20261029T165827697764Z/`.

## 2026-10-29 — One workbook and current Network timetable

- Root cause: recent clean runtime stages retained an older master workbook (2,949 populated Smart Routes rows/5,787 directional Network entries), while the current local workbook has 2,988 rows/5,865 entries. The updated saved timetable was missing from deployment, rather than from Network filtering.
- The root NAC SMART ROUTES.xlsx is now the only working master. Confirmed root/data copies have identical formula/value grids across all 12 worksheets, then backed up both and removed data/NAC SMART ROUTES.xlsx. Root workbook bytes remain unchanged. Legacy CSV files remain explicit legacy inputs only, not runtime fallbacks.
- Both fleet and pairing launchers now use the current-workbook/isolated-startup preflight. Missing/stale workbooks and duplicate data-folder workbooks stop publication. Pairing launcher also carries railway.json/Procfile and the shared dependency/bootstrap check.
- Files changed: scripts/check_deploy_bundle.py, tests/test_deploy_bundle.py, upload_pairings.command, tests/test_pairing_upload.py, tests/test_master_workbook.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; removed redundant data/NAC SMART ROUTES.xlsx. Backups `.backups/20261029T165531825647Z/`; prior initial preflight versions `.backups/20261029T165324845950Z/`. No new project files or database/schema changes. Restore the duplicate from backup only if rollback requires it.
- Validation: duplicate/stale/missing master gate tests and pairing launcher checks passed. Root/data workbook cells/formulas matched before deletion; Network returns 5,865 entries from the current master, and qualified NAC 320/737 and EMY E145/E175 loader checks passed. Six unscheduled entries with blank clocks remain unchanged in the workbook (all-fleet strict loader rejects them; no schedule times were invented). Exact staged checks/deployment pending. No production pairing/flight edits or saved-document regeneration.
- New clean stage /private/tmp/fos-network-master-deploy-20261029 derives from verified fresh-pairing production, overlaying current root master, preflight/launcher checks and marker/docs only. Release cci-network-2026.10.29.1; rollback `8891cf34-b3b0-4293-a141-d68dfa689e96` restores the prior timetable/runtime. No runtime UI/recovery implementation changes in this release.

Deployment verified: fresh-pairing release `8891cf34-b3b0-4293-a141-d68dfa689e96` reached Railway SUCCESS. Public `/health` returned HTTP 200/status ok/exact version `cci-fresh-pair-2026.10.29.1`. Exact staged checks: all six fresh-pairing tests passed, including both own imported and shared-library donor borrowing with source/cache preservation. In total 56/57 focused unittest cases passed; only the previously documented legacy direct-route-order assertion fails. Fleet validation, all 11 JavaScript regressions, template syntax, isolated bundle startup/health, clean-artifact and source-match scans passed. No database/schema changes, source pairing deletion, live crew allocation or production recovery acceptance performed; authenticated production/device UI remains unverified. Reload CCI and start a new preview. Rollback: `dfab121a-dc4d-4710-bd1b-e3939000fe38`. Final documentation prior versions: `.backups/20261029T164507266202Z/`.

## 2026-10-29 — Build a fresh, fuller pairing after disruption

- Purpose: prioritize remaining original duty days, then flight count, then block credit, instead of the quickest/simple route home. Searches can revisit airports and continue after an early base arrival; a flight occurrence cannot be used twice. Existing duty/rest/connection/block limits still apply, and all proposals are replayed before acceptance.
- Eligible donor flights come from the current pilot's other imported pairings and shared library packs for the same operator and fleet qualification, across bases. Pack filtering occurs before loading sequence JSON. Donor timetables are copied into a request-local network; donor records/shared cache remain unchanged. Source pairing references display on proposals and persist on accepted legs. Completed flying stays in place.
- UI: Build a fresh pairing is primary; original planned continuation remains secondary. Defaults to filling the original remaining duty-day window. A bounded search may return shorter options; the existing two-extra-period return fallback is used only when no legal return is found in that window. No live crew-allocation model or source pairing deletion is introduced.
- Files: server.py, pairing_edit.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions `.backups/20261029T163627807919Z/`. New tests/test_rebuild_pairing.py has no previous version. No database/schema changes.
- Local validation: six fresh-builder tests passed, covering day/flight/block ranking, revisits, duplicate occurrence protection, continuation from base, empty initial day, cancellation/fallback, qualified donor selection and authenticated preview/accept with donor/cache/prefix preservation. Master-network check returned 3 duty days/10 replacement flights in about 0.4 seconds. Template JavaScript, recovery DOM checks, disruption and pairing edit checks passed. Prior recovery-route suite retains its known unrelated direct-route-order assertion failure. Exact staged checks/deployment pending; production user acceptance/device visuals remain unverified.
- New clean stage `/private/tmp/fos-fresh-pair-deploy-20261029` derives from verified current recovery-fix production, preserving release-format, fleet and startup safeguards. Release cci-fresh-pair-2026.10.29.1; rollback `dfab121a-dc4d-4710-bd1b-e3939000fe38`. Restore backed-up files or redeploy rollback version, preserving any later changes.

Deployment verified: recovery fix `dfab121a-dc4d-4710-bd1b-e3939000fe38` reached Railway SUCCESS. Public `/health` returned HTTP 200/status ok/exact version `cci-recovery-fix-2026.10.29.1`; live shared stylesheet matches staged bytes. Latest release-format/two-row navlog and unchanged fleet roster/artwork were retained. Exact staged checks: 50/51 focused unittest cases passed (only the pre-existing large-network direct-route-order assertion fails), fleet launcher validation, all 11 JavaScript regressions, template syntax, isolated boot/health, shell syntax and private-artifact scans passed. Fleet validation helper `upload_fleet.py` was added unchanged to staging after an initial staged launcher test identified its absence; that check then passed. No database/schema or production flight-state writes; authenticated production recovery acceptance/device visuals remain untested. Reload CCI and start a fresh recovery preview. Rollback: complete restored deployment `cf5e6945-a4f4-470f-8372-de9f2ce46e49`. Final documentation backup: `.backups/20261029T163302113544Z/`.

## 2026-10-29 — Restore CCI and correct pairing recovery identities/clocks

- Incident: fleet upload `2ff28ebe-6b30-4b29-a92d-7a2f236955c5` crashed on missing `takeoff_payload.py`. Restored complete verified layout package as `cf5e6945-a4f4-470f-8372-de9f2ce46e49` (Railway SUCCESS); public HTTP 200/status ok/version `cci-layout-2026.10.29.2` verified. The same fleet roster/artwork is present in the complete package.
- Recovery now overlays the assigned pairing's flight/route/published clocks onto a request-local qualified network without changing shared caches. Published elapsed arrival time stays separate from block credit throughout recovery pricing, replay and automatic/legacy continuation. Authorized delays move that elapsed span. Planned-number fallback substitution is removed; planned flying appears before explicitly labeled alternatives.
- Fleet launcher now includes railway.json/Procfile and completes missing local import dependencies, then requires isolated startup/health before upload. Reproduced against the failed upload bundle: six missing runtime modules were restored and startup passed. New scripts/check_deploy_bundle.py and tests/test_deploy_bundle.py have no prior version.
- Changed: server.py, pairing_edit.py, upload_fleet.command, tests/test_recovery_routes.py, tests/test_fleet_upload.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; backups `.backups/20261029T162728911600Z/`. New clean stage `/private/tmp/fos-recovery-fix-deploy-20261029` starts from the complete verified layout package; source before this fix matches that package. No database/schema changes or live flight-state edits.
- Local validation: new authenticated preview/accept retains assigned flight 200 at 1300–1430 despite changed master clocks; pairing-cache isolation, authorized delay, published-arrival/credit separation and no silent substitution tests pass. Recovery suite: 23/24 pass, with only the previously reproduced direct-route-order assertion failing. Deployment-preflight repair/failed-boot tests, fleet launcher checks, template JS and recovery DOM interactions pass. Staged checks and final fix rollout pending. Rollback: complete restoration deployment above; authenticated production/device UI remains unverified.

## 2026-10-29 - Keep all navlog fixes to two rows

- Corrected the previous name wrapping: every fix occupies exactly two rows. Step labels split BOTTOM OF / STEP DESCENT and TOP OF / STEP CLIMB, suppressing a redundant separate SD/SC label. Navaids retain name on row one and identifier on row two; long names fit within the name cell by reducing that label's font, without affecting numeric columns. Ordinary TOC/TOD and airport identifiers remain on row two.
- Files: MASTERLOG.py, tests/test_release_reference_layout.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions: .backups/20261029T152517097859Z/. New output/pdf/navlog-two-row-QC.pdf is a reconstructed visual review; no prior version applies. Source PDF documents and live flight data remain unchanged.
- Validation: 12 focused row geometry/pagination/PDF checks passed; six-case preview visually inspected. Exact staged checks and deployment pending. Release cci-layout-2026.10.29.2; new clean stage /private/tmp/fos-layout-two-row-deploy-20261029 derives from the verified .1 package with only the above source/test/marker/docs overlaid. Rollback 876579e5-19cb-4de9-87dc-f795052cb451. No schema/data migration. Existing PDFs require Sync after deployment.

Deployment verified: 876579e5-19cb-4de9-87dc-f795052cb451 reached Railway SUCCESS. Railway healthcheck passed; public /health confirmed status ok/version cci-layout-2026.10.29.1. Exact staged 51 focused tests, startup/health, syntax and clean-package/source-match checks passed. Current disruption server, recovery source and CSS matched the previous successful production package and were preserved. Final four-page reconstructed layout review was rendered and inspected; no authenticated production PDF regeneration was performed. Reload CCI and Sync saved release/TPS PDFs. No schema/data migration or production flight-state edits. Rollback d789aff0-26cd-4940-8c1d-79beceda915e. Final documentation prior versions: .backups/20261029T124136402201Z/.

## 2026-10-29 - Map, NOTAM label and navigation log reference pass

- Compared supplied real release navlog p5, chart p8 and NOTAM p9 against the supplied PHL-PDX release. Map and NOTAM pages now use reference A4 landscape proportions. Chart mastheads include chart kind, flight, route, departure date, tail and explicitly labeled OFP issue time when available; imagery remains the supplied SimBrief image, without claiming to reproduce the reference chart provider.
- NOTAM pages carry flight identity and document timestamp even before an airport block, plus Page n of total section pages. Airport role/name positions follow the reference. Long notice bodies now continue across columns/pages with identity repeated, rather than being truncated; full header fields fit their cells. Running labels use portable Helvetica.
- Navlog uses explicit named columns from XML instead of token-length guesses: missing course, long elapsed times and remaining distances stay in their own cells. Full fix names wrap; numeric headings align with their values. Reference table margins/column proportions and real continuation-page counts replace earlier geometry/counting. Manual/image breaks no longer increment page numbers without turning a page.
- Files: MASTERLOG.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md; new tests/test_release_reference_layout.py and output/pdf/release-map-notam-navlog-QC.pdf have no prior version at creation. Baseline backups .backups/20261029T123144905228Z/, including baseline.zip retained for rollback despite per-file two-version rotation. Later source/preview revisions are in timestamped .backups directories; latest preview prior version .backups/20261029T123857994012Z/.
- Validation: 51 focused local unittest checks passed, including five new column/continuation/identity/A4/map checks, plus Hawaiian renderer smoke. Four review pages were rendered and visually inspected; preview-only PDF merge retains source readers to preserve independent font resources. Exact staged checks and deployment pending. New release cci-layout-2026.10.29.1; clean stage /private/tmp/fos-layout-deploy-20261029 derives from verified disruption release, overlaying only MASTERLOG.py, focused tests, marker and docs. Rollback d789aff0-26cd-4940-8c1d-79beceda915e. No database/schema or live flight-state changes. Regenerate cached release PDFs with Sync after deployment.

Deployment verified: `d789aff0-26cd-4940-8c1d-79beceda915e` reached Railway SUCCESS. Public `/health` returned HTTP 200, status ok and exact version `cci-disruptions-2026.10.29.1`; live overview.css matches staged bytes (SHA256 a51fb20ddc56a80812446c2cbe6115574942760e400331054586e8170c3b14bb), and login requests stylesheet v9. Staged checks: 38 of 39 focused backend tests passed; only the previously reproduced large-network route-ordering assertion failed. All 11 JavaScript regression files, template syntax, startup/health and clean-package scan passed. No authenticated production acceptance or physical-device UI verification performed. Reload CCI to load the new interface. Rollback: `1ee6b6b0-7a45-42b2-90ad-7e9d72995151`. Final documentation backup: `.backups/20261029T122529582333Z/`.

## 2026-10-29 — Deploy disruption remainder builder and compact UI

- Prepared cci-disruptions-2026.10.29.1 for existing Railway mobilefos production. Full remaining planned pairing-day preview, automatic completion after manual choices, and compact accessible recovery UI. No database/schema changes or production flight mutation.
- Clean stage `/private/tmp/fos-disruptions-deploy-20261029` derives from verified production `cci-release-qc-2026.10.29.1`, overlaying only server.py, pairing_edit.py, static/overview.css, tests/test_recovery_routes.py, marker and workflow records. New stage has no prior version; private configuration, databases, backups and Git metadata are excluded.
- Release/record backups: `.backups/20261029T122328824171Z/`; implementation backups recorded above. Rollback deployment: `1ee6b6b0-7a45-42b2-90ad-7e9d72995151`. Staged verification and deployment pending. Known pre-existing large-network route-ordering assertion documented above; live authenticated/device UI verification remains unavailable.

Deployment verified: 1ee6b6b0-7a45-42b2-90ad-7e9d72995151 reached SUCCESS. Railway healthcheck passed; public /health returned status ok and exact version cci-release-qc-2026.10.29.1. Exact staged 54 tests and in-memory startup/health passed; source syntax and scoped whitespace checks passed. FI reference preview was rendered and visually checked after removing its extra introductory page; intermediate preview backup .backups/20261029T112816477383Z/. Final documentation prior versions: .backups/20261029T112928912980Z/. No production flight mutation or saved-document regeneration performed. Reload CCI and use Sync to rebuild cached release/TPS PDFs. Rollback: 8f26a336-5245-47ca-9199-108dbec4f606.

## 2026-10-29 - Real-release comparison and combined QC deployment

- Compared supplied ENY3936 release (41 pages), including release/fuel/time analysis, FI, map and document boundaries. No TPS appears in this attachment; A321 TPS checks remain based on the earlier supplied PDFs and controlled tests. Reference values are examples, not runtime defaults.
- Fixed FI timing/fuel provenance: SKDBLK uses schedule, FLIPLN uses OFP planned air/block/taxi values, arrival fuel uses plan_landing. Recorded timezone-aware OOOI events populate actual clocks/durations; missing actuals, actual fuel, door-open and PREOFF data remain dashes. Planned passenger count is labeled PAX PLANNED. Removed invented delay offsets and actual load values. Retained prior map/TPS separation, heading and ATOW fixes.
- Files: fos_pages.py, release_schedule.py, tests/test_release_schedule.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Prior versions: .backups/20261029T112615813770Z/. New output/pdf/release-QC-reference-pass.pdf reconstructs FI plan values solely for review; no original release XML was available and no prior version applied at creation.
- Validation: 46 focused local tests passed, including reference schedule 02:22 versus plan 02:18, actual OOOI 02:09 and unknown/partial actuals. Exact staging checks and deployment pending. Release cci-release-qc-2026.10.29.1; clean stage /private/tmp/fos-release-qc-deploy-20261028; rollback 8f26a336-5245-47ca-9199-108dbec4f606. No database/schema changes or production flight mutation. Regenerate saved PDFs with Sync after deployment.

## 2026-10-28 - Deploy release QC fixes

- User authorized deployment of schedule SKDBLK, map/TPS separation, header alignment and planned-runway ATOW fixes. Release cci-release-qc-2026.10.28.1; rollback is current successful deployment 8f26a336-5245-47ca-9199-108dbec4f606. Preserve current DECS/dispatch runtime source.
- New clean package /private/tmp/fos-release-qc-deploy-20261028 uses current local runtime import graph, release formats, tables, fonts/static assets, fleet assets and saved timetable. Local databases, config.json, environment files, backups, PDFs and Git metadata excluded. No database/schema migration, account changes or saved-release regeneration.
- Files: .release-version, DEPLOYMENT.md, CHANGELOG.md. Prior versions: .backups/20261029T035738702648Z/. New staging package has no prior version. Previous 52 focused tests and rendered QC preview passed; exact staged checks and live deployment verification pending. Existing PDFs require Sync after deployment.

Final deployment verified: 135e19f8-6f00-4c3c-a0f0-b6060eb75875 SUCCESS; public /health returns status ok/version cci-dispatch-2026.10.28.1. Shortened the initial oversized release label to fit the existing 32-character validator; also changed the JS digit regex to [0-9] to eliminate a Python invalid-escape warning. Node prefill and template JS checks passed again. Correction backups: .backups/20261028T170949554577Z/. Final stage: /private/tmp/fos-dispatch-schedule-20261028-final (new generated package, no prior version). No database migration or production SimBrief dispatch performed. Rollback: 50cdaf20-020a-4be4-a297-a1503a944f39.

Deployment verified: 8494ee27-88f4-417d-8eac-e17d4060d258 SUCCESS; public /health returned status ok but fell back to a73b41c because the release label exceeded 32 characters. Release/docs preparation backups: .backups/20261028T170816626160Z/; final documentation prior versions in matching timestamped backup. No production flight mutation, historical migration or live SimBrief dispatch performed. Reload CCI. Rollback: 50cdaf20-020a-4be4-a297-a1503a944f39.

## 2026-10-28 - Preserve schedule through delay and SimBrief redispatch

- Keep original internal scheduled and pairing clocks on import/merge; redispatch clocks remain estimates. SimBrief form now selects and normalizes the latest delayed estimate instead of retaining the prefilled schedule. Date-slip acknowledgement no longer replaces pairing clocks. Per user clarification, unsigned report/MOT can move; signed FFD anchor remains fixed.
- Files: server.py, README.md, CHANGELOG.md, DEPLOYMENT.md, .release-version; new tests/test_dispatch_schedule.py and tests/dispatch_time.cjs have no prior version. Source/docs backups .backups/20261028T170616474235Z/; release/docs backup is the timestamp printed for this deployment. No schema/data migration. Existing stored records normalize on next merge.
- Validation: 3 authenticated schedule/redispatch regressions, 8 display/report tests, 13 MOT tests, 5 turn integration tests, existing standalone reimport suite, four Node form checks and template JS passed. New package copies verified .2, overlaying source, marker, workflow documentation and focused tests. Live SimBrief generation not performed. Deployment pending. Rollback 50cdaf20-020a-4be4-a297-a1503a944f39.

Deployment verified: 50cdaf20-020a-4be4-a297-a1503a944f39 reached SUCCESS and Railway healthcheck passed. Public health reports cci-delay-mot-2026.10.28.2/status ok. Staged report-override and in-memory health checks passed. Release/document preparation backups: .backups/20261028T164842976758Z/. Final documentation prior versions retained in the timestamped backup from scripts/backup_files.py. Rollback: 7450aef3-e93a-49d7-a12f-f30d93e84603. Reload CCI; authenticated production signature/flight-card state remains unverified.

## 2026-10-28 - Follow-up: provisional MOT consumes every first-leg estimate

- Screenshot revealed noon departure with original 08:21 provisional MOT. _day_report_override incorrectly gated est_out on auto_turn; now reads the latest generated estimate, then pairing estimate, then generated schedule. Recorded FFD and legacy started-day protection remain authoritative.
- Files: server.py, tests/test_mobilecci_reference.py, .release-version, DEPLOYMENT.md, CHANGELOG.md. Source backups .backups/20261028T164807896047Z/; test correction backup .backups/20261028T164823317660Z/. Release/document backups are the matching timestamped backup printed for this rollout. New stage /private/tmp/fos-delay-mot-20261028-2 copies the prior clean package, overlaying server/test/marker only; no prior version.
- Validation: 8 display/report tests, 13 MOT tests and template JS passed. Noon unsigned departure reproduces report 11:00 and provisional MOT 14:11; signed report cannot move. First test expectation was corrected from 15:11 to 14:11 to match the existing table band. No schema/data migration or custom simulation-clock change. Deployment pending. Rollback: 7450aef3-e93a-49d7-a12f-f30d93e84603. Live signature state remains uninspected.

Deployment verified: 7450aef3-e93a-49d7-a12f-f30d93e84603 reached SUCCESS; public /health returned status ok and cci-delay-mot-2026.10.28.1. The first upload was interrupted after a final scan caught a disposable test database in staging; Railway recorded that attempt as FAILED (1f2e801d-be68-4a4b-a28a-122a5cc5f46c). Removed the generated test database/cache, rescanned successfully and deployed the cleaned package. No production database migration or flight-data edits performed. Final documentation prior versions: .backups/20261028T164457080238Z/. Authenticated flight-card/device verification remains unperformed; reload CCI to use the release. Rollback: redeploy 69149344-2f51-4431-9508-5a0c042f49e3.

## 2026-10-28 - Deploy delayed-time and MOT fixes

- Prepared cci-delay-mot-2026.10.28.1 for existing Railway mobilefos production. Fixes compact HHMM flight-card rendering/comparisons and PBS H.MM duration conversion in provisional MOT. Computer-clock simulation offsets are unchanged.
- Clean package /private/tmp/fos-delay-mot-20261028 created from Git archive plus current runtime import graph, launcher runtime assets and Smart Routes workbook; previous temporary release packages were unavailable. Local backups, config.json, environment files, Git metadata and databases excluded. No database migration or pairing upload.
- Validation: 26 focused local tests passed; staged 20 display/MOT tests, template JS and in-memory health/version passed. Deployment/live checks pending. Rollback deployment: 69149344-2f51-4431-9508-5a0c042f49e3.
- Files: .release-version, DEPLOYMENT.md, CHANGELOG.md; prior versions .backups/20261028T163831714899Z/. New temporary package has no prior version. Source-change backups are recorded in earlier entries. Authenticated production device behavior remains unverified.

## 2026-10-25 - Linked EMP identity for WebACARS

Prepared cci-linked-emp-2026.10.25.1 on the existing production CCI service. Source resolves the linked CCI account identity internally and upgrades old unbound grants without cockpit ID entry. Same browser authorization, owner checks, proof-key callback and expiry. No schema migration. Clean stage /private/tmp/fos-linked-emp-deploy copies the previously deployed onboarding package, overlaying only aircraft_exchange.py, marker and its new isolated tests. Rollback f07f8475-af09-4c8f-80f4-c9cf450fa947.

## 2026-10-25 - Separate WebACARS device authorization from flight initialization

- Added account-authenticated, CSRF-protected device setup without route or SimBrief entry. AOC Preflight supplies FROM, TO and numeric SimBrief ID; exact owned-flight validation binds the first verified ID to the device.
- Existing proof-key/single-use callback, 90-day expiry, flight ownership, token revocation and release acceptance remain enforced. Added a bearer-authenticated GET device-status check without an OFP fetch. No database schema change or migration.
- Affected source: aircraft_exchange.py and .release-version. Workflow/release documentation updated. Prior versions: .backups/20261025T204933641678Z/ (older backups retained).
- Validation: 6 new onboarding tests and 7 existing device regressions passed; complete staged startup/health passed. Release cci-device-2026.10.25.1 deployed successfully (c515d996-cc83-45ea-a7f3-c3a3021455a4); public health confirmed the release. The final .2 refinement refreshes the locked grant before first-ID binding so concurrent requests cannot overwrite a prior binding; 6 onboarding tests passed again. Final source backup: .backups/20261025T205352750505Z/. Production .2 rollout is pending.
- Rollback: restore backed-up files and redeploy 2b917a60-9406-4475-85ab-531e4d8f0759. New device setup requires an existing owned CCI flight as its storage anchor; authorization itself does not select or load that flight.

## 2026-10-25 - Deploy Smart Routes workbook reader

- Release cci-master-xlsx-2026.10.25.1; deployment 2b917a60-9406-4475-85ab-531e4d8f0759
  reached SUCCESS; public health confirmed status ok and the exact release.
  Builder/recovery and Network use saved Smart Routes workbook values; no CSV
  fallback or arrival rebuilding. Existing imported PBS records are unchanged.
- Rollback deployment b941e316-6863-45ec-a2db-f7be8aa20069. Clean stage:
  /private/tmp/fos-master-xlsx-deploy. Includes master workbook and openpyxl.
  No database/schema migration, pairing upload or production-variable changes.
- Source/marker/docs backup: .backups/20261025T204205499342Z. Validation: 30 focused tests passed
  in isolated runs; staged startup, health/version, workbook and Network checks passed.
  Live checks covered deployment status and public health/version; authenticated
  production scheduling was not exercised. Final documentation backup: .backups/20261025T204401973581Z/.

## 2026-10-24 - A339 Trent override and auxiliary tables

- Release cci-a339-tps-2026.10.24.2 submitted to existing mobilefos production.
  Deployment 2cead12d-8799-4d48-9f50-d29455852d04 reached SUCCESS;
  public health returned status ok and the expected .2 version. Production
  document regeneration was not exercised.
  Clean stage /private/tmp/fos-a339-deploy-stage-2 uses the same packaging and
  exclusion checks as .1. Includes user-requested Trent override for A339-base
  profiles plus A330-300 GE F/S/green-dot and nose-up-unit trim proxy tables.
- 27 focused tests passed; staged health and 14C/711ft N1 lookup passed.
  Rollback: df56ff13-ba73-4204-b3e5-bf8a5315fe56 (.1).
  Prior marker/docs: .backups/20261024T152438697247Z/.
  No database migration or saved-document changes; Sync regenerates cached TPS.

## 2026-10-24 - A339 TPS release

- Requested deployment: df56ff13-ba73-4204-b3e5-bf8a5315fe56,
  version cci-a339-tps-2026.10.24.1, existing mobilefos production service.
- Railway reached SUCCESS. Public /health returned status ok and the expected
  cci-a339-tps-2026.10.24.1 version. Authenticated production TPS regeneration
  was not performed; use either Sync in CCI to regenerate existing documents.
- Clean stage: /private/tmp/fos-a339-deploy-stage, Git archive plus current
  local server import graph, runtime table, font/static/fleet assets. Package
  scan rejected local databases, config.json, Git metadata and backup folders.
  In-memory staged startup/health passed; 23 focused A339/CG/TPS tests passed.
- Rollback deployment: d8fc003b-9bff-456b-80dc-bb96329d1915.
  Prior release marker/docs: .backups/20261024T151218272908Z/.
  No database migration, pairing upload or saved-flight edits. Existing TPS
  documents must be regenerated via Sync after the release becomes healthy.

## 2026-10-18 - CCI utilities and release/TPS spacing

- Final production release `cci-polish-2026.10.18.2`, deployment
  `33e5e2fa-98ff-41e9-abe5-bb73f75f232a`, reached SUCCESS on existing
  Railway `mobilefos`. Public health returned `status: ok`, that version and
  48 archived legs. The four served static assets matched local SHA-256 hashes.
- Includes Apple-style Station Clocks, route filters/sorting/return routes,
  fleet navigation/focus fixes, TPS weight-column alignment and fixed-width
  PDF page-edge/orphan-heading spacing. Existing aircraft-device integration,
  security module and bundled PDF font were included in the package.
- Clean stage: `/var/folders/y7/t71yw9_x4bx8p6zygj_0_gf80000gn/T/fos-railway-cci-polish-bd4o3x6i`. Built from a Git archive plus the current local
  Python import graph, selected timetable/fleet data and browser assets.
  Verified no `.backups`, local database, `config.json` or Git metadata was
  uploaded. Staged in-memory startup and health smoke check passed.
- Final local suite: 65 commands, 62 passed; three pre-existing simulator/
  performance checks failed (partial NACCloseout dependency, Airbus table
  object-identity assertion, Lua N1 logger). All new/changed feature, PDF,
  uploader and template checks passed. A321 TPS and FOS release previews were
  rendered and visually sampled; all nonblank FOS text tokens were preserved.
  Browser verification used isolated local demo data at phone/tablet sizes.
  Authenticated production Home/Station Clocks and MIA/LGA lookups also passed;
  production document regeneration was not exercised.
- No schema migration, saved-flight mutation, pairing/fleet upload, installed
  simulator-plugin update or physical-printer test was performed. Cached PDFs
  require explicit Sync to regenerate. The first polish build `.1` also reached
  SUCCESS; `.2` includes the final equal-height clock headings.
- Pre-run production deployment for rollback:
  `8fb71181-d6af-4723-860a-8a06ca0ea2e0` (`cci-device-2026.10.17.2`). Redeploy
  that version and restore the backed-up release marker if rollback is needed.
  Prior local documents/marker are preserved under
  `.backups/20261018T051737963181Z/session-baseline/`;
  source backup details are recorded in `CHANGELOG.md`.

## 2026-10-17 - Deploy CCI scheduled-time labels

- Published release `cci-scheduled-time-2026.10.16.1` to existing Railway
  `mobilefos` production. Deployment `e4ea535a-663e-4ae1-b7cf-afce1dbbcbff`
  reached SUCCESS; public `/health` returned `status: ok` and that version.
- Used the deployment launcher's packaging procedure in isolated bundle
  `/private/tmp/fos-railway-4Rco8U`, without its pairing-upload step.
  Staged startup and six focused display tests passed. No backup directory,
  local database or config.json was present in the upload. Authenticated CCI
  browser behavior was not checked; no schema/data migration was performed.
- Updated `.release-version`, `DEPLOYMENT.md` and `CHANGELOG.md`; prior versions
  are in `.backups/20261017T035803229473Z/`. The new staging directory has no
  prior version. Roll back by redeploying previous deployment
  `aa644f47-85e6-405a-9a5c-f275dac1d14e` and restoring the release marker.

# Production update - October 15, 2026: Shared TPS column layout

- `tps-layout-2026.10.15.1`, deployment
  `836d36cb-4e96-470a-9357-6f33790bc2c7`, reached SUCCESS on mobilefos production.
  Live health confirmed status ok and `tps-layout-2026.10.15.1`.
  New tps_layout.py is shared byte-for-byte with NAC Closeout. A32F station,
  weight, MAX/CG/STAB/F/S and 56-column runway fields align; other fleets keep
  their distinct header/thrust/retraction/V215/VFS branches.
- Tightens Airport Notes spacing and places estimated improved limits under
  RWY rather than CLIMB. User-approved passenger/cargo formatting, estimated
  analysis, five-degree margin and disabled primary-flap enforcement remain.
  No forced pagination rule changes.
- Plugin installed with backup PythonPlugins/.backups/20261015T183622839643Z/;
  all64 installed plugin tests pass. New formatter and receipt test had no
  prior versions. Backend backups: .backups/20261015T183014300426Z/.
  Ten TPS integration tests, two layout tests, the character-grid regression,
  packet/client tests and embedded-JS check pass. Actual CCI exporter and
  ACARS receipt PDFs were rendered and visually checked. Physical printer
  output is untested; external print preferences remain unchanged.
- Both deployment launchers and the plugin sync script include tps_layout.py.
  Clean bundle: /private/tmp/fos-railway-aim-cg-eCypzU. Restore prior files,
  redeploy and reload XPPython to roll back. No database/aircraft-load changes.

# Production update - October 15, 2026: Disable primary-flap matching

- `tps-fixes-2026.10.15.3`, deployment
  `0f275c54-8ea5-4f35-862e-bfc062c374e8`, reached SUCCESS on mobilefos production.
  Live health confirmed status ok and `tps-fixes-2026.10.15.3`.
  ENFORCE_AIRBUS_PRIMARY_FLAP=False retains the implementation but prevents
  secondary flap differences from generating FLAP N/A. Per-runway source
  data, explicit source restrictions and existing missing-data checks remain.
- All10 TPS integration tests and the character-grid regression passed,
  including switch-off and switch-on behavior. STD N/A remains independent.
  Backups: .backups/20261015T182239666905Z/. No plugin or database changes.
  Restore the backed-up renderer/redeploy the prior release to roll back.

# Production update - October 15, 2026: AOM corrections and ZFW master CG

- Release `tps-fixes-2026.10.15.2`, deployment
  `8c6be2bc-fedf-47cd-8eaa-1c4f4e9956b0`, reached SUCCESS on mobilefos production.
  Live health confirmed status ok and `tps-fixes-2026.10.15.2`.
  This scopes the MAX-IMP change to Airbus. Prior deployment
  `6c35a8a0-2485-4f9f-a550-3e62a3597431` reached SUCCESS; live synthetic query
  confirmed schema2, ZFW master24.5, CCI TOW24.8, trim N/U1.0, apply_loading=false.
  ZFW CG is the schema2 master target. CCI prints normal ZFW CG/TOW CG/STAB;
  its TOW CG is explicitly user-authorized simulated ZFW+0.3, capped at34.
  No separate AIM line remains. The plugin never applies this TOW proxy as
  actual CG or overwrites its closeout CG. Send ZFW CG for future distribution.
- Corrects normal A32F AOM lookup weight to PTOW, explicit MAX-IMP handling,
  A/AFM suffix distinction, primary/secondary flap policy, unknown placeholders
  and STD N/A. Retains the five-degree temperature margin and estimated Airport
  Analysis by user direction. Empirical MAX APU corrections remain approximate.
- Nine TPS integration tests, three packet/auth/client tests, seven capture
  tests, four security tests, character-grid/client Sync/embedded-JS checks,
  and all61 installed plugin tests passed. Live simulator loading is untested.
- Plugin backup: PythonPlugins/.backups/20261015T181725781244Z/.
  Backend backup: .backups/20261015T181433477277Z/ and prior timestamped versions.
  Restore backed-up files/redeploy previous version and reload XPPython to roll
  back. No database migration. The clean bundle remains
  `/private/tmp/fos-railway-aim-cg-eCypzU`.

# Production update - October 15, 2026: TPS fixes and automatic CG target

- Release `tps-fixes-2026.10.15.1`, deployment
  `6143e0fd-5051-4141-8152-4f83f6e8d26a`, reached SUCCESS on mobilefos production.
  Live /health returned status ok and `tps-fixes-2026.10.15.1`.
  Includes low-FLEX interpolation, landing MTOW-L, most-restrictive ATOW cap,
  separate A321 aim-CG/trim and explicit Sync document rebuilding.
- CFM MAX APU ON deltas come from existing TPS group medians rather than
  paired simulator captures. No new FLEX bleed correction is inferred.
- Shared numerical modules installed in NAC Closeout with backup
  `NACCloseout/.backups/20261015T180444009736Z/`. All 61 installed plugin tests
  passed. Seven thrust tests, two TPS integration tests, three packet tests,
  three shared table tests, six fallback tests, four security tests, the
  character-grid test, client Sync test and embedded-JS validation passed.
- Automatic packet release `aim-cg-2026.10.15.2` reached SUCCESS as
  `f894c84a-e4ab-42e2-b6fc-ef40b382bc5b`. Live public synthetic endpoint returned
  an A321 target with apply_loading=false. No iPad link transfer is required.
- Clean bundle: `/private/tmp/fos-railway-aim-cg-eCypzU`. No schema migration,
  private flight release generation, or simulator load was performed. Restore
  prior file backups/redeploy the prior bundle and reload the plugin to roll back.

# Production update - October 15, 2026: A319 CFM captures and TPS alignment

- Deployment `ec6ac1bb-71be-47ad-a3d6-4ab48dc60e5e` succeeded on `mobilefos`.
  Live health confirmed status ok, `docs-sync-2026.10.15.3`, and 36 archived
  legs. Adds full A319 CFM56-5B6/-5B7 captures with exact engine mapping.
  Shared tables now cover nine engines and 1,890 captured points. NAC Closeout
  was updated from the same sources; all points matched in both environments.
- Includes the aligned Airbus TPS maximum/runway N1/EPR columns from release
  `.2` (`589ef52f-e680-4594-a2e0-6e12ad098257`, SUCCESS). Other printed columns
  and numerical calculations retain their positions/behavior.
- Clean stage `/private/tmp/fos-railway-a319-complete-xWPdjY` overlays shared
  calculation/data modules, version and documentation on the prior verified
  package. All 23 backend and 61 current plugin tests passed; the executable
  TPS character-position regression passed. No live authenticated release was
  generated and no database/schema or environment changes were made.
- Backups: `.backups/20261015T173106980594Z/` for alignment and
  `.backups/20261015T173329282553Z/` for A319 integration. Plugin backups are
  in its `.backups/20261015T173438747892Z/`. Rollback to deployment
  `589ef52f-e680-4594-a2e0-6e12ad098257` for pre-A319 data or
  `678bc751-a587-42eb-b905-1479f25bd3d2` for the pre-alignment renderer.
  Regenerate the TPS to apply the new data and alignment.

# Production update - October 15, 2026: OFP regeneration and document sync

- Deployment `678bc751-a587-42eb-b905-1479f25bd3d2` succeeded on the existing
  `mobilefos` production service. Live health confirmed status ok,
  `docs-sync-2026.10.15.1`, and 36 archived legs.
- Added visible regeneration actions on Overview, Saved Docs and the viewer
  menu, separate read-only server sync, and return-to-app release checks.
  Open PDF tabs refresh together when another device saves a newer release.
- The clean package `/private/tmp/fos-railway-docs-sync-r7nAjj` overlays only
  the verified server, version and documentation on the prior A32F release.
  Client-state sync tests, release-isolation/metadata checks, four security
  tests, eight FFD tests, source compilation and embedded-JS checks passed.
  Live verification covered deployment status and public health/version;
  authenticated physical multi-device behavior remains unverified.
- No database migration, production-variable or account/flight mutation.
  Rollback deployment: `2fee6368-4ecc-446e-a4c1-9c9f2b6ed1c0`
  (`a32f-thrust-2026.10.15.3`). Backups:
  `.backups/20261015T171210764657Z/` and `.backups/20261015T171320010259Z/`.
  Refresh an already open app page once to load the new client code.

# Production update - October 15, 2026: Captured-only A32F and A319 IAE

- Deployment `2fee6368-4ecc-446e-a4c1-9c9f2b6ed1c0` succeeded on `mobilefos`.
  Live health confirmed `status: ok` and `a32f-thrust-2026.10.15.3`.
- Seven complete ToLiss capture sets now supply 1,470 A32F thrust points,
  including A319 V2524-A5. Legacy A32F ODM and generic V2500 grids were removed.
  Uncaptured A319 CFM and PW engines return unavailable. Shared performance
  modules also match the installed NAC Closeout sources byte-for-byte.
- Staged bundle `/private/tmp/fos-railway-a32f-captured-nSp8lO` overlays shared
  calculation/data/policy modules and the release label on the verified `.2`
  runtime. All 1,470 points were checked, 23 focused backend tests and 59
  plugin tests passed, and staged A319/A321 lookups passed. No database,
  schema, production-variable or account/flight changes were performed.
- Rollback: `fe16a0fd-a10b-4a6f-a3cc-883017ac521f`
  (`a32f-thrust-2026.10.15.2`). Documentation/version backups are under
  `.backups/20261015T170159858125Z/`; implementation backups are in CHANGELOG.
  Regenerate cached TPS releases to use these tables.

# Production update - October 15, 2026: Low-FLEX TOGA-anchor interpolation

- Deployment `fe16a0fd-a10b-4a6f-a3cc-883017ac521f` completed successfully on
  `mobilefos`. Live `/health` returned `status: ok`, version
  `a32f-thrust-2026.10.15.2`, and 36 archived legs. Image digest:
  `sha256:4161c8019ab266bd08f5f55758a2f0b676cf8a651a4c3e2ca1d222c5d0cb76f9`.
- ToLiss FLEX curves now use TOGA at actual OAT as their lower measured
  endpoint. Values from OAT through the first captured FLEX point resolve at
  each requested degree; unavailable Airbus thrust now prints `XXX`, not zero.
  A321 CFM56-5B3 OAT 27C / PA 19 ft verified FLEX 35/36/37 as
  97.3/97.0/96.7 N1 in the staged package.
- Clean stage `/private/tmp/fos-railway-a32f-lowflex-IqSeIG` reused release `.1`
  and overlaid the thrust lookup, TPS renderer, table, documentation and release
  label. Twenty-one focused tests passed with three optional-dependency skips.
  No database, schema, environment, account, flight or pairing-pack mutation
  was performed. Rollback deployment:
  `b3a40085-ba3b-4d49-b94a-5bed49f3d4ae` (`a32f-thrust-2026.10.15.1`).
  Pre-change records are under `.backups/20261015T150622Z/`.

# Production update - October 15, 2026: A320/A321 ToLiss TPS thrust tables

- Deployment `b3a40085-ba3b-4d49-b94a-5bed49f3d4ae` completed successfully on
  the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `a32f-thrust-2026.10.15.1`, and 36 archived legs. Image
  digest: `sha256:3cbe472a16f52d2a5417d6bd7efb5568771d4760e0d7a212f72b1325503ed560`.
- The active TPS lookup now uses 1,260 ToLiss rating cells for A320 CFM56-5B4,
  V2527-A5 and LEAP-1A26, and A321 CFM56-5B3, V2533-A5 and LEAP-1A33. Matching
  ToLiss grids supersede prior tables. PW engines remain unavailable pending
  complete captures.
- Clean stage `/private/tmp/fos-railway-a32f-thrust-4h7yST` reused the verified
  Hawaiian production bundle and overlaid only `SPEEDOTHER.py`,
  `toliss_a32f_thrust_tables.json` and `.release-version`. Staged representative
  CFM/IAE lookups and source compilation passed; the local focused suite passed
  20 tests with three optional-dependency skips. No database, schema,
  environment, account, flight or pairing-pack mutation was performed.
- Rollback deployment: `ff32347a-4aca-45a4-9dd2-f8ed6d7093b7`
  (`hawaiian-brief-2026.10.14.2`). Pre-deployment records are under
  `.backups/20261015T145833Z/`. Existing cached TPS releases require
  regeneration to use the new tables.

# Production update - October 14, 2026: Structured Hawaiian brief format

- Deployment `270a353b-09a7-45a7-9fa0-cb0bde27772a` completed successfully on
  the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `hawaiian-brief-2026.10.14.1`, and 31 archived legs.
  Image digest:
  `sha256:5b6904ffa1382787bebc5fa4b3b841409bfd7b72130858309134cced350e658a`.
- Settings now offers a selectable `Hawaiian` release. It follows the
  DCA24LA034 post-cover packet structure: release/version identity, HAL-style
  fuel and weight grid, ICAO FPL, wind summary, delay-fuel breakdown, MEL/CDL
  and briefing blocks, Hawaiian TLR takeoff/runway tables, weather, and airport
  NOTAM sections. It excludes the NTSB cover and is not an operator default.
- An initial deployment (`27628444-ee73-4f79-bc2a-6f9d38619ff5`) incorrectly
  wrapped the existing American/FOS body with Hawaiian page furniture. It was
  immediately replaced by rollback deployment
  `2eb40b4c-8995-4f0b-959b-20e53d80a2a0` before the corrected renderer was
  published.
- The corrected isolated package
  `/private/tmp/fos-railway-hawaiian-structured-kAe63v` passed the complete
  Python/JavaScript suite and contained no backup directory, database, or
  generated output. A representative 17-page release was rendered and visually
  inspected; Courier New is embedded.
- Startup logs show Gunicorn listening and its worker booting. No authenticated
  production release was generated. Existing cached releases require
  regeneration. No database, schema, environment, account/flight, or
  pairing-pack mutation was performed. Rollback deployment:
  `2eb40b4c-8995-4f0b-959b-20e53d80a2a0` (`md8x-tps-2026.10.14.5`). Final
  documentation backups are under `.backups/20261014T185700-0400/`.

# Production update - October 14, 2026: FOS Courier New

- Deployment `ebf84c3f-f9c0-4b22-a40d-d484918896bf` completed successfully on
  the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `md8x-tps-2026.10.14.5`, and 31 archived legs. Image
  digest: `sha256:7008d82fef781e6f2b0f9d34146be070e5825347de0d8d3d9bf7cd886926dc21`.
- FOS now uses the bundled regular Courier New face and embeds it in generated
  PDFs. JetPlan remains on built-in thin Courier. The continuous portrait FOS
  weather/NOTAM layout from the prior release is unchanged.
- The isolated package
  `/private/tmp/fos-railway-fos-courier-new-clean-a1SiMu`, based on the prior
  successful production package, passed the complete Python/JavaScript suite.
  It contained no backup directory, database, or generated output when
  uploaded.
- Startup logs show Gunicorn listening and its worker booting. Live verification
  covered Railway status and public health/version; no authenticated production
  release was generated. Existing cached releases require regeneration.
- No database, schema, environment, account/flight, or pairing-pack mutation
  was performed. Rollback deployment: `9de0f56f-f917-4ff5-9e2c-b2a20470e267`
  (`md8x-tps-2026.10.14.4`). Backups are recorded in `CHANGELOG.md`; final
  documentation backups are under `.backups/20261014T114100-0400/`.

# Production update - October 14, 2026: FOS text NOTAMs and Courier layout

- Deployment `9de0f56f-f917-4ff5-9e2c-b2a20470e267` completed successfully on
  the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `md8x-tps-2026.10.14.4`, and 31 archived legs. Image
  digest: `sha256:1a9f9d79c5f954a9202e55fe65c161177758294a7b068c12d8d7e759f9dc4efe`.
- FOS weather and NOTAM sections are restored to continuous portrait textual
  output instead of the shared FlightKeys landscape cards. FOS and JetPlan use
  portable built-in thin Courier. The MD-8x `PRES ALT` heading moves two
  character positions right while retaining the flight/date gutter.
- The isolated package `/private/tmp/fos-railway-md8x-font-notams-CdUzFI`,
  based on the prior successful production package, passed the complete
  Python/JavaScript suite. It contained no backup directory, database, or
  generated preview PDF when uploaded.
- Startup logs show Gunicorn listening and its worker booting. Live verification
  covered Railway status and public health/version; no authenticated production
  release was generated. Existing cached releases require regeneration.
- No database, schema, environment, account/flight, or pairing-pack mutation
  was performed. Rollback deployment: `a38df24e-10c5-4c97-bf5a-b6de6002e50b`
  (`md8x-tps-2026.10.14.3`). Backups are recorded in `CHANGELOG.md`; final
  deployment-record backups are under `.backups/20261014T112004-0400/`.

# Production update - October 14, 2026: Release-generation import repair

- Deployment `a38df24e-10c5-4c97-bf5a-b6de6002e50b` completed successfully
  on the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `md8x-tps-2026.10.14.3`, and 31 archived legs.
- This repairs the production `ImportError` where the new `MASTERLOG.py`
  required `distribute_md80_cargo` from a legacy `masterlog_core.py`.
  `MASTERLOG.py` now carries the matching limits and allocator locally, so a
  mixed-version core cannot disable release generation.
- The isolated package `/private/tmp/fos-railway-md8x-importfix-dCXpgg` passed
  the complete Python/JavaScript suite and a compatibility smoke test that
  deliberately removed all new MD-80 symbols from `masterlog_core` before
  importing `MASTERLOG`. The package contained no backup, database, generated
  PDF, or local TPS output.
- Railway startup logs show Gunicorn listening and its worker booting without
  an import error. The public release-status route redirects to login, and a
  direct container probe was unavailable because no Railway SSH key is
  configured; no authenticated production release was generated.
- No database, schema, environment, account/flight, cached release, or
  pairing-pack mutation was performed. Rollback deployment:
  `5274bc9f-171e-413b-b25d-b19093c966fc` (`md8x-tps-2026.10.14.2`). Backups
  are under `.backups/20261014T094913-0400/`.

# Production update - October 14, 2026: MD-8x spacing and cargo capacity

- Deployment `5274bc9f-171e-413b-b25d-b19093c966fc` completed successfully
  on the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `md8x-tps-2026.10.14.2`, and 29 archived legs.
- The MD-8x runway grid no longer prints the STAB/X.X column. Remaining
  columns and the TOW CG/O/RET/MM summary use open fixed-width spacing.
- MD-80 displayed cargo maxima are now F1 5,837 / F2 3,139 / A1 6,383 /
  A2 3,434 lb. They retain the historical five-compartment total of 18,793 lb
  after proportionally rolling the omitted middle bay into the four requested
  labels; F2 and A1 are distinct and the allocation remains aft-biased.
- The isolated package `/private/tmp/fos-railway-md8x-layout-355Txo`, based on
  the prior successful production package, passed the complete Python and
  JavaScript suite and imported successfully against an in-memory database.
  Test-created SQLite data was removed before upload; the package contained no
  backup directory, database, generated PDF, or local TPS output.
- No schema, environment, production account/flight, cached release, or
  pairing-pack mutation was performed. Existing cached TPS releases require
  regeneration; live verification did not generate an authenticated TPS.
- Rollback deployment: `0b8044ec-1850-4df9-9a12-c5846d77d607`
  (`md8x-tps-2026.10.14.1`). Release/documentation backups are under
  `.backups/20261014T020336-0400/`; implementation backups are recorded in
  `CHANGELOG.md`.

# Production update - October 14, 2026: MD-8x TPS and W&B format

- Deployment `0b8044ec-1850-4df9-9a12-c5846d77d607` completed successfully
  on the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `md8x-tps-2026.10.14.1`, and 113 archived legs.
- MD-8x TPS output now prints normal-rating EPR as `MAX`, maximum/reserve EPR
  as `RSV`, uses `A/C` for the bleed column, adds `EXT` after V2, and prints
  TOW CG once. FLEX EPR continues to use the MD-88 maximum-rating table.
- MD-80 W&B now uses F1/F2/A1/A2 cargo stations with the supplied zone limits
  and deterministic proportional aft-biased allocation. Other aircraft are
  unchanged.
- The isolated package `/private/tmp/fos-railway-md8x-23kAsm`, based on the
  prior successful production package, passed the complete Python/JavaScript
  checks and imported successfully against an in-memory database. It contained
  no backup directory, database, or locally generated TPS output when uploaded.
- No schema, environment, production account/flight, cached release, or
  pairing-pack mutation was performed. Existing cached TPS releases require
  regeneration; live verification did not generate an authenticated TPS.
- Rollback deployment: `ddf7047b-55ed-4884-85f2-3d0f4065eea8`
  (`a32f-aom-speeds-2026.10.13.1`). Release/documentation backups are under
  `.backups/20261014T014030-0400/`; implementation backups are recorded in
  `CHANGELOG.md`.

# Production update - October 13, 2026: A32F structural-limit AOM speeds

- Deployment `ddf7047b-55ed-4884-85f2-3d0f4065eea8` completed successfully
  on the existing `mobilefos` production service. Live `/health` returned
  `status: ok`, version `a32f-aom-speeds-2026.10.13.1`, and 113 archived legs.
- Structurally limited A32F runway rows now select the applicable normal AOM
  speed schedule even inside the ordinary MTOW-minus-ATOW threshold. Displayed
  `01`, `02`, and selected-row `*` configuration forms are normalized to the
  digitized AOM panel keys instead of silently retaining upstream speeds.
- The isolated package `/private/tmp/fos-railway-a32f-fix-ttZYOL`, based on the
  prior successful production package, passed the complete Python/JavaScript
  checks with `PYTHONPATH=.`. It imported successfully and contained no backup
  directory or database when uploaded. No schema, environment, production
  account/flight, or pairing-pack mutation was performed.
- Cached TPS releases still require regeneration. Live verification covered
  Railway success and public health/version; no authenticated production TPS
  was generated.
- Rollback deployment: `00c86f3b-eda6-44ea-8287-278695923f61`
  (`foreflight-export-2026.10.13.2`). Final documentation backups are under
  `.backups/20261013T235500Z/`; implementation and release-label backups are
  recorded in `CHANGELOG.md`.
- An initial upload from the unlinked staging directory created temporary
  Railway project `2f02effb-1a17-460c-a07f-c2100df66342`; it did not target or
  alter production. Project deletion remains pending explicit authorization.

# Production update — October 13, 2026: ForeFlight step climbs without registration

- Deployment `00c86f3b-eda6-44ea-8287-278695923f61` completed successfully
  and is running. Live `/health` returned `status: ok`, version
  `foreflight-export-2026.10.13.2`, and 113 archived legs.
- The ForeFlight Maps link no longer sends the SimBrief registration, avoiding
  an incorrect aircraft-profile/default-aircraft selection. Route, TAS, fuel
  flow, initial cruise altitude, and Zulu ETD remain.
- SimBrief step climbs are exported as ForeFlight waypoint constraints.
  Airway-contained fixes are inserted without breaking the remaining airway;
  the supplied JFK-LAX OFP reproduced `SAAME J6 MRB/F340 J6 HVQ` and
  `FSM/F360`.
- The isolated package `/private/tmp/fos-railway-foreflight-noreg-ZcItWB`
  passed the complete Python and JavaScript suite, imported successfully, and
  contained no backup directory or SQLite database. No database/schema
  migration, environment change, production flight mutation, or authenticated
  live ForeFlight export was performed.
- Rollback deployment: `2b0ec0c9-ebcd-414f-aca1-5ca4ce71a90f`
  (`foreflight-export-2026.10.13.1`). Final documentation backups are under
  `.backups/20261013T041948Z/`; implementation backups are under
  `.backups/20261013T043000Z/`.

# Production update — October 13, 2026: Expanded ForeFlight export

- Deployment `2b0ec0c9-ebcd-414f-aca1-5ca4ce71a90f` completed successfully
  and is running. Live `/health` returned `status: ok`, version
  `foreflight-export-2026.10.13.1`, and 113 archived legs.
- ForeFlight's Maps link now receives the full SimBrief route followed by all
  valid supported planning data available: cruise TAS, pounds- or
  kilograms-per-hour fuel flow, initial cruise altitude, aircraft tail/profile,
  and Zulu ETD. Missing/malformed optional fields are omitted independently.
- Existing saved legs require one SimBrief refresh/import to populate these new
  planning fields. No database/schema migration, environment-variable change,
  production account/flight mutation, or authenticated live ForeFlight export
  was performed.
- The isolated package `/private/tmp/fos-railway-foreflight-nkSe8M` passed the
  complete Python and JavaScript suite, imported successfully, and contained
  no backup directory or SQLite database when uploaded.
- Rollback deployment: `501e7fbc-684f-4a0c-8f8c-276a57a1c83d`
  (`tps-layout-2026.10.12.4`). Final documentation backups are under
  `.backups/20261013T041216Z/`; implementation backups are under
  `.backups/20261013T072000Z/`.

# Production update — October 13, 2026: Synchronized HI117 flight-card times

- Deployment `501e7fbc-684f-4a0c-8f8c-276a57a1c83d` completed successfully
  and is running. Live `/health` returned `status: ok`, version
  `tps-layout-2026.10.12.4`, and 113 archived legs.
- Saving HI117 OUT now immediately refreshes both the airport-local departure
  and the block-time arrival projection on the Overview card. The unrequested
  `Actual OUT` label was removed. Clearing HI117 times restores both clocks to
  their normal estimate/schedule priority chain.
- The isolated package `/private/tmp/fos-railway-arrival-pill-8pWU4V` passed the
  complete Python and JavaScript suite, imported the staged server, and
  contained no backup directory or SQLite database when uploaded.
- No database/schema migration, environment-variable change, production
  account/flight mutation, pairing-pack upload, or authenticated live HI117
  edit was performed.
- Rollback deployment: `1097acfe-1164-48bc-9172-c1e86b39e67b`
  (`tps-layout-2026.10.12.3`). Final documentation backups are under
  `.backups/20261013T070400Z/`; implementation backups are under
  `.backups/20261013T074000Z/`.

# Production update — October 12, 2026: Live HI117 departure-time refresh

- Deployment `1097acfe-1164-48bc-9172-c1e86b39e67b` completed successfully
  and is running. Live `/health` returned `status: ok`, version
  `tps-layout-2026.10.12.3`, and 113 archived legs.
- The Overview departure time now gives airport-local HI117 actual OUT priority
  over estimated and scheduled clocks. Saving or clearing HI117 times updates
  the visible value immediately without reloading; actual values are labeled
  `Actual OUT`, and clearing restores the normal estimate/schedule chain.
- The isolated package `/private/tmp/fos-railway-out-pill-Nxz1OD` passed the
  complete Python and JavaScript suite, imported the staged server, and
  contained no backup directory or SQLite database when uploaded.
- No database/schema migration, environment-variable change, production
  account/flight mutation, pairing-pack upload, or authenticated live HI117
  edit was performed.
- Rollback deployment: `aae00f5e-05cb-44e3-afd1-1bb7b137098f`
  (`tps-layout-2026.10.12.2`). Final documentation backups are under
  `.backups/20261013T073000Z/`; implementation backup is under
  `.backups/20261013T072000Z/`.

# Production update — October 12, 2026: Marked TPS corrections and immediate HI117 OUT delays

- Deployment `aae00f5e-05cb-44e3-afd1-1bb7b137098f` completed successfully
  and is running. Live `/health` returned `status: ok`, version
  `tps-layout-2026.10.12.2`, and 113 archived legs.
- The A32F TPS now prints the scheduled flight day in `FLT/DTE`, explicit
  unavailable placeholders `ZFW CG 0.0` and `STAB N/U 0.0`, and only usable
  intersection options in Airport Notes. The historical EPR/V-speed character
  grid is unchanged and protected by exact-string regression checks.
- A manually saved HI117 OUT now applies immediately. A late OUT marks the
  current flight delayed, projects IN with the published block, and cascades
  required turn/rest delay to following legs without counting the flight as
  completed until IN is recorded.
- The isolated package `/private/tmp/fos-railway-tps-correction-0aQoqe` passed
  the complete Python and JavaScript suite, imported the staged server, and
  contained no backup directory or SQLite database when uploaded. The supplied
  JFK-LAX XML reproduced all marked TPS corrections locally.
- No database/schema migration, environment-variable change, production
  account/flight mutation, pairing-pack upload, or authenticated live TPS/HI117
  edit was performed. Cached TPS releases must be regenerated.
- Rollback deployment: `4f03240e-b8dc-480a-9f12-8880c67750d1`
  (`tps-layout-2026.10.12.1`). Final documentation backups are under
  `.backups/20261013T071000Z/`; implementation backups are recorded in
  `CHANGELOG.md`.

# Production update — October 12, 2026: Historical TPS spacing and notes-only unavailable intersections

- Deployment `4f03240e-b8dc-480a-9f12-8880c67750d1` completed successfully
  and is running. Live `/health` returned `status: ok`, version
  `tps-layout-2026.10.12.1`, and 113 archived legs.
- A32F TPS output now follows the historical load-closeout character positions
  and spacing while leaving the unavailable ZFW-CG field blank. Unavailable
  intersections no longer consume any of the first five runway rows; they
  remain in Airport Notes and are marked `NOT USABLE`.
- The isolated package `/private/tmp/fos-railway-tps-layout-rSECND` passed the
  current Python and JavaScript suite, including nine intersection tests,
  seven A32F policy/table tests, and the fixed-grid layout regression. Its
  staged server imported successfully and the uploaded package contained no
  backup directory or SQLite database.
- No database/schema migration, environment-variable change, account/flight
  mutation, pairing-pack upload, or authenticated production TPS generation
  was performed. Existing cached releases must be regenerated to receive the
  new rendering behavior.
- Rollback deployment: `0595ca8e-e9f0-4237-ba05-5db201e675ee`
  (`a32f-speeds-2026.10.12.1`). Final deployment-record backups are under
  `.backups/20261013T063000Z/`; implementation backups are recorded in
  `CHANGELOG.md`.

# Production update — October 12, 2026: A32F ATOW normal speeds and visible intersections

- Deployment `0595ca8e-e9f0-4237-ba05-5db201e675ee` completed successfully.
  Live `/health` returned `status: ok`, version `a32f-speeds-2026.10.12.1`,
  and 113 archived legs.
- A319/A320/A321 variants covered by the supplied AOM now use exact-family
  normal-speed tables, interpolated at ATOW, when runway MTOW exceeds ATOW by
  strictly more than the smaller of 10,000 lb or 10% of MTOW. At the boundary
  or when limited, the TPS retains SimBrief speeds and its wind adjustment.
  A318, A20N, ambiguous identities, and out-of-table cases fail closed to
  SimBrief. Unusable selected intersections remain visible as an N/A row.
- The isolated package `/private/tmp/fos-railway-a32f-TLPZ4I` passed all current
  Python and JavaScript checks after current tests replaced stale tests from the
  Git snapshot. Seven A32F policy/table tests and eight intersection tests
  passed, the staged server imported successfully, and the package contained
  no backup directory or SQLite database at upload time. The supplied JFK-LAX
  XML also passed end-to-end TPS assertions locally.
- No database migration, environment-variable change, account/flight mutation,
  or pairing-pack upload was performed. Cached releases must be regenerated.
  Live verification covered Railway status and public health/version; it did
  not generate an authenticated production TPS.
- Rollback deployment: `05ec6c02-35c8-4b8b-a90c-ae2716aa1984`
  (`ios-ui-2026.10.12.2`). Release/documentation backups are under
  `.backups/20261012T230000Z/` and `.backups/20261012T231000Z/`; implementation
  backups are recorded in `CHANGELOG.md`.

# Production update — October 12, 2026: Stationary trip sidebar

- Deployment `05ec6c02-35c8-4b8b-a90c-ae2716aa1984` completed. Live health returned `status: ok`, `ios-ui-2026.10.12.2` and 112 archived legs. Served CSS SHA-256 matches the tested file: `7942105e314ab880ab2949f2c8377efed6da8fe4183d92cc2c4e2ed1b71ee03d`. Final documentation backup: `.backups/20261012T135100Z/`.

- Release `ios-ui-2026.10.12.2` keeps the trip sidebar beneath the header while the wider-screen flight list scrolls. Tall sidebar content scrolls independently above the bottom navigation. At 820px and below, normal page flow remains in place.
- Isolated browser checks confirmed a stable 64px sidebar top during two different trip scroll positions, reachable lower day controls through independent sidebar scrolling, and static/visible-overflow behavior at phone width. Local and exact staged template JavaScript checks plus scoped whitespace checks passed. Actual iPadOS touch scrolling was not exercised.
- Clean bundle `/private/tmp/fos-railway-sticky-eEkYO9` overlays only server stylesheet references, CSS, release label and docs on the verified prior release. No database, settings, flight or pairing-pack changes. Rollback: prior deployment `364a187c-6478-4e8f-bdbd-57565c97f003`.
- Backups: `.backups/20261012T134334Z/`, `.backups/20261012T134624Z/` and `.backups/20261012T135100Z/`; new fixture screenshot `tmp/ui/sticky-trip-sidebar.jpg` is local-only and excluded from deployment.

# Production update — October 12, 2026: Apple-style trip controls and consistent uploads

- Deployment `364a187c-6478-4e8f-bdbd-57565c97f003` reported `SUCCESS`. Live `/health` returned `status: ok`, version `ios-ui-2026.10.12.1`, and 112 archived legs. Image digest: `sha256:5a8268bff7d10720867780d0bbcc0bb7af816178ade1ea40b09b257310edf7fa`.
- The preceding pairing upload `4a54badf-8a90-47f5-8ccc-f3e9e0aebea1` omitted current static assets and release modules. It had replaced the previously verified stylesheet with an older file and production logs showed `generate_release_pdfs()` rejecting `pairing_seq`. Both uploaders now copy the matching runtime/static files along with the working server.
- Trip navigation now uses inset grouped panels, a seven-column calendar with circular date selection, month chevrons, day/flight navigation, segmented categories, readable date labels and matching native light/dark controls. Edited-trip and release responses use readable error parsing; failed edit confirmation stays open and does not report success.
- Full local and exact staged-package Python/JavaScript suites passed; uploader shell syntax and scoped whitespace checks passed. The dated repaired-pairing propose-confirm test and HTML/server error client tests passed. Isolated browser checks at iPad 1280×854 and iPhone 390×844 covered calendar columns, horizontal overflow, month navigation and light/dark native-control schemes. Final light iPad screenshot: `tmp/ui/schedule-ipad-light-final.jpg`, created as new local test evidence and excluded from upload.
- Production `/static/overview.css?v=5` SHA-256 matches local/staged CSS: `e5e8e5ae2749b84d06c5594918571b07739b1e78e6902f456f9f2970a51fa40c`. Verification did not generate a live SimBrief release or edit a production pairing; the exact reported Safari error was not reproduced on the user's account. Actual iPadOS date-picker rendering remains outside the desktop browser checks.
- Clean stage: `/private/tmp/fos-railway-ios-ce1oyO`, based on the previously verified runtime with current UI/uploader overlays and timetable. Databases, backups, editor settings, PBS packs, company documents and test screenshots were excluded. No production database, environment, settings or pack mutation was performed.
- Final documentation backup: `.backups/20261012T045413Z/`; implementation backups are in `CHANGELOG.md`. Rollback point: deployment `4a54badf-8a90-47f5-8ccc-f3e9e0aebea1` (known bundle mismatch); the earlier internally consistent trip release is `8bd798e2-4def-4ed1-a5d9-6e48eba4f497`.

# Production update — October 11, 2026: Trip calendar and layover recovery

- Production deployment `8bd798e2-4def-4ed1-a5d9-6e48eba4f497` reported `SUCCESS`; live `/health` returned `status: ok`, version `trips-2026.10.11.1`, and 105 archived legs. Image digest: `sha256:5d3915caae7009c110775495d85bcc90f9376004f1617d21c10d01c9e60d2b3b`.
- Includes a saved trip start date, real duty/rest calendar, active/inactive trip navigation, direct day/leg access and disruption review. Recovery recognizes next-duty layovers, starts a fresh duty clock after adequate rest, and follows unflown published legs chronologically. The screenshot-shaped overnight regression passed without bypassing same-duty sit, minimum rest or CCI rules.
- Clear All clears Recent Flights while retaining completed HI117 history. Network results open flight details. HI117 has responsive metric cards and aligned time inputs. Library sorting persists within its category; slash-qualified fleet paths load correctly. Bid Layers navigation defers full counting and funnel evaluation reuses surviving matches.
- Full local and exact staged-package Python/JavaScript checks passed. Isolated mobile browser checks covered HI117, Network details, calendar, bid-list navigation, qualified fleet selection and sort retention after detail navigation. Live verification covered Railway status, public health/version, and exact served JavaScript/CSS hashes; no authenticated production disruption acceptance, flight clearing or live SimBrief generation was performed.
- Bundle `/private/tmp/fos-railway-trips-WEchPA` used the previously verified B764 runtime with requested overlays and the latest production fleet/timetable. Local databases, backups, PBS packs, company documents and editor settings were excluded. Test-created SQLite was moved out before upload. No database migration, environment change or pack upload was performed.
- Rollback: prior successful deployment `71215667-07f0-4357-bdd3-e40bee4fdc87`. Local pre-change/intermediate backups are listed in `CHANGELOG.md`; final deployment/log backups are `.backups/20261012T035012Z/`. Chosen start dates and hidden-history flags live in existing JSON; a rollback does not remove them.

# Production update — October 10, 2026: B764 B8F N1/ATM correction

- Existing `mobilefos` production deployment `c44024ba-ae06-468b-b534-56b432d85313` completed successfully. Live `/health` returned status ok, version `b764-n1-2026.10.10.1`, and 93 archived legs.
- A B764 OFP engine designation of CF6-80C2B7F is corrected only for B764/B764F to the installed CF6-80C2B8F. The B764 now uses pressure altitude and the published B763 CF6 assumed-temperature procedure temporarily; the reported FMS checkpoints at OAT 17C are reproduced: 107.1 N1 without AT and 101.9 N1 at AT 48C. The printed intersection-estimate banner was removed without disabling intersection estimates.
- Uploaded a clean Git archive with the currently deployed runtime overlays, fleet assets and route data. Local backups, databases, PBS packs, documents and unrelated working changes were excluded. No database migration, production-variable change or pairing upload occurred.
- The clean deployment-package full Python/JavaScript suite passed. Focused thrust/intersection tests, source compilation, whitespace checks and supplied-OFP text generation also passed. Live verification covered public health/version and Railway status; no authenticated production release was generated. Cached releases require regeneration.
- Previous deployment: `83fb0ed3-ce1a-4ba5-afa6-eba454a1f50b` (`intersections-2026.10.10.1`). Pre-change and intermediate backups are recorded in `CHANGELOG.md`; final documentation backup is `.backups/20261011T005627453799000Z/`.

# Production update — October 9, 2026: Deploy 757/767 TO plus ATM policy

- Published `SPEEDOTHER.py`, `thrust_fallback.py` and `write_tps_section.py` over the prior successful runway release bundle, with documentation and focused tests. Version `atm-2026.10.09.1`. Deployment `934f7518-0bdc-4088-9499-16c1c322e39e` reported `SUCCESS`; live health returned status ok, expected version and 89 archived legs.
- Eleven focused policy/767 tests passed in the staged bundle. Backup/database exclusions verified before final upload; an initial upload attempt was interrupted when the copied staging test database was detected, then the database was removed from the staging copy. No production database or environment changes.
- Prior `.release-version`, `CHANGELOG.md` and `DEPLOYMENT.md` saved under `.backups/20261009T080131234765Z/`; older backups retained. No new project files. Unrelated local changes excluded.
- Live verification covers health/version and deployment status, not authenticated TPS generation. Regenerate cached releases. Source speeds/limits are not recomputed; simulator 767 N1 agreement remains unresolved. Rollback via prior Railway deployment `c99d56fd-63e4-4527-8524-67a5b5ed2be2`, and restore local release/docs from the backup if needed.

# Production update — October 3, 2026: 767 TO-2 N1

- Existing `mobilefos` production service in `creative-warmth`; deployment `beb7805d-5a27-4b23-8aeb-ad49ecddb54b` reported `SUCCESS`. Railway image digest: `sha256:97f40a72351a7a9c6f90dd731c3d5981ff723b2a363efaa30d4ff594d4da1ad0`.
- Live `/health` succeeded with `status: ok`, version `767-to2-2026.10.03.1`, and 83 archived legs. This release adds the FCOM TO-2 table for B763 / CF6-80C2B6F; existing cached releases need regeneration to use it.
- Reused the previous successful loadplan deployment bundle, overlaying only `SPEEDOTHER.py`, `.release-version` and `CHANGELOG.md`. Backups, local databases and unrelated working changes excluded. Staged TO-1/TO-2 lookups passed; local validation of all 192 source cells and corrections is recorded in the change log. Uploaded `SPEEDOTHER.py` SHA-256: `4091b4ff210ff829c63222ee04c2b3c833b3e4df7cdd55f49ba09c45a73ac281`.
- No database migration or production-variable change. Live verification covered deployment success and public health/version; no authenticated SimBrief release generation was exercised.
- Rollback point: previous deployment `562c227e-3c27-48a2-87dc-c5963d0d8890`. Prior local release label, change log and deployment record saved under `.backups/20261004T044443756343Z/`.

# Production update — October 3, 2026: Automatic loadplans

- Existing `mobilefos` production service in `creative-warmth`; deployment `562c227e-3c27-48a2-87dc-c5963d0d8890` reported `SUCCESS`. Image digest: `sha256:5dc213c25c5d710955ae5e0847bb0b9d13922268cca6edf429568d53e06a568e`.
- Live `/health` returned HTTP 200, `status: ok`, version `loadplan-2026.10.03.1`, and 83 archived legs. Supported aircraft loadplans now generate with releases/forced refresh and appear in All Commands and Saved Docs; supplied PDF calculations, layouts and labels are preserved.
- Clean Git archive plus tested application overlays and the previously deployed fleet assets were uploaded. Local backups, databases, editor settings and unrelated working document/PBS/route-data changes were excluded. The base archive is `a73b41c`; the release label describes the overlay, not a new Git commit.
- Full local regressions passed before publishing. The release-version regression and fleet validation (630 aircraft, 25 PNGs, no warnings) passed; local uploader syntax checks passed after adding the two loadplan modules to their copy lists. Live verification covered deployment success and public health/version; no authenticated production loadplan or live SimBrief generation was exercised.
- No database migration, production-variable change or account/flight mutation was performed. Previous deployment `1a0c2607-c1a3-4c5e-830d-9a1e79ac0fe2`, image `sha256:59b4e0cac7fd36b1029d84dbd81d4f592735cddb128cc7af0bad33b2b187f84d`, is the rollback point.
- Prior release label, changelog and deployment record are backed up under `.backups/20261004T043139931924Z/`. Local fleet/pairing uploader prior versions are under `.backups/20261004T043231973194Z/`. Implementation backups are recorded in `CHANGELOG.md`. Existing cached releases obtain loadplans when regenerated.

# Production update — September 29, 2026: Fleet Arial typography

- Existing `mobilefos` production service; deployment
  `1a0c2607-c1a3-4c5e-830d-9a1e79ac0fe2` reported `SUCCESS`, image digest
  `sha256:59b4e0cac7fd36b1029d84dbd81d4f592735cddb128cc7af0bad33b2b187f84d`.
- Live `/health` returned `status: ok`, version `fleet-2026.09.29.1`, and 75
  archived legs. The uploader validated 630 NAC/EMY aircraft and 25 PNGs with
  no warnings before publishing.
- The Fleet directory, aircraft detail sheet, and image viewer now use the
  reusable `Arial, sans-serif` non-Apple UI token. Other MobileCCI surfaces
  retain their native Apple/system font stack.
- Focused Fleet/uploader tests, Python compilation, template JavaScript
  parsing, and whitespace checks passed. Following a full production refresh,
  browser-computed styles confirmed `Arial, sans-serif` on both the Fleet
  directory and aircraft sheet.
- No database, environment, pairing-pack, account, or production-record changes
  were made. Implementation backups are under
  `.backups/20260929T154721785768Z/`; the prior deployment record is under
  `.backups/20260929T155648607685Z/`. Previous image digest:
  `sha256:19575070d25bd37af4c4b948dc34ad888656cb290be361d2afa4e846ff6fdcd3`.

# Production update — September 28, 2026: 321T artwork alias and typography token

- Existing `mobilefos` production service; deployment
  `87539fae-d1de-49aa-8569-5840f17d92f7` completed successfully, with image
  digest `sha256:c389b2d5f5f82053231cbfc0fdbcf4f3c970ed466cf846ba3c6bf0f2fa088f4e`.
- The uploader validated 630 NAC/EMY aircraft and 25 PNGs with no warnings,
  then waited for the live `/health` response successfully. Release version is
  `fleet-2026.09.28.4`; the service reports 73 archived legs.
- DECS EQ CODE `321T` now uses `321R.png`. The shared non-Apple UI font token is
  `Arial, sans-serif`, based on the supplied American Airlines table reference;
  the current Apple-styled Fleet sheet keeps its native system font.
- The full local Python and JavaScript checks passed before upload. A final
  browser refresh was not performed because the session reached its automatic
  approval usage limit; no workaround or alternate browser access was used.
- No database, environment, pairing-pack, account, or production-record changes
  were made. Implementation backups are under
  `.backups/20260929T021957647168Z/`; the prior deployment record is under
  `.backups/20260929T022204882462Z/`. Previous image digest:
  `sha256:407819e9ed669819b2f5a2355b4abd47acc9eec6731d9b0a8e56a08772493eb3`.

# Production update — September 28, 2026: Bold blue Fleet attributes

- Existing `mobilefos` production service; deployment
  `1fbcd2a5-f190-4ee4-ace9-3e601fb8b04a` reported `SUCCESS`, image digest
  `sha256:407819e9ed669819b2f5a2355b4abd47acc9eec6731d9b0a8e56a08772493eb3`.
- Live `/health` returned HTTP 200, `status: ok`, version
  `fleet-2026.09.28.3`, and 73 archived legs.
- Aircraft details now use a bold blue two-column attributes grid. The leading
  fields are Total Ship Cycles, Total Ship Time, Registration, SELCAL Code,
  Fleet, Sub Fleet, and Sceptre Fleet, followed by the existing DECS and
  technical roster data. Optional named CSV columns populate these fields;
  unavailable source values display as a dash.
- The full local Python and JavaScript checks passed before upload. The fleet
  uploader itself validated 630 NAC/EMY aircraft and 25 PNGs. Authenticated
  production visual review of A321XLR N800NY verified the requested layout,
  `Fleet A321XLR`, `Sub Fleet 321X`, and honest missing-value treatment.
- No database, environment, pairing-pack, account, or production-record changes
  were made. Implementation backups are under
  `.backups/20260929T021015868363Z/`; the prior deployment record is under
  `.backups/20260929T021355037099Z/`. The previous production image digest was
  `sha256:3fac686091a750fed4999c0eac8d0a92f9ae9ff60cc9e5ae009857c1217e4a70`.

# Production update — September 28, 2026: Fleet interaction and uploader

- Existing `mobilefos` production service; deployment
  `ec65890d-8169-4902-91f6-bbc7093a676d` reported `SUCCESS`, image digest
  `sha256:3fac686091a750fed4999c0eac8d0a92f9ae9ff60cc9e5ae009857c1217e4a70`.
- Live `/health` returned HTTP 200, `status: ok`, version
  `fleet-2026.09.28.2`, and 73 archived legs.
- Fleet groups now drill into individual aircraft. Tail details open in a large
  modal sheet with an Apple-style attribute table and `DECS EQ CODE` label;
  selecting transparent aircraft artwork opens the full-size image viewer.
- Added a double-click fleet publishing command that validates 630 NAC/EMY
  aircraft and 25 PNGs before building a clean upload. `321T` has no supplied
  image, so validation reports that known condition as a warning.
- The full local Python and JavaScript checks passed before upload.
  Authenticated live visual verification covered the 319S 19-aircraft list,
  tail 001 detail sheet, DECS label, and full-size artwork. No database,
  environment, pairing-pack, account, or production-record changes were made.
- Implementation backups are under `.backups/20260928T211035591675Z/` and the
  prior deployment record is under `.backups/20260929T015850745914Z/`. The
  previous production image digest was
  `sha256:5942eaeea6453d09307c1dacc0ab49d8d6356426982cba7dc4c88512454b998a`.

# Production correction — September 28, 2026: Fleet presentation

- Existing `mobilefos` production service; deployment
  `2cea0ae9-6d91-4bdd-bc39-9c17af09a9da` reported `SUCCESS`, image digest
  `sha256:5942eaeea6453d09307c1dacc0ab49d8d6356426982cba7dc4c88512454b998a`.
- Live `/health` returned HTTP 200, `status: ok`, version
  `fleet-2026.09.28.1`, and 73 archived legs.
- Corrected missing Fleet CSS that allowed source-size aircraft artwork to
  obscure production directory rows. The authenticated production page was
  reloaded and visually inspected: NAC rows now show compact images and text;
  the aircraft detail view shows a bounded hero and readable horizontal table.
- Full local regression and JavaScript checks passed before upload. No database,
  environment, pairing-pack, or production-record changes were made. Uploaded
  `server.py` SHA-256:
  `f3758efcf9a05b4a763a716dfc5da5b88dadbf46dd7a037e447119e6959a09d4`.
- Previous deployment `d4ad73da-f91d-4d52-a880-7077617e4e16` is the Railway
  rollback point. Source backups are under `.backups/20260928T205120307775Z/`;
  deployment-record backups are under `.backups/20260928T205431036754Z/`.

# Production correction — September 28, 2026: Fleet on Home

- Existing `mobilefos` service in Railway project `creative-warmth`, production.
  Deployment `d4ad73da-f91d-4d52-a880-7077617e4e16` reported `SUCCESS`; image
  digest `sha256:d3fbba1ff305d635f59883e476fee47af483a148573ff523fccd5bd99229cc34`.
- Home now links directly to the authenticated, leg-independent `/fleet` page;
  opening a flight is no longer required. The in-flight More → Fleet shortcut
  remains available.
- Live `/health` returned HTTP 200, `status: ok`, version
  `fleet-2026.09.28`, and 73 archived legs. An unauthenticated `/fleet`
  request returned the expected login redirect.
- The complete local Python and JavaScript suite passed before upload. Live
  verification covered deployment status, public health, and authentication
  protection; no production account, flight, pairing, or SimBrief data was
  created or changed.
- No database schema migration, production-variable change, or pairing-pack
  upload was performed. Unrelated workspace changes and backups were excluded.
  Deployment `5ab7fa1c-2fd4-436d-9b63-47c468919869` is the previous verified
  production baseline for rollback.
- Pre-record `CHANGELOG.md` and `DEPLOYMENT.md` are backed up under
  `.backups/20260928T203841872284Z/`; implementation pre-change files are under
  `.backups/20260928T200710870183Z/`.

# Production update — September 28, 2026: NAC/EMY fleet directory

- Existing `mobilefos` service in Railway project `creative-warmth`, production.
  Deployment `5ab7fa1c-2fd4-436d-9b63-47c468919869` reported `SUCCESS`; image
  digest `sha256:82b2b4bd365fcbf22119ca9e3d0e88e7a5f22a3b45de1be311b402909182580f`.
- Live `/health` returned HTTP 200, `status: ok`, version `a73b41c`, and 73
  archived legs. The version is the base archive revision; tested local fleet
  and release files were overlaid without claiming they were committed there.
- The upload contains the NAC/EMY fleet catalog, aircraft detail and directory
  views, raw pairing-fleet fallback, supplied CSV and 25 fleet images, plus the
  already-tested release-name and crew-list updates. Uploaded `server.py`
  SHA-256: `4ee6a944886c924c06d1ce70021f228bd106e30a794dea16260cc2fe2f92e4d4`.
- The complete local regression/template suite passed before deployment. Live
  verification covered deployment status and public health only; no production
  account was created and no authenticated flight, fleet, or SimBrief workflow
  was exercised.
- No database schema migration, production-variable change, pairing-pack upload,
  or user-data mutation was performed. Unrelated local documents, route data,
  pairing packs, backups, and editor settings were excluded. Previous deployment
  `7fa8cafd-709b-4686-9755-cd4150842c50` is the rollback point.
- Pre-record `CHANGELOG.md` and `DEPLOYMENT.md` are backed up under
  `.backups/20260928T153704677420Z/`.

# Production deployment — September 22, 2026

- Service: `mobilefos`, production, in Railway project `creative-warmth`.
- Site: https://mobilefos-production.up.railway.app
- Deployed commit: `adca9f3edb11b645bf147ed586905f13bfa35fde`.
- Deployment ID: `3d1daa94-d933-4244-bd3d-902124d07165`.
- Uploaded a clean `git archive` through the Railway CLI with the archive directory treated as the project root. Unrelated local PBS, document, spreadsheet and configuration changes were excluded.
- Railway reported `SUCCESS`; `/health` returned HTTP 200, `status: ok`, version `adca9f3` and 43 archived legs.
- The full local regression suite passed before deployment. Overview and Network Search were visually checked in light and dark modes using a disposable local account. No live authenticated workflow or external SimBrief generation was exercised after deployment.
- No database schema migration was introduced. Railway retains the previous successful deployment `97ebad95-f2e2-4e44-b2f9-e9648f83ef7d` for rollback.
- Railway warned that `railway.json` Config as Code is deprecated after 2026-12-01; migration to `.railway/railway.ts` remains future maintenance.

# Production deployment — September 21, 2026

- Service: `mobilefos`, production, in Railway project `creative-warmth`.
- Site: https://mobilefos-production.up.railway.app
- Deployed commit: `9a82897d80f1f01237ae86ddbeb2d5e8ee5667c2`.
- Deployment ID: `a81eea3d-62df-4997-b289-050e99ad5865`.
- Uploaded a clean `git archive` of the commit through the Railway CLI. Existing local data/document changes and backup contents were excluded.
- Verified production session secret and database connection are configured and development mode is disabled, without recording their values. No production environment variables were changed.
- Public `/health` returned HTTP 200, status `ok`, version `9a82897`. Railway reported the deployment successful.
- The login page returned HTTP 200 with form/meta CSRF tokens, Secure/HttpOnly/SameSite=Lax session cookies, and the expected shared request script. An unauthenticated mutation without a CSRF token was rejected with HTTP 403. These checks did not require account credentials or create user data.
- The original update's full local suite passed; the subsequent archive-version regression passed and archive expansion was checked before upload. No live authenticated pairing workflow or real SimBrief PDF generation was tested during deployment.
- Initial direct deployment `6622e8af-3e34-4e53-b644-322965f7e519` used `efb1595` and was healthy but displayed `dev`. The final commit adds archive version identity so the displayed version is accurate.
- Previous pre-update production deployment: `fac25dac-fdf5-4bc5-84f9-50fa93dc42a6` (`4abba78`). Railway deployment history provides the previous deployments for rollback; no database migration was introduced.
- Existing files changed for the version fix were backed up in `.backups/20260921T224413762053Z/`, following two-prior-version rotation. This new record has no prior version. Keep backups local.
- GitHub push failed because its saved credentials were rejected. The local commits are deployed directly to Railway but have not been pushed to GitHub; resolve GitHub authentication before the next GitHub-driven deployment so it does not restore older source.
- This deployment record is local and uncommitted; the deployed source remains exactly `9a82897`.
# Production deployment — September 24, 2026

- Existing service `mobilefos` in `creative-warmth`, production; no new service.
- Deployment ID: `7619e5fe-99e5-482d-a75b-0ccedecc115a`; Railway reported SUCCESS.
- Live `/health` returned HTTP 200, status ok, with both feature markers:
  `hi117_completed_flights` and `minimum_turn_30`. 53 archived legs remained.
- Includes HI117 completion entry/totals, automatic 30-minute connecting turns,
  first-FFD MOT and prior requested recovery/network changes. Local working source
  was overlaid on a Git archive. The displayed base revision remains `adca9f3`;
  this is not a claim that the deployed changes were committed to that revision.
  Uploaded server.py SHA-256:
  `fd67feaee975ba71313f96584d88a7e5ab054d47d79d1f8a7133ba533426717f`.
- Full local regression/template suite passed, including HI117, turn projection
  and isolated database integration tests. Uploaded implementation matched local
  tested files. Live authenticated flight workflows were not exercised.
- Backup directories, local database and unrelated local document/PBS changes
  were excluded. No database schema migration or production variable changes.
- Previous successful deployment for rollback:
  `0dfdaf22-45f1-4c3f-b6c5-3dc484f3b184`.
- Local upload_pairings.command also updated to include turn_times.py, exclude
  backups and explicitly target existing project/service IDs. Shell syntax and
  actual archive exclusion passed. This launcher maintenance is local.
- Prior deployment-log and launcher versions are retained under
  `.backups/20260924T154004031788Z/`; code backups and limitations are in CHANGELOG.md.
# Production update — September 24, 2026: Zulu entry and overnight cascade

- Existing mobilefos / creative-warmth / production deployment
  `537cdbcc-40a1-4d8e-8b1b-786322e5aea1` reported SUCCESS.
- Live `/health` returned HTTP 200 and `zulu_times_overnight_cascade` alongside
  the prior HI117/30-minute-turn markers. Archived-leg count remained 53.
- Uploaded server SHA-256:
  `652a78e6dc633b276d1071b2367fa7f01b690d8c05cad2db6080e56e6ba42907`.
  Working source overlays the archive; base version display remains adca9f3.
- Full local suite passed before final styling; final template JS and eight MOT
  regressions passed afterward. Browser verified Zulu overnight rollover, save,
  flight totals and final layout using a disposable local account. Temporary
  preview server stopped. No live authenticated records were changed for testing.
- No schema migration, new service, production-variable changes or backup uploads.
  Rollback deployment: `7619e5fe-99e5-482d-a75b-0ccedecc115a`.
- Prior version of this record backed up at
  `.backups/20260924T223300473573Z/DEPLOYMENT.md`. Code backups, behavior and
  limitations are recorded in CHANGELOG.md and README.md.
# Production correction — home-base/Zulu cascade

- Deployment `55e9fe8a-2a29-44b1-8c3e-55011ca77f18` succeeded on existing mobilefos
  production. Live health returned HTTP 200 with `station_timezone_cascade`;
  archived-leg count remained 53. No schema or actual-flight-history changes.
- Exact screenshot regression now yields 1819 SJU local from 2149Z inbound IN;
  repeat saves remain stable and opening an existing flight repairs its stale
  automatic estimate. Full regression/template suite passed.
- Uploaded server SHA-256:
  `4ac78b928209b74f6a97e530929d3bc12c10c042e4f2316a948e4c0180142c32`.
  Base version remains adca9f3; working changes are included as an archive overlay.
- Backups excluded from upload. Prior local versions are under
  `.backups/20260925T005529124872Z/`. Railway rollback deployment:
  `537cdbcc-40a1-4d8e-8b1b-786322e5aea1` (contains the previous timezone bug).
- Live verification was health/status only; authenticated flight behavior was
  verified against an isolated local test database.
# Production update — dated signed-duty MOT

- Deployment `eae4138d-8839-47ad-9b72-6e9fb0166acb` succeeded on existing mobilefos
  production. Live health returned HTTP 200 with `dated_signed_mot`, version
  5933201 and 59 archived legs. No schema migration or signature edits.
- Deployed committed application source plus the tested MOT correction and
  explanatory HI117 details. Uncommitted document/PBS changes and backups excluded.
- Full local suite passed before upload. Server SHA-256:
  `a6c9cfca73769074e0ecb5d61fe3ac2c97b8829a5f2437cfdbf301022dd8d644`.
- Live verification was deployment status and health; no authenticated user
  records were changed. Calculation regression uses the supplied 1607 EDT start.
- Prior documentation/server snapshots are retained under
  `.backups/20260926T035024588567Z/`. GitHub push remains authentication-blocked.

# Production update — MobileCCI Overview reference match

- Existing `mobilefos` service in Railway project `creative-warmth`, production.
  Deployment `e01f9ed2-e42c-4f33-8415-cb5f1c5749bd` reported SUCCESS.
- Uploaded a clean Git archive of commit `0e660fdfddebb6f1d732df1aa5529a9171b60b40`.
  Tracked backup material and all unrelated uncommitted document, pairing-pack,
  route-data, spreadsheet and editor changes were excluded. Uploaded `server.py`
  SHA-256: `6eaad8a27c9265b96190164be516017d7b794252c6fb793a20143fb319872d71`.
- Public `/health` returned HTTP 200 with `status: ok`, version `0e660fd`, all five
  existing feature markers, and 60 archived legs. No schema migration, production
  variable change, pairing upload, or authenticated user-data mutation occurred.
- Full local project checks passed before upload. Live verification covered Railway
  deployment status and the public health/version response; no authenticated
  production UI or physical-iPad visual workflow was exercised.
- Previous successful deployment `3d72547c-22f1-4db0-b1d4-875608264c10` is the
  rollback point. Pre-record `DEPLOYMENT.md` and `CHANGELOG.md` are backed up under
  `.backups/20260927T010151824864000Z/`.

# Production update — October 8, 2026: runway estimates and EPR fallback

- Existing mobilefos / creative-warmth production deployment
  `c99d56fd-63e4-4527-8524-67a5b5ed2be2` completed; live `/health` returned
  status ok, version `runway-2026.10.08.3`, and 88 archived legs.
- Deploys intersection estimates/omission, five-runway SFO priorities, explicit
  ATIS arrival/departure parsing, NOTAM effective/expiry filtering and user-approved
  full-TO EPR fallback. Final display retains the existing TO header, shows actual
  OAT on fallback rows, and has no MAX-TO label or extra fallback note.
- Clean Git archive with previously deployed runtime overlays and the new
  modules; backups and local database are excluded by archive/ignore rules.
  Today's separate 767 assumed-temperature SPEEDOTHER edits were excluded;
  the pre-change SPEEDOTHER snapshot preserves deployed thrust data. No
  database migration or production-variable changes.
- Deployment-package full Python/JavaScript checks passed with PYTHONPATH set;
  older archived release test was replaced with current loadplan-compatible
  test before final checking. Broader working-tree checks found only an existing
  stale fleet release-version assertion. Supplied XML TPS checks confirmed SFO
  priorities and 1.41 EPR / 16C full-TO fallback; final layout check passed.
- Live verification covers deployment completion and health/version only;
  authenticated production release generation and PDF rendering were not tested.
  Cached releases require regeneration. Speeds and weight limits are inherited
  from original analyses during full-TO fallback.
- Rollback before these changes: `12ce3b90-aad8-4bcc-9d7c-fd064d3bcc13`.
  Intermediate uploads: `f2950758-dc4a-43f2-baa7-2e544fbbb1cd` (runway fixes,
  displayed archive SHA because the first label exceeded the 32-character limit),
  `e125fbb1-aaf3-41b0-bdfc-b89d3493df45` (MAX-TO labeling, superseded).
- Documentation backup: `.backups/20261009T042215825267Z/`; release-label backups under
  `.backups/20261009T041541628989Z/`, `.backups/20261009T041842582650Z/`,
  `.backups/20261009T041901294535Z/`, `.backups/20261009T042004511910Z/`.

# Production update — October 10, 2026: restore intersection rows

- Existing `mobilefos` production deployment `83fb0ed3-ce1a-4ba5-afa6-eba454a1f50b` completed successfully. Live `/health` returned status ok, version `intersections-2026.10.10.1`, and 92 archived legs.
- Replaced over-strict exact donor matching with ranked comparable-runway matching. Flap, bleed, thrust, wind, speed, length and conservative adjustment gates remain; parallel/same-direction donors are preferred and another direction is permitted as a fallback.
- Uploaded the prior successful ATM production package with only `intersection_performance.py`, its focused test, README, changelog and `.release-version` overlaid. No database, backup directory, environment change or unrelated working file was included.
- The staged complete Python/JavaScript checks passed. Supplied SFO XML produced `28RX` when 28R was selected in memory, using comparable 28L data, and kept the taxiway note. Live verification covered public health/version; cached releases require regeneration.
- Previous production rollback deployment: `934f7518-0bdc-4088-9499-16c1c322e39e` (`atm-2026.10.09.1`). Pre-deploy record/label backup: `.backups/20261010T234724Z/`; final documentation backup: `.backups/20261010T234945Z/`.
# Production update — October 14, 2026: Hawaiian release corrections

- Existing `mobilefos` production deployment
  `ff32347a-4aca-45a4-9dd2-f8ed6d7093b7` completed successfully. Public
  `/health` returned status ok and version `hawaiian-brief-2026.10.14.2`;
  startup logs show Gunicorn listening and its worker booting.
- Deployed the corrected Hawaiian release renderer: aligned data columns,
  populated OFP fields, dynamic operator header, factual weather overview,
  and insertion of the generated TPS/TLR PDF after page 2. The clean bundle
  excluded backups, generated previews, and its local SQLite database.
- Focused Hawaiian regression and the full local Python/JavaScript suite passed.
  No database migration, production-variable change, or authenticated user-data
  mutation was performed. Previous successful deployment and rollback point:
  `270a353b-09a7-45a7-9fa0-cb0bde27772a`.
- Final documentation backups: `.backups/20261014T190500-0400/`.
# CCI load manifest update (2026-10-15)

The deployment must include loadplan_payload.py alongside MASTERLOG.py,
aim_cg.py and server.py. A321/A21N plugin clients require the new manifest
endpoint before loading. Roll back plugin and backend together. No migration
is required. Regenerate previously issued WBDs once to get exact, stable bins.


## 2026-10-17 — Approved CCI aircraft exchange

- Production cci-bridge-2026.10.17.3, deployment 4d6c207c-e6c9-4274-bbf7-d5e12b552394 status SUCCESS. Live /health confirmed status ok and exact label. Prior production: e4ea535a-663e-4ae1-b7cf-afce1dbbcbff.
- Isolated prior-release bundle overlaid only approved server/security/SimBrief/exchange files and marker; backups, DB/config and credentials excluded. No schema migration.
- Seven exchange/metadata and four existing security tests passed; full candidate app isolated smoke passed. Live leg 307 paired against exact existing OFP without regenerating paperwork. CCI_INIT populated plugin inputs without loading aircraft; actual-state return verified.
- User approved the flight capability and exact bearer API CSRF exemption. Credential is local/private (0600), absent from logs/source. Aircraft sync paused for A330 N1 testing; its initial test-weight snapshot cleared. Real OOOI and release acceptance await flight testing.
- Source backups: .backups/*-aircraft-exchange-approved and subsequent existing-release-pairing/cci-https directories. Roll back source and redeploy prior production; retain central JSON for recovery.


## 2026-10-18 — Overview correction deployed
- Railway deployment 9bc212db-ef25-4564-abc0-a3864f5b7e29: complete and healthy. Initial attempt a7c53fdd-e013-477d-bd1f-44a8053027da crashed because startup configuration was omitted; corrected package includes railway.json and Procfile. Version cci-overview-2026.10.18.2.
- Removed Overview Aircraft connection and Sync documents rows; reload synchronizes flight and release documents. Includes TIME/DIST and TPS header spacing fixes.
- Candidate startup and targeted JavaScript checks passed. Public health verified; authenticated iPad UI not exercised. No database migration.
- Rollback deployment: 5ae1d7f5-6e72-4dad-886a-bf3cb9b77462. Deployment package: /tmp/cci-overview-deploy-20261018. Documentation backup: .backups/20261018T174807-deployment/ .


### MD80 master TPS / aircraft loading (2026-10-19)
CCI generates a stable TOW CG within the configured 8–19 percent band and a matched forward/aft passenger split plus four cargo-zone instructions. TPS, WBD and the authenticated aircraft packet use one canonical master plan. This model is specific to the inspected Rotate MD80 XP11, not a universal MD80 balance model. Airbus retains ZFW CG.
Existing MD80 releases must be regenerated with Sync, then INIT in WebACARS; no new target is attached to an old TPS PDF. The native plugin must be reloaded to consume schema 3. Loading remains explicit and is complete only after applied masses and CG agree with the master target within 0.1 percentage point. If the master plan is absent or cannot be reproduced, loading fails rather than replacing the target.

Deployment bundles must include railway.json (explicit server:app entry point and /health check). A successful upload alone is not verification: confirm HTTP 200 and the exact release version before declaring completion. Current deployed builder is Railpack.

Deployment follow-up:721d7d60-d85b-412c-98f3-b7e8c375dd45 reached SUCCESS. Public health verified status ok/version cci-linked-emp-2026.10.25.1. Six isolated staged identity tests and staged app health passed. Local WebACARS restarted separately; browser fixture verification confirmed no SimBrief field and explicit EMP/FFD requirement. No production flight acceptance, aircraft load, schema migration or print job performed.

## 2026-10-26 — A330 W/B fix

Prepared cci-a330-wb-2026.10.26.1; clean stage derived from the currently deployed linked-EMP package. Only aim_cg.py, loadplan_payload.py, aircraft_exchange.py, version marker and new regression tests are overlaid. No saved-release regeneration or database migration. Existing exchange packets are rebuilt on next read. Rollback deployment721d7d60-d85b-412c-98f3-b7e8c375dd45. Source backup:.backups/20261026-161526-a330-wb. Deployment/validation pending.

Deployment verified:53de292b-774d-4a0d-a63d-cfac757ba6e9 SUCCESS; public health version cci-a330-wb-2026.10.26.1.18 focused backend checks passed (4 A330 authenticated exchange/limits,3 loadplan,6 linked identity,5 aim-CG), plus staged4 A330 checks/startup. Read-only live authenticated A333 flight1378 KRDU–KPHL packet now contains ZFWCG30.6%, plannedZFW364838lb and complete planned/actual WBD; loadError is null. Feeding this exact packet through WebACARS INIT yields loadReady=true/sourceCCI. No aircraft load, saved-document regeneration, release acceptance, print or database migration performed. Existing saved TPS may need Sync for document changes; actual A330 loading remains unverified. Cleanstage:/private/tmp/fos-a330-wb-deploy; rollback721d7d60-d85b-412c-98f3-b7e8c375dd45.

## 2026-10-27 - Deploy PDF zoom

Prepared cci-pdf-zoom-2026.10.27.1 for existing mobilefos production service. New clean package /private/tmp/fos-pdf-zoom-deploy copies the last verified A330 package, overlaying server.py and release marker only; included source is identical to that package except for this chat's PDF zoom changes. No database/schema or account mutations. Rollback deployment: 53de292b-774d-4a0d-a63d-cfac757ba6e9. Prior marker/documentation: .backups/20261027T113130199726Z/. New temporary package has no prior version. Template JS, release-sync regression and zoom-control checks passed locally; staged checks and deployment verification pending. Physical pinch gesture remains untested.

Deployment verified: ee58c187-1a22-42e6-b840-bb9afca6533c SUCCESS; public /health returned status ok and version cci-pdf-zoom-2026.10.27.1. Staged template JavaScript checks passed. Physical touch gesture remains unverified. Validation-log prior versions: .backups/20261027T113514823501Z/.

## 2026-10-27 - PDF-only pinch zoom correction

Removed the manual zoom toolbar and added PDF-scoped two-finger pinch handling with focal-point preservation, fit-width minimum and 4x fit-width maximum. Touch/gesture cancellation prevents app-wide browser zoom when pinching the PDF; Ctrl+wheel trackpad gestures use the same document scaling. Existing canvases resize during the gesture and rerender on release. New documents reset to fit width.

Affected files: server.py, README.md, .release-version, CHANGELOG.md, DEPLOYMENT.md. Previous versions: .backups/20261027T114124105426Z/. Restore those files or redeploy 53de292b-774d-4a0d-a63d-cfac757ba6e9 to roll back to the release before zoom changes. No database/schema changes. Validation and corrected deployment pending; physical touch-device behavior remains unverified.

Validation: template JavaScript checks, release-sync regression and new tests/pdf_pinch.cjs passed. The new test has no prior version; it covers gesture cancellation, focal-point inputs, single-finger scrolling, trackpad pinch, document-switch cancellation, resize preview, rerender on release and zoom bounds using simulated events/geometry. Added to scripts/check_all.py; source/docs prior versions at .backups/20261027T114214444595Z/. Physical iOS/Android gesture behavior is not verified.

Corrected package /private/tmp/fos-pdf-pinch-deploy deployed as 5222ae44-7617-46d8-ac3b-66d8857689b6: Railway SUCCESS. Staged template JS and PDF pinch/render tests passed. Production health/version validation recorded with rollout. No authenticated touch-device gesture was exercised. Documentation prior versions: .backups/20261027T114425965735Z/.

## 2026-10-27 - Keep unsigned-flight banner out of PDF zoom

Inspected the PDF pinch listeners: they were attached only to pdf-pages, so a gesture starting on the unsigned banner escaped to browser page zoom. Moved capture-phase gesture handling to the entire pdf-view, including banner and toolbar, with native pinch disabled by viewer touch-action. All three Safari gesture events are canceled; two-finger touch events also block native zoom during loading. PDF scaling still changes only pdf-slot widths.

Affected files: server.py, tests/pdf_pinch.cjs, README.md, CHANGELOG.md, DEPLOYMENT.md, .release-version. Prior versions: .backups/20261027T115146319760Z/. Restore these files or redeploy 5222ae44-7617-46d8-ac3b-66d8857689b6 to roll back this fix. No database/schema changes. Validation and deployment pending; physical-device gestures remain unverified.

Banner correction verified: local/staged template JS and PDF pinch/render checks passed; release-sync regression passed locally. New clean package /private/tmp/fos-pdf-pinch-banner-deploy (no previous version) deployed as fa4f0def-7613-4f84-a02b-224e6099468d SUCCESS. Public /health returned status ok and cci-pdf-pinch-2026.10.27.3. Tests simulate banner-origin gestures and capture-phase listeners; physical device behavior remains unverified. Documentation backup: .backups/20261027T115529193982Z/.

## 2026-10-27 — ACARS-to-CCI FFD

Aircraft acceptance packets explicitly sourced from ACARS now update CCI fit_for_duty, signed-at/by, first FFD time and an audit packet (direction ACARS → CCI, EMP, revision, release token, receipt). Existing eFlightPlan signatures remain unchanged; no handwriting image is synthesized. CCI's own signature remains a CCI attestation and does not sign ACARS. Exact flight/account/release/fit validators and idempotent repeat handling remain enforced.

Affected files: aircraft_exchange.py and new tests/test_acars_ffd.py; release marker and workflow docs. Backup: .backups/20261027T120139Z-oneway-ffd. No schema migration or existing-flight backfill. Existing accepted flights must be explicitly signed through ACARS to get the new provenance and visible CCI update. Tests: 3 authenticated/reducer checks plus 6 linked-ID regressions passed in the clean stage; startup/health passed. Local WebACARS 120 JavaScript checks passed. Production signing was not exercised. Stage /private/tmp/fos-oneway-ffd-deploy uses the successful cci-pdf-pinch-2026.10.27.3 package with only this receiver/test/marker change. Rollback fa4f0def-7613-4f84-a02b-224e6099468d.

Deployment verified: e39f65ca-2a5a-4c40-90fb-914761eb9821 SUCCESS. Public health confirms cci-acars-ffd-2026.10.27.1. The flight-signing POST was tested only with an isolated test database; no signature, release acceptance or flight-state backfill was submitted to production. Previous production flight attestations are retained.

## 2026-10-27 - Shared iOS styling deployment

Prepared cci-ios-style-2026.10.27.1 from the last verified production package /private/tmp/fos-oneway-ffd-deploy, overlaying only server.py, static/overview.css and the release marker. Pre-styling server/CSS match that production package exactly. Icons and image assets are unchanged; this release applies shared web styles, not every Sketch symbol. No database changes. Rollback: e39f65ca-2a5a-4c40-90fb-914761eb9821. New clean stage: /private/tmp/fos-ios-style-deploy. Marker/docs backups: .backups/20261027T124422547362Z/. Local template JS, fleet navigation and six reference tests passed; dark sign-in visually inspected. Deployment and live hash validation pending. Full authenticated/device visual review remains outstanding.

Deployment verified: 1752f671-04bb-4f73-acfb-9d3d792e1d2a completed; public /health returned status ok and cci-ios-style-2026.10.27.1. Live overview.css, network.js, station_clocks.js, csrf.js and all three app icons match local bytes; icons were intentionally unchanged in this styling release. Live login includes stylesheet v8 and the auth layout. PDF pinch and release-sync regressions passed. Full authenticated-screen and physical-device visual review remains unverified. Final record backups: .backups/20261027T124422547362Z/ and the latest timestamped CHANGELOG.md/DEPLOYMENT.md snapshots.

## 2026-10-27 - Deploy ACARS OOOI display integration

Prepared cci-acars-oooi-2026.10.27.1 from verified iOS styling package, overlaying server.py, aircraft_exchange.py, marker and focused tests. Pre-fix server matches that package. Stage: /private/tmp/fos-acars-oooi-deploy (new directory, no prior backup). Backup: .backups/20261027T173602Z-oooi-deploy/. No schema change, migration or live flight mutation. Rollback: 1752f671-04bb-4f73-acfb-9d3d792e1d2a. Local 8 focused tests, station-clock checks and template JS passed; staged validation and deployment pending. Existing aircraft-only events are not backfilled.

Deployment verified: 856f1e12-0f08-46f8-a376-9b1bd41ef00f SUCCESS; public /health returned status ok and cci-acars-oooi-2026.10.27.1. Exact staged eight focused regression tests and template JS checks passed. Backups for this record update: .backups/20261027T173832Z-oooi-deployed/. Live authenticated OOOI receipt and physical-device UI remain unverified; no production flight data was written during verification. Reload open CCI pages to activate polling. Existing stored aircraft-only events remain unchanged until a subsequent OOOI packet publishes the aircraft timeline. Rollback: 1752f671-04bb-4f73-acfb-9d3d792e1d2a.

## 2026-10-27 - FFD live refresh and CFM56-5 fallback rollout

Version cci-ffd-cfm-2026.10.27.1. FFD status/signer/time now rides existing authenticated polling and updates signed row/banner and open release permission. CFM56-5 aliases retain exact tables; absent variants use aircraft-specific CFM reference with starred approximate values and substitute note. Saved TPS needs regeneration. No schema migration or production flight mutation. Local 44 focused tests passed plus 14 render/related checks (includes repeated helper tests), FFD JavaScript test, release-sync and template syntax checks. One broader table-inventory assertion fails because it omits existing A339 Trent table; reproduced identically against prior SPEEDOTHER.py. No table inventory was changed. Backups: .backups/20261027T194459Z-ffd-cfm-deploy/ plus .backups/20261027T194341Z-ffd-cfm/. New regression files have no prior version. Stage /private/tmp/fos-ffd-cfm-deploy is new, based on verified OOOI package; overlays only server.py, SPEEDOTHER.py, thrust_fallback.py, write_tps_section.py, marker and focused tests. Rollback 856f1e12-0f08-46f8-a376-9b1bd41ef00f. Deployment pending.

Exact stage validation: 20 core FFD/CFM/OOOI/history checks passed after including the missing test_thrust_fallback.py in the package; the initial staged invocation failed only because that test file was absent. Render checks and template JS passed in the stage; live FFD JavaScript test passed. New tests: tests/test_cfm_tps_fallback.py, tests/test_ffd_poll.py, tests/test_cfm_fallback_render.py, tests/ffd_live.cjs. Documentation snapshot: .backups/20261027T194559Z-ffd-cfm-validation/.

Deployment verified: 69149344-2f51-4431-9508-5a0c042f49e3 SUCCESS. Public /health confirms status ok and exact cci-ffd-cfm-2026.10.27.1. Record backups: .backups/20261027T194808Z-ffd-cfm-deployed/. Reload CCI once for FFD polling; regenerate saved TPS for alias/fallback changes. Live authenticated FFD UI and regenerated production TPS were not exercised; receipt-to-poll and rendered fallback behavior verified with isolated tests. No production signatures, flight data or saved releases were changed. Rollback 856f1e12-0f08-46f8-a376-9b1bd41ef00f.

## 2026-11-07 — Cabin Zone Report submitted
- Version `cci-cabin-zone-2026.11.07.1`, deployment `cd291b1f-5bf4-4b3f-8fc1-76f8fe776ceb`; upload accepted. Completion remains unverified: account usage limit prevented automatic approval review of the status check.
- Scoped stage `/private/tmp/cci-cabin-zone-20261107` derives from verified FFD undo package. Adds CZR, operator logo assets and licensed Caveat handwriting font. Eight local tests and staged startup/health passed; rendered report visually checked.
- No schema migration. Refresh CCI and regenerate the release after deployment succeeds. Rollback: `b48bb091-7023-4bc6-a6d0-0abdc52ba4ed`. Documentation backups `.backups/20261107-cabin-deploy-record/`.

## 2026-11-07 — Original half-letter cabin form deployed
- Deployment `dcb2d7d1-ffb0-47a0-af31-3fd6f15da338` SUCCESS; public health verified `cci-cabin-original-2026.11.07.2`, status ok.
- Exact original supplied form, half-letter PDF, larger blue Caveat entries, operator logo top right. Variable bag counts; weights conserve the same varied cargo total as existing ±3% closeout policy. Four staged tests, staged startup and populated PDF visual review passed.
- Refresh CCI and regenerate a release to replace older CZR PDFs. Authenticated production generation remains untested. No database migration or existing flight mutation. Stage `/private/tmp/cci-cabin-original-20261107`; backup `.backups/20261107-cabin-final-deploy/`; rollback `cd291b1f-5bf4-4b3f-8fc1-76f8fe776ceb`.

## 2026-11-08 — CZR viewer, Cardinal branding and child counts deployed
- Deployment `c3fbfbe5-27cb-4ef1-8db5-9e77ec9eeed3` SUCCESS. Public health confirmed `cci-czr-polish-2026.11.08.1`.
- Five staged report tests, isolated startup and JavaScript syntax checks passed. Scope preserved the live timetable because the local workbook differs. No database changes. Authenticated report generation and device sizing were not checked.
- Stage `/private/tmp/cci-czr-polish-20261108`. Docs backup `.backups/20261109T010110Z-czr-varied-children/`. Rollback `dcb2d7d1-ffb0-47a0-af31-3fd6f15da338`.
