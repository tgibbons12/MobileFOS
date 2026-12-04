"""
Read live weight/CG values directly from the loaded aircraft via XPLM datarefs.

TOW/ZFW/FOB/OEW come from stock X-Plane flight-model datarefs, which every
aircraft populates the same way regardless of addon. CG %MAC is addon-specific
and only exists for the aircraft families checked here -- the exact
dataref strings below were pulled with `strings` off each aircraft's actual
compiled plugin binary, not guessed:

  ToLiss (A319/A320/A321)  -> AirbusFBW_A321_XP11.xpl
  X-Crafts Embraer ERJ     -> ERJ_Functions/mac.xpl
  757/767 (TGDS/FlightFactor) -> 757767Avionics/mac.xpl
  Rotate MD-80             -> Rotate/md80/systems/cg_percent_mac

Passenger count and cargo weight are only separately exposed by ToLiss
(AirbusFBW/NoPax, AirbusFBW/FwdCargo, AirbusFBW/AftCargo). The ERJ and 757
plugins set payload through their own EFB/CDU without a matching aggregate
dataref, so for those families pax count and cargo stay manual inputs -- only
TOW/ZFW/FOB/OEW/CG% come from the sim for them.
"""
from XPPython3 import xp
import math

KG_TO_LB = 2.20462262
LB_TO_KG = 1.0 / KG_TO_LB

_UNIVERSAL = {
    'tow_kg': 'sim/flightmodel/weight/m_total',
    # NOTE: m_fixed is documented (see this install's DataRefs.txt) as "Payload
    # Weight" -- pax + cargo only. It does NOT include the aircraft's empty
    # weight, so it is NOT ZFW by itself. ZFW = acf_m_empty + m_fixed.
    'payload_kg': 'sim/flightmodel/weight/m_fixed',
    'fob_kg': 'sim/flightmodel/weight/m_fuel_total',
    'oew_kg': 'sim/aircraft/weight/acf_m_empty',
}

_FAMILY_CG = {
    # CGLocationPercent is calculated from the aircraft's actual live mass
    # distribution. Do not use iscsinterface/currentCG here: it can reflect
    # the selected loading target rather than the applied aircraft state.
    'toliss': (
        'AirbusFBW/CGLocationPercent',
    ),
    'xcrafts_erj': ('Tekton_FMS/CG_Percentage',),
    'ff757': ('1-sim/data/MAC',),
    'rotate_md80': ('Rotate/md80/systems/cg_percent_mac',),
}

_FAMILY_ZFW_CG = {
    # This is the ZFWCG calculated by the ISCS loading model.  Do not fall
    # back to toliss_airbus/init/ZFWCG: that is the value entered in the MCDU,
    # not an independently calculated aircraft value.
    'toliss': (
        'toliss_airbus/iscsinterface/zfwCG',
    ),
}


def detect_family():
    """Identify the loaded aircraft family from its .acf path. Returns None if unrecognized."""
    try:
        _, path = xp.getNthAircraftModel(0)
    except Exception:
        return None
    p = (path or "").lower()
    if 'toliss' in p or 'airbusfbw' in p:
        return 'toliss'
    if 'x-crafts' in p or 'xcrafts' in p or 'erj' in p:
        return 'xcrafts_erj'
    if '757' in p or '767' in p:
        return 'ff757'
    if ('rotate' in p and ('md-80' in p or 'md80' in p or 'md_80' in p)):
        return 'rotate_md80'
    return None


def _read_num(path):
    ref = xp.findDataRef(path)
    if ref is None:
        return None
    types = xp.getDataRefTypes(ref)
    if types & xp.Type_Float:
        return xp.getDataf(ref)
    if types & getattr(xp, 'Type_Double', 0):
        return xp.getDatad(ref)
    if types & xp.Type_Int:
        return float(xp.getDatai(ref))
    return None


def _read_first_num(paths):
    """Return the first available numeric value from ordered dataref paths."""
    for path in paths or ():
        value = _read_num(path)
        if value is not None:
            return value
    return None


def _write_num(path, value):
    """Write a scalar dataref, failing closed when it is absent/read-only."""
    _set_resolved(_resolve_writable_num(path), value)


def _resolve_writable_num(path):
    """Resolve and validate without modifying the aircraft."""
    ref = xp.findDataRef(path)
    if ref is None:
        raise ValueError(f"Required ToLiss dataref is unavailable: {path}")
    can_write = getattr(xp, 'canWriteDataRef', None)
    if can_write is not None and not can_write(ref):
        raise ValueError(f"Required ToLiss dataref is read-only: {path}")
    types = xp.getDataRefTypes(ref)
    if types & xp.Type_Float:
        return path, ref, 'float'
    if types & getattr(xp, 'Type_Double', 0):
        return path, ref, 'double'
    if types & xp.Type_Int:
        return path, ref, 'int'
    raise ValueError(f"Unsupported ToLiss dataref type: {path}")


def _set_resolved(target, value):
    _, ref, kind = target
    if kind == 'float':
        xp.setDataf(ref, float(value))
    elif kind == 'double':
        xp.setDatad(ref, float(value))
    else:
        xp.setDatai(ref, int(round(value)))


def _get_resolved(target):
    _, ref, kind = target
    value = (xp.getDataf(ref) if kind == 'float' else
             xp.getDatad(ref) if kind == 'double' else xp.getDatai(ref))
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(f'Invalid current ToLiss value: {target[0]}')
    return value


def load_plan_to_toliss(pax_count, cargo_lbs, block_fuel_lbs, *,
                        forward_cargo_lbs=None, aft_cargo_lbs=None, expected_zfw_lbs=None,
                        cargo_units='lb'):
    """Apply planned payload and block fuel through ToLiss' loading interface.

    Use supplied CCI forward/aft bins; legacy callers default to equal bins.
    ToLiss calculates ZFW/ZFWCG from its own model. Return dataref kg values
    plus explicitly named pound readbacks; never pad cargo to force a ZFW.
    """
    if detect_family() != 'toliss':
        raise ValueError("Load Plan to ToLiss requires a supported ToLiss aircraft.")

    requested = [float(value) for value in (pax_count, cargo_lbs, block_fuel_lbs)]
    if any(not math.isfinite(value) or value < 0 for value in requested):
        raise ValueError('Passengers, cargo and block fuel must be finite nonnegative values.')
    pax = int(round(requested[0]))
    cargo_kg = requested[1] * LB_TO_KG
    block_fuel_kg = requested[2] * LB_TO_KG
    half_cargo_kg = cargo_kg / 2.0
    forward_kg = aft_kg = half_cargo_kg
    if forward_cargo_lbs is not None or aft_cargo_lbs is not None:
        try:
            bins = [float(forward_cargo_lbs), float(aft_cargo_lbs)]
        except (TypeError,ValueError) as exc:
            raise ValueError('Both cargo bin weights are required.') from exc
        if any(not math.isfinite(v) or v < 0 for v in bins) or abs(sum(bins)-requested[1]) > 0.5:
            raise ValueError('Cargo bin weights must be nonnegative and sum to cargo total.')
        forward_kg, aft_kg = [v*LB_TO_KG for v in bins]

    # CCI uses lb. The caller explicitly specifies the ToLiss cargo-control
    # units; do not treat an ISCS preference enum as a live boolean unit flag.
    # This optional value is diagnostic only, never an override of the caller.
    units = _read_num('toliss_airbus/iscsinterface/imp_unit_sel')
    if cargo_units not in ('lb','kg'):
        raise ValueError('Select ToLiss cargo units: lb or kg.')
    cargo_scale = KG_TO_LB if cargo_units == 'lb' else 1.0

    # Validate ALL targets and the apply command before the first write.
    command = xp.findCommand('AirbusFBW/SetWeightAndCG')
    if command is None:
        raise ValueError("Required ToLiss SetWeightAndCG command is unavailable.")
    targets = [( _resolve_writable_num(path), value) for path, value in (
        ('AirbusFBW/NoPax', pax), ('AirbusFBW/PaxDistrib', 0.5),
        ('AirbusFBW/FwdCargo', forward_kg*cargo_scale), ('AirbusFBW/AftCargo', aft_kg*cargo_scale))]
    # ISCS accessors are not always registered. WriteFOB is registered by the
    # installed A321's core fuel system as a writable float (kg). Its setter
    # SetFuelOnBoard calls ToLiss CalculateFuelFlowsandVolumes, not raw tanks.
    fuel = None
    for path in ('toliss_airbus/iscsinterface/setNewBlockFuel', 'AirbusFBW/WriteFOB'):
        try:
            fuel = _resolve_writable_num(path)
            break
        except ValueError:
            continue
    if fuel is None:
        raise ValueError('No writable ToLiss fuel loader: setNewBlockFuel / AirbusFBW/WriteFOB.')
    previous = [(target, _get_resolved(target)) for target, _ in targets]
    # Snapshot actual fuel, not the possibly stale ISCS requested fuel value.
    old_fuel = _read_num(_UNIVERSAL['fob_kg'])
    if old_fuel is None or not math.isfinite(old_fuel):
        raise ValueError('Actual fuel is unavailable; cannot safely load or restore fuel.')
    touched = False
    try:
        for target, value in targets:
            touched = True
            _set_resolved(target, value)
        _set_resolved(fuel, block_fuel_kg)
        xp.commandOnce(command)
        for target, value in targets:
            if abs(_get_resolved(target) - value) > (0.001 if target[0].endswith('PaxDistrib') else 0.5):
                raise ValueError(f'ToLiss did not accept requested load: {target[0]}')
        actual_fuel = _read_num(_UNIVERSAL['fob_kg'])
        if actual_fuel is None or not math.isfinite(actual_fuel) or abs(actual_fuel - block_fuel_kg) > 1.0:
            raise ValueError('ToLiss did not accept requested block fuel; check aircraft fuel limits.')
        # Check the APPLIED mass, not just the requested ISCS knob values.
        # ToLiss passengers include luggage and weigh 100 kg each.
        applied_payload = _read_num(_UNIVERSAL['payload_kg'])
        if applied_payload is None or not math.isfinite(applied_payload):
            raise ValueError('Applied payload is unavailable; cannot verify cargo loading.')
        applied_cargo_kg = applied_payload - pax*100.0
        if abs(applied_cargo_kg-cargo_kg)*KG_TO_LB > 200.0 + 1e-6:
            raise ValueError(
                f'Applied cargo differs from request: requested {requested[1]:,.0f} lb, '
                f'applied {applied_cargo_kg*KG_TO_LB:,.0f} lb; '
                f'payload {applied_payload*KG_TO_LB:,.0f} lb, pax {pax}; '
                f'cargo units {cargo_units}, ISCS preference {units}. '
                'Check ToLiss cargo units; no ballast correction was applied.')
    except Exception as exc:
        restore_errors = []
        if touched:
            for target, value in previous:
                try:
                    _set_resolved(target, value)
                except Exception:
                    restore_errors.append(target[0])
            try:
                _set_resolved(fuel, old_fuel)
            except Exception:
                restore_errors.append(fuel[0])
            try:
                xp.commandOnce(command)
            except Exception:
                restore_errors.append('SetWeightAndCG')
            for target, value in previous:
                try:
                    tolerance = 0.001 if target[0].endswith('PaxDistrib') else 0.5
                    if abs(_get_resolved(target) - value) > tolerance:
                        restore_errors.append(target[0])
                except Exception:
                    restore_errors.append(target[0])
            try:
                restored_fuel = _read_num(_UNIVERSAL['fob_kg'])
                if restored_fuel is None or not math.isfinite(restored_fuel) or abs(restored_fuel-old_fuel) > 1.0:
                    restore_errors.append('actual fuel')
            except Exception:
                restore_errors.append('actual fuel')
        detail = (' Restoration incomplete: ' + ', '.join(restore_errors) +
                  '; verify loading manually.') if restore_errors else ' Previous loading settings restored.'
        raise ValueError(f'ToLiss load failed: {exc}.{detail}') from exc
    actual_oew = _read_num(_UNIVERSAL['oew_kg'])
    actual_payload = _read_num(_UNIVERSAL['payload_kg'])
    actual_zfw = ((actual_oew+actual_payload)*KG_TO_LB
        if actual_oew is not None and actual_payload is not None
        and math.isfinite(actual_oew) and math.isfinite(actual_payload) and actual_oew > 0 else None)
    return {
        'pax_count': pax,
        'cargo_kg': applied_cargo_kg,
        'block_fuel_kg': actual_fuel,
        'cargo_units': cargo_units,
        'gw_cg_percent': _read_first_num(_FAMILY_CG['toliss']),
        'zfw_cg_percent': _read_first_num(_FAMILY_ZFW_CG['toliss']),
        'fuel_dataref': fuel[0],
        'forward_cargo_lbs': forward_kg*KG_TO_LB, 'aft_cargo_lbs': aft_kg*KG_TO_LB,
        'actual_zfw_lbs': actual_zfw, 'expected_zfw_lbs': expected_zfw_lbs,
        'zfw_delta_lbs': actual_zfw-expected_zfw_lbs if actual_zfw is not None and expected_zfw_lbs is not None else None,
    }


def sync_toliss_mcdu_weights(zfw_cg_override=None):
    """Upload applied ZFW and fuel; optional ZFW CG must never be a GW value."""
    empty, payload = _read_num(_UNIVERSAL['oew_kg']), _read_num(_UNIVERSAL['payload_kg'])
    zfw_kg = empty + payload if empty is not None and payload is not None else None
    fuel_kg = _read_num(_UNIVERSAL['fob_kg'])
    zfw_cg = _read_num('toliss_airbus/iscsinterface/zfwCG')
    if zfw_cg is None and zfw_cg_override is not None:
        zfw_cg = float(zfw_cg_override)
        if not math.isfinite(zfw_cg) or not 0 < zfw_cg < 100:
            raise ValueError('Invalid manually supplied ZFW CG.')
    if (zfw_kg is None or fuel_kg is None or not math.isfinite(zfw_kg)
            or not math.isfinite(fuel_kg) or zfw_kg <= 0 or fuel_kg < 0):
        raise ValueError('Applied ZFW/fuel unavailable; MCDU upload not performed.')
    if zfw_cg is not None and (not math.isfinite(zfw_cg) or not 0 < zfw_cg < 100):
        raise ValueError('Invalid calculated ZFW CG.')
    zfw_tonnes, fuel_tonnes = zfw_kg/1000.0, fuel_kg/1000.0
    # These accessors expose internal kg globals, NOT the MCDU's scaled
    # display/keyboard values. Tonnes above are only for our status message.
    values = [('toliss_airbus/init/ZFW',zfw_kg),
              ('toliss_airbus/init/BlockFuel',fuel_kg)]
    if zfw_cg is not None:
        values.append(('toliss_airbus/init/ZFWCG',zfw_cg))
    targets = [(_resolve_writable_num(path),value) for path,value in values]
    previous = [(target,_get_resolved(target)) for target,value in targets]
    def tolerance(target):
        return 0.1 if target[0].endswith('/ZFWCG') else 200.0*LB_TO_KG
    try:
        for target,value in targets:
            _set_resolved(target,value)
            if abs(_get_resolved(target)-value) > tolerance(target)+1e-6:
                raise ValueError(f'MCDU did not accept {target[0]}')
    except Exception as exc:
        errors = []
        for target,value in previous:
            try:
                _set_resolved(target,value)
                if abs(_get_resolved(target)-value) > tolerance(target)+1e-6:
                    errors.append(target[0])
            except Exception:
                errors.append(target[0])
        detail = ' Restoration incomplete; verify MCDU.' if errors else ' Previous INIT entries restored.'
        raise ValueError(f'MCDU weight upload failed: {exc}.{detail}') from exc
    return {'zfw_tonnes':zfw_tonnes,'block_fuel_tonnes':fuel_tonnes,'zfw_cg':zfw_cg,
            'cg_uploaded':zfw_cg is not None}


def read_from_sim():
    """Live weights (lbs) and CG (%MAC) from the loaded aircraft, or None if unavailable."""
    family = detect_family()

    payload_kg = _read_num(_UNIVERSAL['payload_kg'])
    fob_kg = _read_num(_UNIVERSAL['fob_kg'])
    oew_kg = _read_num(_UNIVERSAL['oew_kg'])
    if payload_kg is None or fob_kg is None or oew_kg is None:
        return None

    zfw_kg = oew_kg + payload_kg
    tow_kg = _read_num(_UNIVERSAL['tow_kg'])

    cg_percent = _read_first_num(_FAMILY_CG.get(family))
    zfw_cg_percent = _read_first_num(_FAMILY_ZFW_CG.get(family))

    pax_count = None
    cargo_lbs = None
    if family == 'toliss':
        nopax = _read_num('AirbusFBW/NoPax')
        fwd = _read_num('AirbusFBW/FwdCargo')
        aft = _read_num('AirbusFBW/AftCargo')
        if nopax is not None:
            pax_count = int(round(nopax))
        if nopax is not None:
            # Read applied payload, not unit-sensitive requested ISCS bins.
            cargo_lbs = max(0,payload_kg - nopax*100.0) * KG_TO_LB

    return {
        'family': family,
        'tow_lbs': (tow_kg * KG_TO_LB) if tow_kg is not None else None,
        'zfw_lbs': zfw_kg * KG_TO_LB,
        'fob_lbs': fob_kg * KG_TO_LB,
        'oew_lbs': (oew_kg * KG_TO_LB) if oew_kg is not None else None,
        'cg_percent': cg_percent,
        'zfw_cg_percent': zfw_cg_percent,
        'pax_count': pax_count,
        'cargo_lbs': cargo_lbs,
    }


def read_off_sample():
    """Called only on the simulator thread; snapshot used by ACARS OFF tracking."""
    paths = {
        'ground': 'sim/flightmodel/failures/onground_any',
        'speed': 'sim/flightmodel/position/groundspeed',
        'utc': 'sim/time/zulu_time_sec',
        'paused': 'sim/time/paused',
        'replay': 'sim/operation/prefs/replay_mode',
    }
    try:
        sample = {key: _read_num(path) for key, path in paths.items()}
        fuel = _read_num(_UNIVERSAL['fob_kg'])
        sample['fuel_lbs'] = fuel * KG_TO_LB if fuel is not None else None
        # Missing state refs must not create a synthetic takeoff event.
        if sample['paused'] is None or sample['replay'] is None:
            return None
        return sample
    except Exception:
        return None
