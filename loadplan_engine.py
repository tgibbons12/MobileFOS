"""Headless CCI adapter for the supplied 767/757/MD-11 loadplan."""
from contextlib import contextmanager
from contextvars import ContextVar
import copy
import io
import math
import xml.etree.ElementTree as ET

import requests

import loadplan


_md11_balance = ContextVar('md11_loadplan_balance', default=None)


def supports(icao_type):
    return str(icao_type or '').strip().upper() in loadplan.AIRCRAFT_CONFIG


def _plan_from_ofp(root, aircraft_type):
    working = copy.deepcopy(root)
    working.find('aircraft/icaocode').text = aircraft_type
    units = root.findtext('params/units', '').strip().lower()
    if units in ('kgs', 'kg'):
        for section, names in (
                ('weights', ('cargo', 'pax_weight')),
                ('fuel', ('plan_ramp', 'taxi', 'enroute_burn', 'plan_trip', 'plan_takeoff', 'plan_landing'))):
            for name in names:
                node = working.find(f'{section}/{name}')
                if node is not None and node.text and node.text.strip():
                    node.text = str(round(float(node.text) * 2.20462262185))
    elif units not in ('', 'lbs', 'lb'):
        raise ValueError(f'Unsupported SimBrief weight unit: {units}')
    return loadplan.parse_simbrief(working)


@contextmanager
def using_md11_balance(value):
    token = _md11_balance.set(value)
    try:
        yield
    finally:
        _md11_balance.reset(token)


def md11_balance(root):
    """Use the printed loadplan balance, or compute it for a standalone TPS."""
    if root is None or root.findtext('aircraft/icaocode', '').strip().upper() != 'MD11':
        return {}
    balance = _md11_balance.get()
    if balance:
        return balance
    cargo = float(root.findtext('weights/cargo') or 'nan')
    fuel = float(root.findtext('fuel/plan_takeoff') or 0)
    if fuel == 0:
        fuel = float(root.findtext('fuel/plan_ramp') or 'nan')
    if math.isfinite(cargo) and cargo >= 0 and math.isfinite(fuel) and fuel > 0:
        plan = _plan_from_ofp(root, 'MD11')
        return {key: plan[key] for key in ('tow_mac', 'zfw_mac')}
    return {}


def generate_for_leg(user_id, record, airport_icao, *, balance=None):
    """Return one OFP snapshot and its PDF; reject a different flight.

    The unmodified snapshot also feeds the release generator. Only the
    loadplan's working copy is converted to pounds, its native weight unit.
    An optional balance output carries the MD-11 CG from the same calculation.
    """
    try:
        response = requests.get(
            'https://www.simbrief.com/api/xml.fetcher.php',
            params={'username': user_id}, timeout=15)
        response.raise_for_status()
        root = ET.fromstring(response.content)
        if (root.findtext('general/flight_number', '').strip() != str(record.get('flight_number') or '')
                or airport_icao(root.findtext('origin/icao_code', '')) != airport_icao(record.get('origin', ''))
                or airport_icao(root.findtext('destination/icao_code', '')) != airport_icao(record.get('destination', ''))):
            raise ValueError('SimBrief flight changed while generating the loadplan; refresh this flight first')
        aircraft_type = root.findtext('aircraft/icaocode', '').strip().upper()
        if not supports(aircraft_type):
            raise ValueError('SimBrief aircraft changed to an unsupported loadplan type; refresh this flight first')
        data = _plan_from_ofp(root, aircraft_type)
        output = io.BytesIO()
        loadplan.generate_pdf(data, output)
        filename = f"LOADPLAN_{data['acft_label']}_{data['flight']}.pdf"
        if balance is not None and aircraft_type == 'MD11':
            balance.update(tow_mac=data['tow_mac'], zfw_mac=data['zfw_mac'])
        return ET.tostring(root, encoding='unicode'), output.getvalue(), filename
    except Exception as exc:
        raise RuntimeError(f'Could not generate loadplan: {exc}') from exc
