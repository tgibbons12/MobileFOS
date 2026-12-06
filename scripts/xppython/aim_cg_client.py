"""Read a flight-scoped MobileCCI aim-CG packet in an OFP worker thread."""
from datetime import datetime, timezone
import json
import math
import re
import urllib.request
from urllib.parse import urlencode
import xml.etree.ElementTree as ET

CG_TARGET_AIRCRAFT = {'A319', 'A320', 'A20N', 'A321', 'A21N', 'A333', 'A339'}


def _flight(value):
    match = re.search(r'(\d+)$', str(value).strip())
    return str(int(match.group(1))) if match else str(value).upper()


def _departure_date(flight):
    if flight.get('_raw_xml'):
        stamp = ET.fromstring(flight['_raw_xml']).findtext('times/sched_out')
        if stamp:
            return datetime.fromtimestamp(int(stamp), tz=timezone.utc).date().isoformat()
    return flight.get('date')


def validate_packet(packet, flight):
    if not isinstance(packet, dict) or packet.get('schema_version') not in {1, 2}:
        raise ValueError('Unsupported CG packet')
    if packet.get('aircraft') not in CG_TARGET_AIRCRAFT or packet['aircraft'] != flight.get('icaocode'):
        raise ValueError('CG packet aircraft does not match the OFP')
    if _flight(packet.get('flight_number')) != _flight(flight.get('flight_number')):
        raise ValueError('CG packet flight number does not match the OFP')
    if (packet.get('origin'), packet.get('destination')) != (flight.get('origin_icao'), flight.get('dest_icao')):
        raise ValueError('CG packet route does not match the OFP')
    date = _departure_date(flight)
    if not date or packet.get('departure_date') != date:
        raise ValueError('CG packet departure date does not match the OFP')
    aim = packet.get('aim_cg') or {}
    value = aim.get('value')
    expected_basis = 'ZFW' if packet['schema_version'] == 2 else 'TOW'
    if (aim.get('basis') != expected_basis or aim.get('unit') != 'percent_mac'
            or isinstance(value, bool) or not isinstance(value, (float, int))
            or not math.isfinite(value) or not 0 < value < 100):
        raise ValueError('Invalid aim CG value or basis')
    if packet.get('apply_loading') is not False:
        raise ValueError('This receiver accepts target-only packets')
    load = packet.get('wbd_load')
    if load is not None:
        if not isinstance(load,dict) or load.get('schema_version') != 1 or load.get('unit') != 'lb':
            raise ValueError('Unsupported CCI load packet')
        planned, actual = load.get('planned', {}), load.get('actual', {})
        for section in (planned,actual):
            if not isinstance(section,dict):
                raise ValueError('Invalid CCI load section')
            for key in ('pax_count','cargo_lbs','forward_lbs','aft_lbs'):
                value = section.get(key)
                if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value < 0:
                    raise ValueError('Invalid CCI load weight/count')
            if section['forward_lbs'] + section['aft_lbs'] != section['cargo_lbs']:
                raise ValueError('CCI cargo bins do not sum to total')
            if section['pax_count'] != int(section['pax_count']):
                raise ValueError('CCI passenger count must be whole')
        for section,key in ((planned,'zfw_lbs'),(planned,'pax_weight_lbs'),(actual,'expected_zfw_lbs')):
            value = section.get(key)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value <= 0:
                raise ValueError('Invalid CCI load reference weight')
        if (planned['pax_count'] != flight.get('pax_count_xml')
                or planned.get('zfw_lbs') != flight.get('est_zfw_xml')
                or planned['pax_weight_lbs'] != flight.get('pax_weight')
                or planned['cargo_lbs'] != flight.get('cargo_xml')):
            raise ValueError('CCI planned load does not match OFP')
        if abs(actual['pax_count']-planned['pax_count']) > 3 or abs(actual['cargo_lbs']-planned['cargo_lbs']) > planned['cargo_lbs']*.03+1:
            raise ValueError('CCI load variation outside policy')
    return packet


def fetch_aim_cg(flight):
    inputs = {
        'aircraft':flight.get('icaocode',''), 'flight_number':flight.get('flight_number',''),
        'origin':flight.get('origin_icao',''), 'destination':flight.get('dest_icao',''),
        'departure_date':_departure_date(flight) or '',
    }
    if flight.get('cargo_xml') is not None:
        inputs.update(planned_cargo_lbs=flight['cargo_xml'],
            planned_pax=flight['pax_count_xml'], pax_weight_lbs=flight['pax_weight'],
            planned_zfw_lbs=flight['est_zfw_xml'])
    url = 'https://mobilefos-production.up.railway.app/api/plugin/aim-cg?' + urlencode(inputs)
    request = urllib.request.Request(url, headers={'Accept':'application/json', 'User-Agent':'NACCloseout/CG-1'})
    with urllib.request.urlopen(request, timeout=10) as response:
        if response.geturl() != url:
            raise ValueError('CG packet URL redirected unexpectedly')
        content = response.read(65537)
    if len(content) > 65536:
        raise ValueError('CG packet exceeds size limit')
    return validate_packet(json.loads(content), flight)
