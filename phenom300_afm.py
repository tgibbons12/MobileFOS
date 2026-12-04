"""Simulator AFM baseline lookup. PW535E1 applicability is user-directed.

The supplied manual labels PW535E. No manufacturer equivalence is asserted.
No extrapolation, runway wind/slope adjustment, wet-runway landing correction,
obstacle analysis or regulatory landing factor is performed here.
"""
import copy,itertools,json,math
from functools import lru_cache
from pathlib import Path

@lru_cache(maxsize=1)
def tables():return json.loads(Path(__file__).with_name('phenom300_afm_tables.json').read_text())


def interpolate(records,coordinates,field):
    axes=[]
    for key,value in coordinates.items():
        values=sorted(set(r[key] for r in records))
        if not values or value<values[0] or value>values[-1]:return None
        if value in values:axes.append([(value,1.)]);continue
        lo=max(v for v in values if v<value);hi=min(v for v in values if v>value)
        axes.append([(lo,(hi-value)/(hi-lo)),(hi,(value-lo)/(hi-lo))])
    result=0.
    for corner in itertools.product(*axes):
        point={key:item[0] for key,item in zip(coordinates,corner)}
        row=next((r for r in records if all(r[key]==value for key,value in point.items())),None)
        if row is None or row.get(field) is None:return None
        result+=float(row[field])*math.prod(item[1] for item in corner)
    return result


def n1(altitude_ft,temperature_c,ice=False):
    rows=[r for r in tables()['n1'] if r['ice']==ice]
    return interpolate(rows,{'altitude_ft':altitude_ft,'temperature_c':temperature_c},'n1')


def takeoff(altitude_ft,temperature_c,weight_kg,flap='1',ice=False):
    records=[]
    for table in tables()['takeoff']:
        if table['flap']!=str(flap) or table['ice']!=ice:continue
        for row in table['rows']:
            # Cells above the tabulated limiting weight are not valid results.
            if row['limited_weight_kg'] is None or weight_kg>row['limited_weight_kg'] or row['weight_kg']>row['limited_weight_kg']:continue
            record={**row,'altitude_ft':table['altitude_ft']}
            for i,key in enumerate(['v1','vr','v2']):record[key]=row['speeds'][i] if row['speeds'] else None
            record['vfs']=(table.get('vfs') or {}).get(str(row['weight_kg']))
            records.append(record)
    point={'altitude_ft':altitude_ft,'temperature_c':temperature_c,'weight_kg':weight_kg}
    result={key:interpolate(records,point,key) for key in ['distance_m','v1','vr','v2','vfs','limited_weight_kg']}
    return result if all(value is not None for value in result.values()) else None


def landing(altitude_ft,weight_kg,headwind_kt=0,flap='FULL',wingstab_ice=False):
    rows=[r for r in tables()['landing'] if r['flap']==str(flap) and r['wingstab_ice']==wingstab_ice]
    return interpolate(rows,{'altitude_ft':altitude_ft,'weight_kg':weight_kg,'headwind_kt':headwind_kt},'distance_m')


def pressure_altitude(elevation_ft,altimeter_inhg):
    # Standard planning approximation, explicitly identified in the report.
    return float(elevation_ft)+(29.92-float(altimeter_inhg))*1000


def enrich(data):
    result=copy.deepcopy(data)
    engine=str(data.get('engines','')).upper()
    if engine not in {'PW535E','PW535E1'}:return result
    manual={'engine':engine,'e1_assumed':engine=='PW535E1','rows':[]}
    to=result.get('performance',{}).get('takeoff',{});c=to.get('conditions',{})
    for r in to.get('runways',[]):
        try:
            pa=pressure_altitude(r['elevation'],c['altimeter']);value=n1(pa,float(c['temperature']),r.get('anti_ice_setting')=='ON')
        except (KeyError,ValueError,TypeError):continue
        if not r.get('thrust_value') and value is not None:
            r['thrust_value']=f'{value:.1f}';r['thrust_value_id']='N1';r['manual_n1']=True
    selected=next((r for r in to.get('runways',[]) if r.get('identifier')==c.get('planned_runway')),None)
    kg_factor=1/2.2046226218487757 if str(data.get('units','')).lower() in {'lbs','lb'} else 1 if str(data.get('units','')).lower() in {'kg','kgs'} else None
    if selected and kg_factor:
        try:
            pa=pressure_altitude(selected['elevation'],c['altimeter']);target=float(c['temperature']);weight=float(c['planned_weight'])*kg_factor
            manual['pressure_altitude']=pa
            for flap in ['1','2']:
                for offset in [0,5]:
                    temp=target+offset
                    for delta_lb in [-1000,0,1000]:
                        case_weight=weight+delta_lb/2.2046226218487757
                        ice=selected.get('anti_ice_setting')=='ON'
                        values=takeoff(pa,temp,case_weight,flap,ice)
                        row={'temperature':temp,'weight_lb':case_weight*2.2046226218487757,'flap':flap,'weight_delta_lb':delta_lb,'target':offset==0 and delta_lb==0 and flap==selected.get('flap_setting','1'),'n1':n1(pa,temp,ice),'available':bool(values)}
                        if values:row.update(values)
                        manual['rows'].append(row)
        except (KeyError,ValueError,TypeError):pass
    ld=result.get('performance',{}).get('landing',{});lc=ld.get('conditions',{})
    lr=next((r for r in ld.get('runways',[]) if r.get('identifier')==lc.get('planned_runway')),None)
    if lr and kg_factor:
        try:
            pa=pressure_altitude(lr['elevation'],lc['altimeter']);weight=float(lc['planned_weight'])*kg_factor
            # Separate zero-wind/dry baseline. Never replace the supplied wet result.
            distance=landing(pa,weight,0,lc.get('flap_setting','FULL'),False)
            if distance is not None:manual['landing']={'distance_m':distance,'weight_lb':weight*2.2046226218487757,'pressure_altitude':pa}
        except (KeyError,ValueError,TypeError):pass
    result['manual_performance']=manual
    return result


def draw_manual_page(form,data):
    manual=data.get('manual_performance')
    if not manual:return
    f=form;f.next();f.identity();f.text(306,708,'PERFORMANCE DATA — AFM BASELINE',12,align='center')
    f.para(20,681,'AFM-2664 PW535E tables. PW535E1 applicability is a user-directed simulator assumption. Values below are interpolated manual baselines, separate from runway-adjusted XML results.',572,9)
    f.para(20,635,'TAKEOFF: dry runway, zero wind/slope, ATR OFF, no clearway/stopway or obstacle analysis. Pressure altitude uses the standard elevation/altimeter approximation. Distances converted from metres; weights converted from kg.',572,9)
    xs=[20,70,140,215,270,315,360,405,455]
    for x,label in zip(xs,['Temp C','TOW lb','T/O ft','N1 %','V1','VR','V2','VFS','Table limit lb']):f.text(x,578,label,8,'Helvetica-Bold')
    y=552
    for row in manual.get('rows',[]):
        vals=[f"{row['temperature']:.0f}",f"{row['weight_lb']:.0f}",f"{math.ceil(row['distance_m']/0.3048)}",'-' if row['n1'] is None else f"{row['n1']:.1f}",*[str(math.ceil(row[key])) for key in ['v1','vr','v2','vfs']],str(math.floor(row['limited_weight_kg']*2.2046226218487757))]
        for x,value in zip(xs,vals):f.text(x,y,value,9)
        y-=24
    if not manual.get('rows'):f.text(20,y,'No in-range manual takeoff grid available for these conditions.',9)
    f.text(20,330,'LANDING — DRY, ZERO-WIND UNFACTORED BASELINE',10,'Helvetica-Bold')
    ld=manual.get('landing')
    if ld:f.para(20,306,f"Weight {ld['weight_lb']:.0f} lb; approximate pressure altitude {ld['pressure_altitude']:.0f} ft; unfactored distance {math.ceil(ld['distance_m']/0.3048)} ft.",572,10)
    else:f.para(20,306,'No in-range manual landing grid available for these conditions.',572,9)
    f.para(20,264,'Landing baseline assumes dry pavement, zero slope, ISA/no SAT effect, no VREF overspeed or drag index and WINGSTAB OFF. Regulatory factors, wet/contaminated corrections and climb/structural-limit/shaded-cell checks are not included. Retain the supplied XML landing result for its stated conditions.',572,9)
    f.para(20,183,'N1: AFM 5-10, static TO mode at 0 KIAS. Takeoff baseline: 5-15. Landing baseline: 5-25. Linear interpolation is used within populated grid cells; speeds/distances round upward. Missing cells and values outside the source envelope are not extrapolated.',572,8)
    f.footer()
