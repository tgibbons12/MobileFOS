"""Bounded simulator estimates from existing same-flight runway analyses."""
import math
import re


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def estimate_intersection(base, target_length, candidates, oat):
    """Interpolate V1 and assumed temperature; never extrapolate or invent data.

    Inputs combine runway metadata with parsed TPS-line fields. Matching VR/V2
    and configuration are proxies for comparable weight and analysis conditions.
    This is a simulation estimate, not a certified performance calculation.
    """
    full = _number(base.get('length'))
    target = _number(target_length)
    temp = _number(oat)
    v1 = _number(base.get('v1'))
    at = _number(base.get('at'))
    if None in (full, target, temp, v1, at) or not 0 < target < full or at < temp:
        return None
    heading = re.match(r'^\d{1,2}', str(base.get('id', '')))
    if not heading:
        return None
    base_heading = int(heading.group())
    base_vr = _number(base.get('vr'))
    base_v2 = _number(base.get('v2'))
    base_wind = _number(base.get('HD'))
    donors = []
    for row in candidates:
        length = _number(row.get('length'))
        donor_v1 = _number(row.get('v1'))
        donor_at = _number(row.get('at'))
        other_heading = re.match(r'^\d{1,2}', str(row.get('id', '')))
        if row.get('_synthetic') or row.get('_synthetic_whole') or row.get('runway_message'):
            continue
        if not other_heading:
            continue
        # Flap, bleed and thrust rating define the comparison family. VR/V2,
        # runway direction and slope influence the ranking below; requiring
        # exact equality made virtually every real-world donor disappear.
        if any(str(row.get(k, '')).strip().upper() !=
               str(base.get(k, '')).strip().upper()
               for k in ('flaps', 'bld', 'thr')):
            continue
        donor_wind = _number(row.get('HD'))
        if base_wind is None or donor_wind is None or abs(base_wind - donor_wind) > 3:
            continue
        if None in (length, donor_v1, donor_at) or not 0 < length <= target:
            continue
        if not 0 < donor_v1 <= v1 or not temp <= donor_at <= at:
            continue
        donor_vr = _number(row.get('vr'))
        donor_v2 = _number(row.get('v2'))
        if base_vr is None or base_v2 is None or donor_vr is None or donor_v2 is None:
            continue
        speed_gap = abs(base_vr - donor_vr) + abs(base_v2 - donor_v2)
        if speed_gap > 12:
            continue
        donor_heading = int(other_heading.group())
        heading_gap = abs(base_heading - donor_heading)
        heading_gap = min(heading_gap, 36 - heading_gap)
        same_direction = heading_gap <= 1
        length_gap = target - length
        # Prefer a parallel/same-direction donor, then the closest available
        # length and speed schedule. This still permits another runway when a
        # suitable parallel does not exist.
        rank = (1 if same_direction else 0, -length_gap, -speed_gap)
        donors.append((rank, length, donor_v1, donor_at, str(row.get('id'))))
    if not donors:
        return None
    _, length, donor_v1, donor_at, donor_id = max(donors, key=lambda item: item[0])
    fraction = (full - target) / (full - length)
    return {'v1': str(math.floor(v1 + fraction * (donor_v1 - v1))),
            'at': str(math.floor(at + fraction * (donor_at - at))),
            'source': donor_id}
