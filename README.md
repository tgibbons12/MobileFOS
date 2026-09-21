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

Library and bid-layer searches wait for 700 ms without typing before submitting. Enter submits immediately. Existing results and the input remain visible while the request runs, and responses from older searches are discarded if typing resumes. Text composition also finishes before the timer starts.

## Backups and change records

Follow `AGENTS.md`. Before editing existing files:

```sh
.venv/bin/python scripts/backup_files.py server.py CHANGELOG.md
```

Backups are local and Git-ignored under `.backups/<UTC timestamp>/<relative path>`. The helper retains the latest two prior snapshots per file; a file with only one prior revision has only one snapshot. It does not invent extra versions. Inspect the desired snapshot, back up the current working file, then restore from the selected snapshot. If restoring the older of two snapshots, copy it to a separate temporary location before backing up again, since rotation removes the oldest version.

Do not use this helper for database backups. A consistent database backup and a tested restore procedure are still required before changing a schema; no database migration is part of this update.

See `CHANGELOG.md` for completed work and `IMPROVEMENTS.md` for the remaining roadmap.
