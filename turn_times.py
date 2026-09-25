"""Project a minimum 30-minute turn without changing published pairings."""
import re


def minutes(value):
    text = re.sub(r'[^0-9]', '', str(value or ''))
    if len(text) != 4 or int(text[:2]) > 23 or int(text[2:]) > 59:
        return None
    return int(text[:2]) * 60 + int(text[2:])


def clock(value):
    value = round(value) % 1440
    return f'{value // 60:02d}:{value % 60:02d}'


def shift(published, current):
    a, b = minutes(published), minutes(current)
    if a is None or b is None:
        return 0
    # Match the app's existing clock-only convention: up to 3h early.
    return (b - a + 180) % 1440 - 180


def project_day(legs, current, overnight=None):
    """current maps leg index to independent operational data, not auto estimates.

    The optional overnight constraint is supplied by project_sequence. Completed
    records supply actual arrival but are not retimed. Undated published schedules
    use station-local clocks, so each connection compares the same timezone.
    """
    result = {}
    previous = None
    for i, leg in enumerate(legs):
        data = current.get(i, {})
        dep, arr = minutes(leg.get('dep_local')), minutes(leg.get('arr_local'))
        if dep is None or arr is None:
            previous = None
            continue
        out = data.get('est_out') or data.get('sched_out') or leg['dep_local']
        incoming = data.get('actual_arrival_local') or data.get('est_in') or data.get('sched_in') or leg['arr_local']
        dep_delay = data.get('actual_departure_delay', shift(leg['dep_local'], out))
        arr_delay = data.get('actual_arrival_delay', shift(leg['arr_local'], incoming))
        extra = 0
        reason = '30-minute turn after inbound'
        if i == 0 and overnight and not data.get('completed_flight'):
            extra = max(0, overnight['delay'] + overnight['minimum'] - overnight['gap'] - dep_delay)
            reason = 'Rest after previous duty day'
        if previous and not data.get('completed_flight'):
            prev_leg, prev_arr, prev_delay = previous
            if prev_leg.get('destination') == leg.get('origin'):
                gap = (dep - prev_arr) % 1440
                extra = max(0, prev_delay + 30 - gap - dep_delay)
        dep_delay += extra
        arr_delay += extra
        result[i] = dict(est_out=clock(dep + dep_delay), est_in=clock(arr + arr_delay),
                         turn_delay_minutes=extra, turn_reason=reason,
                         departure_delay_minutes=dep_delay, arrival_delay_minutes=arr_delay,
                         departure_day_offset=(dep + dep_delay) // 1440,
                         arrival_day_offset=(arr + arr_delay) // 1440)
        previous = (leg, arr, arr_delay)
    return result


def project_sequence(days, current, rest_minutes=600, brief_minutes=60, debrief_minutes=30):
    """Carry delays over rest periods as well as same-day connections."""
    result, previous = {}, None
    for day in days:
        legs = day.get('legs') or []
        if not legs:
            previous = None
            continue
        overnight = None
        first = legs[0]
        if previous and previous[0]['legs'][-1].get('destination') == first.get('origin'):
            prior_day, prior_result = previous
            last = prior_day['legs'][-1]
            arr, dep = minutes(last.get('arr_local')), minutes(first.get('dep_local'))
            if arr is not None and dep is not None and prior_result:
                release, report = minutes(prior_day.get('release')), minutes(day.get('report'))
                debrief = (release-arr) % 1440 if release is not None else debrief_minutes
                brief = (dep-report) % 1440 if report is not None else brief_minutes
                gap = (dep-arr) % 1440
                try:
                    # PBS hotel rest is decimal hours, from release to report.
                    gap = round(float(prior_day['hotel_rest']) * 60) + debrief + brief
                except (KeyError, TypeError, ValueError):
                    try:
                        days_apart = int(first['da'].split('/')[1]) - int(last['da'].split('/')[1])
                        gap += max(0, days_apart-1) * 1440
                    except (KeyError, ValueError, IndexError):
                        pass
                last_estimate = prior_result.get(len(prior_day['legs'])-1)
                if last_estimate:
                    overnight = dict(delay=last_estimate['arrival_delay_minutes'], gap=gap,
                                     minimum=rest_minutes + debrief + brief)
        projected = project_day(legs, current.get(day['duty_day'], {}), overnight)
        result.update({(day['duty_day'], i): value for i, value in projected.items()})
        previous = day, projected
    return result
