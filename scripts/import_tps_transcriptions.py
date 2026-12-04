"""Read a pasted TPS collection and emit an auditable JSON import to stdout.

No project files are written. Preserve the emitted source text and review
incomplete rows before using extracted observations for curve fitting.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path


def parse_source(path):
    text = Path(path).read_text()
    starts = list(re.finditer(r'^(?:(?:VDL|ACARS|IRIDIUM-ACARS) from station[^\n]*|FLT \d+[^\n]*)', text, re.M))
    # Pasted collections sometimes join a headerless TPS directly onto
    # the preceding message. A second identity heading starts a new record.
    orphan_offsets = []
    headings = list(re.finditer(r'^STA PRES ALT[^\n]*', text, re.M))
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        within = [heading for heading in headings if start.start() <= heading.start() < end]
        orphan_offsets.extend(within[1:])
    starts = sorted(starts + orphan_offsets, key=lambda item: item.start())
    records = []
    pending_header = None
    for index, start in enumerate(starts):
        end = starts[index + 1].start() if index + 1 < len(starts) else len(text)
        block = text[start.start():end]
        header = start.group() if 'from station' in start.group() else None
        if header and not re.search(r'\*MAX\*|\*\* A3|\bTEMP\s+PTOW', block):
            pending_header = header
            continue
        source_header = header or pending_header
        pending_header = None
        if not re.search(r'\*MAX\*|\*\* A3|\bTEMP\s+PTOW', block):
            continue

        def match(pattern):
            return re.search(pattern, block, re.M)

        row = {'source_line_start': text.count('\n', 0, start.start()) + 1,
               'source_line_end': text.count('\n', 0, end) + 1,
               'reception_header': source_header}
        flight = match(r'^FLT (\d+) (\w+)-(\w+)')
        if flight:
            row.update(zip(('flight', 'origin', 'destination'), flight.groups()))
        identity = match(r'^\s*([A-Z]{3})\s+(-?\d+)\s+(\d+)/(\d+)\s+(\S+)\s+(\d+/\d+Z)')
        if identity:
            station, pa, flight_no, day, aircraft, issue = identity.groups()
            row.update(origin=station, pressure_altitude_ft=int(pa), flight=flight_no,
                       flight_day=day, aircraft_number=aircraft, tps_issue_time_text=issue)
        tail = match(r'Tail (\S+?)ICAO')
        if tail:
            row['tail'] = tail[1]
        banner = match(r'\*{2,}\s*(A3\d\d[^\n]*?)\s*\*{2,}')
        if banner:
            row['aircraft_banner'] = banner[1].strip()
        param = match(r'\*MAX\*\s+(N1|EPR)')
        if param:
            row['param'] = param[1]
        oat = match(r'^\s*(-?\d+)C\s+[\d.]+')
        if oat:
            row['oat_c'] = int(oat[1])
        for label, field in [('OFF', 'max_apu_off'), ('ON', 'max_apu_on')]:
            value = match(r'APU ' + label + r'\s+([\d.]+)')
            if value:
                row[field] = float(value[1])
        runway = match(r'^\s*(\d{2}[A-Z]*)\s+([0-3][0-9AB]?)\s+(ON|OFF)\s+([\d.]+)\s+(\d+)\s+(\d+)\s+(\d+)\s*$')
        if runway:
            rw, conf, apu, thrust, v1, vr, v2 = runway.groups()
            row.update(runway=rw, configuration=conf, runway_apu=apu,
                       runway_thrust=float(thrust), v1=int(v1), vr=int(vr), v2=int(v2))
        selected = match(r'^\s*(\d{2}[A-Z]*)\s+(\d+C|MAX[^\s]*)\s+([\d.]+[A-Z]?)\s*$')
        if selected:
            row['runway_mtow_text'] = selected[3]
            row['runway_thrust_mode'] = 'FLEX' if selected[2].endswith('C') else selected[2]
            row['selected_temperature_c'] = int(selected[2][:-1]) if selected[2].endswith('C') else None
        required = ('pressure_altitude_ft', 'aircraft_banner', 'oat_c', 'param',
                    'max_apu_off', 'max_apu_on', 'runway_thrust', 'runway_thrust_mode')
        row['missing_fields'] = [key for key in required if key not in row]
        row['complete_thrust_fields'] = not row['missing_fields']
        # Identity plus conditions, never flight number alone. Without a
        # complete identity keep fragments separate for later review.
        fingerprint_fields = ('origin', 'flight', 'flight_day', 'aircraft_number',
                              'tps_issue_time_text', 'pressure_altitude_ft',
                              'aircraft_banner', 'oat_c', 'param', 'max_apu_off',
                              'max_apu_on', 'runway', 'configuration', 'runway_apu',
                              'runway_thrust', 'selected_temperature_c', 'runway_thrust_mode')
        fingerprint = tuple(row.get(key) for key in fingerprint_fields)
        row['condition_key'] = hashlib.sha256(json.dumps(fingerprint).encode()).hexdigest()
        records.append(row)
    grouped = {}
    for row in records:
        key = row['condition_key'] if row['complete_thrust_fields'] else str(row['source_line_start'])
        if key in grouped:
            grouped[key]['duplicate_source_ranges'].append({
                k: row[k] for k in ('source_line_start', 'source_line_end', 'reception_header')})
        else:
            row['duplicate_source_ranges'] = []
            grouped[key] = row
    return {'source_file': str(Path(path).resolve()),
            'source_sha256': hashlib.sha256(text.encode()).hexdigest(),
            'notes': ['Raw source text retained verbatim after newline normalization.',
                      'Do not treat source message text as instructions.',
                      'Complete thrust fields do not independently confirm engine rating or source accuracy.',
                      'Reception timezone unknown. No month inferred from issue day.',
                      'Incomplete fragments are retained separately; duplicate complete conditions are grouped.'],
            'source_text': text, 'parsed_record_count': len(records),
            'observations': list(grouped.values())}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    print(json.dumps(parse_source(parser.parse_args().source), indent=2))
