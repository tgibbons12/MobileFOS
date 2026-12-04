"""North Jet release generator, selectable alongside AA, FOS and JetPlan."""
import json
import re
import textwrap
import northjet_reference
import phenom300_afm
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable, Preformatted

NORTH_JET_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 380">\n  <title>North Jet</title>\n  <g fill="#B4142D">\n    <path d="M350 170 465 85 505 110 610 30 710 120 745 98 850 170\n             766 137 745 115 741 137 755 170\n             705 150 610 48 608 88 680 170\n             590 137 548 167 586 105\n             457 166 495 117 466 102 451 140 432 134Z"/>\n  </g>\n  <text x="600" y="300" fill="#424449" font-family="Arial, Helvetica, sans-serif"\n    font-size="130" font-weight="700" font-style="italic" letter-spacing="5" text-anchor="middle">NORTH JET</text>\n</svg>\n'
STYLE = ParagraphStyle('body', fontName='Helvetica', fontSize=9, leading=12)
SMALL = ParagraphStyle('small', parent=STYLE, fontSize=7, leading=10)



def parse_briefing(root):
    """Preserve every source NOTAM and its validity fields, grouped for presentation."""
    stations=[]
    for section in ['origin','destination','alternate','takeoff_alternate','enroute_alternate']:
        node=root.find(section)
        if node is None:continue
        code=(node.findtext('icao_code') or '').strip()
        if not code:continue
        station={'airport':code,'name':(node.findtext('name') or '').strip(),
                 'metar':(node.findtext('metar') or '').strip(),
                 'taf':(node.findtext('taf') or '').strip(),
                 'atis':[(n.findtext('message') or n.text or '').strip() for n in node.findall('atis')], 'notams':[]}
        for n in node.findall('notam'):
            station['notams'].append(notam_record(n,code))
        stations.append(station)
    extra={'airport':'ENROUTE / ADDITIONAL','name':'','metar':'','taf':'','notams':[]}
    for node in root.findall('notams/notamdrec'):
        record=notam_record(node,'')
        match=next((station for station in stations if station['airport']==record['airport']),extra)
        match['notams'].append(record)
    if extra['notams']:stations.append(extra)
    sigmets=root.findall('weather/sigmets/sigmet') or root.findall('sigmets/sigmet')
    if sigmets:
        stations.append({'airport':'ENROUTE SIGMETs','name':'','metar':'','taf':'','notams':[],
                         'sigmets':[{key:(n.findtext(key) or '').strip() for key in ['fir','id','hazard','text']} for n in sigmets]})
    return stations


def notam_record(node, airport):
    def get(*keys):
        return next(((node.findtext(key) or '').strip() for key in keys if (node.findtext(key) or '').strip()),'')
    body=get('notam_report','notam_text','notam_raw')
    subject=get('notam_qcode_subject').upper()
    if re.search(r'\b(ILS|VOR|NDB|DME|GPS|RNAV|IAP|LOC|PAPI)\b',subject+' '+body):category='NAV'
    elif re.search(r'\b(RWY|RUNWAY)\b',subject+' '+body):category='RUNWAY'
    else:category='MISC'
    return {'airport':get('location_icao','icao_id') or airport,'id':get('notam_id'),
            'effective':get('date_effective','notam_effective_dtg'),
            'expires':get('date_expire','notam_expire_dtg'),
            'estimated':get('date_expire_is_estimated'),
            'schedule':get('notam_schedule'),'body':body,'category':category}


def _nav_number(record,key,width=0):
    try:return f'{round(float(record.get(key,""))):0{width}d}'
    except (TypeError,ValueError):return '-'


def _nav_time(value):
    try:
        minutes=max(0,int(float(value)))//60
        return f'{minutes//60:02d}:{minutes%60:02d}'
    except (TypeError,ValueError):return '-'


def _coordinate(value,latitude):
    try:
        v=float(value)
        if abs(v)>(90 if latitude else 180):return '-'
        # Round total tenths of a minute first, carrying into degrees correctly.
        tenths=round(abs(v)*600);degrees,minutes=divmod(tenths,600)
        hemisphere=('N' if v>=0 else 'S') if latitude else ('E' if v>=0 else 'W')
        return f'{hemisphere}{degrees:0{2 if latitude else 3}d}{minutes:03d}'
    except (TypeError,ValueError):return '-'


def navlog_table(nav, data):
    style=ParagraphStyle('navlog',fontName='Courier',fontSize=8,leading=11)
    header=('FIX     FIR/FREQ ETA  RTE      WIND TAS MCS TCS  MH   BURN REM NM   FUEL\n'
            'COORD            ATA  FL     TP/DV  GS LEG  ETE  SH   ACTL REM TM   ACTL\n'
            'MORA (FT)                                 CUM TIME\n'+'-'*85)
    rows=[[Preformatted(header,style)]]
    for i,r in enumerate(nav):
        try:
            rem_dist=str(round(sum(float(n['distance']) for n in nav[i+1:])))
        except (KeyError,TypeError,ValueError):rem_dist='-'
        try:rem_time=_nav_time(float(data.get('ete_seconds',''))-float(r.get('time_total','')))
        except (TypeError,ValueError):rem_time='-'
        wind=_nav_number(r,'wind_dir',3)+'/'+_nav_number(r,'wind_spd',2)
        temp=_nav_number(r,'oat')+'/'+_nav_number(r,'oat_isa_dev')
        coords=_coordinate(r.get('pos_lat',''),True)+' '+_coordinate(r.get('pos_long',''),False)
        ident=r.get('ident','-') or '-';via=r.get('via_airway','-') or '-'
        freq=r.get('frequency') or r.get('fir_crossing') or ''
        first=f"{ident[:7]:<7} {freq[:8]:<8} .... {via[:6]:<6} {wind:>7} {_nav_number(r,'true_airspeed'):>3} {_nav_number(r,'track_mag',3):>3} {_nav_number(r,'track_true',3):>3} {_nav_number(r,'heading_mag',3):>3} {_nav_number(r,'fuel_totalused',6):>6} {rem_dist:>6} {_nav_number(r,'fuel_plan_onboard',6):>6}"
        try:fl=f"{float(r.get('altitude_feet',''))/100:03.0f}"
        except (TypeError,ValueError):fl='-'
        second=f"{coords:<16} .... {fl:<6} {temp:>7} {_nav_number(r,'groundspeed'):>3} {_nav_number(r,'distance'):>3} {_nav_time(r.get('time_leg','')):>5} {_nav_number(r,'shear'):>3} ...... {rem_time:>6} ......"
        third=f"MORA {_nav_number(r,'mora'):>6} FT                  CUM {_nav_time(r.get('time_total',''))}"
        details=[]
        if len(ident)>7:details.append('FIX '+ident)
        if len(via)>6:details.append('ROUTE '+via)
        if len(freq)>8:details.append('FIR/FREQ '+freq)
        lines=[first,second,third]+[line for detail in details for line in textwrap.wrap(detail,85)]+['-'*85]
        rows.append([Preformatted('\n'.join(lines),style)])
    if not nav:rows.append([Preformatted('No navigation fixes supplied.',style)])
    result=Table(rows,colWidths=[540],repeatRows=1,hAlign='LEFT')
    result.setStyle(TableStyle([('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),0),('TOPPADDING',(0,0),(-1,-1),2),('BOTTOMPADDING',(0,0),(-1,-1),4)]))
    return result


def _brief_date(value):
    for fmt in ['%Y-%m-%dT%H:%M:%SZ','%Y%m%d%H%M']:
        try:
            date=datetime.strptime(value,fmt)
            return date.strftime('%d%b%y %H%M'+('%S' if date.second else '')+'Z').upper()
        except ValueError:continue
    return value


def save_briefing_pdf(filename,data):
    """Portrait Helvetica weather/NOTAM pages following the supplied NetJets example."""
    story=[]
    body=ParagraphStyle('briefing-body',fontName='Helvetica',fontSize=9,leading=12,spaceAfter=9)
    label=ParagraphStyle('briefing-label',parent=body,spaceBefore=8,spaceAfter=8,keepWithNext=True)
    station_style=ParagraphStyle('station',parent=body,fontSize=10,leading=13,alignment=1,spaceAfter=12,keepWithNext=True)
    identifier=ParagraphStyle('notam-id',parent=body,spaceAfter=2,keepWithNext=True)
    def paragraph(text,style=body):return Paragraph(escape(text).replace('\n','<br/>'),style)
    def page(canvas,doc):
        canvas.saveState();canvas.setFont('Helvetica',8)
        canvas.drawString(36,754,f"Tail No.: {data.get('registration') or '-'}    Dep: {data.get('departure') or '-'}    Dest: {data.get('destination') or '-'}    1st Alt: {data.get('alternate') or '-'}")
        canvas.setFont('Helvetica-Bold',10);canvas.drawCentredString(306,736,'WEATHER and NOTAMs')
        canvas.setFont('Helvetica',7);canvas.drawString(36,27,'North Jet Flight Release');canvas.drawRightString(576,27,f'Briefing: {doc.page}');canvas.restoreState()
    for index,station in enumerate(data.get('briefing',[])):
        if index:story.append(PageBreak())
        story.append(paragraph(station['airport']+(' / '+station['name'] if station['name'] else ''),station_style))
        if station['metar']:story.append(paragraph('(1) '+station['metar']))
        if station['taf']:story.append(paragraph('(2) '+station['taf']))
        for atis in station.get('atis',[]):
            if atis:story.append(paragraph('ATIS: '+atis))
        for sigmet in station.get('sigmets',[]):
            story.append(paragraph('SIGMET '+sigmet['fir']+' '+sigmet['id']+' '+sigmet['hazard'],identifier))
            story.append(paragraph(sigmet['text']))
        for category in ['RUNWAY','NAV','MISC']:
            records=[n for n in station['notams'] if n['category']==category]
            if not records:continue
            story.append(paragraph('--- '+category+' ---',label))
            for n in records:
                validity=''
                if n['effective']:validity+='   EFF '+_brief_date(n['effective'])
                if n['expires']:validity+=' / EXP '+_brief_date(n['expires'])
                if n['estimated'] not in ('','0','false','False'):validity+=' EST'
                story.append(paragraph(f"{n['airport']}  {n['id']}{validity}",identifier))
                if n['schedule']:story.append(paragraph('SCHEDULE: '+n['schedule']))
                story.append(paragraph(n['body'] or 'No source text supplied.'))
        if not station['notams'] and not station.get('sigmets'):story.append(paragraph('No NOTAM records supplied for this station.'))
    doc=SimpleDocTemplate(filename,pagesize=(612,792),leftMargin=36,rightMargin=36,topMargin=72,bottomMargin=48,title='North Jet Weather and NOTAMs')
    doc.build(story,onFirstPage=page,onLaterPages=page)


def parse_performance(root):
    def record(node):
        return {child.tag:(child.text or '').strip() for child in node if not list(child)} if node is not None else {}
    result={}
    for phase in ['takeoff','landing']:
        node=root.find('tlr/'+phase)
        result[phase]={'conditions':record(node.find('conditions')) if node is not None else {},
                       'runways':[record(r) for r in node.findall('runway')] if node is not None else []}
        if phase=='landing':
            for condition in ['distance_dry','distance_wet']:
                result[phase][condition]=record(node.find(condition)) if node is not None else {}
    return result


def get_report_type():
    return 'TLR'


def save_tlr_pdf(filename, data, include_all_data=False):
    """Display supplied SimBrief runway results; never calculate aircraft performance."""
    if northjet_reference.applies(data) and not include_all_data:
        return northjet_reference.save_tlr(filename,phenom300_afm.enrich(data))
    story=[]
    style=ParagraphStyle('tlr',fontName='Helvetica',fontSize=8,leading=11)
    title=ParagraphStyle('tlr-title',parent=style,fontSize=13,leading=17,alignment=1,spaceAfter=14)
    def p(value):return Paragraph(escape(str(value or '-')),style)
    def table(rows,widths):
        t=Table([[p(v) for v in row] for row in rows],colWidths=widths,repeatRows=1,hAlign='LEFT')
        t.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),6),('BOTTOMPADDING',(0,0),(-1,-1),6),('LINEBELOW',(0,0),(-1,0),.5,colors.black),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#eeeeee'))]))
        return t
    perf=data.get('performance',{})
    for index,phase in enumerate(['takeoff','landing']):
        if index:story.append(PageBreak())
        result=perf.get(phase,{})
        c=result.get('conditions',{})
        story.append(Paragraph('TAKEOFF &amp; LANDING REPORT — '+phase.upper(),title))
        rows=[['Airport / Planned Runway',c.get('airport_icao','-')+' / '+c.get('planned_runway','-')],
              ['Planned Weight ('+(data.get('units') or 'source units')+')',c.get('planned_weight')],
              ['Wind / Temperature',c.get('wind_direction','-')+'° / '+c.get('wind_speed','-')+' kt   '+c.get('temperature','-')+'°C'],
              ['Altimeter / Surface',c.get('altimeter','-')+' inHg / '+c.get('surface_condition','-')]]
        story += [table(rows,[220,320]),Spacer(1,16)]
        runways=result.get('runways',[])
        if phase=='takeoff':
            story.append(table([['RWY','Flaps','Thrust','Anti-ice','Max WT','V1','VR','V2']]+[[r.get(k,'-') for k in ['identifier','flap_setting','thrust_setting','anti_ice_setting','max_weight','speeds_v1','speeds_vr','speeds_v2']] for r in runways],[50,50,75,65,90,70,70,70]))
            selected=next((r for r in runways if r.get('identifier')==c.get('planned_runway')),None)
            story += [Spacer(1,16),p('PLANNED RUNWAY DETAIL')]
            if selected:
                labels=[('TORA / TODA / ASDA (ft)',' / '.join(selected.get(k,'-') for k in ['length_tora','length_toda','length_asda'])),
                        ('Elevation (ft) / Gradient (%)',selected.get('elevation','-')+' / '+selected.get('gradient','-')),
                        ('Headwind / Crosswind (kt)',selected.get('headwind_component','-')+' / '+selected.get('crosswind_component','-')),
                        ('Maximum Temperature (°C)',selected.get('max_temperature')),
                        ('N1 / EPR (source thrust value)',selected.get('thrust_value')),
                        ('Decide / Reject / Continue Distance (ft)',' / '.join(selected.get(k,'-') for k in ['distance_decide','distance_reject','distance_continue'])),
                        ('Distance Margin (ft)',selected.get('distance_margin'))]
                story.append(table([['Source field','Value']]+labels,[250,290]))
            else:story.append(p('No performance result supplied for the planned runway.'))
        else:
            distances=[['Surface','Calc WT','Flaps','Brakes','Reverse Credit','VREF','Actual ft','Factored ft']]
            for condition in ['dry','wet']:
                d=result.get('distance_'+condition,{})
                distances.append([condition.upper()]+[d.get(k,'-') for k in ['weight','flap_setting','brake_setting','reverser_credit','speeds_vref','actual_distance','factored_distance']])
            story += [table(distances,[55,65,50,70,75,55,85,85]),Spacer(1,16)]
            story.append(table([['RWY','LDA ft','Slope %','Max WT dry','Max WT wet']]+[[r.get(k,'-') for k in ['identifier','length_lda','gradient','max_weight_dry','max_weight_wet']] for r in runways],[60,100,100,140,140]))
        if not runways:story.append(p('No runway performance results supplied in the source XML.'))
        story += [Spacer(1,16),p('Source: SimBrief XML TLR. Values are supplied results, not recalculated by CCI. Missing fields remain blank. Speeds are knots; weights follow the release units.')]
    if include_all_data:
        # Keep original source field identifiers so coded/vendor-specific values
        # are retained without inventing their meaning.
        def source_table(record):
            pairs=list(record.items())
            rows=[['Source field','Value','Source field','Value']]
            for offset in range(0,len(pairs),2):
                row=[]
                for key,value in pairs[offset:offset+2]:row.extend([key,value or '-'])
                if len(row)==2:row.extend(['',''])
                rows.append(row)
            return table(rows,[155,115,155,115])
        for phase in ['takeoff','landing']:
            result=perf.get(phase,{})
            for index,runway in enumerate(result.get('runways',[])):
                story.append(PageBreak())
                story.append(Paragraph('COMPLETE '+phase.upper()+' DATA — RUNWAY '+escape(runway.get('identifier') or '-'),title))
                if index==0:
                    story += [p('SOURCE CONDITIONS'),source_table(result.get('conditions',{})),Spacer(1,12)]
                story += [p('SOURCE RUNWAY RESULTS'),source_table(runway)]
                if phase=='landing' and index==0:
                    story += [PageBreak(),Paragraph('COMPLETE LANDING DISTANCE DATA',title)]
                    for condition in ['distance_dry','distance_wet']:
                        values=result.get(condition,{})
                        if values:story += [Spacer(1,12),p('SOURCE '+condition.upper().replace('_',' ')+' RESULTS'),source_table(values)]
                story += [Spacer(1,10),p('All populated and empty source fields are retained. Coded fields are shown as supplied; no AFM lookup or recalculation is applied.')]
    def page(canvas,doc):
        canvas.saveState();canvas.setFont('Helvetica',8)
        canvas.drawString(36,757,'NORTH JET  '+(data.get('registration') or '-')+'  '+(data.get('departure') or '-')+'–'+(data.get('destination') or '-'))
        canvas.drawRightString(576,757,data.get('date') or '-')
        canvas.drawString(36,27,'Takeoff & Landing Report');canvas.drawRightString(576,27,'TLR '+str(doc.page));canvas.restoreState()
    SimpleDocTemplate(filename,pagesize=(612,792),leftMargin=36,rightMargin=36,topMargin=60,bottomMargin=50,title='North Jet Takeoff and Landing Report').build(story,onFirstPage=page,onLaterPages=page)

def compose(xml, preview=False):
    root = ET.fromstring(xml)
    def value(path):
        return (root.findtext(path) or '').strip()
    paths = {
        'registration':'aircraft/reg', 'model':'aircraft/icaocode', 'engines':'aircraft/engines',
        'leg':'general/flight_number', 'reference':'params/request_id',
        'route':'general/route', 'departure':'origin/icao_code',
        'destination':'destination/icao_code', 'alternate':'alternate/icao_code',
        'pic':'crew/cpt', 'sic':'crew/fo', 'dispatcher':'crew/dx',
        'passengers':'weights/pax_count', 'units':'params/units',
        'bow':'weights/oew', 'payload':'weights/payload',
        'ramp_weight':'weights/est_ramp', 'tow':'weights/est_tow',
        'max_tow':'weights/max_tow', 'zfw':'weights/est_zfw',
        'landing_weight':'weights/est_ldw', 'max_landing':'weights/max_ldw',
        'fuel_loaded':'fuel/plan_ramp', 'taxi':'fuel/taxi',
        'trip_fuel':'fuel/enroute_burn', 'alternate_fuel':'fuel/alternate_burn',
        'reserve':'fuel/reserve', 'contingency':'fuel/contingency',
        'extra':'fuel/extra', 'minimum_takeoff_fuel':'fuel/min_takeoff',
        'scheduled_off':'times/sched_off', 'cruise':'general/initial_altitude', 'climb_profile':'general/climb_profile', 'cruise_profile':'general/cruise_profile', 'descent_profile':'general/descent_profile', 'distance':'general/route_distance',
        'ete_seconds':'times/est_time_enroute',
        'contingency_seconds':'times/contfuel_time','alternate_seconds':'alternate/ete',
        'reserve_seconds':'times/reserve_time','taxi_seconds':'times/taxi_out',
        'tanker':'fuel/tanker','max_zfw':'weights/max_zfw',
        'departure_name':'origin/name','destination_name':'destination/name',
        'departure_lat':'origin/pos_lat','departure_lon':'origin/pos_long',
        'departure_elevation':'origin/elevation',
        'avg_wind_dir':'general/avg_wind_dir','avg_wind_spd':'general/avg_wind_spd',
        'avg_temp_dev':'general/avg_temp_dev','baggage_weight':'weights/cargo',
    }
    data = {key:value(path) for key,path in paths.items()}
    for key,path in [('date','times/sched_out'),('issued','params/time_generated')]:
        stamp=value(path)
        data[key]=datetime.fromtimestamp(int(stamp),timezone.utc).strftime('%Y/%b/%d %H%M Z') if stamp else ''
    # Operator-specific data is optional and explicitly supplied, never inferred.
    for key in ['regulation','operation','flight_type','operational_control','departure_fbo',
                'destination_fbo','takeoff_alternate','second_alternate','adults','children','infants',
                'cg','cg_forward','cg_aft','remarks','enroute_fix','male','female','pet_under','pet_over','no_fly_list','selectee_list','basic_empty','non_variable','ballast_fuel']:
        data[key]=value('northjet/'+key)
    data['oew']=value('weights/oew') or value('weights/bow')
    data['bow']=value('weights/bow') or data['oew']
    data['basic_empty']=data['basic_empty'] or data['oew']
    # SimBrief payload includes passenger weight and baggage/cargo. Retain
    # the supplied total; only derive its passenger aggregate when consistent.
    data['passenger_payload_weight']=''
    try:
        passenger_weight=float(data['payload'])-float(data['baggage_weight'])
        if passenger_weight>=0:data['passenger_payload_weight']=f'{passenger_weight:g}'
    except (KeyError,ValueError,TypeError):pass
    # Pilot-selectable simulator loading target, not a reconstructed measured CG.
    # Preserve an explicitly supplied target; never invent envelope limits.
    if northjet_reference.applies(data) and not data.get('cg'):
        data['cg']='25.0'
        data['cg_basis']='selected_simulator_target'
    data['loading']=[{key:(node.findtext(key) or '').strip() for key in ['station','arm','weight','moment']}
                     for node in root.findall('northjet/loading/item')]
    nav_fields=['fuel_leg','mach','ident','name','ind_airspeed','frequency','pos_lat','pos_long','fir','fir_crossing','via_airway','altitude_feet','distance','track_true','track_mag','heading_mag','true_airspeed','groundspeed','oat','oat_isa_dev','shear','mora','wind_dir','wind_spd','time_leg','time_total','fuel_totalused','fuel_plan_onboard']
    data['navlog']=[{key:(node.findtext(key) or '').strip() for key in nav_fields} for node in root.findall('navlog/fix')]
    data['weather']=[{'airport':(node.findtext('icao') or '').strip(),
                      'metar':(node.findtext('metar') or '').strip(),
                      'taf':(node.findtext('taf') or '').strip()} for node in root.findall('weather/airport')]
    data['performance']=parse_performance(root)
    data['atc_flightplan']=value('atc/flightplan_text')
    data['briefing']=parse_briefing(root)
    data['preview']=bool(preview)
    return json.dumps(data, indent=2)


class Logo(Flowable):
    """Render supplied SVG's straight-line mountain and italic wordmark as vectors."""
    def __init__(self):
        super().__init__()
        self.width=240
        self.height=76
    def draw(self):
        svg=ET.fromstring(NORTH_JET_SVG)
        path=svg.find('.//{http://www.w3.org/2000/svg}path')
        tokens=re.findall(r'[MLZ]|-?\d+(?:\.\d+)?', path.attrib['d'])
        c=self.canv;c.saveState();c.scale(.2,.2)
        p=c.beginPath();i=0;first=True
        while i<len(tokens):
            if tokens[i] in ('M','L'):i+=1;continue
            if tokens[i]=='Z':p.close();i+=1;continue
            x,y=float(tokens[i]),380-float(tokens[i+1]);i+=2
            if first:p.moveTo(x,y);first=False
            else:p.lineTo(x,y)
        c.setFillColor(colors.HexColor('#B4142D'));c.drawPath(p,fill=1,stroke=0)
        c.setFillColor(colors.HexColor('#424449'));c.setFont('Helvetica-BoldOblique',130)
        text=c.beginText();text.setFont('Helvetica-BoldOblique',130);text.setCharSpace(5)
        word='NORTH JET';width=c.stringWidth(word,'Helvetica-BoldOblique',130)+5*(len(word)-1)
        text.setTextOrigin(600-width/2,80);text.textOut(word);c.drawText(text);c.restoreState()


def save_as_pdf(filename, source):
    data=json.loads(source)
    if not isinstance(data,dict):raise ValueError('North Jet source must be a JSON object.')
    if northjet_reference.applies(data):
        return northjet_reference.save_release(filename,data,Logo())
    preview = data.get('preview', False)
    if not isinstance(preview, bool):raise ValueError('preview must be true or false.')
    def val(key):
        v=data.get(key,'')
        return str(v) if v is not None and str(v).strip() else '-'
    def duration(key):
        try:
            minutes=int(float(val(key)))//60
            return f'{minutes//60:02d}:{minutes%60:02d}'
        except ValueError:return '-'
    def p(text,small=False):return Paragraph(escape(str(text)).replace('\n','<br/>'), SMALL if small else STYLE)
    def number(key):
        text=val(key)
        try:return f'{float(text):,.0f}'
        except ValueError:return text
    def table(rows,widths,header=False):
        t=Table([[p(c) for c in row] for row in rows],colWidths=widths,repeatRows=1 if header else 0,hAlign='LEFT')
        commands=[('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),0),('RIGHTPADDING',(0,0),(-1,-1),8),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4)]
        if header:commands += [('LINEBELOW',(0,0),(-1,0),.6,colors.black),('BACKGROUND',(0,0),(-1,0),colors.HexColor('#f2f2f2'))]
        t.setStyle(TableStyle(commands));return t
    story=[]
    def section(title):
        story.extend([Spacer(1,12),Table([[title]],colWidths=[540],style=[('FONT',(0,0),(-1,-1),'Helvetica',12),('ALIGN',(0,0),(-1,-1),'CENTER'),('LINEBELOW',(0,0),(-1,-1),.6,colors.black),('BOTTOMPADDING',(0,0),(-1,-1),6)]),Spacer(1,5)])
    def line(label,key):return f'{label}: {val(key)}'
    def page(canvas,doc):
        canvas.saveState();canvas.setFont('Helvetica',7);canvas.setFillColor(colors.HexColor('#777777'))
        
        if preview:canvas.drawCentredString(306,777,'LOCAL LAYOUT PREVIEW - NOT AN OPERATIONAL RELEASE')
        if doc.page>1:
            canvas.setFillColor(colors.black);canvas.drawString(36,754,f"Tail No. {val('registration')}     Leg {val('leg')}");canvas.drawRightString(576,754,val('date'))
        canvas.setStrokeColor(colors.black);canvas.line(36,40,576,40);canvas.setFont('Helvetica',8);canvas.setFillColor(colors.black)
        canvas.drawString(36,27,f"Prepared {val('issued')} by {val('dispatcher')}");canvas.drawRightString(576,27,f'Page: {doc.page}');canvas.restoreState()
    logo=Logo();logo.hAlign='CENTER';story += [logo,Spacer(1,5),Paragraph('Flight Release',ParagraphStyle('title',fontName='Helvetica',fontSize=17,leading=21,alignment=1))]
    section('FLIGHT SUMMARY')
    story.append(table([
        [line('Registration Number','registration'),line('Date','date')],
        [line('Request - Leg Number','leg'),line('Regulation','regulation')],
        [line('Make/Model','model'),line('Type of Operation','operation')],
        [line('Flight Plan Reference','reference'),line('Flight Type','flight_type')],
        [line('Dep','departure')+'  '+val('departure_fbo'),line('Dest','destination')+'  '+val('destination_fbo')],
        [line('Takeoff Alt','takeoff_alternate'),line('1st Alt','alternate')+'    '+line('2nd Alt','second_alternate')],
    ],[300,240]))
    story += [p(line('Operational Control','operational_control')),Spacer(1,5),p(line('Route of Flight','route'))]
    section('CREW and PAYLOAD')
    story.append(table([[line('PIC','pic'),line('Passenger Count','passengers')],
                        [line('SIC','sic'),line('Adults','adults')+'   '+line('Children','children')+'   '+line('Infants','infants')]], [300,240]))
    section('WEIGHT and BALANCE')
    story.append(p('Weight units: '+val('units'),True))
    rows=[['','Calculated','Changes']]
    for label,key in [('Aircraft Basic/Dry Operating Weight','bow'),('Payload (+)','payload'),('Fuel Loaded (+)','fuel_loaded'),('Minimum Takeoff Fuel','minimum_takeoff_fuel'),('Ramp Weight (=)','ramp_weight'),('Taxi Fuel (-)','taxi'),('Takeoff Gross Weight (=)','tow'),('Maximum Allowable Takeoff Weight','max_tow')]:
        rows.append([label,number(key),'________________'])
    story.append(table(rows,[300,100,140],True))
    story += [Spacer(1,10),p(f"Aircraft CG - Takeoff (%MAC): {val('cg')}       Max FWD: {val('cg_forward')}       Max AFT: {val('cg_aft')}"),Spacer(1,12),p('Source values only. Missing values are shown as a dash. Changes require review and recomputation in the approved planning system.',True),Spacer(1,8),p('PIC review: ____________________     Date / time: ____________________',True)]
    story.append(PageBreak());section('WEIGHT & BALANCE DETAIL')
    story.append(p('Weight units: '+val('units')+' | Arms and moments: source units; confirm before use.',True))
    loading=data.get('loading') or []
    story.append(table([['PAYLOAD / STATION','Arm','Weight','Moment']]+[[r.get('station',''),r.get('arm',''),r.get('weight',''),r.get('moment','')] for r in loading] if loading else [['PAYLOAD / STATION','Arm','Weight','Moment'],['Station loading not supplied','-','-','-']], [240,90,90,120],True))
    section('FUEL REQUIREMENT')
    fuel=[['Component',val('units')]]
    for label,key in [('Fuel to Destination (POA)','trip_fuel'),('Fuel to Alternate (ALT)','alternate_fuel'),('Fuel to Reserve (RES)','reserve'),('Contingency','contingency'),('Minimum Takeoff Fuel','minimum_takeoff_fuel'),('Startup / Taxi-Out (TXO)','taxi'),('Extra (XTR)','extra'),('TOTAL LOADED (TOT)','fuel_loaded')]:fuel.append([label,number(key)])
    story.append(table(fuel,[420,120],True))
    section('WEIGHT SUMMARY')
    story.append(table([[label,number(key)] for label,key in [('Basic/Dry Operating Weight','bow'),('Payload','payload'),('Zero Fuel Weight','zfw'),('Ramp Weight','ramp_weight'),('Takeoff Gross Weight','tow'),('Maximum Allowable Takeoff Weight','max_tow'),('Landing Weight','landing_weight'),('Maximum Structural Landing Weight','max_landing')]], [420,120]))
    story += [Spacer(1,12),p('No loading stations, limits, CG, or aircraft performance have been calculated by this renderer.',True)]
    story.append(PageBreak());section('FLIGHT PLAN')
    story.append(table([[line('Departure','departure'),line('Destination','destination')],[line('Scheduled','date'),line('Cruise altitude (ft)','cruise')],[line('Distance (NM)','distance'),'ETE (HH:MM): '+duration('ete_seconds')]], [270,270]))
    for title,content in [('ROUTE',val('route')),('ATIS','\n\n'),('CLEARANCE','\n\n'),('TIMES / FUEL','OUT: __________  OFF: __________  ON: __________  IN: __________\n\nFuel IN: __________  Fuel OUT: __________  Fuel USED: __________'),('REMARKS',val('remarks'))]:
        section(title);story.append(p(content))
    nav=data.get('navlog') or []
    story.append(PageBreak());section('NAVIGATION LOG')
    story.append(p(f"{val('departure')} TO {val('destination')}    {val('registration')}    Fuel: {val('units')}"))
    story += [Spacer(1,8), navlog_table(nav, data)]
    story += [Spacer(1,6),p('MORA is shown in feet. Remaining distance is the sum of subsequent source legs; times are HH:MM. Actual fields are blank for crew entry.',True)]
    if data.get('atc_flightplan'):
        section('ATC FLIGHT PLAN')
        story.append(Preformatted('\n'.join(textwrap.fill(line,width=88,replace_whitespace=False) for line in data['atc_flightplan'].splitlines()),ParagraphStyle('atc',fontName='Courier',fontSize=8,leading=11)))
    if data.get('weather'):
        story.append(PageBreak());section('SOURCE WEATHER')
        for airport in data['weather']:
            story.extend([p(airport.get('airport','')),p(airport.get('metar','')),p(airport.get('taf','')),Spacer(1,10)])
    doc=SimpleDocTemplate(filename,pagesize=(612,792),leftMargin=36,rightMargin=36,topMargin=54,bottomMargin=55,title='North Jet - '+('Local Release Preview' if preview else 'Flight Release'),author='North Jet')
    doc.build(story,onFirstPage=page,onLaterPages=page)


# Use the existing source weather/NOTAM renderers without airline-only
# performance tables or DECS boilerplate. North Jet has its own RLS/WB outputs.
import tempfile
import MASTERLOG_FOS as _base
from pypdf import PdfReader, PdfWriter

fetch_simbrief_data = _base.fetch_simbrief_data


def build_supporting_text(xml):
    """Shared wind/ETOPS/NAT/charts only; North Jet owns weather and NOTAM layout."""
    root = ET.fromstring(xml)
    winds, _, images = _base.write_forecast_winds(root)
    return '\n'.join(part for part in [winds, _base.write_etops_section(root),
                                         _base.write_nat_tracks_section(root), images] if part)


def save_packet_pdf(filename, source, shared_text, wb_filename=None, tlr_filename=None):
    """North Jet summary/navlog plus source briefing; separate source W&B."""
    data = json.loads(source)
    data['weather'] = []  # Shared weather includes ATIS/SIGMET and station detail.
    with tempfile.TemporaryDirectory(prefix='northjet-packet-') as tmp:
        core = Path(tmp)/'northjet.pdf'
        tail = Path(tmp)/'support.pdf'
        save_as_pdf(str(core), json.dumps(data))
        writer = PdfWriter()
        writer.append(str(core))
        if tlr_filename:
            save_tlr_pdf(tlr_filename,data)
            writer.append(tlr_filename)
        if data.get('briefing'):
            briefing = Path(tmp)/'briefing.pdf'
            save_briefing_pdf(str(briefing), data)
            writer.append(str(briefing))
        if shared_text.strip():
            _base.save_as_pdf(str(tail), shared_text)
            writer.append(str(tail))
        writer.add_metadata({'/Title':'North Jet Flight Release', '/Author':'North Jet'})
        with open(filename, 'wb') as output:writer.write(output)
        if wb_filename:
            wb = PdfWriter()
            in_detail = False
            for page in PdfReader(str(core)).pages:
                text = page.extract_text()
                if 'WEIGHT & BALANCE DETAIL' in text:in_detail=True
                if in_detail and 'FLIGHT PLAN' in text:break
                if in_detail:wb.add_page(page)
            if not wb.pages:raise ValueError('North Jet W&B detail was not generated.')
            wb.add_metadata({'/Title':'North Jet Weight and Balance', '/Author':'North Jet'})
            with open(wb_filename,'wb') as output:wb.write(output)


def generate_enhanced_howgozit(user_id, output_path=None):
    """Same entry point, return shape and RLS/WB convention as main formats."""
    xml = fetch_simbrief_data(user_id)
    if not xml:raise ValueError('No SimBrief XML returned for North Jet release.')
    root = ET.fromstring(xml)
    if root.tag != 'OFP':raise ValueError('Expected a SimBrief OFP XML.')
    source = compose(xml)
    data = json.loads(source)
    def safe(value, fallback):
        return ''.join(c for c in value if c.isascii() and c.isalnum())[:20] or fallback
    stamp = root.findtext('times/sched_out')
    date = datetime.fromtimestamp(int(stamp),timezone.utc).strftime('%d%b').upper() if stamp else 'NODATE'
    name = safe(data['departure'],'ORIG')+safe(data['destination'],'DEST')+safe(data['leg'],'FL001')+date
    folder = Path(output_path).parent if output_path else Path.cwd()
    folder.mkdir(parents=True,exist_ok=True)
    save_packet_pdf(str(folder/(name+'-RLS.pdf')), source, build_supporting_text(xml), wb_filename=str(folder/(name+'-WB.pdf')) if get_report_type()=='TPS' else None,
                    tlr_filename=str(folder/(name+'-TLR.pdf')) if get_report_type()!='TPS' else None)
    return source, {'origin':data['departure'], 'destination':data['destination']}, [], False, []


if __name__ == '__main__':
    import argparse
    import release_engine
    parser = argparse.ArgumentParser(description='Generate a North Jet release locally from SimBrief XML.')
    parser.add_argument('--xml', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    rls, wb, name = release_engine.generate_release_pdfs('local-xml', ofp_format='northjet', ofp_xml=args.xml.read_text())
    (args.output/name).write_bytes(rls)
    if wb:(args.output/name.replace('-RLS.pdf','-TLR.pdf' if get_report_type()=='TLR' else '-WB.pdf')).write_bytes(wb)
    print(args.output/name)
