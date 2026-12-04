"""Presentation/plan-edit helpers; never write to the simulator."""
import math


def valid_cg(value):
    return (not isinstance(value,bool) and isinstance(value,(int,float))
            and math.isfinite(value) and 0 < value < 100)


def resolve_zfw_cg(live, verified, packet):
    value = (live or {}).get('zfw_cg_percent')
    if valid_cg(value):
        return value,'SIM'
    if valid_cg(verified):
        return verified,'SIM/EFB'
    aim = (packet or {}).get('aim_cg') or {}
    if not isinstance(aim,dict):
        return None,'UNAVAILABLE'
    value = aim.get('value')
    if aim.get('basis')=='ZFW' and valid_cg(value):
        return value,'CCI'
    return None,'UNAVAILABLE'


def adjusted_value(value, delta):
    return max(0,int(round(float(value)))+int(delta))


def closeout_value(label, value, suffix=''):
    return f'{label:<8} {value:>6}{suffix}'
