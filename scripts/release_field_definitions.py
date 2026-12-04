"""Proposed editor semantics. Local renderer evidence is not vendor validation."""

# Tuple: label, meaning, semantic type, source unit, display formats.
FIELDS = {
    'icao_code': ('ICAO airport code', 'ICAO identifier of the airport in this record.', 'identifier', None, ['raw']),
    'iata_code': ('IATA airport code', 'IATA identifier of the airport in this record.', 'identifier', None, ['raw']),
    'faa_code': ('FAA airport code', 'FAA identifier of the airport in this record.', 'identifier', None, ['raw']),
    'icao_region': ('ICAO region', 'Region code associated with this record.', 'identifier', None, ['raw']),
    'plan_rwy': ('Planned runway', 'Runway identifier selected for planning.', 'identifier', None, ['raw']),
    'pos_lat': ('Latitude', 'Latitude of this record position.', 'coordinate', 'degrees', ['decimal_degrees', 'degrees_minutes']),
    'pos_long': ('Longitude', 'Longitude of this record position.', 'coordinate', 'degrees', ['decimal_degrees', 'degrees_minutes']),
    'pos_lat_apt': ('Airport latitude', 'Latitude of the associated airport, distinct from the route point.', 'coordinate', 'degrees', ['decimal_degrees', 'degrees_minutes']),
    'pos_long_apt': ('Airport longitude', 'Longitude of the associated airport, distinct from the route point.', 'coordinate', 'degrees', ['decimal_degrees', 'degrees_minutes']),
    'pos_lat_fix': ('Route point latitude', 'Latitude of the ETOPS entry or exit point.', 'coordinate', 'degrees', ['decimal_degrees', 'degrees_minutes']),
    'pos_long_fix': ('Route point longitude', 'Longitude of the ETOPS entry or exit point.', 'coordinate', 'degrees', ['decimal_degrees', 'degrees_minutes']),
    'min_fob': ('Minimum fuel on board', 'Planned minimum fuel on board at this point.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'est_fob': ('Estimated fuel on board', 'Estimated fuel remaining at this point or diversion destination, according to record context.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'critical_fuel': ('Critical fuel', 'Fuel requirement identified as critical by the source ETOPS calculation.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'div_burn': ('Diversion fuel burn', 'Fuel burn for the associated diversion scenario.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'div_ice': ('Diversion icing fuel', 'Source diversion icing allowance; calculation basis requires confirmation.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'div_altitude': ('Diversion altitude', 'Altitude used for the source diversion scenario.', 'altitude', 'ft', ['integer', 'flight_level']),
    'elapsed_time': ('Elapsed time', 'Elapsed route time to this point.', 'duration', 's', ['duration_hhmm', 'duration_hhmmss']),
    'div_time': ('Diversion time', 'Elapsed duration of the associated diversion.', 'duration', 's', ['duration_hhmm', 'duration_hhmmss']),
    'suitability_start': ('Suitability window start', 'Start timestamp of the airport suitability window.', 'timestamp', 'ISO8601', ['date_time_utc']),
    'suitability_end': ('Suitability window end', 'End timestamp of the airport suitability window.', 'timestamp', 'ISO8601', ['date_time_utc']),
    'track_true': ('True track', 'Track referenced to true north.', 'angle', 'degrees_true', ['degrees_3digit']),
    'track_mag': ('Magnetic track', 'Track referenced to magnetic north.', 'angle', 'degrees_magnetic', ['degrees_3digit']),
    'heading_true': ('True heading', 'Heading referenced to true north.', 'angle', 'degrees_true', ['degrees_3digit']),
    'heading_mag': ('Magnetic heading', 'Heading referenced to magnetic north.', 'angle', 'degrees_magnetic', ['degrees_3digit']),
    'altitude_feet': ('Altitude', 'Planned altitude at the navigation fix.', 'altitude', 'ft', ['integer', 'flight_level']),
    'time_leg': ('Leg time', 'Duration of this navigation leg.', 'duration', 's', ['duration_hhmm', 'duration_hhmmss']),
    'time_total': ('Cumulative time', 'Elapsed duration to this navigation fix.', 'duration', 's', ['duration_hhmm', 'duration_hhmmss']),
    'fuel_leg': ('Leg fuel', 'Fuel burn for this navigation leg.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'fuel_totalused': ('Cumulative fuel burn', 'Fuel used through this navigation fix.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'fuel_min_onboard': ('Minimum fuel on board', 'Minimum planned fuel remaining at this navigation fix.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'fuel_plan_onboard': ('Planned fuel on board', 'Planned fuel remaining at this navigation fix.', 'mass', 'release_mass', ['integer', 'grouped_integer']),
    'mach': ('Mach number', 'Speed as a Mach ratio; distinct from mach_thousandths.', 'number', 'Mach', ['decimal_3']),
    'mach_thousandths': ('Mach in thousandths', 'Source Mach representation in thousandths.', 'number', 'Mach_x1000', ['raw', 'integer']),
}

FUEL = {
    'taxi': 'Taxi fuel', 'enroute_burn': 'Trip fuel', 'contingency': 'Contingency fuel',
    'alternate_burn': 'Alternate fuel', 'reserve': 'Reserve fuel', 'etops': 'Additional ETOPS fuel',
    'extra': 'Extra fuel', 'extra_required': 'Required extra fuel', 'extra_optional': 'Optional extra fuel',
    'min_takeoff': 'Minimum takeoff fuel', 'plan_takeoff': 'Planned takeoff fuel',
    'plan_ramp': 'Planned ramp fuel', 'plan_landing': 'Planned landing fuel', 'max_tanks': 'Fuel tank capacity',
}
WEIGHTS = {'oew': 'Operating empty weight', 'pax_weight': 'Passenger weight', 'bag_weight': 'Baggage weight',
           'freight_added': 'Added freight weight', 'cargo': 'Cargo weight', 'payload': 'Payload weight',
           'est_zfw': 'Estimated zero fuel weight', 'max_zfw': 'Maximum zero fuel weight',
           'est_tow': 'Estimated takeoff weight', 'max_tow': 'Maximum takeoff weight',
           'max_tow_struct': 'Structural maximum takeoff weight', 'est_ldw': 'Estimated landing weight',
           'max_ldw': 'Maximum landing weight', 'est_ramp': 'Estimated ramp weight'}
DURATIONS = {'est_time_enroute', 'sched_time_enroute', 'sched_block', 'est_block', 'taxi_out', 'taxi_in',
             'reserve_time', 'endurance', 'contfuel_time', 'etopsfuel_time', 'extrafuel_time'}
TIMESTAMPS = {'sched_out', 'sched_off', 'sched_on', 'sched_in', 'est_out', 'est_off', 'est_on', 'est_in'}


def define(node):
    path, tag = node['path'], node['tag']
    parts = path.split('/')
    section = parts[2] if len(parts) > 2 else ''
    definition = {
        'meaning': 'Meaning not yet established; retain the original XML field.',
        'semantic_type': 'text', 'unit': None, 'display_formats': ['raw'],
        'semantic_status': 'needs_confirmation', 'evidence': [],
        'editor': {'control': 'field_binding', 'source_editable': False,
                   'options': ['label', 'visibility', 'alignment', 'empty_placeholder'],
                   'empty_policy': 'placeholder', 'invalid_policy': 'show_raw_with_warning'},
    }
    if node['kind'] == 'container':
        definition.update(meaning='Groups child records in the original XML hierarchy.', semantic_type='record',
                          semantic_status='observed_structure', evidence=['source_xml_structure'])
        definition['editor']['control'] = 'repeating_section' if node['repeats_within_parent'] else 'section'
        definition['editor']['options'] = ['label', 'visibility', 'child_order', 'page_break', 'repeat_header']
        return definition
    if node['kind'] == 'empty_unknown':
        definition['editor']['control'] = 'unresolved_binding'
        return definition
    entry = FIELDS.get(tag) if section not in {'api_params', 'files', 'fms_downloads', 'prefile'} else None
    if section == 'aircraft' and tag in {'icao_code', 'iata_code'}:
        entry = (tag.split('_')[0].upper() + ' aircraft type code', 'Aircraft type identifier, distinct from an airport code.', 'identifier', None, ['raw'])
    if section == 'fuel' and tag in FUEL:
        title = FUEL[tag]
        entry = (title, title + ' reported by the source flight plan.', 'mass', 'release_mass', ['integer', 'grouped_integer'])
    elif section == 'weights' and tag in WEIGHTS:
        title = WEIGHTS[tag]
        entry = (title, title + ' reported by the source flight plan; no recalculation.', 'mass', 'release_mass', ['integer', 'grouped_integer'])
    elif section == 'times' and tag in DURATIONS:
        entry = (node['label'], 'Duration reported by the source; never interpret as a wall-clock timestamp.', 'duration', 's', ['duration_hhmm', 'duration_hhmmss'])
    elif section == 'times' and tag in TIMESTAMPS:
        entry = (node['label'], 'Scheduled or estimated flight event timestamp; OUT/OFF/ON/IN remain distinct.', 'timestamp', 'unix_seconds', ['date_time_utc', 'time_utc'])
    elif path == '/OFP/general/is_etops':
        entry = ('ETOPS flight', 'Source flag indicating whether ETOPS applies; independent of additional ETOPS fuel.', 'boolean', None, ['yes_no', 'raw'])
    elif path == '/OFP/etops/rule':
        entry = ('ETOPS diversion rule', 'Diversion time rule selected by the source.', 'duration', 'min', ['integer_with_unit'])
    elif tag in {'metar', 'taf', 'message', 'notam_text', 'notam_raw', 'flightplan_text', 'route'} or (section == 'weather'):
        entry = (node['label'], 'Source text for this record; preserve line breaks and render as plain text.', 'multiline_text', None, ['plain_text'])
    elif tag in {'notam_html', 'plan_html'}:
        entry = (node['label'], 'Embedded source markup; display escaped text until a reviewed sanitizer is implemented.', 'untrusted_markup', None, ['escaped_text'])
    if entry:
        title, meaning, typ, unit, formats = entry
        definition.update(label=title, label_status='proposed_definition', meaning=meaning,
                          semantic_type=typ, unit=unit, display_formats=['raw'] + [f for f in formats if f != 'raw'],
                          semantic_status='proposed', evidence=['tag_and_record_context'])
        definition['editor']['control'] = 'text_block_binding' if typ in {'multiline_text', 'untrusted_markup'} else 'field_binding'
        definition['editor']['options'] += ['display_format']
        if unit == 'release_mass':
            definition['unit_source'] = '/OFP/params/units'
            definition['unit_policy'] = 'Resolve and validate release units before enabling numeric formatting or conversions.'
        if typ == 'duration':
            definition['format_policy'] = 'Do not wrap at 24 hours; preserve sign; never substitute zero for missing values.'
        if typ == 'timestamp':
            definition['format_policy'] = 'UTC by default; date required for windows and overnight previews.'
    # Precisely scoped evidence: describes current renderer use, not vendor truth.
    if path == '/OFP/general/is_etops':
        definition.update(semantic_status='supported_by_inspected_code', evidence=['MASTERLOG.py: ETOPS section checks general/is_etops == 1'])
    elif section == 'etops' and tag in {'elapsed_time', 'div_time'}:
        definition.update(semantic_status='supported_by_inspected_code', evidence=['MASTERLOG.py: fmt_eet and ETOPS point/diversion rows consume seconds'])
    elif section == 'etops' and tag in {'suitability_start', 'suitability_end'}:
        definition.update(semantic_status='supported_by_inspected_code', evidence=['MASTERLOG.py: suitable_windows uses datetime.fromisoformat'])
    elif path == '/OFP/times/sched_out':
        definition.update(semantic_status='supported_by_inspected_code', evidence=['MASTERLOG.py: draw_page_header uses datetime.fromtimestamp UTC'])
    elif section in {'navlog', 'alternate_navlog'} and tag in {'altitude_feet', 'mach'}:
        definition.update(semantic_status='supported_by_inspected_code', evidence=['MASTERLOG.py: navigation rendering converts altitude_feet / 100 and mach * 1000'])
    if definition['semantic_status'] == 'needs_confirmation':
        definition['review_reason'] = 'No reviewed semantic rule for this path. Do not infer units or decode sentinel/code values.'
    return definition
