"""Select a complete custom TPS result or preserve the complete SimBrief row.

This validates result completeness and input identity, not the underlying AFM
math. Only a finished calculator may supply verified component results. The
current field/climb-only calculator deliberately cannot pass this contract.
"""
from copy import deepcopy
import math

REQUIRED_LIMITS=('field','climb','obstacle','brake_energy','tire_speed','structural','landing')
REQUIRED_CHECKS=('minimum_control','speed_schedule','thrust','configuration')
CONTEXT_KEYS=('flight_key','release_revision','aircraft_icao','model','runway',
    'weight_lbs','oat_c','pressure_altitude_ft','headwind_kts','slope_percent',
    'surface','bleed','anti_ice','tora_ft','toda_ft','asda_ft','lineup')


def _number(value):
    if isinstance(value,bool):return None
    try:
        result=float(value)
        return result if math.isfinite(result) else None
    except (TypeError,ValueError,OverflowError):return None


def _rating(value):
    return str(value).upper().replace('D-','').replace('-','').strip()


def resolve_b737_takeoff(simbrief_row, custom_result=None, expected_context=None):
    """Apply one full custom result, or fall back atomically to SimBrief.

    There is no weight/SEL margin gate. Exactly at a calculated weight limit is
    allowed, and a valid selected temperature can be arbitrarily close to OAT.
    Partial charts, stale conditions, missing verified limits or invalid speed/
    thrust data preserve all original flap/rating/SEL/MTOW/speed fields together.
    SimBrief validity flags are preserved; fallback does not certify that row.
    """
    original=deepcopy(simbrief_row)
    def fallback(reason):
        return dict(original,_b737_performance_source='SIMBRIEF',
            _b737_custom_fallback_reason=reason,_b737_flaps1_decision='simbrief_fallback')
    if not isinstance(custom_result,dict):return fallback('custom_data_unavailable')
    if (custom_result.get('complete_takeoff_analysis') is not True
            or custom_result.get('status')!='complete'
            or custom_result.get('unresolved_limits')!=[]):
        return fallback('custom_analysis_incomplete')
    if (not isinstance(expected_context,dict)
            or any(k not in expected_context or expected_context[k] is None for k in CONTEXT_KEYS)):
        return fallback('missing_input_context')
    if custom_result.get('context')!=expected_context:return fallback('custom_input_context_mismatch')
    if str(expected_context['runway'])!=str(original.get('id')):
        return fallback('source_runway_mismatch')
    numbers={k:_number(expected_context[k]) for k in ('weight_lbs','oat_c',
        'pressure_altitude_ft','headwind_kts','slope_percent','tora_ft','toda_ft','asda_ft')}
    if any(v is None for v in numbers.values()) or min(numbers[k] for k in
            ('weight_lbs','tora_ft','toda_ft','asda_ft'))<=0:
        return fallback('invalid_input_context')
    if custom_result.get('units')!={'weight':'LB','row_max_weight':'1000LB','speed':'KIAS','thrust':'PERCENT_N1'}:
        return fallback('custom_units_unverified')
    row=custom_result.get('runway')
    if not isinstance(row,dict) or row.get('id')!=original.get('id'):
        return fallback('missing_custom_runway')
    required=('flaps','thr','flex','max_weight','limit_code','v1','vr','v2','n1','n1_pack_off')
    if any(k not in row for k in required):return fallback('missing_custom_output')
    rating=_rating(row['thr']);flaps=str(row['flaps']).lstrip('0')
    if rating not in ('TO','TO1','TO2') or flaps not in ('1','5') or row.get('improved'):
        return fallback('unsupported_custom_configuration')
    limits=custom_result.get('limits')
    if not isinstance(limits,dict):return fallback('missing_custom_limits')
    caps=[]
    for name in REQUIRED_LIMITS:
        item=limits.get(name)
        if not isinstance(item,dict) or item.get('verified') is not True or not item.get('source'):
            return fallback('missing_verified_'+name+'_limit')
        cap=_number(item.get('limit_lbs'))
        if cap is None or cap<=0:return fallback('invalid_'+name+'_limit')
        applicable=(_rating(item.get('rating'))==rating and str(item.get('flaps')).lstrip('0')==flaps)
        if name in ('structural','landing') and item.get('rating')=='ALL' and item.get('flaps')=='ALL':
            applicable=True
        if not applicable:return fallback('custom_limit_configuration_mismatch')
        caps.append(cap)
    checks=custom_result.get('checks',{})
    if not isinstance(checks,dict) or any(checks.get(k) is not True for k in REQUIRED_CHECKS):
        return fallback('custom_checks_incomplete')
    mtow=_number(row['max_weight'])
    if mtow is None or mtow<=0 or mtow*1000>min(caps)+1e-7:
        return fallback('invalid_custom_mtow')
    if numbers['weight_lbs']>mtow*1000:return fallback('custom_weight_limit_exceeded')
    speeds=[_number(row[k]) for k in ('v1','vr','v2')]
    if any(v is None or v<=0 or not v.is_integer() for v in speeds) or speeds!=sorted(speeds):
        return fallback('invalid_custom_speeds')
    thrust=[_number(row[k]) for k in ('n1','n1_pack_off')]
    if any(v is None or not 0<v<=101.5 for v in thrust):return fallback('invalid_custom_thrust')
    mode=custom_result.get('thrust_mode')
    if mode=='ASSUMED':
        selected=_number(row['flex']);maximum=_number(custom_result.get('maximum_assumed_temperature_c'))
        if (custom_result.get('assumed_temperature_validated') is not True
                or selected is None or maximum is None
                or not numbers['oat_c']<=selected<=maximum):
            return fallback('custom_assumed_temperature_unverified')
    elif mode=='FULL':
        if row['flex'] not in (None,'','MAX','TOGA'):return fallback('inconsistent_custom_full_thrust')
    else:return fallback('missing_custom_thrust_mode')
    # Every critical performance field comes from the same validated result.
    result=deepcopy(original)
    result.update(deepcopy(row))
    result.update(_b737_performance_source='CUSTOM',_b737_flaps1_decision='custom_complete',
                  _b737_original_simbrief=original,_b737_custom_provenance=deepcopy(custom_result))
    return result
