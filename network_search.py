"""Search the published CSV timetable, including both directions and all fleets."""
import csv
from pairing_engine import COL, ROUTE_CSV_PATH


def search_network(filters, path=ROUTE_CSV_PATH):
    rows = []
    with open(path, newline='', encoding='utf-8') as source:
        reader = csv.reader(source)
        next(reader, None)
        for row in reader:
            if len(row) <= COL['OPR']:
                continue
            def cell(key):
                return row[COL[key]].strip().upper()
            for suffix, origin, destination in [('OB', cell('ORIG'), cell('DEST')),
                                               ('IB', cell('DEST'), cell('ORIG'))]:
                flight = cell('FLT_' + suffix).removesuffix('.0')
                if not origin or not destination or not flight:
                    continue
                rows.append(dict(operator=cell('OPR'), fleet=cell('FLEET'),
                                 aircraft=cell('AC'), origin=origin, destination=destination,
                                 flight=flight, departure=cell('DEP_' + suffix),
                                 arrival=cell('ARR_' + suffix), block=cell('BLK_' + suffix)))
    facets = {key: sorted({r[key] for r in rows if r[key]}) for key in ('operator', 'fleet')}
    for key in ('operator', 'fleet', 'origin', 'destination', 'flight'):
        value = str(filters.get(key, '')).strip().upper()
        if value:
            rows = [r for r in rows if r[key] == value]
    rows.sort(key=lambda r: (r['origin'], r['destination'], r['departure'], r['operator'], r['flight']))
    page = max(0, int(filters.get('page', 0)))
    return dict(results=rows[page * 100:(page + 1) * 100], total=len(rows), page=page, **facets)
