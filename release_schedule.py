"""Published release clocks; dispatch estimates and source XML stay untouched."""
from contextlib import contextmanager
from contextvars import ContextVar
import math
from datetime import datetime, timezone

from schedule_source import schedule_rows

_record = ContextVar('release_schedule_record', default=None)


def current_leg():
    """The owning CCI leg for this generation only. Never retain it globally."""
    return _record.get() or {}


def recorded_actual_times():
    """Only recorded, timezone-aware OOOI events; never substitute estimates."""
    record = _record.get() or {}
    values = {**(record.get('completed_flight') or {}), **(record.get('actual_times') or {})}
    result = {}
    for key in ('out', 'off', 'on', 'in'):
        try:
            value = datetime.fromisoformat(str(values.get(key) or '').replace('Z', '+00:00'))
            if value.tzinfo is not None:
                result[key] = value.astimezone(timezone.utc)
        except ValueError:
            pass
    return result


@contextmanager
def using_schedule(record):
    token = _record.set(record)
    try:
        yield
    finally:
        _record.reset(token)


def _clock(value):
    text = str(value or '').strip().replace(':', '')
    if not text.isdigit() or len(text) > 4:
        raise ValueError('Missing published clock')
    text = text.zfill(4)
    hours, minutes = int(text[:2]), int(text[2:])
    if hours > 23 or minutes > 59:
        raise ValueError('Invalid published clock')
    return hours * 3600 + minutes * 60


def _airport(root, name):
    return (root.findtext(name + '/iata_code') or
            root.findtext(name + '/icao_code') or '').strip().upper()


def _matches_airport(code, airport):
    return airport == code or (len(airport) == 4 and airport[0] in 'KC' and airport[1:] == code)


def local_clock(utc_time, offset):
    """HHMM with explicit fractional UTC offsets and midnight rollover."""
    try:
        utc_seconds = _clock(str(utc_time).rstrip('Z'))
        total = (utc_seconds // 60 + round(float(offset or 0) * 60)) % 1440
        return f'{total // 60:02d}{total % 60:02d}'
    except (TypeError, ValueError, OverflowError):
        return '0000'


def _master_clocks(root):
    number = (root.findtext('general/flight_number') or '').strip().lstrip('0')
    airline = (root.findtext('general/icao_airline') or '').strip().upper()
    origin, destination = _airport(root, 'origin'), _airport(root, 'destination')
    return master_clocks_for(number, airline, origin, destination)


def master_clocks_for(number, airline, origin, destination):
    """Unique published local clocks for a flight in either direction."""
    number = str(number or "").strip().lstrip("0")
    matches = set()
    for row in schedule_rows():
        if airline and row[15].upper() != airline:
            continue
        for flt, dep, arr, out, into, block in (
                (3, 5, 6, 9, 10, 11), (4, 7, 8, 12, 13, 14)):
            if (row[flt].lstrip('0') == number and number
                    and _matches_airport(row[dep], origin)
                    and _matches_airport(row[arr], destination)):
                matches.add((row[out], row[into], row[block]))
    # An ambiguous flight must not borrow a different schedule.
    return next(iter(matches)) if len(matches) == 1 else None


def published_timing(root):
    """Pairing, unique master timetable, stored schedule, then SimBrief fallback.

    Local clocks use the flight's explicit UTC offsets, including half hours.
    The timetable block is retained separately from its arrival clock.
    """
    def seconds(path):
        try:
            return int(float(root.findtext('times/' + path) or 0)) % 86400
        except (TypeError, ValueError, OverflowError):
            return 0

    fallback = dict(out=seconds('sched_out'), into=seconds('sched_in'),
                    block=seconds('sched_block'), air=seconds('sched_time_enroute'),
                    source='SimBrief')
    try:
        offsets = [float(root.findtext('times/' + key)) * 3600
                   for key in ('orig_timezone', 'dest_timezone')]
        if not all(math.isfinite(n) and abs(n) <= 14 * 3600 for n in offsets):
            return fallback
    except (TypeError, ValueError):
        return fallback

    record = _record.get() or {}
    choices = [(record.get('pairing_sched_out'), record.get('pairing_sched_in'), None, 'pairing')]
    try:
        master = _master_clocks(root)
        if master:
            choices.append((*master, 'master schedule'))
    except (OSError, ValueError, KeyError):
        pass
    choices.append((record.get('sched_out'), record.get('sched_in'), None, 'stored schedule'))
    for out, into, block, source in choices:
        try:
            utc_out = int(_clock(out) - offsets[0]) % 86400
            utc_in = int(_clock(into) - offsets[1]) % 86400
            duration = _clock(block) if block else (utc_in - utc_out) % 86400
            taxi = seconds('taxi_out') + seconds('taxi_in')
            if duration <= 0 or duration < taxi:
                continue
            return dict(out=utc_out, into=utc_in, block=duration,
                        air=duration - taxi, source=source)
        except (TypeError, ValueError):
            continue
    return fallback
