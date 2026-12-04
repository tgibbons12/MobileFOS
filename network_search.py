"""Search the published master timetable, including both directions and all fleets."""
import re
from eqp_codes import scheduling_eqp
from pairing_engine import COL, timetable_endpoints
from schedule_source import MASTER_SCHEDULE_PATH, schedule_rows


def _clock_minutes(value):
    """Accept HHMM or HH:MM, rejecting unknown/malformed timetable times."""
    value = str(value or "").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):?[0-5]\d", value):
        return None
    digits = value.replace(":", "")
    return int(digits[:2]) * 60 + int(digits[2:])


def network_rows(path=MASTER_SCHEDULE_PATH):
    rows = []
    for row in schedule_rows(path):
        if len(row) <= COL['OPR']:
            continue
        def cell(key):
            return row[COL[key]].strip().upper()
        eqp, division = scheduling_eqp(cell('FLEET'))
        for suffix, (origin, destination) in zip(('OB', 'IB'), timetable_endpoints(row)):
            flight = cell('FLT_' + suffix).removesuffix('.0')
            if not origin or not destination or not flight:
                continue
            rows.append(dict(operator=cell('OPR'), fleet=cell('FLEET'), eqp=eqp, division=division,
                             aircraft=cell('AC'), origin=origin, destination=destination,
                             codeshare=row[16].upper() if len(row) > 16 else '',
                             flight=flight, departure=cell('DEP_' + suffix),
                             arrival=cell('ARR_' + suffix), block=cell('BLK_' + suffix)))
    return rows


def search_network(filters, path=MASTER_SCHEDULE_PATH):
    rows = network_rows(path)
    facets = {key: sorted({r[key] for r in rows if r[key]}) for key in ('operator', 'fleet', 'eqp', 'division')}
    origin = str(filters.get('origin', '')).strip().upper()
    destination = str(filters.get('destination', '')).strip().upper()
    both_directions = filters.get('both_directions') == '1' and origin and destination
    if both_directions:
        directions = {(origin, destination), (destination, origin)}
        rows = [row for row in rows if (row['origin'], row['destination']) in directions]
    for key in ('operator', 'fleet', 'eqp', 'division', 'origin', 'destination', 'flight'):
        if both_directions and key in ('origin', 'destination'):
            continue
        value = str(filters.get(key, '')).strip().upper()
        if key == 'division':
            value = value.removeprefix('/')
        if value:
            rows = [r for r in rows if r[key] == value]
    start, end = None, None
    for key in ('departure_from', 'departure_to'):
        raw = str(filters.get(key, '')).strip()
        parsed = _clock_minutes(raw)
        if raw and parsed is None:
            raise ValueError("Departure times must use HH:MM (00:00–23:59)")
        if key == 'departure_from':
            start = parsed
        else:
            end = parsed
    if start is not None or end is not None:
        def in_window(row):
            minute = _clock_minutes(row['departure'])
            if minute is None:
                return False
            if start is not None and end is not None and start > end:
                return minute >= start or minute <= end
            return (start is None or minute >= start) and (end is None or minute <= end)
        rows = [row for row in rows if in_window(row)]
    sort = str(filters.get('sort', '')).strip()
    if sort not in ('', 'route', 'departure', 'block'):
        raise ValueError("Unknown network sort order")
    route_key = lambda r: (r['origin'], r['destination'], r['departure'], r['operator'], r['flight'])
    if sort in ('departure', 'block'):
        field = 'departure' if sort == 'departure' else 'block'
        def sort_key(row):
            raw = str(row[field]).replace(':', '')
            if field == 'block':
                minutes = int(raw[:2]) * 60 + int(raw[2:]) if re.fullmatch(r"\d{2}[0-5]\d", raw) else None
            else:
                minutes = _clock_minutes(raw)
                if minutes is not None and start is not None and end is not None and start > end:
                    minutes = (minutes - start) % (24 * 60)
            return (minutes if minutes is not None else 100000, route_key(row))
        rows.sort(key=sort_key)
    else:
        rows.sort(key=route_key)
    try:
        page = max(0, int(filters.get('page', 0)))
    except (ValueError, TypeError):
        raise ValueError("Invalid page number") from None
    return dict(results=rows[page * 100:(page + 1) * 100], total=len(rows), page=page, **facets)
