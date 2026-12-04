"""A320-family AOM speed-source selection and table lookup."""

import json
import os


def use_aom_speeds(mtow_lbs, atow_lbs, structurally_limited=False):
    """Use normal AOM speeds with ample margin or a structural runway limit."""
    try:
        mtow = float(mtow_lbs)
        atow = float(atow_lbs)
    except (TypeError, ValueError):
        return False
    if mtow <= 0 or atow <= 0:
        return False
    if structurally_limited:
        return True
    threshold = min(10000.0, mtow * 0.10)
    return (mtow - atow) > threshold


def resolve_aom_family(icao_code, engine_designation="", aircraft_description=""):
    """Return the exact AOM table key, or None when identity is ambiguous."""
    icao = str(icao_code or "").upper().replace("-", "").replace(" ", "")
    engine = str(engine_designation or "").upper()
    desc = str(aircraft_description or "").upper()
    identity = f"{engine} {desc}"
    cfm = "CFM" in identity
    iae = "IAE" in identity or "V25" in identity
    sharklet = "SHARKLET" in desc and "NON-SHARKLET" not in desc
    non_sharklet = "NON-SHARKLET" in desc or "NON SHARKLET" in desc

    if icao in {"A21N", "A321N", "A321NX", "A321NA"}:
        return "A321_NEO"
    if icao == "A319":
        if iae:
            return "A319_IAE"
        if cfm and sharklet:
            return "A319_CFM_SHARKLET"
        if cfm and non_sharklet:
            return "A319_CFM_NON_SHARKLET"
        return None
    if icao == "A320":
        if cfm:
            return "A320_CFM"
        if iae:
            return "A320_IAE"
        return None
    if icao == "A321":
        if cfm:
            return "A321_CFM56"
        if iae and sharklet:
            return "A321_IAE_SHARKLET"
        if iae and non_sharklet:
            return "A321_IAE_NON_SHARKLET"
        return None
    return None


def lookup_aom_speeds(family, surface, configuration, weight_lbs,
                      pressure_altitude_ft, selected_temperature_c):
    """Interpolate a verified table panel; return None on any unresolved input."""
    conf = (str(configuration or '').upper().replace('CONF', '')
            .replace('*', '').strip())
    if conf in {'1', '01', '1+F', '01+F'}:
        conf = '1+F'
    elif conf.isdigit():
        conf = str(int(conf))
    try:
        weight = float(weight_lbs) / 1000.0
        altitude = float(pressure_altitude_ft)
        temperature = float(selected_temperature_c)
    except (TypeError, ValueError):
        return None
    path = os.path.join(os.path.dirname(__file__), 'a32f_speed_tables.json')
    try:
        with open(path, 'r') as stream:
            panels = json.load(stream)['panels']
    except (OSError, KeyError, ValueError):
        return None
    wanted_surface = str(surface or 'DRY').upper()
    for panel in panels:
        if panel['family'] != family or panel['conf'] != conf:
            continue
        if panel['surface'] not in (wanted_surface, 'BOTH'):
            continue
        column = None
        for rule in panel.get('rules', []):
            if rule['alt'][0] <= altitude <= rule['alt'][1]:
                for low, high, candidate in rule['temps']:
                    if low <= temperature <= high:
                        column = candidate
                        break
            if column is not None:
                break
        if column is None:
            continue
        points = sorted((float(k), v[column]) for k, v in panel['rows'].items()
                        if column < len(v))
        if not points or weight < points[0][0] or weight > points[-1][0]:
            continue
        for left, right in zip(points, points[1:]):
            if left[0] <= weight <= right[0]:
                fraction = 0.0 if right[0] == left[0] else ((weight-left[0])/(right[0]-left[0]))
                values = [int(round(left[1][i] + fraction*(right[1][i]-left[1][i])))
                          for i in range(3)]
                return {'v1': values[0], 'vr': values[1], 'v2': values[2],
                        'family': family, 'configuration': conf,
                        'source_page': panel['page']}
        if weight == points[-1][0]:
            values = points[-1][1]
            return {'v1': values[0], 'vr': values[1], 'v2': values[2],
                    'family': family, 'configuration': conf,
                    'source_page': panel['page']}
    return None
