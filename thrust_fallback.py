"""TPS rating policy: 757/767 use full TO with selected ATM."""
if __package__:
    from .speedother import get_takeoff_thrust
else:
    from SPEEDOTHER import get_takeoff_thrust


def _cfm_tps_engine(icao, engine):
    # Exact supported variants always win, including failures outside their
    # measured envelope. Only missing CFM56-5 variants use a substitute.
    if __package__:
        from .speedother import engine_family, _TAKEOFF_THRUST
    else:
        from SPEEDOTHER import engine_family, _TAKEOFF_THRUST
    code = str(icao or '').upper()
    family, _ = engine_family(engine)
    defaults = {'A319':'CFM56-5B7', 'A320':'CFM56-5B4', 'A321':'CFM56-5B3'}
    if code in defaults and family and family.startswith('CFM56-5') and (code, family) not in _TAKEOFF_THRUST:
        return defaults[code]
    return engine


def get_tps_thrust(icao, engine, oat, altitude, **options):
    selected = _cfm_tps_engine(icao, engine)
    result = _get_tps_thrust(icao, selected, oat, altitude, **options)
    if result is not None and selected != engine:
        return dict(result, provisional=True, engine_fallback=True,
                    requested_engine=str(engine), substituted_engine=selected,
                    source_note='CFM56-5 substitute table for this aircraft; approximate')
    return result


def _get_tps_thrust(icao, engine, oat, altitude, **options):
    if (icao or '').upper() in {
        'B752', 'B753', 'B762', 'B763', 'B764',
        'B752F', 'B753F', 'B762F', 'B763F', 'B764F', 'B75F', 'B76F',
    }:
        # Operator policy: no fixed derates. Preserve selected temperature
        # and all condition inputs, even when the upstream rating is TO1/TO2.
        return get_takeoff_thrust(icao, engine, oat, altitude,
                                  **dict(options, derate=None))
    result = get_takeoff_thrust(icao, engine, oat, altitude, **options)
    # The captured A319 CFM56-5B7 grid begins at 10C. For cold TOGA only,
    # extend the local 10C-to-15C slope down to actual OAT. Keep this narrow:
    # FLEX and unknown engines still fail closed, and retain internal source
    # metadata so the extrapolation can be replaced when cold data is run.
    _engine_key = str(engine or '').upper().replace('-', '').replace(' ', '')
    try:
        _cold_a319_cfm = ((icao or '').upper() == 'A319'
                          and 'CFM565B7' in _engine_key
                          and float(oat) < 10
                          and options.get('assumed_temp') is None
                          and not options.get('derate'))
    except (TypeError, ValueError):
        _cold_a319_cfm = False
    if result is None and _cold_a319_cfm:
        cold_edge = get_takeoff_thrust(icao, engine, 10, altitude, **options)
        next_sample = get_takeoff_thrust(icao, engine, 15, altitude, **options)
        if (cold_edge is not None and next_sample is not None
                and cold_edge.get('param') == next_sample.get('param')):
            slope = (float(next_sample['value']) - float(cold_edge['value'])) / 5.0
            value = float(cold_edge['value']) + slope * (float(oat) - 10.0)
            return dict(cold_edge, value=round(value, 1), extrapolated=True,
                        extrapolated_from_c=(10, 15),
                        source_note='cold TOGA extrapolated from captured 10C-15C slope')
    if result is not None or not options.get('derate'):
        return result
    full_options = dict(options, assumed_temp=None, derate=None)
    full = get_takeoff_thrust(icao, engine, oat, altitude, **full_options)
    if full is None or full.get('param') != 'EPR':
        return None
    return dict(full, full_to_fallback=True)
