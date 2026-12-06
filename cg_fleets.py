"""CCI aim-CG / load packet: one registry, one builder, one shape for every fleet.

CCI alone decides, per fleet, whether a flight gets an aim CG, on what basis
and range, and what load goes with it. Receivers (X-Plane loader, WebACARS)
keep no fleet lists: they apply the packet when the aircraft matches, and an
unlisted fleet gets an explicit "no target" packet rather than an error.

The aim CG is a loading target only. Closeouts, final loadsheets and takeoff
data report the aircraft's actual weights and CG.

Packet shape (every fleet)::

    aircraft, aircraft_family, flight_number, origin, destination,
    departure_date, apply_loading: False,
    aim_cg:   {basis: 'ZFW'|'TOW', unit: 'percent_mac', value, range: {min, max}}
    wbd_load: {schema_version, unit: 'lb', planned: {...}, actual: {...}, instructions?}

A no-target packet has aim_cg None, no_target True and a reason.
schema_version stays 1 (TOW), 2 (ZFW) or 3 (MD80 master) so receivers
installed before this change keep working.
"""
from datetime import datetime, timezone
import random
import re

from fleet_codes import fleet_type_icao
from loadplan_payload import build_load_packet as _load_bins
from TRIMSETTING import get_trim_setting

GENERATED, MASTER_TPS, LOADPLAN, PLANNED = 'generated', 'master_tps', 'loadplan', 'planned'


def _entry(family, basis, low, high, source, mode=None, max_zfw=300000, max_cargo=100000):
    return dict(family=family, basis=basis, range=(low, high), source=source,
                mode=mode, max_zfw_lbs=max_zfw, max_cargo_lbs=max_cargo)


_A32F = {t: _entry(t, 'ZFW', 20.0, 34.0, GENERATED, 28.3) for t in ('A319', 'A320', 'A20N', 'A321', 'A21N')}
_A330 = {t: _entry(t, 'ZFW', 20.0, 34.0, GENERATED, 28.3, 500000) for t in ('A333', 'A339')}
_B737 = {t: _entry('B737', 'TOW', 18.0, 24.0, PLANNED, 21.6) for t in ('B736', 'B737', 'B738', 'B739', 'B38M')}
_MD80 = {t: _entry('MD80', 'TOW', 8.0, 19.0, MASTER_TPS) for t in ('MD80', 'MD81', 'MD82', 'MD83', 'MD87', 'MD88')}
_MD11 = {'MD11': _entry('MD11', 'ZFW', 9.0, 35.0, LOADPLAN, max_zfw=500000, max_cargo=250000)}  # MD-11F
# E-Jets: TOW basis, which is what the X-Crafts loader and the E-Jet takeoff
# data take. The receiver still checks the installed aircraft's own CGLIM.
_EJET = {t: _entry(t, 'TOW', 15.0, 25.0, GENERATED, 20.0) for t in ('E170', 'E175', 'E190', 'E195')}

REGISTRY = {**_A32F, **_A330, **_B737, **_MD80, **_MD11, **_EJET}

# SimBrief/ICAO spellings of a registry type that are the same aircraft.
ALIASES = {
    'S80': 'MD80', 'M80': 'MD80',
    'E70L': 'E170', 'E70S': 'E170', 'E70W': 'E170', 'E17X': 'E170',
    'E75L': 'E175', 'E75S': 'E175', 'E75W': 'E175',
    'E19L': 'E190', 'E19S': 'E190',
    'E95L': 'E195',
}


def canonical(aircraft):
    """Fleet code or ICAO type -> registry type (or the normalised code)."""
    code = fleet_type_icao(str(aircraft or '').upper().replace(' ', ''))
    for prefix in ('A319', 'A320', 'A321'):
        if code.startswith(prefix) and code != prefix:
            return prefix          # 'A319-115' and the like
    code = code.replace('-', '')
    return ALIASES.get(code, code)


def fleet(aircraft):
    """Registry entry, or None when CCI sets no target for this fleet."""
    return REGISTRY.get(canonical(aircraft))


def _identity(record, aircraft):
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


def _sample(seed, low, high, mode):
    return round(random.Random(seed).triangular(low, high, mode), 1)


def _aim(entry, value, **extra):
    low, high = entry['range']
    return dict(basis=entry['basis'], unit='percent_mac', value=value,
                range={'min': low, 'max': high}, **extra)


def _with_range(packet, entry):
    aim = dict(packet.get('aim_cg') or {})
    aim.setdefault('range', {'min': entry['range'][0], 'max': entry['range'][1]})
    return dict(packet, aim_cg=aim)


def _wbd(record, seed, entry):
    if record.get('planned_cargo_lbs') is None:
        return None
    return _load_bins(seed, record['planned_cargo_lbs'], record['planned_pax'],
                      record['pax_weight_lbs'], record['planned_zfw_lbs'],
                      maximum_zfw_lbs=entry['max_zfw_lbs'], maximum_cargo_lbs=entry['max_cargo_lbs'])


def no_target(record, aircraft, reason):
    _, flight_number, departure = _identity(record, aircraft)
    return dict(schema_version=0, leg_id=record.get('id'), aircraft=aircraft, aircraft_family=None,
                flight_number=flight_number, origin=str(record.get('origin') or ''),
                destination=str(record.get('destination') or ''), departure_date=departure,
                aim_cg=None, wbd_load=None, apply_loading=False, no_target=True, reason=reason)


def _packet_aircraft(record, payload):
    """The flight's type: fleet code first; the released OFP's own spelling
    when it is the same aircraft (e.g. fleet E7S, OFP E75L)."""
    fleet_code = str(record.get('fleet_type') or record.get('icaocode') or record.get('aircraft') or '')
    released = str((payload or {}).get('release_aircraft_icao') or '').upper().replace('-', '')
    base = canonical(fleet_code) if fleet_code else canonical(released)
    if base not in REGISTRY and released and canonical(released) in REGISTRY:
        base = canonical(released)      # unmapped fleet code; the release names the type
    literal = released if released and canonical(released) == base and base in REGISTRY else base
    return base, literal


def build_load_packet(record, payload=None):
    """The one CCI packet for a flight.

    record: leg identity (fleet_type or icaocode, flight_number, origin and
    destination ICAO, dep_date) plus, when known, planned_cargo_lbs,
    planned_pax, pax_weight_lbs, planned_zfw_lbs.
    payload: the cached release payload, if any (aircraft_master_load,
    loadplan_balance, aircraft_load_inputs, release_aircraft_icao).
    Raises ValueError only for invalid planned load inputs.
    """
    payload = payload or {}
    record = {**record, **(payload.get('aircraft_load_inputs') or {})}
    base, aircraft = _packet_aircraft(record, payload)
    entry = REGISTRY.get(base)
    if entry is None:
        return no_target(record, aircraft, f'NO CCI CG TARGET FOR {aircraft or "UNKNOWN AIRCRAFT"}')
    source = entry['source']
    master = payload.get('aircraft_master_load') or {}

    if source == MASTER_TPS:
        # Only the authenticated master TPS/WBD; an older release is regenerated.
        if str(master.get('aircraft') or '').startswith('MD8') or master.get('aircraft') == 'S80':
            return _with_range(master, entry)
        return no_target(record, aircraft, 'REGENERATE CCI RELEASE FOR MD80 MASTER TPS / WBD')

    seed, flight_number, departure = _identity(record, base)
    common = dict(leg_id=record.get('id'), aircraft=aircraft, aircraft_family=entry['family'],
                  flight_number=flight_number, origin=str(record.get('origin') or ''),
                  destination=str(record.get('destination') or ''), departure_date=departure)

    if source == LOADPLAN:
        if master.get('aircraft') == 'MD11':
            packet = _with_range(master, entry)
        else:
            balance = payload.get('loadplan_balance') or {}
            if balance.get('zfw_mac') is None:
                return no_target(record, aircraft, 'REGENERATE CCI RELEASE FOR MD-11 LOADPLAN')
            zfw_cg = round(balance['zfw_mac'], 1)
            revision = str((payload.get('aircraft_release') or {}).get('revision') or '')
            packet = dict(schema_version=2, revision=int(revision) if revision.isdigit() else revision or None, **common,
                          aim_cg=_aim(entry, zfw_cg),
                          cci_planned_balance={'zfw_cg_percent_mac': zfw_cg,
                                               'tow_cg_percent_mac': round(balance['tow_mac'], 1)},
                          apply_loading=False, envelope_validation='required_before_loading')
    elif entry['basis'] == 'ZFW':
        target = _sample(seed, *entry['range'], entry['mode'])
        # CCI paperwork proxy only, not a fuel-moment model or an achieved
        # balance. The receiver targets ZFW CG, not this TOW.
        tow_cg = round(min(entry['range'][1], target + 0.3), 1)
        trim = (get_trim_setting(base, tow_cg) or {}).get('trim')
        low, high = entry['range']
        packet = dict(schema_version=2, revision=2, **common,
                      aim_cg=_aim(entry, target, bias='slightly_aft_near_zero_trim',
                                  selection_band={'min': low, 'max': high,
                                                  'source': 'user_requested_simulator_test_band'},
                                  preferred_trim_up_deg=0.0),
                      cci_planned_balance={'zfw_cg_percent_mac': target, 'tow_cg_percent_mac': tow_cg,
                                           'stab': trim, 'tow_method': 'simulated_zfw_plus_0_3_pct_mac_cci_only'},
                      envelope_validation='required_before_loading', apply_loading=False)
    else:
        # TOW basis (737 planning CG, E-Jets): the same value the TPS prints.
        target = _sample(seed, *entry['range'], entry['mode'])
        packet = dict(schema_version=1, revision=1, **common, aim_cg=_aim(entry, target),
                      cci_planned_balance={'tow_cg_percent_mac': target},
                      envelope_validation='required_before_loading', apply_loading=False)

    if not packet.get('wbd_load'):
        load = _wbd(record, seed, entry)
        if load is not None:
            packet['wbd_load'] = load
    return packet


def record_from_ofp(root):
    """Leg identity and planned load from a SimBrief OFP, in pounds."""
    record = dict(id=None, icaocode=root.findtext('aircraft/icaocode'),
                  dep_date=datetime.fromtimestamp(int(root.findtext('times/sched_out')),
                                                  tz=timezone.utc).date().isoformat(),
                  flight_number=root.findtext('general/flight_number'),
                  origin=root.findtext('origin/icao_code'),
                  destination=root.findtext('destination/icao_code'))
    if (root.findtext('aircraft/basetype') or root.findtext('aircraft/base_type') or '').upper() == 'A339':
        record['icaocode'] = 'A339'
    return record


def packet_from_ofp(root):
    """The packet for a standalone OFP (TPS writer). Same builder, same value."""
    record = record_from_ofp(root)
    payload = {}
    entry = fleet(record['icaocode'])
    if entry and entry['source'] == MASTER_TPS:
        from md80_master import from_ofp
        payload['aircraft_master_load'] = from_ofp(root)
    elif entry and entry['source'] == LOADPLAN:
        from loadplan_engine import md11_balance
        payload['loadplan_balance'] = md11_balance(root)
    return build_load_packet(record, payload)
