"""Simulator aim-CG packet. A request is distinct from achieved balance."""
from datetime import datetime, timezone
import random
import re
from TRIMSETTING import get_trim_setting
from loadplan_payload import build_load_packet


def _ofp_identity(root):
    departure = datetime.fromtimestamp(int(root.findtext('times/sched_out')),
                                      tz=timezone.utc).date().isoformat()
    return dict(id=None, dep_date=departure,
                flight_number=root.findtext('general/flight_number'),
                origin=root.findtext('origin/icao_code'),
                destination=root.findtext('destination/icao_code'))


def _cg_identity(record, aircraft):
    departure = str(record.get('dep_date') or '')
    for fmt in ('%m/%d/%y', '%m/%d/%Y', '%Y-%m-%d'):
        try:
            departure = datetime.strptime(departure, fmt).date().isoformat()
            break
        except ValueError:
            continue
    flight_number = str(record.get('flight_number') or '').upper().strip()
    number = re.search(r'(\d+)$', flight_number)
    if number:
        flight_number = str(int(number.group(1)))
    seed = ':'.join((aircraft, flight_number, str(record.get('origin') or ''),
                     str(record.get('destination') or ''), departure))
    return seed, flight_number, departure


def _sample_cg(seed, minimum=20.0, maximum=34.0, mode=28.3):
    return round(random.Random(seed).triangular(minimum, maximum, mode), 1)


def planned_737_tow_cg(root, aircraft):
    """Select a stable simulator TPS planning value directly on a TOW basis."""
    seed, _, _ = _cg_identity(_ofp_identity(root), aircraft)
    return _sample_cg(seed, 18.0, 24.0, 21.6)


def target_from_ofp(root):
    """Same normalized identity as the plugin; never an achieved CG."""
    if (root.findtext('aircraft/icaocode') or '').upper().replace('-','').startswith('MD8'):
        from md80_master import from_ofp
        return from_ofp(root)
    return build_a321_target(_ofp_identity(root),
        ('A339' if (root.findtext('aircraft/basetype') or
                    root.findtext('aircraft/base_type') or '').upper() == 'A339'
         else root.findtext('aircraft/icaocode')))


def build_a321_target(record, aircraft):
    raw_aircraft = str(aircraft or '').upper().replace(' ', '')
    if raw_aircraft.replace('-','').startswith('MD8') or raw_aircraft=='S80':
        from md80_master import build
        return build(record,aircraft)
    if raw_aircraft.startswith('A319'):
        aircraft = 'A319'
    elif raw_aircraft.startswith('A320'):
        aircraft = 'A320'
    elif raw_aircraft.startswith('A321'):
        aircraft = 'A321'
    else:
        aircraft = raw_aircraft.replace('-', '')
    if aircraft not in {'A319', 'A320', 'A20N', 'A321', 'A21N', 'A333', 'A339'}:
        raise ValueError('CG target packets support A319/A320/A321 and A330 families')
    seed, flight_number, departure = _cg_identity(record, aircraft)
    target = _sample_cg(seed)
    # User-authorized CCI paperwork proxy only, not a fuel-moment model or
    # achieved aircraft balance. The receiver must target ZFW CG, not this TOW.
    tow_cg = round(min(34.0, target + 0.3), 1)
    trim = (get_trim_setting(aircraft, tow_cg) or {}).get('trim')
    packet = {
        'schema_version': 2, 'leg_id': record['id'], 'revision': 2,
        'aircraft': aircraft, 'aircraft_family': aircraft,
        'flight_number': flight_number,
        'origin': str(record.get('origin') or ''),
        'destination': str(record.get('destination') or ''),
        'departure_date': departure,
        'aim_cg': {'basis': 'ZFW', 'unit': 'percent_mac', 'value': target,
                   'bias': 'slightly_aft_near_zero_trim',
                   'selection_band': {'min':20.0, 'max':34.0,
                                      'source':'user_requested_simulator_test_band'},
                   'preferred_trim_up_deg': 0.0},
        'cci_planned_balance': {'zfw_cg_percent_mac': target,
            'tow_cg_percent_mac': tow_cg, 'stab': trim,
            'tow_method': 'simulated_zfw_plus_0_3_pct_mac_cci_only'},
        'envelope_validation': 'required_before_loading',
        'apply_loading': False,
    }
    if record.get('planned_cargo_lbs') is not None:
        packet['wbd_load'] = build_load_packet(seed, record['planned_cargo_lbs'],
            record['planned_pax'], record['pax_weight_lbs'], record['planned_zfw_lbs'],
            maximum_zfw_lbs=500000 if aircraft in {'A333','A339'} else 300000)
    return packet
