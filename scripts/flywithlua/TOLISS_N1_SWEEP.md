# Automatic ToLiss OAT/FLEX sweep (X-Plane 11)

Superseded by [the combined rating logger](TOLISS_RATING_LOGGER.md), which also
handles unconfirmed/normalized EPR values without labelling them N1.
Do not run both versions together. Instructions below describe the old script.

Copy `Toliss_N1_Sweep.lua` into the active simulator's
`Resources/plugins/FlyWithLua/Scripts/`, beside the installed logger, then reload
Lua. This build does not install or start it for you.

Park with engines at idle. Open **Plugins > FlyWithLua > FlyWithLua Macros >
ToLiss N1 Sweep: Start OAT + FLEX**. No run-up is needed: the sweep captures
`AirbusFBW/THRRatingN1`, verified by the user against ECAM on this A319 session.
The original logger can remain installed; the sweep writes separate files.

Defaults collect 35 combinations: local OAT 10/20/30/40C, with TOGA (FLEX 0)
and FLEX 40/45/50/55/60/66/70/75C. FLEX within 2C of or below OAT is skipped.
Each point requires five stable N1 polls, matching actual OAT/FLEX, and rating
mode 3 (TOGA) or 4 (FLEX). Those mode codes were observed on this A319 session;
other versions need confirmation. Points time out after 90 seconds.

CSV files appear in `X-Plane/Output/Toliss_N1_Sweep_*.csv`, with requested/actual
OAT and FLEX, rating N1, pressure altitude and raw engine/bleed/anti-ice fields.
Labels come from `TOLISS_N1_CONFIG`; unconfigured labels remain UNCONFIRMED.
Confirm the exact engine variant before fitting a model to the results.

The sweep temporarily disables real weather and adjusts XP11 sea-level
temperature to reach local OAT. It writes FLEX, never throttle, bleeds,
position or pressure. Movement, throttle leaving idle, observed engine/bleed/
anti-ice changes, or pressure altitude changing more than 20 ft abort the run.
Rejected writes stop collection; an unavailable rating is not forced.

Completion, **Stop and restore**, timeout and normal Lua exit attempt to
restore the starting temperature, real-weather flag and FLEX. Original values
are printed to `Log.txt`; failed restoration asks for another Stop attempt.
A hard crash cannot run restoration: restore the logged values manually.
Changing aircraft cannot restore the old aircraft's FLEX. Stop before changing
aircraft, altitude or engine variant.

Offline mocked tests passed; live weather/FLEX writes remain unverified.
Compare the first run with ECAM. XP12 weather is deliberately unsupported.
Altitude/engine changes and FOS calibration updates are not automated.

Edit the top-of-script OAT/FLEX defaults to change the grid. Bounds are
-30..54C OAT and 0..80C FLEX; these do not establish aircraft operating validity.
To uninstall, Stop/restore, move only the sweep script out of Scripts and reload
Lua. Collected CSVs remain. Run offline regression with:
`python3 -m unittest discover -s tests -p test_toliss_n1_sweep.py`.
