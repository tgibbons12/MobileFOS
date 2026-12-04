"""Rebuild value-free layout adaptations from the inspected legacy renderers.

Run from the project root. Changes to legacy renderers require manual review of
these mappings; this script does not introspect or execute those renderers.
Record regeneration in CHANGELOG.md per project rules.
"""
import json
from pathlib import Path
from datetime import datetime, timezone
import shutil

backup_root=Path('.backups')/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
def write_generated(path, text):
 path=Path(path)
 if path.exists():
  if path.read_text()==text:
   return
  target=backup_root/path
  target.parent.mkdir(parents=True,exist_ok=True)
  shutil.copy2(path,target)
 path.parent.mkdir(parents=True,exist_ok=True)
 path.write_text(text)

catalog=json.loads(Path('docs/release_xml_catalog.json').read_text())
nodes={n['path']:n for n in catalog['nodes']}
def section(label,base,fields,br=False,table=False):
 base='/OFP'+('/'+base if base else '')
 result={'path':base,'label':label,'breakBefore':br,'display':'table' if table else 'fields','fields':[]}
 for spec in fields.split():
  tag,sep,custom=spec.partition('=');path=base+'/'+tag
  assert path in nodes,path
  n=nodes[path];fmt='raw'
  if n['semantic_type']=='duration' and n['unit']=='s':fmt='duration_hhmm'
  if n['semantic_type']=='timestamp':fmt='date_time_utc'
  result['fields'].append({'path':path,'label':custom.replace('_',' ') if sep else n['label'],'format':fmt})
 return result
s=section
header=lambda title:s(title,'','general/icao_airline=Airline general/flight_number=Flight general/release=Release origin/icao_code=From destination/icao_code=To aircraft/fin=Fin aircraft/reg=Registration aircraft/icao_code=Aircraft times/sched_out=Scheduled_OUT times/sched_in=Scheduled_IN')
weights=lambda:s('WEIGHTS','weights','est_ramp=RAMP_WT payload=PAYLOAD est_zfw=ZFW max_zfw=MAX_ZFW est_tow=TOW max_tow=MAX_TOW est_ldw=LDW max_ldw=MAX_LDW')
fuel=lambda label,fields:s(label,'fuel',fields)
route=lambda:s('ROUTE / ATC FLIGHT PLAN','atc','flightplan_text=ICAO_Flight_Plan')
nav=lambda label,cols,br=True:s(label,'navlog/fix',cols,br,True)
wind=lambda:s('FORECAST WINDS','navlog/fix','ident=FIX altitude_feet=ALT wind_dir=DIR wind_spd=SPEED oat=OAT',True,True)
crew=lambda:s('DISPATCH / CREW','crew','dx=DISPATCHER cpt=CAPTAIN fo=FIRST_OFFICER')
remarks=lambda:s('REMARKS','general','dx_rmk=DISPATCH_REMARKS sys_rmk=SYSTEM_REMARKS')
alternate=lambda:s('ALTERNATE','alternate','icao_code=AIRPORT route=ROUTE cruise_altitude=ALTITUDE ete=TIME burn=FUEL distance=DIST')
def etops():
 return [s('ETOPS RULE','etops','rule=DIVERSION_RULE',True)]+[s(label,'etops/'+tag,'pos_lat=LAT pos_long=LON elapsed_time=EET est_fob=EST_FOB critical_fuel=CRITICAL_FUEL' if tag=='critical_point' else ('pos_lat_fix=LAT pos_long_fix=LON ' if tag in ['entry','exit'] else 'pos_lat=LAT pos_long=LON ')+'elapsed_time=EET min_fob=MIN_FOB est_fob=EST_FOB etops_condition=SCENARIO div_time=DIV_TIME div_burn=DIV_FUEL div_ice=ICING_FUEL critical_fuel=CRITICAL_FUEL div_altitude=DIV_ALT div_airport/icao_code=DIV_AIRPORT div_airport/distance=DIV_DISTANCE') for tag,label in [('entry','ETOPS ENTRY'),('equal_time_point','EQUAL TIME POINT'),('exit','ETOPS EXIT'),('critical_point','CRITICAL POINT')]]+[s('ETOPS SUITABLE AIRPORTS','etops/suitable_airport','icao_code=AIRPORT suitability_start=WINDOW_START suitability_end=WINDOW_END metar=METAR taf=TAF')]
def weather():return [s(role+' WEATHER',tag,'icao_code=AIRPORT metar=METAR taf=TAF',i==0) for i,(tag,role) in enumerate([('origin','DEPARTURE'),('destination','ARRIVAL'),('alternate','ALTERNATE')])]
def notams():return [s(role+' NOTAMS',tag+'/notam','notam_id=ID date_effective=EFFECTIVE date_expire=EXPIRES notam_text=TEXT',True) for tag,role in [('origin','DEPARTURE'),('destination','ARRIVAL'),('alternate','ALTERNATE')]]
performance=lambda:[s('TAKEOFF CONDITIONS','tlr/takeoff/conditions','airport_icao=AIRPORT planned_runway=RUNWAY planned_weight=WEIGHT wind_direction=WIND_DIR wind_speed=WIND_SPEED temperature=OAT altimeter=ALTIMETER surface_condition=SURFACE',True),s('TAKEOFF RUNWAY DATA','tlr/takeoff/runway','identifier=RWY length_tora=TORA flap_setting=FLAP thrust_setting=THRUST max_weight=MAX_WT speeds_v1=V1 speeds_vr=VR speeds_v2=V2',False,True)]
basefuel='enroute_burn=TRIP contingency=CONT alternate_burn=ALTN reserve=RESERVE etops=ETOPS extra=EXTRA min_takeoff=MIN_TO plan_takeoff=TO_FUEL taxi=TAXI plan_ramp=RLS_FUEL plan_landing=ARR_FUEL'
formats={
 'masterlog':('FLIGHTKEYS (AA)','MASTERLOG.py',11,[header('FLIGHTKEYS DISPATCH RELEASE'),fuel('FUEL REQUIREMENTS',basefuel),weights(),alternate(),s('FLIGHT PROFILE','general','costindex=COST_INDEX initial_altitude=INITIAL_ALT cruise_profile=CRUISE avg_wind_comp=AVG_WIND avg_temp_dev=AVG_TD'),remarks(),route(),nav('NAVIGATION LOG','ident=FIX via_airway=VIA altitude_feet=ALT distance=DIST time_leg=LEG_TIME fuel_plan_onboard=FOB'),crew(),wind()]+etops()+weather()+notams()+performance()),
 'jetplan':('JetPlan','MASTERLOG_JetPlan.py',11,[header('DISPATCH RELEASE'),weights(),fuel('RELEASE FUEL',basefuel),alternate(),remarks(),crew(),s('FLIGHT PLAN','general','route=ROUTE initial_altitude=ALT cruise_tas=TAS costindex=CI',True),nav('TIME / DIST / FUEL','ident=FIX time_leg=TIME distance=DIST fuel_leg=FUEL fuel_plan_onboard=REM_FUEL',False),route(),wind()]+etops()+weather()+notams()+performance()),
 'fos':('FOS','MASTERLOG_FOS.py',11,[header('FOS IFR RELEASE'),fuel('RELEASE SUMMARY','min_takeoff=MIN_TO enroute_burn=TOTAL_BURN plan_ramp=RELEASE_FUEL'),alternate(),route(),nav('NAV LOG','ident=FIX track_mag=MC groundspeed=GS time_leg=TIME distance=DIST fuel_leg=BURN fuel_plan_onboard=FOB',False),weights(),s('PLANNING SUMMARY','general','avg_wind_dir=AVG_WIND_DIR avg_wind_spd=AVG_WIND_SPEED avg_temp_dev=AVG_TD costindex=CI'),fuel('ARPT / FUEL / TIME / DIST',basefuel),remarks(),crew(),wind()]+etops()+weather()+notams()+performance()),
 'hawaiian':('Hawaiian','MASTERLOG_Hawaiian.py',12,[header('HAWAIIAN IFR RELEASE'),alternate(),fuel('RELEASE FUEL SUMMARY','plan_ramp=RAMP_FUEL min_takeoff=MIN_TAKEOFF_FUEL enroute_burn=FUBO'),s('WEIGHT SUMMARY','weights','est_zfw=ZFW est_tow=TAKEOFF_WEIGHT'),route(),wind(),s('PLANNING SUMMARY','general','costindex=COST_INDEX avg_wind_dir=AVG_WIND_DIR avg_wind_comp=AVG_WIND_COMP avg_temp_dev=AVG_TD'),fuel('ARPT / FUEL / TIME / DIST','taxi=TAXI enroute_burn=FUBO reserve=RESERVE contingency=HOLD alternate_burn=ALTN extra=DELAY_CONT min_takeoff=MIN_TAKEOFF_FUEL plan_ramp=RAMP_FUEL plan_landing=PLAN_ARR_FUEL'),s('DELAY / CONT FUEL BREAKDOWN','fuel_extra/bucket','label=ITEM fuel=FUEL time=TIME required=REQUIRED',False,True),remarks(),crew()]+performance()+weather()+notams()),
}
alltemplates=[]
for id,(name,source,size,sections) in formats.items():
 # Translate common release blocks into compact page compositions.
 for block in sections:
  block['width']='full'
  if block['path']=='/OFP':block['display']='grid3'
  elif block['path']=='/OFP/weights':block.update(width='half',display='grid2')
  elif block['path']=='/OFP/fuel':
   block['display']='grid3' if len(block['fields'])<=3 else ('fields' if id in {'fos','hawaiian'} else 'grid2')
   if len(block['fields'])>3:block['width']='half'
  elif block['path']=='/OFP/alternate':block.update(width='half',display='grid2')
  elif block['path']=='/OFP/crew':block['display']='inline'
  elif block['path']=='/OFP/general' and 'SUMMARY' in block['label'] or block['label']=='FLIGHT PROFILE':block.update(width='half',display='grid2')
  elif block['path'] in {'/OFP/etops/entry','/OFP/etops/equal_time_point','/OFP/etops/exit','/OFP/etops/critical_point'}:block.update(width='half',display='grid2')
  elif block['path']=='/OFP/tlr/takeoff/conditions':block['display']='grid3'
 layout={'version':1,'name':name+' custom','presentation':{'fontSize':size},'sections':sections}
 template={'id':id,'label':name,'source':source,'description':'Editable XML-backed adaptation of '+name+'. Main section order and labels follow inspected renderer code; typography and pagination are approximate.','limitations':['Calculated summaries, signatures, operator configuration, maps, generated performance PDFs and DECS attachments are not converted.','Source XML values are shown without reproducing legacy calculations or fixed-width page composition.']+(['The existing Hawaiian format has no dedicated ETOPS page; add ETOPS sections from the field library if wanted.'] if id=='hawaiian' else []),'layout':layout}
 write_generated('release-builder/templates/'+id+'.json',json.dumps(layout,indent=2)+'\n')
 alltemplates.append(template)
write_generated('release-builder/templates.js','window.RELEASE_TEMPLATES = '+json.dumps(alltemplates,separators=(',',':')).replace('<','\\u003c')+';\n')
print([(t['label'],len(t['layout']['sections'])) for t in alltemplates])
