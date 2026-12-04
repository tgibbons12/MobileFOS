# CFM56 N1 calibration - 2026-10-15

Offline local fits from deduplicated TPS observations. No active TPS lookup changed.

| Variant | Conditions | MAX inputs | MAX holdout MAE | FLEX inputs | FLEX holdout MAE | FLEX worst holdout error |
|---|---:|---:|---:|---:|---:|---:|
| A319 CFM56-5B6 | 13 | 12 | 0.015 | 13 | 0.080 | 0.293 |
| A319 CFM56-5B7 | 4 | 4 | 0.009 | 4 | not fitted | not fitted |
| A320 CFM56-5B4 | 6 | 6 | 0.062 | 6 | 0.079 | 0.129 |
| A321 CFM56-5B3 | 4 | 4 | 0.730 | 4 | not fitted | not fitted |

Errors are percentage points of N1, before rounding. MAX inputs are unique pressure-altitude/OAT conditions; FLEX inputs also include selected temperature. Multiple receptions and overlapping source logs do not add weight. Source provenance is retained in the JSON predictions.

## Model

MAX N1 = b0 + b1 * (OAT - 20) + b2 * (PA / 1000).

FLEX N1 = b0 + b1 * (OAT - 20) + b2 * (PA / 1000) + b3 * (FLEX - 50).

Each engine is fitted independently. MAX is APU off. FLEX is normalized to APU off using the engine group's median observed MAX APU delta; the collected FLEX rows are APU off, so a FLEX bleed correction has not been independently tested. Coefficients, provenance, individual predictions and withheld errors are in cfm_n1_calibration.json.

## Findings

- A319 CFM56-5B6: 13 FLEX conditions over PA -400 to 1113 ft, actual OAT 16 to 28C, FLEX 48 to 63C. Holdout mean error 0.080 N1; worst 0.293. Suitable for further bounded evaluation.
- A320 CFM56-5B4: six FLEX conditions over PA -54 to 971 ft, actual OAT 11 to 31C, FLEX 47 to 65C. Holdout mean error 0.079 N1; worst 0.129. Suitable for further bounded evaluation.
- A319 CFM56-5B7: four FLEX conditions over PA 64 to 548 ft and FLEX 54 to 76C. Four predictors would exactly consume four samples, leaving no residual information; FLEX fit is deliberately withheld. MAX linear fit has small holdout errors but only four physical input conditions.
- A321 CFM56-5B3: four FLEX conditions over PA -90 to 185 ft, actual OAT 13 to 32C, FLEX 38 to 57C. FLEX fit is withheld for the same sample-count reason. MAX linear surface fails the holdout check: mean 0.730 N1, worst 1.747. Its limited dataset needs the published curve shape or additional samples rather than a single linear surface.

## Validation and limits

Leave-one-input-condition-out validation refits the model with all matching physical predictors withheld together. This is internal validation on collected samples, not an independent external test. Configuration, rating suffix details, anti-ice state, MEL/CDL effects and broader nonlinear behavior are not fully modeled. These surfaces must not be extrapolated as published performance data or used to replace the dense ODM grids.

CFM56 -5B3, -5B4, -5B6 and -5B7 remain separate. LEAP/XLR and IAE EPR were excluded from this pass. Existing engine patterns and runtime tables are unchanged.

Reproduce with a Python environment containing NumPy:
`python3 scripts/fit_cfm_n1.py`
The script prints JSON and does not write project files. The bundled analysis runtime was used for this report.
