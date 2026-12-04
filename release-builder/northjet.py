"""Local-only North Jet release layout. Source values, never performance calculations."""
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape
from reportlab.lib import colors
from reportlab.lib.styles import ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, PageBreak, Flowable

ASSETS = Path(__file__).parent / 'assets'
STYLE = ParagraphStyle('body', fontName='Helvetica', fontSize=9, leading=12)
SMALL = ParagraphStyle('small', parent=STYLE, fontSize=7, leading=10)


def compose(xml):
    root = ET.fromstring(xml)
    def value(path):
        return (root.findtext(path) or '').strip()
    paths = {
        'registration':'aircraft/reg', 'model':'aircraft/icaocode',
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
        'cruise':'general/initial_altitude', 'distance':'general/route_distance',
        'ete_seconds':'times/est_time_enroute',
    }
    data = {key:value(path) for key,path in paths.items()}
    for key,path in [('date','times/sched_out'),('issued','params/time_generated')]:
        stamp=value(path)
        data[key]=datetime.fromtimestamp(int(stamp),timezone.utc).strftime('%Y/%b/%d %H%M Z') if stamp else ''
    # Operator-specific data is optional and explicitly supplied, never inferred.
    for key in ['regulation','operation','flight_type','operational_control','departure_fbo',
                'destination_fbo','takeoff_alternate','second_alternate','adults','children','infants',
                'cg','cg_forward','cg_aft','remarks']:
        data[key]=value('northjet/'+key)
    data['loading']=[{key:(node.findtext(key) or '').strip() for key in ['station','arm','weight','moment']}
                     for node in root.findall('northjet/loading/item')]
    nav_fields=['ident','name','altitude_feet','distance','track_true','wind_dir','wind_spd','time_total','fuel_plan_onboard']
    data['navlog']=[{key:(node.findtext(key) or '').strip() for key in nav_fields} for node in root.findall('navlog/fix')]
    data['weather']=[{'airport':(node.findtext('icao') or '').strip(),
                      'metar':(node.findtext('metar') or '').strip(),
                      'taf':(node.findtext('taf') or '').strip()} for node in root.findall('weather/airport')]
    data['preview']=True
    return json.dumps(data, indent=2)


class Logo(Flowable):
    """Render supplied SVG's straight-line mountain and italic wordmark as vectors."""
    def __init__(self):
        super().__init__()
        self.width=240
        self.height=76
    def draw(self):
        svg=ET.parse(ASSETS/'north-jet.svg').getroot()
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
    if data.get('preview') is not True:raise ValueError('Local North Jet releases must retain preview: true.')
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
        canvas.drawCentredString(306,777,'LOCAL LAYOUT PREVIEW - NOT AN OPERATIONAL RELEASE')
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
    section('WEIGHT / MASS and BALANCE')
    story.append(p('Mass units: '+val('units'),True))
    rows=[['','Calculated','Changes']]
    for label,key in [('Aircraft Basic/Dry Operating Weight','bow'),('Payload (+)','payload'),('Fuel Loaded (+)','fuel_loaded'),('Minimum Takeoff Fuel','minimum_takeoff_fuel'),('Ramp Weight (=)','ramp_weight'),('Taxi Fuel (-)','taxi'),('Takeoff Gross Weight (=)','tow'),('Maximum Allowable Takeoff Weight','max_tow')]:
        rows.append([label,number(key),'________________'])
    story.append(table(rows,[300,100,140],True))
    story += [Spacer(1,10),p(f"Aircraft CG - Takeoff (%MAC): {val('cg')}       Max FWD: {val('cg_forward')}       Max AFT: {val('cg_aft')}"),Spacer(1,12),p('Source values only. Missing values are shown as a dash. Changes require review and recomputation in the approved planning system.',True),Spacer(1,8),p('PIC review: ____________________     Date / time: ____________________',True)]
    story.append(PageBreak());section('WEIGHT / MASS & BALANCE DETAIL')
    story.append(p('Mass units: '+val('units')+' | Arms and moments: source units; confirm before use.',True))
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
    if nav:
        section('NAVIGATION LOG')
        story.append(table([['Fix','Altitude ft','Leg NM','Track T','Wind','Elapsed sec','Fuel '+val('units')]]+[[r.get('ident',''),r.get('altitude_feet',''),r.get('distance',''),r.get('track_true',''),r.get('wind_dir','')+'/'+r.get('wind_spd',''),r.get('time_total',''),r.get('fuel_plan_onboard','')] for r in nav], [90,70,60,60,70,90,100],True))
    if data.get('weather'):
        story.append(PageBreak());section('SOURCE WEATHER')
        for airport in data['weather']:
            story.extend([p(airport.get('airport','')),p(airport.get('metar','')),p(airport.get('taf','')),Spacer(1,10)])
    doc=SimpleDocTemplate(filename,pagesize=(612,792),leftMargin=36,rightMargin=36,topMargin=54,bottomMargin=55,title='North Jet - Local Release Preview',author='North Jet')
    doc.build(story,onFirstPage=page,onLaterPages=page)
