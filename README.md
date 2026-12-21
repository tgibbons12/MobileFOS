## FlightKeys releases

FlightKeys (AA) uses the Envoy 3936 A4 flight-plan layout with 10-point
body text, a 68-character route and paired navlog rows. Alternate routes
appear once on the summary. If there are no printable fixes, page two
shows `NAVLOG NOT AVAILABLE`. Regenerate an existing release to see the
updated layout after deployment. The index and DECS forms keep their own
spacing.
The ORV shows inbound values starting at the second fix. True course uses
SimBrief track_true when available, otherwise the initial great-circle bearing.
North Atlantic coordinates such as 4530N04000W print as N4530W04000 over
H4540 in the navlog and ORV. The FPR and wind table use H4540. Long names
wrap within the fix column. Barcelona prints as EL PRAT over LEBL. Filed
routes and uplinks retain the original identifiers.

For a planned climb in SimBrief's `general/stepclimb_string`, FlightKeys
marks the start fix SC and estimates TOP OF / STEP CLIMB at 1,000 ft/min.
The printed navlog uses elapsed leg time to interpolate position, distance
and fuel. These estimates leave the source plan and FMC route unchanged.
Existing top-of-step entries are retained. Unmatched steps or steps without
sufficient timing and position data are skipped.

### MobileCCI data in FlightKeys

Import the matching SimBrief flight into MobileCCI or load a pairing leg
with a matching OFP. The leg stores the pilots and listed cabin attendants,
booked load and any supplied airport gates. Apply manual or AeroAPI gate
changes in MobileCCI. A saved assignment takes precedence on reimport.
An empty gate remains unassigned until a value is supplied.

Generate or regenerate FlightKeys to print the current saved leg. Existing
issued PDFs keep their original data. The NSC crew list and Overview use
the same names, base and simulated employee numbers. FI performance times
remain UTC. NSC and FIL use station-local times and prefer recorded OUT
and IN over estimates. Flight planning and performance remain OFP-based.
Standalone flights created before dispatch need a matching SimBrief import
to populate the roster.

#### FIL/APAX in MobileCCI

Regenerate the FlightKeys release to refresh FIL. The page lists local
OUT and IN when recorded, otherwise EST or SKD. OFF can appear when only
wheels-off is recorded. SKED uses pairing times, then the unique master
timetable match, then the stored schedule. The aircraft column uses FIN.

- A cockpit reporting at base on the first leg of a duty shows ORIG.
  HOTEL requires a matching prior duty hotel. Otherwise the prior flight
  on the same duty must end at the departure station. A unique matching
  inbound pilot roster can fill an unknown cockpit source. Cabin continuity
  requires a separate match of all listed attendants. Roster matches use a
  six-hour window. Dashes indicate an unknown source.
- NEXT SAVED FLIGHT is the earliest uniquely timed, same-registration leg
  in this pilot's saved records within 24 hours of arrival. The stations must
  join and known FINs must agree. This is a partial view of aircraft routing.
  A pairing alone cannot establish the next aircraft flight.
- CNX uses a valid saved `connecting_pax` count when present. Otherwise
  the printed count uses simulation defaults of 30% of PSG at configured destination hubs and 5%
  elsewhere, without a printed asterisk or footnote. See `fil_apax.py` for operator mappings. Unconfigured networks
  display dashes when a positive load has no count. The SimBrief import
  currently provides the load only. No live connection feed is used.

## WebACARS device connection

WebACARS shows a CCI login overlay until this browser is authorized. Sign in to CCI and approve the device once; no route or SimBrief entry is required on the authorization screen. Then use AOC Preflight FROM, TO and numeric SimBrief ID to resolve and initialize the owned CCI flight. Flight number, date, release and W/B targets are derived; loading remains an explicit action. Each browser stores its own local HttpOnly device cookie; remote capabilities stay in private local bridge files. Authorization expires after 90 days or revocation. The first verified SimBrief ID remains pinned to that device grant. An existing owned CCI flight is required to anchor the grant; no schema migration is needed.

# FOS backend

A330 auxiliary speed/trim source: `a330_odm_data.py`, A330-300 GE ODM pp 3-9
and 2-8. Published axes: 330000-530000 lb and 16-41% MAC; interpolation only.
A339 uses these as simulator proxies, not validated neo performance. Stabilizer
values are nose-up units, not degrees. A339 thrust remains captured Trent 7000
N1 and ignores stale GE engine text on the resolved A339-base CCI profile.

A339 N1 uses `toliss_a330_thrust_tables.py` (provenance in the matching JSON),
captured from ToLiss A330-900 RR Trent 7000-72. Regenerate with
`scripts/import_toliss_a32f_thrust.py CSV --namespace TOLISS_A330 --output toliss_a330_thrust_tables.py`.
The shared fleet lookup supplies both TOGA and OAT-dependent FLEX interpolation;
no A330ceo or other-engine substitution is made.

Flask application for a simulated airline's pairing, trip and release workflows.

NAC Closeout ToLiss loading is gradual by default: 15 pax/min, 800 lb cargo/min
and 3,000 lb fuel/min concurrently, starting from current onboard values.
Advanced → Instant loading bypasses pacing. Press Load Aircraft again to cancel
and retain the partial load. Pausing the sim pauses loading. TPS may be printed
during loading from the selected planning inputs; finish loading before generating
the closeout. Activate plugin updates at a normal full simulator start.

## Standalone flights and takeoff performance

1. From **Home → Recent flights → Create flight**, enter the departure,
   arrival, flight number, departure date, and aircraft type. Airline,
   local departure time, registration, and route are optional.
2. Use **Save and open flight** to start in Overview, or **Save and open
   dispatch** to use the saved details in SimBrief Dispatch. The flight is
   immediately available under **Recent flights**. Entering the same
   airline, flight number, route airports, and date reopens the saved
   standalone flight. Generating the full OFP still uses SimBrief.
3. From dispatch, open **Takeoff performance & release**. Select a
   **Departure runway** to see its indexed taxiways and TORA. Choose an
   **Intersection** to show the expected departure point and TORA beside
   the paste box. Paste one complete SimBrief result in thousands of pounds
   and review the parsed departure, weight, thrust, and speeds. CCI checks
   the pasted runway and TORA against the selection. At SDF, choosing
   **17L → D** produces **17LX** and identifies D in Airport Notes.
4. The selection and paste follow the flight across reloads in the same
   browser. **Clear draft** clears both. **Generate Release** or
   **Regenerate Release** applies the current calculator result.

## Local setup

Use Python 3.10 or newer. Node.js 22 or newer runs the JavaScript checks.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
FOS_ENV=development .venv/bin/python server.py
```

Open http://localhost:5000 and create an account. Local development defaults to SQLite at `instance/fos.db`. In development, an unset secret creates a temporary random session key; restarting signs users out. Set a persistent `SECRET_KEY` to avoid this. Never put secret values in Git or documentation.

## Configuration and deployment

NAC Closeout's local ToLiss loader supports the optional ISCS fuel accessor
and falls back to the core AirbusFBW/WriteFOB interface when it is unavailable.
Reload XPPython, Fetch OFP and retry Load Aircraft after a loader update.
All required interfaces are validated before writes; readback rejects loads
the aircraft did not accept. Failures attempt restoration, with an explicit
warning if restoration cannot be confirmed. Verify ISCS manually after any
such warning. This local fix does not require a Railway deployment.

For A321/A21N simulator flights, NAC Closeout automatically requests a target
from Railway when you Fetch OFP. MobileCCI can stay on your iPad; no link,
password or device transfer is needed. The public service computes only a
synthetic target from supplied flight identity and never reads private flight
records. The receiver checks aircraft,
flight number, route and departure date, then stores `aim_cg_packet` separately
from actual CG. Schema2 uses ZFW CG as the stable master target, selected from the requested
20–34% MAC test band with a triangular bias toward 28.3% (near zero trim in the
existing A321 trim table). The band is a requested test range; a simulator
envelope check is still required before any future loading action. Receiving
the packet does not change loading, replace achieved simulator CG or write
datarefs. A failed target request does not prevent fetching the OFP.

The 737 release TPS shows TOW CG in the thrust block and omits ZFW CG.
When no explicit TOW CG is supplied, it uses the Airbus flight-seeded
selection method with an 18–24% MAC simulator band, applied directly
to TOW CG. This is a simulator planning value. With no usable scheduled
departure timestamp, TPS shows `XX.X` for unavailable CG.

The CCI A321 TPS prints planned ZFW CG in the normal weight header, TOW CG
and STAB in the normal thrust block, without a separate AIM line. By explicit
user request only this CCI paperwork uses a nearby simulated TOW CG:
min(34, ZFW CG +0.3 percentage points). Trim follows that TOW CG. This is not
a fuel-moment calculation and must not be copied into achieved simulator CG.
Transmit the master ZFW CG to NAC Closeout; the receiver currently stores it
only, without automatically redistributing passengers or cargo.
Runway MTOW includes the landing limit (maximum landing weight plus enroute
burn); ATOW respects the planned runway's MTOW, structural and landing limits.
Unused runway candidates do not lower the header ATOW; other runway limits
remain in their own rows.
Rows whose MTOW is below PTOW print a restriction message instead of speeds.
CFM MAX APU ON/OFF differences use collected TPS medians, not paired simulator
bleed captures. FLEX and engines lacking that evidence receive no new delta.
Normal A32F AOM V-speed lookups use PTOW; FLEX continues to be based on
ATOW. The untouched SimBrief XML runway MTOW code controls the speed source:
`FLD`/`X` retains improved speeds and selects MAX-IMP, TOGA and APU ON; every
other source code uses the normal AOM schedule. Later displayed suffix changes,
including a landing-limit `L`, do not change that decision. Raw TLR `F` is
normalized to the valid TPS suffix `T`. A source limit A is preserved; the
separate TLR label AFM is mapped to S. Primary-flap matching
logic is retained but disabled (`ENFORCE_AIRBUS_PRIMARY_FLAP = False`). Each
runway keeps its supplied flap and performance data; a differing flap alone
does not produce FLAP N/A. Explicit source restrictions and existing missing
MTOW checks remain active. Re-enabling the switch restores primary-flap
selection/matching and alternate-flap asterisk handling.
Detailed A319/A320/A321 subtype names are normalized to their ICAO family for
CG, trim and thrust lookup. Planned CCI CG fallback is available across those
A32F families, not only A321. Special-airport maximum-thrust policy is matched
against the XML ICAO origin, so `KEGE` produces `MAX-SPCL` and TOGA even though
the printed station is `EGE`. For A319 CFM56-5B7 TOGA below the captured 10C
grid, CCI extrapolates the local 10C-to-15C TOGA slope to actual OAT. FLEX
remains unavailable outside the captured temperature range. This cold
extension is intended to be replaced by captured cold N1 data when that run
is available; the printed TPS does not add a special marker.
All-TOGA sheets show STD N/A. Missing CG, trim and thrust show unavailable
placeholders rather than zero. The five-degree temperature margin and
estimated Airport Analysis remain intentionally unchanged.

CCI and NAC Closeout share `tps_layout.py` for A32F station/weight headers,
MAX N1/EPR, CG/STAB/F/S/green-dot blocks and the fixed 56-character runway
grid. Numeric headings and values share field boundaries; AT stays in its
own centered field. Aircraft-specific Boeing, MD-80 and E-Jet fields remain
on their own renderer branches. The estimated improved-performance block
places per-runway limiting weights under RWY columns, leaving CLIMB blank.
ACARS TPS companion PDFs fit the fixed grid to the receipt width instead of
wrapping AT/MTOW. Normal message wrapping and external printer preferences
are unchanged; actual printer output has not been exercised.

Overview's SimBrief Sync can rebuild the OFP/TPS even if the plan timestamp
has not changed. Saved Docs Sync and PDF Reload pull the release already
on file. Automatic background sync also loads the saved server copy. Returning to the
app checks for a newer saved version and refreshes all open release PDF tabs;
it preserves company-document tabs. Saved account SimBrief settings take
precedence over old per-device values.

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

Schedule → Network searches both directions of the saved Smart Routes worksheet in the root `NAC SMART ROUTES.xlsx` across all operators and fleets. Filter by exact airport code, flight number, operator or fleet; text filters wait 700 ms after typing, while Search submits immediately. Results are paged in groups of 100. Times are published local timetable values, not live status or date-specific availability.

In **Schedule → Network → Show route map**, combine airline, city at either end, directed airport pair, operating code (OPR), equipment family or aircraft code (EQP), and service type. The map loads the synced timetable each time it opens. Each filter lists values available under the other selections. From and To are directional, so selecting one airport narrows the other to matching routes. Select **Inspect route** for the departure counts and operators in each matching direction. A pair of airports shares one line, with width based on the combined matching departures.

Use **+** and **−** or pinch to zoom, drag or use the arrow keys to pan, and select **Full screen** to expand the map. **Color by** switches between service type, airline, and OPR. Toggle airport codes and frequency labels independently. Double-tap zoom is disabled across CCI. The map supports pinch and button zoom up to browser coordinate precision.

In Smart Routes, enter `SSX` in **OPR** and `AUR` in the adjacent **CS** column for a flight operated by SSX and marketed by Aurora. The map also reads older combined OPR tags such as `SSX AUR`. Filter by SSX under **OPR** or Aurora under **Airline**. A standalone regional OPR retains its existing airline grouping. Frequencies count distinct timed departures in the saved timetable, with alternate equipment and duplicate records for the same operating departure deduplicated.

Schedule opens the checked-in active trip. All Trips separates active and inactive trips; inactive includes closed trips and those not yet checked in. Save a real start date in trip detail to display its month calendar. Duty days follow the published D/A calendar-day numbers, including intervening rest days. Previous/next month, day buttons and the flight selector navigate the sequence. Dates use existing sequence JSON, without a schema migration. Changing the start date is blocked once dated flight records exist; load another trip for a different occurrence. Newly opened/prepared flights use the selected departure date; arrival dates remain supplied by SimBrief.

Trip check-in shows a first-flight summary before activation and the recorded timestamp afterward. Repeating check-in returns the existing record. Close the current trip before checking into another; per-flight fit-for-duty remains separate.

Prepare All Flights creates or reuses a flight record for each leg and may import matching current SimBrief OFP data. It does not generate SimBrief flight plans or release PDFs and does not sign fit-for-duty.

Recent Flights → Clear All removes uncompleted records and hides completed records from the recent list while retaining their HI117 flight-time history. Errors are displayed instead of silently reloading. HI117 shows flight-time totals, available time and usage bars in separate responsive cards; actual OUT/IN entry remains in Zulu.

Trip navigation uses an inset grouped calendar, circular date selection, month chevrons, and a day list beside the flying on wider iPad screens. Native controls follow the selected app appearance even when it differs from the operating system. Failed pairing edits retain the form and show the server error; the UI refreshes the edited sequence only after a successful save.

On screens wider than 820 pixels, the trip sidebar stays below the header while the flight days scroll. If the calendar and day list exceed the available height, scroll inside the sidebar to reach its remaining controls. Smaller screens retain the normal single-column page scroll.

Both double-click uploaders overlay the current stylesheet, browser scripts and matching recovery/release/performance modules on their Git archive. Deploying only a working `server.py` against older archived modules is unsupported: it can revert the interface and produce incompatible-argument failures. Uploaders retain existing fleet/pack upload behavior; they should be used only when those uploads are intended. After a code/UI deployment, verify `/health` and the served stylesheet/script hashes, since the release label alone does not prove all assets belong to that release.

Tap a Network result to view airports, airport-local times, timezones, fleet, aircraft and block time.

In Pairing Library, use **Browse pairings** to search an EQP family across airlines and bases. Choose **737** with **All divisions** to see the entire family, or choose **/I** or **/D** to filter by the source pack’s division. Packs without a division appear under **All divisions**. You can also drill into an individual pack, such as NAC → MIA → 737/I. Choose **Trip length → 4 days** and **Sort by → Fewest legs** or **Most legs**. Search, trip length and sort combine and stay selected when you return from a sequence in that pack. Leaving the category resets them.

In **Bid Layers**, set **Airline → NAC**, choose a base, set **EQP → 737**, and choose **Division → I**, **D**, or **(ALL)**. Use **Qualifications held** to select the codes you hold. Together they must cover the position tier and every route tag. **LA** is the Latin America qualification. **LT** adds special-airport terrain training and covers **LA** and **EIQ**. Use **Pairing qualification tag → AP** to find AP-tagged pairings, including HND and pairings that also carry another tag. Use the connector between bid cards. **AND** combines rules within an alternative and **OR** starts the next alternative. For example, enter **Days exactly 4**, **AND Report Time by 09:00**, **OR Days exactly 5**, **AND Release Time by 11:30**. “By” includes the entered time. Trip length runs through the final local release date. A trip that releases at 01:08 on calendar day six is a six-day trip. The live count shows how many pairings match through each row. Save and open the bid to see the matching sequences and their pack identities. Expand **Criteria** to see the counts or **Draft schedule** to review selected trips. Open a match, enter an operating start date and choose **Add to Draft Schedule**. Drafts are per bid in the current browser tab and survive reloads in that tab. They show sequence dates in order and reject overlapping calendar days. Enter dates from the bid pack because imported patterns may lack operating dates. Expand **Draft schedule** and choose **Add Draft to My Trip** to transfer the dated pairings into your schedule. The app opens **My Trip → Inactive**. Open the pairing you are about to fly and choose **Sign In to Trip**. Transfer validates the entire draft before adding it. Resolve any overlap or sequence conflict reported by the app. The draft is a manual PBS simulation without seniority, legality or automatic awarding.

Review Disruption displays the selected event, flight, station and local time before previewing recovery options. The pencil action first offers Report a Disruption or Edit Pairing Leg. Accept Reassignment remains the explicit action that changes the recovery pairing. After acceptance, CCI opens Schedule, which shows the repaired sequence if it is active. On a retained flight, the Overview leg buttons and MOT log follow the active repaired sequence.

Library and bid-layer searches wait for 700 ms without typing before submitting. Enter submits immediately. Existing results and the input remain visible while the request runs, and responses from older searches are discarded if typing resumes. Text composition also finishes before the timer starts.

## Station clocks and route browsing

Home → Schedule → Station clocks and a flight's More → Station Clocks compare
Zulu with up to four airports. Enter IATA or ICAO codes; Preview another time
accepts a Zulu date/time and applies each station's date-specific timezone and
daylight-saving offset. Back to now resumes live device time. Airport choices
persist in the current browser session. Network flight details can open both
route airports directly in Station Clocks. This tool does not change a flight's
schedule or MOT.

Network Search supports swapping airports, an inclusive origin-local departure
window (including overnight windows), earliest-departure/shortest-block sorting,
and five recent searches in the current browser session. Filters survive a page
reload in that session. Find return flights reverses the route and clears the
flight number and departure window. Published times do not establish operating
dates or live availability. Missing timetable times stay unavailable.

Release SKDBLK uses the preserved pairing clocks, then a unique matching flight
and route in the saved master schedule, then stored flight schedule clocks,
with SimBrief as the fallback. Local clocks require explicit OFP timezone
offsets. The master schedule's block remains separate from its arrival clock;
scheduled AIR is block less the OFP taxi allowances. Dispatch estimates stay
unchanged. FI uses the same scheduled clocks and block, without its previous
extra minute. Rebuild cached releases with Sync after deploying these changes.

Release PDF exporters trim blank spacing at page edges and keep station,
weight and runway headings with their first data rows. TPS weight headings and
values share fixed column boundaries with centered labels and explicit gutters.
Landscape map pages finish before the portrait TPS begins. Cached
PDFs retain their prior appearance until an explicit Sync rebuilds them.

The new utility screens use system typography and Apple-style grouped controls.
Fleet browsing preserves the current search/type when returning from Settings
or details and ignores stale search/detail responses. Aircraft sheets support
keyboard focus wrapping, Escape, and focus return.

The check runner adds project and bundled simulator-module import paths and
uses a separate temporary database for each command. Simulator tests requiring
files absent from the checked-in partial plugin bundle still report failures;
this run does not certify the installed simulator plugin or a physical printer.

## Disruption reports

Recovery follows remaining published legs in order and preserves their duty-period boundaries. A gap before the next duty period is evaluated as a layover with release-to-report rest and a fresh duty clock, rather than a same-duty sit. The planned-flight card labels layover rest explicitly; insufficient rest is still rejected. Missed connections are not silently reclassified as scheduled layovers. Preview and acceptance replay the same rest choice.

MOT uses the first Fit for Duty signature recorded for each sequence duty day. All legs in that day share its report anchor; re-signing FFD or signing a later leg does not restart it. The next duty day starts with its own first FFD signature. Trip check-in and eFlight Plan signatures do not start this clock. The MOT log shows the recorded duty start, and unsigned days show a provisional scheduled MOT.

The timestamp is saved in the existing sequence data and converted to the first departure airport's timezone. Legacy days use the earliest surviving FFD timestamp; an earlier signature overwritten before this update cannot be reconstructed. Newly generated legs retain their duty-day identity to distinguish recurring flight numbers. Older undated legs still use the existing flight/route matching fallback. Importing a replacement sequence creates a new schedule record; this does not migrate historical sign-ins or implement the full HI117 scorecard.

For a departure delay, start directly on the flight row in Schedule → My Trip and tap **Delay**. Enter or review the new local departure, choose the standard IATA delay code, and add optional operational detail. The confirmation states the old and new time in local and Zulu. Authorization permanently stores `Delayed` status, the estimate, numeric/two-letter code, reason, author, timestamp and append-only delay history on the sequence leg and its generated flight record. The published departure remains unchanged. The disruption/recovery screen opens only after that authorization is saved; release documents cached before the delay are invalidated.

When the preceding pairing leg leaves a crew connection below operational MCT, the form proposes only the shortfall, up to CCI's 15-minute authority. Thus a 14:39 arrival before a 15:00 departure proposes 15:09, not 15:15. Code **95 RC — Late inbound crew rotation** is the default and can be replaced before authorization. The catalog uses standard IATA AHM 730/731 codes; airline-specific subcodes can be added separately if an authoritative company list is supplied.

For other events, use Schedule → My Trip → Report a Disruption, select the affected flight and event, and enter the local clock time at the displayed airport; diversions also require a known diversion airport. Save report only records the event in your own Messages without changing the pairing. Repeated identical reports are deduplicated.

Find recovery options opens recovery previews directly. The affected flight is collapsed into a change-flight selector, the first route is expanded, and Choose flights yourself groups manual choices (automatically open when no automatic preview is available). Build a fresh pairing appears first and fills the remaining original duty days, then ranks more flights and higher block credit first. It can combine qualified flights from your other imported pairings and the shared pairing library; source references are shown and retained on accepted legs. Borrowing copies timetable flights into the repair without deleting or changing donor pairing records. Keep planned flights remains a separate option and previews the assigned remainder using its saved flight numbers, routes and local departure/arrival clocks, even if the master timetable has since changed. The fresh pairing replaces remaining unflown flying while retaining completed flying. Choose **Reassignment** when the flight is still operating but you want to replace upcoming flying. Enter availability at the current flight’s origin. After selecting replacement legs, **Rejoin remaining trip** previews the published suffix from the station you have reached, when it can connect through to base. Accept the full preview to splice it into the trip. Manual flight choices with connection holds over 180 minutes are collapsed under **Holds over 3 hours**. Expand the section to review those options. Current-duty choices must fit the FDP limit, including manual selections. If a departure falls just short of minimum rest, recovery can hold it up to 180 minutes and start a fresh duty period after 10 hours release-to-report rest. Larger delays use a later scheduled occurrence. Returning through base early does not stop the search if more legal flying fits. Arrival clocks remain separate from block credit in search, preview and acceptance; authorized delays shift the published elapsed time. Missing numbered flights are never silently relabeled as planned flying. Review the planned and replacement flying before selecting Accept Reassignment. Editing the event invalidates previous results. Input drafts survive switching flights within the current page, but are not retained after a reload. Recovery uses the existing published pairing-day model and route network; reports do not contact an airline or external crew scheduling service.

Use **Include airports** to require every listed airport in the rebuilt route (up to 12 IATA/ICAO codes, separated by spaces or commas). The recovery starting airport and already selected replacement legs count; unrelated completed flying does not. Pending airports stay visible in preview. Search, fallback routes and acceptance enforce the same requirement; a required airport is never silently dropped when no match is found.

Under **Choose flights yourself**, search the full legal flight pool by flight number, airport or destination city. Sort by soonest departure, local departure clock, flight number, destination or block time. Search filters before the 100-per-duty-choice display cap and updates the flight list without replacing the input. Choosing a flight clears its search for the next leg. **Start a new duty day** offers the next timetable occurrence at any clock time after minimum release-to-report rest; the selected first flight sets the new report/FDP clock. This uses a full 24-hour departure-choice window after minimum rest instead of the former 30-hour recovery-rest cutoff. Same-duty connections and minimum rest/FDP/block limits remain enforced.

The fresh reassignment builder uses the same duty, block, sit, operational connection and rest checks for search, preview and acceptance. It can revisit airports, use later daily occurrences and build up to four flights per duty period. It first tries to fill the original remaining duty days; when no legal return is found inside that window, the existing return search may use up to two extra duty periods. Up to eight ranked proposals are shown; planned continuation and individual flight choices remain available.

For 320 and 737, the sequence's original bid-pack qualification controls recovery: `/I` allows both `/D` and `/I`; `/D` allows only `/D`. Recovery does not require an international leg in an `/I` trip. The operator and fleet remain those of the source pack. Legacy records without a qualification default to domestic; records without fleet/operator metadata retain the NAC 320 domestic fallback.

Fresh reassignment uses a bounded beam search (2.5 seconds, up to 1,800 expanded states, 36 retained profiles per duty day and 100 outgoing options per rest choice), so results are not exhaustive or guaranteed optimal. Airport revisits are allowed; using the same numbered city-pair flight occurrence twice is blocked. The fallback return search retains its eight-leg/two-extra-duty-period limits. Timetable flights represent published daily flying, not date-specific crew allocation or seat inventory. Existing donor records and completed flight data are not rewritten.

Pairing construction uses a three-minute scheduling tolerance: 27 minutes for a nominal 30-minute connection and 57 minutes for a nominal 60-minute mainline international arrival. Disruption recovery is operational and therefore checks the full 30/60-minute MCT. Disruption recovery can hold planned or alternate connecting flights by the minimum required delay, up to 90 minutes per flight from its published departure. Normal operational connection times apply first; if they exceed that delay cap, a 30-minute turn may be used when it fits within 90 minutes. Previews flag connection holds and reduced turns; these survive selection and acceptance. Automatic suggestions enforce duty, block, rest and the 90-minute hold limit. The manual flight picker lists flights from the current station even when they exceed planning limits: delays are applied, and duty/block/sit or over-90-minute holds appear as warnings through preview and acceptance. Station continuity, valid source flights, canceled-flight exclusion and return-to-base validation still apply. Manual same-duty picks use the nearest daily occurrence within 12 hours before availability; otherwise the upcoming occurrence is used. After-rest picks honor the minimum rest before placing the next departure. Recovery holds are measured from the published network departure even when an estimate or standalone delay already exists; estimates do not reset the 90-minute cap. The underlying network schedule is not rewritten. Alternate connection holds are offered explicitly in the recovery preview.

## Fleet directory

Overview's Aircraft accordion keeps the live SimBrief fields visible and opens a
second-level NAC/EMY aircraft detail view. Matching is operator-scoped: SimBrief
FIN matches the roster tail first, registration resolves reused tails and serves
as the second lookup, and the pairing's raw fleet code is the final fallback. A
fleet-code-only result is labeled fleet information and never borrows a specific
airframe's registration, MSN or notes.

Home → Fleet directory opens the full NAC/EMY directory without first loading a
flight. The same directory remains available from More → Fleet inside a flight.
With an empty search it groups aircraft by DECS EQ CODE. Select an aircraft type
to list every tail in that fleet; select a tail to open its details in a large
on-screen sheet without leaving the directory. Aircraft images have transparent
backgrounds and open full-size when selected. Searching tail, registration, type,
variant, configuration, engine or MSN returns individual airframes. Both entry
points use the same detail sheet and local images. The detail sheet presents
aircraft attributes as a bold blue two-column grid. Total Ship Cycles, Total
Ship Time, SELCAL Code, Fleet, Sub Fleet, and Sceptre Fleet populate when those
named columns exist in a future CSV export; current missing values remain an
explicit dash. Live SimBrief SELCAL fills the matching field for an active flight.
The source remains
`data/FLEET IMAGES/NAC FLEET - full.csv`;
its useful columns are read by their stable export positions, and combined A320
registration/tail cells are normalized in memory without rewriting the source.

After replacing the fleet CSV or PNG artwork, double-click
`upload_fleet.command`. The launcher includes production startup/health configuration and runs `scripts/check_deploy_bundle.py` before uploading: omitted local Python import dependencies are copied into the disposable bundle, then the bundle must boot and serve `/health` in an isolated process with an in-memory database. A startup failure stops publication. It validates that both NAC and EMY are present, every
aircraft has a DECS EQ CODE, and every image is a readable PNG before publishing
a clean Railway release. A missing image for an equipment code is reported as a
warning so the remaining roster can still be published.

## Interface styling

All MobileCCI screens use the supplied [Apple iOS UI Kit](https://www.sketch.com/s/04c24d8b-38fb-4afb-8836-36617e022f02/symbols) as their visual reference, including sign-in, registration, Home, flight tabs, fleet directory and sheets. Shared rules live in `static/overview.css`, loaded after the template styles. Use the system font, semantic appearance colors, rounded grouped surfaces, 44px minimum control heights, visible keyboard focus, and reduced-motion support for new controls. Preserve monospace operational text and PDF artwork. The fleet directory now follows the same system typography as the rest of the app.

When changing the shared stylesheet, increment its query version in all three templates in `server.py` so existing installations fetch the update. Validate template scripts and affected navigation before deployment; browser and physical-device checks are still required for visual sign-off.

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
count as completed flying. A saved OUT takes effect immediately: if it is late,
the trip view marks the current flight delayed, preserves the published block as
its estimated IN until actual IN is entered, and applies any required turn/rest
delay to following legs. Saving again corrects the same record; **Clear times**
removes it from the totals and clears the derived delay. Updated subsequent
legs/days appear below the form. The Overview departure time and projected
arrival update immediately, without adding a status label. Clearing the HI117
times returns both clocks to their normal scheduled/estimated priority chain; a
page reload is not required.
Generated
flights, FFD signatures and closing a trip do not automatically count as flown.
Record operating flights only, not cancelled flights or deadheads.

The Overview **ForeFlight → Export Route** link sends the complete SimBrief
route plus each supported planning value available in the OFP: cruise true
airspeed, average fuel flow in the OFP's pounds- or kilograms-per-hour units,
initial cruise altitude, waypoint step climbs, and estimated Zulu departure
time. SimBrief step climbs are translated to ForeFlight waypoint constraints
such as `MRB/F340`. The link deliberately does not send the SimBrief
registration because ForeFlight interprets that as
an aircraft-profile selection and can otherwise fall back to the wrong default
aircraft. Missing or malformed optional values are omitted safely.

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

## Automatic loadplans

Release generation and forced refresh automatically add the supplied six-page loadplan for B763, B752 and MD11 aircraft, including equipment codes mapped to B763/B752. No separate loadplan generation button is needed. The loadplan appears in All Commands and can be bookmarked in Saved Docs, viewed in PDF tabs, and exported under its original `LOADPLAN_<aircraft>_<flight>.pdf` filename subject to the existing Fit for Duty export control.

The server uses a single validated SimBrief XML snapshot for both the loadplan and release. Aircraft configuration, calculations, PDF layouts and existing printed labels come from the supplied `767LOADPLAN.py`; the CCI copy is `loadplan.py`. The headless adapter converts kilogram OFPs to pounds for that copy's calculations. Loadplan failures leave the previous cached release intact and report an error. Unsupported aircraft retain the existing release workflow. Existing cached releases acquire the loadplan when regenerated; merely viewing documents does not generate new paperwork. These are type-based loadplans using the supplied fixed aircraft configurations, rather than individual tail-specific balance data.

The FOS release format prefers Courier New Regular (`CourierNewPSMT`), the
face used in the B777 training guide's flight-plan pages. The default body
uses 10-point type with this face. FOS looks for the system font or a full
TrueType font supplied via `FOS_COURIER_NEW_PATH`. Hosts without it use the
bundled Courier New face. Regenerate cached FOS releases to apply the font.
The CCI build installs the reference face from the original Core Fonts for
the Web archive and verifies both the archive and font checksums.
FOS prints `N/A` for an absent ship number or registration. If an older FOS
release opens as an error page, use **Regenerate Release & TPS** to replace it.

### MD-8x EPR

MD80, MD83, MD88 and S80 thrust lookups use both JT8D-219 tables in the MD-88
ODM. The historical TPS label `MAX` is the normal TO-rating table on page 2-6;
`RSV` is the maximum-rating table on page 2-8. FLEX enters the maximum-rating
table at the selected assumed temperature. Values between published pressure-
altitude and temperature cells are linearly interpolated, and maximum-rating
temperatures at or below 12C use the published `12 & below` row. Both tables
assume packs on and anti-ice off; packs off adds 0.02 EPR and engine anti-ice
has no correction. MD-8x runway rows use the historical A/C label and show
EXT as V2+5. Stabilizer trim is omitted from the runway grid so the remaining
columns retain the open spacing of the historical TPS example. The MD-8x
station header also reserves a fixed gutter between pressure altitude and
FLT/DTE so four-character altitudes cannot collide with the flight number.
FOS weather and NOTAM sections retain the legacy continuous portrait text
layout; the landscape two-column FlightKeys cards are limited to Masterlog.
The selectable Hawaiian format renders the same planned flight data as a
fixed-width letter-size line-printer brief, with `HAWAIIAN AIRLINES BRIEF PAGE
n OF n` at upper right and a matching page footer. It does not reproduce the
NTSB docket cover and is not assigned as any operator's automatic default.
This lookup returns the page 2-8 table value; the manual's separate instruction
to use MAX CLIMB EPR when it is higher is not modeled because no max-climb
schedule is loaded here.

The MD-80 W&B block uses four cargo zones labeled F1, F2, A1 and A2. Historical
dispatch paperwork lists F1/F2/MB/A1/A2 maxima of
3950/2124/6075/4320/2324 lb. Because the requested WBD omits MB, its capacity
is apportioned proportionally across the four displayed zones, producing
effective maxima of 5837/3139/6383/3434 lb. They total the published 18,793 lb,
keep F2 and A1 distinct, and retain an aft bias. Actual cargo is allocated
proportionally to those capacities while preserving the exact cargo total.
Cargo beyond the combined limit is reported as unallocated instead of silently
exceeding a compartment limit.

### 767 CF6 TPS assumed-temperature thrust

For B763/B763F/B76F with CF6-80C2B6F, `SPEEDOTHER.py` uses the cargo FCOM PI.10.13-.14 full-TO reduced-thrust procedure: actual OAT and assumed temperature determine the N1 limit, followed by published packs-off and pressure-altitude adjustments and minimum-temperature/minimum-N1 checks. Requests outside published cells or below permitted N1 return no value. The TPS renders unavailable Boeing thrust as `XXX`. The underlying lookup retains ordinary TO/TO-1/TO-2 tables; the 757/767 TPS policy selects full TO regardless of the upstream rating, retaining AT. Direct derated assumed-temperature lookups remain unavailable; the TPS uses the full-TO procedure. Other engine/type calculations are unchanged.

Run the focused check with `python3 -m unittest discover -s tests -p test_767_assumed_temperature.py`. Local changes require deployment and regeneration of cached releases before production paperwork reflects them. FCOM agreement does not establish agreement with every simulator engine model.

### A320-family normal V-speeds

For mapped A319/A320/A321 variants, the TPS uses the AOM normal-speed table
unless the untouched SimBrief XML runway MTOW code is `FLD`/`X`. Speeds are
interpolated at PTOW using pressure altitude, selected temperature and
configuration. An `FLD`/`X` source row retains SimBrief's improved speeds;
later structural or landing-limit display overrides do not alter that choice.
Exact engine/sharklet mapping
is required; ambiguous profiles and A318 fail closed to SimBrief. A20N also
retains SimBrief because the supplied AOM provides A321neo, but no A320neo,
normal-speed tables. Wind is not applied on the normal-speed path. Cached
releases require regeneration.

### A319/A320/A321 ODM takeoff N1 through 66C

The A319 CFM56-5A5 (ODM 4-7), A320 CFM56-5A1/-5A3 (4-6/4-7), and
A321 CFM56-5B3 (4-6) maximum takeoff grids retain all 1,038 digitized
source values. At each pressure-altitude column, temperatures above its
hottest published cell are extrapolated linearly using the two hottest
cells through 66C, including intermediate temperatures. The TPS displays
these values normally, without a flag. Values above 66C are unavailable.
This extension goes beyond the ODM environmental envelope; it is an
estimate, not additional published performance data. Existing altitude
bounds and the two excluded A319 printing errors remain unchanged.

Full takeoff N1 includes the published packs-off and engine/engine-plus-wing
anti-ice corrections. APU-on and packs-off use the same correction once.
Anti-ice reductions apply at or above ISA+10C on A319/A320 and ISA+15C on
A321, using pressure altitude and actual OAT. The A320 packs-off -0.7 is
retained as printed. FLEX curves and other engine variants are unchanged.
Run `python3 -m unittest discover -s tests -p test_airbus_odm_n1.py` to check
the extension and corrections. Deployment and cached-release regeneration
are required for production TPS output to reflect local changes.

### A321neo N1 calibration

`a321neo_n1_samples.json` records eleven unique LEAP-1A A321NA/A321NX TPS
observations for maximum and reduced takeoff N1 near sea level. The calibration
set confirms a consistent +0.6 N1 APU-on correction and includes nine FLEX
points. It is not yet an active thrust table because its pressure-altitude
coverage is limited to -427 through 213 ft; higher-altitude observations are
needed before it can represent the operating envelope safely.

Three observations come from Airframes historical ACARS search for
`THIS TPS DOES NOT SATISFY`. Each retains its message ID, search URL,
reception time as displayed (timezone unconfirmed), literal TPS issue time,
tail, and excluded duplicate reception IDs. Use flight identity from the TPS
body, since the site's flight association can differ. A partial reception
is usable only when every logged thrust/runway field is visible. This is
a manually collected local log; no recurring collection is configured.

`a319_tps_samples.json` logs all A319 results observed in the browser search,
including incomplete fragments. Engine-specific N1 (-5B6/-5B7) and IAE EPR
records are separate. Only rows with `usable_for_calibration: true` contain
the required pressure altitude, OAT, maximum thrust, selected temperature,
and runway thrust fields. Duplicate receptions share one TPS record;
different issue-time revisions remain separate. Source message IDs and
literal timestamps are retained. The visible timeframe and search URL can
disagree, so this log does not claim an exhaustive archive export.

`airframes_tps_log.json` retains mixed-aircraft browser captures in source
search batches, including partial messages, grouped duplicate receptions,
MAX/FLEX values, available weights/speeds, and MEL/CDL remarks. Probable
duplicate fragments remain explicitly identified. Missing aircraft/engine
or flight identities are not inferred from the Airframes flight association.
This supplements the aircraft-specific logs; it does not update live lookups.

`airframes_tps_full_capture.json` corrects the initial ten-message coverage:
the Airframes list renders a moving window of cards, so collection must scroll
from top to bottom and accumulate unique source IDs. The first complete pass
retains 98 receptions, including duplicate transmissions and incomplete
messages. Compact slash-delimited rows are documented in its metadata.
Existing detailed and aircraft-specific logs overlap this capture by message
ID and must not be counted again. Conflicting conditions under the same issue
identity remain separate, including the A321NY N306XR temperature variants.

`a321xlr_n1_samples.json` consolidates A321NY observations, identified by
the user as A321XLR: ten unique supplied TPS transcriptions plus four
previously captured condition sets, plus later pasted additions. It retains FLEX versus MAX modes,
configuration 2A/2B/3A, source identity and the consistent +0.7 APU maximum
N1 difference. The user identifies A321NY as A321-253NY (XLR), CFM
LEAP-1A33; this rating stays separate from other A321neo datasets. There
are now 19 complete condition sets (13 FLEX, six MAX) and one incomplete
EDI fragment. Two same-issue N306XR
OAT variants remain unresolved alternatives and must not be treated as
independent validation. This log overlaps the full browser capture.

`tps_transcription_import_20261015.json` preserves the supplied Dropbox
collection's source text, SHA-256, line references, incomplete fragments,
grouped duplicate conditions, and overlap markers against the full browser
capture and XLR log as they stood at import. It is an additional evidence
log, so do not sum its rows with those overlapping datasets. The new XLR
MAX row is also copied into the XLR log. IAE EPR and CFM N1 remain separate.
`scripts/import_tps_transcriptions.py SOURCE` parses a pasted collection to
JSON on stdout without writing files; review fragments before fitting curves.

### Offline CFM56 N1 calibration

`cfm_n1_calibration_report.md` summarizes initial engine-specific MAX/FLEX
fits; `cfm_n1_calibration.json` contains coefficients, deduplicated inputs,
source references and withheld-condition prediction errors. Run
`python3 scripts/fit_cfm_n1.py` in an analysis environment with NumPy to
reproduce its JSON on stdout. NumPy is an optional offline dependency, not
an added app runtime requirement. The bundled analysis runtime was used.
`tests/test_cfm_calibration.py` verifies filtering/deduplication in ordinary
Python and runs regression checks when NumPy is available.

The first pass covers CFM56-5B6/-5B7 on A319, -5B4 on A320, and -5B3 on
A321. A319 -5B6 and A320 -5B4 FLEX fits have low internal holdout errors;
the other two lack enough independent FLEX samples. A321 MAX fails a
simple linear fit. Fits remain offline within observed low-altitude coverage;
the published ODM tables and active TPS lookup are unchanged. LEAP/XLR
and IAE are outside this CFM56 pass.

### ToLiss simulator N1 collection

The read-only FlyWithLua logger in `scripts/flywithlua/Toliss_N1_Logger.lua`
supports manual snapshots, stable changed-condition auto capture, dataref
diagnostics and a small overlay. Installation, ECAM verification, engine
labels and output details are in `scripts/flywithlua/TOLISS_N1_LOGGER.md`.
It saves session CSVs under the active X-Plane installation's `Output/`
directory. Candidate N1 refs are preserved separately from actual RPM;
verified-limit output stays blank until a matching ref is configured.
This build is syntax/mock-tested, not yet tested live in ToLiss. It is not
installed automatically and does not change simulator settings or TPS data.

The A32F TPS text follows the historical load-closeout teletype layout: station
and flight fields, the indented aircraft banner, thrust summary, runway columns,
section rules and blank-line spacing use the legacy character positions. The
unused ZFW-CG position is left blank so it does not pull the surrounding weight
and fuel columns out of alignment.

### Intersection performance estimates

Regenerated TPS releases estimate intersection V1 and assumed temperature by
interpolating between the full runway and an existing shorter runway analysis
from the same flight. The donor must be at or below the intersection length;
there is no extrapolation. Flap, bleed and thrust rating must match, wind must
be within 3 kt, and the combined VR/V2 difference may not exceed 12 kt. A
parallel or same-direction runway is preferred, followed by the closest shorter
length and closest speed schedule; another runway direction may be used when no
suitable parallel exists. Real analyses omitted from the five-row display remain
available as donors; generated runway rows cannot be donors.

The adjustment runs after calm-wind rebasing. V1 and assumed temperature are
rounded down; VR/V2, thrust rating and weight limits remain inherited. Existing
thrust routines convert the adjusted temperature to N1/EPR subject to their
coverage and limits. A TPS note marks the result as estimated. Without a usable
comparison, or when the intersection is shorter than the rejected-takeoff
distance, the intersection does not consume one of the five runway rows and is
also omitted from Airport Notes. Only intersections usable at the calculated
rejected-takeoff distance are presented as takeoff options. No new performance
tables are added. This simulator estimate does not model intersection-specific
obstacles, acceleration or minimum-V1 constraints; matching fields are proxies,
not proof of equivalent conditions. Existing cached releases need regeneration.

The historical A32F TPS layout includes the scheduled UTC departure day in
`FLT/DTE`. Because SimBrief does not supply load-closeout balance values, the
reserved `ZFW CG` field prints `0.0` and an unavailable stabilizer setting
prints `N/U 0.0`; these are explicit unavailable-data placeholders, not
calculated balance values.

The five-runway TPS selection reserves four whole-runway choices before an
optional usable intersection. At KSFO, 01L, 01R, 28L and 28R take priority over
other alternatives, with the planned runway first. Closed candidates remain
excluded; remaining slots use the existing runway scores. The five-ID limit
is applied after intersection selection.

ATIS operational runway parsing recognizes `DEPG` and full departure wording,
normalizes `1L` to `01L`, and reads explicit arrival/approach runway callouts.
Arrival or departure confirmation overrides a conflicting parsed closure flag;
only departure callouts feed departure scoring. Taxiway references do not
confirm runways, and an explicit parallel (01L) does not confirm its neighbour
(01R). Regenerate releases with the current ATIS to apply this behavior.

TPS NOTAM closure filtering checks `date_effective` and `date_expire` against
`times/sched_out` before applying daily schedules. Future and expired closures
are excluded; effective time is inclusive and expiry exclusive. Missing or
unparseable dates retain existing closure handling. Dates without timezone
information are interpreted as UTC. This uses scheduled departure, so delays
that cross a closure boundary require a new assessment; estimated expiry is
currently treated like the supplied expiry timestamp.

757/767 TPS uses full TO with ATM, preserving each selected AT regardless of upstream TO1/TO2. No fixed derate is applied. The header and WebACARS payload use TO, including for dispatch overrides. Overrides use the matching engine table and their pasted conditions. Missing ATM data shows `XXX` without replacing AT with OAT. Supplied speeds and weight limits are not recomputed. Regenerate cached releases after deployment.

Optional ToLiss XP11 parked-idle N1 collection can now sweep OAT and FLEX;
use the [combined Auto On and Auto Off rating logger](scripts/flywithlua/TOLISS_RATING_LOGGER.md).
It replaces both older scripts and supports ToLiss A319, A320 and A321. It logs
altitude, actual OAT, a safe aircraft/engine identifier, both direct N1-named
and EPR references, and FLEX. Every engine gets absolute PA -1,000, 0, 2,500,
5,000, 7,500 and 10,000 ft. A320/A321 test each engine change for ten seconds,
skip a transition that does not change and settle both index and rating outputs,
and request a manual change if none succeeds. The probe tries directed
transitions and can traverse an already captured engine as a bridge. A319 does
not auto-switch because its index can change without loading the corresponding
engine package; each A319 engine requires a manual selection/reload and fresh
Auto On, which captures only that startup engine.
For A320/A321 collection, a confirmed switch to PW engine index 2 now ends the
startup scan immediately and starts the missing PW pass at PA -1,000.
The 35-point-per-engine/PA grid uses four OATs and TOGA plus eight FLEX settings,
with two stable readings per point.

The TPS now uses the completed ToLiss grids for A319 CFM56-5B6, CFM56-5B7 and
V2524-A5, and for A320 CFM56-5B4, V2527-A5 and
LEAP-1A26, plus A321 CFM56-5B3, V2533-A5 and LEAP-1A33. Each engine has 210 captured cells
covering pressure altitude -1,000 through 10,000 ft, four actual temperatures,
TOGA and eight FLEX temperatures. Lookup interpolates only inside the captured
pressure-altitude, actual-temperature and FLEX ranges. These completed ToLiss
grids supersede the earlier tables for matching aircraft and engine identities,
including the published A321 CFM56-5B3 ODM grid. Legacy A32F ODM thrust tables
and generic V2500 fallback data have been removed. A320 PW1127G and A321 PW1130G remain
unavailable until complete captures exist; the TPS does not infer them from a
different engine. Captured IAE values are displayed as EPR and CFM/LEAP values
as N1. These simulator-derived tables model ToLiss output and are not approved
aircraft performance data.

All active fleet thrust data uses the shared registry in `fleet_thrust_tables.py`.
It covers Airbus, 737, 757/767, MD-80 and MD-11 with common N1/EPR grid fields,
axes, ratings, interpolation policy and source metadata. Captured Airbus grids
are native Python dictionaries in `toliss_a32f_thrust_tables.py`.
The JSON capture remains provenance/build input only and is not loaded by the
TPS runtime. The importer deterministically regenerates either representation
from the source CSV captures.
The [fleet thrust table format](THRUST_TABLE_FORMAT.md) describes the schema,
common lookup interface, retained aircraft-specific rules and packaging.

NAC Closeout uses the same performance code, tables and TPS rating policy.
Run `python3 scripts/sync_nac_closeout_thrust.py PLUGIN_PACKAGE OUTPUT_PACKAGE`
to stage an update. The calculation source is copied byte-for-byte as
`fleet_performance.py`; both table modules and `thrust_fallback.py` are also
copied without modification. `speedother.py` provides compatibility exports
and the plugin's MD-80 print helper. Validate the staged plugin, back up existing
files, install the staged modules together, and reload the Python plugin or
restart X-Plane. Identical numerical inputs use identical calculations; form
strings are normalized at the shared lookup boundary.

For an assumed temperature below the first captured FLEX point, the lookup uses
TOGA at actual OAT as the no-reduction endpoint and interpolates to the first
captured FLEX value. This supplies each 1C step between actual OAT and FLEX 40
without extending the curve beyond measured endpoints. A missing thrust lookup
prints `XXX`, never a numerical zero.
# CCI / ToLiss cargo loading

### Compact loading controls and ZFW CG

The main panel keeps editable loading values, +/-1 passenger and +/-100 lb
cargo/fuel buttons, primary workflow and runway/TPS controls. Advanced opens
scenarios, condition overrides, ZFW override and Read Sim. Adjustments do not
load the aircraft; press Load Aircraft when ready. Fuel edits enable override.

TPS ZFW CG uses live calculated CG, then verified FMS/EFB state, then a CCI
ZFW-basis fallback. A CCI value is marked `CCI` in the loading field/status;
it is not treated as measured CG for direct MCDU upload. A32F closeout numeric
values use one aligned column. Activate at full start and regenerate output.

### Direct MCDU upload and practical tolerance

INIT ZFW/fuel readbacks allow +/-200 lb, including float rounding; CG uses its
own 0.1 percentage-point tolerance. When live calculated ZFW CG is available,
or you explicitly enter the loaded aircraft's EFB ZFW CG in the ZFW CG field,
Generate Closeout writes ZFW/ZFWCG/fuel directly without opening FUEL PRED or
touching the scratchpad. With ZFW CG unknown, the guarded FUEL PRED workaround
is still required. Never enter GW CG in the ZFW CG field. Activate at full start.

### ACARS TPS printer layout

A32F ACARS TPS now uses the narrow AOM 1p.3.7 example (page 1p-28), not the wide
CCI WBD grid. Fuel is a separate block; runway thrust/V-speeds and AT/MTOW are
separate tables. N1/EPR still follows the aircraft engine. Other fleets and
CCI layout are unchanged. Activate on a full simulator start and regenerate
the TPS; existing output files are not overwritten by installation.

INIT ZFW and BlockFuel datarefs require **kilograms**, not the MCDU's scaled
keyboard/display values. The loader writes kg; status messages may show tonnes
and CCI loading values remain pounds. Earlier references below to uploading
tonnes are superseded. After the kg correction, activate at a full simulator
start and verify INIT B masses before relying on FUEL PRED-derived ZFW CG.
Bad entries from an earlier running version are not repaired automatically.

Requested/applied cargo may differ by up to 200 lb inclusive before loading
is rejected. The plugin reports actual applied mass; this does not add cargo
or force the displayed ZFW. Changes activate at the next full simulator start.

### Pounds-only loading correction

CCI and this installation use pounds throughout. The loader explicitly writes
cargo controls in lb and does not override that from an ISCS preference enum.
The former metric checkbox has been removed; keep ToLiss in imperial mode.
Fuel writes and applied-mass reads retain the kg conversions their interfaces
require. On failure the error includes requested/applied pound values.
After this correction, use a full X-Plane exit/start rather than repeated
XPPython reloads (reported to crash this installation). No live reload is run
by the installer. Earlier metric-checkbox instructions below are superseded.

### Automatic FUEL PRED CG backfill

Reload XPPython, Fetch OFP, Load Aircraft, then Generate Closeout. Clear MCDU1's
scratchpad first and leave MCDU1 untouched while the entry runs. The plugin
uploads applied ZFW/current fuel, opens FUEL PRED, enters actual GW CG in GW/CG,
and waits for ToLiss's derived ZFWCG readback before writing the closeout.
It will not clear existing text or blindly press an assumed line-select key.
On failure, verify MCDU1 manually: ZFW/fuel may already have been uploaded and
partially typed scratchpad text is left visible. Live testing is still required.
This supersedes the manual ZFW-CG fallback for normal ToLiss closeouts; it does
not add initial CCI target-CG redistribution or change the variation sequence.

Closeout now uploads applied ZFW and current fuel to MCDU INIT, in tonnes,
even when the calculated ZFW-CG API is absent. It leaves ZFWCG unchanged in
that case and reports it; an explicit EFB ZFW CG entry is still supported.
This does not yet implement initial CCI CG targeting or a GW-CG backfill UI
operation. The specific writable/UI entry must be confirmed first.

ToLiss cargo knobs follow the selected imperial/metric units; they are not
always kg. Leave "ToLiss bins in kg" unchecked when using pounds, as in the
current A321. Check it for metric mode when the unit API is unavailable.
The loader verifies actual payload mass and refuses to report success on a
unit mismatch. Fuel uses its separate kg interface. GW CG and ZFW CG are
distinct: if the calculated ZFW-CG API is unavailable in non-Pro ToLiss,
enter the EFB's ZFW CG into the separate field after loading. Do not enter
GW CG or the CCI synthetic target there. Fetch/load clears stale ZFW CG.

A32F WBD bins now preserve exact OFP cargo pounds and are stable per flight.
For A321/A21N, NAC Closeout receives matching planned bins plus a separate,
automatic last-minute actual load from CCI. Re-fetching does not reroll it.
After this update, Sync CCI to regenerate the WBD, reload XPPython, and fetch
the same OFP before Load Aircraft. Compare the WBD AS LDED column (not CMPT
MAX) against the packet's planned bins; the small actual variation is separate.
Aircraft-loaded messages and ZFW diagnostics use pounds. No cargo is added to
hide a passenger-weight or empty-weight mismatch. Fuel override stays enabled
until explicitly disabled, including across OFP fetch and Read Aircraft.


CCI flight cards always show the flight’s scheduled departure/arrival in the small time label, falling back to the published pairing time when no flight schedule exists. The larger time follows actuals/projections and estimates; the small schedule stays visible on time and is struck through when the displayed time differs.


### MD80 master TPS / aircraft loading (2026-10-19)
CCI generates a stable TOW CG within the configured 8–19 percent band and a matched forward/aft passenger split plus four cargo-zone instructions. TPS, WBD and the authenticated aircraft packet use one canonical master plan. This model is specific to the inspected Rotate MD80 XP11, not a universal MD80 balance model. Airbus retains ZFW CG.
Existing MD80 releases must be regenerated with Sync, then INIT in WebACARS; no new target is attached to an old TPS PDF. The native plugin must be reloaded to consume schema 3. Loading remains explicit and is complete only after applied masses and CG agree with the master target within 0.1 percentage point. If the master plan is absent or cannot be reproduced, loading fails rather than replacing the target.

### MD-11 TPS balance and reference speeds

Regenerate the TPS release to see TOW CG and VFR, VSR, and VCL under THRUST /
V-SPEED. TOW CG is the planned TOW MAC from the same LOADPLAN in percent MAC.
CCI prints one VFR entry per flap setting, such as `VFR/15`. It adds 10 knots
to the highest V2 among usable runway rows for that setting. The MD-11 schedule
interpolates VSR and VCL at planned takeoff weights from 145 to 290 metric tonnes.
Outside that range, both fields show `XXX`.
See [KLM MD-11 FCOM Volume 4, section 4.2.2](https://www.scribd.com/document/756432113/Md11-Flight-Crew-Operating-Manual-Vol-4-Rev-55-Klm).

### Pairing text and actual flight events
Pairings can be imported from a text file or pasted PBS export on Home → Flight planning → Import or restore trip. Import replaces the list; Restore adds a trip. Unrecognized text is rejected without replacing existing trips.
HI117 accepts dated Zulu OUT, OFF, ON and IN events. OUT/IN continue to drive completed block time and pairing MOT/turn calculations; OFF/ON identify airborne and landed status. Enter the UTC date for each event across midnight. A SimBrief import links to matching imported pairings for MOT; standalone OFPs do not establish duty history. NACCloseout packet scanning is not yet connected pending confirmation of its return format.

Double-click `upload_pairings.command` and sign in with a CCI admin account. Once CCI supports workbook sync, this uploads the root `NAC SMART ROUTES.xlsx` and replaces the latest pairing packs from `data/PBS` in a single operation. Regenerate/export packs from that workbook before uploading when the assignments change.

### Pairing schedule source

The in-app builder preserves published departure and arrival clocks from the saved “Smart Routes” tab in `NAC SMART ROUTES.xlsx`. This root file is the only authoritative workbook for Network, pairing generation and disruption recovery. Edit and save it in place; do not maintain a second copy under `data/`. Fleet and pairing deployment launchers both run a preflight that rejects a missing/stale root workbook or a duplicate `data/NAC SMART ROUTES.xlsx`. When reusing an older deployment package, explicitly copy the current root workbook before the preflight and upload. Legacy CSV exports are not runtime workbook substitutes. Block is retained separately for flight-time limits and credit; it no longer reconstructs arrival. Save the master workbook after Smart Routes calculates timezone corrections. The app reads saved values directly and does not calculate Excel formulas; missing saved schedule times are rejected. Numbered workbook flights with departure, arrival and block all blank are planning entries and excluded from pairing/recovery choices. Partially populated or invalid saved times still fail validation. Replace the workbook to refresh the schedule; its file version invalidates route caches. The deployment launcher includes the workbook and reader. This correction affects future generation only; existing imported PBS sequences are not rewritten.

WebACARS identity: the established CCI account link supplies the verified EMP/SimBrief identity internally. Preflight requires FROM, TO and FLT NUM to match the current leg. EMP ID is entered on Crew/FFD to accept the release; no SimBrief ID field is shown. Older unbound browser grants are upgraded from their existing CCI owner; a missing or unverifiable CCI profile identity blocks the link.

The in-app PDF viewer supports two-finger pinch zoom on the document, without scaling the surrounding interface. Pinch inward to return to fit width; zoom reaches four times fit width. Scroll to pan enlarged pages. There are no manual zoom controls. Existing page images stretch during the gesture, and visible pages render sharply after release. Each document opens at fit width. Trackpad pinch is supported when the browser emits Ctrl+wheel events.

PDF pinch handling covers the whole viewer, including the unsigned-flight banner and toolbar. Two-finger gestures that begin on or cross those elements resize only PDF pages; single-finger scrolling remains available.

FFD from WebACARS flows ACARS → CCI. Explicit ACARS SEND FFD updates the flight FFD flag and signer/time after flight, EMP and release validation. CCI signatures do not sign ACARS; its crew page separately shows the CCI receipt and packet details. Existing signatures are not backfilled or reclassified.

Aircraft OOOI events now populate CCI actual times and flight status. OUT/IN together populate HI117 completed block totals. The open flight display checks for updates every 10 seconds while visible; HI117 refreshes when its form has no unsaved edits. Actual OUT/IN clocks use the corresponding station timezone. Existing aircraft-only events are not backfilled by this change.

CCI polls FFD signer/time with actual times every 10 seconds and refreshes the FFD row and open-document export permission after an incoming signature. CFM56-5 names accept common punctuation/short forms. TPS retains exact supported variants; missing CFM56-5 variants use the same aircraft’s reference CFM table (A319 5B7, A320 5B4, A321 5B3), with starred approximate N1 values and a substitute-table note. This does not substitute IAE, LEAP, PW or other aircraft tables, or bypass an exact table’s measured envelope. Saved TPS documents require regeneration for this change.

### Published schedule and dispatch estimates

Departure delays and SimBrief departure overrides keep the original published departure/arrival clocks internally. SimBrief refreshes populate operational estimates; they do not replace sched_out/sched_in or pairing baselines. The SimBrief dispatch form prefills the latest delayed estimate and sends the selected local departure converted to Zulu. Confirming a redispatch date change acknowledges it without replacing published clocks. Before FFD, the provisional report/MOT may follow the revised first departure; after FFD the recorded duty start remains fixed. Existing saved data is normalized on the next import/merge; this release performs no historical data migration.


### Aircraft packet takeoff performance

Regenerate a release to populate `takeoff_performance` in the existing authenticated
 aircraft JSON packet. Older cached releases return `null` until regenerated.
The object is stored with the release, rather than calculated again when polled.
It includes `schema_version`, flight identity/date, release token (`release_id`),
revision, generation time, and units.

- `runways`: final TPS rows with numeric `speeds.v1/vr/v2` (knots), validity,
  invalid reason, flaps, thrust, assumed temperature, maximum-weight display,
  and all original display values under `tps_values`. Repeated runway identifiers
  represent separate configurations/intersections; preserve their identifiers.
- `calculated`: available TPS calculation inputs/results, runway metadata,
  all candidate configuration rows before Airbus flap selection, trim/CG,
  supplementary speeds, thrust values, conditions, weights, airport/engine-out
  altitudes, and restriction flags. Display strings retain their printed units
  and suffixes (for example weights in thousands of pounds); consult the field
  names and TPS text rather than treating every field as pounds.
- `simbrief.takeoff`: complete original `tlr/takeoff` subtree, including original
  SimBrief speeds. `simbrief.takeoff_performance` preserves that source subtree
  if supplied. XML element names become JSON keys; runway/configuration entries
  are arrays and original leaf values remain strings (empty values are null).
- `tps_text`: full generated TPS text, including additional analysis/advisories.

Calculated final speeds and original SimBrief speeds are separate: consumers
must not silently substitute one for the other. Missing speeds are null, never
zero. Availability depends on the aircraft/source; fields are not invented.
Shared Masterlog/FOS/Hawaiian and JetPlan TPS writers export their own results.
Advisory-only/error returns without completed TPS data leave the object null.


Open a flight and open **Preflight Docs > All Commands**, then select
**Generate / Regenerate Release**. This opens the release screen and reads the cached
release; **Regenerate Release & TPS** appears when one exists. Opening the
screen reads the saved release and shows the route, scheduled and estimated
times, and planned zero-fuel, takeoff, and landing weights. It uses the current
SimBrief route and weights when the flight and departure date match.

To replace a runway row, paste one complete SimBrief calculator result into
**Dispatch TPS Override** and generate the release. Paste a result in thousands
of pounds for a runway already printed on the TPS. The parser accepts
`MESSAGES: NONE` and the recognized bleeds-off and improved-climb messages.
For a 737-800 SFP override at full 26K thrust, PTOW within 2,000 lb
of the effective MTOW selects 27K bump and displays `MAX-IMP`.
The parser accepts compact or aligned columns, tabs, optional label separators,
and common stop-margin and selected-temperature labels. Stop margin and VREF40
can be omitted. Stop margin accepts comma-separated feet and an optional FT or FEET suffix. For 757/767 EPR profiles, an explicit pasted EPR takes precedence over the table lookup.
PACKET identifies the imported scenario as the active configuration for
that runway. When the release landing-weight limit plus planned enroute burn
is lower than the calculator's runway limit, TPS displays the lower MTOW
with an `L` suffix when planned landing weight is within twice the ATOW allowance of MLW. PACKET retains the effective landing cap. For the 737, TPS and PACKET derive N1 from the pasted rating,
selected temperature, weather and bleeds using the simulator tables. With a
737 override, the selected thrust rating applies across the TPS. For each
runway that used a different rating, CCI finds the closest available N1 at
or above its original value and displays the corresponding assumed
temperature. A runway that cannot reach its target at the selected rating
shows `RQST NEW TPS`.
The 737 override caps the displayed ATOW at the lowest usable full-length
runway limit that still supports the planned and pasted takeoff weights.
The calculation applies to that generation.
Clear the box and select **Regenerate Release & TPS** to restore the normal
calculation. Formats that use the shared TPS renderer support the override.
On another device signed into the same CCI account, open the flight and
select **Preflight Docs > Saved Release > Open** to view the release on file.


### DECS Packet

An undated pairing/disruption flight takes its departure date from the configured SimBrief account when opened, only when flight number and route match the OFP. The date is saved on that owned flight without changing schedule clocks, pairing assignment or signatures. An existing departure date is retained. SimBrief failures are briefly throttled; a different flight on the account cannot date this one.

If a matching SimBrief date is unavailable, the owner-only DECS viewer still displays the flight with an explicit missing-date/Sync notice instead of a server error. It does not fabricate a date or expose dated takeoff/acceptance identity for that preview. Aircraft connection creation and device exchange retain their dated-flight validation.

Open a flight → **Preflight Docs → All Commands → DECS Packet → View**.
The DECS Packet is the shared CCI ↔ WebACARS flight packet. Its page shows
CCI release generation time/revision, the last aircraft update received,
release acceptance, takeoff-data availability, aircraft state, report count,
and received OOOI events. **Refresh Packet** reads the current shared state;
**Full packet JSON** expands the payload and **Download DECS Packet JSON**
exports it, including the packet's embedded documents.

The owner-only, signed-in endpoint is `GET /fos/<leg_id>/decs-packet`;
append `?download=1` for an attachment. It uses the same serializer as the
existing aircraft exchange (`documents=1`), without creating device connections
or exposing device authentication credentials. Existing WebACARS writes remain
on the existing authenticated exchange endpoint. `sync.cciReleaseGeneratedAt`
and `sync.lastAircraftUpdateAt` identify recorded generation/update events;
they do not imply a successful current device connection or record polling.
Missing release/takeoff data is shown explicitly. This viewer does not generate
a release or edit shared state. Refresh is manual.


DECS Packet takeoff contract (2026-10-28): the public field is `takeoffData`,
with `schemaVersion`, `source`, `flight`, `releaseId`, numeric `revision`,
`generatedAt`, `aircraftType`, `weightUnit: "LB"`, `performanceWeight`, and
`runways`. Each runway has `runway`, nullable `intersection`, `condition`,
`valid`, `invalidReason`, and `configurations`. Configurations expose `id`,
`thrustMode`, numeric `v1/vr/v2`, string `flaps`, `ths.direction/degrees`,
`flexTempC` and the three `*AltitudeFtMsl` fields. The generator's AFE heights
are added to known runway elevation before export; unknown values are null.
`simbriefSpeeds` retains original speeds per configuration and `simbriefRunways`
retains source-only runway speeds. The `calculated` and original `simbrief` sections remain available. The
accidental full-release text in `calculated.atis_text` is omitted. Existing cached takeoff exports are converted on read, so previously
populated packets do not require regeneration for this format change. The full
DECS Packet still includes the existing shared loading, release, aircraft,
acceptance, events, reports and document sections.


DECS Packet XML (2026-10-28): the viewer and default
`GET /fos/<leg_id>/decs-packet?download=1` export readable UTF-8 XML rooted
at `DECSPacket`. Runway/configuration arrays contain `runway`/`configuration`
elements; missing values use `nil="true"`. Calculations remain included.
Document fields expose availability rather than embedded PDF/Base64 or TPS
text. Use the existing document viewer for documents. `?format=json` retains
an explicit JSON export; the existing WebACARS JSON exchange is unchanged.
`?format=viewer` provides the summary data and XML from one packet snapshot.


Issued DECS releases are retained when actual OUT/IN timing projections update
an operated/completed flight. Those projections do not invalidate the issued
release or its takeoff data. Before OUT, planned timing changes retain the
existing cache invalidation behavior. If a previous version already removed
an issued release, regenerate it against the matching SimBrief flight.

FI uses the OFP planned airborne/block/taxi times and planned landing fuel. Actual clocks and durations require recorded timezone-aware OOOI events; missing actuals remain dashes. Door-open and PREOFF values remain unavailable. Passenger totals are labeled as planned.

FlightKeys chart/NOTAM pages use A4 landscape. Chart labels identify chart kind, flight, route, departure date, tail and OFP issue time; map imagery is supplied by SimBrief. NOTAM running labels identify flight and document time, with section page totals. Long notices continue without losing their remaining text. The navlog renders XML fields directly into fixed columns, wraps full fix names and counts all continuation pages. Existing PDFs require Sync to receive these changes.

Every FlightKeys navlog fix uses exactly two rows. Step descent/climb labels split into BOTTOM OF / STEP DESCENT and TOP OF / STEP CLIMB. Navaid names remain above their identifiers; only the name font shrinks when needed to fit the first row. Numeric-column sizes and values are unchanged.

Disruption repairs retain OOOI and FFD records for the unchanged original flight prefix. Opening or regenerating a retained flight reuses its record; MOT uses recorded block time and the original duty start. Replacement flights do not inherit those events. Existing starred repairs resolve retained records on read without a database migration.

To correct OOOI, open Flight time from the MOT display. Each OUT/OFF/ON/IN event has a native date and time picker (including Apple pickers on Safari). Values are explicitly UTC. Every date remains under manual control; saving replaces recorded events and recalculates flight time.

In View scorecard, use Flight to correct to select any saved flight by UTC date, flight number, route, sequence and duty day. OOOI save/clear applies only to that selection; the current Overview flight stays unchanged. Unsaved pairing legs must first be opened/generated as a flight.

The scorecard compares completed duty days against recorded final IN, not today’s clock. A past deadline without final IN is labelled as missing data, not a confirmed exceedance. Flight-time warnings distinguish projected from recorded totals; the daily explanation shows recorded plus planned minutes and the configured limit. Planned durations use paired estimate clocks or paired schedule clocks, never mixed sources.

MOT remains a time display. Unflown pairing legs use their published H.MM block duration, then dispatch flight_time when no pairing duration exists, then paired-clock fallback. Actual completed OUT–IN duration remains authoritative. Ground time affects the MOT countdown only, not daily flight block totals.

Turn projections derive uncompleted arrival from departure plus dispatch block duration (published block fallback), converted between station timezones. Stale arrival estimates are not carried forward as extra delay. Recorded IN remains authoritative.


### Release editor XML catalog

`docs/release_xml_catalog.json` inventories the supplied ETOPS release: all 42 top-level sections and 1,112 unique element paths, organized into 13 proposed editor tabs. Each node records its exact XML path, suggested label, child paths, attribute names, observed counts, empty state and repeated-record context. Source values and personal identifiers are not exported. This is an observed structural catalog, not a verified vendor schema or a working editor.

To inventory another local release, run `python3 scripts/catalog_release_xml.py /absolute/path/to/release.xml /tmp/release_xml_catalog.json`. Compare the result before replacing the project catalog; back up the existing catalog first. Empty sections, units, coded meanings and fields absent from this sample still need confirmation. Preserve XML text and record order; numeric-looking identifiers must retain leading zeros. Embedded HTML/JSON remains opaque. ETOPS fields also appear under general, fuel, times, ATC and weather; the ETOPS tab currently groups the dedicated ETOPS subtree only. No runtime or PDF generation behavior has changed.


Catalog version 2 adds proposed meanings, semantic types, source units, display format choices and editor binding controls through `scripts/release_field_definitions.py`. Definitions distinguish inspected renderer usage (`supported_by_inspected_code`), suggested meanings (`proposed`), observed containers, and unresolved fields (`needs_confirmation`). These statuses do not certify vendor semantics. All source values remain read-only; controls configure layout and formatting. Durations must not wrap at 24 hours; timestamps default to UTC; missing/invalid values must not become zero. Release mass units depend on `params/units` and require validation before conversion. HTML remains escaped. Related ETOPS paths outside the ETOPS subtree are listed in editor defaults. Formatting controls are specifications only, not implemented UI or formatters.

Validate metadata contracts with `python3 -m unittest discover -s tests -p test_release_xml_catalog.py`. Additional samples and semantic review are required for unresolved codes, sentinel values and empty branches.


### Standalone Release Studio

Open `release-builder/index.html` directly in a browser to build a custom release layout outside CCI. The builder includes field search, starter flight/fuel/navlog/ETOPS sections, editable labels and display formats, record-aware XML previews, section/field ordering, page-break controls, undo/redo, local draft storage and JSON layout import/export. Load XML through the local file picker; XML stays in memory and is excluded from saved drafts. Browser printing produces a draft PDF. See `release-builder/README.md` for instructions, supported limits and validation. This is a standalone prototype; production release generation and CCI are unchanged.


Release Studio now includes **FLIGHTKEYS (AA)**, **JetPlan**, **FOS** and **Hawaiian** editable template adaptations. Select a format and choose **Use template**; Undo restores the previous layout. Templates also exist as portable JSON files under `release-builder/templates/`. Record tables and text-size settings survive save/export/import. These convert XML-backed content and main section order, with approximate styling; legacy calculations, maps, DECS and generated performance attachments are not reproduced. See the standalone README for regeneration and limitations.


Release Studio page composition now supports side-by-side sections, two/three-column field grids and compact inline rows. Existing templates use compact headers, summary blocks and navlog tables. Refresh and reapply a template to see the updated composition; saved drafts are preserved. Fit page and Focus preview keep the Letter canvas usable in narrow windows. Explicit page breaks create separate page groups; long-content overflow pagination still depends on browser printing.


Release Studio now defaults to **Original formats**, using the existing Python format composers and PDF renderers for faithful typography, fixed-width layouts and pagination. Launch `release-builder/Open Release Studio.command` (or `.venv/bin/python release-builder/serve.py`), then use the local address it prints. Load XML, generate the actual PDF, add reusable literal text changes, or edit formatted source for the current flight. Original-template export retains format/replacement rules and excludes XML/source values. The older grid editor is explicitly **Custom layout experiments**. The helper runs only on this computer and does not launch CCI; outbound worker network requests are disabled. Offline maps and full packet-level inserts/separate W&B files are excluded. See the builder README for details.


### Cardinal release format

In CCI, **Follow the operator** selects the Cardinal release for CRD flights.
You can also choose **Settings → Release Format → Cardinal** explicitly.
Regenerate a saved release to apply the format. Cardinal defaults to the
takeoff and landing report (TLR),
which is included in the release and available separately when source
performance is present. An explicit TPS selection uses the shared
FlightKeys performance sheet as the W&B companion.

The A4 packet follows the Delta reference's fixed-width section order and
uses the same OFP data tags as FlightKeys (AA). The release and TLR embed
the bundled DotMatrix Regular font for selectable, printer-style text. The packet contains the release and
captain acknowledgements, fuel plan, dispatcher and oceanic briefing,
navigation log, winds, NOTAMs, discrepancy report, weather, crew list and
performance. The chart appendix uses the OFP's individual chart images.
The packet uses blank running margins and contains no SimBrief logo, page
header or footer. Section bookmarks also let CCI offer weather and NOTAMs
as separate documents.

The flight retains its own airline and aircraft identity. Fields absent
from the source, such as dispatcher contacts, crew IDs, or a maintenance
status, stay blank or are marked as unavailable. The navlog puts ICAO
airline position reports on the first cruise fix at or after each hour of
elapsed time from takeoff. When takeoff to top of descent is under an hour,
it places one report at the cruise fix closest to halfway. If the OFP lacks
a timed top-of-descent marker, the last timed cruise fix bounds the
schedule. Pagination follows the
amount of source data. Run `.venv/bin/python -m unittest discover -s tests -p test_delta_format.py`
for a local check.

### North Jet release format

**North Jet** is a main release format alongside FLIGHTKEYS (AA), FOS, JetPlan and Hawaiian. Select it in the normal release-format setting and regenerate the release. No Release Studio is required. The `northjet` key loads `MASTERLOG_NorthJet.py` through `release_engine`, using the usual SimBrief fetch/XML override and `*-RLS.pdf` / `*-WB.pdf` output convention. Its automatic companion choice is TLR. The two-page Takeoff & Landing Report is included in the release and returned as the separate companion document. Explicit TPS selection retains the source weight-detail companion. Existing operator defaults remain unchanged.

For a local test from the project root:

```sh
.venv/bin/python MASTERLOG_NorthJet.py --xml tests/fixtures/northjet.xml --output /private/tmp/northjet-test
.venv/bin/python -m unittest discover -s tests -p test_northjet_generator.py
```

The fixture is synthetic. The renderer includes the supplied North Jet SVG inline, avoiding a Release Studio or separate logo-file dependency. The main packet contains the North Jet summary, crew/payload, weights, loading/fuel detail, flight plan/navlog and source briefing. North Jet renders portrait weather/NOTAM pages using its own Helvetica layout. Shared FOS helpers supply forecast winds and applicable ETOPS/NAT/chart sections. It does not run the airline-only performance/load-table generator for private jets. No aircraft performance or CG calculations are implemented; missing source values remain absent. The optional `northjet` XML branch accepts operator, FBO, passenger-category, CG and loading-station values, as shown in the fixture; those values require a validated source. Normal output has no forced local-preview banner. No NetJets airworthiness or PIC-acceptance claims are copied.

Verified locally through `release_engine.generate_release_pdfs`, including RLS/WB outputs, format discovery, source weather, missing-value behavior and fetch restoration on failure. Synthetic sample output: `output/pdf/North-Jet-RLS.pdf` and `output/pdf/North-Jet-WB.pdf`. No deployment or live account selection has been performed.


North Jet has a dedicated **NAVIGATION LOG** page immediately after the flight-plan cover (page 4 for the supplied KBNA–KCXO example). Multi-line fixed-width waypoint entries include coordinates, frequency/FIR, airway, wind, TAS/GS, magnetic/true course, magnetic heading, flight level, temperature/deviation, shear, leg and cumulative time, MORA, fuel burn and remaining fuel. Source legs determine remaining distance; the source ETE and cumulative times determine remaining time. Times display as HH:MM, MORA as feet. Actual-entry fields stay blank. Long logs continue with repeating column headers. The source ATC flight-plan message follows the log.

Weather/NOTAM pages use the supplied NetJets reference's portrait sans-serif organization with repeating flight/section headers, station METAR/TAF/ATIS and RUNWAY/NAV/MISC notice groups. Category grouping is a display heuristic, not operational prioritization. Every station NOTAM and top-level notamdrec is retained (including overlapping source records); no relevance or validity filter is applied. Notice bodies prefer the source report/text, with raw text as fallback. Source effective/expiry fields are displayed in compact dates; schedules and estimated-expiry flags are retained. Source SIGMETs are also preserved. Supplied XML currency and aircraft data remain the user's planning inputs.


North Jet TLR initial rollout: XML `tlr/takeoff` and `tlr/landing` supply conditions, runway results, speeds and landing distances. The initial two-page report shows all runway speed/weight results, selected departure-runway distances and dry/wet landing results. No AFM-derived N1, engine substitutions or new performance calculations are used. Blank source fields remain dashes. The same `release_engine` response slot carries the selected `-TLR.pdf` companion to CCI's existing TLR document viewer. Select **North Jet** and **Follow the operator** for the report type (or explicitly **TLR**), then Sync/regenerate existing cached documents.


After the initial cci-northjet-tlr-2026.10.30.1 deployment passed, the local North Jet renderer was expanded with complete source-data appendices. `save_tlr_pdf(..., include_all_data=True)` retains every direct conditions, runway and dry/wet landing-result field from the XML, including empty values, vendor fields and undecoded source codes. The supplied flight contains 363 such fields; all are represented in the local 15-page report. `include_all_data=False` produces the initial summary report. AFM engine applicability is not assumed and no AFM N1 is injected. This expanded renderer/report is local-only; the immutable staged two-page renderer remains the deployed version. Review output/pdf/North-Jet-KBNA-KCXO-177-TLR-full-data.pdf before a later deployment.


### Phenom manual-derived performance (local simulator implementation)

The supplied AFM-2664 performance extract is integrated through phenom300_afm.py and phenom300_afm_tables.json. PW535E tables are applied to PW535E1 solely under the user's stated simulator applicability assumption; manufacturer equivalence is not established. Unknown engine strings are not enriched. Existing XML thrust values are preserved; missing N1 is filled from the static TO/0-KIAS AFM table using linear interpolation and the standard pressure-altitude approximation. Source XML is not mutated.

The dedicated Phenom TLR adds a separate AFM baseline page with seven temperatures, takeoff distance, N1, V1/VR/V2/VFS and tabulated limiting weight, displayed in lb/ft. Takeoff assumptions: dry, zero wind/slope, ATR OFF, no clearway/stopway or obstacles. The separate landing result is dry, zero-wind and unfactored; no wet correction, regulatory factor, climb/structural/shaded-cell clearance, VREF overspeed or drag adjustment is performed. It does not replace the XML's wet landing result. This is a simulator reference, not an AFM-complete operational calculator. No extrapolation through missing cells or outside numeric envelopes. Takeoff interpolation rejects corners above the tabulated limiting weight.

Data importer: `pdftotext -layout INPUT.pdf /private/tmp/phenom-afm.txt`, then `.venv/bin/python scripts/import_phenom_afm.py /private/tmp/phenom-afm.txt phenom300_afm_tables.json`. Back up existing outputs before regeneration. It imports 396 N1 cells, 56 takeoff grids and 3,136 landing cells with source PDF-page provenance. Numeric transcription is automated; printed examples and selected pages were verified, not every cell independently audited. The manual PDF remains local and is not distributed. Any future deployment must include the JSON dataset alongside the Python module. Current CCI deployment is unchanged; review output/pdf/North-Jet-Phenom-manual-performance.pdf.


The current local Phenom performance report uses the reference takeoff headings Temp / TOW / T/O Dist / T/O N1% / V1 / VR / V2 / VREF / VAPP / Comment, with a Target row and the seven manual-derived temperatures. Runway identity is in the condition block. Manual zero-wind/slope/ATR-OFF baseline distances are explicitly distinguished from runway-adjusted XML results and XML MATOW. Landing uses Temp / Weight / Planned Rnwy Req. / VREF / VAPP / Comment, with dry/wet XML results and the manual dry unfactored baseline below. Normal report is two pages; no extra raw-field appendix or separate baseline page is added. Review output/pdf/North-Jet-Phenom-performance-report.pdf. Local-only, not deployed.


Phenom performance rows are now actual ReportLab tables with shared column widths, wrapped heading/comment cells, horizontal rules and a shaded Target row. Takeoff retains V1 / VR / V2 / VREF / VAPP / Comment, with VFS in Comment; unavailable takeoff VREF/VAPP cells stay empty. Landing uses the same cell/table system. Review output/pdf/North-Jet-Phenom-performance-table.pdf.


Phenom performance tables now display full cell borders: outer box, vertical column divisions and horizontal row divisions, including boxed header cells. Shaded Target rows and shared column geometry remain. Review output/pdf/North-Jet-Phenom-structured-performance.pdf.


The Phenom navlog now shows each fix's source `ind_airspeed` under IAS KT, alongside MORA and cumulative time. The flight-plan page shows the source climb, cruise and descent profile strings. Missing IAS/profiles remain dashes. These are supplied flight-plan values, not recomputed simulator readings. The Aerobask selectable CG target defaults to 25.0% MAC unless northjet/cg supplies a value. This is a selected simulator loading target; measured loading CG and envelope limits require aircraft-specific data.


Phenom W&B detail shows available passenger aggregate (source payload minus baggage/cargo, only when nonnegative), baggage/cargo and payload totals in the weight column. Empty/non-variable weights remain absent when only operating empty weight is supplied. The duplicate empty/non-variable rows under PAYLOAD were replaced with available aggregate weights; missing station assignments do not imply missing aggregate payload. Weight units and bottom-summary headings are spaced separately from data rows.


### Clean North Jet release rollout — 2026-10-31

The Phenom navlog uses explicit table cells for FIX/coordinates/MORA, airway/frequency/FIR, FL, IAS, TAS, GS, wind, magnetic heading, leg distance, leg/cumulative time, EFOB, ETA and actual-entry spaces. No concatenated fixed-width numeric token stream is used. Source fix identifiers/coordinates are preserved without truncation; headers repeat across pages. ETA uses scheduled OFF plus source cumulative time. Climb/cruise/descent profiles remain on the flight-plan page.

Selected Phenom CG defaults to 25.0% MAC for the Aerobask direct-CG workflow; an explicit northjet/cg value wins. It is a pilot-selectable simulator target, not a computed station/moment CG or a validated envelope midpoint. Forward/aft limits are not invented. The release uses the existing CG box without a simulator banner. Technical/source disclaimers are removed from product pages; short operational condition notes remain, including the distinction between AFM zero-wind/slope baseline results and supplied runway-specific results. Actual source AI OFF at 9 C remains identified because manual AI ON results above 5 C are unavailable.

Normal Phenom output includes the boxed performance tables and the manual-derived N1/baseline data. The manual's E1 applicability is the user's simulator assumption; operational corrections and missing fields are not manufactured. Regenerate cached PDFs after deployment to load this layout.

North Jet Phenom local layout now uses the project JetPlan fuel/time + PLAN/LIMIT ladder and two-line TIME/DIST/FUEL navigation log (IAS/TAS, Mach/GS, course/heading, altitude/OAT, wind/ISA, leg burn/remaining fuel and actual entry space). Generate through the normal North Jet XML CLI. The previous CCI deployment is archived locally under .backups/20261031T142313547088Z/. This layout revision has not been deployed.

The local JetPlan-style North Jet preview uses a compact 450-point navlog grid, reduced row padding and a closer fuel/weight ladder. IAS and all two-line navigation fields remain.

The compact North Jet fuel ladder now uses closer six-column positions; dashed rules separate complete two-line waypoint entries, including on continued navlog pages.

North Jet BOW/OEW: use weights/bow and weights/oew independently, falling back to the available value for either absent field. This is a display fallback, not a measured empty-weight breakdown. Takeoff comparison now includes 12 cases: flaps 1/2, forecast OAT/+5 C, planned TOW -1000/planned/+1000 lb; unavailable AFM-grid cases remain explicit. Source anti-ice selection remains in force. Landing uses NetJets temperature-row headers/structure; only the supplied target-temperature result is populated because the imported manual baseline lacks a temperature correction. VAPP remains blank without a supplied value. Local preview only.

## CCI FMC uplink packet

Newly generated releases cache `fmc_uplink` from the identity-checked OFP snapshot.
Both authenticated aircraft and DECS JSON/XML exports expose it as `fmcUplink`.
It includes flight/release identity, route text, runway identifiers, navlog fixes,
PERF INIT inputs (explicit feet and pounds), per-fix winds and source wind profiles.
`sourceProfiles` preserves SimBrief wind-data nesting as lists under source tag
names; consumers must interpret its levels and units before loading forecasts.
Missing numeric fields are null, missing wind profiles are null, and zero is never
used for absent coordinates. No EOSID is inferred from the normal route.
Older releases return null until regenerated; changed flight/date/release tokens
also suppress uplink data. No request-time SimBrief fetch occurs. Consumers must
validate the selected flight/revision and require pilot review/EXEC. This change
only adds packet data: deployment, release regeneration and MAX FMC loading
remain separate steps. No aircraft files or active flights are modified.

The five FMC targets are route, `flightNumber`, `performance` (PERF INIT),
`takeoffReference` (TAKEOFF REF) and `winds`. `takeoffReference` reuses the
release-validated CCI TPS `takeoffData`, including runway/configuration options.
A consumer must select the correct runway, intersection and flap/thrust option;
it must not automatically choose the first row or treat unavailable trim/CG as zero.
Optional uplink parsing failure does not prevent existing TPS release generation.


### 737 normal takeoff speed lookups

`b737_speed_policy.lookup_b737_normal_speeds(family, rating, weight_lbs,
pressure_altitude_ft, oat_c)` reads the supplied standard/SFP ODMs separately.
Use explicit family `STANDARD` or `SFP` and rating `TO`, `TO1`, or `TO2`.
Dry flaps 1 only; blank/shaded corners and out-of-range inputs return None.
The `10 & below` column applies at/below 10 C; published PA starts at zero.
This is an ambient-temperature ODM lookup, not an assumed-temperature table.

`lookup_b737_fppm_speeds(rating, weight_lbs, pressure_altitude_ft, oat_c,
slope_percent=0, headwind_kts=0, assumed_temp_c=None, configuration=1)`
reads the standard 737-800/CFM56-7B26 FPPM normal dry flaps 1 and 5 tables. It converts lb to 1000 kg,
interpolates base speeds and altitude/temperature corrections (PA -2000 to
10000 ft, subject to populated cells), applies slope/wind V1 corrections,
checks V1(MCG) at actual OAT, and caps V1 at VR. Missing cells or conditions
requiring further minimum-control adjustment return None. Assumed-temperature
corrections require an independently established valid assumed temperature.
Zero wind/slope are explicit defaults. No clearway/stopway credit, improved
climb, contaminated-runway or failed-system schedules are implemented.
No SFP/MAX applicability is inferred for the FPPM source.

Both lookups are exported through SPEEDOTHER and included by the NAC Closeout
staging script. Each result includes source page references and
`runway_performance_verified=False`. The current deployed policy is complete custom data first, otherwise the complete
SimBrief/TLR row. The former 10,000 lb/10% weight and 5 C temperature margins are
retired. `b737_takeoff_policy.resolve_b737_takeoff` accepts only a complete result
with matching flight/release/conditions/runway context, explicit units, verified
field/climb/obstacle/brake/tire/structural/landing limits, speed/minimum-control/
thrust checks and validated assumed temperature when used. Actual weight may be
exactly at a calculated limit; there is no arbitrary extra margin.

The CCI simulator TPS uses the normal schedule for supported dry standard B738
and NG-based B38M rows when a landing or structural weight cap governs. It uses
the row's existing flap setting, thrust rating and selected temperature, with
planned takeoff weight and runway conditions. PACKET takes the current speeds
from the same rendered TPS row. Runway-limited rows and rows without a supported
normal lookup retain the source speed triplet. This speed selection does not
complete the partial custom field/climb calculator or independently establish
runway limits or assumed temperature. Sync or regenerate cached CCI releases
after the updated backend is installed. WebACARS runs its local policy.

CCI's 737 calm-table rounding remains aligned with the local calculation.
Rating-specific field/climb charts are now captured for local engineering review, as described below; the deployed TPS does not yet use them as a complete performance approval.
The source schedules may differ by a knot; keep the selected source consistent.
Run `python3 -m unittest tests.test_b737_speed_policy` for focused checks.


### Independent 737 field/climb chart review (local development)

`b737_field_climb.analyze_b737_field_climb` evaluates the supplied FPPM's own
normal dry flaps 1 field/climb charts for TO, TO1 and TO2. It retains dense field
vectors, handles slope/wind transfer guides, line-up distance losses, shortest
TORA/TODA/ASDA, environmental boundaries and published bleed/anti-ice corrections.
Climb curves reduce 1,684 source points to 366, with maximum measured vertical
error below 50 kg; the returned climb limit subtracts 50 kg to cover that
simplification. Fields round downward to whole pounds. A retained chart-top
boundary is explicitly marked as a conservative lower bound, not extrapolated.
The caller must provide NOTAM-adjusted declared distances and actual conditions.

The API can apply separately supplied structural and MLW-plus-trip-burn caps.
It always returns `complete_takeoff_analysis=False`, lists unresolved limits,
and does not authorize assumed temperature or a common thrust rating. Obstacle,
brake-energy and tire-speed checks are not implemented. A pass covers only
field/climb and explicitly supplied caps. The dataset supports the standard
737-800/CFM56-7B26; use for the user's NG-based fake MAX is an explicit simulator
adaptation. No SFP or actual MAX applicability is inferred. Out-of-chart inputs
return unavailable rather than extrapolating or silently ignoring corrections.

Read-only saved-OFP comparison:

    python3 scripts/review_b737_takeoff.py /path/to/ofp.xml --runway 22R --ng-based-max

This uses actual OAT, not the old rating's SEL. It omits positive headwind credit
by default, retains tailwind and uses the FPPM 90-degree line-up allowances.
`--use-source-wind` uses the published wind; ambiguous anti-ice requires an
explicit `--anti-ice` choice. It never edits the OFP, aircraft, flight state or TPS.

Reproduce/cross-check the capture with the supplied manual (import refuses an
existing output; preserve a backup before replacing captured project data):

    .venv/bin/python scripts/import_b737_field_climb.py /path/to/manual.pdf /tmp/new-737-field-climb.json
    .venv/bin/python scripts/check_b737_field_climb_source.py /path/to/manual.pdf
    python3 -m unittest tests.test_b737_field_climb

The source audit checks the file hash, exact captured vectors, all dense climb
vertices and the printed worked-example arrows for each rating. All three field
examples agreed within 14 kg; this validates the chart-reading implementation
at those examples, not a complete certified performance model. The runtime API
is exported through SPEEDOTHER and included in the future shared-plugin staging
manifest. The partial analyzer does not authorize live TPS results or standardize thrust
ratings. Live selection falls back to SimBrief until a complete custom calculator
can satisfy the result contract.

### FlightAware gate suggestions

Run the AeroAPI lookup again to refresh saved suggestions. Mainline aircraft
(including the E190) use American Airlines mainline gate history. Recognized
regional types use American Eagle gate history. If the lookup has no eligible
gate at one end, that end's saved gate stays as entered. Route suggestions
use both mainline and Eagle flights.

The DECS Packet summary and its XML and JSON exports show the saved departure
and arrival gates. Reopen the packet after updating the gates.

### Midwestern release format

Select **Midwestern** under **Settings → Release Format**, then generate or sync the release. The first three sections use the Delta-style acknowledgement, captain copy, and fuel plan. The rest of the packet uses the shared FOS layout, including the companion weight and balance PDF. Midwestern defaults to TPS.

### 737-800 SFP takeoff thrust

The standard 737-800 ratings are 26K, 24K and 22K for TO, TO-1 and TO-2.
The TPS header follows the planned runway, and each runway uses its own rating
for the full or reduced N1 lookup at pressure altitude. A 737-800 whose aircraft
name includes SFP can use 27K BUMP at a MAX-SPCL airport, or when none of the
displayed standard runway configurations supports planned takeoff weight.
Bump always uses full thrust with no assumed temperature. The operator's
estimated credit is 1,000 lb on takeoff/climb limits, capped by structural and
landing limits. The airport-analysis estimates use the adjusted runway limits.
DECS takeoff configurations export BUMP mode, thrustRatingK, n1, bump,
assumedTempC and bumpWeightCreditLb. Regenerate cached TPS/DECS data after rollout.

The 27K full-thrust N1 grid uses the supplied CFM56-7B27B1 table on page 4-4
of the B737-900ER ODM dated 10 Sep 2013, applied to the SFP simulator bump.
It retains the published N1 values above 101.5 and interpolates packs-off
adjustments by pressure altitude. Below the published -1000 ft endpoint,
the lookup uses that endpoint. The 26/24/22K schedules remain simulator tables.

For the 737, the AOM defines ATOW as assumed takeoff weight, equal to PTOW
plus 2,000 lb for the assumed-temperature calculation. It is separate from
the runway MTOW. When every runway requires MAX/TOGA, the weight block shows
STD / N/A instead of a numeric ATOW. The packet's displayed atow_str is N/A.
This 737 rule supersedes the generic ATOW capping description above.
Bump runway limits retain the selected wind correction when wind is applied.

### DECS performance packet

The public takeoff packet groups each runway and intersection by surface.
Departure labels identify full length or the taxiway, with available takeoff
run in feet. Current TPS configurations include flap, thrust mode/rating,
N1 or EPR, assumed temperature, bump credit, V-speeds and maximum weight.
The scenario catalog includes dispatch runway solutions, dry/wet calm-wind
planned/heavier-weight brackets, alternate calculated flap configurations,
and airport-analysis weight estimates for temperature and bleed/APU states.
Unavailable solutions and known intersections without a calculation have
explicit status labels. Reference and weight-only estimates are labeled
separately from current TPS configurations. Units are explicit.

The exported packet omits the raw SimBrief dump, source-speed duplicates and
calculation-debug fields. Older cached releases receive the clean public format
immediately. Regenerate the TPS to populate newly captured scenario brackets,
airport-analysis estimates and intersection inventory. References do not become
current FMC configurations. Public takeoff revision binding remains required.

The performance packet's balance section exposes cgTarget with value,
PERCENT_MAC unit and explicit TOW/ZFW basis, plannedTakeoffCgPercentMac,
plannedZeroFuelCgPercentMac and takeoffTrim when available. WebACARS should
read takeoffData.balance.cgTarget for the CCI planning target and preserve
its stated basis. Configurations also include takeoffCgPercentMac.
The PACKET summary shows Planned takeoff CG in % MAC when available.
For a cached 737 takeoff export with no structured CG, the packet uses the
TOW CG printed in the TPS text stored with that release. Regenerate
older Airbus TPS caches to capture the displayed ZFW planning value where
the older cache contains only TOW CG.

For the MD-11, `takeoffData.balance.plannedTakeoffCgPercentMac` matches the
printed TOW CG. `takeoffData.supplementalSpeeds` contains VSR, VCL, and a
`vfrByFlap` list in knots. Each usable TPS configuration carries the
corresponding `vfr`, `vsr`, and `vcl`. Regenerate older TPS releases to
populate these packet fields. The MD-11 load target is
`takeoffData.balance.cgTarget` with basis `ZFW` and unit `PERCENT_MAC`.
Its value matches the same LOADPLAN's ZFW MAC and is also available as
`plannedZeroFuelCgPercentMac` in the balance object.
The paired loader reads the same target from `loadPacket.aim_cg`, where the
basis is `ZFW` and the unit is `percent_mac`.

### Wind and atmospheric uplinks

Regenerate the release to capture its weather snapshot. The authenticated
aircraft packet exposes fmcUplink.winds.waypointProfiles, with sequence, fix,
phase, coordinates, planned-altitude wind/OAT, ISA deviation, tropopause and
the source shear value. Each waypoint's levels array contains every supplied
altitude, true wind direction, speed in knots and temperature in Celsius.
alternateWaypointProfiles contains the alternate-route data and any supplied
levels. The existing winds.navlog fields remain available.

fmcUplink.atmosphere includes available airport METAR/TAF reports, elevations,
takeoff/landing performance wind/temperature/altimeter/surface conditions and
route-average atmospheric data. Performance-condition wind direction is labeled
SOURCE_UNSPECIFIED because the XML does not explicitly identify its reference.
The shear value is preserved with its source label because the XML supplies no
unit definition. Altimeters include their source value with INHG/HPA units.

Weather is bound to the released flight, departure date, release ID and revision.
Existing cached releases need regeneration for newly captured weather data.

For Boeing FMC uplinks, performance.reservesLbs is alternateFuelLbs plus
finalReserveFuelLbs. Contingency fuel is excluded. finalReserveFuelLbs
preserves the original release reserve component. Cached Boeing packets are
normalized on read using their aircraft identity, so refreshing a packet
updates the reserve value without regenerating the release.

## Correcting a mistaken FFD signature

Open the affected flight → Preflight Docs → FFD → Unsign, then confirm.
This clears that flight's FFD and current aircraft release acceptance, preserving
the eFlight Plan signature and signing audit history. The duty-day start is
recalculated from remaining FFD signatures, or cleared when none remain.
Reloaded release downloads require a new FFD signature.

### CCI Cabin Zone Report

After generating an Embraer E-Jet release, open **CZR — Cabin Zone Report**
from Flight Docs. CCI hides CZR on other aircraft, including the ERJ-145, even if
an older release cached the report. If an older release has no aircraft recorded,
regenerate it from the validated E-Jet OFP. CZR uses the OFP passenger total,
including children, with a planned equal allocation across forward, mid and aft
zones. Each zone's child count varies by flight and zone, up to 10% of its
passenger count rounded down, and is included in that total. Reopening the report
keeps the same counts.
These are planning allocations, not confirmed seat assignments. Embassy and
Cardinal operator logos appear at the top right; other operators show their name.
An eligible cached release without CZR requires regeneration. The report uses the
same viewing, saved-document and Fit for Duty export controls as WBD.
Filled report values use embedded Caveat handwriting in blue with a slight slant;
form labels remain printed for readability.
The cabin report preserves the supplied E170/175 form. Its ADULTS column excludes
children; ADULTS + CHILDREN equals total passengers. Missing infant inputs display dashes. Bag counts are simulated and stable per
flight; FWD/AFT weights follow the existing closeout split and ±3% variation
from SimBrief cargo, conserving the varied cargo total exactly. Missing cargo
inputs display dashes. Original form labels and layout are preserved.
Cabin reports print on half-letter paper (5.5 × 8.5 inches), with larger blue
handwritten entries. The supplied form is fitted proportionally without cropping.


E170/E175 TLR weights: use the requested TOW across the supplied PTOW and
PTOW PLUS rows; no extra 1,000 lb headroom is added. WebACARS accepts the
loaded high row (currently +2,000 lb) and requests updated data above it.

FMC packet recovery after a failed release snapshot requires regenerating the CCI release, then choosing **Refresh Packet** in DECS. The viewer shows **FMC uplink** status and the route when available. Deployment preflight includes the cabin font, original form and operator logos. Cabin document failures are isolated from FMC snapshot creation.

In Generate Pairing, select **Northern Air Cargo · B756** to build trips from the CARGO schedule. In the route map, use **OPR = CARGO** with **Airline = Amazon, DHL, or UPS** to view marketed cargo flights.

In the Pairing Library, use the trash button beside a row under **Saved Pairings** to remove its bookmark.

Tap a route line or select it under **Inspect route** to load both directions in Network Search. Open a flight and select **Find pairings for this flight** to find its exact leg in the available published pairing packs.


### HI117 flight log
HI117 renders directly in the normal MobileCCI page, without an iframe or separate scrolling window. Its colours follow Light / Dark / Auto appearance. The existing CrewLogSync-reference monthly flight list, with actual, scheduled and per-leg greater-of totals. Select a flight to edit dated UTC OOOI, PF/PM, crew, aircraft, gates and notes. Station-local dates and times appear alongside GMT. Missing actuals remain blank; actual block uses OUT/IN, air uses OFF/ON, and taxi uses the corresponding event pairs. FAR 117 limits and duty information remain available below the flight list. No separate companion app or LogTen export. Home, Settings and HI117 use shorter helper text; operational warnings and time/unit labels remain visible.

Release generation is available in All Commands as a compact blue rounded action bar. Open Saved Release remains there; Overview keeps Saved Docs and All Commands. Unsigned Fit for Duty is shown as a red rounded notice pinned above bottom navigation in All Commands and PDF viewing. Sign FFD to unlock downloads.

Non-Overview screens use the CrewLogSync-reference grouped cards, filled fields and pill controls. Scope additions to the non-Overview view IDs or `.ui-page:not(#motlog-view)`; never change global theme tokens, the flight Overview or Home/Overview launcher for this styling work. Keep semantic appearance colours and compact labels.

### Editing an active pairing
Open My Trip and choose Edit upcoming flight or Replan remaining pairing. Recorded legs are locked in the pairing editor and retain their OOOI/history; use HI117 to correct actual times. Review the revised itinerary before Apply. A single-leg replacement removes subsequent planned legs; replan the remainder to build a full replacement. Manual times use each station's local clock, and optional block must match elapsed time. New recordings or a changed trip can require a fresh preview. Prepare Upcoming Flights skips locked legs.

A32F and MD-11 performance paste calculates thrust using the pasted conditions and existing aircraft/engine tables. N1 is not an input field in the paste. Regenerate the release/TPS to update stored output. Existing approximate MD-11 table values remain starred; unsupported data remains unavailable.
