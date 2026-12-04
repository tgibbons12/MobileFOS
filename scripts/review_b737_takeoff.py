"""Read-only rating comparison using a saved OFP and captured FPPM charts."""
import argparse
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from b737_field_climb import analyze_b737_field_climb


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('ofp',type=Path)
    parser.add_argument('--runway')
    parser.add_argument('--ng-based-max',action='store_true')
    parser.add_argument('--use-source-wind',action='store_true')
    parser.add_argument('--json',action='store_true')
    parser.add_argument('--anti-ice',choices=['OFF','ENGINE','ENGINE_WING'])
    args=parser.parse_args();root=ET.parse(args.ofp).getroot()
    icao=root.findtext('aircraft/icaocode')
    if icao!='B738' and not (icao=='B38M' and args.ng_based_max):
        raise SystemExit('Source supports standard B738; the NG-based simulator MAX requires its explicit flag.')
    identity=' '.join((root.findtext('aircraft/name') or '',root.findtext('aircraft/engines') or ''))
    if 'SFP' in identity.upper():raise SystemExit('No SFP field/climb chart applicability established.')
    conditions=root.find('tlr/takeoff/conditions')
    if conditions is None:raise SystemExit('Missing takeoff conditions')
    selected=args.runway or conditions.findtext('planned_runway')
    runway=next((r for r in root.findall('tlr/takeoff/runway') if r.findtext('identifier')==selected),None)
    if runway is None:raise SystemExit('Selected runway has no source data')
    def value(node,path):
        text=node.findtext(path)
        return None if text is None or not text.strip() else float(text)
    weight=value(conditions,'planned_weight')
    oat=value(conditions,'temperature');qnh=value(conditions,'altimeter')
    elevation=value(runway,'elevation')
    pa=None if qnh is None or elevation is None else elevation+(29.92-qnh)*1000
    source_wind=value(runway,'headwind_component')
    wind=source_wind if args.use_source_wind else min(0,source_wind) if source_wind is not None else None
    mlw=value(root,'weights/max_ldw');burn=value(root,'fuel/enroute_burn')
    landing=mlw+burn if mlw is not None and burn is not None else None
    if any(v is None for v in (weight,oat,pa,wind)):
        raise SystemExit('Missing weight, OAT, altimeter, elevation or wind input.')
    bleed=runway.findtext('bleed_setting','').upper()
    if bleed not in ('ON','OFF'):raise SystemExit('Missing or unsupported bleed configuration.')
    anti_ice=args.anti_ice or runway.findtext('anti_ice_setting','').upper()
    if anti_ice not in ('OFF','ENGINE','ENGINE_WING'):
        raise SystemExit('Anti-ice state is ambiguous; specify --anti-ice explicitly.')
    checks=[]
    for rating in ('TO','TO1','TO2'):
        checks.append(analyze_b737_field_climb(rating,weight,oat,pa,
            value(runway,'length_tora'),value(runway,'length_toda'),value(runway,'length_asda'),
            headwind_kts=wind,slope_percent=value(runway,'gradient'),
            structural_mtow_lbs=value(root,'weights/max_tow_struct'),
            landing_limited_tow_lbs=landing,
            surface=conditions.findtext('surface_condition','').upper(),
            packs_off=bleed=='OFF',anti_ice=anti_ice))
    result={'aircraft_icao':icao,'ng_based_max_adaptation':icao=='B38M',
            'runway':selected,'weight_lbs':weight,'actual_oat_c':oat,
            'pressure_altitude_ft':pa,'headwind_kts_used':wind,
            'lineup':'90_DEG','common_rating_authorized':False,'checks':checks}
    if args.json:print(json.dumps(result,indent=2))
    else:
        print('Partial field/climb review; not a complete takeoff validation.')
        print(f'RWY {selected}, {weight:.0f} lb, actual OAT {oat:g} C, PA {pa:.0f} ft; wind {wind:g} kt')
        print('RATING    FIELD LB   CLIMB LB   KNOWN CAP LB   HEADROOM LB')
        for check in checks:
            if check['status']=='unavailable':print(check['rating'],check['reason']);continue
            field=('>=' if check['field_limit_is_conservative_lower_bound'] else '')+str(check['field_limit_lbs'])
            print(f"{check['rating']:<6} {field:>10} {check['climb_limit_lbs']:>10} "
                  f"{check['known_limit_lbs']:>14.0f} {check['known_limit_lbs']-weight:>13.0f}")
        print('Obstacle, brake-energy and tire-speed checks remain unresolved. SEL is not recalculated.')

if __name__=='__main__':main()
