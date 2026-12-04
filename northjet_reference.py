"""Phenom 300/300E form geometry measured from the user's NetJets release 2.

North Jet branding, weight-only wording and source values are intentional
substitutions. Missing data and operator attestations are never fabricated.
"""
import math
import textwrap
from reportlab.pdfgen import canvas
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.platypus import Paragraph, Table, TableStyle
from reportlab.lib.styles import ParagraphStyle
from xml.sax.saxutils import escape

PAGE=(612,792)


def applies(data):
    return str(data.get('model','')).upper().replace('-','').replace(' ','') in {'E55P','PHENOM300','PHENOM300E'}


class Form:
    def __init__(self,filename,data):
        self.c=canvas.Canvas(filename,pagesize=PAGE)
        self.c.setTitle('North Jet Phenom 300 Flight Release')
        self.c.setAuthor('North Jet');self.d=data;self.page=1

    def value(self,key):
        v=self.d.get(key)
        return '-' if v is None or not str(v).strip() else str(v)

    def text(self,x,y,value,size=10,font='Helvetica',width=None,align='left'):
        value=str(value if value is not None and str(value).strip() else '-')
        if width:
            while stringWidth(value,font,size)>width and size>6:size-=.2
        self.c.setFont(font,size)
        if align=='right':self.c.drawRightString(x,y,value)
        elif align=='center':self.c.drawCentredString(x,y,value)
        else:self.c.drawString(x,y,value)

    def para(self,x,y,text,width,size=8,leading=None):
        p=Paragraph(escape(str(text)).replace('\n','<br/>'),ParagraphStyle('form',fontName='Helvetica',fontSize=size,leading=leading or size*1.2))
        _,h=p.wrap(width,750);p.drawOn(self.c,x,y-h);return h

    def heading(self,label,y,text_y=None):
        self.c.setLineWidth(.8);self.c.line(20,y,592,y)
        self.c.setFont('Helvetica',12);w=stringWidth(label,'Helvetica',12)+16
        self.c.setFillColorRGB(1,1,1);self.c.rect(306-w/2,y-7,w,20,fill=1,stroke=0)
        self.c.setFillColorRGB(0,0,0);self.text(306,text_y if text_y is not None else y-3,label,12,align='center')

    def footer(self):
        self.c.setLineWidth(.8);self.c.line(20,41.5,592,41.5)
        self.text(21,31.5,'Prepared at '+self.value('issued')+' by '+self.value('dispatcher'),10,width=515)
        self.text(592,31.5,'Page: '+str(self.page),10,align='right')

    def next(self):
        self.c.showPage();self.page+=1

    def identity(self):
        self.text(20,743.5,'Tail No. '+self.value('registration'),10)
        self.text(20,728.5,'Request-Leg No. '+self.value('leg'),10,width=180)
        self.text(444,743.5,'Date '+self.value('date'),10,width=148)
        self.text(444,728.5,'Regulation '+self.value('regulation'),10,width=148)


def save_release(filename,data,logo):
    f=Form(filename,data);v=f.value;c=f.c
    # Reference p1: title baseline 680.8, section rules 666.5/509.5/419.5.
    logo.drawOn(c,186,686)
    f.text(306,680.8,'Flight Release',16,align='center')
    f.heading('FLIGHT SUMMARY',666.5,663.57)
    for y,label,key in [(652.5,'Registration Number:','registration'),(637.5,'Request - Leg Number:','leg')]:
        f.text(20,y,label);f.text(152,y,v(key),width=235)
    f.text(20,622.5,'Make/Model '+v('model'))
    f.text(20,607.5,'Flight Plan Reference Number: '+v('reference'),width=370)
    for y,label,key in [(652.5,'Date ','date'),(637.5,'Regulation ','regulation'),(622.5,'Type of Operation: ','operation'),(607.5,'Flight Type: ','flight_type')]:
        f.text(398,y,label+v(key),width=194)
    f.text(20,592.5,'Dep: '+v('departure')+' - '+v('departure_fbo'),width=260)
    f.text(288,592.5,'Dest: '+v('destination')+' - '+v('destination_fbo'),width=304)
    f.text(20,577.5,'Takeoff Alt: '+v('takeoff_alternate'),width=120)
    f.text(145,577.5,'Enroute Fix:');f.text(224,577.5,v('enroute_fix'),width=56)
    f.text(288,577.5,'1st Alt: '+v('alternate'),width=114)
    f.text(410,577.5,'2nd Alt: '+v('second_alternate'),width=180)
    f.text(20,560.5,'Operational Control');f.text(132,560.5,v('operational_control'),width=460)
    # Fit the reference's fixed route band. A separate continuation preserves long routes.
    route='Route of Flight: '+v('route')
    route_lines=textwrap.wrap(route,110) or ['-']
    for i,line in enumerate(route_lines[:3]):f.text(20,545.5-i*11,line,10,width=572)
    f.heading('CREW and PAYLOAD',509.5,513.57)
    f.text(20,492.5,'Crew:');f.text(58,492.5,'PIC');f.text(100,492.5,v('pic'),width=235)
    f.text(58,477.5,'SIC');f.text(100,477.5,v('sic'),width=235)
    f.text(347,493.5,'Passenger Count: '+v('passengers'))
    for y,label,key in [(478.5,'No of Adults:','adults'),(463.5,'No of Children:','children'),(448.5,'No of Infants:','infants')]:
        f.text(347,y,label);f.text(433,y,v(key),width=30)
    f.text(469,478.5,'M: '+v('male'));f.text(504,478.5,'F: '+v('female'))
    f.text(469,463.5,'Pet under:');f.text(536,463.5,v('pet_under'))
    f.text(469,448.5,'Pet over:');f.text(536,448.5,v('pet_over'))
    f.text(20,448.5,'No Fly List No:');f.text(120,448.5,v('no_fly_list'))
    f.text(20,433.5,'Selectee List No:');f.text(120,433.5,v('selectee_list'))
    f.heading('WEIGHT and BALANCE',419.5,419.57)
    c.setLineWidth(1);c.rect(264,393,62,15);c.rect(400,391,62,15)
    f.text(295,395.13,'Calculated',10,align='center');f.text(431,393.13,'Changes',10,align='center')
    rows=[(383.5,'Aircraft Basic/Dry Operating Weight','bow',''),(367.5,'Payload','payload','(+)'),(351.5,'Fuel Loaded','fuel_loaded','(+)'),(321.5,'Ramp Weight','ramp_weight','(=)'),(306.5,'Taxi Fuel','taxi','(-)'),(291.5,'Takeoff Gross Weight','tow','(=)'),(276.5,'Maximum Allowable Takeoff Weight','max_tow','')]
    for y,label,key,operator in rows:
        f.text(20,y,label,10,width=205);
        if operator:f.text(230,y,operator,10)
        f.text(326,y,v(key),10,align='right')
    f.text(20,336.5,'Minimum Fuel Required:');f.text(173,335.5,v('minimum_takeoff_fuel'))
    for y in [376.5,360.5,345.5,330.5,315.5,300.5,285.5,270.5,235.5]:c.setLineWidth(.5);c.line(398,y,460,y)
    f.text(22,241.5,'Aircraft CG:');c.setLineWidth(1);c.rect(109,235,196,20)
    f.text(139,241.5,'Take Off (%MAC):');f.text(239,241.5,v('cg'))
    if f.d.get('cg_forward'):f.text(109,222.5,'Max FWD: '+v('cg_forward'))
    if f.d.get('cg_aft'):f.text(233,222,'Max AFT: '+v('cg_aft'))
    c.line(346,215.5,408,215.5);c.line(460,214.5,522,214.5)
    f.text(430,201.5,'(Note: Contact Dispatch',8);f.text(473,192,'with changes)',8)

    f.text(22,161,'PIC: ____________________________________     Date / time: ____________________',8)
    f.footer();f.next()
    _loading(f)
    _flight_plan(f)
    _navlog(f)
    if len(route_lines)>3:
        f.next();f.identity();f.heading('ROUTE CONTINUATION',700)
        y=670
        for line in route_lines[3:]:
            if y<70:f.footer();f.next();f.identity();y=690
            f.text(20,y,line,10,width=572);y-=13
        f.footer()
    c.save()


def _loading(f):
    c=f.c;v=f.value;f.identity();f.heading('WEIGHT & BALANCE DETAIL',722.5,731.57)
    # Reference p2: station loading on the left, fuel requirement on the right.
    for x,label in [(219,'Arm'),(257,'Weight'),(302.5,'Moment')]:f.text(x,706,label,9)
    for y,label,key in [(689,'Operating Empty Weight (OEW)','oew'),(676,'Non-Variable Weight','non_variable'),(663,'Basic Operating Weight (BOW)','bow')]:
        f.text(28,y,label,9,width=170);f.text(287,y,v(key),9,align='right');f.text(337,y,'-',9,align='right')
    for x,label in [(28,'PAYLOAD'),(200,'Arm'),(245,'Weight'),(295.5,'Moment')]:f.text(x,637,label,9)
    f.text(261,626,v('units'),8)
    for y,label,key in [(612,'Passenger Payload','passenger_payload_weight'),(599,'Baggage / Cargo','baggage_weight')]:
        f.text(28,y,label,9,width=160);f.text(287,y,v(key),9,align='right');f.text(337,y,'-',9,align='right')
    load=f.d.get('loading') or []
    slots=load[:8]
    if not slots:slots=[{'station':'Station assignments not supplied'}]
    for i,r in enumerate(slots):
        y=586-i*13
        f.text(28,y,r.get('station') or '-',9,width=155)
        for x,key in [(226,'arm'),(287,'weight'),(337,'moment')]:f.text(x,y,r.get(key) or '-',9,align='right')
    f.text(30,482,'BAGGAGE',9);f.text(30,465,'Baggage / Cargo Weight',9);f.text(287,465,v('baggage_weight'),9,align='right')
    f.text(30,430,'Payload Total',9);f.text(287,430,v('payload'),9,align='right')

    f.text(349,701,'FUEL REQUIREMENT',9);f.text(580,701,v('units'),9,align='right')
    for y,label,key in [(686,'FUEL to Destination (POA)','trip_fuel'),(673,'FUEL to Alternate (ALT)','alternate_fuel'),(660,'FUEL to Reserve (RES)','reserve'),(647,'FUEL Ballast (BAL)','ballast_fuel'),(634,'MINIMUM FUEL REQUIRED','minimum_takeoff_fuel'),(621,'FUEL Startup, Taxi-Out (TXO)','taxi'),(608,'FUEL Extra (XTR)','extra'),(581,'FUEL TOTAL LOADED (TOT)','fuel_loaded'),(565,'FUEL TOTAL USEABLE','fuel_loaded')]:
        f.text(349,y,label,9,width=178);f.text(582,y,v(key),9,align='right')
    for y in [694.5,590.5,575.5,560.5]:c.setLineWidth(.5);c.line(349,y,595,y)
    headers=[(29,'ITEM'),(226,'Weight'),(294.5,'Moment'),(364.5,'CG in'),(429,'Max'),(482.75,'%MAC'),(548,'Max')]
    for x,label in headers:f.text(x,385.9,label,9)
    f.text(362,375,'inches',9);f.text(429,375,'Fwd',9);f.text(548,375,'Aft',9)
    rows=[('Basic/Dry Operating Weight','bow'),('Payload','payload'),('Zero Fuel Weight','zfw'),('Fuel Loaded','fuel_loaded'),('Ramp Weight','ramp_weight'),('Takeoff Gross Weight','tow'),('Max Allowable Takeoff Weight','max_tow'),('Fuel Burn','trip_fuel'),('Landing Weight','landing_weight'),('Max Structural Landing Weight','max_landing')]
    for i,(label,key) in enumerate(rows):
        y=357-i*13;f.text(29,y,label,9,width=180);f.text(254,y,v(key),9,align='right')
        if key in {'bow','payload','zfw','fuel_loaded','ramp_weight','tow','landing_weight'}:
            for x in [329,395,457,515,573]:f.text(x,y,'-',9,align='right')
        if key=='tow':
            f.text(457,y,v('cg_forward'),9,align='right');f.text(515,y,v('cg'),9,align='right');f.text(573,y,v('cg_aft'),9,align='right')
    f.footer()
    # No station is silently dropped when the standard reference grid is exceeded.
    if len(load)>8:
        for start in range(8,len(load),35):
            f.next();f.identity();f.heading('WEIGHT & BALANCE DETAIL',700)
            for i,r in enumerate(load[start:start+35]):
                y=675-i*16;f.text(28,y,r.get('station') or '-',9,width=180)
                for x,key in [(260,'arm'),(360,'weight'),(480,'moment')]:f.text(x,y,r.get(key) or '-',9,align='right')
            f.footer()
    f.next()


def _flight_plan(f):
    v=f.value;c=f.c
    def mono(x,y,text,size=9.75):f.text(x,y,text,size,'Courier',width=528)
    def rule(y):mono(42,y,'-'*74)
    f.text(306,765,'FLIGHT PLAN',10,'Helvetica-Bold',align='center')
    mono(42,743,f"PLAN {v('reference')}    {v('departure')} TO {v('destination')}  {v('model')}  {v('units').upper()}")
    mono(42,729,f"COMPUTED {v('issued')}  FOR ETD {v('date')}")
    f.text(306,703,'NORTH JET MASTER FLIGHT DOCUMENT',10,'Courier',align='center')
    mono(42,677,'CAPT/ '+v('pic')+'   F/O '+v('sic')+'   DSP/ '+v('dispatcher'))
    rule(647);f.text(306,620,'RVSM Outside Radar Coverage',9.75,'Courier',align='center')
    mono(42,598,'ALTIMETER');mono(42,585,'READOUTS             NO1 ALT      NO2 ALT      STNDBY      NOTES/INTLS')
    for y,label in [(560,'DEP ELE . . . .  DEP'),(538,'          LEVEL OFF'),(516,'DST ELE . . . .  DST')]:
        mono(42,y,label+'     . . . .      . . . .     . . . .     . . . . . .')
    rule(500)
    mono(42,481,'ARR . . .  IN . . .  ON . . .  FUEL OUT. . .  AF FWD. . .  LDG FWD. . .')
    mono(42,459,'DEP . . .  OUT. . . OFF. . .  FUEL IN . . .  LEG . . . .  LDG. . . . .')
    mono(42,438,'          BLK. . . FLT. . .   F USED. . . .   TTAF. . . .   TLDGS. . . .')
    rule(423)
    _fuel_ladder(f,410)
    rule(289);mono(42,275,'AIRPORTS:')
    airports=v('departure')+' - '+v('departure_name')+'   '+v('destination')+' - '+v('destination_name')+'   '+v('alternate')
    mono(42,262,airports);rule(250)
    mono(42,238,'ATIS:');rule(201)
    mono(42,185,'ROUTE:')
    route=v('departure')+'..'+v('route')+'..'+v('destination')
    for i,line in enumerate(textwrap.wrap(route,74)[:2]):mono(42,172-i*12,line)
    rule(148);mono(42,132,'CLEARANCE:');rule(91)
    mono(42,75,'FL '+v('cruise')+'  WIND '+v('avg_wind_dir')+'/'+v('avg_wind_spd')+'  TD '+v('avg_temp_dev'))
    mono(42,56,'CLIMB '+v('climb_profile')+'   CRUISE '+v('cruise_profile')+'   DESCENT '+v('descent_profile'))
    f.next()


def duration(value):
    try:
        m=max(0,int(float(value)))//60;return f'{m//60:02d}/{m%60:02d}'
    except (ValueError,TypeError):return '--/--'


def coordinate(value,latitude):
    try:
        v=float(value)
        if not math.isfinite(v) or abs(v)>(90 if latitude else 180):return '-'
        d,m=divmod(round(abs(v)*600),600)
        h=('N' if v>=0 else 'S') if latitude else ('E' if v>=0 else 'W')
        return f'{h}{d:0{2 if latitude else 3}d}{m:03d}'
    except (ValueError,TypeError):return '-'


def _fuel_ladder(f,top):
    """JetPlan fuel/time and planned/limit weight ladder."""
    def num(key):
        try:return str(round(float(f.d.get(key,''))))
        except (TypeError,ValueError):return '-'
    def tm(key):return duration(f.d.get(key)).replace('/','.')
    xs=[42,104,146,194,230,272]
    rows=[['','FUEL','TIME','','PLAN','LIMIT'],
          ['BURN',num('trip_fuel'),tm('ete_seconds'),'TXWT',num('ramp_weight'),''],
          ['CONTNGNCY',num('contingency'),tm('contingency_seconds'),'SOW',num('bow'),''],
          ['ALTN',num('alternate_fuel'),tm('alternate_seconds'),'PYLD',num('payload'),''],
          ['RESERVE',num('reserve'),tm('reserve_seconds'),'ZFW',num('zfw'),num('max_zfw')],
          ['BRAKE RLS',num('minimum_takeoff_fuel'),'','FOB',num('fuel_loaded'),''],
          ['EXTRA',num('extra'),'','TOW',num('tow'),num('max_tow')],
          ['TANKER',num('tanker'),'','BURN',num('trip_fuel'),''],
          ['TAXI FUEL',num('taxi'),tm('taxi_seconds'),'LGW',num('landing_weight'),num('max_landing')],
          ['RAMP FUEL',num('fuel_loaded'),'','','','']]
    for i,row in enumerate(rows):
        for x,value in zip(xs,row):
            if value:f.text(x,top-i*11,value,8.5,'Courier')


def _navlog(f):
    """JetPlan two-line waypoint grid, with IAS alongside TAS."""
    from reportlab.lib import colors
    nav=f.d.get('navlog') or []
    style=ParagraphStyle('navigation-cell',fontName='Courier',fontSize=8,leading=10,alignment=2)
    left=ParagraphStyle('navigation-fix',parent=style,alignment=0)
    def cell(text,align_left=False):return Paragraph(escape(str(text)).replace('\n','<br/>'),left if align_left else style)
    def number(record,key):
        try:return str(round(float(record.get(key,''))))
        except (TypeError,ValueError):return '---'
    def bearing(record,key):
        try:return f"{round(float(record.get(key,'')))%360:03d}"
        except (TypeError,ValueError):return '---'
    def signed(record,key):
        try:
            value=round(float(record.get(key,'')));return ('M' if value<0 else 'P')+f'{abs(value):02d}'
        except (TypeError,ValueError):return '---'
    def tm(value):return duration(value).replace('/','.')
    headers=['WAYPOINT','TIME\nLEG\nTOTAL','DIST\nLEG\nTOTAL','IAS\nTAS','MCH\nG/S','MC\nHDG','ALT\nIOAT','WIND\nISA','FUEL\nLEG\nTOTAL','SCORE\nTIME/FUEL']
    rows=[[cell(v,i==0) for i,v in enumerate(headers)]]
    total_distance=0;total_time=0
    for record in nav:
        for key in ('distance','time_leg'):
            try:value=float(record.get(key,''))
            except (TypeError,ValueError):value=0
            if key=='distance':total_distance+=value
            else:total_time+=value
        try:fl=f"{float(record.get('altitude_feet',''))/100:03.0f}"
        except (TypeError,ValueError):fl='---'
        try:mach=f"{float(record.get('mach','')):.2f}".lstrip('0')
        except (TypeError,ValueError):mach='---'
        identity=record.get('ident') or record.get('name') or '-'
        if 'TOP OF CLIMB' in record.get('name','').upper():identity='TOC'
        elif 'TOP OF DESCENT' in record.get('name','').upper():identity='TOD'
        secondary=record.get('frequency') or record.get('via_airway') or ''
        values=[identity+'\n'+secondary,tm(record.get('time_leg'))+'\n'+tm(total_time),number(record,'distance')+'\n'+str(round(total_distance)),number(record,'ind_airspeed')+'\n'+number(record,'true_airspeed'),mach+'\n'+number(record,'groundspeed'),bearing(record,'track_mag')+'\n'+bearing(record,'heading_mag'),fl+'\n'+number(record,'oat'),bearing(record,'wind_dir')+'/'+number(record,'wind_spd')+'\n'+signed(record,'oat_isa_dev'),number(record,'fuel_leg')+'\n'+number(record,'fuel_plan_onboard'),'..../....\n']
        rows.append([cell(v,i==0) for i,v in enumerate(values)])
    if not nav:rows.append([cell('No fixes supplied')]+[cell('') for _ in range(9)])
    widths=[85,42,36,30,30,30,30,55,45,67]
    table=Table(rows,colWidths=widths,repeatRows=1,hAlign='LEFT')
    table.setStyle(TableStyle([('VALIGN',(0,0),(-1,-1),'TOP'),('LEFTPADDING',(0,0),(-1,-1),3),('RIGHTPADDING',(0,0),(-1,-1),3),('TOPPADDING',(0,0),(-1,-1),2),('BOTTOMPADDING',(0,0),(-1,-1),3),('LINEBELOW',(0,0),(-1,0),.7,colors.black),('LINEBELOW',(0,1),(-1,-1),.4,colors.black,1,(2,2))]))
    def heading():
        f.text(42,765,'NAVIGATION LOG',11,'Helvetica-Bold')
        f.text(492,765,f.value('departure')+'–'+f.value('destination')+'  '+f.value('registration'),9,align='right')
        return 746
    top=heading();pending=table
    while pending is not None:
        parts=pending.split(450,top-72)
        if not parts:raise ValueError('A navigation-log row cannot fit on the page.')
        part=parts[0];_,height=part.wrap(450,top-72);part.drawOn(f.c,42,top-height);top-=height+18
        pending=parts[1] if len(parts)>1 else None
        if pending is not None:f.next();top=heading()
    atc=f.d.get('atc_flightplan') or ''
    lines=[line for raw in atc.splitlines() for line in (textwrap.wrap(raw,88,replace_whitespace=False) or [''])]
    if lines:
        if top-(len(lines)+2)*10<48:f.next();top=heading()
        f.text(42,top,'ATC FLIGHT PLAN',9,'Helvetica-Bold');top-=17
        for line in lines:
            if top<45:f.next();top=heading()
            f.text(42,top,line,8,'Courier',width=528);top-=10
    f.c.bookmarkPage('northjet-navlog');f.c.addOutlineEntry('Navigation Log','northjet-navlog',level=0)



def performance_table(form,headers,rows,widths,top,target_rows=()):
    """Real table cells keep multi-line headings, data and comments aligned."""
    style=ParagraphStyle('performance-cell',fontName='Helvetica',fontSize=8,leading=10,alignment=1)
    comment=ParagraphStyle('performance-comment',parent=style,alignment=0)
    cells=[]
    for row in [headers]+rows:
        cells.append([Paragraph(escape(str(value if value is not None else '')).replace('\n','<br/>'),comment if i==len(row)-1 else style) for i,value in enumerate(row)])
    table=Table(cells,colWidths=widths,repeatRows=1,hAlign='LEFT')
    commands=[('VALIGN',(0,0),(-1,-1),'MIDDLE'),('LEFTPADDING',(0,0),(-1,-1),4),('RIGHTPADDING',(0,0),(-1,-1),4),('TOPPADDING',(0,0),(-1,-1),4),('BOTTOMPADDING',(0,0),(-1,-1),4),('LINEABOVE',(0,0),(-1,0),.5,__import__('reportlab.lib.colors',fromlist=['black']).black),('LINEBELOW',(0,0),(-1,0),.5,__import__('reportlab.lib.colors',fromlist=['black']).black)]
    from reportlab.lib import colors
    commands.append(('GRID',(0,0),(-1,-1),.5,colors.black))
    commands.append(('BOX',(0,0),(-1,-1),.8,colors.black))
    for index in target_rows:commands.append(('BACKGROUND',(0,index+1),(-1,index+1),colors.HexColor('#eeeeee')))
    table.setStyle(TableStyle(commands));_,height=table.wrap(572,650)
    if top-height<150:raise ValueError('Performance table exceeds its page area.')
    table.drawOn(form.c,20,top-height)

def save_tlr(filename,data):
    """Performance-page geometry from the first reference; source results only."""
    f=Form(filename,data);v=f.value;c=f.c;perf=data.get('performance') or {}
    for phase in ['takeoff','landing']:
        result=perf.get(phase,{})
        conditions=result.get('conditions',{});runs=result.get('runways',[])
        f.identity();f.text(306,708,'PERFORMANCE DATA',12,align='center')
        f.text(20,662,'TAKE OFF' if phase=='takeoff' else 'LANDING',11,'Helvetica-Bold')
        f.text(20,648,'DATA',11,'Helvetica-Bold')
        f.text(217,662,'AIRPORT',9);f.text(290,662,conditions.get('airport_icao') or '-',9)
        f.text(365,662,'Runway',9);f.text(420,662,conditions.get('planned_runway') or '-',9)
        selected=next((r for r in runs if r.get('identifier')==conditions.get('planned_runway')), {})
        flaps=selected.get('flap_setting') or conditions.get('flap_setting') or '-'
        f.text(484,662,'FLAPS '+flaps,9)
        info=[('Elevation',selected.get('elevation')),('Baro Press.',conditions.get('altimeter')),('Temp (C)',conditions.get('temperature')),('Wind (dgr)',conditions.get('wind_direction')),('Wind (kts)',conditions.get('wind_speed'))]
        for i,(label,value) in enumerate(info):f.text(217,646-i*13,label,9);f.text(290,646-i*13,value or '-',9)
        for i,(label,value) in enumerate([('Length',selected.get('length')),('Slope',selected.get('gradient')),('Condition',conditions.get('surface_condition'))]):
            f.text(365,646-i*13,label,9);f.text(420,646-i*13,value or '-',9)
        for i,(label,value) in enumerate([('Anti-Ice',selected.get('anti_ice_setting')),('Bleed',selected.get('bleed_setting')),('Thrust',selected.get('thrust_setting'))]):
            f.text(484,646-i*13,label,9);f.text(551,646-i*13,value or '-',9,width=41)
        f.text(20,620,'Departure' if phase=='takeoff' else 'Arrival',9)
        weight=(selected.get('max_weight') if phase=='takeoff' else conditions.get('planned_weight')) or '-'
        f.text(20,606,('MATOW ' if phase=='takeoff' else 'Landing Wgt ')+weight,9,width=185)
        if phase=='takeoff':
            manual=data.get('manual_performance') or {}
            rows=manual.get('rows') or []
            f.text(20,574,'DRY / ZERO WIND / ZERO SLOPE / ATR OFF',8)
            headers=['','Temp','TOW\nlbs','T/O\nDist\nft','T/O\nN1%','V1','VR','V2','VREF','VAPP','Comment']
            if not rows:rows=[{'temperature':conditions.get('temperature'),'weight_lb':conditions.get('planned_weight'),'xml':True}]
            table_rows=[];targets=[]
            for i,row in enumerate(rows):
                try:target=row.get('target',float(row['temperature'])==float(conditions.get('temperature','')))
                except (ValueError,TypeError):target=False
                if target:targets.append(i)
                if row.get('xml'):
                    values=[row['temperature'],row['weight_lb'],selected.get('distance_continue'),selected.get('thrust_value'),selected.get('speeds_v1'),selected.get('speeds_vr'),selected.get('speeds_v2'),'','','XML result']
                elif not row.get('available',True):
                    values=[f"{row['temperature']:.0f}",f"{row['weight_lb']:.0f}",'','','','','','','','Flaps '+row.get('flap','-')+' / Outside AFM grid']
                else:
                    values=[f"{row['temperature']:.0f}",f"{row['weight_lb']:.0f}",str(math.ceil(row['distance_m']/0.3048)),'-' if row['n1'] is None else f"{row['n1']:.1f}",*[str(math.ceil(row[k])) for k in ['v1','vr','v2']],'','',str(math.floor(row['limited_weight_kg']*2.2046226218487757))+' / F'+row.get('flap','-')+'\nVFS='+str(math.ceil(row['vfs']))]
                table_rows.append(['Target' if target else '']+values)
            performance_table(f,headers,table_rows,[42,36,48,54,50,34,34,34,42,42,156],554,targets)
            f.text(20,165,'AFM table limit shown in Comment. N1: static TO.',8)
        else:
            planned=str(conditions.get('surface_condition','dry')).lower()
            d=result.get('distance_'+('wet' if planned=='wet' else 'dry'),{})
            table_rows=[];targets=[]
            try:base_temp=float(conditions.get('temperature',''))
            except (TypeError,ValueError):base_temp=None
            for i,offset in enumerate([12,9,6,3,0,-3,-6]):
                target=offset==0
                if target:targets.append(i)
                temperature=f'{base_temp+offset:.0f}' if base_temp is not None else '-'
                comment=(planned.upper()+' / '+(d.get('brake_setting') or '-')+' / Reverse '+(d.get('reverser_credit') or '-')) if target else ''
                table_rows.append(['Target' if target else '',temperature,d.get('weight') or conditions.get('planned_weight'),d.get('factored_distance') if target else '',d.get('speeds_vref') if target else '',d.get('speeds_vapp') if target else '',comment])
            performance_table(f,['','Temp','Weight\nlbs','Planned Rnwy Req.\nft','VREF','VAPP','Comment'],table_rows,[42,40,60,128,50,50,202],566,targets)
            f.text(20,226,'Target: supplied runway result. Other temperatures require additional landing data.',8)
        if phase=='takeoff':
            try:ai_default_on=float(conditions.get('temperature',''))<15
            except (ValueError,TypeError):ai_default_on=False
            if ai_default_on and selected.get('anti_ice_setting')=='OFF':
                f.text(20,146,'AI OFF results shown. AI ON unavailable above 5 C.',8)

        f.footer()
        if phase=='takeoff':f.next()
    c.save()
