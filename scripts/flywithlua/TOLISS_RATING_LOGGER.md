# Fast ToLiss A32F rating logger

`Toliss_Rating_Logger.lua` supports ToLiss A319, A320 and A321 filenames and
provides two macros: **Auto On** and **Auto Off**. Keep the old logger and sweep
disabled. Reload FlyWithLua after updating, with any active run stopped first.

## Compact output

Every Auto On creates `X-Plane/Output/Toliss_Rating_*.csv` with six columns:

`alt_ft,temp_c,engine,n1_ref,epr,flex_c`

Altitude is measured pressure altitude rounded to whole feet, temperature is
actual OAT to 0.1 C, N1 reference is written to 0.1, EPR to 0.001, and FLEX is
whole degrees C or `TOGA`. Both `AirbusFBW/THRRatingN1` and
`AirbusFBW/THRRatingEPR` are read simultaneously. Missing or implausibly scaled
values are blank.

On an IAE aircraft, `n1_ref` may be ToLiss's normalized thrust percentage rather
than physical N1; it is retained only as the direct N1-named reference. Use the
direct `epr` column for the EPR curve after one live comparison with ECAM. On an
N1-rated engine, use `n1_ref`. The script never converts between the two.

The supported mappings are aircraft-specific:

- A319: 0 IAE V2524-A5, 1 CFM56-5B6, 4 CFM56-5B7.
- A320: 0 IAE V2527-A5, 1 CFM56-5B4, 2 PW1127G-JM, 3 LEAP-1A26.
- A321: 0 IAE V2533-A5, 1 CFM56-5B3, 2 PW1130G-JM, 3 LEAP-1A33.

The numeric family scheme is corroborated by the installed ToLiss sound
configuration and the exact ratings by the supported-engine lists for each
ToLiss product. A319 index 4 and all A321 indexes were also user-confirmed.
Shared software contains extra family slots that are not selectable products;
those are deliberately not named. Any unlisted combination is logged safely as
`aircraft_filename:engine_index`. Version, sources, context and each capture
remain in `Log.txt` rather than cluttering the CSV.

## Automatic all-engine fast run

Each engine gets a complete absolute pressure-altitude pass at -1,000, 0, 2,500,
5,000, 7,500 and 10,000 ft. The logger changes sea-level pressure, waits until
the read-only local pressure reports the target within 20 ft, and records the
measured PA in every row. These are pressure simulations at the same parked
location; they are not physical airport elevations.

For A320/A321, Auto On first performs a short engine-change probe.
Each candidate must change `EngineTypeIndex`, materially change N1 or EPR, and
then hold stable. A candidate that does not satisfy all three within ten seconds
is skipped and the next engine is tried. The high-to-low probe order includes
the observed working A319 CFM56-5B7-to-V2500 transition.

A319 automatic switching is disabled. Live testing showed
`EngineTypeIndex` changing from 1 to 4 and the rating moving while the actual
CFM56-5B6 package remained loaded, which mislabeled the resulting rows as
CFM56-5B7. Select or reload each A319 engine manually, then use a fresh Auto On;
the logger captures only the engine selected at startup and stops after its pass.

On A320 and A321, PW engine index 2 is the preferred startup target. As soon as
the switcher confirms that engine and its rating output, the logger stops the
startup scan and begins the complete PW altitude pass at PA -1,000. A fresh
Auto On resets all previously attempted transition directions.

The startup scan is diagnostic, not a gate. After it exhausts the transitions
available from the engines it reaches, collection always begins on the engine
that is then selected, whether individual probes passed or failed. Its first
altitude is PA -1,000. It never remains idle merely because the scan failed.

After each complete engine altitude pass, the same probe logic tries the
remaining engines. If none can be changed automatically, the logger keeps the
CSV open and displays `manually change to an uncaptured engine`. Once a manual
change and stable ratings are detected, that engine automatically restarts at
PA -1,000. This adaptive behavior applies to all supported A32F variants.

The probe is directional. It tries each source-to-target transition once and
prioritizes uncaptured targets. If those fail, it may switch to an already
captured engine as a bridge and retry the remaining engines from there. Bridge
engines are not collected twice. Thus a path such as 5B6 -> 5B7 -> V2500 can be
used even when 5B6 -> V2500 fails directly.

The default collection grid is actual OAT 10, 20, 30 and 40 C, with TOGA and
accepted FLEX 40, 45, 50, 55, 60, 66, 70 and 75 C above OAT plus 2 C. That is
35 points per engine and PA: 210 rows per engine, 630 total for A319 and 840 for
A320/A321. No throttle run-up is required.

Each point waits at least one second after FLEX changes and then requires two
stable readings. OAT must be within 0.1 C; FLEX and rating mode must match; N1
may change by no more than 0.02 and EPR by no more than 0.0005 between polls.
X-Plane weather response controls total runtime. Points time out after 90
seconds. This controller supports XP11 only.

Auto Off, completion, abort and normal Lua exit attempt to restore starting
engine, FLEX, sea-level temperature, sea-level pressure and real-weather status.
Normal execution retries for 30 seconds. A hard crash cannot restore settings;
use the original values in Log.txt. Movement, throttles above idle, changed
bleed/anti-ice context, or pressure-altitude drift greater than 20 feet aborts
the run.

Pressure-altitude selection is automatic; engine changes use automatic probes
with manual fallback, and bleed changes remain manual. Before fitting production curves, compare the simulated-PA results with
independent TPS/ODM or real-airport samples. Agreement is not assumed merely
because the logger reached its requested pressure value.
The script does not update FOS calibration or control engine thrust.

Offline regression:
`python3 -m unittest discover -s tests -p test_toliss_rating_logger.py`.
It covers simultaneous N1/EPR output, direct EPR 1.601 with N1-named reference
100, blank invalid EPR, A319/A320/A321 acceptance, unrelated-aircraft refusal,
fast settling, aborts and restoration. Live ECAM verification remains required.

Rollback: select Auto Off, verify restoration, restore the backed-up installed
script, and reload FlyWithLua. Existing CSVs are retained.
