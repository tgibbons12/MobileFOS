# 737 flaps 1 TPS handoff

Use Boeing non-improved flaps 1 as the default when a complete custom calculation supports the departure. Preserve explicit improved configurations. Use the calculated limiting weight without fixed weight or temperature buffers. If custom coverage fails, retain the whole SimBrief/TLR result through the existing TPS calculation.

The standard 737-800 Boeing speed tables and dry-runway field and climb models are available. B38M in this workflow is the NG-based simulator adaptation. The field and climb model still reports incomplete coverage.

- Add runway-specific engine-out obstacle clearance and brake-energy and tire-speed limits for the selected thrust rating.
- Supply applicable structural and landing weight caps. Use the lowest verified limit as MTOW.
- Validate any assumed temperature against the selected configuration and rating. Start with full rated thrust if assumed-temperature coverage is unavailable.
- Feed the complete result into the shared policy and compare CCI cloud and local WebACARS outputs for MTOW, thrust, and V1/VR/V2. Exercise whole-result fallback with incomplete inputs.

## Replay case

Flight 914, KMIA–SKBO, B38M, 158,966 lb. The inspected DECS packet shows flaps 5 across the CCI TPS. On runway 08R, CCI shows 148/150/157 KIAS versus 152/154/161 KIAS in the original SimBrief row. Preserve that distinction when checking fallback, since existing TPS processing can change the displayed speeds. Establish the runway and rating limits before expecting a flaps 1 result for this case.
