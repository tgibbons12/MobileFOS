# Improvement plan

Based on local code inspection and the three existing regression scripts run on September 21, 2026. This is a proposed roadmap, not a completed implementation or a live deployment audit.

## Implementation status — September 21, 2026

First stabilization pass completed locally:

- Repaired release regression doubles and mocked the generation timestamp lookup to keep that test offline.
- Added cross-account read, edit, delete and cached-release access tests.
- Added production secret enforcement, secure cookie settings, local-only login redirects and session-token CSRF protection for forms and browser/API mutations. Updated both upload tools for the token handshake.
- Added a single validation command and a GitHub Actions workflow. Local checks pass; hosted CI has not been run here.
- Pairing searches now wait for a 700 ms typing pause (Enter submits immediately), preserve the input during requests, and ignore responses invalidated by resumed typing or pane navigation. Covered by JavaScript behavioral checks.
- Added local file-backup rotation and setup/operation documentation.

Still pending: login rate limiting, broader release cache invalidation and concurrency coverage, immutable OFP input, measured release performance/background jobs, application extraction, database migrations/restore drills and dependency locking. The sections below retain the longer-term roadmap. No deployment or live upstream generation was performed.

## 1. Restore confidence in existing behavior

- Repair the release-isolation test doubles to accept the current generator arguments. The test currently fails on `generation` before completing its successful-generation scenarios; this is not proof that production release generation is broken.
- Add regression coverage for cross-account access, release cache isolation and invalidation, and flight identity changes during release generation.
- Provide one documented command and a continuous-integration job for the regression suite and existing template JavaScript checks.
- Acceptance: all existing tests pass, and an attempted cross-account flight read or write is rejected.

## 2. Tighten authentication and configuration

- Require an explicitly configured session secret in deployment; allow a development default only under an explicit development configuration.
- Validate login's `next` destination so it cannot redirect a successful login to an arbitrary external site.
- Review and implement CSRF protection for state-changing requests, secure session and remember-cookie settings for HTTPS deployments, and login abuse controls.
- Acceptance: missing production configuration prevents startup with an actionable message; unsafe redirect destinations are rejected; legitimate sign-in and application requests remain functional.

## 3. Make release generation reliable under load

- Measure generation duration and review the effective deployment worker and timeout settings. The release route documents generation taking up to a minute, while the checked-in startup command specifies no timeout override.
- Move lengthy generation into background jobs with explicit queued, running, completed and failed states, if measurements confirm the need.
- Prevent duplicate concurrent generation for the same leg and make cache writes safe under concurrent requests.
- Ensure identity validation and PDF generation consume the same immutable OFP input rather than separately fetching mutable account state.
- Acceptance: a slow release does not block unrelated browsing, failures can be retried, and a changed upstream flight cannot be cached as the wrong leg's release.

## 4. Separate the application gradually

- Extract inline HTML into templates and JavaScript/CSS into static files.
- Group routes by authentication, pairings, flights/releases, documents and administration.
- Move shared release calculations and parsing into reusable modules while retaining format-specific rendering.
- Avoid a wholesale rewrite. Move one workflow at a time and validate its behavior before proceeding.
- Acceptance: each extraction preserves current behavior and passes the regression checks.

## 5. Make data changes and recovery predictable

- Replace startup-time `create_all`/manual column alterations with versioned migrations and an explicit deployment migration step.
- Add database backup and restore procedures, following the two-prior-backup rule in `AGENTS.md`; test restoration against a separate database.
- Assess storing PDF bytes in file/object storage with metadata in the database instead of base64 payloads in JSON, using actual storage and response-size measurements.
- Acceptance: a clean installation, upgrade from an existing schema, and isolated backup restoration are documented and tested.

## 6. Improve everyday operation and onboarding

- Add a README covering local setup, required configuration names, test commands, deployment and recovery; include no secret values.
- Make dependency installation reproducible, including currently unpinned packages.
- Add request/job identifiers and useful error logging without credentials or sensitive flight/account payloads.
- Review user-facing loading, failure and retry states in the running interface; this review has not yet been performed.

## Original validation baseline (before this pass)

- `tests/test_reimport_seq.py`: passed.
- `tests/test_tps_column_widths.py`: passed.
- `tests/test_release_leak.py`: failed because test doubles reject the current `generation` keyword argument; dependent cache assertions then fail.
- Live UI, real upstream PDF generation, deployed configuration and database restoration: not evaluated.
