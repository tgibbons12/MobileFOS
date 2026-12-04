"""737 simulator rating labels and the operator's SFP bump estimate."""
import re


def thrust_rating(setting):
    key = str(setting or '').upper().replace('D-', '').replace('-', '').replace(' ', '')
    return {'TO': 26, 'TO1': 24, 'TO2': 22, '26K': 26, '24K': 24,
            '22K': 22, 'BUMP': 27, 'TOB': 27, '27K': 27,
            '27KBUMP': 27}.get(key, 26)


def sfp_eligible(icao, aircraft_name):
    name = str(aircraft_name or '').upper()
    return str(icao).upper() == 'B738' and 'SFP' in name and bool(
        re.search(r'(?:B?737|B738)', name.replace('-', '').replace(' ', '')))


def bump_limit(weight_thousands, structural=None, landing=None):
    """Operator estimate, capped by structural and landing limits."""
    limits = [float(weight_thousands) + 1.0]
    limits.extend(float(cap) for cap in (structural, landing) if cap and float(cap) > 0)
    return min(limits)
