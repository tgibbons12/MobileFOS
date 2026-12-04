"""Rating-specific normal dry flap-1 FPPM field/climb chart checks.

These are partial simulator engineering checks, not a complete runway MTOW,
obstacle analysis, assumed-temperature authorization or actual-MAX dataset.
No extrapolation is used. Source curves are vector traces, not fitted thrust
ratios. The runtime has no dependency on PDF tools or external services.
"""
from functools import lru_cache
import json
import math
from pathlib import Path


@lru_cache(maxsize=1)
def _data():
    with Path(__file__).with_name('b737_field_climb_tables.json').open() as f:
        return json.load(f)


def _number(value):
    try:
        v=float(value)
        return v if math.isfinite(v) else None
    except (TypeError,ValueError,OverflowError):
        return None


def _bracket(points, value):
    axis=sorted(set(points))
    if not axis or value<axis[0] or value>axis[-1]:return None
    if value in axis:return [(value,1.0)]
    for a,b in zip(axis,axis[1:]):
        if a<value<b:
            f=(value-a)/(b-a);return [(a,1-f),(b,f)]
    return None


def _curve(points, value):
    bracket=_bracket([p[0] for p in points],value)
    if not bracket:return None
    values=dict(points)
    return sum(values[x]*f for x,f in bracket)


def _atmosphere(curves, pa, oat):
    curves={int(k):v for k,v in curves.items()}
    bracket=_bracket(curves,pa)
    if not bracket:return None
    result=0
    for alt,f in bracket:
        value=_curve(curves[alt],oat)
        if value is None:return None
        result+=f*value
    return result


def _guide_transform(guides, reference_length, condition):
    if condition==0:return reference_length
    mapping={g['reference_length_m']:g['points'] for g in guides}
    bracket=_bracket(mapping,reference_length)
    if not bracket:return None
    result=0
    for ref,f in bracket:
        value=_curve(mapping[ref],condition)
        if value is None:return None
        result+=f*value
    return result


def _bleed_correction(chart,packs_off,anti_ice):
    delta=chart['packs_off_add_kg'] if packs_off else 0
    if anti_ice=='ENGINE':delta-=chart['engine_ai_sub_kg']
    elif anti_ice=='ENGINE_WING':delta-=chart['engine_wing_ai_sub_kg']
    return delta


def analyze_b737_field_climb(rating, weight_lbs, temperature_c,
                             pressure_altitude_ft, tora_ft, toda_ft, asda_ft,
                             headwind_kts=0, slope_percent=0, packs_off=False,
                             anti_ice='OFF', lineup='90_DEG', surface='DRY',
                             structural_mtow_lbs=None, landing_limited_tow_lbs=None):
    """Calculate separate field/climb limits from the rating's own charts.

    ASDA/TORA/TODA must be declared available distances after any NOTAM cuts.
    No clearway or stopway credit: use the shortest corrected distance.
    90_DEG line-up: TORA/TODA -35 ft; ASDA -86 ft (FPPM 1.1.1).
    180_DEG line-up: TORA/TODA -64 ft; ASDA -115 ft. NONE is an explicit
    caller assertion that line-up allowance has already been accounted for.
    Climb curves are reduced to <=50 kg vertical deviation from source and
    a 50 kg reduction compensates for that measured simplification error.
    Field curves keep every source vector point. Final component limits round
    down to whole pounds. Chart values remain approximate, partial results.
    """
    rating=str(rating).upper().strip().replace('D-','').replace('-','')
    values=list(map(_number,(weight_lbs,temperature_c,pressure_altitude_ft,
        tora_ft,toda_ft,asda_ft,headwind_kts,slope_percent)))
    unsupported=['obstacle','brake_energy','tire_speed','structural','landing_weight']
    result={'rating':rating,'configuration':'1','surface':str(surface).upper(),
            'complete_takeoff_analysis':False,'unresolved_limits':unsupported,
            'assumed_temperature_validated':False,'status':'unavailable'}
    def fail(reason):return dict(result,reason=reason)
    if rating not in _data()['ratings']:return fail('unsupported_rating')
    if str(surface).upper()!='DRY':return fail('unsupported_surface')
    if any(v is None for v in values):return fail('missing_or_invalid_input')
    weight,oat,pa,tora,toda,asda,wind,slope=values
    if weight<=0 or min(tora,toda,asda)<=0:return fail('invalid_weight_or_distance')
    if not isinstance(packs_off,bool):return fail('invalid_bleed_configuration')
    if anti_ice not in ('OFF','ENGINE','ENGINE_WING'):return fail('unsupported_anti_ice')
    if lineup not in ('90_DEG','180_DEG','NONE'):return fail('unsupported_lineup')
    known_caps={}
    for name,value in [('structural',structural_mtow_lbs),('landing_weight',landing_limited_tow_lbs)]:
        if value is not None:
            cap=_number(value)
            if cap is None or cap<=0:return fail('invalid_'+name+'_limit')
            known_caps[name]=cap
            unsupported.remove(name)
    entry=_data()['ratings'][rating];field=entry['field'];climb=entry['climb']
    for chart in (field,climb):
        max_temp=_curve(chart['environment'],pa)
        if max_temp is None or oat>max_temp:return fail('outside_environmental_envelope')
    line_adjust={'90_DEG':(35,86),'180_DEG':(64,115),'NONE':(0,0)}[lineup]
    usable=min(tora-line_adjust[0],toda-line_adjust[0],asda-line_adjust[1])*0.3048
    if not 1200<=usable<=4200:return fail('field_length_outside_chart')
    corrected=_guide_transform(field['slope_guides'],usable,slope)
    if corrected is None:return fail('slope_correction_outside_chart')
    corrected=_guide_transform(field['wind_guides'],corrected,wind)
    if corrected is None or not 1200<=corrected<=4200:return fail('wind_correction_outside_chart')
    ordinate=_atmosphere(field['airport_curves'],pa,oat)
    if ordinate is None:return fail('atmosphere_outside_chart')
    transfers={}
    for points in field['transfer_curves']:
        reference=_curve(points,field['reference_length_m'])
        if reference is None:return fail('invalid_transfer_curve')
        transfers[reference]=points
    bracket=_bracket(transfers,ordinate)
    if not bracket:return fail('reference_ordinate_outside_chart')
    field_kg=0;upper_bound_used=False
    for ref,f in bracket:
        points=transfers[ref]
        limit=_curve(points,corrected)
        if limit is None and corrected>points[-1][0] and points[-1][1]==88000:
            # Beyond a source curve's 88-ton top: retain that conservative
            # lower bound, without extending the curve to a higher weight.
            limit=88000;upper_bound_used=True
        if limit is None:return fail('weight_outside_field_chart')
        field_kg+=f*limit
    climb_kg=_atmosphere(climb['curves'],pa,oat)
    if climb_kg is None:return fail('climb_outside_chart')
    field_kg+=_bleed_correction(field,packs_off,anti_ice)
    climb_kg+=_bleed_correction(climb,packs_off,anti_ice)-50
    field_lbs=math.floor(field_kg/0.45359237)
    climb_lbs=math.floor(climb_kg/0.45359237)
    partial=min(field_lbs,climb_lbs)
    return dict(result,status='field_climb_only',field_limit_lbs=field_lbs,
        climb_limit_lbs=climb_lbs,field_climb_limit_lbs=partial,
        field_climb_margin_lbs=partial-weight,
        known_limit_lbs=min([partial]+list(known_caps.values())),
        known_limits_weight_check=weight<=min([partial]+list(known_caps.values())),
        supplied_caps_lbs=known_caps,
        field_climb_weight_check=weight<=partial,
        field_chart_upper_bound_retained=upper_bound_used,
        field_limit_is_conservative_lower_bound=upper_bound_used,
        usable_field_length_m=usable,corrected_field_length_m=corrected,
        pressure_altitude_ft=pa,temperature_c=oat,
        field_source_pdf_page=field['pdf_page'],climb_source_pdf_page=climb['pdf_page'],
        climb_simplification_allowance_kg=50,
        source_file=_data()['source_file'],source_sha256=_data()['source_sha256'])
