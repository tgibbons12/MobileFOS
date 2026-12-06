"""
write_tps_section.py  —  Unified takeoff performance sheet renderer
====================================================================
Produces the TPS (Takeoff Performance Sheet) block from a SimBrief
XML root.  Canonical source: replaces the inline
``write_takeoff_performance_string`` function that previously lived
inside both MASTERLOG.py and MASTERLOG_FOS.py.

Usage
-----
    from write_tps_section import write_takeoff_performance_string

The function signature accepts several optional keyword arguments
beyond the original MASTERLOG inline version:

    cg_percent        : float | None  — CG as % MAC; enables TOW CG /
                        STAB trim line in the thrust block (all fleets).
    fuel_change_lbs   : float | None  — Actual vs planned fuel delta
                        (lbs).  When |delta| > 2000 the function returns
                        a fuel-rejection message instead of TPS data.
    weight_restricted : bool          — When True, prepends a WEIGHT
                        RESTRICTED FLIGHT banner before the STA header.
    limiting_restriction : str        — Label for the banner
                        (e.g. "ZFW", "LDW", "MTOW-L").
    new_tps_warning   : bool          — Prepends a NEW TPS REQUIRED
                        advisory when True.
    tlr_scenario_active : bool        — Suppresses the headwind/tailwind
                        annotation line (TLR scenarios shift baseline).
    is_ejet           : bool          — When True, suppresses intersection
                        rows and intersection airport notes (E-jet ops
                        do not permit intersection takeoffs).
    flt_display       : str | None    — Flight number string for the FLT
                        preamble line (e.g. "0234 LAX-SFO").  When
                        provided, a FLT … line is written above the STA
                        block.

Notes
-----
* Uses ``LOG = logging.getLogger(__name__)`` — integrates with the
  host process's logging config automatically.
* Depends on: SPEEDOTHER, ENGINEFAILPROC, TRIMSETTING, runway_index.dat
  (same runtime requirements as before plus TRIMSETTING).
"""

from __future__ import annotations

from tps_layout import (format_airbus_tps_header, format_airbus_tps_row,
                        format_airbus_tps_message, format_airbus_max_thrust_block,
                        format_improved_row, format_airbus_weight_block,
                        A32F_TYPES, format_airbus_station_header)

import collections
import logging
import math
import math as _math
import re
import textwrap
import traceback
from datetime import datetime, timezone
from dispatch_tps_override import OverrideError, current_override, mark_applied, record_error, replace_runway

from SPEEDOTHER import (get_speed_other, get_reduced_thrust_n1, get_takeoff_thrust,
                        engine_family, derate_from_thrust_setting, match_b737_thrust_n1)
from thrust_fallback import get_tps_thrust
from notam_validity import notam_applies_at
from atis_runways import parse_atis_runways, runway_confirmed
from intersection_performance import estimate_intersection
from b737_speed_policy import lookup_b737_fppm_speeds
from a32f_speed_policy import (lookup_aom_speeds, resolve_aom_family,
                               use_aom_speeds)
from b737_thrust_policy import thrust_rating, sfp_eligible, bump_limit
from calm_wind_tlr import (atow_delta_lbs, interpolate_to_atow,
                           parse_calm_wind_tables)
from ENGINEFAILPROC import get_airport_specific_altitudes
from TRIMSETTING import get_trim_setting

LOG = logging.getLogger(__name__)

# Retained for future use; disabled by operator preference. Each runway keeps
# its source flap/performance instead of requiring a primary-flap match.
ENFORCE_AIRBUS_PRIMARY_FLAP = False

# ---------------------------------------------------------------------------
# Takeoff performance — wind adjustment coefficients
# ---------------------------------------------------------------------------
_HDWND_BASE_RATE = 0.00287   # lbs-per-lbs-MTOW per knot of headwind
_TLWND_BASE_RATE = 0.00671   # lbs-per-lbs-MTOW per knot of tailwind
_AI_SUB_RATE     = 0.0015    # anti-ice climb penalty (fraction of TOW per 1000 lbs)

# ---------------------------------------------------------------------------
# Intersection grouping — mirrors MASTERLOG.py exactly
# ---------------------------------------------------------------------------
import os

_runway_index_cache = None


def load_runway_index():
    """Load runway_index.dat from script directory. Cached after first load."""
    global _runway_index_cache
    if _runway_index_cache is not None:
        return _runway_index_cache
    dat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runway_index.dat')
    index = {}
    if not os.path.exists(dat_path):
        _runway_index_cache = index
        return index
    with open(dat_path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            parts = line.split(';')
            if len(parts) < 3:
                continue
            icao    = parts[0].upper()
            rwy_raw = parts[1].upper()
            try:
                tora_m = float(parts[2])
            except ValueError:
                continue
            tora_ft = tora_m * 3.28084
            if '_' in rwy_raw:
                rwy_base, taxiway = rwy_raw.split('_', 1)
            else:
                continue
            key = (icao, rwy_base)
            index.setdefault(key, []).append({'taxiway': taxiway, 'tora_ft': tora_ft})
    _runway_index_cache = index
    return index


# ---------------------------------------------------------------------------
# Takeoff Analysis Advisories
# ---------------------------------------------------------------------------
# A TAA is a published, airport-specific advisory — most airports do not have
# one, so this table is deliberately sparse and a station with no entry gets
# no TAA block. Add entries as:
#
#   'KJFK': {'number': '18-071',
#            'lines': ['RW 13L/31R - UNGROOVED',
#                      'RWY 13L/31R - DATA BASED ON',
#                      '               SMOOTH RUNWAY']},
#
# An optional taa_index.dat in the script directory is merged over this table
# at load time, one advisory per line:  ICAO;NUMBER;LINE|LINE|LINE
AIRPORT_TAA = {}

# Rendering is off by default — the table and loader stay live so advisories
# can be populated now and switched on later. Set True to print the block.
SHOW_TAA = False

_taa_cache = None


def load_taa_index():
    """AIRPORT_TAA overlaid with taa_index.dat when that file exists."""
    global _taa_cache
    if _taa_cache is not None:
        return _taa_cache
    index = dict(AIRPORT_TAA)
    dat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'taa_index.dat')
    if os.path.exists(dat_path):
        try:
            with open(dat_path, 'r') as f:
                for line in f:
                    line = line.strip()
                    if not line or line.startswith('#'):
                        continue
                    parts = line.split(';')
                    if len(parts) < 2:
                        continue
                    icao = parts[0].strip().upper()
                    index[icao] = {
                        'number': parts[1].strip(),
                        'lines': [seg.strip() for seg in parts[2].split('|')]
                                 if len(parts) > 2 and parts[2].strip() else [],
                    }
        except Exception as e:
            LOG.debug(f"[TAA] index load failed: {e}")
    _taa_cache = index
    return index


_full_runway_cache = None


def load_full_runway_index():
    """
    Whole-runway geometry from runway_index.dat (the rows WITHOUT a taxiway
    suffix, which load_runway_index skips).

    Returns {ICAO: {RWY: {'tora_ft', 'elev', 'slope'}}} — used to fill the
    takeoff analysis out to five runways when the SimBrief TLR only analysed
    one or two.
    """
    global _full_runway_cache
    if _full_runway_cache is not None:
        return _full_runway_cache
    dat_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'runway_index.dat')
    index = {}
    if not os.path.exists(dat_path):
        _full_runway_cache = index
        return index
    with open(dat_path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith('#') or line.startswith('ICAO;'):
                continue
            parts = line.split(';')
            if len(parts) < 3:
                continue
            rwy_raw = parts[1].upper()
            if '_' in rwy_raw:          # intersection row — handled elsewhere
                continue
            try:
                tora_ft = float(parts[2]) * 3.28084
            except ValueError:
                continue
            def _f(idx, default=0.0):
                try:
                    return float(parts[idx])
                except (ValueError, IndexError):
                    return default
            index.setdefault(parts[0].upper(), {})[rwy_raw] = {
                'tora_ft': tora_ft,
                'elev':    _f(6),
                'slope':   _f(7),
            }
    _full_runway_cache = index
    return index


def get_intersection_groups(icao, rwy_id, full_tora_ft, distance_reject_ft, index_data):
    """
    Return up to 3 intersection groups (X/Y/Z) for a runway.
    Algorithm mirrors MASTERLOG.py exactly.
    """
    if not index_data or full_tora_ft <= 0:
        return []
    rwy_base = rwy_id.upper()
    entries  = index_data.get((icao.upper(), rwy_base), [])
    if not entries:
        return []
    LOG.info(f"[INTXN] {icao} {rwy_id}: {len(entries)} entries, reject={distance_reject_ft:.0f}ft: "
             f"{[(e['taxiway'], int(e['tora_ft'])) for e in sorted(entries, key=lambda x: x['tora_ft'], reverse=True)]}")
    # Keep intersections that do not clear the rejected-takeoff distance so
    # the TPS can show them explicitly as unavailable.  Silently removing the
    # row makes a known intersection look as though it does not exist.
    valid = entries

    band_width   = full_tora_ft * 0.10
    MAX_PER_BAND = 3
    SPLIT_GAP_FT = 400
    valid_sorted = sorted(valid, key=lambda e: e['tora_ft'], reverse=True)

    bands = []
    for entry in valid_sorted:
        placed = False
        for band in bands:
            if (band[0]['tora_ft'] - entry['tora_ft']) <= band_width and len(band) < MAX_PER_BAND:
                band.append(entry)
                placed = True
                break
        if not placed:
            bands.append([entry])

    final_bands = []
    for band in bands:
        if len(band) == MAX_PER_BAND:
            gap = band[-2]['tora_ft'] - band[-1]['tora_ft']
            if gap > SPLIT_GAP_FT:
                final_bands.append(band[:-1])
                final_bands.append([band[-1]])
                continue
        final_bands.append(band)
    bands = final_bands[:3]

    suffixes = ['X', 'Y', 'Z']
    groups   = []
    for i, band in enumerate(bands):
        most_restrictive = min(e['tora_ft'] for e in band)
        taxiways = [e['taxiway'] for e in sorted(band, key=lambda e: e['tora_ft'], reverse=True)]
        groups.append({
            'suffix':   suffixes[i],
            'id':       rwy_base + suffixes[i],
            'tora_ft':  most_restrictive,
            'taxiways': taxiways,
            'valid':    most_restrictive >= distance_reject_ft,
        })
    return groups


def calculator_intersection(scenario, full_tora_ft, index):
    """Resolve the pasted departure point from taxiway or indexed TORA."""
    airport, runway = scenario['airport'], scenario['runway']
    entries = index.get((airport, runway), [])
    taxiway = scenario.get('taxiway')
    tora_ft = scenario['tora_ft']
    # Permit a small rounding difference between the two runway datasets.
    tolerance_ft = 15
    matches = [entry for entry in entries
               if (not taxiway or entry['taxiway'] == taxiway)
               and abs(entry['tora_ft'] - tora_ft) <= tolerance_ft]
    shifted = taxiway or scenario.get('runway_shift')
    if not shifted and abs(full_tora_ft - tora_ft) <= tolerance_ft:
        return None
    groups = get_intersection_groups(airport, runway, full_tora_ft, 0, index)
    candidates = [(group['id'], entry['taxiway']) for group in groups for entry in matches
                  if entry['taxiway'] in group['taxiways']]
    # One intersection reached by several taxiways is ONE answer, not several.
    # A group exists precisely because its taxiways are interchangeable entries
    # to the same point at the same TORA — KMIA 08RX is ['L2', 'M2'] at
    # 9,189.6 ft. Counting the (group, taxiway) pairs instead of the groups
    # made that read as two candidates, so a correct paste for 08R at TORA
    # 9190 was rejected as ambiguous and the TPS kept its full-length row.
    # Ambiguity is two *groups*; two labels for one group is not.
    distinct_groups = {identifier for identifier, _ in candidates}
    if len(distinct_groups) == 1:
        identifier = next(iter(distinct_groups))
        # Prefer the taxiway the pilot named; otherwise report the group's
        # own first entry so the sheet names a real taxiway rather than none.
        named = next((pair for pair in candidates if taxiway and pair[1] == taxiway), None)
        return named or min(candidates, key=lambda pair: pair[1])
    if taxiway:
        if matches:
            raise OverrideError(f"Runway {runway} taxiway {taxiway} has no supported TPS intersection group.")
        expected = next((round(entry['tora_ft']) for entry in entries if entry['taxiway'] == taxiway), None)
        if expected is not None:
            raise OverrideError(f"The pasted TORA ({tora_ft:,} ft) does not match runway {runway} taxiway {taxiway} ({expected:,} ft).")
        raise OverrideError(f"Taxiway {taxiway} is not indexed for runway {runway}.")
    if shifted or matches:
        raise OverrideError(f"Runway {runway} intersection is ambiguous or unavailable. Specify the taxiway after the runway, such as {runway}/D, and check the TORA.")
    return None


def select_display_intersection(groups):
    """Return the most restrictive usable intersection, never an N/A row."""
    usable = [group for group in (groups or []) if group.get('valid', False)]
    return min(usable, key=lambda group: float(group.get('tora_ft', 0) or 0)) \
        if usable else None


def usable_intersection_groups(groups):
    """Return only intersections that may be listed as takeoff options."""
    return [group for group in (groups or []) if group.get('valid', False)]


_INTXN_AVAILABLE = True

# ---------------------------------------------------------------------------
# safe_weight helper
# ---------------------------------------------------------------------------

def safe_weight(value):
    """Convert weight (lbs) to thousands with 1 decimal.
    Returns None on failure or zero so callers can distinguish 'no data'
    from a genuine 0-lb weight."""
    try:
        result = float(value) / 1000.0
        return result if result != 0.0 else None
    except (TypeError, ValueError):
        return None


def _match_b737_runway_rating(rows, aircraft, mode, rating, pressure_altitude, oat):
    for row in rows:
        if (row['rwy_message'] or row['wind_adjm'] or row['thrust_rating_k'] == rating
                or row['thr_display'] == 'XXX'):
            continue
        assumed = row['at_display'].removesuffix('C')
        assumed = int(assumed) if assumed.lstrip('-').isdigit() else None
        setting = None if row['bump'] else match_b737_thrust_n1(
            aircraft, rating, float(row['thr_display']), pressure_altitude, oat=oat,
            bleeds_on=row['apu_status'].upper() != 'OFF', assumed_temp=assumed)
        row.update(thrust_mode=mode, thrust_rating_k=rating, bump=rating == 27, bump_gain_lbs=0)
        if setting is None:
            row.update(thr_display='XXX', at_display='', rwy_message='RQST NEW TPS')
            continue
        n1, selected = setting
        row['thr_display'] = f'{n1:.1f}'
        row['at_display'] = f'{selected}C' if selected is not None else (
            row['at_display'] if assumed is None else 'MAX-WT')


def _format_737_n1(value):
    return str(value).removesuffix('.0')


def format_md8x_tps_header():
    """Historical MD-8x runway grid without a per-row stabilizer column."""
    return (f"{'RWY':<6}{'FLP':<6}{'A/C':<6}{'EPR':<7}"
            f"{'V1':<4}{'VR':<4}{'V2':<4}{'EXT':<6}{'AT':<8}{'MTOW'}")


def format_md8x_tps_row(rwy, flap, ac, epr, v1, vr, v2, ext, at, mtow):
    """Format one open, legible MD-8x runway row on the historical grid."""
    return (f"{rwy:<6}{flap:<6}{ac:<6}{epr:<7}"
            f"{v1:<4}{vr:<4}{v2:<4}{ext:<6}{at:<8}{mtow}")


def format_md8x_tow_cg_block(cg, o_ret, mm):
    """Lay out the MD-8x TOW-CG and reference speeds as distinct columns."""
    return (f"      {'TOW CG':<14}{'O/RET':<12}MM\n"
            f"       {str(cg):<13}{str(o_ret):<12}{mm}")


def md11_reference_speeds(runway_rows, speeds):
    """Use the final runway solutions for one VFR entry per flap setting."""
    by_flap = {}
    for row in runway_rows:
        if row['rwy_message'] or row['wind_adjm']:
            continue
        flap = str(row['flap']).strip()
        v_speeds = [str(row[key]) for key in ('v1', 'vr', 'v2')]
        if re.fullmatch(r'\d{1,2}(?:\.\d+)?', flap) and all(
                value.isdigit() and int(value) > 0 for value in v_speeds):
            flap = float(flap)
            vfr = int(v_speeds[2]) + 10
            by_flap[flap] = max(by_flap.get(flap, 0), vfr)

    return {
        'vfrByFlap': [{'flaps': f'{flap:g}', 'vfr': vfr} for flap, vfr in sorted(by_flap.items())],
        'vsr': speeds.get('VSR'),
        'vcl': speeds.get('VCL'),
    }


def format_md11_speed_block(cg, speeds):
    lines = []
    for entry in speeds['vfrByFlap']:
        label = f"VFR/{entry['flaps']}"
        vfr = entry['vfr']
        lines.append(f"      {label:<9}{vfr:>5}")
    if not lines:
        lines.append(f"      {'VFR':<9}{'XXX':>5}")
    lines[0] += f"   VSR {speeds['vsr'] or 'XXX'}   VCL {speeds['vcl'] or 'XXX'}"
    lines.insert(0, f"      TOW CG  {cg or 'XX.X'}")
    return '\n'.join(lines)


def format_md8x_station_header(sta, pressure_altitude, flight_date,
                               aircraft, date_time):
    """MD-8x station header with a protected gutter before FLT/DTE."""
    header = "STA   PRES ALT  FLT/DTE        AIRPL    DTE/TIME"
    values = (f"{str(sta):<8}{str(pressure_altitude):<8}"
              f"{str(flight_date):<15}{str(aircraft):<9}{date_time}")
    return header + "\n" + values


def format_flight_number_date(flight_number, xml_root):
    """Return the legacy FLT/DTE token using the scheduled UTC flight day."""
    flight_text = str(flight_number or 'ERR').strip()
    if xml_root is None:
        return flight_text
    for path in ('times/sched_out', 'api_params/date'):
        raw_timestamp = (xml_root.findtext(path) or '').strip()
        try:
            day = datetime.fromtimestamp(
                int(raw_timestamp), tz=timezone.utc).day
            return f"{flight_text}/{day}"
        except (TypeError, ValueError, OverflowError, OSError):
            continue
    return flight_text


# ---------------------------------------------------------------------------
# Main renderer
# ---------------------------------------------------------------------------

# 757/767 airframes, by ICAO type. Used for the sheet header and to decide
# that the THR column holds a thrust setting rather than a rating name —
# the two must agree, so they read the same map.
BOEING_75_76_NAMES = {
    'B752': '757-200', 'B75F': '757-200', 'B752F': '757-200',
    'B753': '757-300', 'B753F': '757-300',
    'B762': '767-200', 'B762F': '767-200', 'B76F': '767-300',
    'B763': '767-300', 'B763F': '767-300',
    'B764': '767-400', 'B764F': '767-400',
}


def write_takeoff_performance_string(
    flight_info, valid_runways, anti_ice_on,
    runway_lines, airport_altitudes=None, max_elevation=0, icao_code="XXXX",
    xml_root=None, atis_text=None, field_condition_text=None,
    # --- new optional parameters ---
    cg_percent=None,
    fuel_change_lbs=None,
    weight_restricted=False,
    limiting_restriction="",
    new_tps_warning=False,
    tlr_scenario_active=False,
    is_ejet=False,
    flt_display=None,
    zfw_cg_percent=None,
):
    """
    Returns the takeoff performance section as a string, including TAKEOFF DATA,
    runway table, airport analysis data, and optional airport notes.

    Weights/fuel are divided by 1000 with 1 decimal, flex temp gets C, ALT gets ft.
    Emits ``[PAGEBREAK]\\n[TPS_START]\\n`` at the start so the caller's PDF
    split logic can isolate this block.

    When ``fuel_change_lbs`` is supplied and |delta| > 2000 lbs the function
    returns a fuel-rejection advisory string instead of the normal TPS output.
    """
    try:
        # Aircraft UI name mapping - add registrations here
        AIRCRAFT_UI_NAMES = {
            "N123NA": {"name": "A319 CFM", "engine": "CFM56-5B5"},
        }

        # Special airports requiring MAX-SPCL designation
        SPECIAL_AIRPORTS = {
            "KSNA", "MROC", "KEGE", "KJAC", "KGUC", "KDRO",
            "PAJN", "PAWG", "PAPG", "MHTG", "TNCM", "TIST", "KEYW", "KASE"
        }

        # Normalize detailed SimBrief names (for example A319-115) to the
        # ICAO family used by the trim, speed, and thrust tables.
        _icao_input = str(icao_code or '').upper().replace(' ', '')
        _base_type = ''
        if xml_root is not None:
            _base_type = (xml_root.findtext('aircraft/basetype') or
                          xml_root.findtext('aircraft/base_type') or '')
        if not _base_type and valid_runways:
            _base_type = valid_runways[0].get('basetype', '')
        if _icao_input in {'A333', 'A339'} and str(_base_type).upper() == 'A339':
            _icao_input = 'A339'
        if _icao_input.startswith('A319'):
            _canonical_icao = 'A319'
        elif _icao_input.startswith('A320'):
            _canonical_icao = 'A320'
        elif _icao_input.startswith('A321'):
            _canonical_icao = 'A321'
        else:
            _canonical_icao = _icao_input.replace('-', '')

        # Airbus aircraft detection
        AIRBUS_TYPES = {'A318', 'A319', 'A320', 'A20N', 'A321', 'A21N',
                        'A332', 'A333', 'A339', 'A346'}
        is_airbus = _canonical_icao in AIRBUS_TYPES

        # ERJ detection — needed here for label block below
        ERJ_TYPES = {'E135', 'E140', 'E145', 'E45X'}
        _icao_norm = icao_code.upper().replace('-', '').replace(' ', '')
        is_erj = _icao_norm in ERJ_TYPES
        _is_md8x_label = _icao_norm.startswith('MD8')

        # Set labels based on aircraft type
        if is_airbus:
            flap_label = "CONF"
            ac_label   = "APU"
        elif is_erj:
            flap_label = "FLAP"
            ac_label   = ""       # no BLD column for ERJ
        else:
            flap_label = "FLAP"
            ac_label   = "A/C" if _is_md8x_label else "BLD"

        output = ""

        # ===================================================================
        # E-JET FLEET DETECTION
        # ===================================================================
        EJET_ICAOS = {'E170', 'E175', 'E190', 'E195', 'E290', 'E295', 'E17X', 'E19X'}
        _ejet_icao = icao_code.upper().replace('-', '').replace(' ', '')
        _is_ejet = is_ejet or (_ejet_icao in EJET_ICAOS
                               or _ejet_icao.startswith('E1')
                               or _ejet_icao.startswith('E2'))

        # ===================================================================
        # FUEL VARIANCE GATE  (skip when TLR scenario shifts baseline)
        # ===================================================================
        if not tlr_scenario_active and fuel_change_lbs is not None:
            try:
                if abs(float(fuel_change_lbs)) > 2000:
                    LOG.warning(f"[FUEL-VAR] Delta {fuel_change_lbs:.0f} lbs > 2000 — issuing rejection")
                    return (
                        "\n[PAGEBREAK]\n[TPS_START]\n"
                        "**** THIS TPS DOES NOT SATISFY THE ****\n"
                        "*** REQUIREMENTS OF A LOAD CLOSEOUT ***\n\n"
                        "*** NOTIFICATION MESSAGE ***\n"
                        "TAKEOFF DATA REJECTED BY FMC, ACTUAL FUEL\n"
                        "ONBOARD DIFFERS FROM PLANNED AND EXCEEDS\n"
                        "TOLERANCES. REQUEST TAKEOFF DATA WHEN\n"
                        "FUELING IS COMPLETE\n"
                        "AUTOMATED FLT OPS MESSAGE\n"
                    )
            except (TypeError, ValueError):
                pass

        # ===================================================================
        # TRIM / CG SETUP
        # ===================================================================
        is_737_ng     = _canonical_icao in ['B736', 'B737', 'B738', 'B739']
        is_737_max    = _canonical_icao == 'B38M'
        is_boeing_737 = is_737_ng or is_737_max
        is_md11 = _canonical_icao.startswith('MD11')
        if is_boeing_737 and cg_percent is None and xml_root is not None:
            try:
                from aim_cg import planned_737_tow_cg
                cg_percent = planned_737_tow_cg(xml_root, _canonical_icao)
            except (ValueError, TypeError, OverflowError, KeyError, OSError):
                LOG.warning('737 planned CG unavailable: incomplete OFP identity')
        if is_md11 and (cg_percent is None or zfw_cg_percent is None):
            try:
                from loadplan_engine import md11_balance
                balance = md11_balance(xml_root)
                if cg_percent is None:
                    cg_percent = balance.get('tow_mac')
                if zfw_cg_percent is None and balance.get('zfw_mac') is not None:
                    zfw_cg_percent = round(balance['zfw_mac'], 1)
            except (ValueError, TypeError, OverflowError):
                LOG.warning('MD-11 planned CG unavailable: incomplete loadplan inputs')

        icaocode_for_trim = _canonical_icao
        try:
            trim_data  = get_trim_setting(icaocode_for_trim, cg_percent)
        except Exception:
            trim_data  = None
        cg_display = f"{cg_percent:.1f}" if cg_percent is not None else ""
        zfw_cg_display = f'{zfw_cg_percent:.1f}' if zfw_cg_percent is not None and not is_boeing_737 else 'XX.X'
        if xml_root is not None and (icaocode_for_trim in A32F_TYPES or icaocode_for_trim == 'A339'):
            try:
                from aim_cg import target_from_ofp
                _planned_balance = target_from_ofp(xml_root)['cci_planned_balance']
                if zfw_cg_percent is None:
                    zfw_cg_display = f"{_planned_balance['zfw_cg_percent_mac']:.1f}"
                if cg_percent is None:
                    cg_percent = (round(min(34.0, float(zfw_cg_percent) + 0.3), 1)
                                  if zfw_cg_percent is not None else _planned_balance['tow_cg_percent_mac'])
                    cg_display = f'{cg_percent:.1f}'
                    trim_data = get_trim_setting(icaocode_for_trim, cg_percent)
            except (ValueError, TypeError, OverflowError, KeyError):
                LOG.warning('A32F planned CG unavailable: incomplete OFP identity')
        if xml_root is not None and (icaocode_for_trim.startswith('MD8') or icaocode_for_trim=='S80'):
            from aim_cg import target_from_ofp
            _master=target_from_ofp(xml_root)
            cg_percent=_master['aim_cg']['value']
            cg_display=f'{cg_percent:.1f}'
        # ===================================================================
        # Parse field condition text for closed runways
        # Accepts lines like:  04L/22R CLOSED DRY   09C/27C OPEN DRY
        # Also accepts single-end format:  RWY 04L CLOSED
        _fc_closed_rwys = set()
        if field_condition_text:
            _FC_PAIR_RE   = re.compile(
                r'(\d{1,2}[LRC]?)/(\d{1,2}[LRC]?)\s+(CLOSED|OPEN)', re.IGNORECASE)
            _FC_SINGLE_RE = re.compile(
                r'\bRW?Y\s+(\d{1,2}[LRC]?)\s+CLOSED\b', re.IGNORECASE)
            for _m in _FC_PAIR_RE.finditer(field_condition_text):
                if _m.group(3).upper() == 'CLOSED':
                    _fc_closed_rwys.add(_m.group(1).upper())
                    _fc_closed_rwys.add(_m.group(2).upper())
            for _m in _FC_SINGLE_RE.finditer(field_condition_text):
                _fc_closed_rwys.add(_m.group(1).upper())
            LOG.info(f"[FC] Closed runways from field condition text: {_fc_closed_rwys}")

        # Harvest runway closures from SimBrief NOTAMs (Q-code MR / RWY CLSD)
        if xml_root is not None and not _fc_closed_rwys:
            _NOTAM_CLSD_RE = re.compile(
                r'RW?Y\s+(\d{1,2}[LRC]?)(?:/(\d{1,2}[LRC]?))?\s+CLSD\b', re.IGNORECASE)
            _NOTAM_MR_RE   = re.compile(r'Q\)\s*\w+/QMR\b', re.IGNORECASE)

            # Some closures are only in effect on a daily recurring schedule,
            # e.g. "DLY 0659-1330" -- that's not a continuous closure, so it
            # shouldn't blanket-exclude the runway for a flight departing
            # outside those Zulu hours. Resolve the scheduled departure time
            # so windowed NOTAMs can be checked against it.
            _DLY_WINDOW_RE = re.compile(r'\bDLY\s+(\d{4})\s*-\s*(\d{4})\b')
            _dep_min = None
            try:
                _sched_out_raw = (xml_root.findtext('times/sched_out') or '').strip()
                if _sched_out_raw:
                    _dep_dt  = datetime.fromtimestamp(int(_sched_out_raw), tz=timezone.utc)
                    _dep_min = _dep_dt.hour * 60 + _dep_dt.minute
            except Exception:
                _dep_min = None

            def _in_daily_window(dep_min, start_hhmm, end_hhmm):
                """True if dep_min (0-1439, Zulu) falls inside a DLY
                HHMM-HHMM window. Handles windows that wrap past midnight
                (e.g. 2200-0600)."""
                _to_min = lambda hhmm: int(hhmm[:2]) * 60 + int(hhmm[2:])
                start_m, end_m = _to_min(start_hhmm), _to_min(end_hhmm)
                if start_m <= end_m:
                    return start_m <= dep_min <= end_m
                return dep_min >= start_m or dep_min <= end_m

            for _n in xml_root.findall('.//notam'):
                if not notam_applies_at(_n, xml_root.findtext('times/sched_out')):
                    continue
                _ntxt = (_n.findtext('notam_text') or '').upper()
                if 'CLSD' not in _ntxt:
                    continue

                _dly_m = _DLY_WINDOW_RE.search(_ntxt)
                if _dly_m and _dep_min is not None:
                    if not _in_daily_window(_dep_min, _dly_m.group(1), _dly_m.group(2)):
                        LOG.info(f"[FC] NOTAM DLY {_dly_m.group(1)}-{_dly_m.group(2)}Z "
                                 f"doesn't cover dep {_dep_min // 60:02d}{_dep_min % 60:02d}Z "
                                 f"-- closure not applied")
                        continue

                qraw  = (_n.findtext('notam_qcode') or '').upper()
                is_mr = qraw.startswith('QMR') or qraw == 'MR' or bool(_NOTAM_MR_RE.search(_ntxt))
                for _cm in _NOTAM_CLSD_RE.finditer(_ntxt):
                    if is_mr or 'RWY' in _ntxt:
                        _fc_closed_rwys.add(_cm.group(1).upper())
                        if _cm.group(2):
                            _fc_closed_rwys.add(_cm.group(2).upper())
            if _fc_closed_rwys:
                LOG.info(f"[FC] Closed runways from NOTAMs: {_fc_closed_rwys}")

        # Parse ATIS for wind and active departure runway
        _atis_wind_dir  = None
        _atis_wind_spd  = None
        _atis_wind_gust = None
        _atis_dep_rwy   = None
        _atis_dep_rwys  = set()
        _atis_arr_rwys  = set()

        _atis_src = atis_text or ''
        if not _atis_src and xml_root is not None:
            _atis_src = (xml_root.findtext('weather/orig_atis') or '')
        if _atis_src:
            _wm = re.search(r'(\d{3}|VRB)(\d{2,3})(?:G(\d{2,3}))?KT', _atis_src, re.IGNORECASE)
            if _wm and _wm.group(1).upper() != 'VRB':
                try:
                    _atis_wind_dir  = int(_wm.group(1))
                    _atis_wind_spd  = int(_wm.group(2))
                    _atis_wind_gust = int(_wm.group(3)) if _wm.group(3) else None
                except ValueError:
                    pass
            elif _wm:
                _atis_wind_spd = int(_wm.group(2)) if _wm.group(2) else 0
            _atis_dep_rwys, _atis_arr_rwys = parse_atis_runways(_atis_src)
            if _atis_dep_rwys:
                _atis_dep_rwy = sorted(_atis_dep_rwys)[0]
            LOG.info(f"[ATIS] Departures={sorted(_atis_dep_rwys)} "
                     f"arrivals={sorted(_atis_arr_rwys)}")
            LOG.info(f"[ATIS] Wind: dir={_atis_wind_dir} spd={_atis_wind_spd} gust={_atis_wind_gust}")

        def _rwy_base_num(rwy_id):
            """Strip L/R/C suffix so a bare ATIS callout ('RWY 23') can be
            compared against a specific parallel identifier ('23L', '23R')."""
            if not rwy_id:
                return None
            _m = re.match(r'^(\d{1,2})', rwy_id.upper().strip())
            return _m.group(1) if _m else None

        def _atis_confirms_rwy(rwy_id):
            """True if rwy_id (exact, e.g. '05L') or its bare base number is
            among the runway(s) ATIS actually called active. Handles both a
            suffix-less single callout ('RWY 23') and an explicit list
            ('RUNWAYS 05R, 05L')."""
            return runway_confirmed(rwy_id, _atis_dep_rwys)

        # ATIS is the live, authoritative field state — it outranks NOTAM/field
        # condition text parsing, which can be stale, ambiguous, or mis-parsed.
        # Any runway ATIS actually calls active is treated as open, period,
        # even if a NOTAM regex matched it as closed.
        _atis_open_rwys = _atis_dep_rwys | _atis_arr_rwys
        if _fc_closed_rwys and _atis_open_rwys:
            _atis_overridden = {r for r in _fc_closed_rwys
                                if runway_confirmed(r, _atis_open_rwys)}
            if _atis_overridden:
                _fc_closed_rwys -= _atis_overridden
                LOG.warning(f"[FC] ATIS overrides NOTAM/field-condition closure for "
                            f"{sorted(_atis_overridden)} (ATIS active={sorted(_atis_open_rwys)}) "
                            f"— treating as OPEN")

        def _wind_components(rwy_id, wind_dir_deg, wind_spd_kt):
            if wind_dir_deg is None or wind_spd_kt is None:
                return None, None
            try:
                _hdg_m = re.search(r'(\d{1,2})', rwy_id)
                if not _hdg_m:
                    return None, None
                hdg_deg = int(_hdg_m.group(1)) * 10
                angle   = math.radians((wind_dir_deg - hdg_deg + 180) % 360 - 180)
                hwc     = round(wind_spd_kt * math.cos(angle))
                xwc     = round(abs(wind_spd_kt * math.sin(angle)))
                return hwc, xwc
            except Exception:
                return None, None

        # ===================================================================
        # AIRCRAFT TYPE DETECTION
        # ===================================================================
        icaocode      = _canonical_icao
        is_md8x       = icaocode.startswith('MD8')
        is_75_76      = (icaocode or '').upper() in BOEING_75_76_NAMES
        # is_erj already set above from icao_code; icaocode is the same normalised form

        # Extract and format basic flight data
        if valid_runways:
            first_runway  = valid_runways[0]
            aircraft_reg  = first_runway.get('fin', 'N/A')

            if aircraft_reg in AIRCRAFT_UI_NAMES:
                aircraft_display = AIRCRAFT_UI_NAMES[aircraft_reg]["name"]
                engine_type      = AIRCRAFT_UI_NAMES[aircraft_reg]["engine"]
                LOG.debug(f"[DBG: Using custom name for {aircraft_reg}: {aircraft_display}")
            else:
                aircraft_display = first_runway.get('aircraft', 'UNKNOWN')
                engine_type      = first_runway.get('engine', 'UNKNOWN')
                LOG.debug(f"[DBG: Aircraft {aircraft_reg} not in mapping, using XML: {aircraft_display}")

            # Real engine designation (SimBrief aircraft/engines, e.g.
            # "IAE V2533-A5"), distinct from engine_type above which is the
            # free-text comment the sheet header prints. Resolved once here
            # so both the runway-table column label and the *MAX* block use
            # the same answer.
            engine_designation = first_runway.get('engine_designation', '') or ''
            if icaocode == 'A339':
                # User's A339 base profile has A333 ICAO and stale GE engine text.
                engine_designation = 'TRENT7000-72'
            pasted = current_override()
            if (icaocode in BOEING_75_76_NAMES or is_airbus or is_md11) and not engine_family(engine_designation)[0]:
                xml_engine = xml_root.findtext('aircraft/engines') if xml_root is not None else None
                description = (pasted or {}).get('aircraft_description', '')
                for candidate in (xml_engine, description, aircraft_display):
                    if engine_family(candidate)[0]:
                        engine_designation = candidate
                        break
            _eng_family, _thr_param = engine_family(engine_designation)
            if not _eng_family:
                # Some SimBrief profiles omit aircraft/engines but retain an
                # exact designation in the aircraft comment. Accept that only
                # when the strict engine-family resolver recognizes it.
                _fallback_family, _fallback_param = engine_family(engine_type)
                if _fallback_family:
                    engine_designation = engine_type
                    _eng_family, _thr_param = _fallback_family, _fallback_param
            if icaocode == 'B753' and not _eng_family:
                profile = f"{engine_designation} {engine_type} {aircraft_display} {(pasted or {}).get('aircraft_description', '')}"
                if re.search(r"\b(?:PW(?![- ]?\d)|PRATT(?:\s*&\s*WHITNEY)?)\b",
                             profile, re.IGNORECASE):
                    engine_designation = 'PW2040'
                    _eng_family, _thr_param = engine_family(engine_designation)
            _aom_family = resolve_aom_family(
                icaocode, engine_designation, f"{aircraft_display} {engine_type}")
            LOG.debug(f"[DBG: engines={engine_designation!r} -> {_eng_family}/{_thr_param}")

            sta      = (xml_root.findtext('origin/iata_code') or first_runway.get('airport', 'ERR')).strip().upper() \
                       if xml_root is not None else first_runway.get('airport', 'ERR')
            pres     = first_runway.get('qnh', 'ERR')
            alt      = first_runway.get('elevation', 'ERR')
            flt_dte  = format_flight_number_date(
                first_runway.get('flight_number', 'ERR'), xml_root)
            airpl    = first_runway.get('fin', 'ERR')
            dte_time = first_runway.get('dte_time', 'ERR')
            surface  = first_runway.get('surface_condition', 'ERR').upper()
            temp     = first_runway.get('temp', 'ERR')

            est_tow = safe_weight(first_runway.get('est_tow', 0))

            try:
                _struct_mtow = safe_weight(float(xml_root.findtext('weights/max_tow_struct', '0') or 0))
            except Exception:
                _struct_mtow = None

            if isinstance(est_tow, float):
                # ATOW sits +1000 / +2000 / +3000 above PTOW depending on
                # aircraft size, not a flat +2000.
                _atow_delta = atow_delta_lbs(
                    _struct_mtow * 1000.0 if isinstance(_struct_mtow, float) else 0, aircraft=icaocode)
                atow = est_tow + (_atow_delta / 1000.0)
                if not is_boeing_737 and isinstance(_struct_mtow, float) and _struct_mtow > 0:
                    atow = min(atow, _struct_mtow)
            else:
                atow = est_tow

            est_zfw       = safe_weight(first_runway.get('est_zfw', 0))
            plan_takeoff  = safe_weight(first_runway.get('fuel', 0))
            taxi_fuel     = safe_weight(first_runway.get('taxi_fuel', 0))
            weight_lbs    = first_runway.get('est_tow', 0)
        else:
            engine_type = aircraft_display = sta = pres = alt = 'ERR'
            flt_dte = airpl = dte_time = surface = temp = 'ERR'
            est_tow = atow = est_zfw = plan_takeoff = taxi_fuel = 'ERR'
            weight_lbs = 0

        # ===================================================================
        # ALTITUDE & BLEED ADJUSTMENT
        # ===================================================================
        alt_val = 0
        if alt != 'ERR':
            try:
                alt_val = float(alt)
            except (ValueError, TypeError):
                alt_val = 0
        # The thrust tables are indexed by pressure altitude. SimBrief gives
        # QNH in the TLR conditions; for the B764 use it instead of treating
        # field elevation as pressure altitude (material at high QNH such as
        # the supplied EWR OFP: 18 ft / 30.45 inHg -> about -512 ft PA).
        if icaocode in {'B764', 'B764F'}:
            try:
                alt_val += (29.92 - float(pres)) * 1000
            except (TypeError, ValueError):
                pass

        if alt_val <= 8000:
            pack_off_adj = 0.8
        elif alt_val <= 9000:
            pack_off_adj = 0.9
        else:
            pack_off_adj = 1.0

        # ===================================================================
        # THRUST TABLE (Boeing 737)
        # ===================================================================
        THRUST_TABLE = {
            "B736":     {"TO": 22, "TO1": 20, "TO2": 18},
            "B737":     {"TO": 24, "TO1": 22, "TO2": 20},
            "B738":     {"TO": 26, "TO1": 24, "TO2": 22},
            "B738_SFP": {"TO-B": 27, "BUMP": 27},
            "B739":     {"TO": 27, "TO1": 25, "TO2": 23},
            "B38M":     {"TO": 26, "TO1": 24, "TO2": 22},
        }

        _planned_id = (xml_root.findtext('origin/plan_rwy') or '') if xml_root is not None else ''
        rwy = next((r for r in valid_runways if r.get('id') == _planned_id),
                   valid_runways[0] if valid_runways else {})
        derate_label = rwy.get('thr', '').upper().strip()

        # SFP detection: B738 with "SFP" in engine/aircraft name
        _ac_name     = (first_runway.get('aircraft', '') if valid_runways else '')
        _engine_name = (first_runway.get('engine', '')   if valid_runways else '')
        _source_name = xml_root.findtext('aircraft/name') if xml_root is not None else None
        is_sfp = sfp_eligible(icaocode, _source_name or _ac_name)
        sfp_bump = False
        if is_sfp:
            sfp_bump = False
            lookup_icaocode = 'B738_SFP' if sfp_bump else icaocode
        else:
            lookup_icaocode = icaocode

        effective_thrust = None
        thrust_label     = "N/A"
        rating_labels = {22: 'TO2', 24: 'TO1', 26: 'TO', 27: 'BUMP'}

        if is_boeing_737 and lookup_icaocode in THRUST_TABLE:
            key = derate_label.replace("D-", "", 1) if derate_label.startswith("D-") else derate_label
            effective_thrust = THRUST_TABLE[lookup_icaocode].get(key) \
                            or list(THRUST_TABLE[lookup_icaocode].values())[0]
            if sfp_bump:
                thrust_label = "27K BUMP"
            elif icaocode == "B738":
                thrust_label = f"{effective_thrust}K" if effective_thrust is not None else key
            else:
                thrust_label = key or "TO"

        # ===================================================================
        # GLOBAL THRUST/SPEED DATA
        # ===================================================================
        n1_pack_on    = "XXX"
        n1_pack_off   = "XXX"
        epr_max       = "XXX"
        speed_data_dict = None

        # ===================================================================
        # TAKEOFF DATA PAGE HEADER
        # ===================================================================
        output += "\n[PAGEBREAK]\n[TPS_START]\n"

        # ===================================================================
        # NEW TPS WARNING  (prepended before everything else)
        # ===================================================================
        if new_tps_warning:
            output += "**** NEW TPS REQUIRED ****\n\n"

        # ===================================================================
        # WEIGHT RESTRICTED FLIGHT BANNER
        # ===================================================================
        if weight_restricted:
            _box = "*" * 39 + "\n"
            def _boxline(text):
                pad_total = 37 - len(text)
                pad_left  = _math.ceil(pad_total / 2)
                pad_right = pad_total - pad_left
                return f"*{' ' * pad_left}{text}{' ' * pad_right}*\n"
            output += _box
            output += _boxline("****** WEIGHT RESTRICTED FLIGHT *****")
            if limiting_restriction:
                output += _boxline(f"LIMITING RESTRICTION -- {limiting_restriction}")
            output += _boxline("PLEASE UPDATE ACTUAL FOB IMMEDIATELY")
            output += _boxline("AFTER FUELING VIA ACARS")
            output += _boxline("OR CONTACT LOAD AGENT")
            output += _box + "\n"

        # ===================================================================
        # FLT PREAMBLE LINE  (when caller supplies flight/route string)
        # ===================================================================
        if flt_display:
            output += f"FLT {flt_display}\n\n"
            output += "**** THIS TPS DOES NOT SATISFY THE ****\n"
            output += "*** REQUIREMENTS OF A LOAD CLOSEOUT ***\n\n"

        # ===================================================================
        # STA HEADER
        # ===================================================================
        # Use pressure altitude when QNH is available; fall back to field elev.
        try:
            _qnh_text = pres
            if _qnh_text in ('ERR', '', None) and xml_root is not None:
                _qnh_text = xml_root.findtext('origin/qnh', '29.92') or '29.92'
            _qnh = float(_qnh_text or '29.92')
            _alt_raw = float(alt) if alt not in ('ERR', '', None) else 0.0
            _presalt = int(_alt_raw + (29.92 - _qnh) * 1000)
            alt_disp = str(_presalt)
        except Exception:
            try:
                alt_disp = str(int(float(alt))) if alt not in ('ERR', '') else alt
            except Exception:
                alt_disp = str(alt)

        if is_md8x:
            # Preserve a visible gutter even when pressure altitude occupies
            # four characters (for example -123 or 1250).
            output += format_md8x_station_header(
                sta, alt_disp, flt_dte, airpl, dte_time) + "\n\n"
        else:
            output += format_airbus_station_header(
                sta, alt_disp, flt_dte, airpl, dte_time) + "\n\n"

        # 757/767 header names the airframe and the rating, not the engine:
        #   *** 757-200 *** TO DRY ***
        #   *** 767-300 *** TO1 DRY ***
        # engine_type here is SimBrief's own string ("757F-535E4-B"), which
        # is the aeroplane and its engine run together and reads as neither.
        _75_76_name = BOEING_75_76_NAMES.get((icaocode or '').upper())
        if _75_76_name:
            _hdr_thr = 'TO'  # 757/767 policy: ATM only, no fixed derates.
            output += f"     *** {_75_76_name} *** {_hdr_thr} {surface} ***\n\n"
        elif is_boeing_737 and thrust_label and thrust_label != "N/A":
            output += f"     *** {engine_type} {thrust_label} {surface} ***\n\n"
        else:
            output += f"     *** {engine_type} {surface} ***\n\n"

        est_tow_str      = f"{est_tow:.1f}"      if isinstance(est_tow, float)      else 'ERR'
        est_zfw_str      = f"{est_zfw:.1f}"      if isinstance(est_zfw, float)      else 'ERR'
        plan_takeoff_str = f"{plan_takeoff:.1f}" if isinstance(plan_takeoff, float) else 'ERR'
        taxi_fuel_str    = f"{taxi_fuel:.1f}"    if isinstance(taxi_fuel, float)    else 'ERR'

        # Landing-limited takeoff weight is MLW plus planned enroute burn.
        _l_limit_tow = None
        show_landing_limit = True
        if xml_root is not None:
            try:
                _mlw = float(xml_root.findtext('weights/max_ldw', '0') or 0)
                _burn = float(xml_root.findtext('fuel/enroute_burn', '0') or 0)
                if _mlw > 0 and _burn > 0:
                    _l_limit_tow = (_mlw + _burn) / 1000.0
                    planned_landing = float(xml_root.findtext('weights/est_ldw') or 0)
                    if planned_landing <= 0 and isinstance(est_tow, float):
                        planned_landing = est_tow * 1000 - _burn
                    if planned_landing > 0 and isinstance(est_tow, float):
                        show_landing_limit = _mlw - planned_landing <= 2 * _atow_delta
            except (TypeError, ValueError):
                pass
        # ATOW belongs to the planned runway. Unused candidates (including
        # short runways/intersections later omitted) must not lower it.
        _primary_rwy = ((xml_root.findtext('origin/plan_rwy') or '').strip().upper()
                        if xml_root is not None else '')
        if not _primary_rwy and valid_runways:
            _primary_rwy = str(valid_runways[0].get('id', '')).strip().upper()
        _primary_limits = [safe_weight(r.get('max_weight', 0)) for r in valid_runways
                           if str(r.get('id', '')).strip().upper() == _primary_rwy]
        _atow_capped = atow
        if isinstance(atow, float) and not is_boeing_737:
            for _candidate in _primary_limits + [_l_limit_tow, _struct_mtow]:
                try:
                    _limit = _candidate
                    if _limit and _limit > 0:
                        _atow_capped = min(_atow_capped, _limit)
                except (TypeError, ValueError):
                    continue
            atow = _atow_capped = _math.floor(_atow_capped * 10 + 1e-8) / 10
        atow_str = f"{_atow_capped:.1f}" if isinstance(_atow_capped, float) else 'ERR'

        _temp_token = f"{temp}C"
        _fuel_token = plan_takeoff_str + 'P'
        output += format_airbus_weight_block(
            _temp_token, est_tow_str, atow_str, est_zfw_str,
            _fuel_token, taxi_fuel_str, zfw_cg_display,
            show_zfw_cg=not is_boeing_737) + "\n\n"

        # ===================================================================
        # THRUST / V-SPEED SECTION
        # ===================================================================
        output += "*********** THRUST / V-SPEED *********************************\n\n"
        if anti_ice_on:
            output += "  *****************\n"
            output += "   * ANTI-ICE ON *\n"
            output += "  *****************\n\n"

        LOG.debug(f"[DBG] ICAO from parameter: {icao_code}")
        LOG.debug(f"[DBG] Final ICAO for speed lookup: {icaocode}")
        LOG.debug(f"[DBG] Weight for speed lookup: {weight_lbs} lbs")

        if is_boeing_737:
            speed_data_dict = get_speed_other(icaocode, oat=temp, altitude=_presalt, thrust_rating=effective_thrust or 26)
            LOG.debug(f"[DBG] N1 lookup with OAT={temp}, ALT={alt}: {speed_data_dict}")
            n1_pack_on  = speed_data_dict.get('n1', 'XXX') if speed_data_dict else "XXX"
            # BLD OFF: read directly from speed dict (matches TAKEOFF_PERF behaviour)
            n1_pack_off = speed_data_dict.get('n1_pack_off', 'XXX') if speed_data_dict else "XXX"
            if n1_pack_off == "XXX" and n1_pack_on != "XXX":
                # Fallback: derive from pack-on value (subtract pack_off_adj)
                try:
                    n1_pack_off = round(float(n1_pack_on) - pack_off_adj, 1)
                except (ValueError, TypeError):
                    n1_pack_off = "XXX"
            n1_pack_on = _format_737_n1(n1_pack_on)
            n1_pack_off = _format_737_n1(n1_pack_off)
        elif is_erj:
            speed_data_dict = get_speed_other(icaocode, weight=weight_lbs)
            LOG.debug(f"[DBG] ERJ VFS lookup weight={weight_lbs}: {speed_data_dict}")
        elif is_md8x:
            epr_reserve_data = get_speed_other(
                icaocode, oat=temp, altitude=alt_val, md8x_rating='max')
            epr_normal_data = get_speed_other(
                icaocode, oat=temp, altitude=alt_val, md8x_rating='normal')
            if epr_reserve_data and 'epr' in epr_reserve_data:
                epr_max = epr_reserve_data['epr']
            speed_data_dict = get_speed_other(icaocode, weight=weight_lbs)
            LOG.debug(f"[DBG] MD83 EPR/speed lookup: {speed_data_dict}")
        elif is_md11:
            speed_weight_lbs = weight_lbs
            if xml_root is not None and xml_root.findtext('params/units', '').strip().lower() in ('kg', 'kgs'):
                speed_weight_lbs = est_tow * 1000 / 0.45359237 if isinstance(est_tow, float) else None
            speed_data_dict = get_speed_other('MD11', weight=speed_weight_lbs)
        else:
            speed_data_dict = get_speed_other(icaocode, weight=weight_lbs)
            LOG.debug(f"[DBG] Custom speed data lookup result: {speed_data_dict}")

        # ------------------------------------------------------------------
        # Per-fleet thrust / V-speed block (with CG / STAB trim)
        # ------------------------------------------------------------------
        if is_md8x and speed_data_dict and isinstance(speed_data_dict.get('speed'), dict):
            # Historical MD-8x TPS terminology is counterintuitive: *MAX*
            # is the normal TO-rating table and *RSV* is maximum rating.
            _md_cg = speed_data_dict.get('cg', cg_display or 'XX.X')
            vsr_val = speed_data_dict['speed'].get('VsR', 'XXX')
            vmm_val = speed_data_dict['speed'].get('VMM', 'XXX')
            _normal_epr = epr_normal_data.get('epr') if epr_normal_data else None
            _reserve_epr = epr_reserve_data.get('epr') if epr_reserve_data else None
            _normal_on = f"{_normal_epr:.2f}" if isinstance(_normal_epr, (int, float)) else "XXX"
            _reserve_on = f"{_reserve_epr:.2f}" if isinstance(_reserve_epr, (int, float)) else "XXX"
            output += "         *MAX* EPR       *RSV* EPR\n"
            output += f"      A/C ON  {_normal_on}     A/C ON  {_reserve_on}\n"
            try:
                normal_off = float(_normal_epr) + 0.02
                reserve_off = float(_reserve_epr) + 0.02
                output += f"      A/C OFF {normal_off:.2f}     A/C OFF {reserve_off:.2f}\n\n"
            except Exception:
                output += "      A/C OFF XXX      A/C OFF XXX\n\n"
            output += format_md8x_tow_cg_block(_md_cg, vsr_val, vmm_val) + "\n\n"

        elif is_75_76 and _thr_param:
            # *MAX* block, the 75/76 counterpart to the A321's and the
            # MD-8x's. The pair shown is A/C ON and A/C OFF because that is
            # the correction the FCOM publishes for these types — packs off
            # is worth +0.01 EPR on the 535E4 and +0.3 to +0.5 %N1 on the
            # CF6 — where the Airbus block shows APU OFF/ON. The delta is
            # read from the engine's own table rather than hardcoded the way
            # the MD-8x's +0.02 is.
            _mx_on  = get_takeoff_thrust(icaocode, engine_designation, temp, alt_val,
                                         anti_ice='engine' if anti_ice_on else None)
            _mx_off = get_takeoff_thrust(icaocode, engine_designation, temp, alt_val,
                                         packs_off=True,
                                         anti_ice='engine' if anti_ice_on else None)
            _mxd = 2 if _thr_param == 'EPR' else 1
            _fmt_mx = lambda r: f"{r['value']:.{_mxd}f}" if r else "XXX"
            output += f"         *MAX* {_thr_param}\n"
            output += f"      A/C ON  {_fmt_mx(_mx_on)}\n"
            output += f"      A/C OFF {_fmt_mx(_mx_off)}\n\n"

        elif (icaocode == 'A339' or (icaocode in ['A318', 'A319', 'A320', 'A321', 'A20N', 'A21N']
                and speed_data_dict and isinstance(speed_data_dict.get('speed'), dict))):
            speed_data_dict = speed_data_dict or {'speed': {}}
            # Airbus: CG from cg_percent; trim from TRIMSETTING
            # Max takeoff thrust block, mirroring the 737's *MAX* N1 and the
            # MD-8x's *MAX* EPR. Which parameter appears is a property of the
            # engine (IAE V2500 is EPR-rated, CFM/LEAP/PW are N1-rated), so
            # it's driven off the OFP's engine string rather than the type.
            # Omitted entirely when there's no grid for that engine — an
            # absent block is honest, a substituted number is not.
            # Rendered whenever the engine is recognised, even with no data
            # for these conditions — a visible 0.00 reads as "not available"
            # and keeps the block in its expected place on the sheet, which
            # is more useful than the row silently vanishing. (0.00 is not a
            # plausible thrust setting, so it can't be mistaken for one.)
            # Still omitted entirely for an unrecognised engine, since then
            # we don't know whether to label it EPR or N1.
            # Laid out to match the A32F AOM's own TPS (1p.3.1): the thrust
            # column and the CG/STAB + F/S/GRN DOT columns INTERLEAVE rather
            # than stacking --
            #                 TOW CG     STAB
            #  *MAX*    N1     26.4      N/U 1.2
            #  APU OFF  87.9
            #  APU ON   88.6   F    S   GRN DOT
            #                 137  179    195
            _ab_cg = cg_display or speed_data_dict.get('cg', 'XX.X')
            _ab_trim = trim_data.get('trim', 'X.X') if trim_data else \
                       speed_data_dict.get('trim', 'X.X')
            f_val  = speed_data_dict['speed'].get('F', 'XXX')
            s_val  = speed_data_dict['speed'].get('S', 'XXX')
            gd_val = speed_data_dict['speed'].get('GRN DOT', 'XXX')

            # Keep the block in place when data is unavailable, but never
            # print a numerical zero as if it were a valid thrust setting.
            _dec = 2 if _thr_param == 'EPR' else 1
            def _fmt_thr(r):
                if not r:
                    return 'XXX'
                value = f"{r['value']:.{_dec}f}"
                return value + ('*' if r.get('provisional') else '')
            # anti_ice_on is the sheet's own engine anti-ice state. The
            # manual distinguishes engine from engine+wing and we only know
            # the one bit, so this claims the engine-only correction — the
            # smaller of the two, and the one that is 0.00 below 8000ft.
            _ai_arg = 'engine' if anti_ice_on else None
            _ab_off = get_tps_thrust(icaocode, engine_designation, temp,
                                     alt_val, anti_ice=_ai_arg,
                                     apu_on=False) if _thr_param else None
            _ab_on  = get_tps_thrust(icaocode, engine_designation, temp,
                                     alt_val, anti_ice=_ai_arg,
                                     apu_on=True) if _thr_param else None
            _lbl    = _thr_param or ''
            _v_off  = _fmt_thr(_ab_off) if _thr_param else ''
            _v_on   = _fmt_thr(_ab_on)  if _thr_param else ''

            # Column positions verified character-for-character against the
            # AOM's own worked example (1p.3.1), which lands tokens at
            # cols 16/27 (headers), 0/9/17/27 (*MAX* row) and 16/21/28
            # (F/S/GRN DOT values).
            output += format_airbus_max_thrust_block(
                _lbl, _ab_cg, _ab_trim, _v_off, _v_on,
                f_val, s_val, gd_val) + "\n\n"

        elif is_boeing_737:
            # Boeing 737: *MAX* N1 block with BLD ON / BLD OFF + CG / STAB
            if trim_data:
                output += f"*MAX*    N1      TOW CG    STAB\n"
                output += f"BLD ON   {n1_pack_on:<6}   {cg_display or 'XX.X':<6}  {trim_data.get('trim', 'X.X')}\n"
            else:
                output += f"*MAX*    N1      TOW CG\n"
                output += f"BLD ON   {n1_pack_on:<6}   {cg_display or 'XX.X'}\n"
            output += f"BLD OFF  {n1_pack_off}\n\n"

        elif not is_erj and speed_data_dict and 'name' in speed_data_dict and 'speed' in speed_data_dict:
            # Generic / other fleet
            if trim_data:
                output += (f"      {speed_data_dict['name']} {speed_data_dict['speed']}"
                           f"   TOW CG  {cg_display}   STAB {trim_data.get('trim', 'X.X')}\n\n")
            else:
                output += f"      {speed_data_dict['name']} {speed_data_dict['speed']}"
                if cg_display:
                    output += f"   TOW CG  {cg_display}"
                output += "\n\n"

        # ===================================================================
        # RUNWAY TABLE WITH PER-RUNWAY N1/EPR
        # ===================================================================
        if is_md8x:
            thr_column_label = "EPR"
        elif is_boeing_737:
            thr_column_label = "N1"
        elif is_erj:
            thr_column_label = "THR"
        elif (is_airbus or is_75_76 or is_md11) and _thr_param:
            # Neither type sets it by hand — the sheet is a crosscheck — but
            # the column still has to say which parameter it is, and that
            # follows the ENGINE, not the airframe: V2500 is EPR-rated,
            # CFM/LEAP/PW are N1. The same 767 is N1 with a CF6 and EPR with
            # a PW4060, so the label has to come from the engine string.
            thr_column_label = _thr_param
        else:
            thr_column_label = "THR"

        # ===================================================================
        # WIND ADJUSTMENT
        # ===================================================================
        # The TPS is computed at calm wind unless a wind actually has to be
        # entered, which happens when either:
        #   * performance dictates it — the primary runway cannot take the
        #     planned weight without the headwind credit, or
        #   * the primary runway has more than 5 kt of tailwind.
        # Once a wind is entered, TPS only computes the primary runway and any
        # parallel runway; everything else carries the WIND ADJM message. The
        # airport analysis section stays no-wind either way — HDWND ADD / KT
        # and TLWND SUB / KT are the corrections for manual computation.
        def _wind_rate_lbs(r):
            """
            Headwind-add and tailwind-subtract rates in lbs per knot for a
            runway — the same figures printed as HDWND ADD / KT and
            TLWND SUB / KT in the airport analysis section.
            """
            try:
                mw = safe_weight(r.get('max_weight', 0))
                if not isinstance(mw, float) or mw <= 0:
                    return 0.0, 0.0
                mtow_lbs  = mw * 1000.0
                atow_l    = (atow * 1000.0) if isinstance(atow, float) else 0.0
                wt_margin = max(0.0, mtow_lbs - atow_l) / mtow_lbs
                _len      = float(r.get('length', 0) or 0)
                dist_ratio = (float(r.get('asdr', 0) or 0) / _len) if _len > 0 else 0.0
                combined  = (wt_margin * dist_ratio) ** 0.5
                hw = max(100, round(mtow_lbs * _HDWND_BASE_RATE
                                    * (0.60 + 0.40 * min(combined * 3.0, 1.0))))
                tw = 0 if dist_ratio >= 0.30 else \
                     max(200, round(mtow_lbs * _TLWND_BASE_RATE
                                    * (1.40 - 0.40 * min(combined * 3.0, 1.0))))
                return float(hw), float(tw)
            except Exception:
                return 0.0, 0.0

        def _no_wind_lbs(r):
            """
            SimBrief's max weight with its wind allowance taken back out.

            SimBrief computes each runway against the forecast wind, so a
            headwind runway arrives already credited. The airport analysis
            section is defined as no-wind data, and the TPS itself plans calm
            unless a wind is entered, so the credit has to be removed rather
            than merely relabelled.
            """
            mw = safe_weight(r.get('max_weight', 0))
            if not isinstance(mw, float) or mw <= 0:
                return None
            lbs = mw * 1000.0
            try:
                hd = int(round(float(r.get('HD'))))
            except (TypeError, ValueError):
                return lbs
            # Only the headwind credit is removed. Adding a tailwind penalty
            # back would use the synthetic TLWND SUB rate, which on an 11 kt
            # tailwind pushes the weight past the structural limit — an
            # invented number in the unconservative direction. A tailwind
            # runway keeps SimBrief's figure, which already carries the
            # penalty and is the safe side to be on.
            if hd > 0:
                hw, _tw = _wind_rate_lbs(r)
                lbs -= hd * hw
            return max(0.0, lbs)

        def _rwy_hwc(r):
            """
            Signed wind component for a runway (+ headwind, - tailwind), or
            None when SimBrief did not publish one.
            """
            if not r:
                return None
            try:
                return int(round(float(r.get('HD'))))
            except (TypeError, ValueError):
                return None

        def _is_tailwind(r):
            """
            True when this runway has a real tailwind.

            Calm-wind planning is only ever conservative in ONE direction.
            Declining a headwind credit costs performance the aeroplane
            actually has, which is safe. Zeroing a TAILWIND throws away a
            penalty that physically exists — it prints a weight and a set of
            speeds the runway cannot deliver. PHX 07L on a 300/16 read H0
            with calm-wind numbers while sitting on a 10 kt tailwind.
            So: headwinds may be rounded down to calm, tailwinds never.
            """
            h = _rwy_hwc(r)
            return h is not None and h < 0

        WIND_ADJM_MSG   = "WIND ADJM-CALL LOADS OR COMPUTE DATA"
        _TAILWIND_LIMIT = 5          # kt on the primary before a wind is entered

        _primary_rwy = ""
        if xml_root is not None:
            _primary_rwy = (xml_root.findtext('origin/plan_rwy') or '').strip().upper()
        if not _primary_rwy and valid_runways:
            _primary_rwy = str(valid_runways[0].get('id', '')).strip().upper()

        def _rwy_base_num(rid):
            """Leading digits of a runway designator: '28RZ' -> 28."""
            m = re.match(r'^(\d{1,2})', str(rid).strip().upper())
            return int(m.group(1)) if m else None

        def _is_parallel_rwy(rid, primary):
            """
            Parallel is designation +/- 1, covering every L/C/R and any
            intersection off those runways. The reciprocal end is NOT parallel
            (10L and 28R are 18 apart), which is why it takes the message.
            """
            a, b = _rwy_base_num(rid), _rwy_base_num(primary)
            if a is None or b is None:
                return True                  # unparseable — never suppress
            d = abs(a - b)
            return min(d, 36 - d) <= 1

        # Latched by any runway row that printed an unverified thrust
        # value, so the footnote below the table is only emitted when
        # there is actually a marked number to explain.
        _provisional_thr = False
        _engine_fallbacks = set()
        _wind_applied  = False
        _wind_kt       = 0
        _wind_kind     = ""
        runway_heading = ""
        try:
            # SimBrief publishes <headwind_component> per runway, already
            # signed (+ headwind, - tailwind) and computed against the real
            # magnetic course. Prefer it over deriving the component from the
            # ATIS wind and the runway number, which is only accurate to 10
            # degrees — LAX 25R is course 251, not 250.
            _pri_hwc = None
            _pri_row_w = next((r for r in valid_runways
                               if str(r.get('id', '')).upper() == _primary_rwy), None)
            if _pri_row_w is not None:
                try:
                    _pri_hwc = int(round(float(_pri_row_w.get('HD'))))
                except (TypeError, ValueError):
                    _pri_hwc = None
            if _pri_hwc is None and _atis_wind_dir is not None \
                    and _atis_wind_spd is not None and _primary_rwy:
                _pri_spd = _atis_wind_gust if _atis_wind_gust else _atis_wind_spd
                _pri_hwc, _ = _wind_components(_primary_rwy, _atis_wind_dir, _pri_spd)

            # Trigger 1 — tailwind on the primary beyond the limit
            if _pri_hwc is not None and _pri_hwc < -_TAILWIND_LIMIT:
                _wind_applied, _wind_kind, _wind_kt = True, "TAILWIND", abs(int(_pri_hwc))

            # Trigger 2 — performance: calm weight will not take the aeroplane
            if not _wind_applied and _pri_hwc is not None and _pri_hwc > 0:
                _pri_row = next((r for r in valid_runways
                                 if str(r.get('id', '')).upper() == _primary_rwy), None)
                if _pri_row is not None and isinstance(atow, float):
                    _pri_nw = _no_wind_lbs(_pri_row)
                    _pri_mw = (_pri_nw / 1000.0) if _pri_nw else None
                    if isinstance(_pri_mw, float) and 0 < _pri_mw < atow:
                        _wind_applied, _wind_kind, _wind_kt = True, "HEADWIND", int(_pri_hwc)

            if _wind_applied:
                _banner = f"***** {_wind_kt:02d} KT {_wind_kind} APPLIED *****"
                runway_heading += " " * max(0, (58 - len(_banner)) // 2) + _banner + "\n"
                LOG.info(f"[WIND] {_wind_kt} kt {_wind_kind} applied — primary {_primary_rwy}; "
                         f"non-parallel runways get '{WIND_ADJM_MSG}'")
            else:
                LOG.info(f"[WIND] calm-wind TPS (primary {_primary_rwy}, "
                         f"component {_pri_hwc if _pri_hwc is not None else 'n/a'})")
        except Exception as _w_e:
            LOG.debug(f"[WIND] adjustment check skipped: {_w_e}")

        # ERJ header: no BLD col, no AT col, extra V215 and VFS cols
        if is_erj:
            runway_heading += f"{'RWY':<5} {flap_label:<5} {'V1':>3} {'VR':>3} {'V2':>3} {'V215':>4} {'VFS':>4}   {thr_column_label:<6}   {'MTOW':<6}\n"
        elif is_md8x:
            runway_heading += format_md8x_tps_header() + "\n"
        elif is_airbus:
            # Legacy load-closeout grid. Header tokens start at RWY 0,
            # CONF 6, APU 13, THR 19, V1 26, VR 29, V2 32, AT 43 and MTOW 51.
            # Data starts retain the original slight offsets (CONF 7, THR 17,
            # V1 25, V2 33, AT 42 and MTOW 50), producing a 56-character row.
            #
            # Two of the widths are load-bearing rather than cosmetic.
            # THR is 8, because N1 reaches "100.0" (5) and anything
            # narrower does not truncate, it shoves every following column
            # right on exactly the rows that hit three digits. AT is 9,
            # because its longest values are MAX-TEMP and MAX-SPCL at 8,
            # and a narrower field runs them into MTOW: "MAX-TEMP205.0S".
            runway_heading += format_airbus_tps_header(
                thr_column_label, flap_label, ac_label) + "\n"
        else:
            runway_heading += f"{'RWY':<5} {flap_label:<5} {ac_label:<4} {'V1':>3} {'VR':>3} {'V2':>3}   {thr_column_label:<7} {'AT':<8}   {'MTOW':<6}\n"
        runway_rule_width = 56 if is_airbus else 58

        airport_code = sta.strip().upper() if sta != 'ERR' else ""
        airport_icao = ''
        if xml_root is not None:
            airport_icao = (xml_root.findtext('origin/icao_code') or '').strip().upper()
        is_special_airport = bool({airport_code, airport_icao} & SPECIAL_AIRPORTS)
        LOG.debug(f"[DBG] Airport code for special airport check: "
                  f"IATA={airport_code} ICAO={airport_icao} special={is_special_airport}")

        oat = None
        try:
            oat = float(temp)
        except (ValueError, TypeError):
            pass



        # ===================================================================
        # WEIGHT OVERRIDE LIMITS
        # ===================================================================
        _e_limit_tow = None   # placeholder — not yet implemented

        # ===================================================================
        # BUILD DISPLAY RUNWAY LIST
        # primary + best/worst intxn + 2 others (NOTAM closure applied last)
        # ===================================================================
        # Preserve real analyses before display selection drops shorter runways.
        _intersection_sources = [dict(r) for r in valid_runways]
        _intersection_lines = list(runway_lines)
        # One paste may carry several calculator results, one per runway. The
        # first drives everything that is a property of the sheet rather than
        # of a row — the weight block, the 737 ATOW cap — and every result,
        # including the first, is applied to its own row further down.
        _dispatch_all = current_override() or []
        if isinstance(_dispatch_all, dict):
            _dispatch_all = [_dispatch_all]
        dispatch_override = _dispatch_all[0] if _dispatch_all else None
        dispatch_intersection = None
        _dispatch_targets = []
        _plan_rwy = ''
        if xml_root is not None:
            _plan_rwy = (xml_root.findtext('origin/plan_rwy') or '').strip().upper()

        def _override_full_tora_for(scenario):
            rwy = scenario['runway']
            base = next((r for r in valid_runways if r.get('id') == rwy), {})
            indexed = load_full_runway_index().get(scenario['airport'], {}).get(rwy, {})
            return float(indexed.get('tora_ft') or base.get('_full_tora_ft')
                         or base.get('length') or 0)

        for _scenario in _dispatch_all:
            _resolved = calculator_intersection(
                _scenario, _override_full_tora_for(_scenario), load_runway_index())
            _dispatch_targets.append((_scenario, _resolved))
        if _dispatch_all:
            _override_rwy = dispatch_override['runway']
            _override_full_tora = _override_full_tora_for(dispatch_override)
            dispatch_intersection = _dispatch_targets[0][1]

        if _plan_rwy and valid_runways:
            _orig_icao_r  = (xml_root.findtext('origin/icao_code') or '').strip().upper()
            _plan_entries = [r for r in valid_runways if r.get('id', '').upper() == _plan_rwy]
            _base_rwy     = _plan_entries[0] if _plan_entries else None

            _intxn_rows = []
            _intersection_runway = dispatch_override['runway'] if dispatch_intersection else _plan_rwy
            _intersection_bases = [r for r in valid_runways if r.get('id') == _intersection_runway]
            if _intersection_bases and _orig_icao_r and (not _is_ejet or dispatch_intersection):
                # Use _full_tora_ft when present (injected by caller for intersection runways)
                _intersection_base = _intersection_bases[0]
                _full_tora_r = (_override_full_tora if dispatch_intersection else
                    float(_intersection_base.get('_full_tora_ft', _intersection_base.get('length', 0)) or 0))
                _dist_rej_r = min(float(r.get('distance_reject', 0) or 0) for r in _intersection_bases)
                _idx_r = load_runway_index()
                _grps_r = get_intersection_groups(
                    _orig_icao_r, _intersection_runway, _full_tora_r, _dist_rej_r, _idx_r)

                # Only the most restrictive USABLE intersection may consume a
                # runway-table slot. Known but unavailable intersections stay
                # in Airport Notes instead of displacing a whole runway.
                # Every pasted intersection on this runway needs its own row to
                # land on, so each one claims a slot; without this a second
                # pasted intersection had no row and the whole release failed.
                _pasted_ids = {resolved[0] for _s, resolved in _dispatch_targets
                               if resolved and _s['runway'] == _intersection_runway}
                _selected = [group for group in _grps_r if group['id'] in _pasted_ids]
                if not _selected:
                    _display_intxn = select_display_intersection(_grps_r)
                    if _display_intxn:
                        _selected.append(_display_intxn)

                for _g in _selected:
                    for _base in _intersection_bases:
                        _syn = dict(_base)
                        _syn['id']              = _g['id']
                        _syn['_full_tora_ft']    = _full_tora_r
                        _syn['length']          = str(int(_g['tora_ft']))
                        _syn['_intxn_taxiways'] = _g['taxiways']
                        _syn['_base_runway_id'] = _intersection_runway
                        _syn['_intxn_valid']    = _g.get('valid', True)
                        _syn['_synthetic']      = True
                        _syn['_intxn_flap_src'] = _base.get('flaps', '')
                        _intxn_rows.append(_syn)

            _n_intxn_ids      = len(set(_r['id'] for _r in _intxn_rows))
            _slots_for_others = 4  # Keep a spare whole runway if an intersection is omitted.

            def _reciprocal_rwy(rwy_id):
                s = rwy_id.upper().strip()
                m = re.match(r'^(\d{1,2})([LRC]?)$', s)
                if not m:
                    return None
                num       = int(m.group(1))
                suf       = m.group(2)
                recip_num = (num + 18) if num <= 18 else (num - 18)
                opp       = {'L': 'R', 'R': 'L', 'C': 'C', '': ''}.get(suf, '')
                return f"{recip_num:02d}{opp}"

            _plan_recip = _reciprocal_rwy(_plan_rwy)
            LOG.info(f"[RWY-PICK] plan={_plan_rwy} reciprocal={_plan_recip}")

            _closed_ids = {c.upper() for c in (_fc_closed_rwys or set())} - {_plan_rwy, _plan_recip}
            _other_candidates = [r for r in valid_runways
                                 if r.get('id', '').upper() != _plan_rwy
                                 and r.get('id', '').upper() not in _closed_ids]

            # A runway SimBrief could not produce speeds for is unusable —
            # it must never displace a runway that works.
            def _unusable(r):
                def _blank(v):
                    if v is None:
                        return True
                    sv = str(v).strip()
                    if sv in ('', '0', 'XX', 'XXX', '---'):
                        return True
                    try:
                        return float(sv) == 0.0
                    except (ValueError, TypeError):
                        return False
                if _blank(r.get('v1')) and _blank(r.get('v2')):
                    return True
                try:
                    _mw_lbs = float(r.get('max_weight', 0) or 0) * 1000.0
                    _pt_lbs = (atow * 1000.0) if isinstance(atow, float) else 0.0
                    if _mw_lbs > 0 and _pt_lbs > 0 and _mw_lbs < _pt_lbs:
                        return True
                except Exception:
                    pass
                return False

            # ---------------------------------------------------------------
            # Fill out to five WHOLE runways.
            #
            # SimBrief only analyses the runways it planned for, so a station
            # like PDX (28L/28R, 10L/10R, 03/21) can arrive here with just the
            # planned runway plus a short crosswind strip that cannot take the
            # aeroplane at all. Any remaining whole runway at the field is
            # synthesised from runway_index.dat geometry, with the max weight
            # scaled off the planned runway by field length, so the table shows
            # real alternatives instead of unusable ones.
            # ---------------------------------------------------------------
            # The table holds five runway rows in total: the planned one,
            # its most restrictive intersection, and whatever else scores
            # best. _slots_for_others above owns that budget.
            try:
                _have_ids = {r.get('id', '').upper() for r in valid_runways}
                _full_idx = load_full_runway_index().get(_orig_icao_r.upper(), {})
                _plan_len = float(_base_rwy.get('_full_tora_ft', _base_rwy.get('length', 0)) or 0) \
                            if _base_rwy is not None else 0.0
                _plan_mw  = float(_base_rwy.get('max_weight', 0) or 0) if _base_rwy is not None else 0.0

                if _full_idx and _plan_len > 0 and _plan_mw > 0 and _base_rwy is not None:
                    try:
                        # Raw lbs, matching _plan_mw's own convention below
                        # (read straight off max_weight, not through
                        # safe_weight()) — this used to divide by 1000
                        # here while _plan_mw stayed raw, so min(_mw,
                        # _struct_cap) always picked the ~1000x-too-small
                        # _struct_cap, capping every synthesized runway's
                        # weight down to a near-zero "thousands" value that
                        # then got misread as raw lbs everywhere else in
                        # this file (max_weight is raw lbs universally —
                        # see safe_weight()'s callers at lines ~894/922/1425).
                        _struct_cap = float(xml_root.findtext('weights/max_tow_struct', '0') or 0) \
                                      if xml_root is not None else 0.0
                    except Exception:
                        _struct_cap = 0.0

                    # A runway NOTAM'd closed is not an alternative. It used
                    # to be picked anyway and then stripped further down,
                    # which spent the table's slots on runways nobody could
                    # depart from: at KSFO the picker chose 10L/19L/19R,
                    # both 19s were removed as closed, and the table came
                    # out with three rows instead of five while 28R — open,
                    # and the parallel of the departure runway — never got
                    # a look in. _fc_closed_rwys already has ATIS overrides
                    # applied upstream, so what is left really is shut.
                    _closed_now = {c.upper() for c in (_fc_closed_rwys or set())}
                    _missing = [(rid, geo) for rid, geo in _full_idx.items()
                                if rid not in _have_ids and rid.upper() not in _closed_now
                                and geo.get('tora_ft', 0) > 0]
                    # Longest runways first — they are the useful alternatives.
                    _missing.sort(key=lambda kv: -kv[1]['tora_ft'])

                    # Every missing runway becomes a candidate; the composite
                    # score below does the choosing.
                    #
                    # Cutting the list to the slot count HERE, on length
                    # alone, decided the table before wind was ever
                    # consulted — and a runway ties exactly with its own
                    # reciprocal, so the tie broke on the order they happen
                    # to sit in runway_index.dat. At KSFO that meant 10L
                    # (11864ft) always beat 28R (the same strip, same
                    # length) and 10R always beat 28L, so a westerly day
                    # filled the table with the ends nobody was using while
                    # the departure runway's own parallel never appeared.
                    # Scoring already knows about headwind, ATIS, weight
                    # margin and the reciprocal; it just needs to be given
                    # the candidates.
                    #
                    # Unusable runways still cannot crowd the table out —
                    # _unusable() costs a candidate 1000 points, which is
                    # what keeps PDX from showing two 6000ft strips the
                    # aeroplane cannot depart from.
                    for _rid, _geo in _missing:
                        _syn = dict(_base_rwy)
                        _ratio = _geo['tora_ft'] / _plan_len
                        _mw    = _plan_mw * (_ratio ** 0.5)
                        if _struct_cap > 0:
                            _mw = min(_mw, _struct_cap)
                        _syn['id']              = _rid
                        _syn['length']          = str(int(_geo['tora_ft']))
                        _syn['max_weight']      = round(_mw, 1)
                        _syn['gradient']        = _geo.get('slope', 0.0)
                        if _geo.get('elev'):
                            _syn['elevation']   = _geo['elev']
                        _syn.pop('_full_tora_ft', None)
                        _syn['_synthetic_whole'] = True
                        _other_candidates.append(_syn)
                        _have_ids.add(_rid)
                        LOG.info(f"[RWY-FILL] Added whole runway {_rid} "
                                 f"tora={_geo['tora_ft']:.0f}ft mtow={_mw:.1f}")
            except Exception as _fill_e:
                LOG.debug(f"[RWY-FILL] skipped: {_fill_e}")

            _other_scores = {}
            for _r in _other_candidates:
                _bid = _r.get('id', '').upper()
                try:
                    _mw_k         = float(_r.get('max_weight', 0) or 0)
                    atow_lbs_tmp  = (atow * 1000.0) if isinstance(atow, float) else 0.0
                    _margin_score = max(0.0, (_mw_k * 1000.0 - atow_lbs_tmp) / (_mw_k * 1000.0) * 100.0) \
                                    if _mw_k > 0 else 0.0
                except Exception:
                    _margin_score = 0.0
                _hwc_score = 0.0
                if _atis_wind_dir is not None and _atis_wind_spd is not None:
                    _spd = _atis_wind_gust if _atis_wind_gust else _atis_wind_spd
                    _hwc, _ = _wind_components(_bid, _atis_wind_dir, _spd)
                    if _hwc is not None:
                        _hwc_score = float(_hwc)
                _atis_score  = 50.0 if _atis_confirms_rwy(_bid) else 0.0
                _recip_score = (200.0 if (_plan_recip and _bid == _plan_recip and not _atis_dep_rwys)
                                else 200.0 if (_plan_recip and _bid == _plan_recip
                                               and _atis_confirms_rwy(_plan_recip))
                                else -50.0 if (_plan_recip and _bid == _plan_recip and _atis_dep_rwys)
                                else 0.0)
                _composite = _margin_score + _hwc_score + _atis_score + _recip_score
                if _unusable(_r):
                    _composite -= 1000.0        # keep, but only as a last resort
                if _r.get('_synthetic_whole'):
                    _composite -= 10.0          # prefer real analysed runways
                if _bid not in _other_scores or _composite > _other_scores[_bid]:
                    _other_scores[_bid] = _composite
            # SFO's normal departure alternatives precede reciprocal ends.
            # Closure filtering still applies; never restore a closed candidate.
            _preferred = ('01L', '01R', '28L', '28R') if _orig_icao_r == 'KSFO' else ()
            _ranked_ids = sorted(_other_scores, key=lambda rid: (
                0 if rid in _preferred else 1,
                _preferred.index(rid) if rid in _preferred else 0,
                -_other_scores[rid], rid))
            _top_other_ids = set(_ranked_ids[:_slots_for_others])
            _others = [r for rid in _ranked_ids[:_slots_for_others]
                       for r in _other_candidates if r.get('id', '').upper() == rid]

            LOG.info(f"[RWY-PICK] plan={_plan_rwy} intxn_ids={_n_intxn_ids} "
                     f"slots_for_others={_slots_for_others} others={sorted(_top_other_ids)}")

            # Reserve four whole-runway choices before the optional intersection.
            _first_other_ids = set(_ranked_ids[:3])
            _all_rows = (_plan_entries
                         + [r for r in _others if r.get('id', '').upper() in _first_other_ids]
                         + _intxn_rows
                         + [r for r in _others if r.get('id', '').upper() not in _first_other_ids])
            _seen_ids_final = []
            _final_rows     = []
            for _r in _all_rows:
                _rid = _r.get('id', '').upper()
                if _rid not in _seen_ids_final:
                    _seen_ids_final.append(_rid)
                _final_rows.append(_r)  # Apply the five-ID limit after eligibility.
            valid_runways = _final_rows

            # NOTAM/field-condition closure — final layer. ATIS-confirmed
            # runways were already stripped out of _fc_closed_rwys upstream
            # (ATIS takes precedence), so anything left here is genuinely
            # closed and NOT ATIS-confirmed. plan_rwy/reciprocal are still
            # always retained in valid_runways (downstream row-building
            # assumes the primary runway is present), but flagged loudly.
            if _fc_closed_rwys:
                _protected = {_plan_rwy}
                if _plan_recip:
                    _protected.add(_plan_recip)
                _closable = _fc_closed_rwys - _protected
                if _closable:
                    _before = len(valid_runways)
                    valid_runways = [r for r in valid_runways
                                     if r.get('id', '').upper() not in _closable]
                    LOG.info(f"[FC] Removing closed runways {_closable} "
                             f"({_before - len(valid_runways)} entries dropped)")
                if _fc_closed_rwys & _protected:
                    _atis_display = sorted(_atis_dep_rwys) if _atis_dep_rwys else _atis_dep_rwy
                    LOG.warning(f"[FC] Planned/reciprocal in NOTAM closed set "
                                f"{_fc_closed_rwys & _protected} — retained anyway, but ATIS "
                                f"does NOT confirm it (ATIS active={_atis_display}); "
                                f"plan_rwy={_plan_rwy} may be stale — verify before use")

            # Rebuild runway_lines for synthetic rows
            _line_map = {}
            for ln in runway_lines:
                _lid = ln.split()[0] if ln.split() else ''
                _line_map.setdefault(_lid, []).append(ln)

            _intersection_base_lines = list(_line_map.get(_intersection_runway, []))
            _intersection_lines_by_flap = {}
            for ln in _intersection_base_lines:
                _lp = ln.split()
                if len(_lp) >= 2:
                    _intersection_lines_by_flap.setdefault(_lp[1], ln)

            runway_lines = []
            for _r in valid_runways:
                _rid = _r.get('id', '')
                if _r.get('_synthetic'):
                    _flap_key  = str(_r.get('flaps', '')).strip()
                    _base_line = _intersection_lines_by_flap.get(_flap_key)
                    if _base_line is None and _intersection_base_lines:
                        _base_line = _intersection_base_lines[0]
                    if _base_line:
                        _parts    = _base_line.split()
                        _parts[0] = _rid
                        runway_lines.append(' '.join(_parts))
                        LOG.info(f"[INTXN] Synthetic runway_line for {_rid} flap={_flap_key}: {' '.join(_parts)}")
                    else:
                        LOG.warning(f"[INTXN] No base line found for {_intersection_runway} to clone {_rid}")
                elif _rid in _line_map and _line_map[_rid]:
                    runway_lines.append(_line_map[_rid].pop(0))

            runway_lines = runway_lines[:len(valid_runways)]
        else:
            valid_runways = valid_runways[:5]
            runway_lines  = runway_lines[:5]

        # ===================================================================
        # CALM-WIND REBASE FROM THE TLR TABLES
        # ===================================================================
        # The <takeoff><runway> blocks carry SimBrief's wind-adjusted figures.
        # <tlr_section> carries the calm-wind tables the TPS is built from, at
        # PTOW and at a size-dependent bracket above it. Interpolate those to
        # ATOW and use them; fall back to the estimated credit removal only
        # when a runway is absent from the tables.
        _calm_rows, _calm_frac = {}, 0.0
        try:
            _tlr_text = ""
            if xml_root is not None:
                for _el in xml_root.iter():
                    if _el.text and 'CALM WIND' in _el.text:
                        _tlr_text = _el.text
                        break
            if _tlr_text:
                _surf_now = 'WET' if 'WET' in str(surface).upper() else 'DRY'
                _calm_rows, _calm_frac = interpolate_to_atow(
                    parse_calm_wind_tables(_tlr_text), _surf_now,
                    max(0, (atow - est_tow) * 1000.0)
                    if isinstance(atow, float) and isinstance(est_tow, float) else 0,
                    conservative=is_boeing_737, match_configuration=is_boeing_737)
                if _calm_rows:
                    LOG.info(f"[CALM-TLR] {_surf_now} tables interpolated to ATOW "
                             f"at fraction {_calm_frac:.2f}: {sorted(_calm_rows)}")
        except Exception as _ct_e:
            LOG.debug(f"[CALM-TLR] unavailable: {_ct_e}")

        _line_by_id = {}
        for _ln in runway_lines:
            _p = _ln.split()
            if _p:
                _line_by_id.setdefault(_p[0].upper(), []).append(_ln)

        for _r in valid_runways:
            if '_mw_simbrief' in _r:
                continue
            _r['_mw_simbrief'] = _r.get('max_weight')
            # Preserve SimBrief's original runway MTOW code before calm-table
            # rebasing or later structural/landing-limit display overrides.
            # This source code is the authority for whether the supplied
            # A32F V-speeds are improved-performance speeds.
            _r['_xml_limit_code'] = str(
                _r.get('_xml_limit_code', _r.get('limit_code', '')) or ''
            ).strip().upper()
            _rid_c = str(_r.get('id', '')).upper()
            # Intersections inherit their parent runway's calm row
            _row_c = _calm_rows.get(_rid_c) or _calm_rows.get(_rid_c[:-1])
            # A tailwind runway keeps SimBrief's wind-corrected figures.
            # Substituting the calm-wind TLR row here discarded the tailwind
            # penalty outright — weight, V-speeds and assumed temp all came
            # back as though the runway were calm.
            if _row_c and _is_tailwind(_r):
                LOG.info(f"[WIND] {_rid_c}: {abs(_rwy_hwc(_r))} kt tailwind — keeping "
                         f"SimBrief's wind-corrected data, not the calm-wind row")
                _row_c = None
            if _row_c:
                _r['max_weight'] = float(_row_c['mtow_lb'])
                _r['flex']       = str(_row_c['mt'])
                _r['max_temp']   = str(_row_c['mt'])
                _r['v1']         = str(_row_c['v1'])
                _r['vr']         = str(_row_c['vr'])
                _r['v2']         = str(_row_c['v2'])
                _r['flaps']      = str(_row_c['flp'])
                _r['limit_code'] = {'AFM': 'S'}.get(_row_c['limit'], _row_c['limit'][:1])
                _r['_calm_tlr']  = True
                # Keep the printed line in step with the row
                for _i, _ln in enumerate(runway_lines):
                    _p = _ln.split()
                    if _p and _p[0].upper() == _rid_c and len(_p) >= 8:
                        _p[1], _p[3], _p[4], _p[5], _p[7] = (
                            str(_row_c['flp']), str(_row_c['v1']),
                            str(_row_c['vr']), str(_row_c['v2']), str(_row_c['mt']))
                        runway_lines[_i] = ' '.join(_p)
            else:
                _nw = _no_wind_lbs(_r)
                if _nw is not None:
                    _r['max_weight'] = _nw

        # Apply intersection estimates AFTER calm rebasing, so inherited parent
        # rows cannot overwrite them. Sources include real rows omitted from display.
        _estimate_sources = []
        for _source in _intersection_sources:
            _source = dict(_source)
            _source_line = next((ln for ln in _intersection_lines
                                 if ln.split() and ln.split()[0] == _source.get('id')
                                 and len(ln.split()) >= 8
                                 and ln.split()[1] == str(_source.get('flaps', ''))), None)
            if not _source_line:
                continue
            _sp = _source_line.split()
            _source.update(dict(zip(('bld', 'v1', 'vr', 'v2', 'thr', 'at'), _sp[2:8])))
            _sc = _calm_rows.get(str(_source.get('id', '')).upper())
            if _sc and not _is_tailwind(_source):
                _source.update(v1=str(_sc['v1']), vr=str(_sc['vr']),
                               v2=str(_sc['v2']), at=str(_sc['mt']),
                               flaps=str(_sc['flp']))
            _estimate_sources.append(_source)
        for _i, _line in enumerate(runway_lines):
            _parts = _line.split()
            if len(_parts) < 8:
                continue
            _r = next((r for r in valid_runways
                       if r.get('id') == _parts[0]
                       and str(r.get('flaps', '')) == _parts[1]), None)
            if not _r or not _r.get('_synthetic'):
                continue
            if dispatch_intersection and _parts[0] == dispatch_intersection[0]:
                # The calculator supplies this intersection's solution below.
                _r['length'] = str(dispatch_override['tora_ft'])
                continue
            _base = dict(_r)
            _base.update(dict(zip(('bld', 'v1', 'vr', 'v2', 'thr', 'at'), _parts[2:8])))
            _base['id'] = _plan_rwy
            _base['length'] = _r['_full_tora_ft']
            if not _r.get('_intxn_valid', True):
                _parts[3:6] = ['XXX', 'XXX', 'XXX']
                _r.update(v1='XXX', vr='XXX', v2='XXX', max_weight=0,
                          runway_message='INTXN N/A - RQST NEW TPS',
                          _intersection_unavailable=True)
                runway_lines[_i] = ' '.join(_parts)
                continue
            _estimate = estimate_intersection(_base, _r['length'], _estimate_sources, oat)
            if _estimate:
                _parts[3], _parts[7] = _estimate['v1'], _estimate['at']
                _r.update(v1=_estimate['v1'], flex=_estimate['at'],
                          max_temp=_estimate['at'])
                _r['_intersection_estimate'] = _estimate['source']
                runway_lines[_i] = ' '.join(_parts)
            else:
                _parts[3:6] = ['XXX', 'XXX', 'XXX']
                _r.update(v1='XXX', vr='XXX', v2='XXX', max_weight=0,
                          runway_message='INTXN N/A - RQST NEW TPS',
                          _intersection_unavailable=True)
                runway_lines[_i] = ' '.join(_parts)

        # An intersection whose estimate failed is unavailable too. Omit it
        # from the runway table and let the reserved fourth whole runway fill
        # the slot. Its taxiway group remains in Airport Notes below.
        _kept_rows = []
        _kept_ids = []
        for _r in valid_runways:
            if _r.get('_intersection_unavailable'):
                continue
            _rid = _r.get('id', '')
            if _rid not in _kept_ids:
                if len(_kept_ids) == 5:
                    continue
                _kept_ids.append(_rid)
            _kept_rows.append(_r)
        valid_runways = _kept_rows
        runway_lines = [ln for ln in runway_lines
                        if ln.split() and ln.split()[0] in _kept_ids]

        # Recheck after calm-wind rebasing and intersection eligibility: those
        # can expose a lower limit than the original SimBrief runway entries.
        if isinstance(atow, float) and not is_boeing_737:
            _final_limits = [safe_weight(r.get('_mw_simbrief', r.get('max_weight', 0))
                                        if _wind_applied else r.get('max_weight', 0))
                             for r in valid_runways
                             if str(r.get('id', '')).strip().upper() == _primary_rwy]
            _final_limits = [n for n in _final_limits if n and n > 0]
            if _final_limits:
                _final_atow = _math.floor(min([atow] + _final_limits) * 10 + 1e-8) / 10
                if _final_atow < atow:
                    _old_block = format_airbus_weight_block(_temp_token, est_tow_str,
                        atow_str, est_zfw_str, _fuel_token, taxi_fuel_str, zfw_cg_display,
                        show_zfw_cg=not is_boeing_737)
                    atow = _final_atow
                    atow_str = f'{atow:.1f}'
                    output = output.replace(_old_block, format_airbus_weight_block(
                        _temp_token, est_tow_str, atow_str, est_zfw_str,
                        _fuel_token, taxi_fuel_str, zfw_cg_display,
                        show_zfw_cg=not is_boeing_737), 1)

        # Bump is a last available solution, or the special-airport setting.
        # Use the operator's 1000 lb estimate only on takeoff/climb limits.
        _normal_solution = any(
            not r.get('runway_message')
            and all(str(r.get(k, '')).isdigit() and int(r[k]) > 0 for k in ('v1', 'vr', 'v2'))
            and isinstance(safe_weight(r.get('max_weight')), float)
            and est_tow <= min(n for n in (safe_weight(r['max_weight']), _struct_mtow, _l_limit_tow)
                               if isinstance(n, (int, float)) and n > 0)
            for r in valid_runways
        ) if is_sfp else True
        for _r in valid_runways:
            _r['_b737_bump'] = False
            if not is_sfp or not (is_special_airport or not _normal_solution):
                continue
            _bump_wind_applies = bool(_wind_applied) and _is_parallel_rwy(
                str(_r.get('id', '')), _primary_rwy)
            _base_limit = safe_weight(_r.get('_mw_simbrief', _r.get('max_weight'))
                                      if _bump_wind_applies else _r.get('max_weight'))
            _limit_code = str(_r.get('limit_code', '')).upper()
            if not isinstance(_base_limit, float) or _base_limit <= 0:
                continue
            _new_limit = (bump_limit(_base_limit, _struct_mtow, _l_limit_tow)
                          if _limit_code in ('A', 'AFM', 'C', 'CLB', 'CLIMB', 'F', 'FLD')
                          else _base_limit)
            if not is_special_airport and _new_limit < est_tow:
                continue
            _r.update(_b737_bump=True, _b737_bump_base_limit=_base_limit,
                      _b737_bump_gain_lbs=max(0, round((_new_limit - _base_limit) * 1000)),
                      max_weight=_new_limit * 1000, thr='BUMP', flex='MAX')
        # Keep each printed line tied to its selected configuration.
        for _i, _line in enumerate(runway_lines):
            _parts = _line.split()
            _r = next((r for r in valid_runways if r.get('id') == _parts[0]
                       and str(r.get('flaps')) == _parts[1]), None) if len(_parts) >= 8 else None
            if _r and _r.get('_b737_bump'):
                _parts[6:8] = ['BUMP', 'MAX']
                runway_lines[_i] = ' '.join(_parts)
        _header_bump = any(r.get('_b737_bump') and r.get('id') == _primary_rwy for r in valid_runways)
        if _header_bump:
            _bump_n1 = get_speed_other(icaocode, oat=temp, altitude=_presalt, thrust_rating=27) or {}
            bump_on = _format_737_n1(_bump_n1.get('n1', 'XXX'))
            bump_off = _format_737_n1(_bump_n1.get('n1_pack_off', 'XXX'))
            output = output.replace(f"BLD ON   {n1_pack_on:<6}",
                                    f"BLD ON   {bump_on:<6}", 1)
            output = output.replace(f"BLD OFF  {n1_pack_off}",
                                    f"BLD OFF  {bump_off}", 1)
            n1_pack_on, n1_pack_off = bump_on, bump_off
            output = output.replace(f'{engine_type} {thrust_label} {surface}',
                                    f'{engine_type} 27K BUMP {surface}', 1)

        # ===================================================================
        # FIRST PASS: collect runway row data
        # ===================================================================
        runway_rows = []
        for line in runway_lines:
            parts = line.split()
            rwy, flap, bld, v1, vr, v2, thr, at = (parts + [""] * 8)[:8]

            v1 = v1 if v1.isdigit() and int(v1) > 0 else "XXX"
            vr = vr if vr.isdigit() and int(vr) > 0 else "XXX"
            v2 = v2 if v2.isdigit() and int(v2) > 0 else "XXX"

            apu_status = ('OFF' if bld.upper() == 'ON' else 'ON') if is_airbus else bld

            # ERJ: compute V2+15 and VFS from weight-based lookup
            v215_display = "XXX"
            vfs_display  = "XXX"
            if is_erj:
                try:
                    _v2_int = int(v2)
                    v215_display = str(_v2_int + 15)
                except (ValueError, TypeError):
                    v215_display = "XXX"
                _erj_speed_row = get_speed_other(icaocode, weight=weight_lbs)
                if _erj_speed_row and 'speed' in _erj_speed_row:
                    vfs_display = str(_erj_speed_row['speed'])
                LOG.debug(f"[DBG ERJ] rwy={rwy} V2={v2} V215={v215_display} VFS={vfs_display}")

            ext_display = "XXX"
            if is_md8x:
                try:
                    ext_display = str(int(v2) + 5)
                except (ValueError, TypeError):
                    pass

            # With a wind entered, only the primary runway and its parallels
            # are computed — the rest carry the WIND ADJM message.
            _wind_adjm_row = bool(_wind_applied) and not _is_parallel_rwy(rwy, _primary_rwy)

            matched_rwy        = next((r for r in valid_runways if r['id'] == rwy), None)
            mtow_val           = None
            normal_speed_cap   = None
            original_limit_code = ''
            rwy_message        = ""
            if matched_rwy:
                # Calm by default; the runways the entered wind applies to
                # (primary and parallels) print SimBrief's wind-corrected value.
                if _wind_applied and not _wind_adjm_row and not matched_rwy.get('_b737_bump'):
                    max_w_raw = matched_rwy.get('_mw_simbrief',
                                                matched_rwy.get('max_weight', 0))
                else:
                    max_w_raw = matched_rwy.get('max_weight', 0)
                raw_code    = str(matched_rwy.get('limit_code', '') or '').strip().upper()
                xml_limit_code = str(
                    matched_rwy.get('_xml_limit_code', raw_code) or ''
                ).strip().upper()
                rwy_message = str(matched_rwy.get('runway_message', '') or '').strip()

                _CODE_MAP = {
                    'T': 'T', 'F': 'T', 'S': 'S', 'A': 'A', 'AFM': 'S',
                    'L': 'L', 'D': 'D', 'E': 'E', 'X': 'X', '': '',
                }
                _lookup_code    = raw_code.strip()
                display_code    = _CODE_MAP.get(_lookup_code, _lookup_code[:1] if _lookup_code else '')
                original_limit_code = display_code
                LOG.debug(f"[DBG MTOW] rwy={rwy!r} max_w_raw={max_w_raw!r} "
                          f"raw_code={raw_code!r} xml_limit_code={xml_limit_code!r} "
                          f"-> display_code={display_code!r}")

                try:
                    mtow_val = safe_weight(max_w_raw)
                except Exception:
                    mtow_val = None

                if isinstance(mtow_val, float) and mtow_val > 0:
                    if xml_limit_code in {'A', 'AFM', 'S', 'STRUCT', 'L', 'LDW'}:
                        normal_speed_cap = mtow_val
                    for cap in (_struct_mtow, _l_limit_tow):
                        if cap and 0 < cap < mtow_val:
                            normal_speed_cap = min(normal_speed_cap or cap, cap)

                if (show_landing_limit and _l_limit_tow is not None
                        and isinstance(mtow_val, float)):
                    if _l_limit_tow < mtow_val:
                        _orig_mtow   = mtow_val
                        mtow_val     = round(_l_limit_tow, 1)
                        display_code = 'L'
                        LOG.debug(f"[DBG L-LIMIT] {rwy}: L_limit={_l_limit_tow:.1f} < mtow={_orig_mtow:.1f} -> override to L")
                    else:
                        LOG.debug(f"[DBG L-LIMIT] {rwy}: L_limit={_l_limit_tow:.1f} >= mtow={mtow_val:.1f} -> no L override")

                try:
                    mtow = f"{mtow_val:.1f}{display_code}" if isinstance(mtow_val, float) else ""
                except Exception:
                    mtow = ""
            else:
                mtow = ""

            _MSG_MAP = {
                'PTOW EXCEEDS MTOW ALL FLAPS': 'PTOW EXCEEDS MTOW ALL FLAPS',
                # 30 chars exactly, which is what the AT/MTOW columns leave
                # for a message. The dash loses its surrounding spaces to get
                # there, matching WIND ADJM-CALL directly below.
                'PTOW EXCEEDS MTOW':           'PTOW EXCEEDS MTOW-RQST NEW TPS',
                'FLAP N/A':                    'FLAP N/A THIS RWY-RQST NEW TPS',
                'WIND ADJ':                    'WIND ADJM-CALL LOADS OR COMPUTE DATA',
                'WIND ADJM':                   'WIND ADJM-CALL LOADS OR COMPUTE DATA',
                'INTXN N/A':                    'INTXN N/A-RQST NEW TPS',
            }
            if rwy_message:
                for key, display in _MSG_MAP.items():
                    if key in rwy_message.upper():
                        rwy_message = display
                        break

            at_display           = ""
            at_override_occurred = False
            at_numeric           = None
            if at and "TOGA" not in str(at).upper():
                try:
                    temp_val = float(re.sub(r"[^0-9.-]", "", str(at)))
                    if temp_val < 100:
                        at_numeric = temp_val
                except (ValueError, TypeError):
                    pass

            _max_thrust_codes    = {'T', 'S', 'A'}
            _code_requires_max_thrust = original_limit_code in _max_thrust_codes
            _is_l_limited        = (display_code == 'L') if matched_rwy else False

            # SimBrief may supply improved A32F speeds even when they are not
            # required. Only the untouched XML runway MTOW code proves that
            # improved performance was selected. FLD is SimBrief's source
            # code and X is the corresponding TPS suffix.
            _source_improved = matched_rwy is not None and xml_limit_code in {'FLD', 'X'}
            _improved = is_airbus and _source_improved
            _row_bump = bool(matched_rwy and matched_rwy.get('_b737_bump'))
            if _row_bump:
                at_display = 'MAX-SPCL' if is_special_airport else 'MAX-WT'
                at_override_occurred = True
                at_numeric = None
            elif _improved:
                at_display = 'MAX-IMP'
                at_override_occurred = True
                apu_status = 'ON'
            elif _code_requires_max_thrust and mtow_val and isinstance(atow, float) and atow > mtow_val:
                at_display           = "MAX-WT"
                at_override_occurred = True
            elif "TOGA" in str(at).upper():
                at_display           = "MAX-WT"
                at_override_occurred = True
            elif is_special_airport:
                at_display           = "MAX-SPCL"
                at_override_occurred = True
                LOG.debug(f"[DBG] Special airport detected: {airport_code}")
            elif oat is not None and at_numeric is not None and abs(oat - at_numeric) <= 5:
                at_display           = "MAX-TEMP"
                at_override_occurred = True
            elif at_numeric is not None:
                at_display = f"{int(at_numeric)}C"
            else:
                at_display           = "MAX-WT"
                at_override_occurred = True

            # Unless the original XML MTOW code explicitly proves improved
            # performance, replace SimBrief's A32F speeds with the normal AOM
            # schedule. Later L/S/etc. display suffixes do not change this.
            if matched_rwy is not None and _aom_family and (at_numeric is not None or at_override_occurred) \
                    and not _improved \
                    and isinstance(atow, float) and isinstance(mtow_val, float):
                _aom = lookup_aom_speeds(
                    _aom_family, surface, flap, est_tow * 1000.0,
                    _presalt, float(temp) if at_override_occurred else at_numeric)
                if _aom:
                    v1, vr, v2 = str(_aom['v1']), str(_aom['vr']), str(_aom['v2'])
                    LOG.info(f"[A32F-AOM] {rwy}: {_aom_family} CONF {flap} "
                             f"PTOW={est_tow:.1f} PA={_presalt} SAT={float(temp) if at_override_occurred else at_numeric:g} "
                             f"-> {v1}/{vr}/{v2} (AOM page {_aom['source_page']})")

            # The sheet says TO and TO-1. SimBrief writes the derates as
            # D-TO1/D-TO2, which are the same ratings written differently,
            # so the label is normalised rather than printed raw. Anything
            # not of that family — TOGA, FLEX, an Airbus label — is left
            # exactly as it came.
            _thr_norm = thr.upper().strip().replace(' ', '')
            if _thr_norm.startswith('D-'):
                _thr_norm = _thr_norm[2:]
            _thr_norm = _thr_norm.replace('-', '')
            thr_display = {'TO1': 'TO-1', 'TO2': 'TO-2', 'TO': 'TO'}.get(_thr_norm, thr)

            # ERJ thrust label mapping: SimBrief XML value -> TPS display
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
            _thr_upper = thr.upper().strip()
            if is_erj and _thr_upper in _ERJ_THR_MAP:
                thr_display = _ERJ_THR_MAP[_thr_upper]

            if is_md8x:
                if at_override_occurred:
                    thr_display = f"{epr_max:.2f}" if isinstance(epr_max, (int, float)) else str(epr_max)
                else:
                    if at_numeric is not None:
                        epr_takeoff_data = get_speed_other(
                            icaocode, oat=temp, altitude=alt_val, assumed_temp=int(at_numeric))
                        if epr_takeoff_data and 'epr' in epr_takeoff_data:
                            thr_display = f"{epr_takeoff_data['epr']:.2f}"
                        else:
                            thr_display = f"{epr_max:.2f}" if isinstance(epr_max, (int, float)) else str(epr_max)
                    else:
                        thr_display = f"{epr_max:.2f}" if isinstance(epr_max, (int, float)) else str(epr_max)

            elif is_boeing_737:
                _row_rating = 27 if _row_bump else thrust_rating(thr)
                if _row_rating == 27 and not _row_bump:
                    _row_rating = 26
                _row_n1 = (get_reduced_thrust_n1(
                    icaocode, _row_rating, at_numeric, _presalt, oat=temp)
                    if at_numeric is not None and not at_override_occurred and not _row_bump
                    else get_speed_other(icaocode, oat=temp, altitude=_presalt,
                                         thrust_rating=_row_rating))
                # For a dry standard simulator 737 with a binding landing or
                # structural cap, use the normal schedule for the existing
                # configuration. The printed row also supplies PACKET speeds.
                if (icaocode in ('B738', 'B38M') and not is_sfp and surface == 'DRY'
                        and matched_rwy and not _row_bump and not anti_ice_on
                        and not rwy_message and not _wind_adjm_row
                        and not matched_rwy.get('_synthetic')
                        and not matched_rwy.get('_base_runway_id')
                        and all(speed != 'XXX' for speed in (v1, vr, v2))
                        and normal_speed_cap is not None
                        and isinstance(est_tow, float) and 0 < est_tow <= normal_speed_cap
                        and _row_n1):
                    try:
                        normal_pa = (float(matched_rwy['elevation'])
                                     + (29.92 - float(matched_rwy.get('qnh', _qnh))) * 1000.0)
                        normal_speeds = lookup_b737_fppm_speeds(
                            thr, est_tow * 1000.0, normal_pa, temp,
                            slope_percent=matched_rwy.get('gradient', matched_rwy.get('slope', 0)),
                            headwind_kts=(_rwy_hwc(matched_rwy)
                                          if _wind_applied or _is_tailwind(matched_rwy) else 0),
                            assumed_temp_c=None if at_override_occurred else at_numeric,
                            configuration=flap)
                    except (OSError, KeyError, TypeError, ValueError):
                        normal_speeds = None
                    if normal_speeds:
                        v1, vr, v2 = (str(normal_speeds[key]) for key in ('v1', 'vr', 'v2'))
                        LOG.info('[B737-NORMAL] %s flap %s: %s/%s/%s', rwy, flap, v1, vr, v2)
                if not _row_n1:
                    _row_n1 = get_speed_other(icaocode, oat=temp, altitude=_presalt,
                                              thrust_rating=_row_rating)
                thr_display = str((_row_n1 or {}).get(
                    'n1_pack_off' if str(bld).upper() == 'OFF' else 'n1', 'XXX'))

            elif is_airbus or is_75_76 or is_md11:
                # The column holds the bare setting (83.6 / 1.69), not a
                # rating name — the AT column says whether a flex temp was
                # used, and on the 75/76 the header already names TO or TO1.
                # This branch was Airbus-only, so a 757 fell through it
                # entirely and printed its rating where its EPR belonged.
                # Per the A32F AOM the column holds the bare setting (83.6),
                # not a "FLEX 83.6" label — the AT column alongside it already
                # says whether a flex temp was used. TOGA is read from the
                # TOGA grid at actual OAT, FLEX from the flex grid at the
                # assumed temp. Unavailable thrust is rendered as XXX; zero is
                # a numerical setting and must never stand in for missing data.
                _is_toga = at_override_occurred or at_display.startswith("MAX")
                _fx_temp = None if _is_toga else (int(at_numeric) if at_numeric is not None else None)
                # bld is this runway's own bleed field from the TLR line —
                # "OFF" meaning the takeoff was analysed without engine
                # bleed air, which is the manual's packs-off case. Stated
                # rather than assumed silently: if that mapping is wrong,
                # this is the one line to change.
                # thr is this runway's <thrust_setting> from the TLR —
                # "D-TO1" when the analysis used the first derate. bld is
                # <bleed_setting>: ON means engine bleeds on, which is the
                # manual's packs-on base case, so OFF is its packs-off
                # correction.
                _fx = get_tps_thrust(icaocode, engine_designation, temp, alt_val,
                                         assumed_temp=_fx_temp,
                                         derate=derate_from_thrust_setting(thr),
                                         apu_on=(apu_status == 'ON'),
                                         packs_off=(str(bld).strip().upper() == 'OFF'),
                                         anti_ice='engine' if anti_ice_on else None)
                if _fx and _fx.get('engine_fallback'):
                    _engine_fallbacks.add(_fx['substituted_engine'])
                if _fx and _fx.get('full_to_fallback'):
                    at_display = f'{float(temp):g}C'
                    at_numeric = None
                    at_override_occurred = True
                    if matched_rwy is not None:
                        matched_rwy['_full_to_fallback'] = True
                if _thr_param:
                    _fd = 2 if _thr_param == 'EPR' else 1
                    if _fx:
                        thr_display = f"{_fx['value']:.{_fd}f}"
                        # A grid that was never transcribed from a manual is
                        # marked ON THE NUMBER, not just in a footnote: an
                        # unmarked provisional value is indistinguishable
                        # from a verified one at a glance, which is exactly
                        # how 07L's borrowed row went unnoticed.
                        if _fx.get('provisional'):
                            thr_display += "*"
                            _provisional_thr = True
                    else:
                        # Applies equally to Airbus, 757/767 and MD-11. A
                        # missing lookup is not a zero thrust setting.
                        thr_display = "XXX"
                else:
                    thr_display = "TOGA" if _is_toga else "FLEX"

            elif is_erj:
                # ERJ: apply same thrust label mapping as raw passthrough above
                thr_display = _ERJ_THR_MAP.get(_thr_upper, thr_display)

            else:
                # Normalise TO1/TO2/TO3 → TO-1/TO-2/TO-3
                _thr_norm = re.sub(r'^(TO)([123])$', r'\1-\2', thr.upper().strip())
                if _thr_norm != thr:
                    thr_display = _thr_norm
                _derate_values = {"TO", "TO1", "TO2", "TO3", "TO-1", "TO-2", "TO-3", "ATO"}
                if at_override_occurred and thr.upper().strip() not in _derate_values:
                    thr_display = "TOGA"

            def _is_no_data(val):
                if val is None:
                    return True
                if str(val).strip() in ('', '0', 'XXX', 'XX', '---'):
                    return True
                try:
                    return float(val) == 0.0
                except (ValueError, TypeError):
                    return False

            if not rwy_message:
                if (isinstance(est_tow, float) and isinstance(mtow_val, float)
                        and mtow_val > 0 and est_tow > mtow_val):
                    rwy_message = 'PTOW EXCEEDS MTOW - RQST NEW TPS'
                v1_bad   = _is_no_data(v1)
                v2_bad   = _is_no_data(v2)
                mtow_bad = _is_no_data(mtow_val)
                if v1_bad and v2_bad and mtow_bad:
                    rwy_message = 'PTOW EXCEEDS MTOW ALL FLAPS'
                elif v1_bad and v2_bad:
                    rwy_message = 'PTOW EXCEEDS MTOW - RQST NEW TPS'
                elif mtow_bad:
                    rwy_message = 'FLAP N/A THIS RWY - RQST NEW TPS'

            if not mtow and rwy_message and xml_root is not None:
                _struct_raw = xml_root.findtext('weights/max_tow_struct', '0') or '0'
                _struct_w   = safe_weight(float(_struct_raw))
                if isinstance(_struct_w, float):
                    mtow = f"{_struct_w:.1f}S"
                    LOG.debug(f"[DBG MTOW-FALLBACK] {rwy}: using max_tow_struct={_struct_w:.1f}S")

            try:
                flap_int = int(float(flap))
                flap_fmt = f"{flap_int:02d}" if 0 < flap_int <= 9 else str(flap_int)
            except Exception:
                flap_fmt = flap

            runway_rows.append({
                'rwy': rwy, 'flap': flap, 'flap_fmt': flap_fmt,
                'apu_status': apu_status, 'v1': v1, 'vr': vr, 'v2': v2,
                'ext_display': ext_display,
                'wind_adjm': _wind_adjm_row,
                'v215_display': v215_display, 'vfs_display': vfs_display,
                'thr_display': thr_display, 'at_display': at_display,
                'thrust_rating_k': _row_rating if is_boeing_737 else None,
                'bump': _row_bump if is_boeing_737 else False,
                'thrust_mode': 'TO' if is_75_76 else ('BUMP' if _row_bump else thr),
                'bump_gain_lbs': matched_rwy.get('_b737_bump_gain_lbs', 0) if matched_rwy else 0,
                'mtow': mtow, 'rwy_message': rwy_message,
            })

        # ===================================================================
        # SECOND PASS: only flag a documented, better alternate flap choice.
        # ===================================================================
        from copy import deepcopy
        all_configuration_rows = deepcopy(runway_rows)
        if is_airbus and runway_rows and ENFORCE_AIRBUS_PRIMARY_FLAP:
            def flex_score(candidate):
                try:
                    return float(candidate['at_display'].removesuffix('C'))
                except (ValueError, TypeError):
                    return float('-inf')
            primary_choices = [r for r in runway_rows
                               if r['rwy'] == runway_rows[0]['rwy'] and not r['rwy_message']]
            flex_choices = [r for r in primary_choices if flex_score(r) > float('-inf')]
            if flex_choices:
                primary = max(flex_choices, key=flex_score)
            else:
                primary = next((r for r in primary_choices
                                if str(r['flap']).lstrip('0') == '2'),
                               primary_choices[0] if primary_choices else runway_rows[0])
            primary_flap = primary['flap']
            selected_rows = []
            for rid in dict.fromkeys(r['rwy'] for r in runway_rows):
                choices = [r for r in runway_rows if r['rwy'] == rid]
                same = [r for r in choices if r['flap'] == primary_flap]
                if same:
                    row = same[0]
                    if rid != primary['rwy'] and any(
                            c['flap'] != primary_flap and not c['rwy_message']
                            and flex_score(c) > flex_score(row) for c in choices):
                        row['flap_fmt'] += '*'
                else:
                    row = dict(choices[0], flap=primary_flap,
                        flap_fmt=primary['flap_fmt'],
                        mtow='',
                        rwy_message='FLAP N/A THIS RWY-RQST NEW TPS')
                selected_rows.append(row)
            runway_rows = selected_rows

        # Once per pasted result. Every figure below — flex, N1/EPR, the SFP
        # bump test — depends on that result's own OAT, QNH and assumed temp,
        # so it cannot be computed once and shared across runways.
        for dispatch_override, dispatch_intersection in _dispatch_targets:
            n1 = rating = None
            landing_limit_lb = round(_l_limit_tow * 1000) if _l_limit_tow else None
            mtow_lb = min(dispatch_override['limit_lb'], landing_limit_lb or dispatch_override['limit_lb'])
            improved = (
                is_sfp and dispatch_override['thrust'] in ('TO', 'D-TO', '26K')
                and dispatch_override['assumed_temp_c'] is None
                and 0 <= mtow_lb - dispatch_override['weight_lb'] <= 2000
            )
            if is_boeing_737:
                mode = 'BUMP' if improved else dispatch_override['thrust']
                if re.fullmatch(r'(?:D-)?TO(?:-?[12]|B)?|22K|24K|26K|27K|BUMP', mode):
                    rating = thrust_rating(mode)
                    qnh = float(dispatch_override['qnh'])
                    if qnh > 100:
                        qnh /= 33.8638867
                    pa = dispatch_override['elevation_ft'] + (29.92 - qnh) * 1000
                    oat = dispatch_override['oat_c']
                    assumed = dispatch_override['assumed_temp_c']
                    setting = (get_speed_other(icaocode, oat=oat, altitude=pa, thrust_rating=rating)
                               if assumed is None else
                               get_reduced_thrust_n1(icaocode, rating, assumed, pa, oat=oat))
                    n1 = (setting or {}).get('n1_pack_off' if dispatch_override['bleeds'] == 'OFF' else 'n1')
                    previous_label = '27K BUMP' if _header_bump else thrust_label
                    selected_label = '27K BUMP' if rating == 27 else (
                        f'{rating}K' if icaocode == 'B738' else rating_labels[rating])
                    output = output.replace(f'{engine_type} {previous_label} {surface}',
                                            f'{engine_type} {selected_label} {surface}', 1)
                    max_setting = get_speed_other(icaocode, oat=temp, altitude=_presalt, thrust_rating=rating)
                    if max_setting:
                        max_on = _format_737_n1(max_setting.get('n1', 'XXX'))
                        max_off = _format_737_n1(max_setting.get('n1_pack_off', 'XXX'))
                        output = output.replace(f"BLD ON   {n1_pack_on:<6}", f"BLD ON   {max_on:<6}", 1)
                        output = output.replace(f"BLD OFF  {n1_pack_off}\n", f"BLD OFF  {max_off}\n", 1)
                        n1_pack_on, n1_pack_off = max_on, max_off
            epr = None
            thrust_provisional = False
            if is_75_76 and _thr_param:
                qnh = float(dispatch_override['qnh'])
                if qnh > 100:
                    qnh /= 33.8638867
                pa = dispatch_override['elevation_ft'] + (29.92 - qnh) * 1000
                setting = get_tps_thrust(
                    icaocode, engine_designation, dispatch_override['oat_c'], pa,
                    assumed_temp=dispatch_override['assumed_temp_c'],
                    packs_off=dispatch_override['bleeds'] == 'OFF',
                    anti_ice='engine' if dispatch_override['anti_ice'] != 'OFF' else None)
                if setting:
                    if setting['param'] == 'EPR':
                        epr = setting['value']
                    else:
                        n1 = setting['value']
                if _thr_param == 'EPR' and dispatch_override.get('epr') is not None:
                    epr = dispatch_override['epr']
            if not is_boeing_737 and not is_75_76 and thr_column_label in ('N1', 'EPR'):
                qnh = float(dispatch_override['qnh'])
                if qnh > 100:
                    qnh /= 33.8638867
                pa = dispatch_override['elevation_ft'] + (29.92 - qnh) * 1000
                setting = get_tps_thrust(
                    icaocode, engine_designation, dispatch_override['oat_c'], pa,
                    assumed_temp=dispatch_override['assumed_temp_c'],
                    derate=derate_from_thrust_setting(dispatch_override['thrust']),
                    apu_on=is_airbus and dispatch_override['bleeds'] == 'OFF',
                    packs_off=dispatch_override['bleeds'] == 'OFF',
                    anti_ice='engine' if dispatch_override['anti_ice'] != 'OFF' else None)
                if setting and setting.get('param') == thr_column_label:
                    thrust_provisional = bool(setting.get('provisional'))
                    if thr_column_label == 'N1':
                        n1 = setting['value']
                    else:
                        epr = setting['value']
            override_kwargs = dict(airbus=is_airbus, thrust_column=thr_column_label, n1=n1, rating=rating, epr=epr, thrust_provisional=thrust_provisional,
                                   thrust_mode='TO' if is_75_76 else None,
                                   full_thrust_at=('MAX-IMP' if improved else
                                                   'MAX-SPCL' if is_special_airport else 'MAX-WT'),
                                   landing_limit_lb=landing_limit_lb,
                                   show_landing_limit=show_landing_limit,
                                   intersection=dispatch_intersection)
            runway_rows = replace_runway(runway_rows, dispatch_override, xml_root, **override_kwargs)
            all_configuration_rows = replace_runway(all_configuration_rows, dispatch_override,
                                                    xml_root, **override_kwargs)
            if rating is not None:
                _match_b737_runway_rating(runway_rows, icaocode, mode, rating, _presalt, temp)
                _match_b737_runway_rating(all_configuration_rows, icaocode, mode, rating, _presalt, temp)

        # The loop above leaves these on the LAST result; everything below is a
        # property of the sheet rather than of a row, so restore the primary.
        dispatch_override = _dispatch_all[0] if _dispatch_all else None
        dispatch_intersection = _dispatch_targets[0][1] if _dispatch_targets else None

        # A full-length runway with no solution at the sheet's rating reads
        # RQST NEW TPS. When its own intersection HAS a solution, use that
        # instead of leaving the runway blank: the intersection figures were
        # computed on less runway, so they are conservative on the full length
        # — never the other way round. The substitution is declared in AIRPORT
        # NOTES rather than left to look like native full-length data.
        _intxn_fallbacks = []
        if _dispatch_targets:
            _copy_keys = ('flap', 'flap_fmt', 'apu_status', 'v1', 'vr', 'v2',
                          'v215_display', 'ext_display', 'vfs_display', 'thr_display',
                          'thrust_mode', 'thrust_rating_k', 'bump', 'bump_gain_lbs',
                          'at_display', 'mtow', 'effective_limit_lb',
                          'effective_limit_code', 'dispatch_override')
            for _scenario, _resolved in _dispatch_targets:
                if not _resolved:
                    continue
                _intxn_id, _base_id = _resolved[0], _scenario['runway']
                for _rows in (runway_rows, all_configuration_rows):
                    _source = next((r for r in _rows if r['rwy'] == _intxn_id), None)
                    if _source is None or _source.get('rwy_message'):
                        continue
                    for _row in _rows:
                        if _row['rwy'] != _base_id or _row.get('rwy_message') != 'RQST NEW TPS':
                            continue
                        _row.update({k: _source[k] for k in _copy_keys if k in _source})
                        _row['rwy_message'] = ''
                        _row['dispatch_intersection'] = _source.get('dispatch_intersection')
                        if (_base_id, _intxn_id) not in _intxn_fallbacks:
                            _intxn_fallbacks.append((_base_id, _intxn_id))
            for _base_id, _intxn_id in _intxn_fallbacks:
                LOG.info(f"[TPS] {_base_id} has no solution at this rating — showing "
                         f"{_intxn_id} intersection data, which is conservative on the "
                         f"full length")

        if dispatch_override and is_boeing_737 and isinstance(atow, float) and isinstance(est_tow, float):
            limits = []
            for row in runway_rows:
                if row['rwy_message'] or row.get('wind_adjm') or not re.fullmatch(r'\d{2}[LRC]?', row['rwy']):
                    continue
                limit = re.match(r'\d+(?:\.\d+)?', row['mtow'])
                if limit and float(limit[0]) >= max(est_tow, dispatch_override['weight_lb'] / 1000):
                    limits.append(float(limit[0]))
            capped = min([atow] + limits)
            old = format_airbus_weight_block(_temp_token, est_tow_str, atow_str,
                est_zfw_str, _fuel_token, taxi_fuel_str, zfw_cg_display, show_zfw_cg=False)
            atow_str = f'{capped:.1f}'
            output = output.replace(old, format_airbus_weight_block(
                _temp_token, est_tow_str, atow_str, est_zfw_str, _fuel_token,
                taxi_fuel_str, zfw_cg_display, show_zfw_cg=False), 1)
        elif (is_airbus or is_boeing_737) and runway_rows and not any(
                not row['rwy_message'] and row['at_display'].endswith('C')
                for row in runway_rows):
            old = format_airbus_weight_block(_temp_token, est_tow_str, atow_str,
                est_zfw_str, _fuel_token, taxi_fuel_str, zfw_cg_display,
                show_zfw_cg=not is_boeing_737)
            output = output.replace(old, format_airbus_weight_block(
                _temp_token, est_tow_str, atow_str, est_zfw_str, _fuel_token,
                taxi_fuel_str, zfw_cg_display, flex_available=False,
                show_zfw_cg=not is_boeing_737), 1)
            if is_boeing_737:
                atow_str = 'N/A'

        # ===================================================================
        # OUTPUT PASS
        # ===================================================================
        if is_md11:
            speeds = (speed_data_dict or {}).get('speed', {})
            md11_speeds = md11_reference_speeds(runway_rows, speeds)
            output += format_md11_speed_block(cg_display, md11_speeds) + "\n\n"
        output += runway_heading + "-" * runway_rule_width + "\n"

        for row in runway_rows:
            rwy          = row['rwy']
            flap_fmt     = row['flap_fmt']
            apu_status   = row['apu_status']
            v1           = row['v1']
            vr           = row['vr']
            v2           = row['v2']
            ext_display  = row['ext_display']
            v215_display = row['v215_display']
            vfs_display  = row['vfs_display']
            thr_display  = row['thr_display']
            if is_boeing_737:
                thr_display = _format_737_n1(thr_display)
            at_display   = row['at_display']
            mtow         = row['mtow']
            rwy_message  = row['rwy_message']

            if row.get('wind_adjm'):
                output += f"{rwy:<5} {WIND_ADJM_MSG}\n"
                output += "-" * runway_rule_width + "\n"
                continue

            if rwy_message:
                msg_field   = f"{rwy_message:<33}"
                mtow_suffix = f"{mtow:<6}" if mtow else ""
                if is_erj:
                    output += f"{rwy:<5} {flap_fmt:<5} {msg_field}{mtow_suffix}\n"
                elif is_airbus:
                    # The shared format below belongs to the non-Airbus table,
                    # whose MTOW sits at col 50. Using it here put MTOW in a
                    # third column, so one Airbus table could show it at 45,
                    # 47 and 50 on consecutive rows. This keeps every Airbus
                    # row's MTOW in the same place a normal row puts it.
                    output += format_airbus_tps_message(
                        rwy, flap_fmt, apu_status, rwy_message, mtow) + "\n"
                else:
                    output += f"{rwy:<5} {flap_fmt:<5} {apu_status:<4} {msg_field}{mtow_suffix}\n"
            elif is_erj:
                # ERJ: V1 VR V2 V215 VFS   ATO   MTOW  (no BLD, no AT)
                output += (f"{rwy:<5} {flap_fmt:<5} {v1:>3} {vr:>3} {v2:>3} {v215_display:>4} "
                           f"{vfs_display:>4}   {thr_display:<6}   {mtow:<6}\n")
            elif is_md8x:
                output += (format_md8x_tps_row(
                    rwy, flap_fmt, apu_status, thr_display,
                    v1, vr, v2, ext_display, at_display, mtow) + "\n")
            else:
                output += (format_airbus_tps_row(
                    rwy, flap_fmt, apu_status, thr_display,
                    v1, vr, v2, at_display, mtow) + "\n") if is_airbus else \
                         f"{rwy:<5} {flap_fmt:<5} {apu_status:<4} {v1:>3} {vr:>3} {v2:>3}   {thr_display:<7} {at_display:<8}   {mtow:<6}\n"
            output += "-" * runway_rule_width + "\n"

        # Not printed on the sheet — the * on the value is the whole marker.
        # Kept in the log so a release built from an unverified grid is still
        # identifiable after the fact.
        if _engine_fallbacks:
            output += '* N1 APPROX: SUBSTITUTE ' + ', '.join(sorted(_engine_fallbacks)) + ' TABLE\n'
        if _provisional_thr:
            LOG.info(f"[THRUST] {thr_column_label} values on this sheet came from a "
                     f"provisional grid ({icaocode}/{_eng_family})")

        # ===================================================================
        # AIRPORT NOTES (intersections + EFP)
        # ===================================================================
        _notes_lines = []
        if dispatch_intersection:
            identifier, taxiway = dispatch_intersection
            _notes_lines.append(f" {identifier} CALCULATED FROM TXWY {taxiway}.\n")
        # Say so on the sheet wherever a full-length row is showing its
        # intersection's figures, so nobody reads them as full-length data.
        for _base_id, _intxn_id in _intxn_fallbacks:
            _notes_lines.append(f" RWY {_base_id} SHOWS {_intxn_id} INTXN DATA.\n")

        # ---- Engine-out (special engine-failure) procedures -----------------
        # ENGINEFAILPROC is keyed on ICAO; `sta` is the IATA code, so the
        # lookup must be done with the origin ICAO or it silently never
        # matches and the EFP note is dropped from AIRPORT NOTES.
        _efp_icao = ""
        if xml_root is not None:
            _efp_icao = (xml_root.findtext('origin/icao_code') or '').strip().upper()
        if not _efp_icao and sta and sta != 'ERR':
            _efp_icao = ('K' + sta) if len(sta) == 3 else sta

        airport_altitudes = get_airport_specific_altitudes(_efp_icao, max_elevation)
        if not airport_altitudes or 'EFP' not in airport_altitudes:
            _alt_try = get_airport_specific_altitudes(sta, max_elevation)
            if _alt_try and 'EFP' in _alt_try:
                airport_altitudes = _alt_try

        _efp_raw = (airport_altitudes or {}).get('EFP', "") or ""
        if _efp_raw:
            _efp_raw = _efp_raw.replace('ENGINE FAILURE', 'ENGINE-FAILURE')
            _EFP_HDR = 'SPECIAL ENGINE-FAILURE PROCEDURES'
            for _seg in [x.strip() for x in _efp_raw.split('\n') if x.strip()]:
                if _seg.upper().startswith(_EFP_HDR):
                    _rest = _seg[len(_EFP_HDR):].strip()
                    _notes_lines.append(f" {_EFP_HDR}\n")
                    if _rest:
                        if not _rest.endswith('.'):
                            _rest += '.'
                        for _w in textwrap.wrap(_rest, 56):
                            _notes_lines.append(f" {_w}\n")
                else:
                    for _w in textwrap.wrap(_seg, 56):
                        _notes_lines.append(f" {_w}\n")

        # Intersection notes are suppressed for E-jet family
        if xml_root is not None and _INTXN_AVAILABLE and not _is_ejet:
            _orig_icao  = (xml_root.findtext('origin/icao_code') or '').strip().upper()
            _idx        = load_runway_index()
            _seen_rwy_notes = set()
            _rwy_note_order = []
            for _r in valid_runways:
                _rid = _r.get('id', '').upper()
                if _r.get('_synthetic'):
                    continue
                if _rid not in _seen_rwy_notes:
                    _seen_rwy_notes.add(_rid)
                    _rwy_note_order.append(_rid)

            for _note_rwy in _rwy_note_order:
                _rwy_entries = [r for r in valid_runways
                                if r.get('id', '').upper() == _note_rwy and not r.get('_synthetic')]
                if not _rwy_entries:
                    continue
                # Use _full_tora_ft if the caller injected it (intersection departure case)
                _full_tora   = float(_rwy_entries[0].get('_full_tora_ft',
                                     _rwy_entries[0].get('length', 0)) or 0)
                _dist_reject = min(float(r.get('distance_reject', 0) or 0) for r in _rwy_entries)
                LOG.info(f"[INTXN-NOTES] {_note_rwy} tora={_full_tora:.0f} dist_reject={_dist_reject:.0f}")
                if _full_tora <= 0:
                    continue
                _grps = get_intersection_groups(_orig_icao, _note_rwy, _full_tora, _dist_reject, _idx)
                _usable_grps = usable_intersection_groups(_grps)
                if _usable_grps:
                    _notes_lines.append(f" RWY {_note_rwy} INTXN TAKEOFFS...\n")
                    for _g in _usable_grps:
                        _txwy = '/'.join(_g['taxiways'])
                        _notes_lines.append(f"  {_g['id']} FROM TXWY {_txwy}.\n")

        if _notes_lines:
            output += "********** AIRPORT NOTES *************************************\n"
            for _nl in _notes_lines:
                output += _nl
            output += "\n"

        # ===================================================================
        # AIRPORT ANALYSIS DATA
        # ===================================================================
        analysis_scenarios = []
        if valid_runways:
            output += "****** AIRPORT ANALYSIS DATA *********************************\n"

            PRE      = 20      # label field width (CONF APU LIMIT C)
            CW       = 6       # per-runway column width
            MAX_RWYS = 5
            SEPW     = 55      # fixed rule width used by the FOS printout

            def _fmt_conf(flap_val):
                s = str(flap_val).strip()
                try:
                    n = int(float(s))
                    return f"{n:02d}" if 0 < n <= 9 else str(n)
                except Exception:
                    return s

            def _sep(n):
                return "-" * SEPW + "\n"

            def _div(n):
                return ("   " + "- " * ((SEPW - 3) // 2)).rstrip() + "\n"

            def _fmt_slope(sv):
                try:
                    sf = float(sv) if sv is not None else 0.0
                    if sf == 0.0:
                        return ".0"
                    s = f"{sf:.1f}"
                    if s.startswith("0."):    s = s[1:]
                    elif s.startswith("-0."): s = "-" + s[2:]
                    return s
                except Exception:
                    return "x.x"

            try:
                _struct_raw      = xml_root.findtext('weights/max_tow_struct', '0') or '0'
                struct_wt_limit  = safe_weight(float(_struct_raw))
                struct_wt_limit  = struct_wt_limit if isinstance(struct_wt_limit, float) else 0.0
            except Exception:
                struct_wt_limit  = 0.0
            struct_str = f"{struct_wt_limit:.1f}" if struct_wt_limit > 0 else "0.0"
            output += f"\n   STRUCT WT LIMIT {struct_str}\n\n"

            def _cap_wt(val_thou):
                if isinstance(val_thou, float) and struct_wt_limit > 0:
                    return min(val_thou, struct_wt_limit)
                return val_thou

            eo_afl_int = 0
            if airport_altitudes:
                try:
                    eo_afl_int = int(float(airport_altitudes.get('eo_acc', '0')))
                except Exception:
                    pass

            TEMP_PENALTY = 0.3
            _OD = collections.OrderedDict

            unique_rwy_by_id = {}
            for r in valid_runways:
                rid = r.get('id', 'XX')
                if rid not in unique_rwy_by_id:
                    unique_rwy_by_id[rid] = r

            conf_groups = _OD()
            for r in valid_runways:
                conf_k  = _fmt_conf(r.get('flaps', 'XX'))
                bleed_k = str(r.get('bleed', '')).upper()
                apu_k   = ('OFF' if bleed_k == 'ON' else 'ON') if is_airbus \
                          else (bleed_k if bleed_k in ('ON', 'OFF') else 'OFF')
                key = (conf_k, apu_k)
                if key not in conf_groups:
                    conf_groups[key] = {}
                conf_groups[key][r.get('id', 'XX')] = r

            def _conf_sort_key(c):
                try:
                    return int(float(c))
                except Exception:
                    return 999

            conf_groups = _OD(
                sorted(conf_groups.items(),
                       key=lambda kv: (_conf_sort_key(kv[0][0]), 0 if kv[0][1] == 'OFF' else 1))
            )
            unique_confs = sorted(dict.fromkeys(ck for (ck, _) in conf_groups), key=_conf_sort_key)

            atow_lbs = (atow * 1000.0) if isinstance(atow, float) else 0.0

            # ---------------------------------------------------------------
            # One table: every runway is a column, each configuration gets a
            # block beneath, LENGTH/SLOPE once at the foot. SimBrief only
            # analyses one configuration per runway, so the others are
            # estimated from the analysed one.
            # ---------------------------------------------------------------
            all_ids = list(dict.fromkeys(
                r.get('id', 'XX') for r in valid_runways))[:MAX_RWYS]

            _rwy_native = {}
            for (_ck, _ak), _rid_map in conf_groups.items():
                for _rid, _r in _rid_map.items():
                    if _rid not in _rwy_native:
                        _w = safe_weight(_r.get('max_weight', 0))
                        _rwy_native[_rid] = (_ck, _ak,
                                             _w if isinstance(_w, float) else 0.0)

            _CONF_STEP = 0.0085     # climb-limit delta per configuration step

            def _conf_pos(cval):
                try:
                    return unique_confs.index(cval)
                except ValueError:
                    return 0

            def _estimate_mw(cid, conf_target, apu_target):
                """Weight for a runway/config SimBrief did not analyse."""
                native = _rwy_native.get(cid)
                if not native:
                    return None
                _nc, _na, _nw = native
                if _nw <= 0:
                    return None
                steps = _conf_pos(conf_target) - _conf_pos(_nc)
                est   = _nw * (1.0 - _CONF_STEP * steps)
                if apu_target == 'ON' and _na == 'OFF':
                    est *= 1.022
                elif apu_target == 'OFF' and _na == 'ON':
                    est /= 1.022
                return round(est, 1)

            _n_all = len(all_ids)
            output += (f"{'':4} {'':3} {'CLIMB':>5} {'TEMP':>4} "
                       + "".join(f"{'RWY':>{CW}}" for _ in all_ids) + "\n")
            output += (f"{flap_label:<4} {ac_label:<3} {'LIMIT':>5} {'C':>4} "
                       + "".join(f"{rid:>{CW}}" for rid in all_ids) + "\n")
            output += _sep(_n_all)

            for conf_only in unique_confs:
                conf_id_chunks = [all_ids]

                off_rid_map  = conf_groups.get((conf_only, 'OFF'), {})
                on_rid_map   = conf_groups.get((conf_only, 'ON'),  {})
                base_rid_map = off_rid_map if off_rid_map else on_rid_map

                try:
                    first_r  = base_rid_map[next(iter(base_rid_map))]
                    oat_base = int(float(first_r.get('max_temp', first_r.get('temp', 23))))
                except Exception:
                    oat_base = 23

                APU_ON_BOOST = 0.022

                for chunk_idx, conf_chunk_ids in enumerate(conf_id_chunks):
                    nc = len(conf_chunk_ids)

                    if chunk_idx > 0:
                        output += "\n****** AIRPORT ANALYSIS DATA (CONT.) **********************\n"
                        output += f"\n   STRUCT WT LIMIT {struct_str}\n\n"

                    _climb_by_row = {}
                    _oat_by_row    = {}
                    _rwy_weights_by_row = {}
                    for apu_row, t_off in [('OFF', 0), ('OFF', 2), ('ON', 0), ('ON', 2)]:
                        conf_lbl    = conf_only if (apu_row == 'OFF' and t_off == 2) else ""
                        apu_lbl     = apu_row
                        penalty     = TEMP_PENALTY if t_off == 2 else 0.0
                        try:
                            oat_display = int(float(temp)) + t_off
                        except Exception:
                            oat_display = oat_base + t_off

                        src_map = off_rid_map if apu_row == 'OFF' else on_rid_map

                        adj_wts, rwy_cols = [], []
                        for cid in conf_chunk_ids:
                            if cid in src_map:
                                mw = _cap_wt(safe_weight(src_map[cid].get('max_weight', 0)))
                            elif apu_row == 'ON' and cid in off_rid_map:
                                mw_off = safe_weight(off_rid_map[cid].get('max_weight', 0))
                                mw = _cap_wt(round((mw_off if isinstance(mw_off, float) else 0.0)
                                                   * (1 + APU_ON_BOOST), 1))
                            elif apu_row == 'OFF' and cid in on_rid_map:
                                mw_on = safe_weight(on_rid_map[cid].get('max_weight', 0))
                                mw = _cap_wt(round((mw_on if isinstance(mw_on, float) else 0.0)
                                                   / (1 + APU_ON_BOOST), 1))
                            else:
                                mw = _cap_wt(_estimate_mw(cid, conf_only, apu_row))
                            if mw is not None:
                                adj = round(max(0.0, mw - penalty), 1)
                                adj_wts.append(adj)
                                rwy_cols.append(f"{adj:>{CW}.1f}")
                            else:
                                rwy_cols.append(" " * CW)

                        if not adj_wts:
                            continue
                        climb_limit = min(adj_wts)
                        _climb_by_row[(apu_row, t_off)] = climb_limit
                        _oat_by_row[(apu_row, t_off)]   = oat_display
                        _rwy_weights_by_row[(apu_row, t_off)] = [
                            float(value) if value.strip() else None for value in rwy_cols]
                        analysis_scenarios.append(dict(
                            flaps=conf_only, bleed_or_apu=apu_row, temperature_c=oat_display,
                            climb_limit_lb=climb_limit * 1000,
                            runway_limits_lb={rid: float(value) * 1000 if value.strip() else None
                                              for rid, value in zip(conf_chunk_ids, rwy_cols)}))
                        output += f"{conf_lbl:<4} {apu_lbl:<3} {climb_limit:>5.1f} {oat_display:>4} " + "".join(rwy_cols) + "\n"

                    # HDWND / TLWND
                    primary_rid_map = conf_groups.get((conf_only, 'OFF'),
                                      conf_groups.get((conf_only, 'ON'), {}))
                    hw_cols, tl_cols = [], []
                    for cid in conf_chunk_ids:
                        r = primary_rid_map.get(cid) or unique_rwy_by_id.get(cid)
                        if r:
                            mw_thou = _cap_wt(safe_weight(r.get('max_weight', 0)))
                            if isinstance(mw_thou, float) and mw_thou > 0:
                                mtow_lbs   = mw_thou * 1000.0
                                margin_lbs = max(0.0, mtow_lbs - atow_lbs)
                                wt_margin  = margin_lbs / mtow_lbs if mtow_lbs > 0 else 0.0
                                try:
                                    rwy_length  = float(unique_rwy_by_id[cid].get('length', 0) or 0)
                                    dist_margin = float(r.get('asdr', 0) or 0)
                                    dist_ratio  = (dist_margin / rwy_length) if rwy_length > 0 else 0.0
                                except Exception:
                                    dist_ratio  = 0.0
                                combined    = (wt_margin * dist_ratio) ** 0.5
                                hw_scale    = 0.60 + 0.40 * min(combined * 3.0, 1.0)
                                hw_lbs      = max(100, round(mtow_lbs * _HDWND_BASE_RATE * hw_scale))
                                tlwnd_zeroed = dist_ratio >= 0.30
                                tw_scale    = 1.40 - 0.40 * min(combined * 3.0, 1.0)
                                tw_lbs      = 0 if tlwnd_zeroed else max(200, round(mtow_lbs * _TLWND_BASE_RATE * tw_scale))
                            else:
                                hw_lbs = 1
                                tw_lbs = 0
                        else:
                            hw_lbs = 1
                            tw_lbs = 0
                        hw_cols.append(f"{hw_lbs:>{CW}}")
                        tl_cols.append(f"{tw_lbs:>{CW}}")
                    output += f"{'HDWND ADD / KT':>{PRE}}" + "".join(hw_cols) + "\n"
                    output += f"{'TLWND SUB / KT':>{PRE}}" + "".join(tl_cols) + "\n"
                    output += _div(nc)

                    # E/O ACCEL AFL / MSL
                    afl_cols, msl_cols = [], []
                    for cid in conf_chunk_ids:
                        r = unique_rwy_by_id.get(cid)
                        afl_cols.append(f"{eo_afl_int:>{CW}}")
                        try:
                            raw_elev = r.get('elevation', None) if r else None
                            if raw_elev in (None, '', 'ERR', 0, '0'):
                                elev = float(max_elevation)
                            else:
                                elev = float(raw_elev)
                            if elev <= 0:
                                elev = float(max_elevation)
                            msl_rounded = int(_math.ceil((elev + eo_afl_int) / 10.0)) * 10
                            msl_cols.append(f"{msl_rounded:>{CW}}")
                        except Exception:
                            msl_cols.append(f"{int(max_elevation):>{CW}}")
                    output += f"{'E/O ACCEL /AFL/ FT':>{PRE}}" + "".join(afl_cols) + "\n"
                    output += f"{'/MSL/ FT':>{PRE}}" + "".join(msl_cols) + "\n"
                    # The divider only separates E/O from the improved-performance
                    # group, so later config blocks run straight into the rule.
                    if conf_only == unique_confs[0] and chunk_idx == 0:
                        output += _div(nc)

                    # ---------------------------------------------------
                    # IMPROVED PERFORMANCE (first configuration only)
                    # ---------------------------------------------------
                    if conf_only == unique_confs[0] and chunk_idx == 0:
                        _IMPROVED_GAIN = 0.0047     # ~0.5% climb-limit credit
                        try:
                            _struct_lbs_ip = float(xml_root.findtext('weights/max_tow_struct', '0') or '0') \
                                             if xml_root is not None else 0.0
                        except Exception:
                            _struct_lbs_ip = 0.0
                        if _struct_lbs_ip > 0:
                            _ai_ip = round(_struct_lbs_ip * 0.003 / 1000, 1)
                            _ai_ip_str = (f"{_ai_ip:.1f}".lstrip('0') or '.0')
                        else:
                            _ai_ip_str = ".0"

                        _zero_cols = "".join(f"{0:>{CW}}" for _ in conf_chunk_ids)
                        output += " " * 7 + "IMPROVED PERFORMANCE\n"
                        for _t_off in (0, 2):
                            _cl = _climb_by_row.get(('ON', _t_off))
                            if _cl is None:
                                continue
                            _imp      = round(_cl * (1 + _IMPROVED_GAIN), 1)
                            _conf_lbl = conf_only if _t_off == 2 else ""
                            _oat_i    = _oat_by_row.get(('ON', _t_off), 0)
                            _improved_weights = [round(min(_imp, value * (1 + _IMPROVED_GAIN)), 1)
                                if value is not None else 0
                                for value in _rwy_weights_by_row.get(('ON', _t_off), [])]
                            analysis_scenarios.append(dict(
                                flaps=conf_only, bleed_or_apu='ON', temperature_c=_oat_i,
                                improved=True, climb_limit_lb=_imp * 1000,
                                runway_limits_lb={rid: value * 1000 if value else None
                                                  for rid, value in zip(conf_chunk_ids, _improved_weights)}))
                            output += format_improved_row(
                                _conf_lbl, 'ON', _oat_i, _improved_weights, CW) + '\n'
                        output += f"{'A/I ON SUB':>{PRE - 6}}{_ai_ip_str:>6}" + _zero_cols + "\n"

                        # PLANNED WIND — part of the improved-performance group
                        # The wind actually used for each runway: calm unless a
                        # wind was entered, and then only on its parallels.
                        wind_cols = []
                        for cid in conf_chunk_ids:
                            r = unique_rwy_by_id.get(cid)
                            _h = _rwy_hwc(r)
                            # A tailwind is always the planned wind, whether or
                            # not a wind was entered and whether or not this is
                            # a parallel — the penalty is in the numbers above,
                            # so the row has to say so. Only headwinds get
                            # rounded down to calm, and only where the wind was
                            # not applied to this runway.
                            if _h is not None and _h < 0:
                                hw = _h
                            elif _wind_applied and _is_parallel_rwy(cid, _primary_rwy):
                                hw = _h if _h is not None else 0
                            else:
                                hw = 0
                            wind_cols.append(
                                f"{'H'+str(hw) if hw >= 0 else 'T'+str(abs(hw)):>{CW}}")
                        output += f"{'PLANNED WIND KT':>{PRE}}" + "".join(wind_cols) + "\n"

                    output += _sep(nc)

            # LENGTH / SLOPE — once, beneath every configuration block
            _len_cols   = "".join(f"{int(unique_rwy_by_id[cid].get('length', 0)):>{CW}}"
                                  for cid in all_ids if cid in unique_rwy_by_id)
            _slope_cols = "".join(f"{_fmt_slope(unique_rwy_by_id[cid].get('gradient')):>{CW}}"
                                  for cid in all_ids if cid in unique_rwy_by_id)
            output += f"{'LENGTH - FT':>{PRE}}" + _len_cols + "\n"
            output += f"{'SLOPE - PCT':>{PRE}}" + _slope_cols + "\n"
            output += _sep(_n_all)

            # A/I SUB — only when OAT <= 15°C; use structural weight for the penalty value
            try:
                _ai_oat = int(float(temp))
            except Exception:
                _ai_oat = 99
            if _ai_oat <= 15:
                try:
                    _struct_lbs_ai = float(xml_root.findtext('weights/max_tow_struct', '0') or '0') \
                                     if xml_root is not None else 0.0
                    if _struct_lbs_ai <= 0:
                        # Fallback: use est_tow from first runway
                        _struct_lbs_ai = float(
                            next(iter(unique_rwy_by_id.values())).get('est_tow', 0)) * 1000.0
                    ai_val = round(_struct_lbs_ai * 0.003 / 1000, 1)
                    ai_str = f"{ai_val:.1f}".lstrip('0') or '.0'
                except Exception:
                    ai_str = ".0"
                # Full-width separator for A/I line (matches TAKEOFF_PERF)
                _full_sep = "-" * SEPW + "\n"
                output += f" A/I ON SUB FROM CLB {ai_str} RWY {ai_str}\n"
                output += _full_sep

            output += "END\n"

            # ---------------------------------------------------------------
            # TAA (Takeoff Analysis Advisory) footer block
            # ---------------------------------------------------------------
            try:
                _taa_sta  = (sta or "").strip().upper()
                _taa_data = load_taa_index().get((_efp_icao or "").upper())
                if SHOW_TAA and _taa_data and _taa_sta and _taa_sta != 'ERR':
                    output += "*" * 63 + "\n"
                    output += f" ** {_taa_sta} TAA {_taa_data.get('number', '')} **\n"
                    for _tl in _taa_data.get('lines', []):
                        output += " .\n"
                        output += f" {_tl}\n"
                    output += " .\n"
                    output += " FOR CHANGES SEE RF 8001 ENG FOR EOD\n"
                    output += "*" * 63 + "\n"
            except Exception as _taa_e:
                LOG.debug(f"[TAA] footer skipped: {_taa_e}")

        from takeoff_payload import capture
        capture(locals())
        if dispatch_override:
            mark_applied()
        return output

    except OverrideError as exc:
        record_error(exc)
        raise
    except Exception as e:
        LOG.error(f"Error in write_takeoff_performance_string: {e}")
        traceback.print_exc()
        return "ERR"
