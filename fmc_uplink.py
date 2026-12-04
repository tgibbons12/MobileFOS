"""Release-snapshot FMC data. No network requests or aircraft writes."""
import copy
import hashlib
import math
import xml.etree.ElementTree as ET


def _boeing_reserves(performance, aircraft):
    if not str(aircraft or '').upper().replace('-', '').startswith(('B7', 'B38', 'B39')):
        return
    # Preserve the component so repeated reads cannot add alternate fuel twice.
    if 'finalReserveFuelLbs' not in performance:
        performance['finalReserveFuelLbs'] = performance.get('reservesLbs')
    final = performance['finalReserveFuelLbs']
    alternate = performance.get('alternateFuelLbs')
    performance['reservesLbs'] = round(final + alternate, 3) if final is not None and alternate is not None else None
    performance['reservesLabel'] = 'Alternate fuel + final reserve fuel'


def build_fmc_uplink(root, flight, release):
    def text(path):
        return (root.findtext(path) or '').strip()
    def number(path, node=None):
        value = ((node.findtext(path) or '').strip() if node is not None else text(path))
        try:
            result = float(value)
        except (TypeError, ValueError):
            return None
        return result if math.isfinite(result) else None
    def tree(node):
        if not len(node):
            return (node.text or '').strip()
        result = {}
        for child in node:
            result.setdefault(child.tag, []).append(tree(child))
        return result
    if not release or not release.get('token') or not flight.get('date'):
        raise ValueError('Release identity required')
    normalize = lambda value: str(value or '').strip().lstrip('0') or '0'
    if (text('origin/icao_code') != flight['orig'] or text('destination/icao_code') != flight['dest']
            or normalize(text('general/flight_number')) != normalize(flight['flight'])):
        raise ValueError('Uplink flight mismatch')
    if text('general/release') != str(release['revision']):
        raise ValueError('Uplink revision mismatch')
    from datetime import datetime, timezone
    date = datetime.fromtimestamp(float(text('times/sched_out')), timezone.utc).date().isoformat()
    if date != flight['date']:
        raise ValueError('Uplink date mismatch')
    units = text('params/units').lower()
    if units not in ('kg', 'kgs', 'lb', 'lbs'):
        raise ValueError('Unrecognized OFP weight units')
    factor = 2.20462262 if units in ('kg', 'kgs') else 1.0
    def lbs(path):
        value = number(path)
        return round(value * factor, 3) if value is not None and value >= 0 else None
    fixes = []
    for node in root.findall('navlog/fix'):
        fix = {}
        for key in ('ident', 'type', 'via_airway', 'stage'):
            fix[key] = (node.findtext(key) or '').strip() or None
        for key in ('pos_lat', 'pos_long', 'altitude_feet', 'wind_dir', 'wind_spd', 'oat'):
            try:
                v = float(node.findtext(key))
                fix[key] = v if math.isfinite(v) else None
            except (TypeError, ValueError):
                fix[key] = None
        # Missing coordinates remain unavailable; never create zero-position fixes.
        if fix['pos_lat'] is not None and not -90 <= fix['pos_lat'] <= 90:fix['pos_lat'] = None
        if fix['pos_long'] is not None and not -180 <= fix['pos_long'] <= 180:fix['pos_long'] = None
        if fix['ident']:fixes.append(fix)
    def waypoint_weather(node, sequence):
        return dict(
            sequence=sequence, ident=(node.findtext('ident') or '').strip() or None,
            phase=(node.findtext('stage') or '').strip() or None,
            latitudeDeg=number('pos_lat', node), longitudeDeg=number('pos_long', node),
            altitudeFt=number('altitude_feet', node),
            directionTrueDeg=number('wind_dir', node), speedKt=number('wind_spd', node),
            temperatureC=number('oat', node), isaDeviationC=number('oat_isa_dev', node),
            tropopauseFt=number('tropopause_feet', node),
            sourceShearValue=number('shear', node),
            levels=[dict(altitudeFt=number('altitude', level),
                         directionTrueDeg=number('wind_dir', level),
                         speedKt=number('wind_spd', level), temperatureC=number('oat', level))
                    for level in node.findall('wind_data/level')])
    route_weather = [waypoint_weather(node, i)
                     for i, node in enumerate(root.findall('navlog/fix'), 1)]
    alternate_weather = [waypoint_weather(node, i)
                         for i, node in enumerate(root.findall('alternate_navlog/fix'), 1)]
    airports = []
    for path, prefix, role in (
            ('origin', 'orig', 'DEPARTURE'), ('destination', 'dest', 'DESTINATION'),
            ('alternate', 'altn', 'ALTERNATE'), ('takeoff_alternate', 'toaltn', 'TAKEOFF_ALTERNATE'),
            ('enroute_alternate', 'eualtn', 'ENROUTE_ALTERNATE'), ('etops', 'etops', 'ETOPS')):
        metar, taf = text(f'weather/{prefix}_metar'), text(f'weather/{prefix}_taf')
        if metar or taf:
            airports.append(dict(airport=text(f'{path}/icao_code') or None, role=role,
                                 metar=metar or None, taf=taf or None,
                                 elevationFt=number(f'{path}/elevation')))
    performance_conditions = []
    for path, role in (('takeoff', 'TAKEOFF'), ('landing', 'LANDING')):
        condition = root.find(f'tlr/{path}/conditions')
        if condition is not None:
            # Preserve the source altimeter exactly with explicit source units.
            pressure = number('altimeter', condition)
            pressure_unit = 'INHG' if pressure is not None and pressure < 100 else 'HPA'
            performance_conditions.append(dict(
                role=role, airport=(condition.findtext('airport_icao') or '').strip() or None,
                runway=(condition.findtext('planned_runway') or '').strip() or None,
                windDirectionSourceDeg=number('wind_direction', condition),
                windDirectionReference='SOURCE_UNSPECIFIED',
                windSpeedKt=number('wind_speed', condition),
                temperatureC=number('temperature', condition),
                altimeter=dict(value=pressure, unit=pressure_unit) if pressure is not None else None,
                surface=(condition.findtext('surface_condition') or '').strip().upper() or None))
    wind = root.find('wind_data')
    result = dict(schemaVersion=1, aircraftType=text('aircraft/icaocode') or text('aircraft/base_type') or None,
        source='CCI RELEASE', flight=dict(flight), flightNumber=flight['flight'],
        releaseId=release['token'], revision=str(release['revision']),
        sourceGeneratedAt=text('params/time_generated') or None,
        snapshotSha256=hashlib.sha256(ET.tostring(root, encoding='utf-8')).hexdigest(),
        route=dict(text=text('general/route') or None, originRunway=text('origin/plan_rwy') or None,
                   destinationRunway=text('destination/plan_rwy') or None, fixes=fixes),
        performance=dict(cruiseAltitudeFt=number('general/initial_altitude'),
            costIndex=number('general/costindex'), zeroFuelWeightLbs=lbs('weights/est_zfw'),
            rampFuelLbs=lbs('fuel/plan_ramp'), reservesLbs=lbs('fuel/reserve'),
            takeoffWeightLbs=lbs('weights/est_tow'), taxiFuelLbs=lbs('fuel/taxi'),
            cruiseTemperatureC=number('general/cruise_temp'),
            alternateFuelLbs=lbs('fuel/alternate_burn'), contingencyFuelLbs=lbs('fuel/contingency')),
        winds=dict(
            label='Route wind and temperature forecasts',
            units=dict(altitude='FT', direction='DEGREES_TRUE', speed='KT', temperature='C'),
            navlog=[dict(ident=f['ident'], altitudeFt=f['altitude_feet'],
                        directionTrueDeg=f['wind_dir'], speedKt=f['wind_spd'], temperatureC=f['oat'])
                    for f in fixes if f['wind_dir'] is not None and f['wind_spd'] is not None],
            waypointProfiles=route_weather, alternateWaypointProfiles=alternate_weather,
            sourceProfiles=tree(wind) if wind is not None else None),
        atmosphere=dict(
            label='Release weather and atmospheric conditions',
            sourceGeneratedAt=text('params/time_generated') or None,
            units=dict(altitude='FT', temperature='C', windSpeed='KT'),
            airports=airports, performanceConditions=performance_conditions,
            cruiseAltitudeFt=number('general/initial_altitude'),
            averageIsaDeviationC=number('general/avg_temp_dev'),
            averageWindDirectionTrueDeg=number('general/avg_wind_dir'),
            averageWindSpeedKt=number('general/avg_wind_spd'),
            averageWindComponentSource=text('general/avg_wind_comp') or None))
    _boeing_reserves(result['performance'], result['aircraftType'])
    return result



def released_fmc_uplink(payload, flight, release):
    """Older or stale releases never acquire data from a newer live OFP."""
    value = payload.get('fmc_uplink')
    if not isinstance(value, dict) or not release:return None
    if (value.get('schemaVersion') != 1 or value.get('flight') != flight
        or value.get('releaseId') != release.get('token')
        or str(value.get('revision')) != str(release.get('revision'))):return None
    result = copy.deepcopy(value)
    aircraft = result.get('aircraftType') or (payload.get('takeoff_performance') or {}).get('aircraft')
    _boeing_reserves(result.get('performance') or {}, aircraft)
    return result
