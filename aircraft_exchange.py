"""Authenticated, flight-scoped CCI ↔ aircraft exchange; no simulator APIs here."""
import html
import hashlib
import hmac
import math
import re
import secrets
from datetime import datetime, timezone
from flask import Blueprint, jsonify, request, Response
from flask_login import login_required
from takeoff_payload import takeoff_data


def linked_emp_id(owner):
    """Resolve the CCI account's saved SimBrief identity, never a cockpit input."""
    import requests,xml.etree.ElementTree as ET
    user=str(getattr(owner,'default_simbrief_user',None) or getattr(owner,'username','') or '').strip()
    if not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}',user):
        raise ValueError('SET THE EMP ID IN YOUR CCI PROFILE BEFORE LINKING WEBACARS')
    try:
        response=requests.get('https://www.simbrief.com/api/xml.fetcher.php',params={'userid' if user.isdecimal() else 'username':user},timeout=15)
        response.raise_for_status();root=ET.fromstring(response.content)
        emp=(root.findtext('fetch/userid') or '').strip()
    except (requests.RequestException,ET.ParseError):
        raise ValueError('CCI EMP ID COULD NOT BE VERIFIED') from None
    if not re.fullmatch(r'[0-9]{1,12}',emp) or int(emp)<=0 or (user.isdecimal() and int(user)!=int(emp)):
        raise ValueError('CCI EMP ID COULD NOT BE VERIFIED')
    return str(int(emp))


def instant(value):
    stamp=datetime.fromisoformat(str(value).replace('Z','+00:00'))
    if stamp.tzinfo is None:raise ValueError('Dated UTC timestamp required')
    return stamp.astimezone(timezone.utc).isoformat()


def identity(record, airport):
    raw=str(record.get('dep_date') or '')
    for fmt in ('%Y-%m-%d','%m/%d/%y','%m/%d/%Y'):
        try:date=datetime.strptime(raw,fmt).date().isoformat();break
        except ValueError:continue
    else:raise ValueError('Flight departure date unavailable')
    return dict(flight=str(record.get('flight_number') or '').strip(),orig=airport(record.get('origin')),dest=airport(record.get('destination')),date=date)


def source_metadata(root, record, airport, expected_time):
    """Attach only the exact cached OFP; never bind a newer account plan."""
    source_time=(root.findtext('params/time_generated') or '').strip()
    if not expected_time or source_time!=str(expected_time):raise ValueError('REFRESH RELEASE IN CCI — OFP CHANGED')
    current=identity(record,airport)
    number=lambda v:str(v or '').strip().lstrip('0') or '0'
    stamp=datetime.fromtimestamp(int(root.findtext('times/sched_out')),tz=timezone.utc).date().isoformat()
    if (number(root.findtext('general/flight_number'))!=number(current['flight'])
        or root.findtext('origin/icao_code')!=current['orig'] or root.findtext('destination/icao_code')!=current['dest'] or stamp!=current['date']):raise ValueError('OFP FLIGHT DOES NOT MATCH CCI')
    revision=(root.findtext('general/release') or '').strip();emp=(root.findtext('fetch/userid') or '').strip()
    if not revision or not emp.isdecimal():raise ValueError('RELEASE IDENTITY INCOMPLETE')
    source='|'.join((revision,root.findtext('params/request_id') or '',root.findtext('params/time_generated') or ''))
    units=(root.findtext('params/units') or '').lower()
    if units not in ('lbs','lb','kg','kgs'):raise ValueError('Unknown OFP weight units')
    factor=2.20462262 if units in ('kg','kgs') else 1
    weight=lambda path:round(float(root.findtext(path))*factor)
    load=dict(planned_cargo_lbs=weight('weights/cargo'),planned_pax=int(root.findtext('weights/pax_count')),
        pax_weight_lbs=weight('weights/pax_weight'),planned_zfw_lbs=weight('weights/est_zfw'),planned_fuel_lbs=weight('fuel/plan_ramp'))
    return {'aircraft_release':dict(revision=revision,empId=emp,token=hashlib.sha256(source.encode()).hexdigest()),'aircraft_load_inputs':load}


def release_info(payload):
    source=payload.get('aircraft_release') or {}
    if not source.get('revision') or not source.get('token'):return None
    return dict(source)


def apply_update(state, body, release, now=None):
    """Pure validator/reducer. Call while holding the flight row lock."""
    state={**state,'oooi':dict(state.get('oooi') or {})}
    now=now or datetime.now(timezone.utc).isoformat()
    kind=body.get('kind')
    if kind=='acceptance':
        if not release or str(body.get('revision'))!=str(release['revision']) or body.get('releaseToken')!=release['token']:
            raise ValueError('RELEASE CHANGED — REFRESH RELEASE')
        emp=str(body.get('empId',''))
        if not emp.isdecimal() or emp!=str(release.get('empId')):raise ValueError('EMP ID DOES NOT MATCH RELEASE')
        if body.get('fit') is not True:raise ValueError('CONFIRM FIT FOR DUTY')
        prior=state.get('acceptance') or {}
        if prior.get('releaseToken')!=release['token'] or str(prior.get('revision'))!=str(release['revision']) or (body.get('source')=='ACARS' and prior.get('source')!='ACARS'):
            ledger=dict(state.get('acceptanceHistory') or {})
            ledger[release['token']]=dict(empId=emp,revision=str(release['revision']),releaseToken=release['token'],signedAt=now,fit=True,source='ACARS' if body.get('source')=='ACARS' else 'CCI')
            state['acceptance']=ledger[release['token']];state['acceptanceHistory']=ledger
    elif kind=='oooi':
        event=str(body.get('event','')).upper()
        if event not in ('OUT','OFF','ON','IN'):raise ValueError('Unknown OOOI event')
        stamp=instant(body.get('occurredAt'))
        previous=state['oooi'].get(event)
        if previous and previous['occurredAt']!=stamp:raise ValueError('OOOI event already recorded; correction requires review')
        values=dict(occurredAt=stamp,source=str(body.get('source') or 'SIM')[:40])
        fuel=body.get('fuelLbs')
        if fuel is not None:
            if isinstance(fuel,bool) or not isinstance(fuel,(int,float)) or not math.isfinite(fuel) or fuel<0:raise ValueError('Invalid OOOI fuel')
            values['fuelLbs']=round(fuel)
        timeline={**state['oooi'],event:values}
        ordered=[timeline[e]['occurredAt'] for e in ('OUT','OFF','ON','IN') if e in timeline]
        if ordered!=sorted(ordered):raise ValueError('OOOI times out of sequence')
        state['oooi'][event]=previous or values
    elif kind=='aircraft':
        source=body.get('state') or {};clean={}
        for key in ('pax_count','cargo_lbs','fob_lbs','zfw_lbs','tow_lbs','cg_percent','zfw_cg_percent'):
            value=source.get(key)
            if value is not None:
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<0:raise ValueError('Invalid aircraft value')
                clean[key]=value
        clean.update(loadApplied=body.get('loadApplied') is True,closeoutCompleted=body.get('closeoutCompleted') is True,receivedAt=now)
        state['aircraft']=clean
    elif kind=='report':
        identifier=str(body.get('id',''))
        if not re.fullmatch(r'[A-Za-z0-9-]{1,100}',identifier):raise ValueError('Invalid report identity')
        import json
        payload=body.get('body') or {}
        if len(json.dumps(payload))>16000:raise ValueError('Report too large')
        reports=dict(state.get('reports') or {})
        entry=dict(operation=str(body.get('operation',''))[:60],body=payload,receivedAt=now)
        if identifier in reports and (reports[identifier]['body']!=payload or reports[identifier]['operation']!=entry['operation']):raise ValueError('Report identity conflict')
        reports.setdefault(identifier,entry);state['reports']=dict(list(reports.items())[-150:])
    else:raise ValueError('Unknown flight update')
    state['updatedAt']=now
    return state


def acars_ffd_record(record,state,body):
    """Mirror a validated ACARS attestation into CCI's visible FFD fields."""
    entry=state.get('acceptance') or {}
    if body.get('kind')!='acceptance' or body.get('source')!='ACARS' or entry.get('source')!='ACARS':return record
    stamp=entry['signedAt']
    return {**record,'fit_for_duty':True,'ffd_signed_at':stamp,
            'ffd_first_signed_at':record.get('ffd_first_signed_at') or record.get('ffd_signed_at') or stamp,
            'ffd_signed_by':'ACARS EMP '+entry['empId'],'ffd_source':'ACARS',
            'ffd_packet':{'direction':'ACARS → CCI','empId':entry['empId'],'revision':entry['revision'],
                          'releaseToken':entry['releaseToken'],'signedAt':stamp,'received':True}}


def acars_oooi_record(record, state, body):
    """Publish validated aircraft events to the fields consumed by CCI."""
    if body.get('kind') != 'oooi':
        return record
    events = {key.lower(): value['occurredAt']
              for key, value in state.get('oooi', {}).items()}
    actual = {**(record.get('actual_times') or {}), **events}
    result = {**record, 'actual_times': actual}
    out, incoming = actual.get('out'), actual.get('in')
    try:
        complete = bool(out and incoming and instant(incoming) > instant(out))
    except ValueError:
        complete = False
    result['flight_status'] = next((status for key, status in
        (('in', 'arrived'), ('on', 'landed'), ('off', 'airborne'), ('out', 'departed'))
        if actual.get(key) and (key != 'in' or complete)), 'planned')
    if complete:
        result['completed_flight'] = dict(out=actual['out'], **{'in': actual['in']},
            origin=record.get('origin', ''), destination=record.get('destination', ''))
    else:
        result.pop('completed_flight', None)
    return result


def register(app, db, Leg, ReleaseCache, owned_row, airport, load_packet):
    bp=Blueprint('aircraft_exchange',__name__)
    def view(row,documents=False,allow_undated=False):
        identity_error = None
        try:
            flight = identity(row.data, airport)
        except ValueError:
            if not allow_undated:
                raise
            flight = dict(flight=str(row.data.get('flight_number') or '').strip(),
                          orig=airport(row.data.get('origin')), dest=airport(row.data.get('destination')), date=None)
            identity_error = 'Departure date is not set. Sync the matching SimBrief flight to use its departure date.'
        cache=ReleaseCache.query.filter_by(leg_id=row.id).first()
        payload=cache.payload if cache else {};release=release_info(payload)
        state=(row.data or {}).get('aircraft_state') or {}
        acceptance=state.get('acceptance')
        if not release or not acceptance or acceptance.get('releaseToken')!=release['token'] or str(acceptance.get('revision'))!=str(release['revision']):acceptance=None
        load=payload.get('aircraft_master_load');load_error=None
        if load is None:
            # Older MD80 PDFs have no authoritative CG/instructions packet.
            # Require release regeneration rather than attaching a new plan to an old PDF.
            fleet=str(row.data.get('fleet_type') or row.data.get('icaocode') or '').upper().replace('-','')
            if not (fleet.startswith('MD8') or fleet in ('S80','M80')):
                try:load=load_packet(dict(row.data,id=row.id,**(payload.get('aircraft_load_inputs') or {})))
                except ValueError as exc:load=None;load_error=str(exc)
        if identity_error:
            acceptance = None
        from fmc_uplink import released_fmc_uplink
        uplink = None if identity_error else released_fmc_uplink(payload, flight, release)
        takeoff = None if identity_error else takeoff_data(payload, flight, release)
        if uplink is not None:
            uplink['takeoffReference'] = takeoff
        gates = dict(departure=row.data.get('dep_gate') or None,
                     arrival=row.data.get('arr_gate') or None)
        return dict(**({"identityError": identity_error} if identity_error else {}),schemaVersion=1,legId=row.id,sync=dict(cciReleaseGeneratedAt=cache.generated_at.replace(tzinfo=cache.generated_at.tzinfo or timezone.utc).isoformat() if cache and cache.generated_at else None,lastAircraftUpdateAt=state.get('updatedAt')),flight=flight,gates=gates,release=release,acceptance=acceptance,oooi=state.get('oooi',{}),aircraft=state.get('aircraft'),reports=state.get('reports',{}),fmcUplink=uplink,loadPacket=load,loadError=load_error,takeoffData=takeoff,plannedFuelLbs=payload.get('aircraft_load_inputs',{}).get('planned_fuel_lbs'),documents={k:(payload[k] if documents or not k.endswith('_b64') else True) for k in ('filename','generation','wb_pdf_b64','loadplan_pdf_b64','master_tps_text') if k in payload})
    @bp.route('/fos/<int:leg_id>/decs-packet', methods=['GET'])
    @login_required
    def decs_packet(leg_id):
        # Same ownership check as the flight page; no new device credentials.
        row = owned_row(leg_id)
        if not row:
            return jsonify(error='Flight not found'), 404
        from decs_xml import packet_xml
        packet = view(row, documents=True, allow_undated=True)
        format_name = request.args.get('format')
        if format_name == 'json':
            response = jsonify(packet)
        elif format_name == 'viewer':
            response = jsonify(packet=packet, xml=packet_xml(packet))
        else:
            response = Response(packet_xml(packet), mimetype='application/xml')
        response.headers['Cache-Control'] = 'no-store'
        response.headers['Referrer-Policy'] = 'no-referrer'
        if request.args.get('download') == '1':
            extension = 'json' if format_name in ('json', 'viewer') else 'xml'
            response.headers['Content-Disposition'] = f'attachment; filename="DECS-packet-{leg_id}.{extension}"'
        return response

    @bp.route('/fos/<int:leg_id>/aircraft',methods=['GET','POST'])
    def pairing(leg_id):
        row=owned_row(leg_id)
        if not row:return jsonify(error='not found'),404
        try:
            f = identity(row.data, airport)
        except ValueError:
            return jsonify(error='Sync the matching SimBrief departure date before creating an aircraft connection'), 409
        if request.method=='GET':
            return Response('<!doctype html><html><head><title>Aircraft connection</title></head><body><h1>Aircraft connection</h1><p>'+f['flight']+' '+f['orig']+'–'+f['dest']+' '+f['date']+'</p><p><a href="/fos/'+str(row.id)+'">Flight</a></p><p>Download a connection file for this flight, then import it in WebACARS Settings. Creating a new file revokes the previous connection.</p><pre>'+html.escape(__import__('json').dumps({k:view(row).get(k) for k in ('release','acceptance','oooi','aircraft','reports')},indent=2))+'</pre><form method="post"><button>Create connection file</button></form><form method="post" action="/fos/'+str(row.id)+'/aircraft/devices/revoke"><button>Revoke device connections</button></form></body></html>',mimetype='text/html')
        cache=ReleaseCache.query.filter_by(leg_id=leg_id).first()
        if cache and not release_info(cache.payload):
            try:
                import requests,xml.etree.ElementTree as ET
                from flask_login import current_user
                user=str(current_user.default_simbrief_user or '').strip()
                if not user:raise ValueError('SET SIMBRIEF USER IN CCI FIRST')
                response=requests.get('https://www.simbrief.com/api/xml.fetcher.php',params={'userid' if user.isdecimal() else 'username':user},timeout=15)
                response.raise_for_status();metadata=source_metadata(ET.fromstring(response.content),row.data,airport,cache.payload.get('ofp_time_generated'))
                cache.payload={**cache.payload,**metadata}
                signed=row.data.get('eflightplan_signed_at')
                if row.data.get('fit_for_duty') and row.data.get('eflightplan_signature') and signed:
                    plan_time=datetime.fromtimestamp(int(cache.payload['ofp_time_generated']),tz=timezone.utc)
                    if datetime.fromisoformat(signed.replace('Z','+00:00'))>=plan_time:
                        release=metadata['aircraft_release']
                        row.data={**row.data,'aircraft_state':apply_update(row.data.get('aircraft_state') or {},dict(kind='acceptance',empId=release['empId'],revision=release['revision'],releaseToken=release['token'],fit=True),release,now=instant(signed))}
            except ValueError as exc:return jsonify(error=str(exc)),409
            except Exception:return jsonify(error='COULD NOT VERIFY CACHED RELEASE — TRY AGAIN'),503
        token=secrets.token_urlsafe(32)
        row.data={**row.data,'aircraft_auth':{'token_hash':hashlib.sha256(token.encode()).hexdigest(),'createdAt':datetime.now(timezone.utc).isoformat()}}
        db.session.commit()
        base=request.url_root.rstrip('/')
        if app.config.get('SESSION_COOKIE_SECURE'):base=base.replace('http://','https://',1)
        endpoint=base+'/api/aircraft/'+str(row.id)
        result=jsonify(schemaVersion=1,endpoint=endpoint,token=token,flight=identity(row.data,airport))
        result.headers['Content-Disposition']='attachment; filename="webacars-flight.json"';result.headers['Cache-Control']='no-store';return result
    @bp.route('/aircraft/login',methods=['GET','POST'])
    def login():
        # CCI session authentication and normal CSRF protect this form.
        import base64,time
        from urllib.parse import urlsplit,urlencode
        from flask import redirect
        from flask_login import current_user
        values=request.form if request.method=='POST' else request.args
        challenge=str(values.get('challenge',''));state=str(values.get('state',''));origin=str(values.get('return_origin',''))
        try:
            import ipaddress
            url=urlsplit(origin)
            local=url.hostname=='localhost' or ipaddress.ip_address(url.hostname).is_private
            if not local or url.scheme!='http' or url.port not in (8765,8766) or url.path or url.query or url.fragment or url.username:raise ValueError()
            if not re.fullmatch(r'[A-Za-z0-9_-]{43}',challenge) or not re.fullmatch(r'[A-Za-z0-9_-]{32,100}',state):raise ValueError()
        except (ValueError,TypeError):return jsonify(error='Open login from WebACARS'),400
        if str(values.get('device_setup',''))=='1':
            # Authenticate the browser before asking it to select a flight.
            # The account capability carries the verified EMP/SimBrief identity from CCI.
            if request.method=='GET':
                fields=''.join('<input type="hidden" name="'+name+'" value="'+html.escape(value,quote=True)+'">' for name,value in [('challenge',challenge),('state',state),('return_origin',origin),('device_setup','1')])
                return Response('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Connect WebACARS</title><style>body{background:#101418;color:#eee;font:18px system-ui;max-width:440px;margin:40px auto;padding:24px;line-height:1.5}button{font:inherit;padding:14px;background:#38bfff;border:0;border-radius:8px;width:100%}</style></head><body><h1>Connect WebACARS to CCI</h1><p>Allow this device to sync your CCI flights for 90 days. On AOC Preflight enter FROM, TO and FLT NUM to verify your current leg. Your linked CCI EMP ID supplies the flight-plan identity internally. EMP ID and FFD confirmation are required to accept the release. Only flights owned by this CCI account can connect.</p><form method="post">'+fields+'<button>Connect this device</button></form></body></html>',mimetype='text/html')
            try:emp=linked_emp_id(current_user)
            except ValueError as exc:return jsonify(error=str(exc)),409
            rows=Leg.query.filter_by(user_id=current_user.id).order_by(Leg.id).all()
            row=None
            for candidate in rows:
                try:identity(candidate.data,airport)
                except (ValueError,TypeError):continue
                row=Leg.query.filter_by(id=candidate.id,user_id=current_user.id).with_for_update().first()
                break
            if row is None:return jsonify(error='CREATE A FLIGHT IN CCI BEFORE CONNECTING THIS DEVICE'),409
            code=secrets.token_urlsafe(32)
            pending={k:v for k,v in (row.data.get('aircraft_login_codes') or {}).items() if v.get('expires',0)>time.time()}
            pending[hashlib.sha256(code.encode()).hexdigest()]={'device':True,'accountDevice':True,'challenge':challenge,'expires':time.time()+300,'empId':emp,'state':state}
            row.data={**row.data,'aircraft_login_codes':pending};db.session.commit()
            return redirect(origin+'/cci-login.html?'+urlencode({'code':str(row.id)+'.'+code,'state':state,'device':'1'}),code=303)
        if request.method=='GET':
            fields=''.join('<input type="hidden" name="'+name+'" value="'+html.escape(value,quote=True)+'">' for name,value in [('challenge',challenge),('state',state),('return_origin',origin)])
            def value(name):return html.escape(str(values.get(name,'') or ''),quote=True)
            return Response('<!doctype html><html><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>WebACARS login</title><style>body{background:#101418;color:#eee;font:18px system-ui;max-width:420px;margin:40px auto;padding:20px}label{display:block;margin:18px 0}input,button{font:inherit;padding:10px;width:100%;box-sizing:border-box}button{background:#38bfff;border:0;border-radius:8px}</style></head><body><h1>WebACARS login</h1><p>Connect this device to your CCI account for 90 days. It will automatically follow matching flights for this SimBrief ID. Release acceptance is still required for each revision.</p><form method="post">'+fields+'<label>SimBrief username or ID<input name="simbriefUser" required autocomplete="username" value="'+value('simbriefUser')+'"></label><label>Route<input name="route" required value="'+value('route')+'"></label><button>Log in to this flight</button></form></body></html>',mimetype='text/html')
        try:
            import requests,xml.etree.ElementTree as ET
            user=str(values.get('simbriefUser','')).strip()
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,32}',user):raise ValueError('ENTER SIMBRIEF USERNAME OR ID')
            if user.isdecimal():user=str(int(user))
            else:user=user.lower()
            response=requests.get('https://www.simbrief.com/api/xml.fetcher.php',params={'userid' if user.isdecimal() else 'username':user},timeout=15)
            response.raise_for_status();root=ET.fromstring(response.content)
            emp=(root.findtext('fetch/userid') or '').strip()
            if not emp.isdecimal():raise ValueError('SIMBRIEF ACCOUNT NOT AVAILABLE')
            number=lambda v:str(v or '').strip().lstrip('0') or '0'
            requested_number=number(root.findtext('general/flight_number'));requested_date=datetime.fromtimestamp(int(root.findtext('times/sched_out')),tz=timezone.utc).date().isoformat()
            ofp_date=datetime.fromtimestamp(int(root.findtext('times/sched_out')),tz=timezone.utc).date().isoformat()
            route=re.split(r'[ /-]+',str(values.get('route','')).strip().upper())
            if route!=[root.findtext('origin/icao_code'),root.findtext('destination/icao_code')]:raise ValueError('ROUTE DOES NOT MATCH SIMBRIEF')
            matches=[]
            for candidate in Leg.query.filter_by(user_id=current_user.id).all():
                try:f=identity(candidate.data,airport)
                except ValueError:continue
                if number(f['flight'])==requested_number and f['date']==requested_date and f['orig']==root.findtext('origin/icao_code') and f['dest']==root.findtext('destination/icao_code'):matches.append(candidate)
            if len(matches)!=1:raise ValueError('SELECT ONE MATCHING FLIGHT IN CCI' if matches else 'FLIGHT NOT FOUND IN CCI')
            row=Leg.query.filter_by(id=matches[0].id).with_for_update().first()
            cache=ReleaseCache.query.filter_by(leg_id=row.id).first()
            if cache:
                metadata=source_metadata(root,row.data,airport,cache.payload.get('ofp_time_generated'))
                cache.payload={**cache.payload,**metadata}
            code=secrets.token_urlsafe(32)
            # Multiple iPads may start login concurrently; each code is single-use.
            pending={k:v for k,v in (row.data.get('aircraft_login_codes') or {}).items() if v.get('expires',0)>time.time()}
            pending[hashlib.sha256(code.encode()).hexdigest()]={'device':True,'challenge':challenge,'expires':time.time()+300,'empId':emp,'state':state}
            row.data={**row.data,'aircraft_login_codes':pending};db.session.commit()
            callback=origin+'/cci-login.html?'+urlencode({'code':str(row.id)+'.'+code,'state':state})
            return redirect(callback,code=303)
        except ValueError as exc:return jsonify(error=str(exc)),409
        except Exception:return jsonify(error='COULD NOT VERIFY SIMBRIEF — TRY AGAIN'),503

    @bp.route('/api/aircraft/login-token',methods=['POST'])
    def login_token():
        # Authorization-code proof, not public SimBrief details, grants access.
        import base64,time
        body=request.get_json(silent=True) or {}
        if not isinstance(body,dict):return jsonify(error='Invalid login'),400
        try:
            encoded=str(body.get('code',''));leg,code=encoded.split('.',1);verifier=str(body.get('verifier',''))
            if not re.fullmatch(r'[A-Za-z0-9_-]{43,128}',verifier) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',code):raise ValueError()
            row=Leg.query.filter_by(id=int(leg)).with_for_update().first()
            digest=hashlib.sha256(code.encode()).hexdigest()
            pending=dict(row.data.get('aircraft_login_codes') or {}) if row else {}
            grant=pending.get(digest)
            challenge=base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
            if not grant or grant['expires']<time.time() or not hmac.compare_digest(challenge,grant['challenge']) or body.get('state')!=grant['state']:raise ValueError()
            del pending[digest]
            # Keep other devices' credentials valid; this is a new device session.
            token=secrets.token_urlsafe(32);tokens=list((row.data.get('aircraft_auth') or {}).get('tokens',[]))
            old=(row.data.get('aircraft_auth') or {}).get('token_hash')
            if old and old not in tokens:tokens.append(old)
            tokens.append(hashlib.sha256(token.encode()).hexdigest())
            row.data={**row.data,'aircraft_login_codes':pending,'aircraft_auth':{'tokens':tokens[-20:],'createdAt':datetime.now(timezone.utc).isoformat()}}
            device=None
            if grant.get('device'):
                device_token=secrets.token_urlsafe(32)
                devices={k:v for k,v in (row.data.get('aircraft_devices') or {}).items() if v.get('expires',0)>time.time()}
                if len(devices)>=20:return jsonify(error='REVOKE AN OLD DEVICE CONNECTION FIRST'),409
                expires=time.time()+90*86400
                devices[hashlib.sha256(device_token.encode()).hexdigest()]={'empId':grant['empId'],'expires':expires,'accountDevice':bool(grant.get('accountDevice'))}
                row.data={**row.data,'aircraft_devices':devices}
                device={'token':device_token,'empId':grant['empId'],'expiresAt':expires,'accountDevice':bool(grant.get('accountDevice'))}
            db.session.commit()
            base=request.url_root.rstrip('/')
            if app.config.get('SESSION_COOKIE_SECURE'):base=base.replace('http://','https://',1)
            if device:device['endpoint']=base+'/api/aircraft/'+str(row.id)+'/device'
            result=jsonify(endpoint=base+'/api/aircraft/'+str(row.id),token=token,flight=identity(row.data,airport),empId=grant['empId'],device=device)
            result.headers['Cache-Control']='no-store';return result
        except (ValueError,TypeError,KeyError):return jsonify(error='LOGIN EXPIRED — LOG IN AGAIN'),401

    @bp.route('/api/aircraft/<int:leg_id>/device',methods=['GET','POST'])
    def device(leg_id):
        # Device capability is pinned to one CCI owner and one verified SimBrief ID.
        import time,requests,xml.etree.ElementTree as ET
        anchor=Leg.query.filter_by(id=leg_id).first()
        token=request.headers.get('Authorization','').removeprefix('Bearer ')
        digest=hashlib.sha256(token.encode()).hexdigest()
        grant=(anchor.data.get('aircraft_devices') or {}).get(digest) if anchor else None
        if not grant or grant.get('expires',0)<time.time():return jsonify(error='DEVICE LOGIN EXPIRED'),401
        if request.method=='GET':
            if not grant.get('empId') and grant.get('accountDevice'):
                # Upgrade older unbound grants using their existing CCI owner.
                # A bearer never supplies a replacement account identity.
                from models import User
                owner=db.session.get(User,anchor.user_id)
                try:emp=linked_emp_id(owner)
                except ValueError as exc:return jsonify(authenticated=True,expiresAt=grant['expires'],empId=None,identityError=str(exc))
                locked=Leg.query.filter_by(id=anchor.id,user_id=anchor.user_id).with_for_update().first()
                current=(locked.data.get('aircraft_devices') or {}).get(digest)
                if not current or current.get('expires',0)<time.time():return jsonify(error='DEVICE LOGIN EXPIRED'),401
                if not current.get('empId'):
                    devices=dict(locked.data.get('aircraft_devices') or {});devices[digest]={**current,'empId':emp}
                    locked.data={**locked.data,'aircraft_devices':devices};db.session.commit()
                    grant=devices[digest]
                else:grant=current
            response=jsonify(authenticated=True,expiresAt=grant['expires'],empId=grant.get('empId'))
            response.headers['Cache-Control']='no-store';return response
        body=request.get_json(silent=True) or {}
        if not isinstance(body,dict):return jsonify(error='Invalid device request'),400
        try:
            if not grant.get('empId') and not grant.get('accountDevice'):raise ValueError('DEVICE LOGIN EXPIRED')
            emp=str(grant.get('empId') or body.get('simbriefUser') or '')
            if not emp.isdecimal() or int(emp)<=0:raise ValueError('ENTER NUMERIC SIMBRIEF ID')
            emp=str(int(emp))
            if body.get('simbriefUser') and str(int(body['simbriefUser']))!=emp:raise ValueError('SIMBRIEF ACCOUNT DOES NOT MATCH DEVICE')
            response=requests.get('https://www.simbrief.com/api/xml.fetcher.php',params={'userid':emp},timeout=15)
            response.raise_for_status();root=ET.fromstring(response.content)
            if root.findtext('fetch/userid')!=emp:raise ValueError('SIMBRIEF ACCOUNT DOES NOT MATCH DEVICE')
            flight={'flight':root.findtext('general/flight_number'),'orig':root.findtext('origin/icao_code'),'dest':root.findtext('destination/icao_code'),'date':datetime.fromtimestamp(int(root.findtext('times/sched_out')),timezone.utc).date().isoformat()}
            number=lambda v:str(v or '').strip().lstrip('0') or '0'
            expected=body.get('flight')
            if expected and (number(expected.get('flight'))!=number(flight['flight']) or any(expected.get(k)!=flight[k] for k in ('orig','dest','date'))):raise ValueError('SIMBRIEF FLIGHT CHANGED — RETRY')
            matches=[]
            for candidate in Leg.query.filter_by(user_id=anchor.user_id).all():
                try:f=identity(candidate.data,airport)
                except ValueError:continue
                if number(f['flight'])==number(flight['flight']) and all(f[k]==flight[k] for k in ('orig','dest','date')):matches.append(candidate)
            if len(matches)!=1:raise ValueError('SELECT ONE MATCHING FLIGHT IN CCI' if matches else 'GENERATE MATCHING FLIGHT IN CCI')
            row=Leg.query.filter_by(id=matches[0].id).with_for_update().first()
            cache=ReleaseCache.query.filter_by(leg_id=row.id).first()
            if cache:
                metadata=source_metadata(root,row.data,airport,cache.payload.get('ofp_time_generated'))
                cache.payload={**cache.payload,**metadata}
            if not grant.get('empId'):
                anchor=Leg.query.filter_by(id=leg_id).populate_existing().with_for_update().first()
                devices=dict(anchor.data.get('aircraft_devices') or {})
                current=devices.get(digest)
                if not current or current.get('expires',0)<time.time():raise ValueError('DEVICE LOGIN EXPIRED')
                if current.get('empId') and current['empId']!=emp:raise ValueError('SIMBRIEF ACCOUNT DOES NOT MATCH DEVICE')
                devices[digest]={**current,'empId':emp}
                anchor.data={**anchor.data,'aircraft_devices':devices}
            # Reuse this device's flight key; never invalidate another device.
            issued=dict((row.data.get('aircraft_device_tokens') or {}))
            flight_token=hmac.new(token.encode(),('flight:'+str(row.id)).encode(),hashlib.sha256).hexdigest()
            issued[digest]=hashlib.sha256(flight_token.encode()).hexdigest()
            auth=dict(row.data.get('aircraft_auth') or {});tokens=list(auth.get('tokens',[]))
            if auth.get('token_hash') and auth['token_hash'] not in tokens:tokens.append(auth['token_hash'])
            hashed=hashlib.sha256(flight_token.encode()).hexdigest()
            if hashed not in tokens:tokens.append(hashed)
            row.data={**row.data,'aircraft_auth':{**auth,'tokens':tokens},'aircraft_device_tokens':issued}
            db.session.commit()
            base=request.url_root.rstrip('/')
            if app.config.get('SESSION_COOKIE_SECURE'):base=base.replace('http://','https://',1)
            result=jsonify(endpoint=base+'/api/aircraft/'+str(row.id),token=flight_token,flight=identity(row.data,airport),empId=emp)
            result.headers['Cache-Control']='no-store';return result
        except (ValueError,TypeError) as exc:
            db.session.rollback();return jsonify(error=str(exc)),409
        except Exception:
            db.session.rollback();return jsonify(error='CCI FLIGHT SYNC UNAVAILABLE'),503

    @bp.route('/fos/<int:leg_id>/aircraft/devices/revoke',methods=['POST'])
    def revoke_devices(leg_id):
        row=owned_row(leg_id)
        if not row:return jsonify(error='not found'),404
        revoked=set((row.data.get('aircraft_devices') or {}).keys())
        row.data={**row.data,'aircraft_devices':{}}
        for flight_row in Leg.query.filter_by(user_id=row.user_id).all():
            issued=dict(flight_row.data.get('aircraft_device_tokens') or {})
            hashes={issued.pop(key) for key in list(issued) if key in revoked}
            auth=dict(flight_row.data.get('aircraft_auth') or {})
            auth['tokens']=[key for key in auth.get('tokens',[]) if key not in hashes]
            flight_row.data={**flight_row.data,'aircraft_device_tokens':issued,'aircraft_auth':auth}
        db.session.commit()
        return jsonify(revoked=True)

    @bp.route('/api/aircraft/<int:leg_id>',methods=['GET','POST'])
    def exchange(leg_id):
        row=Leg.query.filter_by(id=leg_id).with_for_update().first()
        token=request.headers.get('Authorization','').removeprefix('Bearer ')
        auth=(row.data.get('aircraft_auth') or {}) if row else {}
        digests=auth.get('tokens',[])+([auth['token_hash']] if auth.get('token_hash') else [])
        candidate=hashlib.sha256(token.encode()).hexdigest()
        if not any(hmac.compare_digest(candidate,digest) for digest in digests):return jsonify(error='Flight connection expired or invalid'),401
        try:
            if request.method=='POST':
                body=request.get_json(silent=True) or {}
                if not isinstance(body,dict):raise ValueError('Invalid flight update')
                if body.get('flight')!=identity(row.data,airport):raise ValueError('FLIGHT / ROUTE / DATE DOES NOT MATCH CCI')
                cache=ReleaseCache.query.filter_by(leg_id=leg_id).first();release=release_info(cache.payload if cache else {})
                state=apply_update(row.data.get('aircraft_state') or {},body,release)
                # Persist OOOI to the flight itself, visible to all sessions on this record.
                row.data={**acars_oooi_record(acars_ffd_record(row.data,state,body),state,body),'aircraft_state':state,'oooi':state.get('oooi',{})}
                db.session.commit()
            result=jsonify(view(row,documents=request.args.get('documents')=='1'));result.headers['Cache-Control']='no-store';return result
        except (ValueError,TypeError) as exc:
            db.session.rollback();return jsonify(error=str(exc)),409
    app.register_blueprint(bp)
