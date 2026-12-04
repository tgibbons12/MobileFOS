# NAC Closeout update files

Update overlay for an **existing NAC Closeout installation**, not a standalone
plugin. The remaining NACCloseout modules and aircraft data are required.
No config, credentials, logs, aircraft files or private flight records are
included. This bundle preserves the currently installed main plugin and loader.

## Install with X-Plane closed

1. Back up every destination file under PythonPlugins/.backups with a timestamp;
   retain the two latest prior versions. Do not copy config/credentials to Git.
2. Copy this directory's PI_NACCloseout.py to PythonPlugins/PI_NACCloseout.py.
3. Copy NACCloseout/simdata.py to PythonPlugins/NACCloseout/simdata.py.
   Also copy NACCloseout/closeout.py and ../loading_controls.py into
   PythonPlugins/NACCloseout/ for aligned closeouts and compact loading controls.
4. Copy ../toliss_fuelpred.py to PythonPlugins/NACCloseout/toliss_fuelpred.py.
   Also copy NACCloseout/tps.py and ../acars_tps_layout.py into
   PythonPlugins/NACCloseout/ for the AOM 1p-28 narrow ACARS TPS layout.
5. Optionally copy tests/test_simdata.py and the repository's
   tests/test_toliss_fuelpred.py to PythonPlugins/tests/.
6. Start X-Plane normally. Avoid repeated XPPython reloads on this installation.

Keep ToLiss in imperial mode: CCI/cargo-control weights are pounds. Fuel uses
the separate kg interface. The ISCS preference enum cannot override cargo units.
Failures report requested/applied cargo in pounds and attempt restoration.
MCDU INIT ZFW and BlockFuel accessors also require kg, not tonnes; the display
and keyboard scales do not define dataref units. The helper verifies kg entries.

Fetch OFP, Load Aircraft, then Generate Closeout. Clear MCDU1's scratchpad and
leave MCDU1 untouched during the entry. Applied ZFW/current fuel upload first;
If live or explicitly entered EFB ZFW CG is already available, all three INIT
values upload directly and the page/scratchpad is untouched. Weight readback
tolerance is +/-200 lb inclusive; CG tolerance is 0.1 percentage point.
FUEL PRED receives actual GW CG and ToLiss derives ZFWCG. The helper verifies
the page, scratchpad, GW CG, ZFWCG and uploaded weights before completing the
closeout. On interruption, check INIT entries and visible scratchpad manually;
the helper never clears pilot text. This does not add initial CCI CG fitting.

## Realistic loading

Also copy ../progressive_loading.py to PythonPlugins/NACCloseout/.
Gradual loading is the default; Advanced → Instant loading restores a single
transaction. Presets are 15 pax/min, 800 lb cargo/min and 3,000 lb fuel/min,
concurrently from current onboard quantities (simulation pacing only).
Load Aircraft becomes Cancel loading; partial loads remain onboard if cancelled.
Pause suspends loading. Changed aircraft/targets or externally changed weights
stop it. TPS may be printed during loading from the selected planning inputs;
closeout waits for completion. Start X-Plane normally, not via reload.

## Validation and rollback

A339 ACARS MAX and FLEX N1 use the captured Trent 7000 table. MAX display does
not depend on an auxiliary F/S/green-dot table; unavailable speeds remain XXX.
The renderer accepts the OFP engine field when engine_designation is absent;
blank A339 engine uses its single captured Trent variant. Copy updated tps.py
and restart normally before regenerating TPS; no live simulator verification.

ACARS runway MTOW now uses the lowest runway, structural, performance and
MLW-plus-trip-burn limit even on light flights; landing-limited values show L.
Copy the updated NACCloseout/tps.py and regenerate TPS after a full start.
The MTOW regression suite brings the offline total to 120 passing tests.

117 tests passed in the complete offline plugin staging package, using simulator
doubles. Live load/FUEL PRED behavior remains unverified. The helper's pure
tests can be run from the repository using:

    python -m unittest tests.test_toliss_fuelpred

Integration tests require the complete plugin on PYTHONPATH. To roll back,
close X-Plane, restore backed-up main/simdata, and restore or remove the new
helper as appropriate. Never change the running aircraft to test this bundle.

## 737 N1 source update (2026-11-03)

737 full and reduced N1 now use the supplied B737-800_3.17 and MAX RTE2 TEST
B738.calc.lua source tables. Reduced N1 requires actual OAT as well as SEL and
pressure altitude; no OAT means unavailable data. Packs-off reduced N1 adds 1.0;
full N1 uses the aircraft's upper-altitude-bracket pack adjustment and 101.5 cap.
27K bump has no reduced schedule. These tables match these simulator models,
including the MAX's inherited NG calculations, rather than a certified MAX table.

For an existing complete plugin package, stage the common calculation modules:

    python3 scripts/sync_nac_closeout_thrust.py /path/to/NACCloseout /tmp/NACCloseout-737

The stage includes boeing_737_thrust_tables.py; deploy it with fleet_thrust_tables.py,
fleet_performance.py and the other staged shared modules. Also use this overlay's
NACCloseout/tps.py, which supplies actual OAT and uses the returned packs-off N1.
Back up destination files first, with X-Plane closed. Restart normally and
regenerate TPS. No installed plugin or aircraft files were changed in this update.
Offline comparison: 900 conditions per supplied aircraft matched within 0.05 N1
rounding tolerance; 43 repository regressions passed. Live cockpit checks remain
outstanding. Restore the corresponding prior modules together to roll back.
