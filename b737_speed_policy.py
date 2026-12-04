"""Normal 737-800 flaps 1 ODM speed lookup, separate from runway performance.

Standard and SFP manuals are separate sources. This returns no result outside
published data or when any required interpolation corner is shaded/blank.
It does not convert a flaps 5 runway analysis into a flaps 1 analysis.
"""
from functools import lru_cache
import json
import math
from pathlib import Path


@lru_cache(maxsize=1)
def _tables():
    with Path(__file__).with_name('b737_speed_tables.json').open() as stream:
        return json.load(stream)


def _bracket(axis, value):
    values = sorted(set(axis))
    if not values or value < values[0] or value > values[-1]:
        return None
    if value in values:
        return [(value, 1.0)]
    for lo, hi in zip(values, values[1:]):
        if lo < value < hi:
            f = (value - lo) / (hi - lo)
            return [(lo, 1 - f), (hi, f)]
    return None


def lookup_b737_normal_speeds(family, thrust_setting, weight_lbs,
                              pressure_altitude_ft, oat_c,
                              configuration=1, surface='DRY'):
    """Return V1/VR/V2 KIAS and provenance, or None for unsupported inputs.

    family must explicitly be STANDARD or SFP (no MAX/identity inference).
    Temperature is ambient OAT: these ODM panels are not assumed-temp tables.
    The printed '10 & below' column is used at/below 10 C. Weight, altitude and
    higher temperatures require supported interpolation corners, without
    extrapolation. Rounding to nearest whole knot is applied once at the end.
    """
    family = str(family).strip().upper()
    rating = str(thrust_setting).strip().upper().replace('D-', '').replace('-', '')
    if (family not in ('STANDARD', 'SFP') or rating not in ('TO', 'TO1', 'TO2')
            or str(configuration).strip().lstrip('0') != '1'
            or str(surface).strip().upper() != 'DRY'):
        return None
    try:
        weight, altitude, oat = map(float, (weight_lbs, pressure_altitude_ft, oat_c))
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in (weight, altitude, oat)):
        return None
    data = _tables()
    rows = [p for p in data['panels'] if p['family'] == family and p['rating'] == rating]
    wb = _bracket([p['weight_lbs'] for p in rows], weight)
    ab = _bracket([p['pressure_altitude_ft'] for p in rows], altitude)
    tb = _bracket(data['temperatures_c'], max(10, oat))
    if not wb or not ab or not tb:
        return None
    index = {(p['weight_lbs'], p['pressure_altitude_ft']): p for p in rows}
    values = [0.0] * 3
    pages = set()
    for w, wf in wb:
        for a, af in ab:
            panel = index.get((w, a))
            if panel is None:
                return None
            pages.add(panel['manual_page'])
            for t, tf in tb:
                cell = panel['cells'][data['temperatures_c'].index(t)]
                if cell['limited'] or cell['speeds'] is None:
                    return None
                for i, speed in enumerate(cell['speeds']):
                    values[i] += wf * af * tf * speed
    rounded = [int(math.floor(v + 0.5)) for v in values]
    if not 0 < rounded[0] <= rounded[1] <= rounded[2]:
        return None
    return dict(zip(('v1', 'vr', 'v2'), rounded), family=family,
                configuration='1', thrust_setting=rating, surface='DRY',
                source_file=data['sources'][family]['filename'],
                source_pages=sorted(pages), pressure_altitude_ft=altitude,
                oat_c=oat, weight_lbs=weight, runway_performance_verified=False)


@lru_cache(maxsize=1)
def _fppm_tables():
    with Path(__file__).with_name('b737_fppm_speed_tables.json').open() as stream:
        return json.load(stream)


def _curve(axis, values, point):
    bracket = _bracket(axis, point)
    if not bracket:
        return None
    parts = [(values[axis.index(x)], factor) for x, factor in bracket]
    if any(v is None for v, f in parts):
        return None
    return sum(v * f for v, f in parts)


def _fppm_grid(rows, axis, x, y):
    rows = {int(k): v for k, v in rows.items()}
    bracket = _bracket(rows, x)
    if not bracket:
        return None
    result = 0.0
    for key, factor in bracket:
        value = _curve(axis, rows[key], y)
        if value is None:
            return None
        result += factor * value
    return result


def lookup_b737_fppm_speeds(thrust_setting, weight_lbs, pressure_altitude_ft,
                            oat_c, slope_percent=0, headwind_kts=0,
                            assumed_temp_c=None, *, configuration=1):
    """Standard 737-800/CFM56-7B26, normal dry flaps 1 or 5 FPPM speeds.

    Applies published temperature/altitude, slope and wind corrections and
    checks V1(MCG) at actual OAT. No clearway/stopway credit, failures,
    contamination or improved climb. Unsupported/minimum-control-limited
    cases return None. This is a speed lookup, not a runway limit analysis.
    SFP and MAX applicability has not been established for this source.
    """
    rating = str(thrust_setting).strip().upper().replace('D-', '').replace('-', '')
    tables = _fppm_tables()
    flap = str(configuration).strip().lstrip('0')
    if rating not in tables['ratings'] or flap not in ('1', '5'):
        return None
    try:
        weight, pa, oat, slope, wind = map(float, (weight_lbs, pressure_altitude_ft,
                                                  oat_c, slope_percent, headwind_kts))
        selected = oat if assumed_temp_c is None else float(assumed_temp_c)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(math.isfinite(v) for v in (weight, pa, oat, slope, wind, selected)):
        return None
    if selected < oat:
        return None
    data = tables['ratings'][rating]
    kg = weight * 0.45359237 / 1000
    base = {int(k): v for k,v in data[f'base_flaps{flap}_1000kg'].items()}
    wb = _bracket(base, kg)
    if not wb:
        return None
    values = [sum(base[w][i] * f for w,f in wb) for i in range(3)]
    axis = [-2000,0,2000,4000,6000,8000,10000]
    for i in range(3):
        rows = {k: v[i*7:(i+1)*7] for k,v in data['adjustments'].items()}
        adj = _fppm_grid(rows, axis, selected, pa)
        if adj is None:
            return None
        values[i] += adj
    for ax, offset, length, point in [([-2,-1,0,1,2],0,5,slope),
                                     ([-15,-10,-5,0,10,20,30,40],5,8,wind)]:
        rows = {k:v[offset:offset+length] for k,v in data['slope_wind'].items()}
        adj = _fppm_grid(rows, ax, kg, point)
        if adj is None:
            return None
        values[0] += adj
    mcg = _fppm_grid(data['vmcg'], axis, oat, pa)
    if mcg is None or values[0] < mcg:
        return None  # Minimum-control adjustments need the full certified method.
    values[0] = min(values[0], values[1])  # Published V1 <= VR footnote.
    rounded = [int(math.floor(v + 0.5)) for v in values]
    if not 0 < rounded[0] <= rounded[1] <= rounded[2]:
        return None
    return dict(zip(('v1','vr','v2'),rounded), family='STANDARD', configuration=flap,
                thrust_setting=rating, source_file=tables['source_file'],
                source_pages=[data['manual_page']], pressure_altitude_ft=pa,
                runway_performance_verified=False)


# Selection-policy thresholds, not certified performance credits.
B737_MIN_ASSUMED_TEMP_MARGIN_C = 5.0
B737_WEIGHT_MARGIN_LBS = 10000.0
B737_WEIGHT_MARGIN_FRACTION = 0.10


def select_b737_normal_flaps(icao_code, family, runway, weight_lbs, mtow_lbs,
                             oat_c, pressure_altitude_ft, assumed_temp_c,
                             slope_percent=0, headwind_kts=0,
                             max_thrust_override=False, surface='DRY'):
    """Return a copied runway with an eligible 5 -> 1 speed substitution.

    The user-requested eligibility rule uses source IMP status, SEL-OAT and
    headroom below the lowest existing MTOW. It is not an independent flaps 1
    field/climb/obstacle calculation and retains source limits and SEL verbatim.
    Missing/unsupported data preserves the complete original result. Explicit
    alternate flaps and intersections are preserved. B38M is the user's NG-based simulator MAX adaptation, using the same NG
    source schedule; this does not establish actual MAX aircraft applicability.
    """
    original = dict(runway)
    def keep(reason):
        return dict(original, _b737_flaps1_decision=reason)
    if str(surface).upper().strip() != 'DRY':
        return keep('unsupported_surface')
    if str(icao_code).upper() not in ('B738', 'B38M') or str(family).upper() != 'STANDARD':
        return keep('unsupported_aircraft')
    try:
        flap = float(runway.get('flaps'))
        weight, mtow, oat, selected, pa = map(float, (
            weight_lbs, mtow_lbs, oat_c, assumed_temp_c, pressure_altitude_ft))
        slope, wind = map(float, (slope_percent, headwind_kts))
    except (TypeError, ValueError, OverflowError):
        return keep('missing_inputs')
    if flap != 5:
        return keep('alternate_flaps')
    if not all(math.isfinite(v) for v in (weight, mtow, oat, selected, pa, slope, wind)):
        return keep('missing_inputs')
    code = str(runway.get('_xml_limit_code', runway.get('limit_code', '')) or '').upper().strip()
    if (code in {'FLD','X','IMP','IMPROVED'} or runway.get('_source_improved')
            or runway.get('improved') or runway.get('improved_performance')
            or 'IMP' in str(runway.get('at_display', '')).upper()
            or 'IMP' in str(runway.get('thr', '')).upper()):
        return keep('improved_performance')
    if not code:
        return keep('missing_source_status')
    if (runway.get('_base_runway_id') or runway.get('_intersection_estimate')
            or runway.get('_intersection_unavailable') or runway.get('runway_message')):
        return keep('unavailable_or_intersection')
    if max_thrust_override or selected - oat <= B737_MIN_ASSUMED_TEMP_MARGIN_C:
        return keep('minimal_or_no_assumed_temperature')
    if weight <= 0 or mtow <= 0:
        return keep('missing_inputs')
    required_margin = min(B737_WEIGHT_MARGIN_LBS, mtow * B737_WEIGHT_MARGIN_FRACTION)
    if mtow - weight <= required_margin:
        return keep('close_to_mtow')
    rating = str(runway.get('thr', '')).upper().strip().replace('D-', '').replace('-', '')
    try:
        speeds = lookup_b737_fppm_speeds(rating, weight, pa, oat, slope, wind,
                                         assumed_temp_c=selected)
    except (OSError, ValueError, KeyError, TypeError):
        speeds = None
    if speeds is None:
        return keep('normal_schedule_unavailable')
    # No partially changed flap label or reuse of flap 5 speeds on lookup failure.
    result = dict(original, flaps='1', **{k: speeds[k] for k in ('v1','vr','v2')})
    result['_b737_flaps1_decision'] = 'converted'
    result['_b737_flaps1_source'] = {k: original.get(k) for k in
                                    ('flaps','v1','vr','v2','thr','flex','max_weight','limit_code')}
    result['_b737_flaps1_lookup'] = dict(speeds,
        simulator_icao=str(icao_code).upper(),
        ng_based_max_adaptation=str(icao_code).upper() == 'B38M')
    result['_b737_flaps1_margin_lbs'] = mtow - weight
    return result
