# Fleet thrust table format

`fleet_thrust_tables.py` owns `TAKEOFF_THRUST_TABLES`, keyed by
`(aircraft_icao, engine_family)`. It includes every aircraft/engine combination
with an existing thrust table. Aircraft with no thrust data are not assigned
invented entries. The captured Airbus source dictionary remains in
`toliss_a32f_thrust_tables.py` and is merged into this registry.

Every entry has the following fields:

| Field | Meaning |
| --- | --- |
| `schema_version` | Currently `1` |
| `param` | `N1` or `EPR` |
| `source` | Published source or retained source-table description |
| `toga` | `{pressure_altitude_ft: {oat_c: value}}` |
| `flex` | `{pressure_altitude_ft: {assumed_temperature_c: value}}` |
| `flex_by_oat` | `{pressure_altitude_ft: {actual_oat_c: {flex_c: value}}}` |
| `ratings` | Named or numerical rating choices, each containing applicable grids |
| `derates` | Fixed-derate grids, including existing TO1/TO2 data |
| `axes` | Sorted altitude/temperature coordinates derived from the grids |
| `interpolation` | Existing gap, boundary, snap and rounding policy |

Empty grid dictionaries mean that the particular grid shape is unused. The
lookup preserves the existing fallback from FLEX to the TOGA temperature grid
for families whose published procedure uses the same grid. A 737 base rating
uses `ratings`; additional reduced-only choices are in `reduced_ratings`.

Airbus OAT-dependent FLEX, Boeing assumed-temperature procedures, EPR floors,
bleed/anti-ice corrections and provisional
source markers retain their existing dedicated fields. Do not discard these
fields when adding a table. Existing top-level interpolation fields remain
available to the calculation code for compatibility.

Use `SPEEDOTHER.get_takeoff_thrust` for the common result format:
`param`, `value`, `engine`, `flex` and `provisional`. It accepts the existing
actual OAT, pressure altitude, assumed temperature and condition inputs.
For a 737, pass the explicit `thrust_rating` (default 26); for MD-80/JT8D-219,
pass `md8x_rating='normal'` or `'max'` (default maximum). Legacy
`get_speed_other` and `get_reduced_thrust_n1` callers continue to work.

The refactor preserves legacy calculation rules, including 737 clamping,
rating availability and packs-off handling. It does not add new numerical
corrections or expand data coverage. `get_speed_other` still owns non-thrust
speed tables, including aircraft that have speeds but no N1/EPR dataset.

When packaging the application, include `SPEEDOTHER.py`,
`fleet_thrust_tables.py` and `toliss_a32f_thrust_tables.py` together. Both
upload launchers include those dependencies. No runtime JSON file is required.
