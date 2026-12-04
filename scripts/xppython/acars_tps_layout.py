"""A32F ACARS presentation from AOM 1p.3.7 / 1p-28; no calculations.

The narrow printer layout is deliberately distinct from the wide CCI WBD.
"""


def format_airbus_station_header(sta, altitude, flight_date, aircraft, timestamp):
    flight = flight_date.split('/',1)[0]
    return (f"{'STA':<4}{'PRES ALT':<10}{'FLT':<9}{'AIRPL':<7}DTE/TIME\n"
            f"{sta:<4}{altitude:>6}{'':4}{flight:<9}{aircraft:>4}{'':3}{timestamp}")


def format_airbus_weight_block(temp, ptow, atow, zfw, fuel, taxi,
                               zfw_cg='XX.X', flex_available=True):
    assumed = 'ATOW' if flex_available else 'STD'
    value = atow if flex_available else 'N/A'
    return (f"   {'TEMP':<5}{'PTOW':>7}{assumed:>8}{'ZFW':>8}{'ZFW CG':>8}\n"
            f"   {temp:<5}{ptow:>7}{value:>8}{zfw:>8}{zfw_cg:>8}\n\n"
            f" {'FUEL':<7}TXI FUEL\n{fuel:<8}{taxi:>4}")


def format_airbus_max_thrust_block(thrust_label, cg, trim, apu_off,
                                   apu_on, f_speed, s_speed, green_dot):
    return (f"{'':17}{'TOW CG':<12}STAB\n"
            f"{'*MAX*':<9}{thrust_label:<8}{cg:<12}{trim or 'X.X'}\n"
            f"{'APU OFF':<9}{apu_off}\n"
            f"{'APU ON':<9}{apu_on:<8}{'F':>3}  {'S':>3} {'GRN DOT':>7}\n"
            f"{'':17}{f_speed:>3}  {s_speed:>3} {green_dot:>7}")


def format_acars_runway_header(thrust_label):
    return f"{'RWY':<6}{'CONF':<7}{'APU':<6}{thrust_label:<6}{'V1':>3} {'VR':>3} {'V2':>3}"


def format_acars_runway_rows(rwy, flap, apu, thrust, v1, vr, v2, at, mtow):
    return (f'{rwy:<6}{flap:<7}{apu:<6}{thrust:<6}{v1:>3} {vr:>3} {v2:>3}\n'
            f"{'RWY':<6}{'AT':^10}{'MTOW':>8}\n"
            f'{rwy:<6}{at:^10}{mtow:>8}')
