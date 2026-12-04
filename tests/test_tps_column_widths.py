#!/usr/bin/env python3
"""Verify the A32F runway table against the legacy teletype grid."""

import re
import pathlib
import sys
import xml.etree.ElementTree as ET

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from write_tps_section import (format_airbus_max_thrust_block,
                               format_airbus_tps_header,
                               format_airbus_tps_message,
                               format_airbus_tps_row,
                               format_airbus_weight_block,
                               format_flight_number_date)


SEP_WIDTH = 56


def header(thrust="N1"):
    return format_airbus_tps_header(thrust)


def data(rwy, flap, apu, thrust, v1, vr, v2, at, mtow):
    return format_airbus_tps_row(
        rwy, flap, apu, thrust, v1, vr, v2, at, mtow)


def message(rwy, flap, apu, text, mtow):
    return format_airbus_tps_message(rwy, flap, apu, text, mtow)


ROWS = [
    ("N1 100.0", data("23R", "02", "OFF", "100.0", "144", "152", "153", "44C", "205.0S")),
    ("N1 96.3", data("01", "03", "ON", "96.3", "119", "121", "125", "MAX-IMP", "152.3X")),
    ("N1 103.0", data("05L", "02", "ON", "103.0", "144", "152", "152", "MAX-SPCL", "200.4T")),
    ("EPR 1.50", data("10LY", "02", "OFF", "1.50", "141", "151", "151", "44C", "184.6L")),
    ("MAX-TEMP", data("23R", "02*", "OFF", "100.0", "144", "152", "153", "MAX-TEMP", "205.0S")),
    ("MAX-WT", data("19", "03", "OFF", "95.7", "125", "130", "136", "MAX-WT", "142.6T")),
    ("PTOW", message("05R", "03", "ON", "PTOW EXCEEDS MTOW-RQST NEW TPS", "179.8T")),
    ("ALL FLAPS", message("23L", "03", "ON", "PTOW EXCEEDS MTOW ALL FLAPS", "184.7T")),
    ("FLAP N/A", message("14", "02", "OFF", "FLAP N/A THIS RWY-RQST NEW TPS", "171.2L")),
]


def main():
    failures = []
    headers = [("header N1", header("N1")), ("header EPR", header("EPR"))]

    print("".join(str(i // 10 % 10) for i in range(60)))
    print("".join(str(i % 10) for i in range(60)))
    for _, line in headers + ROWS:
        print(line)
    print()

    row_widths = {len(line) for _, line in ROWS}
    if row_widths != {SEP_WIDTH}:
        failures.append(f"data/message rows are not {SEP_WIDTH} chars: {sorted(row_widths)}")

    expected_header_starts = {
        "RWY": 0, "CONF": 7, "APU": 13, "EPR": 21,
        "V1": 26, "VR": 30, "V2": 34, "AT": 42, "MTOW": 52,
    }
    epr_header = header("EPR")
    for token, expected in expected_header_starts.items():
        actual = epr_header.find(token)
        if actual != expected:
            failures.append(f"header {token} starts at {actual}, expected {expected}")

    for name, line in ROWS:
        if not re.fullmatch(r"\d{3}\.\d[A-Z]", line[-6:]):
            failures.append(f"{name}: MTOW not right-aligned at column 50")
        if re.search(r"[A-Z]\d+\.\d", line):
            failures.append(f"{name}: AT runs into MTOW -> {line[38:]!r}")

    short_at = data("23R", "02", "OFF", "100.0", "144", "152", "153", "44C", "205.0S")
    long_at = data("23R", "02", "OFF", "100.0", "144", "152", "153", "MAX-TEMP", "205.0S")
    if short_at[37:49].strip() != '44C' or long_at[37:49].strip() != 'MAX-TEMP':
        failures.append('AT not contained in its fixed field')
    for label, value, end in [('V1','144',28), ('VR','152',32), ('V2','153',36)]:
        if epr_header.find(label) + len(label) != end or short_at.find(value) + len(value) != end:
            failures.append(f'{label} heading and value do not share a right edge')

    root = ET.fromstring(
        '<OFP><times><sched_out>1791842700</sched_out></times></OFP>')
    if format_flight_number_date('1', root) != '1/12':
        failures.append("FLT/DTE does not include the scheduled UTC day")

    weight_block = format_airbus_weight_block(
        '19C', '177.7', '179.7', '132.6', '45.9P', '0.9')
    headings, values = weight_block.splitlines()
    for label, value in [('PTOW','177.7'), ('ATOW','179.7'), ('ZFW','132.6'),
                         ('ZFW CG','XX.X'), ('FUEL','45.9P'), ('TXI FUEL','0.9')]:
        header_center = headings.index(label) + len(label) / 2
        value_center = values.index(value) + len(value) / 2
        if abs(header_center - value_center) > 0.5:
            failures.append(f'{label} heading/value centers differ')
    if len(headings) != len(values):
        failures.append('weight header and value row have different widths')

    thrust_block = format_airbus_max_thrust_block(
        'EPR', 'XX.X', 'X.X', '1.60', '1.61', '162', '209', '231')
    expected_thrust = (
        '                    TOW CG         STAB\n'
        '*MAX*      EPR      XX.X           X.X\n'
        'APU OFF   1.60\n'
        'APU ON    1.61        F     S  GRN DOT\n'
        '                    162   209      231')
    if thrust_block != expected_thrust:
        failures.append(f"thrust block does not match historical grid: {thrust_block!r}")
    if short_at.index('100.0') != 19:
        failures.append('runway thrust is not aligned with the N1/EPR heading')
    for line in thrust_block.splitlines()[2:4]:
        if line.index('1.6') + 4 != 14:
            failures.append('APU thrust is not aligned with the N1/EPR heading')

    print(f"header width             : {len(epr_header)}")
    print(f"data/message row width   : {sorted(row_widths)}")
    print(f"short / long AT starts   : {short_at.find('44C')} / {long_at.find('MAX-TEMP')}")
    print()
    if failures:
        for failure in failures:
            print("FAIL " + failure)
        return 1
    print("PASS  A32F headings and values share fixed cells; long AT labels stay separated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
