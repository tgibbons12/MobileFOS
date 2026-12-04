# ToLiss N1 logger

Superseded for new collection by [the combined Auto On and Auto Off logger](TOLISS_RATING_LOGGER.md).
Do not run both versions together. Legacy details below are retained for rollback.

For automatic parked-idle OAT/FLEX collection, see
[the separate sweep controller](TOLISS_N1_SWEEP.md). The read-only behavior below
describes the original logger, not that optional controller.

This reads ToLiss/X-Plane datarefs and writes local CSV files. It never writes
FLEX temperature, weather, throttles, engine settings, or any other simulator
dataref. It does not upload data or modify the FOS thrust lookup.

## Install

Copy `Toliss_N1_Logger.lua` into the **active** simulator installation's
`Resources/plugins/FlyWithLua/Scripts/` folder. FlyWithLua NG must be installed.
Load the ToLiss aircraft, then reload Lua scripts or restart the simulator.
No file was installed into your simulator by the build task.

Before collecting, edit the three label defaults at the top of the script:

```lua
cfg.aircraft_label = cfg.aircraft_label or "A319"
cfg.engine_label = cfg.engine_label or "CFM56-5B6"
cfg.toliss_version = cfg.toliss_version or "YOUR_INSTALLED_VERSION"
```

Use your actual airframe, engine/rating and installed version. Automatic raw
engine identifiers are logged too; their numeric meanings are not assumed.
Labels begin as UNCONFIRMED. An aircraft filename change stops auto capture,
starts a new output file on the next save, and clears confirmed labels/ref.
A same-file engine-option change is recorded through raw engine refs but
still requires checking/updating the human engine label.

## First test: match ECAM

Open **Plugins -> FlyWithLua -> FlyWithLua Macros -> ToLiss N1: Diagnose
datarefs**. The overlay displays the rating N1, TLA N1 and FLEX ref. The
diagnostic also logs available type masks and values to X-Plane `Log.txt`.
Missing refs are blank, never silently substituted with zero.

Compare both candidate N1 refs with ECAM at one TOGA setting and at least two
FLEX temperatures. Actual engine RPM is logged separately and must not be
used as the displayed thrust limit. Confirm engine and anti-ice/bleed switch
states against the cockpit too; core anti-ice refs may not mirror custom
ToLiss logic. Mode numbers and switch values are deliberately logged raw.

After verifying which ref tracks the ECAM limit, set its default:

```lua
cfg.verified_limit_ref = cfg.verified_limit_ref or "AirbusFBW/THRRatingN1"
cfg.verified_limit_index = cfg.verified_limit_index or 0
```

Use the actual matching name, not necessarily this example. Array indices
are zero-based. Reload the script. Until configured, `verified_limit_n1`
stays blank and `limit_verification` says `candidate_refs_only`; all candidate
readings are still saved for diagnosis. A configured ref is user-selected,
not independently validated by the script. No writability claim is made.

## Collect

- **ToLiss N1: Capture now** saves one snapshot, even if unsettled.
- **ToLiss N1: Toggle auto capture** records changed conditions after three
  matching polls. Change the sim's OAT, FLEX, bleeds or engine setup yourself
  and wait; repeated unchanged snapshots are not saved. `do_often` controls
  polling, so three ticks do not promise an exact number of seconds.
- **ToLiss N1: Toggle overlay** hides/shows the diagnostic text.

Assign keyboard/joystick bindings in X-Plane to:

```
FlyWithLua/TolissN1/capture
FlyWithLua/TolissN1/auto
```

Files are created under `X-Plane/Output/Toliss_N1_<UTC>_<number>.csv`.
Existing sessions are not overwritten. Each row is flushed/closed; file errors
stop auto capture and appear in the overlay and `Log.txt`. The Output folder
must already exist. Array fields contain the first two entries separated by
semicolons. CSV quoting preserves commas/quotes in aircraft filenames.

Pressure altitude is calculated from **local static pressure**, using the
ISA tropospheric pressure relation; geometric/indicated altitude and pressure
are recorded separately. No inaccurate QNH-to-altitude shortcut is used.
OAT prefers the XP12 aircraft-weather ref, with the legacy OAT ref as fallback.
UTC capture time is real computer UTC; simulator elapsed time is separate.

Keep still on the ground with fixed weather for the initial sweep. Choose
the desired TOGA/FLEX mode in the cockpit and verify the displayed limit
before capture. Stability means identical logged inputs/candidate refs,
not a guarantee of correct mode, FADEC settling, or valid engine labeling.
Tiny flow/weather changes can delay auto capture; manual capture remains
available and records `unsettled` when the current signature changed.

## Suggested first batch

Use one confirmed CFM variant at PA near zero, OAT 20C, packs on, APU bleed
off and anti-ice off. Save TOGA and accepted FLEX 40/50/60/66C conditions.
Return the resulting CSV and, for the first few readings, ECAM comparisons.
After checking those, repeat at higher pressure altitudes and OAT 10/30C.
This version does not automate simulator writes or FLEX sweeps.

## Verification and references

The build passed Lua syntax checking and a mocked FlyWithLua test covering
numeric types, zero-based arrays, missing/late refs, OAT fallback, pressure
altitude, stable auto capture, CSV quoting, output failures, and aircraft
changes. It has **not been run inside ToLiss** yet. The available local
dataref dump established candidate names, not their live semantics.

- [FlyWithLua numeric dataref wrappers](https://github.com/X-Friese/FlyWithLua/blob/master/src/FlyWithLua.cpp)
- [X-Plane data access types](https://developer.x-plane.com/sdk/XPLMDataAccess/)
- [X-Plane weather refs](https://developer.x-plane.com/article/weather-datarefs-in-x-plane-12/)

Run `python3 -m unittest discover -s tests -p test_toliss_n1_logger.py` for the
mock check (requires Lua; skipped explicitly if unavailable). Remove the Lua
file from the active Scripts folder and reload Lua to uninstall. Keep any
collected CSVs; removing the logger does not delete them.
