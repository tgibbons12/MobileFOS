"""Shared fixed-column TPS presentation; no performance calculations."""
A32F_TYPES = frozenset({'A318', 'A319', 'A320', 'A20N', 'A321', 'A21N'})
RUNWAY_WIDTH = 56


def format_airbus_station_header(sta, altitude, flight_date, aircraft, timestamp):
    return (f"{'STA':<3}   {'PRES ALT':^8}   {'FLT/DTE':^10}   {'AIRPL':^7}   {'DTE/TIME':^9}\n"
            f'{sta:<3}   {altitude:^8}   {flight_date:^10}   {aircraft:^7}   {timestamp:^9}')


def format_airbus_weight_block(temp, ptow, atow, zfw, fuel, taxi,
                               zfw_cg='XX.X', flex_available=True, *, show_zfw_cg=True):
    # Center each heading over its value and keep a two-character gutter.
    fields = [('TEMP', temp, 4), ('PTOW', ptow, 6),
              ('ATOW' if flex_available else 'STD', atow if flex_available else 'N/A', 6),
              ('ZFW', zfw, 6),
              *([('ZFW CG', zfw_cg, 6)] if show_zfw_cg else []),
              ('FUEL', fuel, 6), ('TXI FUEL', taxi, 8)]
    header = '   ' + '  '.join(f'{label:^{width}}' for label, _, width in fields)
    values = '   ' + '  '.join(f'{str(value):^{width}}' for _, value, width in fields)
    return header + '\n' + values



def format_analysis_header(runways, flap_label='CONF', ac_label='APU'):
    return (f"{'':4} {'':3} {'CLIMB':>5} {'TEMP':>4} "
            + ''.join(f"{'RWY':>6}" for _ in runways) + '\n'
            + f"{flap_label:<4} {ac_label:<3} {'LIMIT':>5} {'C':>4} "
            + ''.join(f'{rwy:>6}' for rwy in runways))


def format_analysis_row(conf, apu, climb, temperature, weights):
    return (f'{conf:<4} {apu:<3} {climb:>5.1f} {temperature:>4} '
            + ''.join(f'{value:>6.1f}' for value in weights))


def format_airbus_tps_header(thrust_label, flap_label='CONF', ac_label='APU'):
    return (f"{'RWY':<7}{flap_label:<6}{ac_label:<6}{thrust_label:>5} "
            f"{'V1':>3} {'VR':>3} {'V2':>3} {'AT':^12} {'MTOW':>6}")


def format_airbus_tps_row(rwy, flap, apu, thrust, v1, vr, v2, at, mtow):
    return (f'{rwy:<7}{flap:<6}{apu:<6}{thrust:>5} '
            f'{v1:>3} {vr:>3} {v2:>3} {at:^12} {mtow:>6}')


def format_airbus_tps_message(rwy, flap, apu, message, mtow):
    return f'{rwy:<7}{flap:<6}{apu:<4}{message:<33}{mtow:>6}'


def format_airbus_max_thrust_block(thrust_label, cg, trim, apu_off,
                                   apu_on, f_speed, s_speed, green_dot):
    trim = trim if trim and trim != 'X.X' else 'X.X'
    return (f"{'':20}{'TOW CG':<15}STAB\n"
            f"{'*MAX*':<9}{thrust_label:>5}{'':6}{cg:<15}{trim}\n"
            f"{'APU OFF':<9}{apu_off:>5}\n"
            f"{'APU ON':<9}{apu_on:>5}{'':6}{'F':>3}   {'S':>3}  {'GRN DOT':>7}\n"
            f"{'':20}{f_speed:>3}   {s_speed:>3}  {green_dot:>7}")


def format_improved_row(conf, apu, temperature, weights, width=6):
    """Improved limits belong under runway columns, never CLIMB."""
    return (f"{conf:<4} {apu:<3} {'':5} {temperature:>4} "
            + ''.join(f'{value:>{width}.1f}' if value else f'{0:>{width}}'
                      for value in weights))
