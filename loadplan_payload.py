"""Stable planned WBD bins and a separate server-generated closeout variation.

All masses here are pounds. Planned values never change when variation is
requested. This is a simulator loading policy, not a physical CG model.
"""
from datetime import datetime, timezone
import math
import random
import re


def load_identity(aircraft, flight, origin, destination, departure):
    number = re.search(r'(\d+)$', str(flight or '').strip())
    flight = str(int(number.group(1))) if number else str(flight or '').upper()
    return ':'.join(map(str, (aircraft, flight, origin, destination, departure)))


def cargo_split(cargo_lbs, identity, maximum_lbs=100000):
    try:
        cargo = float(cargo_lbs)
    except (TypeError, ValueError) as exc:
        raise ValueError('Invalid planned cargo weight') from exc
    if not math.isfinite(cargo) or not 0 <= cargo <= maximum_lbs:
        raise ValueError('Invalid planned cargo weight')
    cargo = int(round(cargo))
    adjustment = random.Random(identity + ':wbd-cargo').choice([-200, 0, 200])
    forward = max(0, min(cargo // 2 + adjustment, cargo))
    # Whole pounds, not independent 100-lb rounding: the displayed bins must
    # conserve the OFP mass that is sent to the simulator.
    aft = cargo-forward
    return {'forward_lbs': forward, 'aft_lbs': aft, 'cargo_lbs': forward+aft}


def identity_from_ofp(root):
    day = datetime.fromtimestamp(int(root.findtext('times/sched_out')), timezone.utc).date().isoformat()
    return load_identity(root.findtext('aircraft/icaocode'), root.findtext('general/flight_number'),
        root.findtext('origin/icao_code'), root.findtext('destination/icao_code'), day)


def build_load_packet(identity, cargo_lbs, pax_count, pax_weight_lbs, planned_zfw_lbs, *, maximum_zfw_lbs=300000,
                      maximum_cargo_lbs=100000):
    try:
        values = [float(v) for v in (pax_count,pax_weight_lbs,planned_zfw_lbs)]
    except (TypeError, ValueError) as exc:
        raise ValueError('Complete planned load required') from exc
    if any(not math.isfinite(v) or v < 0 for v in values):
        raise ValueError('Invalid planned load')
    pax, pax_weight, zfw = values
    if pax != int(pax) or pax > 400 or not 50 <= pax_weight <= 400 or not 10000 <= zfw <= maximum_zfw_lbs:
        raise ValueError('Planned load outside supported simulator range')
    planned = dict(cargo_split(cargo_lbs, identity, maximum_cargo_lbs), pax_count=int(pax),
                   pax_weight_lbs=pax_weight, zfw_lbs=zfw)
    # Stable per flight: repeated Fetch/Load never rerolls the accepted load.
    rng = random.Random(identity + ':closeout-variation-v1')
    actual_pax = max(0, int(pax) + rng.randint(-3,3))
    actual_cargo = max(0, int(round(planned['cargo_lbs'] * rng.uniform(0.97,1.03))))
    ratio = planned['forward_lbs'] / planned['cargo_lbs'] if planned['cargo_lbs'] else 0.5
    forward = int(round(actual_cargo * ratio))
    actual = {'pax_count':actual_pax, 'cargo_lbs':actual_cargo,
        'forward_lbs':forward, 'aft_lbs':actual_cargo-forward,
        'expected_zfw_lbs':round(zfw + (actual_pax-pax)*pax_weight + actual_cargo-planned['cargo_lbs'])}
    return {'schema_version':1, 'unit':'lb', 'planned':planned, 'actual':actual,
        'policy':'pax_plus_minus_3_cargo_plus_minus_3_percent',
        'planned_document_unchanged':True}
