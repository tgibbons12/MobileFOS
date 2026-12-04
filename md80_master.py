"""One authoritative CCI MD80 TOW-CG/loading plan for TPS, WBD and aircraft."""
import math,random,re
from datetime import datetime,timezone
from md80_balance import plan,PAX_KG
MODEL='rotate-md80-xp11-v1'

def from_ofp(root):
    units=(root.findtext('params/units') or '').lower()
    if units not in ('lbs','lb','kg','kgs'):raise ValueError('Unknown OFP weight units')
    factor=1 if units in ('lbs','lb') else 2.20462262
    record=dict(id=None,dep_date=datetime.fromtimestamp(int(root.findtext('times/sched_out')),timezone.utc).date().isoformat(),
        flight_number=root.findtext('general/flight_number'),origin=root.findtext('origin/icao_code'),destination=root.findtext('destination/icao_code'))
    for key,path in [('planned_cargo_lbs','weights/cargo'),('planned_pax','weights/pax_count'),('pax_weight_lbs','weights/pax_weight'),('planned_zfw_lbs','weights/est_zfw'),('planned_fuel_lbs','fuel/plan_ramp')]:
        record[key]=round(float(root.findtext(path))*(1 if key=='planned_pax' else factor))
    return build(record,root.findtext('aircraft/icaocode'))

def build(record,aircraft):
    ac=str(aircraft).upper().replace('-','')
    if not (ac.startswith('MD8') or ac=='S80'):raise ValueError('MD80 master plan requires MD80')
    number=str(record.get('flight_number') or '');match=re.search(r'(\d+)$',number)
    if not match:raise ValueError('MD80 flight identity incomplete')
    number=str(int(match[1]));day=str(record.get('dep_date') or '')
    for fmt in ('%m/%d/%y','%m/%d/%Y','%Y-%m-%d'):
        try:day=datetime.strptime(day,fmt).date().isoformat();break
        except ValueError:pass
    datetime.strptime(day,'%Y-%m-%d')
    names=('planned_pax','planned_cargo_lbs','pax_weight_lbs','planned_zfw_lbs','planned_fuel_lbs')
    try:values=[float(record[k]) for k in names]
    except (KeyError,TypeError,ValueError):raise ValueError('Complete MD80 master load required') from None
    if any(not math.isfinite(v) or v<0 for v in values):raise ValueError('MD80 load incomplete')
    pax,cargo,paxweight,zfw,fuel=values
    if pax!=int(pax) or zfw<=0 or paxweight<=0:raise ValueError('MD80 load invalid')
    identity=':'.join((ac,number,str(record['origin']),str(record['destination']),day))
    reach=plan(int(pax),cargo,fuel,8,tolerance=100)
    low=math.ceil(max(8.,reach['attainable_min'])*10-1e-8)
    high=math.floor(min(19.,reach['attainable_max'])*10+1e-8)
    if low>high:raise ValueError('No MD80 loading solution in approved 8–19% TOW CG band')
    candidates=list(range(low,high+1))
    random.Random(identity+':master-tow-v1').shuffle(candidates)
    for candidate in candidates:
        target=candidate/10
        try:solution=plan(int(pax),cargo,fuel,target);break
        except ValueError:continue
    else:raise ValueError('No reproducible MD80 master CG in approved band')
    zones=dict(zip(('F1','F2','A1','A2'),(v*2.20462262 for v in solution['bins'])))
    planned=dict(pax_count=int(pax),cargo_lbs=cargo,forward_lbs=zones['F1']+zones['F2'],aft_lbs=zones['A1']+zones['A2'],
        zfw_lbs=zfw,pax_weight_lbs=paxweight,fuel_lbs=fuel,zones_lbs=zones)
    instructions=dict(model=MODEL,pax_fwd=solution['fwd'],pax_aft=solution['aft'],pax_weight_kg=PAX_KG,
        cargo_kg=dict(zip('ABCD',solution['bins'])),fuel_kg=list(solution['tanks']),target_tow_cg=target)
    return dict(schema_version=3,revision=1,leg_id=record.get('id'),aircraft=ac,aircraft_family=ac,
        flight_number=number,origin=record['origin'],destination=record['destination'],departure_date=day,
        aim_cg=dict(basis='TOW',unit='percent_mac',value=target,selection_band={'min':8.,'max':19.}),
        apply_loading=False,envelope_validation='required_before_loading',
        cci_planned_balance={'tow_cg_percent_mac':target,'method':MODEL},
        wbd_load=dict(schema_version=2,unit='lb',planned=planned,actual={**planned,'expected_zfw_lbs':zfw},
            planned_document_unchanged=True,policy='cci_master_exact',instructions=instructions))
