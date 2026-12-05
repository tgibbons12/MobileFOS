"""Engine-out driftdown tables and the METW they give (max engine-out takeoff weight).

Shared by the FlightKeys (MASTERLOG) and JetPlan releases so both print the same METW.
"""
import math


OEI_REGISTRY = {
    # ── Boeing 737 (NG + MAX) ──────────────────────────────────
    ('B736', 'B737', 'B738', 'B739', 'B38M', 'B39M'): {
        "ai_off": {
            180000: (19100, 17900, 16600),
            170000: (20600, 19600, 18300),
            160000: (22000, 21100, 20000),
            150000: (23500, 22600, 21600),
            140000: (25100, 24200, 23300),
            130000: (27200, 26200, 25100),
            120000: (29300, 28500, 27400),
            110000: (31300, 30600, 29700),
            100000: (33300, 32700, 31800),
        },
        "eng_ai_on": {
            180000: (18300, 17100, 15800),
            170000: (19800, 18800, 17500),
            160000: (21400, 20400, 19300),
            150000: (22800, 22000, 20900),
            140000: (24500, 23600, 22600),
            130000: (26500, 25500, 24400),
            120000: (28800, 27700, 26700),
            110000: (30900, 30000, 29000),
            100000: (32900, 32200, 31300),
        },
        "wing_ai_on": {
            180000: (15900, 14500, 12600),
            170000: (17700, 16300, 14900),
            160000: (19500, 18100, 16700),
            150000: (21000, 19900, 18400),
            140000: (22600, 21600, 20300),
            130000: (24400, 23400, 22200),
            120000: (26400, 25400, 24200),
            110000: (28700, 27700, 26500),
            100000: (30900, 30000, 29000),
        },
    },
    # ── Airbus A319 ──────────────────────────────────────────
    ('A319',): {
        "ai_off": {
            150000: (21700, 20900, 19800),
            140000: (23600, 22900, 21900),
            130000: (25500, 24900, 24100),
            120000: (27500, 26900, 26200),
            110000: (29600, 29100, 28500),
            100000: (31800, 31300, 30900),
        },
        "eng_ai_on": {
            150000: (21100, 19900, 18700),
            140000: (23000, 22100, 21000),
            130000: (24900, 24200, 23200),
            120000: (27000, 26300, 25400),
            110000: (29100, 28500, 27900),
            100000: (31300, 30900, 30200),
        },
        "wing_ai_on": {
            150000: (19600, 18300, 17300),
            140000: (21600, 20500, 19200),
            130000: (23700, 22700, 21600),
            120000: (25800, 24900, 23900),
            110000: (28000, 27300, 26300),
            100000: (30300, 29600, 28800),
        },
    },
    # ── Airbus A321 ──────────────────────────────────────────
    ('A321',): {
        "ai_off": {
            195000: (18900, 17900, 16900),
            185000: (20200, 19300, 18000),
            175000: (21500, 20600, 19500),
            165000: (22900, 21900, 20900),
            155000: (24300, 23300, 22200),
            145000: (25900, 24800, 23600),
            135000: (27700, 26500, 25200),
            125000: (29500, 28400, 27000),
            115000: (31400, 30300, 28900),
        },
        "eng_ai_on": {
            195000: (17900, 16800, 15900),
            185000: (19200, 18000, 17000),
            175000: (20600, 19500, 18200),
            165000: (21900, 22000, 19800),  # note: ISA+15 anomaly in source
            155000: (23200, 22100, 21100),
            145000: (24700, 23500, 22500),
            135000: (26400, 25000, 23900),
            125000: (28100, 26700, 25500),
            115000: (30000, 28600, 27300),
        },
        "wing_ai_on": {
            195000: (16700, 15800, 14400),
            185000: (17800, 16900, 16000),
            175000: (19200, 18000, 17200),
            165000: (20600, 19600, 18400),
            155000: (21800, 20900, 20000),
            145000: (23200, 22200, 21300),
            135000: (24600, 23600, 22700),
            125000: (26200, 25100, 24100),
            115000: (27900, 26800, 25700),
        },
    },
    # ── Airbus A321 ──────────────────────────────────────────
    ('A21N',): {
        "ai_off": {
            195000: (18900, 17900, 16900),
            185000: (20200, 19300, 18000),
            175000: (21500, 20600, 19500),
            165000: (22900, 21900, 20900),
            155000: (24300, 23300, 22200),
            145000: (25900, 24800, 23600),
            135000: (27700, 26500, 25200),
            125000: (29500, 28400, 27000),
            115000: (31400, 30300, 28900),
        },
        "eng_ai_on": {
            195000: (17900, 16800, 15900),
            185000: (19200, 18000, 17000),
            175000: (20600, 19500, 18200),
            165000: (21900, 22000, 19800),  # note: ISA+15 anomaly in source
            155000: (23200, 22100, 21100),
            145000: (24700, 23500, 22500),
            135000: (26400, 25000, 23900),
            125000: (28100, 26700, 25500),
            115000: (30000, 28600, 27300),
        },
        "wing_ai_on": {
            195000: (16700, 15800, 14400),
            185000: (17800, 16900, 16000),
            175000: (19200, 18000, 17200),
            165000: (20600, 19600, 18400),
            155000: (21800, 20900, 20000),
            145000: (23200, 22200, 21300),
            135000: (24600, 23600, 22700),
            125000: (26200, 25100, 24100),
            115000: (27900, 26800, 25700),
        },
    },
}

# ── Shared interpolation helper ───────────────────────────────────
def interp_metow(table, col_idx, required_alt, struct_mtow):
    """Return max engine-out takeoff weight via linear interpolation of OEI table."""
    _sw = sorted(table.keys(), reverse=True)
    _result = _sw[-1]
    for _i, _w in enumerate(_sw):
        _alt_w = table[_w][col_idx]
        if _alt_w >= required_alt:
            # Heaviest tabulated weight already clears required_alt -- no
            # OEI restriction applies. Report the true structural MTOW,
            # not the table's own top sampling weight; the two are only
            # the same number if someone set the table up that way.
            _result = struct_mtow if _i == 0 else _w
            break
        else:
            if _i + 1 < len(_sw):
                _w_lo   = _sw[_i + 1]
                _alt_lo = table[_w_lo][col_idx]
                _alt_hi = _alt_w
                if _alt_lo != _alt_hi:
                    _frac   = (required_alt - _alt_hi) / (_alt_lo - _alt_hi)
                    _result = int(round(_w + _frac * (_w_lo - _w)))
                else:
                    _result = _w_lo
            else:
                _result = _sw[-1]
            break
    return min(_result, struct_mtow)



def _entry(actype):
    t = (actype or "").upper().replace("-", "").replace(" ", "")
    for codes, tables in OEI_REGISTRY.items():
        if t in codes:
            return tables
    return None


def metw(root, struct_mtow, anti_ice_on=None, isa_dev=0.0, ramp_weight=0):
    """METW for a SimBrief OFP root, as the FlightKeys M1 block computes it.

    Returns (metw_lbs, limiting_fix, clearance_alt_ft); clearance_alt 0 when no terrain matters.
    """
    max_mora, fix_name = 0.0, ""
    for fix in root.findall("navlog/fix"):
        try:
            v = float(fix.findtext("mora", "0") or 0)
        except (TypeError, ValueError):
            continue
        if v > max_mora:
            max_mora, fix_name = v, (fix.findtext("ident") or fix.findtext("name") or "").strip().upper()
    struct_mtow = int(float(struct_mtow or 0))
    entry = _entry(root.findtext("aircraft/icaocode", ""))
    if entry and max_mora > 0 and struct_mtow > 0:
        key = "wing_ai_on" if anti_ice_on == "wing" else "eng_ai_on" if anti_ice_on else "ai_off"
        table = entry.get(key) or entry.get("ai_off", {})
        clear = int(math.ceil(max_mora / 100.0) * 100)
        try:
            dev = float(isa_dev or 0)
        except (TypeError, ValueError):
            dev = 0.0
        col = 0 if dev <= 10 else (1 if dev <= 15 else 2)
        return interp_metow(table, col, clear, struct_mtow), fix_name, clear
    if max_mora <= 9999:
        return struct_mtow, "", 0
    try:
        return min(struct_mtow, int(float(ramp_weight or 0))) or struct_mtow, fix_name, 0
    except (TypeError, ValueError):
        return struct_mtow, fix_name, 0
