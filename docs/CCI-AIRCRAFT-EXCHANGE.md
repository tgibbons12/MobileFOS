# CCI ↔ aircraft exchange

## Current status

Approved and applied to the FOS backend, deployed as cci-bridge-2026.10.17.3. The production service is paired with CCI leg 307 (2936 KMIA–KJFK, 17 October). Verified live CCI W/B initialization into plugin input fields and aircraft telemetry returning to the central record; no physical loading commanded. Aircraft telemetry is currently paused while the user performs A330 N1 testing. No database/schema migration was performed.

## Shared authority

One paired CCI Leg is the canonical flight record. All paired devices read its acceptance, with flight/date/route, source release revision/token, numeric SimBrief signer and server UTC timestamp. CAPT/F/O device presentation does not require another signature. Release revision/token changes invalidate current acceptance while preserving its audit history. Separate duplicate CCI flight records are not silently merged across accounts.

CCI's own release signing also records shared acceptance when both eFlight Plan and FFD are signed. WebACARS acceptance writes back to that record. This is simulation acceptance, not an employment verification or airline signature service.

## Pairing and operation after backend activation

1. Generate/refresh the correct flight's release in CCI so its source revision, load inputs and planned fuel are stored. Pairing can attach metadata to an existing cached release if its exact SimBrief generation, flight/route/date still match; otherwise refresh the release first.
2. Open that CCI flight's **Aircraft connection** link. Logged-in owner creates/downloads `webacars-flight.json`; creating another revokes the previous token.
3. WebACARS: top-right screw → **CCI LINK → CONNECT CCI**. Import the file once on the Mac/local bridge. The server keeps its token privately (0600); iPads do not store the credential.
4. Initialize the matching flight on each WebACARS device. Shared acceptance imports for the same verified SimBrief ID and release token.
5. W/B → **REQ W/B INIT** fetches the actual paired CCI load packet and planned fuel; it initializes plugin inputs without physically loading. **LOAD AIRCRAFT** remains a separate action.
6. **CCI LINK → MASTER TPS** downloads the exact W/B/performance PDF stored with CCI's release. It does not parse performance values or upload them to ToLiss.
7. The bridge polls every five seconds. Actual aircraft values are submitted at most every thirty seconds; OOOI and report updates use a persistent outbox and stable event IDs.

NACCloseout must be restarted/reloaded to publish its expanded snapshot, accept CCI_INIT and capture additional OOOI observations. Do not reload during loading or MCDU work. WebACARS local service needs restart for the added endpoints; UI refresh alone does not replace running Python modules.

## Data contract

- Down: canonical flight identity, release metadata/acceptance, CCI-generated W/B load packet, release planned fuel, stored document availability and requested PDFs.
- Up: actual pax/cargo/fuel/ZFW/TOW/CG where measured; load/closeout status; dated OOOI/fuel; local APU/delay/status/free-text/postflight reports.
- Wrong flight/route/date, changed release, invalid numbers and conflicting OOOI times are rejected. A missing CG is not invented.
- OFF uses the existing confirmed takeoff record. OUT requires observed parked then ground movement with released parking brake; ON confirms ground after airborne OFF; IN confirms stopped/parking brake after ON. Pause/replay do not capture. These are conservative simulator rules, not verified operator door-event definitions. Missing events remain absent.
- Event UTC is derived from the selected departure date and simulator Zulu seconds, including observed midnight rollover. Starting mid-flight cannot reconstruct unobserved OUT or arbitrary multi-day history.
- Shared acceptance survives browser reset. Resetting a browser cannot erase the central record. OOOI corrections are rejected for review rather than silently overwriting an event.

To work on another simulator aircraft without reporting it to the paired flight, use **CCI LINK → AIRCRAFT SYNC → PAUSED**. CCI read synchronization stays available. Resume only with the intended flight/aircraft.

## Access and storage

Authenticated CCI session + normal CSRF protection is required to issue a per-flight token. Only `/api/aircraft/<leg_id>` accepts the bearer capability; it validates the hash for that exact leg on every request. That endpoint alone bypasses cookie CSRF when an Authorization Bearer header is present. Invalid tokens cannot use a cookie session as fallback. Other mutations retain their CSRF checks.

The token grants read access to that flight's packet/documents and write access to its acceptance/operational state. It is not an account-wide credential. No wildcard CORS, browser token query strings, insecure remote HTTP, or credential-bearing redirects are used. Existing pairing credentials are revoked by generating a new connection file. Local pending reports survive connection failures; permanent conflicts remain visible in CCI LINK sync status.

## Validation and limits

Isolated Flask/SQLite tests exercise token ownership/rotation, cross-device acceptance, revision invalidation, wrong-flight rejection, OOOI duplicate/conflict handling, actual-state validation and document download opt-in. A smoke test imports the complete candidate FOS application with a temporary DB and verifies pairing CSRF and valid bearer exchange. Local tests cover outbox persistence, connection restrictions, two-device signature presentation and OOOI capture/midnight.

Live round trip verified: release 2, CCI load packet and 24,339 lb planned fuel received; CCI_INIT accepted by NACCloseout; measured aircraft state returned to the paired CCI record. The first A330 test-weight snapshot was cleared after the user identified N1 testing; aircraft synchronization is paused. No real OOOI event or signature was fabricated to test production. The existing ToLiss progressive cargo loading discrepancy is a separate unresolved issue; this bridge does not bypass its checks. Structured master TPS performance transfer to the ToLiss FMC is not implemented. The master PDF is shared as stored, with no claim that local generated performance equals that document.

## Applying and rollback

`integration/fos-backend/backend.patch` patches server.py, security.py and simbrief_ofp.py; add aircraft_exchange.py alongside them. Before applying, back up each existing file under the FOS project's .backups directory and recheck the patch against current user changes. No schema change is needed: state is stored in existing Leg.data and ReleaseCache.payload JSON. Do not deploy until the access change is approved and integration checks pass against the target environment.

Rollback restores backed-up source and stops the local sync thread. Previously saved central flight state is retained, not deleted. Removing the endpoint or rotating its token revokes connector access.
