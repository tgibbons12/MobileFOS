"""Build compact TPS thrust grids from completed ToLiss rating-logger CSVs."""
import argparse
import csv
import hashlib
import json
import pprint
from collections import defaultdict
from pathlib import Path


SUPPORTED = {
    'A330-900 RR Trent 7000-72': ('A339', 'TRENT7000-72', 'N1'),
    'A319 CFM56-5B6': ('A319', 'CFM56-5B6', 'N1'),
    'A319 CFM56-5B7': ('A319', 'CFM56-5B7', 'N1'),
    'A319 IAE V2524-A5': ('A319', 'V2524-A5', 'EPR'),
    'A320 CFM56-5B4': ('A320', 'CFM56-5B4', 'N1'),
    'A320 IAE V2527-A5': ('A320', 'V2527-A5', 'EPR'),
    'A320 LEAP-1A26': ('A320', 'LEAP-1A26', 'N1'),
    'A321 CFM56-5B3': ('A321', 'CFM56-5B3', 'N1'),
    'A321 IAE V2533-A5': ('A321', 'V2533-A5', 'EPR'),
    'A321 LEAP-1A33': ('A321', 'LEAP-1A33', 'N1'),
}


def number(value):
    value = float(value)
    return int(value) if value.is_integer() else value


def import_files(paths):
    engines = defaultdict(lambda: {'toga': defaultdict(dict),
                                   'flex_by_oat': defaultdict(lambda: defaultdict(dict))})
    sources = []
    for path in paths:
        path = Path(path)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        sources.append({'file': path.name, 'sha256': digest})
        with path.open(newline='') as handle:
            for row in csv.DictReader(handle):
                identity = SUPPORTED.get(row['engine'])
                if not identity:
                    continue
                aircraft, engine, param = identity
                key = f'{aircraft}|{engine}'
                pa = round(float(row['alt_ft']))
                if pa == 0:  # normalize CSV's harmless negative zero
                    pa = 0
                oat = number(row['temp_c'])
                value = number(row['epr'] if param == 'EPR' else row['n1_ref'])
                target = engines[key]
                target['param'] = param
                if row['flex_c'] == 'TOGA':
                    target['toga'][pa][oat] = value
                else:
                    target['flex_by_oat'][pa][oat][number(row['flex_c'])] = value
    output = {'schema_version': 1, 'source': 'ToLiss XP11 rating-reference capture',
              'sources': sources, 'engines': {}}
    for key, entry in sorted(engines.items()):
        # A completed pass has six altitudes and 35 rows at each altitude.
        toga = entry['toga']
        if sorted(toga) != [-1000, 0, 2500, 5000, 7500, 10000]:
            raise ValueError(f'{key}: incomplete altitude coverage')
        count = sum(len(curve) for curve in toga.values()) + sum(
            len(curve) for by_oat in entry['flex_by_oat'].values() for curve in by_oat.values())
        if count != 210:
            raise ValueError(f'{key}: expected 210 unique cells, got {count}')
        output['engines'][key] = {
            'param': entry['param'], 'row_count': count,
            'toga': toga, 'flex_by_oat': entry['flex_by_oat'],
        }
    return output


def numeric_keys(value):
    if not isinstance(value, dict):
        return value
    converted = {}
    for key, child in value.items():
        try:
            numeric = float(key)
            key = int(numeric) if numeric.is_integer() else numeric
        except (TypeError, ValueError):
            pass
        converted[key] = numeric_keys(child)
    return converted


def write_python(payload, path, namespace='TOLISS_A32F'):
    tables = {}
    for identity, raw in payload['engines'].items():
        aircraft, engine = identity.split('|', 1)
        tables[(aircraft, engine)] = {
            'param': raw['param'],
            'source': payload['source'],
            'provisional': False,
            'max_alt_gap': 2500,
            'max_temp_gap': 10,
            'max_alt_extrap': 0,
            'max_temp_extrap': 0,
            'toga': numeric_keys(raw['toga']),
            'flex_by_oat': numeric_keys(raw['flex_by_oat']),
        }
    text = (
        '"""Generated ToLiss A32F takeoff N1/EPR tables.\n\n'
        'Regenerate with scripts/import_toliss_a32f_thrust.py; do not hand edit.\n'
        '"""\n\n'
        f'{namespace}_SOURCES = {pprint.pformat(payload["sources"], sort_dicts=False, width=100)}\n\n'
        f'{namespace}_TAKEOFF_THRUST = {pprint.pformat(tables, sort_dicts=False, width=100)}\n'
    )
    path.write_text(text)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('csv', nargs='+', type=Path)
    parser.add_argument('--namespace', default='TOLISS_A32F')
    parser.add_argument('--output', required=True, type=Path,
                        help='Generated .json provenance or .py runtime table')
    args = parser.parse_args()
    payload = import_files(args.csv)
    if args.output.suffix == '.py':
        write_python(payload, args.output, args.namespace)
    else:
        args.output.write_text(json.dumps(payload, indent=2, sort_keys=True) + '\n')
