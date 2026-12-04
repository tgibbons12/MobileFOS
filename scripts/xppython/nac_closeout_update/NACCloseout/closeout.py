"""Load closeout file generation. Copied unchanged from CLOSEOUT.py (BRIEFING repo)."""
import os
from datetime import datetime

from .trimsetting import get_trim_setting
from .revisions import get_recorded_revision, record_generated_revision


_AIRBUS_A320_FAMILY = {'A318', 'A319', 'A19N', 'A320', 'A20N', 'A321', 'A21N'}


def _special_load_pair(loadsheet_data, code):
    """Return forward/aft special-load values without inventing a declaration."""
    nested = loadsheet_data.get('Special Loads') or {}
    values = nested.get(code) if isinstance(nested, dict) else None
    if isinstance(values, dict):
        return values.get('F', 0), values.get('A', 0)
    return (loadsheet_data.get(f'{code} F', 0),
            loadsheet_data.get(f'{code} A', 0))


def _special_load_lines(loadsheet_data):
    lines = []
    for code in ('L/A',):
        forward, aft = _special_load_pair(loadsheet_data, code)
        if forward or aft:
            lines.append(f'{code} F-{forward or 0} A-{aft or 0}')
    forward, aft = _special_load_pair(loadsheet_data, 'R/A')
    lines.append(f"R/A F-{'YES' if forward else 'NO'} A-{'YES' if aft else 'NO'}")
    for code in ('W/B', 'D/I'):
        forward, aft = _special_load_pair(loadsheet_data, code)
        if forward or aft:
            lines.append(f'{code} F-{forward or 0} A-{aft or 0}')
    return lines


def _airbus_stab_display(trim_data):
    """Match the direction/decimal style used on an Airbus load closeout."""
    if not trim_data:
        return ''
    display = str(trim_data.get('trim', ''))
    parts = display.split()
    if len(parts) != 2 or parts[0] not in ('N/U', 'N/D'):
        return display
    try:
        value = float(parts[1])
    except (TypeError, ValueError):
        return display
    number = f"{value:.1f}"
    return f"{parts[0]}   {number}"


def generate_closeout(loadsheet_data, uplink_data, output_folder, cg_percent, revision_number=None):
    """Write the closeout file. Returns filepath."""

    icaocode   = uplink_data.get("icaocode", "XXXX")
    trim_data  = get_trim_setting(
        icaocode, cg_percent, loadsheet_data.get('TOW'),
        uplink_data.get('engine_designation', uplink_data.get('engine_type', '')),
        loadsheet_data.get('Flaps'))
    cg_display = f"{cg_percent:.1f}" if cg_percent is not None else ""
    zfw_cg = loadsheet_data.get('ZFW CG')
    zfw_cg_display = f"{zfw_cg:.1f}" if zfw_cg is not None else ""
    is_a320_family = str(icaocode).upper() in _AIRBUS_A320_FAMILY

    flight_number = loadsheet_data['Flight Number']
    origin = uplink_data.get('origin_icao', 'XXX')
    dest = uplink_data.get('dest_icao', 'XXX')
    date = datetime.now().strftime('%Y%m%d')

    base_filename = (
        f"{flight_number}_{origin}_{date}_CLOSEOUT.txt"
    )
    closeout_file = os.path.join(output_folder, base_filename)

    if revision_number is None:
        revision_number = get_recorded_revision(
            flight_number, origin, dest, date, 'CLOSEOUT')
        # Migrate an existing generated closeout into the isolated series.
        # This preserves its visible revision even though older versions used
        # one shared TPS/PWB/closeout counter.
        if revision_number == 0 and os.path.exists(closeout_file):
            try:
                with open(closeout_file, 'r') as existing:
                    first = existing.readline()
                prior = int(first.split('RVSN', 1)[1].strip().split()[0])
                revision_number = prior + 1
            except (OSError, ValueError, IndexError):
                pass

    temporary_file = closeout_file + '.tmp'
    with open(temporary_file, 'w') as file:
        if is_a320_family:
            weight_lines = [
                f"TOW {int(round(loadsheet_data['TOW']))}",
                f"FOB  {int(round(loadsheet_data['FOB']))}A",
                f"ZFW {int(round(loadsheet_data['ZFW']))}",
                f"STAB {_airbus_stab_display(trim_data)}",
            ]
            weight_lines.extend(_special_load_lines(loadsheet_data))
            if zfw_cg_display:
                weight_lines.append(f"ZFW CG {zfw_cg_display} PCT")
            weight_lines.extend([
                f"TOW CG {cg_display} PCT",
                f"PSGR  {loadsheet_data['Passengers']} W0 X0",
                f"LAP    {loadsheet_data['LAP']}",
                f"CREW   {loadsheet_data['Crew Count']}",
                "-------",
                f"TSOB  {int(loadsheet_data['Passengers']) + int(loadsheet_data['LAP']) + int(loadsheet_data['Crew Count'])}",
            ])
            child_count = loadsheet_data.get('Children')
            if child_count is not None:
                weight_lines.append(f"CHILD {child_count}")
            weight_lines.extend([
                f"PSGR WGT {int(loadsheet_data['Passengers']) * int(loadsheet_data['Passenger Weight'])}",
                f"CGO WGT  {int(round(loadsheet_data['Total Cargo']))}",
                f"EOW   {int(round(loadsheet_data['OEW']))}",
                "REVISED CARGO WEIGHTS",
                "SECOK\n",
            ])
        else:
            weight_lines = [
                f"TOW {loadsheet_data['TOW']}",
                f"FOB {loadsheet_data['FOB']}A",
                f"ZFW {loadsheet_data['ZFW']}",
                f"STAB {trim_data['trim'] if trim_data else ''}",
                "R/A F-NO M-NO A-NO",
                "L/A F-1 M-0 A-0",
                f"TOW CG {cg_display}",
                f"PSGR {loadsheet_data['Passengers']} W0 X0",
                f"LAP {loadsheet_data['LAP']}",
                f"CREW {loadsheet_data['Crew Count']}",
                "---------",
                f"TSOB {int(loadsheet_data['Passengers']) + int(loadsheet_data['LAP']) + int(loadsheet_data['Crew Count'])}",
                f"PSGR WGT {int(loadsheet_data['Passengers']) * int(loadsheet_data['Passenger Weight'])}",
                f"CGO WGT {loadsheet_data['Total Cargo']}",
                f"EOW {loadsheet_data['OEW']}",
                "SECOK\n",
            ]
        sections = [
            ("HEADER", [
                f"{'- ' if is_a320_family else ''}LOAD CLOSEOUT RVSN {revision_number:02d} {loadsheet_data['Time Generated']}",
                f"{loadsheet_data['Flight Number']} {loadsheet_data['origin_iata']}-{loadsheet_data['destination_iata']} N{loadsheet_data['Ship Number']}",
                "",
            ]),
            ("WEIGHTS", weight_lines),
        ]
        for _, lines in sections:
            for line in lines:
                file.write(f"{line}\n")

    os.replace(temporary_file, closeout_file)
    record_generated_revision(
        flight_number, origin, dest, date, 'CLOSEOUT', revision_number + 1)

    print(f"[NACCloseout] Closeout generated: {closeout_file}")
    return closeout_file
