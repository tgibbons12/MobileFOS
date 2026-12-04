"""Offline CFM56 calibration: stdout JSON; does not modify the TPS lookup.

Run with a Python environment containing NumPy. Each printed engine dash
number is independent. LEAP/IAE are outside this CFM56 calibration pass.
"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from statistics import median

ROOT = Path(__file__).resolve().parents[1]


def canonical(row):
    banner = row.get('aircraft_banner', '')
    match = re.search(r'(A319|A320|A321).*?-5B([3467])', banner)
    if not match or row.get('param', 'N1') != 'N1':
        return None
    aircraft, variant = match.groups()
    result = {
        'aircraft': aircraft, 'engine': 'CFM56-5B' + variant,
        'pressure_altitude_ft': row.get('pressure_altitude_ft'),
        'oat_c': row.get('oat_c'),
        'max_apu_off': row.get('max_apu_off'), 'max_apu_on': row.get('max_apu_on'),
        'runway_thrust': row.get('runway_thrust'),
        'selected_temperature_c': row.get('selected_temperature_c'),
        'mode': row.get('runway_thrust_mode') or
                ('FLEX' if row.get('selected_temperature_c') is not None else None),
        'apu': row.get('runway_apu', row.get('apu')),
        'configuration': row.get('configuration'), 'origin': row.get('origin'),
    }
    if any(result[key] is None for key in ('pressure_altitude_ft', 'oat_c', 'max_apu_off', 'max_apu_on')):
        return None
    return result


def load_samples(root=ROOT):
    candidates = []
    for name in ('a319_tps_samples.json', 'tps_transcription_import_20261015.json'):
        data = json.loads((root / name).read_text())
        for index, row in enumerate(data['observations']):
            sample = canonical(row)
            if sample:
                sample['sources'] = [f'{name}#observations/{index}']
                candidates.append(sample)
    name = 'airframes_tps_log.json'
    for batch in json.loads((root / name).read_text())['batches']:
        for index, row in enumerate(batch['observations']):
            sample = canonical(row)
            if sample:
                sample['sources'] = [f'{name}#{batch["id"]}/observations/{index}']
                candidates.append(sample)
    name = 'airframes_tps_full_capture.json'
    for row in json.loads((root / name).read_text())['receptions']:
        if not row.get('tps_identity') or not row.get('oat_c'):
            continue
        ident = row['tps_identity'].split('/')
        runway = (row.get('runway_row') or '').split('/')
        at = (row.get('selected_temperature_row') or '').split('/')
        expanded = dict(row, origin=ident[0], pressure_altitude_ft=float(ident[1]),
                        oat_c=float(row['oat_c']),
                        max_apu_off=float(row['max_apu_off']) if row.get('max_apu_off') else None,
                        max_apu_on=float(row['max_apu_on']) if row.get('max_apu_on') else None)
        if len(runway) == 7:
            expanded.update(configuration=runway[1], runway_apu=runway[2], runway_thrust=float(runway[3]))
        if len(at) == 3:
            flex = at[1].endswith('C')
            expanded.update(selected_temperature_c=float(at[1][:-1]) if flex else None,
                            runway_thrust_mode='FLEX' if flex else at[1])
        sample = canonical(expanded)
        if sample:
            sample['sources'] = [f'{name}#message/{row["message_id"]}']
            candidates.append(sample)
    # Collapse repeated conditions across every source, retaining provenance.
    unique = {}
    fields = ('aircraft', 'engine', 'pressure_altitude_ft', 'oat_c',
              'max_apu_off', 'max_apu_on', 'selected_temperature_c',
              'mode', 'apu', 'runway_thrust', 'configuration')
    for sample in candidates:
        key = tuple(sample.get(field) for field in fields)
        if key in unique:
            unique[key]['sources'].extend(sample['sources'])
        else:
            unique[key] = sample
    return list(unique.values()), len(candidates)


def design(row, flex=False):
    features = [1.0, row['oat_c'] - 20, row['pressure_altitude_ft'] / 1000]
    if flex:
        features.append(row['selected_temperature_c'] - 50)
    return features


def regress(rows, flex=False):
    import numpy as np
    x = np.array([design(row, flex) for row in rows])
    y = np.array([row['target'] for row in rows])
    p = 4 if flex else 3
    if len(rows) <= p or np.linalg.matrix_rank(x) < p:
        return {'status': 'insufficient independent conditions', 'sample_count': len(rows)}
    coeff, _, _, _ = np.linalg.lstsq(x, y, rcond=None)
    predicted = x @ coeff
    errors = predicted - y
    holdouts = []
    # All rows sharing physical predictors stay in the same held-out group.
    for features in sorted(set(tuple(row) for row in x.tolist())):
        mask = np.array([tuple(row) == features for row in x.tolist()])
        train = ~mask
        if train.sum() < p or np.linalg.matrix_rank(x[train]) < p:
            continue
        c, _, _, _ = np.linalg.lstsq(x[train], y[train], rcond=None)
        for index in np.flatnonzero(mask):
            guess = float(x[index] @ c)
            holdouts.append({'sample_index': int(index), 'actual': float(y[index]),
                             'predicted': guess, 'error_n1': guess - float(y[index])})
    cv = [r['error_n1'] for r in holdouts]
    return {
        'status': 'offline candidate', 'sample_count': len(rows),
        'feature_order': ['intercept', 'OAT_minus_20C', 'PA_thousands_ft'] +
                         (['FLEX_minus_50C'] if flex else []),
        'coefficients': coeff.tolist(), 'design_condition_number': float(np.linalg.cond(x)),
        'training_mae_n1': float(np.abs(errors).mean()),
        'training_max_error_n1': float(np.abs(errors).max()),
        'held_out_count': len(cv),
        'held_out_mae_n1': float(np.mean(np.abs(cv))) if cv else None,
        'held_out_max_error_n1': float(np.max(np.abs(cv))) if cv else None,
        'holdouts': holdouts,
        'predictions': [{'actual': float(y[i]), 'predicted': float(predicted[i]),
                         'error_n1': float(errors[i]), 'condition': row} for i, row in enumerate(rows)],
    }


def build_report(root=ROOT):
    samples, raw_count = load_samples(root)
    groups = defaultdict(list)
    for sample in samples:
        groups[(sample['aircraft'], sample['engine'])].append(sample)
    report = {'status': 'offline calibration only',
              'notes': ['CFM56 only; LEAP and IAE excluded from this pass.',
                        'Linear surfaces are local approximations, not a replacement for published ODM grids.',
                        'No extrapolation or TPS runtime integration is performed here.',
                        'Holdout tests keep identical physical predictors together; no independent external validation set.',
                        'Repeated MAX conditions are weighted once even when different runways/FLEX settings share them.',
                        'FLEX APU-on normalization uses each engine group median MAX APU delta; all-OFF data cannot validate FLEX bleed effects.'],
              'source_candidate_count': raw_count, 'deduplicated_condition_count': len(samples),
              'engines': []}
    for (aircraft, engine), rows in sorted(groups.items()):
        delta = median(round(row['max_apu_on'] - row['max_apu_off'], 6) for row in rows)
        max_rows, flex_rows = {}, {}
        conflicts = []
        for row in rows:
            max_key = (row['pressure_altitude_ft'], row['oat_c'])
            target = row['max_apu_off']
            if max_key in max_rows and max_rows[max_key]['target'] != target:
                conflicts.append({'mode': 'MAX', 'predictors': max_key})
            max_rows[max_key] = dict(row, target=target)
            if row['mode'] == 'FLEX' and row['selected_temperature_c'] is not None and row['runway_thrust'] is not None:
                flex_key = max_key + (row['selected_temperature_c'],)
                target = row['runway_thrust'] - (delta if row['apu'] == 'ON' else 0)
                if flex_key in flex_rows and abs(flex_rows[flex_key]['target'] - target) > 1e-8:
                    conflicts.append({'mode': 'FLEX', 'predictors': flex_key})
                flex_rows[flex_key] = dict(row, target=target)
        for conflict in conflicts:
            (max_rows if conflict['mode'] == 'MAX' else flex_rows).pop(tuple(conflict['predictors']), None)
        entry = {'aircraft': aircraft, 'engine': engine, 'condition_count': len(rows),
                 'max_apu_on_delta_n1': delta, 'conflicting_predictors_excluded': conflicts,
                 'coverage': {key: [min(r[key] for r in rows), max(r[key] for r in rows)]
                              for key in ('pressure_altitude_ft', 'oat_c')},
                 'flex_temperature_range_c': ([min(r['selected_temperature_c'] for r in flex_rows.values()),
                                               max(r['selected_temperature_c'] for r in flex_rows.values())]
                                              if flex_rows else None),
                 'max_model': regress(list(max_rows.values())),
                 'flex_model': regress(list(flex_rows.values()), True)}
        report['engines'].append(entry)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=ROOT)
    print(json.dumps(build_report(parser.parse_args().root), indent=2))
