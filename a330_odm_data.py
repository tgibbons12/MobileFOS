"""A330-300 GE ODM, 30 Apr 2015: pp 3-9 and 2-8.

A339 use is a user-requested simulator proxy, not validated neo performance.
Weights are lb; speeds are KIAS; stabilizer values are nose-up units (not degrees).
No extrapolation outside the source tables.
"""
import math

SOURCE = 'A330-300 GE Operational Data Manual, 30 Apr 2015'
# Weight (1000 lb), VLS, F, S, O (green dot); page 3-9, FULL landing/3 approach.
APPROACH_SPEED_ROWS = [
    (330,124,133,162,197), (340,126,135,164,200),
    (350,127,137,167,202), (360,128,139,169,205),
    (370,130,141,171,208), (380,132,143,174,211),
    (390,133,144,176,213), (400,135,146,178,216),
    (410,137,148,180,219), (420,139,150,183,222),
    (430,140,151,185,224), (440,142,153,187,227),
    (450,144,155,189,230), (460,145,157,191,233),
    (470,147,158,193,235), (480,148,160,195,238),
    (490,150,162,197,241), (500,151,163,200,244),
    (510,153,165,202,246), (520,154,166,204,249),
    (530,156,168,206,252),
]
# Page 2-8: valid for all weights/configurations within the published CG axis.
STABILIZER_ROWS = [(cg, 7.0 if cg <= 21 else max(0.0, (35-cg)*0.5))
                   for cg in range(16,42)]


def interpolate(value, rows):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or not rows[0][0] <= value <= rows[-1][0]:
        return None
    for low, high in zip(rows, rows[1:]):
        if low[0] <= value <= high[0]:
            fraction = (value-low[0])/(high[0]-low[0])
            return [a+fraction*(b-a) for a,b in zip(low[1:],high[1:])]


def speeds(weight_lbs, aircraft='A333'):
    try:
        values = interpolate(float(weight_lbs)/1000, APPROACH_SPEED_ROWS)
    except (TypeError, ValueError):
        return None
    if values is None:
        return None
    return {'name':'F/S/GRN DOT',
            'speed':dict(zip(('VLS','F','S','GRN DOT'),
                             (int(math.floor(v+0.5)) for v in values))),
            'source':SOURCE+' p 3-9', 'proxy':aircraft == 'A339'}


def stabilizer(cg_percent, aircraft='A333'):
    values = interpolate(cg_percent, STABILIZER_ROWS)
    if values is None:
        return None
    return {'cg':f'{float(cg_percent):.1f}', 'trim':f'N/U {values[0]:.1f}',
            'units':'nose_up_units', 'source':SOURCE+' p 2-8',
            'proxy':aircraft == 'A339'}
