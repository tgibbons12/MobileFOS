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
