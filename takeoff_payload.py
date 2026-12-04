"""Request-local structured export of the values used by the TPS renderer."""
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
import math
import re
from calm_wind_tlr import parse_calm_wind_tables

_active = ContextVar('takeoff_export', default=None)


@contextmanager
def collecting(target):
    token = _active.set(target)
    try:
        yield
    finally:
        _active.reset(token)


def json_value(value):
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return None


def xml_value(node):
    """Preserve every source field and repeated element without lossy flattening."""
    if node is None:
        return None
    if not len(node):
        return (node.text or '').strip() or None
    result = {}
    for child in node:
        value = xml_value(child)
        if child.tag in ('runway', 'configuration'):
            result.setdefault(child.tag, []).append(value)
        elif child.tag in result:
            if not isinstance(result[child.tag], list):
                result[child.tag] = [result[child.tag]]
            result[child.tag].append(value)
        else:
            result[child.tag] = value
    if node.attrib:
        result['@attributes'] = dict(node.attrib)
    return result


def reference_tables(text):
    """Keep supplied calm-wind scenarios, including rows without a solution."""
    tables = parse_calm_wind_tables(text)
    surface = slot = None
    header = re.compile(r'-{3,}\s*(DRY|WET)\s+RWY\s*-\s*PTOW(?:\s+PLUS\s+(\d+))?\s*-\s*CALM WIND', re.I)
    for line in text.splitlines():
        match = header.search(line)
        if match:
            surface = match.group(1).upper()
            plus = int(match.group(2) or 0)
            slot = 'upper' if plus else 'base'
            table = tables.setdefault(surface, {'plus': 0, 'base': {}, 'upper': {}})
            if plus:
                table['plus'] = plus
            continue
        if line.lstrip().startswith('---') and re.search(r'[A-Z]', line, re.I):
            surface = slot = None
        parts = line.split()
        if surface and slot and len(parts) >= 2 and re.fullmatch(r'\d{2}[LRC]?', parts[0]):
            tables[surface][slot].setdefault(parts[0], {
                'mtow_lb': int(parts[1]) * 100 if parts[1].isdigit() else None,
                'mt': None, 'config': None, 'flp': None,
                'v1': None, 'vr': None, 'v2': None, 'limit': parts[-1] if parts[-1].isalpha() else None,
            })
    return tables


def capture(values):
    target = _active.get()
    if target is None:
        return
    root = values.get('xml_root')
    find = lambda path: root.findtext(path) if root is not None else None
    rows = []
    for row in values.get('runway_rows', []):
        speeds = {}
        for name in ('v1', 'vr', 'v2'):
            raw = str(row.get(name, ''))
            speeds[name] = int(raw) if raw.isdigit() and int(raw) > 0 else None
        reason = row.get('rwy_message') or (
            'Wind-adjusted performance not calculated for this runway'
            if row.get('wind_adjm') else None)
        rows.append({'identifier': row['rwy'], 'valid': not reason and all(speeds.values()),
                     'invalid_reason': reason or (None if all(speeds.values()) else 'SPEED DATA UNAVAILABLE'),
                     'speeds': speeds, 'flaps': row.get('flap'),
                     'thrust': row.get('thr_display'), 'assumed_temperature': row.get('at_display'),
                     'maximum_weight_display': row.get('mtow'),
                     'tps_values': json_value(row)})
    keys = ('valid_runways', 'runway_lines', 'airport_altitudes', 'max_elevation',
            'anti_ice_on', 'field_condition_text', 'cg_percent',
            'zfw_cg_percent', 'trim_data', 'speed_data_dict', 'weight_lbs',
            'est_tow_str', 'atow_str', 'est_zfw_str', 'fuel_str', 'taxi_fuel_str',
            'n1_pack_on', 'n1_pack_off', 'thr_column_label', 'fuel_change_lbs',
            'weight_restricted', 'limiting_restriction', 'new_tps_warning',
            'tlr_scenario_active', 'all_configuration_rows', 'trim_data',
            'epr_max', 'epr_normal', 'epr_takeoff_data', 'reduced_n1_data',
            'cg_display', 'zfw_cg_display', '_ab_trim', '_ab_cg', '_thr_param',
            'temp', 'alt', 'alt_val', 'pressure_altitude', '_presalt', 'eo_afl_int',
            '_wind_applied', '_wind_kind', '_wind_kt', '_primary_rwy')
    target.update(schema_version=1, source='CCI TPS',
        generated_at=datetime.now(timezone.utc).isoformat(),
        aircraft=find('aircraft/icaocode'), flight_number=find('general/flight_number'),
        origin=find('origin/icao_code'), destination=find('destination/icao_code'),
        ofp_time_generated=find('params/time_generated'),
        weight_units='LBS', speed_units='KT', altitude_units='FT',
        runways=rows, calculated={k: json_value(values[k]) for k in keys if k in values},
        simbrief={'weight_units': find('params/units'),
                  'takeoff': xml_value(root.find('.//tlr/takeoff')) if root is not None else None,
                  'takeoff_performance': xml_value(root.find('takeoff_performance')) if root is not None else None},
        reference_tables=reference_tables(values.get('_tlr_text', '')),
        departure_options=[dict(runway=runway, taxiway=entry.get('taxiway'),
                                length_ft=entry.get('tora_ft'))
                           for (airport, runway), entries in (values.get('_idx') or {}).items()
                           if airport == find('origin/icao_code')
                           for entry in entries],
        analysis_scenarios=json_value(values.get('analysis_scenarios', [])),
        scenario_metadata=json_value(values.get('_intersection_sources', [])),
        tps_text=values.get('output'))
    if 'md11_speeds' in values:
        target['supplemental_speeds'] = json_value(values['md11_speeds'])
    else:
        target.pop('supplemental_speeds', None)


def takeoff_data(payload, flight, release):
    """Public DECS contract, including conversion of already-cached TPS exports."""
    raw = payload.get('takeoff_performance')
    if not raw or not release or raw.get('release_id') != release.get('token') or str(raw.get('revision')) != str(release.get('revision')):
        return None
    def number(value):
        try:
            parsed = float(value)
            return (int(parsed) if parsed.is_integer() else parsed) if math.isfinite(parsed) else None
        except (TypeError, ValueError):
            return None
    def speed(value):
        n = number(value)
        return int(n) if n is not None and n > 0 and n == int(n) else None
    calculated = raw.get('calculated') or {}
    source = ((raw.get('simbrief') or {}).get('takeoff') or {})
    originals = source.get('runway') or []
    if isinstance(originals, dict):
        originals = [originals]
    metadata = (calculated.get('valid_runways') or []) + (raw.get('scenario_metadata') or [])
    altitudes = calculated.get('airport_altitudes') or {}
    trim = (calculated.get('trim_data') or {}).get('trim') or calculated.get('_ab_trim') or ''
    match = re.fullmatch(r'\s*(N/U|N/D|UP|DOWN)\s*([0-9]+(?:\.[0-9]+)?)\s*', str(trim), re.I)
    ths = {'direction': 'UP' if match.group(1).upper() in ('N/U','UP') else 'DOWN', 'degrees': number(match.group(2))} if match else None
    def original_speeds(row):
        return {key: speed(row.get('speeds_'+key)) for key in ('v1','vr','v2')}
    result = dict(schemaVersion=1, source='CCI TPS', flight=dict(flight),
        releaseId=release['token'], revision=number(release['revision']),
        generatedAt=raw.get('generated_at'), aircraftType=raw.get('aircraft'),
        weightUnit='LB', performanceWeight=number(calculated.get('weight_lbs')),
        runways=[])
    result['label'] = 'Takeoff performance'
    result['airport'] = flight.get('orig') or raw.get('origin')
    result['units'] = dict(weight='LB', speed='KIAS', runwayLength='FT', temperature='C', n1='PERCENT')
    result['conditions'] = {
        'outsideAirTemperatureC': number(calculated.get('temp')),
        'pressureAltitudeFt': number(calculated.get('pressure_altitude', calculated.get('_presalt'))),
        'engineAntiIceOn': calculated.get('anti_ice_on'),
        'windApplied': calculated.get('_wind_applied'),
        'appliedWindType': calculated.get('_wind_kind'),
        'appliedWindComponentKt': number(calculated.get('_wind_kt')),
        'plannedRunway': calculated.get('_primary_rwy'),
    }
    result['weights'] = {
        'plannedTakeoffWeightLb': number(calculated.get('weight_lbs')),
        'assumedTakeoffWeightDisplay': calculated.get('atow_str'),
        'zeroFuelWeightLb': number(calculated.get('est_zfw_str')) * 1000
            if number(calculated.get('est_zfw_str')) is not None else None,
    }
    tow_cg = number(calculated.get('cg_display'))
    if tow_cg is None:
        tow_cg = number(calculated.get('cg_percent'))
    aircraft = str(raw.get('aircraft') or '').strip().upper().replace('-', '')
    if tow_cg is None and aircraft in {'B736', 'B737', 'B738', 'B739', 'B38M'}:
        # Older exports can have the printed CG but no structured balance fields.
        match = re.search(
            r'^\*MAX\*[ \t]+N1[ \t]+TOW CG(?:[ \t]+STAB)?[ \t]*\r?\n'
            r'BLD ON[ \t]+\S+[ \t]+(\d{1,2}\.\d)(?=[ \t\r\n]|$)',
            raw.get('tps_text') or '', re.MULTILINE)
        if match:
            tow_cg = number(match.group(1))
    zfw_cg = number(calculated.get('zfw_cg_display'))
    if zfw_cg is None:
        zfw_cg = number(calculated.get('zfw_cg_percent'))
    target_cg = zfw_cg
    if target_cg is None and not aircraft.startswith('MD11'):
        target_cg = tow_cg
    result['balance'] = dict(
        label='CG target and takeoff trim',
        cgTarget=dict(value=target_cg, unit='PERCENT_MAC',
                      basis='ZFW' if zfw_cg is not None else 'TOW',
                      label='Zero-fuel CG target' if zfw_cg is not None else 'Takeoff CG target',
                      source='CCI TPS planning') if target_cg is not None else None,
        plannedTakeoffCgPercentMac=tow_cg,
        plannedZeroFuelCgPercentMac=zfw_cg,
        takeoffTrim=ths,
    )
    supplemental_speeds = raw.get('supplemental_speeds')
    if supplemental_speeds:
        result['supplementalSpeeds'] = supplemental_speeds
        vfr_by_flap = {number(entry['flaps']): entry['vfr']
                       for entry in supplemental_speeds['vfrByFlap']}
    grouped = {}

    def departure(identifier, meta, condition=None):
        intersection = meta.get('intersection') or meta.get('intersection_id') or None
        source_id = identifier
        if meta.get('_synthetic'):
            match = re.match(r'^(\d{2}[LRC]?)', str(identifier))
            identifier = match.group(1) if match else identifier
            intersection = intersection or '/'.join(meta.get('_intxn_taxiways') or []) or source_id
        key = (identifier, intersection, condition)
        runway = grouped.get(key)
        if runway is None:
            label = f'Runway {identifier}'
            label += f' — intersection {intersection}' if intersection else ' — full length'
            runway = dict(runway=identifier, intersection=intersection, label=label,
                          departureType='INTERSECTION' if intersection else 'FULL_LENGTH',
                          availableTakeoffRunFt=number(meta.get('length')),
                          condition=condition, valid=False, invalidReason=None,
                          configurations=[], availableScenarios=[])
            grouped[key] = runway
            result['runways'].append(runway)
        return runway

    def reference(runway, row, label, origin, weight=None):
        speeds = {k: speed(row.get(k)) for k in ('v1', 'vr', 'v2')}
        available = all(speeds.values())
        setting = str(row.get('thrustMode') or '').upper() or None
        flap = str(row.get('flaps') or '') or None
        scenario = dict(label=label, dataRole=origin,
            status='AVAILABLE' if available else 'UNAVAILABLE',
            unavailableReason=None if available else 'No complete speed solution supplied',
            performanceWeightLb=weight, flaps=flap, thrustMode=setting,
            limitingTemperatureC=number(row.get('temperature')),
            maximumTakeoffWeightLb=number(row.get('maximumWeight')),
            limitingFactor={'A':'Aircraft flight manual', 'AFM':'Aircraft flight manual',
                'S':'Structural weight', 'STRUCT':'Structural weight', 'F':'Runway field length',
                'FLD':'Runway field length', 'C':'Climb', 'CLB':'Climb', 'CLIMB':'Climb',
                'L':'Landing weight', 'LDW':'Landing weight', 'T':'Tire speed',
                'TIRE':'Tire speed', 'B':'Brake energy', 'BRAKE':'Brake energy',
                'O':'Obstacle', 'OBS':'Obstacle'}.get(row.get('limit'), row.get('limit')),
            limitCode=row.get('limit'), bleeds=row.get('bleeds'), **speeds)
        # Repeated source rows are common in cached exports.
        if scenario not in runway['availableScenarios']:
            runway['availableScenarios'].append(scenario)
    for row in raw.get('runways') or []:
        identifier = row.get('identifier')
        override = (row.get('tps_values') or {}).get('dispatch_override')
        flap = str(row.get('flaps') or (row.get('tps_values') or {}).get('flap') or '')
        meta = next((r for r in metadata if r.get('id') == identifier and str(r.get('flaps','')) == flap), {})
        original_identifier = identifier
        if meta.get('_synthetic'):
            base = re.match(r'^(\d{2}[LRC]?)', str(identifier))
            original_identifier = base.group(1) if base else identifier
        original = next((r for r in originals if r.get('identifier') == original_identifier and str(r.get('flap_setting','')) == flap), {})
        condition = str(meta.get('surface_condition') or (source.get('conditions') or {}).get('surface_condition') or '').upper() or None
        if override:
            meta = dict(meta, length=override['tora_ft'])
            taxiway = (row.get('tps_values') or {}).get('dispatch_intersection')
            if taxiway:
                meta.update(_synthetic=True, intersection=taxiway)
            condition = override['condition']
        runway = departure(identifier, meta, condition)
        if override:
            runway['availableTakeoffRunFt'] = override['tora_ft']
        identifier, intersection = runway['runway'], runway['intersection']
        mode = str((row.get('tps_values') or {}).get('thrust_mode') or meta.get('thr') or original.get('thrust_setting') or '').upper() or None
        if mode is None:
            line = next((s.split() for s in calculated.get('runway_lines',[]) if len(s.split()) >= 8 and s.split()[0] == identifier and s.split()[1] == flap), [])
            mode = line[6].upper() if line else None
        # ENGINEFAILPROC values are heights above field elevation, not MSL.
        elevation = number(original.get('elevation'))
        if elevation is None:
            elevation = number(meta.get('elevation'))
        if elevation is None and override:
            elevation = number(override.get('elevation_ft'))
        def altitude(key):
            height = number(altitudes.get(key))
            return elevation + height if elevation is not None and height is not None else None
        flex = str(row.get('assumed_temperature') or '').strip()
        config = dict(id=f"{identifier}{('-'+str(intersection)) if intersection else ''}-CONF{flap}-{mode or 'UNKNOWN'}",
            thrustMode=mode,
            bump=(row.get('tps_values') or {}).get('bump', False),
            thrustRatingK=number((row.get('tps_values') or {}).get('thrust_rating_k')),
            thrustParameter=calculated.get('thr_column_label') or 'N1',
            thrustSetting=number(row.get('thrust')),
            n1=number(row.get('thrust')) if calculated.get('thr_column_label', 'N1') == 'N1' else None,
            epr=number(row.get('thrust')) if calculated.get('thr_column_label') == 'EPR' else None,
            assumedTempC=(None if (row.get('tps_values') or {}).get('bump') else
                         number(flex[:-1] if flex.endswith('C') else flex)),
            bumpWeightCreditLb=number((row.get('tps_values') or {}).get('bump_gain_lbs', 0)), **{k: speed((row.get('speeds') or {}).get(k)) for k in ('v1','vr','v2')},
            flaps=flap or None, ths=ths, takeoffCgPercentMac=tow_cg,
            flexTempC=number(flex[:-1] if flex.endswith('C') else flex) if mode == 'FLEX' else None,
            thrustReductionAltitudeFtMsl=altitude('thr_red'),
            accelerationAltitudeFtMsl=altitude('acc'),
            engineOutAccelerationAltitudeFtMsl=altitude('eo_acc'))
        current = row.get('tps_values') or {}
        config.update(
            label=f"Flaps {flap or '?'} · {('27K BUMP' if config['bump'] else mode or 'Thrust unavailable')} · {flex or 'Temperature unavailable'}",
            dataRole='CURRENT_TPS',
            status='AVAILABLE' if row.get('valid') else 'UNAVAILABLE',
            unavailableReason=row.get('invalid_reason'),
            maximumTakeoffWeightDisplay=row.get('maximum_weight_display'),
            engineBleeds=meta.get('bleed') or original.get('bleed_setting'),
            apu=current.get('apu_status') if str(raw.get('aircraft', '')).startswith('A') else None,
        )
        if supplemental_speeds and row.get('valid'):
            config.update(vfr=vfr_by_flap.get(number(flap)),
                          vsr=supplemental_speeds['vsr'], vcl=supplemental_speeds['vcl'])
        if override:
            config.update(
                source='SimBrief Calculator', performanceWeightLb=override['weight_lb'],
                maximumTakeoffWeightLb=current.get('effective_limit_lb', override['limit_lb']),
                limitCode=current.get('effective_limit_code', override['limit_code']),
                engineBleeds=override['bleeds'], engineAntiIce=override['anti_ice'],
                stopMarginFt=override['stop_margin_ft'], vref40=override['vref40'],
                outsideAirTemperatureC=override['oat_c'], wind=override['wind'], qnh=override['qnh'],
            )
            if config['maximumTakeoffWeightLb'] != override['limit_lb']:
                config.update(calculatorRunwayLimitLb=override['limit_lb'],
                              calculatorLimitCode=override['limit_code'])
        runway['configurations'].append(config)
        valid = row.get('valid') is True and all(config[k] is not None for k in ('v1','vr','v2'))
        if valid:
            runway['valid'] = True
            runway['invalidReason'] = None
        elif not runway['valid']:
            runway['invalidReason'] = row.get('invalid_reason') or 'SPEED DATA UNAVAILABLE'
    # Dispatch runway solutions are normalized into the same departure groups.
    for original in originals:
        identifier = original.get('identifier')
        meta = next((r for r in metadata if r.get('id') == identifier), {})
        source_meta = dict(original, **meta)
        if not source_meta.get('length'):
            source_meta['length'] = original.get('length')
        condition = str(meta.get('surface_condition') or original.get('surface_condition') or
                        (source.get('conditions') or {}).get('surface_condition') or '').upper() or None
        runway = departure(identifier, source_meta, condition)
        reference(runway, dict(**original_speeds(original),
            flaps=original.get('flap_setting'), thrustMode=original.get('thrust_setting'),
            temperature=original.get('flex_temperature'),
            maximumWeight=original.get('max_weight'), limit=original.get('limit_code'),
            bleeds=original.get('bleed_setting')),
            'Dispatch planned-weight solution', 'DISPATCH_REFERENCE',
            number(calculated.get('weight_lbs')))
    for surface, table in (raw.get('reference_tables') or {}).items():
        for slot, offset in (('base', 0), ('upper', table.get('plus', 0))):
            for identifier, row in (table.get(slot) or {}).items():
                meta = next((r for r in metadata if r.get('id') == identifier), {})
                runway = departure(identifier, meta, surface)
                weight = number(calculated.get('weight_lbs'))
                weight = weight + offset if weight is not None else None
                reference(runway, dict(v1=row['v1'], vr=row['vr'], v2=row['v2'],
                    flaps=row['flp'], thrustMode=row['config'], temperature=row['mt'],
                    maximumWeight=row['mtow_lb'], limit=row['limit']),
                    f"{surface.title()} · calm wind · planned weight" +
                    (f" + {offset:,} lb" if offset else ''),
                    'CALM_WIND_REFERENCE', weight)
    # Preserve computed alternate configurations before display filtering.
    for row in calculated.get('all_configuration_rows') or []:
        if any(row.get('rwy') == selected.get('identifier') and
               str(row.get('flap')) == str(selected.get('flaps'))
               for selected in raw.get('runways') or []):
            continue
        identifier = row.get('rwy')
        meta = next((r for r in metadata if r.get('id') == identifier), {})
        runway = departure(identifier, meta, str(meta.get('surface_condition') or '').upper() or None)
        reference(runway, dict(v1=row.get('v1'), vr=row.get('vr'), v2=row.get('v2'),
            flaps=row.get('flap'), thrustMode=row.get('thrust_mode'),
            temperature=row.get('at_display')),
            'Calculated alternate flap configuration', 'CCI_ALTERNATE',
            number(calculated.get('weight_lbs')))
    for analysis in raw.get('analysis_scenarios') or []:
        for identifier, limit in (analysis.get('runway_limits_lb') or {}).items():
            meta = next((r for r in metadata if r.get('id') == identifier), {})
            condition = str(meta.get('surface_condition') or '').upper() or None
            runway = departure(identifier, meta, condition)
            runway['availableScenarios'].append(dict(
                label=f"Airport analysis · flaps {analysis.get('flaps')} · " +
                      f"{analysis.get('temperature_c')} C · " +
                      ('improved performance · ' if analysis.get('improved') else '') +
                      f"{'APU' if str(raw.get('aircraft', '')).startswith('A') else 'Bleeds'} {analysis.get('bleed_or_apu')}",
                dataRole='AIRPORT_ANALYSIS_ESTIMATE',
                status='WEIGHT_LIMIT_ONLY' if limit is not None else 'UNAVAILABLE',
                surface=condition, flaps=analysis.get('flaps'),
                outsideAirTemperatureC=analysis.get('temperature_c'),
                improvedPerformance=bool(analysis.get('improved')),
                maximumTakeoffWeightLb=limit, climbLimitWeightLb=analysis.get('climb_limit_lb'),
                **{('apu' if str(raw.get('aircraft', '')).startswith('A') else 'engineBleeds'):
                   analysis.get('bleed_or_apu')}))
    for option in raw.get('departure_options') or []:
        # Inventory also includes departure points with no calculated scenario.
        if any(r['runway'] == option.get('runway') and
               option.get('taxiway') in str(r.get('intersection') or '').split('/')
               for r in result['runways']):
            continue
        runway = departure(option.get('runway'),
                            dict(intersection=option.get('taxiway'), length=option.get('length_ft')))
        runway['invalidReason'] = 'No TPS calculation available for this departure point'
    for runway in result['runways']:
        if runway['configurations']:
            runway['status'] = 'AVAILABLE' if runway['valid'] else 'UNAVAILABLE'
        elif runway['availableScenarios']:
            runway['status'] = 'REFERENCE_ONLY'
            runway['invalidReason'] = 'Reference scenarios only; no current TPS calculation'
        else:
            runway['status'] = 'NOT_CALCULATED'
    return result
