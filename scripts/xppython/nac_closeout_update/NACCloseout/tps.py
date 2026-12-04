from .operational_clock import sim_now
"""
Takeoff Performance Sheet (TPS) generation. Ported from generate_tps() in
TAKEOFF_PERF.py -- this is the "Northern" output format: a separate TPS file
alongside the closeout, with TLR-interpolated V1/VR/V2, aircraft-type-specific
thrust/EPR/N1 tables (737/A320/MD-83/E-Jet), MTOW-L landing-limit logic, and
intersection-takeoff notes.

Only the local-import paths were changed (relative imports into this
package); the calculation logic is otherwise unchanged from the original.
"""
import math
import os
import textwrap
from datetime import datetime, timezone

from .thrust_fallback import get_tps_thrust
from .aircraft_identity import performance_aircraft
from .trimsetting import get_trim_setting
from .enginefailproc import get_airport_specific_altitudes
from .speedother import (get_speed_other, get_reduced_thrust_n1,
                         get_takeoff_thrust, engine_family,
                         derate_from_thrust_setting)
from .revisions import get_next_revision
from .tps_scenario import performance, allowance
from .runway_index import load_runway_index, get_intersection_groups
from .b737_speed_policy import select_b737_normal_flaps
from .a32f_speed_policy import (lookup_aom_speeds, resolve_aom_family,
                                use_aom_speeds)
from .acars_print import receipt_pdf
from .tps_layout import (A32F_TYPES, format_airbus_tps_header,
    format_airbus_tps_row, format_airbus_max_thrust_block,
    format_airbus_weight_block, format_analysis_header, format_analysis_row,
    format_airbus_station_header)
from .acars_tps_layout import (format_airbus_station_header,
    format_airbus_weight_block, format_airbus_max_thrust_block as format_acars_max_thrust_block,
    format_acars_runway_header, format_acars_runway_rows)


class TpsOutput(str):
    """A path compatible with existing callers, plus the report's validity."""
    def __new__(cls, path, valid=True, reason=''):
        result = super().__new__(cls, path)
        result.valid = valid
        result.reason = reason
        return result


def _maximum_thrust(runway):
    rating = str(runway.get('thr', '')).upper().replace('-', ' ').strip()
    return rating in {'TOGA', 'MAX', 'MAX THRUST', 'FULL THRUST'}


def _limit_suffix(code):
    return {'CLB': 'T', 'OBS': 'T', 'PDR': 'T', 'F': 'T',
            'AFM': 'S', 'FLD': 'X'}.get(str(code).upper(), str(code).upper())


def _restriction_banner(restriction):
    rows = ['****** WEIGHT RESTRICTED FLIGHT *****',
            'LIMITING RESTRICTION -- ' + restriction,
            'PLEASE UPDATE ACTUAL FOB IMMEDIATELY',
            'AFTER FUELING VIA ACARS', 'OR CONTACT LOAD AGENT']
    return '\n'.join(['*' * 39] + ['*' + row.center(37) + '*' for row in rows] + ['*' * 39]) + '\n\n'


def _write_invalid_tps(sheet, uplink, runway, output_folder, label_suffix, reason):
    """Produce the ACARS warning artifact when performance cannot be calculated."""
    filename = (f"{sheet['Flight Number']}_{uplink['origin_icao']}_"
                f"{sim_now():%Y%m%d}{label_suffix}_TAKEOFF.txt")
    path = os.path.join(output_folder, filename)
    weight_failure = reason.startswith(('PTOW EXCEEDS', 'ZFW EXCEEDS', 'LDW EXCEEDS'))
    maximum_thrust = performance_aircraft(uplink) in A32F_TYPES and _maximum_thrust(runway)
    lines = [
        f".{uplink.get('registration', 'XXXXX')} {uplink['origin_icao']} "
        f"{uplink.get('icao_airline', '')}{sheet['Flight Number']}",
        sim_now().strftime('%d%b%y %H%MZ').upper(),
        f"FLT {sheet['Flight Number']} {uplink.get('origin_iata', '')}-"
        f"{uplink.get('dest_iata', '')}", '',
        '**** THIS TPS DOES NOT SATISFY THE ****',
        '*** REQUIREMENTS OF A LOAD CLOSEOUT ***', '',
        ('****** TAKEOFF DATA NOT AVAILABLE ******' if weight_failure else
         '************* INVALID TPS *************'),
        '*** NOT VALID FOR TAKEOFF ***', '',
        *textwrap.wrap(reason, width=39), '',
        'REQUEST UPDATED TAKEOFF DATA', '',
        f"RWY {runway['id']}  {uplink.get('surface', 'dry').upper()}",
        f"PTOW {float(sheet['TOW']):.0f} LB",
        'STD N/A' if maximum_thrust else 'ATOW ---', 'V1 ---  VR ---  V2 ---',
        ('MAXIMUM-THRUST DATA UNAVAILABLE' if maximum_thrust else
         'ASSUMED-WEIGHT PERFORMANCE UNAVAILABLE'), '',
    ]
    if weight_failure:
        code = _limit_suffix(runway.get('limit_code')) or 'T'
        restriction = ('MTOW-' + code if reason.startswith('PTOW') else reason.split()[0])
        lines[7:7] = _restriction_banner(restriction).rstrip().splitlines() + ['']
    limits = [('TOW', 'MAX TOW STRUCT', 'STRUCTURAL TOW'),
              ('TOW', 'MAX TOW', 'PERFORMANCE TOW'),
              ('ZFW', 'MAX ZFW', 'ZFW'), ('LDW', 'MAX LDW', 'LDW')]
    runway_limit = float(runway.get('max_weight') or 0) * 1000
    if runway_limit > 0:
        lines.append(f'RUNWAY LIMIT {runway_limit:.0f} LB')
        if float(sheet['TOW']) > runway_limit:
            lines.extend(['***** WEIGHT RESTRICTED FLIGHT *****',
                          'PTOW EXCEEDS RUNWAY LIMIT'])
    for weight_key, limit_key, label in limits:
        limit = float(sheet.get(limit_key) or 0)
        weight = float(sheet.get(weight_key) or 0)
        if limit > 0 and weight > limit:
            lines.extend(['***** WEIGHT RESTRICTED FLIGHT *****',
                          f'{label} LIMIT EXCEEDED',
                          f'{weight:.0f} LB / LIMIT {limit:.0f} LB'])
    text = '\n'.join(lines) + '\n'
    with open(path, 'w', encoding='utf-8') as output:
        output.write(text)
    receipt_pdf(text, os.path.splitext(path)[0] + '.pdf')
    print(f'[TPS] Takeoff data unavailable: {path}: {reason}')
    return TpsOutput(path, valid=False, reason=reason)


def apply_mtow_limits(runway, sheet):
    """Use the same lowest applicable limit for ACARS output and analysis."""
    result = dict(runway)
    limits = [(float(runway.get('max_weight') or 0) * 1000,
               runway.get('limit_code', ''))]
    limits.append((float(sheet.get('MAX TOW STRUCT') or 0), 'S'))
    mlw = float(sheet.get('MAX LDW') or 0)
    if mlw > 0:
        limits.append((mlw + float(sheet.get('Enroute Burn') or 0), 'L'))
    limits.append((float(sheet.get('MAX TOW') or 0), 'F'))
    valid = [(weight, code) for weight, code in limits if weight > 0]
    if valid:
        weight, code = min(valid, key=lambda item: item[0])
        result.update(max_weight=weight / 1000, limit_code=code)
    return result


def generate_tps(loadsheet_data, uplink_data, valid_runways, anti_ice_on, output_folder, cg_percent,
                  tlr_tables=None, label_suffix="", tlr_scenario_active=False, force_tlr_condition=None,
                  new_tps_warning=False, revision_number=None):
    """Write the TPS takeoff file for exactly one runway. Returns filepath."""
    if len(valid_runways) != 1:
        raise ValueError("Select exactly one runway for TPS output.")

    # All calculations and the printed ATOW share this one scenario result.
    loadsheet_data = dict(loadsheet_data)
    tow_for_interp = float(loadsheet_data['TOW'])
    structural_mtow = float(loadsheet_data.get('MAX TOW STRUCT', 0))
    landing_limit = (float(loadsheet_data.get('MAX LDW', 0)) +
                     float(loadsheet_data.get('Enroute Burn', 0))) if loadsheet_data.get('MAX LDW') else None
    selected_runway = valid_runways[0]
    # Preserve the untouched SimBrief runway MTOW code. Subsequent scenario,
    # structural, and landing-limit calculations may replace the displayed
    # suffix, but must not change the A32F normal/improved speed decision.
    xml_limit_code = str(selected_runway.get('limit_code', '') or '').strip().upper()
    source_improved = xml_limit_code in {'FLD', 'X'}
    performance_runway_id = selected_runway.get('_base_runway_id', selected_runway['id'])
    # STD N/A has no assumed-weight allowance or PTOW/PLUS curve. Keep one
    # supplied runway/configuration together; a different flap is not a point
    # on the same curve. FLEX retains the existing strict bracket calculation.
    maximum_thrust = performance_aircraft(uplink_data) in A32F_TYPES and _maximum_thrust(selected_runway)
    try:
        if maximum_thrust:
            calculated = dict(selected_runway)
            surface = uplink_data.get('surface', 'dry').upper()
            source_surface = selected_runway.get('_source_surface', surface).upper()
            if surface != source_surface:
                rows = (tlr_tables or {}).get(surface, {}).get('PTOW', {})
                row = next((r[0] for k, r in rows.items() if r and
                            k.lstrip('0') == performance_runway_id.lstrip('0')), None)
                if row is None or not _maximum_thrust({'thr': row['config']}):
                    raise ValueError('Requested surface has no matching maximum-thrust takeoff data.')
                calculated.update(v1=row['v1'], vr=row['vr'], v2=row['v2'],
                                  flaps=row['flaps'], thr=row['config'],
                                  bleed='ON' if row.get('bleeds_on', True) else 'OFF',
                                  max_weight=row['mtow'] / 10.0)
            if not all(math.isfinite(float(calculated.get(k) or 0)) and
                       float(calculated.get(k) or 0) > 0 for k in ('v1', 'vr', 'v2', 'max_weight', 'flaps')):
                raise ValueError('Maximum-thrust runway data is incomplete; request updated TPS data.')
            base_ptow = float(loadsheet_data.get('TLR PTOW', tow_for_interp))
            if source_improved and tow_for_interp > base_ptow + 2000:
                raise ValueError('Weight exceeds the improved-performance PTOW allowance; request new TPS data.')
            atow_lbs = tow_for_interp  # Internal performance weight only; prints STD N/A.
            calculated.update(flex='', _tps_fraction=None)
        else:
            atow_lbs, calculated = performance(
                tlr_tables, uplink_data.get('surface', 'dry'), performance_runway_id,
                float(loadsheet_data.get('TLR PTOW', loadsheet_data.get('PTOW', tow_for_interp))),
                tow_for_interp, structural_mtow, landing_limit)
    except ValueError as exc:
        return _write_invalid_tps(loadsheet_data, uplink_data, selected_runway,
                                  output_folder, label_suffix, str(exc))
    runway = dict(valid_runways[0])
    runway.update(calculated)
    runway['_xml_limit_code'] = xml_limit_code
    runway['_source_improved'] = source_improved
    runway = apply_mtow_limits(runway, loadsheet_data)
    if maximum_thrust and tow_for_interp > float(runway['max_weight']) * 1000:
        return _write_invalid_tps(loadsheet_data, uplink_data, runway, output_folder,
                                  label_suffix, 'PTOW EXCEEDS MTOW - RQST NEW TPS')
    if maximum_thrust:
        for weight_key, limit_key in [('ZFW', 'MAX ZFW'), ('LDW', 'MAX LDW')]:
            limit = float(loadsheet_data.get(limit_key) or 0)
            if limit > 0 and float(loadsheet_data.get(weight_key) or 0) > limit:
                return _write_invalid_tps(loadsheet_data, uplink_data, runway,
                    output_folder, label_suffix, weight_key + ' EXCEEDS LIMIT - CONTACT LOAD AGENT')
    # Scenario interpolation is performed against the full-runway TLR row,
    # but an explicitly selected intersection keeps its estimated/manual V1
    # and assumed temperature along with its printer-facing ID and TORA.
    if selected_runway.get('_base_runway_id'):
        for key in ('id', 'length', 'v1', 'vr', 'v2', 'flex', 'flaps', '_base_runway_id',
                    '_full_tora_ft', '_intxn_taxiways', '_intersection_estimate'):
            if key in selected_runway:
                runway[key] = selected_runway[key]

    # SimBrief can supply improved A32F speeds when they are not required.
    # Retain them only when the original XML runway MTOW code is FLD/X;
    # otherwise use the normal AOM schedule. Identity and table lookups fail
    # closed so an ambiguous or unsupported aircraft is never guessed.
    aom_speeds = None
    if not selected_runway.get('_base_runway_id'):
        icao_code = uplink_data.get('icaocode', '')
        engine_designation = uplink_data.get(
            'engine_designation', uplink_data.get('engine_type', ''))
        aircraft_description = '{} {}'.format(
            uplink_data.get('AC_name', ''), uplink_data.get('engine', ''))
        aom_family = resolve_aom_family(
            icao_code, engine_designation, aircraft_description)
        try:
            runway_mtow_lbs = float(runway.get('max_weight', 0)) * 1000.0
            selected_temp = float(uplink_data.get('temp')) if maximum_thrust else float(runway.get('flex'))
            field_elevation = float(runway.get('elevation', 0))
            qnh = float(uplink_data.get('qnh', 29.92))
            pressure_altitude = field_elevation + (29.92 - qnh) * 1000.0
        except (TypeError, ValueError):
            runway_mtow_lbs = selected_temp = pressure_altitude = None
        if (aom_family and runway_mtow_lbs is not None and not source_improved):
            aom_speeds = lookup_aom_speeds(
                aom_family, uplink_data.get('surface', 'dry'),
                runway.get('flaps'), tow_for_interp, pressure_altitude,
                selected_temp)
            if aom_speeds:
                runway.update({key: aom_speeds[key]
                               for key in ('v1', 'vr', 'v2')})
                print('[A32F-AOM] RWY {}: {} CONF {} PTOW={:.1f} '
                      'PA={:.0f} SAT={:g} -> {}/{}/{} (AOM page {})'.format(
                          runway.get('id', ''), aom_family,
                          runway.get('flaps', ''), tow_for_interp / 1000.0,
                          pressure_altitude, selected_temp,
                          runway['v1'], runway['vr'], runway['v2'],
                          aom_speeds['source_page']))
    if maximum_thrust and tow_for_interp > base_ptow + 2000 and not aom_speeds:
        return _write_invalid_tps(loadsheet_data, uplink_data, runway, output_folder,
            label_suffix, 'Weight exceeds supplied PTOW allowance; request updated TPS speeds.')
    valid_runways = [runway]
    loadsheet_data['ATOW'] = atow_lbs
    if maximum_thrust:
        print(f'[TPS] PTOW={tow_for_interp:.0f} STD N/A; no assumed-weight interpolation')
    else:
        print(f"[TPS] PTOW={tow_for_interp:.0f} ATOW={atow_lbs:.0f} "
              f"bracket fraction={calculated['_tps_fraction']:.3f}")

    # ---- E-JET RULES (E170 / E175 / E190 / E195 / E290 family) ----
    EJET_ICAOS = {'E170', 'E175', 'E190', 'E195', 'E290', 'E295', 'E17X', 'E19X'}
    _ejet_icao = uplink_data.get('icaocode', '').upper()
    is_ejet = _ejet_icao in EJET_ICAOS or _ejet_icao.startswith('E1') or _ejet_icao.startswith('E2')

    if is_ejet:
        import re as _re_ejet
        tow_lbs_check = loadsheet_data.get('TOW', 0)
        updated_ejet = []
        for rwy in valid_runways:
            rwy = dict(rwy)
            rwy_id = rwy.get('id', '')

            if str(rwy.get('thr', '')).upper().strip() in ('TO1', 'D-TO1'):
                is_intersection = bool(_re_ejet.search(r'[XYZ]$', rwy_id.upper()))

                hd = 0.0
                try: hd = float(rwy.get('HD', 0))
                except Exception: pass
                has_tailwind = hd < -5.0

                try:
                    flap_val = int(float(str(rwy.get('flaps', '0')).strip()))
                except Exception: flap_val = 0
                is_flap4 = (flap_val == 4)

                raw_limit = rwy.get('limit_code', '').upper().strip()
                LIMITING_CODES = {'FLD', 'OBS', 'PDR', 'AFM'}
                is_limited = raw_limit in LIMITING_CODES

                if is_intersection or has_tailwind or is_flap4 or is_limited:
                    reasons = []
                    if is_intersection: reasons.append('intersection')
                    if has_tailwind:    reasons.append(f'tailwind {abs(hd):.0f}kt')
                    if is_flap4:        reasons.append('flap 4')
                    if is_limited:      reasons.append(f'limit={raw_limit}')
                    print(f"[EJET] RWY {rwy_id} : TO1 kept -- {', '.join(reasons)}")
                else:
                    rwy['thr'] = 'TO2'
                    print(f"[EJET] RWY {rwy_id} : TO1 -> TO2 (favorable conditions)")

            rwy_mtow_lbs = float(rwy.get('max_weight', 0)) * 1000.0
            if rwy_mtow_lbs > 0 and tow_lbs_check >= rwy_mtow_lbs * 0.90:
                print(f"[EJET] RWY {rwy_id} : TOW {tow_lbs_check} >= 90% of MTOW {rwy_mtow_lbs:.0f} -- flagging")
                rwy['_ejet_weight_warn'] = True

            updated_ejet.append(rwy)
        valid_runways = updated_ejet

    speed_other_data = None
    n1_pack_on = "XXX"
    n1_pack_off = "XXX"
    reduced_n1 = "XXX"
    reduced_n1_pack_off = "XXX"
    epr_max = "XXX"
    epr_takeoff = "XXX"
    alt_val = 0
    reduced_n1_valid = False

    def safe_weight(weight):
        try: return float(weight) / 1000.0
        except (ValueError, TypeError): return 0.0

    def safe_int_local(val):
        try:
            if val is None or val == "": return 0
            return int(float(val))
        except Exception: return 0

    base_filename = (
        f"{loadsheet_data['Flight Number']}_{uplink_data['origin_icao']}"
        f"_{sim_now().strftime('%Y%m%d')}{label_suffix}_TAKEOFF.txt"
    )
    takeoff_file = os.path.join(output_folder, base_filename)
    icaocode     = performance_aircraft(uplink_data) or 'XXXX'
    trim_data    = get_trim_setting(
        icaocode, cg_percent, loadsheet_data.get('TOW'),
        uplink_data.get('engine_designation', uplink_data.get('engine_type', '')),
        valid_runways[0].get('flaps') if valid_runways else None)

    if revision_number is None:
        revision_number = get_next_revision(
            loadsheet_data['Flight Number'],
            uplink_data.get('origin_icao', 'XXX'),
            uplink_data.get('dest_icao', 'XXX'),
            sim_now().strftime('%Y%m%d')
        )
    print(f"Revision number for this TPS: {revision_number:02d}")

    cg_display = f"{cg_percent:.1f}" if cg_percent is not None else ""

    # ---- FUEL VARIANCE CHECK ----
    if not tlr_scenario_active:
        try:
            fuel_change = abs(float(loadsheet_data.get('FUEL Change', 0)))
            if fuel_change > 2000:
                with open(takeoff_file, 'w') as file:
                    orig_icao_rej    = uplink_data.get('origin_icao', '')
                    registration_rej = uplink_data.get('registration', 'UNKNOWN')
                    icao_airline_rej = uplink_data.get('icao_airline', '')
                    flt_num_rej_raw  = loadsheet_data.get('Flight Number', '')
                    try:
                        flt_num_rej = str(int(flt_num_rej_raw)).zfill(4)
                    except (ValueError, TypeError):
                        flt_num_rej = flt_num_rej_raw
                    now_utc_rej  = sim_now()
                    hdr_date_rej = now_utc_rej.strftime('%d%b%y').upper()
                    hdr_time_rej = now_utc_rej.strftime('%H%M') + 'Z'
                    header_line_rej = f".{registration_rej} {orig_icao_rej} {icao_airline_rej}{flt_num_rej}".ljust(26) + f"{hdr_date_rej} {hdr_time_rej}"
                    file.write(f"{header_line_rej}\n")
                    file.write("**** THIS TPS DOES NOT SATISFY THE ****\n")
                    file.write("*** REQUIREMENTS OF A LOAD CLOSEOUT ***\n\n")
                    file.write("*** NOTIFICATION MESSAGE ***\n")
                    file.write("TAKEOFF DATA REJECTED BY FMC, ACTUAL FUEL\n")
                    file.write("ONBOARD DIFFERS FROM PLANNED AND EXCEEDS\n")
                    file.write("TOLERANCES. REQUEST TAKEOFF DATA WHEN\n")
                    file.write("FUELING IS COMPLETE\n")
                    file.write("AUTOMATED FLT OPS MESSAGE\n\n")
                print(f"FUEL VARIANCE EXCEEDS 2000 LBS")
                return TpsOutput(takeoff_file, valid=False, reason='Actual fuel exceeds planned fuel tolerance')
        except (ValueError, TypeError) as e:
            print(f"[DEBUG] Fuel variance check skipped: {e}")

    with open(takeoff_file, 'w') as file:
        flt_num      = loadsheet_data.get('Flight Number', '')
        orig_iata    = uplink_data.get('origin_iata', '')
        dest_iata    = uplink_data.get('dest_iata', '')
        orig_icao    = uplink_data.get('origin_icao', '')
        registration = uplink_data.get('registration', 'XXXXX')
        icao_airline = uplink_data.get('icao_airline', '')

        try:
            flt_num_display = str(int(flt_num)).zfill(4)
        except (ValueError, TypeError):
            flt_num_display = flt_num

        now_utc   = sim_now()
        hdr_date  = now_utc.strftime('%d%b%y').upper()
        hdr_time  = now_utc.strftime('%H%M') + 'Z'
        header_line = f".{registration} {orig_icao} {icao_airline}{flt_num_display}".ljust(26) + f"{hdr_date} {hdr_time}"
        file.write(f"{header_line}\n")

        file.write(f"FLT {flt_num_display} {orig_iata}-{dest_iata}\n")
        file.write("\n")
        file.write("**** THIS TPS DOES NOT SATISFY THE ****\n")
        file.write("*** REQUIREMENTS OF A LOAD CLOSEOUT ***\n\n")

        tow      = loadsheet_data.get('TOW', 0)
        max_tow  = loadsheet_data.get('MAX TOW', 0)
        zfw      = loadsheet_data.get('ZFW', 0)
        max_zfw  = loadsheet_data.get('MAX ZFW', 0)
        ldw      = loadsheet_data.get('LDW', 0)
        max_ldw  = loadsheet_data.get('MAX LDW', 0)

        tow_avail = max_tow - tow
        zfw_avail = max_zfw - zfw
        ldw_avail = max_ldw - ldw
        tow_margin = tow_avail - allowance(structural_mtow)
        zfw_margin = zfw_avail - 1000
        ldw_margin = ldw_avail - 1000

        print(f"\n=== WEIGHT MARGINS DEBUG ===")
        print(f"TOW Available: {tow_avail} lbs (need {allowance(structural_mtow)} margin)")
        print(f"ZFW Available: {zfw_avail} lbs (need 1000 margin)")
        print(f"LDW Available: {ldw_avail} lbs (need 1000 margin)")
        print(f"TOW Margin: {tow_margin}")
        print(f"ZFW Margin: {zfw_margin}")
        print(f"LDW Margin: {ldw_margin}")
        print(f"===========================")

        weight_restricted = False
        limiting_restriction = ""
        _max_tow_perf = float(runway.get('max_weight') or 0) * 1000
        _max_tow_struct = loadsheet_data.get('MAX TOW STRUCT', 0)
        _mtow_perf_margin = _max_tow_perf - tow - allowance(structural_mtow) if _max_tow_perf > 0 else 9999
        _zfw_struct_margin = loadsheet_data.get('MAX ZFW', 0) - zfw - 1000
        _ldw_struct_margin = loadsheet_data.get('MAX LDW', 0) - ldw - 1000
        _tow_struct_margin = _max_tow_struct - tow - allowance(structural_mtow) if _max_tow_struct > 0 else 9999
        print(f"[RESTRICTION] perf_mtow={_max_tow_perf} tow={tow} perf_margin={_mtow_perf_margin}")
        print(f"[RESTRICTION] struct_tow_margin={_tow_struct_margin} zfw_margin={_zfw_struct_margin} ldw_margin={_ldw_struct_margin}")
        if _mtow_perf_margin < 0:
            weight_restricted = True
            limiting_restriction = 'MTOW-' + (_limit_suffix(runway.get('limit_code')) or 'T')
        else:
            struct_margins = {"TOW": _tow_struct_margin, "ZFW": _zfw_struct_margin, "LDW": _ldw_struct_margin}
            worst = min(struct_margins, key=struct_margins.get)
            if struct_margins[worst] < 0:
                weight_restricted = True
                limiting_restriction = worst

        if weight_restricted:
            file.write(_restriction_banner(limiting_restriction))

        sta      = uplink_data.get('origin_iata', 'XXXX')
        _flt_raw = uplink_data.get('flight_number') or loadsheet_data.get('Flight Number', 'ERR')
        try:
            flt_dte = str(int(_flt_raw)).zfill(4)
        except (ValueError, TypeError):
            flt_dte = _flt_raw
        airpl    = loadsheet_data.get('Ship Number', 'ERR')
        dte_time = loadsheet_data.get('Time Generated', 'ERR')
        surface  = uplink_data.get('surface', 'dry').upper()
        temp     = uplink_data.get('temp', 'XX')
        alt      = valid_runways[0].get('elevation', 0) if valid_runways else 0

        try:
            qnh = float(uplink_data.get('qnh', 29.92))
        except (ValueError, TypeError):
            qnh = 29.92
        pressure_alt = int(alt + (29.92 - qnh) * 1000)

        date_str   = sim_now().strftime("%d")
        time_parts = dte_time.replace(' UTC', '').replace(':', '')

        if icaocode in A32F_TYPES:
            file.write(format_airbus_station_header(sta, str(pressure_alt),
                f'{flt_dte}/{date_str}', str(airpl), f'{date_str}/{time_parts}Z') + '\n\n')
        else:
            file.write(f"STA  PRESALT  FLT/DTE  AIRPL  DTE/TIME\n")
            file.write(f"{sta:<4} {pressure_alt:<8} {flt_dte}/{date_str:<2}  {airpl:<5} {date_str}/{time_parts}Z\n\n")

        weight = loadsheet_data["ATOW"]

        ac_name    = uplink_data.get("AC_name", "")
        engine_name = uplink_data.get("engine", "")
        is_sfp = (icaocode == "B738") and ("SFP" in ac_name.upper() or "SFP" in engine_name.upper())
        sfp_bump = False

        speed_other_data = None
        n1_pack_on = "XXX"; n1_pack_off = "XXX"
        reduced_n1 = "XXX"; reduced_n1_pack_off = "XXX"
        epr_max = "XXX"; epr_takeoff = "XXX"
        thrust_rating = 26; thrust_label = "26K"
        reduced_n1_valid = False

        if valid_runways:
            try: alt_val = float(valid_runways[0].get('elevation', 0))
            except Exception: alt_val = 0

        is_737_ng    = icaocode in ['B736', 'B737', 'B738', 'B739']
        is_737_max   = icaocode == 'B38M'
        is_boeing_737 = is_737_ng or is_737_max
        is_md83       = icaocode in {'MD80', 'MD81', 'MD82', 'MD83', 'MD88'}
        AIRBUS_TYPES  = {'A318', 'A319', 'A320', 'A20N', 'A321', 'A21N',
                          'A332', 'A333', 'A339', 'A346'}
        is_airbus     = icaocode in AIRBUS_TYPES
        is_75_76      = icaocode in {'B752', 'B75F', 'B752F', 'B753', 'B753F',
                                     'B762', 'B762F', 'B76F', 'B763', 'B763F',
                                     'B764', 'B764F'}
        is_md11       = icaocode == 'MD11'
        engine_designation = uplink_data.get('engine_designation') or uplink_data.get('engine', '')
        if icaocode == 'A339':
            engine_designation = 'TRENT7000-72'  # Explicit A339 model, including custom A333 profiles.
        _engine_family, _thr_param = engine_family(engine_designation)
        ERJ_TYPES     = {'E135', 'E140', 'E145', 'E45X'}
        is_erj        = icaocode in ERJ_TYPES

        if alt_val <= 8000:   pack_off_adj = 0.8
        elif alt_val <= 9000: pack_off_adj = 0.9
        else:                 pack_off_adj = 1.0

        rwy = valid_runways[0] if valid_runways else {}
        derate_label = rwy.get('thr', '').upper().strip()

        if is_sfp:
            sfp_bump = derate_label in ('TO-B', 'BUMP')

        THRUST_TABLE = {
            "B736": {"D-TO": 22, "D-TO1": 20, "D-TO2": 18},
            "B737": {"D-TO": 24, "D-TO1": 22, "D-TO2": 20},
            "B738": {"D-TO": 26, "D-TO1": 24, "D-TO2": 22},
            "B739": {"D-TO": 27, "D-TO1": 25, "D-TO2": 23},
            "B38M": {"TO": 26, "TO1": 24, "TO2": 22},
        }

        if is_boeing_737 and icaocode in THRUST_TABLE:
            key = derate_label.replace("D-", "") if is_737_max else derate_label
            effective_thrust = THRUST_TABLE[icaocode].get(key) or list(THRUST_TABLE[icaocode].values())[0]
            if sfp_bump:
                effective_thrust = 27; thrust_label = "27K BUMP"
            elif is_737_max:
                thrust_label = key if key in ["TO", "TO1", "TO2"] else "TO"
            else:
                thrust_label = f"{effective_thrust}K"
        else:
            effective_thrust = None; thrust_label = "N/A"

        if is_md83:
            epr_max_data = get_speed_other(icaocode, oat=temp, altitude=alt_val)
            if epr_max_data and 'epr' in epr_max_data:
                epr_max = epr_max_data['epr']
            flex_temp = rwy.get('flex')
            if flex_temp and str(flex_temp).strip() not in ['', 'XX', 'XXX']:
                try:
                    ft_int = int(flex_temp)
                    etd = get_speed_other(icaocode, oat=temp, altitude=alt_val, assumed_temp=ft_int)
                    epr_takeoff = etd['epr'] if etd and 'epr' in etd else epr_max
                except Exception: epr_takeoff = epr_max
            else:
                epr_takeoff = epr_max
            speed_other_data = get_speed_other(icaocode, weight=weight)

        elif is_boeing_737:
            speed_other_data = get_speed_other(icaocode, oat=temp, altitude=alt_val, weight=weight,
                                               thrust_rating=effective_thrust if effective_thrust else 26)
            n1_pack_on  = speed_other_data.get('n1', 'XXX') if speed_other_data else "XXX"
            n1_pack_off = speed_other_data.get('n1_pack_off', 'XXX') if speed_other_data else "XXX"
            flex_temp = rwy.get('flex')
            if sfp_bump:
                reduced_n1 = n1_pack_on; reduced_n1_pack_off = n1_pack_off; reduced_n1_valid = False
            elif flex_temp and str(flex_temp).strip() not in ['', 'XX', 'XXX']:
                try:
                    ft_int = int(flex_temp)
                    rnd = get_reduced_thrust_n1(icaocode, effective_thrust, ft_int, alt_val, oat=temp)
                    if rnd and 'n1' in rnd:
                        reduced_n1 = rnd['n1']
                        reduced_n1_pack_off = rnd['n1_pack_off']
                        reduced_n1_valid = True
                    else:
                        reduced_n1 = n1_pack_on; reduced_n1_pack_off = n1_pack_off
                except Exception: reduced_n1 = n1_pack_on; reduced_n1_pack_off = n1_pack_off
        else:
            speed_other_data = get_speed_other(icaocode, weight=weight)

        if is_boeing_737:
            engine_display = f"{engine_name} {thrust_label}"
        elif is_md83:
            engine_display = engine_name
        else:
            engine_display = engine_name

        line = f"*** {engine_display} {surface} ***"
        file.write(f"{line.center(40)}\n\n")

        tow_lbs = loadsheet_data.get('TOW', 0)
        zfw_lbs = loadsheet_data.get('ZFW', 0)
        fob_lbs = loadsheet_data.get('FOB', 0)
        taxi_fuel_value = uplink_data.get('taxi_fuel', 0)
        tow_t  = round(tow_lbs / 1000.0, 1)
        zfw_t  = round(zfw_lbs / 1000.0, 1)
        atow_t = round(loadsheet_data['ATOW'] / 1000.0, 1)
        rls_fuel_lbs   = uplink_data.get('block_fuel', fob_lbs + taxi_fuel_value)
        takeoff_fuel_t = round(rls_fuel_lbs / 1000.0, 1)
        taxi_fuel_t    = round(taxi_fuel_value / 1000.0, 1)

        _max_ldw_lbs  = loadsheet_data.get('MAX LDW', 0)
        _enroute_burn = loadsheet_data.get('Enroute Burn', 0)
        _ldg_fuel_lbs = fob_lbs - taxi_fuel_value - _enroute_burn
        _plw_lbs      = zfw_lbs + max(_ldg_fuel_lbs, 0)
        _ldw_buffer   = _max_ldw_lbs - _plw_lbs
        _landing_limited = runway.get('limit_code') == 'L'
        if _landing_limited:
            _struct_lbs_full = float(loadsheet_data.get('MAX TOW STRUCT', 0))
            _mtow_l_lbs = _max_ldw_lbs + _enroute_burn
            _atow_lbs_capped = min(loadsheet_data['ATOW'], _mtow_l_lbs)
            atow_t = round(_atow_lbs_capped / 1000.0, 1)
            print(f"[MTOW-L] Landing limited: PLW={_plw_lbs} MLW={_max_ldw_lbs} buffer={_ldw_buffer} -> ATOW capped to {atow_t}")

        if valid_runways:
            _rwy0 = valid_runways[0]
            _mtow_pre = float(_rwy0.get('max_weight', 0))
            if _mtow_pre > 0 and _mtow_pre < atow_t:
                print(f"[ATOW] MTOW {_mtow_pre} < ATOW {atow_t} -> clamping ATOW to {_mtow_pre}")
                atow_t = _mtow_pre

        if icaocode in A32F_TYPES:
            zfw_cg = loadsheet_data.get('ZFW CG')
            zfw_cg_text = f'{float(zfw_cg):.1f}' if zfw_cg is not None else 'XX.X'
            file.write(format_airbus_weight_block(temp+'C', f'{tow_t:.1f}',
                f'{atow_t:.1f}', f'{zfw_t:.1f}', f'{takeoff_fuel_t:.1f}P',
                f'{taxi_fuel_t:.1f}', zfw_cg_text,
                flex_available=not maximum_thrust) + '\n\n')
        else:
            file.write(f"   TEMP    PTOW    ATOW    ZFW     FUEL\n")
            file.write(f"   {temp+'C':<8}{tow_t:<8.1f}{atow_t:<8.1f}{zfw_t:<8.1f}{takeoff_fuel_t:.1f}P\n\n")
            file.write(f" TXI FUEL\n")
            file.write(f"{str(taxi_fuel_t).center(len(' TXI FUEL'))}\n\n")
        file.write("*********** THRUST / V-SPEED **********\n")
        if anti_ice_on:
            file.write("  *****************\n")
            file.write("   * ANTI-ICE ON *\n")
            file.write("  *****************\n")
        file.write("\n")

        if is_md83:
            # Preserve the operator's unusual MAX/RSV terminology.  MAX is
            # normal takeoff rating; RSV is the reserve-rated value.  Pack-off
            # correction is printed separately for both ratings.
            try:
                max_on = float(epr_max)
                max_off = max_on + 0.02
                rsv_on = max_on + 0.02
                rsv_off = rsv_on + 0.02
                file.write("             MAX EPR  RSV EPR\n")
                file.write(f"      A/C ON    {max_on:.2f}     {rsv_on:.2f}\n")
                file.write(f"      A/C OFF   {max_off:.2f}     {rsv_off:.2f}\n\n")
            except (TypeError, ValueError):
                file.write("             MAX EPR  RSV EPR\n")
                file.write("      A/C ON     XXX      XXX\n")
                file.write("      A/C OFF    XXX      XXX\n\n")
            if speed_other_data and isinstance(speed_other_data.get('speed'), dict):
                vsr_val = speed_other_data['speed'].get('VsR', 'XXX')
                vmm_val = speed_other_data['speed'].get('VMM', 'XXX')
                file.write("      TOW CG        O/RET       MM\n")
                file.write(f"       {cg_display:<13}{str(vsr_val):<10}{vmm_val}\n\n")
            else:
                file.write("      TOW CG        O/RET       MM\n")
                file.write(f"       {cg_display:<13}{'XXX':<10}XXX\n\n")

        elif (icaocode == 'A339' or (icaocode in A32F_TYPES and speed_other_data
                                    and isinstance(speed_other_data.get('speed'), dict))):
            if _thr_param:
                _max_thr = get_tps_thrust(icaocode, engine_designation, temp, alt_val,
                                              anti_ice='engine' if anti_ice_on else None)
                _dec = 2 if _thr_param == 'EPR' else 1
                _max_value = f"{_max_thr['value']:.{_dec}f}" if _max_thr else "XXX"
                _max_apu = get_tps_thrust(icaocode, engine_designation, temp, alt_val,
                    anti_ice='engine' if anti_ice_on else None, apu_on=True)
                _max_apu_value = f"{_max_apu['value']:.{_dec}f}" if _max_apu else 'XXX'
            else:
                _max_value = _max_apu_value = 'XXX'
            auxiliary = (speed_other_data or {}).get('speed', {})
            auxiliary = auxiliary if isinstance(auxiliary, dict) else {}
            f_val  = auxiliary.get('F', 'XXX')
            s_val  = auxiliary.get('S', 'XXX')
            gd_val = auxiliary.get('GRN DOT', 'XXX')
            file.write(format_acars_max_thrust_block(_thr_param or '', cg_display,
                (trim_data or {}).get('trim', 'X.X'), _max_value, _max_apu_value,
                f_val, s_val, gd_val) + '\n\n')

        elif (is_75_76 or is_md11) and _thr_param:
            _max_on = get_tps_thrust(icaocode, engine_designation, temp, alt_val,
                                         anti_ice='engine' if anti_ice_on else None)
            _max_off = get_tps_thrust(icaocode, engine_designation, temp, alt_val,
                                          packs_off=True,
                                          anti_ice='engine' if anti_ice_on else None)
            _dec = 2 if _thr_param == 'EPR' else 1
            _fmt_thr = lambda result: f"{result['value']:.{_dec}f}" if result else "XXX"
            if trim_data:
                file.write(f"         *MAX* {_thr_param}    TOW CG  STAB\n")
                file.write(f"      A/C ON  {_fmt_thr(_max_on):<7}  {cg_display:<6}  {trim_data.get('trim','X.X')}\n")
            else:
                file.write(f"         *MAX* {_thr_param}    TOW CG\n")
                file.write(f"      A/C ON  {_fmt_thr(_max_on):<7}  {cg_display}\n")
            file.write(f"      A/C OFF {_fmt_thr(_max_off)}\n\n")

        elif is_boeing_737:
            if trim_data:
                file.write(f"*MAX*    N1      TOW CG    STAB\n")
                file.write(f"BLD ON   {n1_pack_on:<6}   {cg_display:<6}  {trim_data.get('trim','X.X')}\n")
                file.write(f"BLD OFF  {n1_pack_off}\n\n")
            else:
                file.write(f"*MAX*    N1      TOW CG\n")
                file.write(f"BLD ON   {n1_pack_on:<6}   {cg_display}\n")
                file.write(f"BLD OFF  {n1_pack_off}\n\n")

        elif not is_erj and speed_other_data and 'name' in speed_other_data and 'speed' in speed_other_data:
            if trim_data:
                file.write(f"      {speed_other_data['name']} {speed_other_data['speed']}   TOW CG  {cg_display}   STAB {trim_data.get('trim','X.X')}\n\n")
            else:
                file.write(f"      {speed_other_data['name']} {speed_other_data['speed']}   TOW CG  {cg_display}\n")

        SPECIAL_AIRPORTS = {"SNA", "SJO", "EGE", "JAC", "GUC", "DRO",
                            "JNU", "WRG", "PSG", "TGU", "SXM", "STT", "EYW", "ASE"}
        is_airbus = icaocode.upper() in AIRBUS_TYPES
        flap_label = "CONF" if is_airbus else "FLAP"
        ac_label   = "APU" if is_airbus else ("" if is_erj else "A/C")

        def _fmt_flap(f):
            try:
                n = int(float(str(f).strip()))
                return f"{n:02d}" if 0 < n < 10 else str(n)
            except Exception:
                return str(f)

        if valid_runways:
            _rwy0  = valid_runways[0]
            HD_val = 0
            try: HD_val = float(_rwy0.get('HD', '0'))
            except Exception: pass
            if abs(HD_val) >= 5 and not tlr_scenario_active:
                hd_text = (f"   ***** {int(round(HD_val))} KT HEADWIND APPLIED *****"
                           if HD_val > 0 else
                           f"   ***** {abs(int(round(HD_val)))} KT TAILWIND APPLIED *****")
                file.write(f"{hd_text}\n\n")

            if is_md83:
                thr_column_label = "EPR"
            elif is_boeing_737:
                thr_column_label = "N1"
            elif (is_airbus or is_75_76 or is_md11) and _thr_param:
                thr_column_label = _thr_param
            else:
                thr_column_label = "THR"

            if is_md83:
                file.write("RWY FLP A/C EPR  V1  VR  V2  EXT\n")
                file.write("AT      MTOW\n")
            elif is_erj:
                file.write(f"RWY  {flap_label}  V1   VR   V2  V215  VFS\n")
            elif icaocode in A32F_TYPES:
                file.write(format_acars_runway_header(thr_column_label) + '\n')
            else:
                file.write(f"RWY  {flap_label}  {ac_label}   {thr_column_label}   V1   VR   V2\n")

            sta_upper = uplink_data.get('origin_iata', '').upper()

            # Apply the shared 737 normal-flap selection after scenario/MTOW caps,
            # retaining the untouched source IMP status and preserving intersections.
            if str(uplink_data.get('icaocode', '')).upper() in ('B738', 'B38M'):
                _identity = ' '.join(str(v or '') for v in (
                    uplink_data.get('AC_name'), uplink_data.get('engine'),
                    uplink_data.get('engine_designation'), selected_runway.get('aircraft'),
                    selected_runway.get('engine'))).upper()
                try:
                    _normal_pa = (float(runway['elevation'])
                                  + (29.92 - float(uplink_data['qnh'])) * 1000.0)
                except (KeyError, TypeError, ValueError):
                    _normal_pa = None
                runway = select_b737_normal_flaps(
                    str(uplink_data.get('icaocode', '')).upper(),
                    'SFP' if 'SFP' in _identity else 'STANDARD', runway,
                    tow_for_interp, float(runway.get('max_weight') or 0) * 1000.0,
                    uplink_data.get('temp'), _normal_pa, runway.get('flex'),
                    slope_percent=runway.get('slope', runway.get('gradient', 0)),
                    headwind_kts=0 if tlr_scenario_active else runway.get('HD', 0),
                    surface=uplink_data.get('surface', ''),
                    max_thrust_override=(not reduced_n1_valid or
                        uplink_data.get('origin_iata', '').upper() in SPECIAL_AIRPORTS))
            valid_runways = [runway]
            for rwy in valid_runways:
                v1_str = str(safe_int_local(rwy.get('v1'))) if safe_int_local(rwy.get('v1')) > 0 else "XXX"
                vr_str = str(safe_int_local(rwy.get('vr'))) if safe_int_local(rwy.get('vr')) > 0 else "XXX"
                v2_str = str(safe_int_local(rwy.get('v2'))) if safe_int_local(rwy.get('v2')) > 0 else "XXX"

                mtow_val   = float(rwy.get('max_weight', 0))
                limit_code = {'CLB': 'T', 'OBS': 'T', 'PDR': 'T', 'F': 'T',
                              'AFM': 'S', 'FLD': 'X'}.get(
                    rwy.get('limit_code', '').upper(), rwy.get('limit_code', ''))

                try:
                    landing_limited = _landing_limited
                    if landing_limited:
                        _struct_lbs_full = float(loadsheet_data.get('MAX TOW STRUCT', 0))
                        mtow_l_t = min(_mtow_l_lbs / 1000.0, _struct_lbs_full / 1000.0, mtow_val)
                        mtow_val = round(mtow_l_t, 1)
                        limit_code = 'L'
                except Exception as _e:
                    print(f"[MTOW-L] runway block calc error: {_e}")
                    landing_limited = False

                at_raw = rwy.get('flex', '')
                at_override_occurred = False
                try:
                    at_numeric = float(at_raw)
                    if at_numeric < (float(temp) + 5) or at_numeric > 99:
                        at_numeric = None
                except Exception: at_numeric = None

                if is_md83:
                    if sta_upper in SPECIAL_AIRPORTS:        at_display = "MAX-SPCL"; at_override_occurred = True
                    elif at_numeric is None:                 at_display = "MAX-TEMP"; at_override_occurred = True
                    elif epr_takeoff == "XXX" or epr_takeoff == epr_max:
                                                             at_display = "MAX-WT";   at_override_occurred = True
                    else:                                    at_display = f"{int(at_numeric)}C"
                elif is_boeing_737:
                    if sta_upper in SPECIAL_AIRPORTS:        at_display = "MAX-SPCL"; at_override_occurred = True
                    elif not reduced_n1_valid:               at_display = "MAX-WT";   at_override_occurred = True
                    elif at_numeric is None:                 at_display = "MAX-TEMP"; at_override_occurred = True
                    else:                                    at_display = f"{int(at_numeric)}C"
                elif is_airbus:
                    if rwy.get('_source_improved'):          at_display = "MAX-IMP";  at_override_occurred = True
                    elif maximum_thrust:                    at_display = "MAX-WT";   at_override_occurred = True
                    elif sta_upper in SPECIAL_AIRPORTS:      at_display = "MAX-SPCL"; at_override_occurred = True
                    elif at_numeric is None:                 at_display = "MAX-TEMP"; at_override_occurred = True
                    else:                                    at_display = f"{int(at_numeric)}C"
                else:
                    if sta_upper in SPECIAL_AIRPORTS:        at_display = "MAX-SPCL"; at_override_occurred = True
                    elif at_numeric is None:                 at_display = "MAX-TEMP"; at_override_occurred = True
                    else:                                    at_display = f"{int(at_numeric)}C"

                bleed = rwy.get('bleed', 'ON')
                apu_status = ('OFF' if bleed.upper() == 'ON' else 'ON') if is_airbus else bleed
                if is_airbus and rwy.get('_source_improved'):
                    apu_status = 'ON'

                if is_md83:
                    thr_display = (f"{epr_max:.2f}" if isinstance(epr_max, (int, float)) else str(epr_max)) if at_override_occurred else \
                                  (f"{epr_takeoff:.2f}" if isinstance(epr_takeoff, (int, float)) else str(epr_takeoff))
                elif is_boeing_737:
                    thr_display = str(n1_pack_on) if at_override_occurred else str(reduced_n1)
                elif (is_airbus or is_75_76 or is_md11) and _thr_param:
                    _assumed = None if at_override_occurred else int(at_numeric)
                    _result = get_tps_thrust(
                        icaocode, engine_designation, temp, alt_val,
                        assumed_temp=_assumed,
                        packs_off=(str(bleed).upper() == 'OFF'),
                        anti_ice='engine' if anti_ice_on else None,
                        derate=derate_from_thrust_setting(rwy.get('thr', '')),
                    )
                    _dec = 2 if _thr_param == 'EPR' else 1
                    thr_display = f"{_result['value']:.{_dec}f}" if _result else "XXX"
                elif is_airbus:
                    thr_display = "TOGA" if (at_override_occurred or at_display.startswith("MAX")) else "FLEX"
                elif is_erj:
                    _ERJ_THR_MAP = {
                        'TO':       'TO1',
                        'ATO':      'TO1',
                        'ALT TO-1': 'ATO',
                        'ALT TO1':  'ATO',
                        'ALT TO':   'ATO',
                        'TO-1':     'TO1',
                        'TO1':      'TO1',
                        'TO-2':     'TO2',
                        'TO2':      'TO2',
                    }
                    _raw_thr = str(rwy.get('thr', '')).upper().strip()
                    thr_display = _ERJ_THR_MAP.get(_raw_thr, _raw_thr or 'TO1')
                else:
                    thr_display = rwy.get('thr', '') if rwy.get('thr', '') else "TOGA"

                if is_erj:
                    try:
                        v215_str = str(int(v2_str) + 15)
                    except (ValueError, TypeError):
                        v215_str = "XXX"
                    _vfs_data = get_speed_other(icaocode, weight=float(loadsheet_data['ATOW']))
                    vfs_str = str(_vfs_data['speed']) if _vfs_data and 'speed' in _vfs_data else "XXX"
                    mtow_str = f"{mtow_val:.1f}{limit_code}"
                    file.write(f"{rwy['id']:<4} {_fmt_flap(rwy.get('flaps','')):<5} {v1_str:<4} {vr_str:<4} {v2_str:<4} {v215_str:<5} {vfs_str}\n")
                    file.write(f"     {thr_column_label:<8} MTOW\n")
                    file.write(f"     {thr_display:<8} {mtow_str}\n")
                elif is_md83:
                    try:
                        ext_str = str(int(float(rwy.get('ext', rwy.get('v_other', int(v2_str) + 10)))))
                    except (TypeError, ValueError):
                        ext_str = "XXX"
                    file.write(
                        f"{str(rwy['id']):<3} {_fmt_flap(rwy.get('flaps','')):<3} "
                        f"{str(bleed).upper():<3} {thr_display:<4} {v1_str:<3} {vr_str:<3} "
                        f"{v2_str:<3} {ext_str}\n")
                    file.write(f"{at_display:<7} {mtow_val:.1f}{limit_code}\n\n")
                elif icaocode in A32F_TYPES:
                    file.write(format_acars_runway_rows(str(rwy['id']), _fmt_flap(rwy.get('flaps','')),
                        apu_status, thr_display, v1_str, vr_str, v2_str, at_display,
                        f'{mtow_val:.1f}{limit_code}') + '\n')
                else:
                    file.write(f"{rwy['id']:<4} {_fmt_flap(rwy.get('flaps','')):<5} {apu_status:<4} {thr_display:<6}{v1_str:<4} {vr_str:<4} {v2_str:<4}\n")
                    file.write(f"     AT       MTOW\n")
                    file.write(f"     {at_display:<8} {mtow_val:.1f}{limit_code}\n")
        origin_icao = uplink_data.get('origin_icao', 'XXXX')
        max_elevation = max((r.get('elevation', 0) for r in valid_runways), default=0)
        airport_altitudes = get_airport_specific_altitudes(origin_icao, max_elevation)

        if airport_altitudes and airport_altitudes.get('EFP'):
            efp_text = airport_altitudes['EFP']
            if efp_text.strip():
                file.write("\n")
                file.write("************ AIRPORT NOTES ************\n")
                for line in textwrap.fill(efp_text, width=34).splitlines():
                    file.write(f" {line}\n")

        if valid_runways and not is_ejet:
            import re as _re
            _rwy0        = valid_runways[0]
            _rwy_base_id = _rwy0.get('id', '')
            _rwy_base    = _re.sub(r'[XYZ]$', '', _rwy_base_id)
            _full_tora   = float(_rwy0.get('_full_tora_ft', _rwy0.get('length', 0)))
            _dist_reject = int(_rwy0.get('distance_reject', 0))
            _index_data  = load_runway_index()
            _groups      = get_intersection_groups(
                origin_icao, _rwy_base, _full_tora, _dist_reject, _index_data
            )
            if _groups:
                if airport_altitudes and airport_altitudes.get('EFP', '').strip():
                    file.write(" .\n")
                else:
                    file.write("\n")
                    file.write("************ AIRPORT NOTES ************\n")
                file.write(f" RWY {_rwy_base} INTXN TAKEOFFS...\n \n")
                for g in _groups:
                    txwy_str = '/'.join(g['taxiways'])
                    file.write(f"         {g['id']} FROM TXWY {txwy_str}.\n")
                file.write("\n")

        if valid_runways:
            struct_wt = safe_weight(loadsheet_data.get('MAX TOW STRUCT', 0))
            if anti_ice_on:
                SEP     = "--------------------------------------\n"
                DIV     = "  - - - - - - - - - - - - - - - - - - \n"
                RWY_COL = 5
                ROW_PAD = " "
            else:
                SEP     = "---------------------------\n"
                DIV     = "  - - - - - - - - - - - - -\n"
                RWY_COL = 4
                ROW_PAD = ""

            FULL_SEP     = "--------------------------------------\n"
            TEMP_PENALTY = 0.3
            APU_ON_BOOST = 0.022
            try:
                oat_base = int(float(temp))
            except Exception:
                oat_base = 15
            try:
                oat_val = int(float(temp))
            except Exception:
                oat_val = 99

            try:
                struct_lbs = float(loadsheet_data.get('MAX TOW STRUCT', 0))
                ai_val = round(struct_lbs * 0.003 / 1000, 1)
            except Exception:
                ai_val = 0.0
            ai_fmt = f"{ai_val:.1f}".lstrip('0') or '.0'

            file.write("****** AIRPORT ANALYSIS DATA **********\n\n")
            file.write(f"   STRUCT WT LIMIT {struct_wt:.1f}\n\n")

            for rwy in valid_runways:
                rwy_id   = rwy['id']
                flap_str = _fmt_flap(rwy.get('flaps', ''))

                rwy_mtow_val   = float(rwy.get('max_weight', 0))
                rwy_limit_code = {'CLB': 'T', 'OBS': 'T', 'PDR': 'T', 'F': 'T',
                                  'AFM': 'S', 'FLD': 'X'}.get(
                    rwy.get('limit_code', '').upper(), rwy.get('limit_code', ''))
                try:
                    if _landing_limited:
                        _struct_lbs_full = float(loadsheet_data.get('MAX TOW STRUCT', 0))
                        mtow_l_t = min(_mtow_l_lbs / 1000.0, _struct_lbs_full / 1000.0, rwy_mtow_val)
                        rwy_mtow_val = round(mtow_l_t, 1)
                except Exception:
                    pass

                h1 = f"{'':4} {'':3} {'CLIMB':>6}  {'TEMP':>4}  RWY{ROW_PAD}"
                h2 = f"{flap_label:<4} {ac_label:<3} {'LIMIT':>6}  {'C':>4}  {rwy_id}{ROW_PAD}"
                if icaocode in A32F_TYPES:
                    file.write(format_analysis_header([rwy_id]) + '\n')
                else:
                    file.write(h1 + "\n")
                    file.write(h2 + "\n")
                file.write(SEP)

                try:
                    mw = float(rwy_mtow_val)
                except Exception:
                    mw = 0.0

                for ac_state, boost in [('OFF', 0.0), ('ON', APU_ON_BOOST)]:
                    for t_off in [0, 2]:
                        oat_disp  = oat_base + t_off - 1
                        mw_adj    = round(min(max(0.0, mw * (1 + boost) - TEMP_PENALTY * t_off), struct_wt), 1)
                        climb_lim = round(min(mw_adj - 0.1 * t_off, struct_wt), 1)
                        flap_col  = f" {flap_str}" if t_off == 0 else "    "
                        if icaocode in A32F_TYPES:
                            conf_label = flap_str if ac_state == 'OFF' and t_off == 2 else ''
                            file.write(format_analysis_row(conf_label, ac_state,
                                climb_lim, oat_disp, [mw_adj]) + '\n')
                        else:
                            file.write(f"{flap_col:<4} {ac_state:<3} {climb_lim:>6.1f}  {oat_disp:>4}  {mw_adj:.1f}{ROW_PAD}\n")

                try:
                    mtow_lbs   = rwy_mtow_val * 1000.0
                    atow_lbs   = loadsheet_data['ATOW']
                    margin_lbs = max(0.0, mtow_lbs - atow_lbs)
                    wt_frac    = margin_lbs / mtow_lbs if mtow_lbs > 0 else 0.0
                    hw_lbs = 0 if wt_frac < 0.20 else int(round(mtow_lbs * 0.00224 * (wt_frac - 0.20) * 5 / 50.0)) * 50
                    tw_lbs = int(round(mtow_lbs * 0.00224 / 10.0)) * 10 * 2
                except Exception:
                    hw_lbs = 0
                    tw_lbs = 0

                if icaocode in A32F_TYPES:
                    file.write(f"{'HDWND ADD / KT':>20}{hw_lbs:>6}\n")
                    file.write(f"{'TLWND SUB / KT':>20}{tw_lbs:>6}\n")
                else:
                    file.write(f"      {'HDWND ADD / KT':<14}   {hw_lbs:>{RWY_COL}} \n")
                    file.write(f"      {'TLWND SUB / KT':<14}   {tw_lbs:>{RWY_COL}} \n")
                file.write(DIV)

                if airport_altitudes:
                    eo_acc_afl = airport_altitudes.get('eo_acc', '0')
                    try:
                        elev = float(rwy.get('elevation') or 0)
                        if elev <= 0:
                            elev = float(max_elevation)
                    except Exception:
                        elev = float(max_elevation)
                    eo_acc_msl = int(math.ceil((elev + float(eo_acc_afl)) / 10.0)) * 10
                    if icaocode in A32F_TYPES:
                        file.write(f"{'E/O ACCEL /AFL/ FT':>20}{int(eo_acc_afl):>6}\n")
                        file.write(f"{'/MSL/ FT':>20}{eo_acc_msl:>6}\n")
                    else:
                        file.write(f"  {'E/O ACCEL /AFL/ FT':<20} {int(eo_acc_afl):>{RWY_COL}} \n")
                        file.write(f"  {'          /MSL/ FT':<20} {eo_acc_msl:>{RWY_COL}} \n")
                file.write(SEP)

                length_val = int(rwy.get('length', 0))
                slope_str = ".0"
                try:
                    slope_val = rwy.get('slope', rwy.get('gradient', None))
                    if slope_val is not None and str(slope_val).strip() != "":
                        sf = float(slope_val)
                        if abs(sf) >= 0.05:
                            formatted = f"{sf:.1f}"
                            slope_str = formatted.replace('-0.', '-.').replace('0.', '.')
                except Exception: slope_str = "x.x"
                if icaocode in A32F_TYPES:
                    file.write(f"{'LENGTH - FT':>20}{length_val:>6}\n")
                    file.write(f"{'SLOPE - PCT':>20}{slope_str:>6}\n")
                else:
                    file.write(f"    {'LENGTH - FT':<18}{length_val:>{RWY_COL}} \n")
                    file.write(f"    {'SLOPE  - PCT':<18} {slope_str:>{RWY_COL}} \n")

                if oat_val <= 15:
                    file.write(FULL_SEP)
                    file.write(f"A/I ON SUB FROM    CLB {ai_fmt:>4}   RWY {ai_fmt:>4}\n")
                    file.write(FULL_SEP)
                else:
                    file.write(SEP)

    # The text file remains the ACARS message source; the companion PDF is the
    # intact, authoritative TPS artifact for release-package insertion.
    pdf_file = os.path.splitext(takeoff_file)[0] + '.pdf'
    with open(takeoff_file, encoding='utf-8') as source:
        receipt_pdf(source.read(), pdf_file, min_columns=40 if icaocode in A32F_TYPES else 56)
    print(f"Takeoff data generated: {takeoff_file} ({pdf_file})")
    return TpsOutput(takeoff_file)
