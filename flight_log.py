"""Structured HI117 flight log. Missing actuals remain unknown."""
from datetime import datetime, timezone
import re
from zoneinfo import ZoneInfo
from flask import jsonify, request
from flask_login import current_user


def instant(value):
    try:
        stamp = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        return stamp.astimezone(timezone.utc) if stamp.tzinfo else None
    except (ValueError, TypeError):
        return None


def duration(start, end):
    a, b = instant(start), instant(end)
    return round((b-a).total_seconds()/60) if a and b and b >= a else None


def hours(minutes):
    return f'{minutes//60}:{minutes%60:02d}' if minutes is not None else None


def flight(row, history, airport_zone):
    data = row.data or {}
    saved = data.get('flight_log') or {}
    actual = {k: history(data).get(k) or None for k in ('out', 'off', 'on', 'in')}
    result = dict(id=row.id, flight_number=row.flight_number, pairing=data.get('seq', ''),
                  origin=data.get('origin', ''), destination=data.get('destination', ''),
                  registration=saved.get('registration', data.get('tail_number', '')),
                  aircraft_type=saved.get('aircraft_type', data.get('fleet_type', '')),
                  captain=saved.get('captain', data.get('captain', '')),
                  first_officer=saved.get('first_officer', data.get('first_officer', '')),
                  departure_gate=saved.get('departure_gate', data.get('dep_gate', '')),
                  arrival_gate=saved.get('arrival_gate', data.get('arr_gate', '')),
                  role=saved.get('role', ''), remarks=saved.get('remarks', ''), actual=actual)
    scheduled = {}
    # SimBrief stores schedule clocks station-local, but dep_date/arr_date UTC.
    # Reconstruct candidates around that UTC date and require exactly one match.
    for key, date_key, station in [('out','dep_date',result['origin']), ('in','arr_date',result['destination'])]:
        value = data.get('sched_'+key)
        stamp = instant(value)
        if not stamp:
            date_value = data.get(date_key) or (row.dep_date if key == 'out' else '')
            day = None
            for fmt in ('%m/%d/%y', '%Y-%m-%d', '%m/%d/%Y'):
                try:
                    day = datetime.strptime(str(date_value), fmt).date()
                    break
                except ValueError:
                    pass
            digits = re.sub(r'[^0-9]', '', str(value or ''))
            zone = airport_zone(station)
            if day and len(digits) == 4 and int(digits[:2]) < 24 and int(digits[2:]) < 60 and zone:
                from datetime import timedelta
                candidates = set()
                for offset in (-1, 0, 1):
                    for fold in (0, 1):
                        local = datetime.combine(day+timedelta(days=offset), datetime.min.time()).replace(
                            hour=int(digits[:2]), minute=int(digits[2:]), tzinfo=ZoneInfo(zone), fold=fold)
                        utc = local.astimezone(timezone.utc)
                        if utc.date() == day and utc.astimezone(ZoneInfo(zone)).replace(tzinfo=None) == local.replace(tzinfo=None):
                            candidates.add(utc)
                if len(candidates) == 1:
                    stamp = candidates.pop()
        scheduled[key] = stamp.isoformat() if stamp else None
    result['scheduled'] = scheduled
    result['date'] = (actual['out'] or scheduled['out'] or '')[:10] or str(row.dep_date or 'Undated')
    result['month'] = result['date'][:7] if re.match(r'^\d{4}-\d\d-', result['date']) else 'Undated'
    result['minutes'] = dict(actual=duration(actual['out'], actual['in']),
        scheduled=duration(scheduled['out'], scheduled['in']), air=duration(actual['off'], actual['on']),
        taxi_out=duration(actual['out'], actual['off']), taxi_in=duration(actual['on'], actual['in']))
    available = [result['minutes'][k] for k in ('actual','scheduled') if result['minutes'][k] is not None]
    result['minutes']['greater_of'] = max(available) if available else None
    result['local'] = {}
    for key, value in {**actual, **{'scheduled_'+k:v for k,v in scheduled.items()}}.items():
        station = result['origin'] if key in ('out','off','scheduled_out') else result['destination']
        zone, stamp = airport_zone(station), instant(value)
        result['local'][key] = stamp.astimezone(ZoneInfo(zone)).strftime('%d %b %H:%M %Z') + ' · ' + station if zone and stamp else None
    warnings = ['Missing actual '+k.upper() for k,v in actual.items() if not instant(v)]
    stamps = [instant(v) for v in actual.values() if instant(v)]
    if any(b < a for a,b in zip(stamps, stamps[1:])):
        warnings.append('Actual OOOI times are out of order')
    if any(s > datetime.now(timezone.utc) for s in stamps):
        warnings.append('Actual times cannot be in the future')
    if not result['captain'] or not result['first_officer']:
        warnings.append('Check captain and first officer names')
    if result['role'] not in ('PF','PM'):
        warnings.append('Select PF or PM')
    if not result['registration'] or not result['aircraft_type']:
        warnings.append('Check aircraft registration and type')
    if not result['origin'] or not result['destination']:
        warnings.append('Check departure and arrival stations')
    result['warnings'] = warnings
    return result


def monthly(flights):
    groups = {}
    for item in flights:
        group = groups.setdefault(item['month'], dict(month=item['month'], legs=0, actual=0, scheduled=0,
            greater_of=0, actual_count=0, scheduled_count=0, greater_of_count=0, paired_delta=0, paired_count=0))
        group['legs'] += 1
        for key in ('actual','scheduled','greater_of'):
            value = item['minutes'][key]
            if value is not None:
                group[key] += value
                group[key+'_count'] += 1
        if all(item['minutes'][k] is not None for k in ('actual','scheduled')):
            group['paired_delta'] += item['minutes']['actual']-item['minutes']['scheduled']
            group['paired_count'] += 1
    return sorted(groups.values(), key=lambda x:x['month'], reverse=True)


def register(app, db, Leg, history, airport_zone):
    def owned(leg_id):
        return Leg.query.filter_by(id=leg_id, user_id=current_user.id).first()

    @app.get('/flight-time/logbook/flights')
    def flight_log_flights():
        items = [flight(r, history, airport_zone) for r in Leg.query.filter_by(user_id=current_user.id).order_by(Leg.id.desc()).all()]
        items.sort(key=lambda x:(x['date'], x['id']), reverse=True)
        return jsonify(flights=items, months=monthly(items))

    @app.patch('/flight-time/logbook/flights/<int:leg_id>')
    def flight_log_edit(leg_id):
        row = owned(leg_id)
        if not row:
            return jsonify(error='Flight not found'),404
        body = request.get_json(silent=True)
        fields = {'registration','aircraft_type','captain','first_officer','departure_gate','arrival_gate','role','remarks'}
        if not isinstance(body, dict) or set(body)-fields or any(not isinstance(v,str) or len(v)>2000 for v in body.values()):
            return jsonify(error='Invalid flight details'),400
        if 'role' in body and body['role'] not in ('','PF','PM'):
            return jsonify(error='Choose PF or PM'),400
        data = dict(row.data or {})
        data['flight_log'] = {**data.get('flight_log',{}), **{k:v.strip() for k,v in body.items()}}
        row.data = data
        db.session.commit()
        return jsonify(flight=flight(row,history,airport_zone))

