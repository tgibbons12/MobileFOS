import copy
import importlib
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from NACCloseout.tlr import parse_tlr_raw_text
from NACCloseout.tps_scenario import performance, live_speeds, planned_weights
from NACCloseout.tps import generate_tps
from NACCloseout.pwb import generate_combined_output
from NACCloseout.core import (calculate_cargo_distribution,
                              calculate_md8x_cargo_distribution,
                              resolve_cargo_weight)
from NACCloseout.speedother import get_md8x_retraction_speeds

RAW = '''---- DRY RWY - PTOW - CALM WIND ----
09 1800 40 FLEX - BLEEDS ON 1 130 135 140 AFM
---- DRY RWY - PTOW PLUS 4000 - CALM WIND ----
09 1800 35 FLEX - BLEEDS ON 2 134 140 145 AFM
'''

class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.tables = parse_tlr_raw_text(RAW)

    def test_user_example(self):
        atow, r = performance(self.tables, 'dry', '09', 150000, 150000, 200000)
        self.assertEqual(atow, 152000)
        self.assertEqual([r[k] for k in ('flaps', 'v1', 'vr', 'v2', 'flex')], ['2', 132, 138, 143, '37'])
        self.assertEqual(r['max_weight'], 180)
        self.assertEqual(r['bleed'], 'ON')

    def test_original_xml_code_controls_normal_or_improved_a32f_speeds(self):
        sheet = {'Flight Number':'1433', 'TOW':150000, 'PTOW':150000,
                 'ZFW':130000, 'MAX TOW STRUCT':200000, 'MAX TOW':200000,
                 'MAX ZFW':175000, 'MAX LDW':150000, 'LDW':140000,
                 'Enroute Burn':10000, 'FOB':20400, 'Time Generated':'00:38 UTC',
                 'Ship Number':'160'}
        uplink = {'origin_icao':'KLAX', 'origin_iata':'LAX', 'dest_icao':'KMIA',
                  'dest_iata':'MIA', 'icaocode':'A321', 'engine':'-5B3/P',
                  'engine_designation':'CFM56-5B3/P', 'AC_name':'A321 CFM56',
                  'temp':'28', 'surface':'dry', 'qnh':'29.92', 'taxi_fuel':400,
                  'block_fuel':20400}
        base = {'id':'09', 'length':12923, 'elevation':104, 'max_weight':205.029,
                'limit_code':'A', 'flex':'44', 'flaps':'2', 'v1':'151',
                'vr':'156', 'v2':'157', 'bleed':'ON', 'thr':'FLEX'}
        normal = {'v1':141, 'vr':146, 'v2':149, 'source_page':9}
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.tps.lookup_aom_speeds', return_value=normal) as lookup:
            path = generate_tps(sheet, uplink, [base], False, folder, 27.7,
                                tlr_tables=self.tables, revision_number=0)
            output = Path(path).read_text()
        self.assertTrue(lookup.called)
        self.assertIn('141 146 149', output)

        improved = dict(base, limit_code='FLD')
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.tps.lookup_aom_speeds') as lookup:
            path = generate_tps(sheet, uplink, [improved], False, folder, 27.7,
                                tlr_tables=self.tables, revision_number=0)
            output = Path(path).read_text()
        self.assertFalse(lookup.called)
        self.assertIn('MAX-IMP', output)

    def test_raw_tlr_f_is_printed_as_valid_t_suffix(self):
        tables = parse_tlr_raw_text(RAW.replace('AFM', 'F'))
        sheet = {'Flight Number':'1433', 'TOW':150000, 'PTOW':150000,
                 'ZFW':130000, 'MAX TOW STRUCT':200000, 'MAX TOW':200000,
                 'MAX ZFW':175000, 'MAX LDW':0, 'LDW':140000,
                 'Enroute Burn':10000, 'FOB':20400, 'Time Generated':'00:38 UTC',
                 'Ship Number':'160'}
        uplink = {'origin_icao':'KLAX', 'origin_iata':'LAX', 'dest_icao':'KMIA',
                  'dest_iata':'MIA', 'icaocode':'A321', 'engine':'-5B3/P',
                  'engine_designation':'CFM56-5B3/P', 'AC_name':'A321 CFM56',
                  'temp':'28', 'surface':'dry', 'qnh':'29.92', 'taxi_fuel':400,
                  'block_fuel':20400}
        runway = {'id':'09', 'length':12923, 'elevation':104,
                  'max_weight':205.029, 'limit_code':'A', 'flex':'44',
                  'flaps':'2', 'v1':'151', 'vr':'156', 'v2':'157',
                  'bleed':'ON', 'thr':'FLEX'}
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 27.7,
                                tlr_tables=tables, revision_number=0)
            output = Path(path).read_text()
        self.assertRegex(output, r'180\.0T\b')
        self.assertNotRegex(output, r'180\.0F\b')

    def test_live_zfw_drives_cargo_weight_and_safe_compartment_split(self):
        # 55,913 ZFW - 51,080 OEW - (23 * 190) = 463 lb cargo.
        cargo = resolve_cargo_weight(51080, 23, 190, 9999, zfw_override=55913)
        self.assertEqual(cargo, 463)
        self.assertEqual(resolve_cargo_weight(51080, 23, 190, 256), 256)
        for _ in range(20):
            fwd, aft = calculate_cargo_distribution(cargo)
            self.assertGreaterEqual(fwd, 0)
            self.assertGreaterEqual(aft, 0)
            self.assertEqual(fwd + aft, cargo)

    def test_md8x_cargo_is_independent_aft_first_and_capacity_limited(self):
        self.assertEqual(calculate_md8x_cargo_distribution(8000), {
            'F1': 0, 'F2': 0, 'A1': 1355, 'A2': 6645})
        full = calculate_md8x_cargo_distribution(18793)
        self.assertEqual(sum(full.values()), 18793)
        self.assertNotEqual(full['F2'], full['A1'])
        with self.assertRaisesRegex(ValueError, 'exceeds 18,793'):
            calculate_md8x_cargo_distribution(18794)

    def test_md8x_retraction_speed_block_comes_from_speedother(self):
        self.assertEqual(get_md8x_retraction_speeds(136000, 141), {
            'F/RET': 146, 'OS/RET': 193, 'MM': 240})

    def test_md8x_tps_uses_operator_labels_spacing_and_pdf(self):
        sheet = {'Flight Number':'123', 'TOW':150000, 'PTOW':150000, 'ZFW':130000,
                 'MAX TOW STRUCT':160000, 'MAX TOW':160000, 'MAX ZFW':140000,
                 'MAX LDW':150000, 'LDW':140000, 'Enroute Burn':10000, 'FOB':20000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123',
                 'Cargo Stations':{'F1':0, 'F2':0, 'A1':1355, 'A2':6645}}
        uplink = {'origin_icao':'KAAA', 'origin_iata':'AAA', 'dest_icao':'KBBB',
                  'dest_iata':'BBB', 'icaocode':'MD88', 'engine':'JT8D-219',
                  'temp':'20', 'surface':'dry', 'qnh':'29.92', 'taxi_fuel':500,
                  'block_fuel':20500}
        runway = {'id':'09X', '_base_runway_id':'09', 'length':8000,
                  'elevation':0, 'max_weight':160,
                  'limit_code':'AFM', 'flex':'40', 'flaps':'11', 'v1':'130',
                  'vr':'135', 'v2':'140', 'bleed':'ON', 'thr':'TO'}
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 20,
                                tlr_tables=self.tables, revision_number=1)
            output = Path(path).read_text()
            self.assertTrue(Path(path).with_suffix('.pdf').exists())
        self.assertIn('MAX EPR  RSV EPR', output)
        self.assertIn('TOW CG        O/RET       MM', output)
        self.assertEqual(output.count('TOW CG'), 1)
        self.assertNotIn('STAB', output)
        self.assertIn('RWY FLP A/C EPR  V1  VR  V2  EXT\nAT      MTOW', output)
        self.assertNotIn('---  ---  ---  ----  ---  ---  ---  ---  -------  ------', output)
        self.assertRegex(output, r'09X\s+11\s+ON\s+\d\.\d{2}\s+130\s+135\s+140\s+150')
        self.assertNotIn('CARGO  F1', output)
        self.assertTrue(all(len(line) <= 40 for line in output.splitlines()))

    def test_dynamic_additive_and_widebody(self):
        tables = parse_tlr_raw_text(RAW.replace('4000', '10000').replace('1800', '6000').replace('FLEX', 'FULL THRUST'))
        atow, r = performance(tables, 'dry', '9', 400000, 400000, 600000)
        self.assertEqual(atow, 403000)
        self.assertAlmostEqual(r['_tps_fraction'], .3)
        self.assertEqual(r['thr'], 'FULL THRUST')

    def test_limits_change_calculation_not_only_printed_atow(self):
        for structural, landing in [(151000, None), (200000, 151000)]:
            atow, r = performance(self.tables, 'dry', '09', 150000, 150000, structural, landing)
            self.assertEqual(atow, 151000)
            self.assertEqual(r['v1'], 131)
        for conditions in self.tables['DRY'].values():
            conditions['09'][0]['mtow'] = 1510
        atow, r = performance(self.tables, 'dry', '09', 150000, 150000, 200000)
        self.assertEqual(atow, 151000)
        self.assertEqual(r['v1'], 131)

    def test_changed_weight_uses_original_bracket_origin(self):
        atow, r = performance(self.tables, 'dry', '09', 150000, 151000, 200000)
        self.assertEqual(atow, 153000)
        self.assertEqual(r['v1'], 133)

    def test_missing_or_outside_bracket_rejected(self):
        for tables, surface, ptow in [({}, 'dry', 150000), (self.tables, 'wet', 150000), (self.tables, 'dry', 154000)]:
            with self.assertRaises(ValueError):
                performance(tables, surface, '09', 150000, ptow, 200000)

    def test_pwb_live_delta_has_no_allowance(self):
        for weight, expected in [(150000, (130,135,140)), (152000,(132,138,143)), (154000,(134,140,145)), (148000,(128,133,138))]:
            r = live_speeds(self.tables, 'dry', '09', 150000, weight)
            self.assertEqual(tuple(r[k] for k in ('v1','vr','v2')), expected)

    def test_invalid_tps_is_written_for_missing_and_exceeded_brackets(self):
        sheet = {'Flight Number':'273', 'TOW':188225, 'PTOW':188225,
                 'ZFW':152305, 'MAX TOW STRUCT':203600}
        uplink = {'origin_icao':'PHLI', 'origin_iata':'LIH',
                  'dest_iata':'LAX', 'surface':'dry'}
        runway = {'id':'03', 'max_weight':184.4, 'v1':135, 'vr':147, 'v2':149}
        original = copy.deepcopy(sheet)
        # Both absent speed rows and a planned weight above the bracket limit
        # must reach the printer, while the calculation itself stays strict.
        for tables in ({}, self.tables):
            with self.subTest(tables=bool(tables)), tempfile.TemporaryDirectory() as folder:
                selected = dict(runway, id='09') if tables else runway
                path = generate_tps(sheet, uplink, [selected], False, folder, 25,
                                    tlr_tables=tables, revision_number=1)
                output = Path(path).read_text()
                self.assertTrue(Path(path).with_suffix('.pdf').exists())
                self.assertIn('INVALID TPS', output)
                self.assertIn('NOT VALID FOR TAKEOFF', output)
                self.assertIn('PTOW EXCEEDS RUNWAY LIMIT', output)
                self.assertIn('V1 ---  VR ---  V2 ---', output)
                self.assertNotIn('135', output)
        self.assertEqual(sheet, original)

    def test_planned_weights_ignore_input_fields(self):
        xml = {'est_tow_xml':150000, 'est_zfw_xml':130000, 'taxi_fuel':500, 'pax_count_xml':150, 'cargo_xml':1000}
        calls=[]
        def build(*args):
            calls.append(args)
            return {}, {}
        _, sheet = planned_weights(xml, build)
        self.assertEqual(sheet['TOW'], 150000)
        self.assertEqual(calls[0][3:], (20500,130000))

    def test_printed_tps_matches_calculation(self):
        sheet = {'Flight Number':'123', 'TOW':150000, 'PTOW':150000, 'ZFW':130000,
                 'MAX TOW STRUCT':200000, 'MAX TOW':180000, 'MAX ZFW':160000,
                 'MAX LDW':180000, 'LDW':140000, 'Enroute Burn':10000, 'FOB':20000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123'}
        uplink = {'origin_icao':'KAAA', 'dest_icao':'KBBB', 'icaocode':'A320', 'temp':'20', 'surface':'dry'}
        runway = {'id':'09', 'length':10000, 'elevation':0}
        original = copy.deepcopy(sheet)
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 25,
                                tlr_tables=self.tables, revision_number=1, tlr_scenario_active=True)
            output = Path(path).read_text()
        self.assertIn('150.0', output)
        self.assertIn('152.0', output)
        self.assertRegex(output, r'09\s+02\s+OFF\s+FLEX\s+132\s+138\s+143')
        self.assertIn('37C', output)
        self.assertEqual(sheet, original)

    def test_tps_uses_a32f_aom_speeds_when_margin_is_ample(self):
        sheet = {'Flight Number':'123', 'TOW':150000, 'PTOW':150000, 'ZFW':130000,
                 'MAX TOW STRUCT':200000, 'MAX TOW':180000, 'MAX ZFW':160000,
                 'MAX LDW':180000, 'LDW':140000, 'Enroute Burn':10000, 'FOB':20000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123'}
        uplink = {'origin_icao':'KAAA', 'dest_icao':'KBBB', 'icaocode':'A320',
                  'engine_designation':'CFM56-5B4', 'AC_name':'A320',
                  'temp':'20', 'surface':'dry', 'qnh':'29.92'}
        runway = {'id':'09', 'length':10000, 'elevation':0}
        aom = {'v1':141, 'vr':142, 'v2':145, 'source_page':7}
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.tps.lookup_aom_speeds', return_value=aom) as lookup:
            path = generate_tps(sheet, uplink, [runway], False, folder, 25,
                                tlr_tables=self.tables, revision_number=1,
                                tlr_scenario_active=True)
            output = Path(path).read_text()
        lookup.assert_called_once_with('A320_CFM', 'dry', '2', 150000, 0.0, 37.0)
        self.assertRegex(output, r'09\s+02\s+OFF\s+\d{2}\.\d\s+141\s+142\s+145')

    def test_intersection_uses_parent_tlr_and_acars_printer_row(self):
        sheet = {'Flight Number':'123', 'TOW':150000, 'PTOW':150000, 'ZFW':130000,
                 'MAX TOW STRUCT':200000, 'MAX TOW':180000, 'MAX ZFW':160000,
                 'MAX LDW':180000, 'LDW':140000, 'Enroute Burn':10000, 'FOB':20000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123'}
        uplink = {'origin_icao':'KAAA', 'dest_icao':'KBBB', 'icaocode':'A320',
                  'temp':'20', 'surface':'dry'}
        runway = {'id':'09X', '_base_runway_id':'09', '_full_tora_ft':'10000',
                  '_intxn_taxiways':['A4'], '_intersection_estimate':'09R',
                  'length':'8000', 'elevation':0, 'v1':'127', 'vr':'138',
                  'v2':'143', 'flex':'35', 'flaps':'2'}
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 25,
                                tlr_tables=self.tables, revision_number=1,
                                tlr_scenario_active=True)
            output = Path(path).read_text()
        self.assertRegex(output, r'09X\s+02\s+OFF\s+FLEX\s+127\s+138\s+143')
        self.assertIn('35C', output)

    def test_runway_override_builds_intersection_selection(self):
        sys.modules.setdefault('XPPython3', types.SimpleNamespace(xp=types.SimpleNamespace()))
        plugin = importlib.import_module('PI_NACCloseout')
        p = plugin.CloseoutPlugin.__new__(plugin.CloseoutPlugin)
        p.runway_overrides = {
            '09': {'v1':'127', 'vr':'138', 'v2':'143', 'flex':'35', 'flaps':'2',
                   '_intxn_group': {'id':'09X', 'tora_ft':8000,
                                    'taxiways':['A4'], '_estimate':{'source':'09R'}}}
        }
        result = p._apply_runway_override({'id':'09', 'length':'10000', 'v1':'132'})
        self.assertEqual(result['id'], '09X')
        self.assertEqual(result['_base_runway_id'], '09')
        self.assertEqual(result['length'], '8000')
        self.assertEqual(result['_intxn_taxiways'], ['A4'])
        self.assertEqual(result['_intersection_estimate'], '09R')

    def test_handler_snapshot_ignores_later_live_edits(self):
        # Import plugin without loading X-Plane or constructing its UI.
        sys.modules.setdefault('XPPython3', types.SimpleNamespace(xp=types.SimpleNamespace()))
        plugin = importlib.import_module('PI_NACCloseout')
        p = plugin.CloseoutPlugin.__new__(plugin.CloseoutPlugin)
        p._read_inputs = lambda: None
        p._apply_conditions = lambda uplink: False
        p.xml_mode='tps'; p.scenario_key='DRY_CURRENT'
        p.xml_data={'valid_runways':[{'id':'09'}], 'est_tow_xml':150000, 'anti_ice_on':False, 'tlr_tables':self.tables}
        p.tps_weight_snapshot=({}, {'TOW':151000})
        p._get_selected_runways=lambda: [{'id':'09'}]
        p.pax_count=999; p.plan_ramp=999999; p.zfw_override=999999
        p.cg_percent=25; p._persist_config=lambda: None; p._set_status=lambda text: None
        with tempfile.TemporaryDirectory() as folder, patch.object(plugin, 'generate_tps', return_value='test.txt') as generate:
            p.output_folder=folder
            p._on_generate_tps_clicked()
            self.assertEqual(generate.call_args.args[0]['TOW'],151000)
            self.assertEqual(generate.call_args.args[0]['TLR PTOW'],150000)
            self.assertEqual(p.tps_weight_snapshot,({}, {'TOW':151000}))

    def test_pwb_handler_refreshes_live_weights_each_generation(self):
        sys.modules.setdefault('XPPython3', types.SimpleNamespace(xp=types.SimpleNamespace()))
        plugin = importlib.import_module('PI_NACCloseout')
        p = plugin.CloseoutPlugin.__new__(plugin.CloseoutPlugin)
        p._read_inputs=lambda: None
        p._apply_conditions=lambda uplink: False
        p.xml_mode='aerodata'
        p.xml_data={'anti_ice_on':False, 'taxi_fuel':500, 'acdata':{}, 'tlr_tables':self.tables}
        p._get_selected_runways=lambda: [{'id':'09'}, {'id':'27'}]
        p.pax_count=150; p.cargo=1000; p.cg_percent=25; p._sim_oew_override=None
        weights=iter([130000,131000])
        def read_live():
            p.zfw_override=next(weights)
            p.plan_ramp=20500
            return True
        p._on_read_sim_clicked=read_live
        p._persist_config=lambda: None; p._set_status=lambda text: None
        with tempfile.TemporaryDirectory() as folder, \
             patch.object(plugin.pwb_core, 'build_weights', return_value=({},{})) as build, \
             patch.object(plugin, 'generate_combined_output', return_value='test.txt') as generate:
            p.output_folder=folder
            p._on_generate_pwb_clicked()
            self.assertEqual(build.call_args.kwargs['zfw_override'],130000)
            p._on_generate_pwb_clicked()
            self.assertEqual(build.call_args.kwargs['zfw_override'],131000)
            self.assertEqual(len(generate.call_args.args[2]),2)
            p._on_read_sim_clicked=lambda: False
            p._on_generate_pwb_clicked()
            self.assertEqual(generate.call_count,2)

    def test_pwb_prints_multiple_runways_with_adjusted_speeds(self):
        tables = parse_tlr_raw_text(RAW.replace('09 ', '09 ') + RAW.replace('09 ', '27 '))
        sheet = {'Flight Number':'123', 'Ship Number':'123', 'RLS':1, 'Time Generated':'12:00 UTC',
                 'TOW':152000, 'PTOW':150000, 'ZFW':130000, 'FOB':22000, 'Passengers':150,
                 'LAP':0, 'Total Cargo':1000, 'FWD Cargo':500, 'AFT Cargo':500,
                 'MAX TOW STRUCT':200000, 'MAX ZFW':160000}
        uplink = {'origin_icao':'KAAA', 'icaocode':'A320', 'temp':'20', 'surface':'dry',
                  'wind':'000/00', 'qnh':'29.92'}
        runways = [dict(id=r, length=10000, elevation=0, max_weight=180, limit_code='S',
                        flex='40', flaps='1', v1='130', vr='135', v2='140') for r in ('09','27')]
        original = copy.deepcopy(runways)
        with tempfile.TemporaryDirectory() as folder:
            path = generate_combined_output(sheet, uplink, runways, False, 500, folder, 25, {},
                                            tlr_tables=tables, revision_number=1)
            output = Path(path).read_text()
        self.assertIn('09',output)
        self.assertIn('27',output)
        for speed in ('132','138','143'):
            self.assertIn(speed,output)
        self.assertEqual(runways,original)

    def test_pwb_operator_specific_boeing_and_airbus_formats(self):
        sheet = {'Flight Number':'123', 'Ship Number':'123', 'RLS':1, 'Time Generated':'1200',
                 'TOW':160600, 'PTOW':160600, 'ZFW':134500, 'FOB':26100, 'Passengers':171,
                 'LAP':0, 'Total Cargo':3010, 'FWD Cargo':1500, 'AFT Cargo':1510,
                 'MAX TOW STRUCT':161400, 'MAX ZFW':150000}
        base = dict(id='22R/N1', length=6945, elevation=0, magnetic_course=214,
                    max_weight=161.2, limit_code='F', flex='32', flaps='15',
                    v1='136', vr='139', v2='147', bleed='ON', thr='TO', turn='DT')
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.pwb.live_speeds', return_value={}), \
             patch('NACCloseout.pwb.get_airport_specific_altitudes', return_value={'fra':'1019'}), \
             patch('NACCloseout.pwb.get_trim_setting', return_value={'trim':'5.6'}), \
             patch('NACCloseout.pwb.get_reduced_thrust_n1', return_value={'n1':97.5}):
            path = generate_combined_output(sheet, {'origin_icao':'KBOS', 'icaocode':'B738',
                'temp':'17', 'surface':'dry', 'wind':'000/00', 'qnh':'30.13'}, [base],
                False, 500, folder, 17.8, {})
            output = Path(path).read_text()
        self.assertIn('KBOS 22R/N1', output)
        self.assertIn('DT H214         FRA 1019', output)
        self.assertIn('   TO - SEL - BLDS ON', output)
        self.assertIn(' *15*   161.2/F   VR 139', output)
        self.assertIn('5.6     161.4  WSVR  ---', output)
        self.assertIn('SEL/OAT GTOW/CG       N1', output)
        self.assertIn('160.6/17.8    97.5', output)
        self.assertNotIn('PTOW/CG', output)

        airbus = dict(id='15', length=6885, elevation=0, magnetic_course=150,
                      max_weight=132.6, limit_code='O', flex='61', flaps='2',
                      v1='130', vr='130', v2='134', bleed='ON', thr='FLEX',
                      asdr='1061', asdr2='0', ae_clm='696/100', ae2='---/---',
                      profile='SPECIAL', tr='1778', acc_alt='1778', eo_acc='1778')
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.pwb.live_speeds', return_value={}), \
             patch('NACCloseout.pwb.get_airport_specific_altitudes', return_value={}), \
             patch('NACCloseout.pwb.get_trim_setting', return_value={'trim':'1.7', 'direction':'DN'}):
            path = generate_combined_output(dict(sheet, TOW=131700, **{'MAX TOW STRUCT':132600}),
                {'origin_icao':'KBUR', 'icaocode':'A321', 'engine_designation':'V2533-A5',
                 'temp':'23', 'surface':'dry',
                 'wind':'000/00', 'qnh':'29.91'}, [airbus], False, 500, folder, 36.1, {})
            output = Path(path).read_text()
        self.assertIn('KBUR 15             6885', output)
        self.assertIn('    FLEX - BLEEDS ON', output)
        self.assertIn('V1 130        FLAPS/THS', output)
        self.assertIn('VR 130     ***2***/DN1.7', output)
        self.assertIn('V2 134  SPECIAL  FLEX 61', output)
        self.assertIn('TR 1778 ACC 1778 EO 1778', output)
        self.assertRegex(output, r'\nEPR \d\.\d{2}\n')
        self.assertIn('ASDR 1061              0', output)
        self.assertIn('AE CLM 696/100   ---/---', output)
        self.assertIn('GTOW/CG   131.7/36.1', output)

    def test_md8x_aerodata_uses_reference_layout(self):
        sheet = {'Flight Number':'1052', 'Ship Number':'880', 'RLS':1,
                 'Time Generated':'22:07 UTC', 'TOW':109700, 'PTOW':109700,
                 'ZFW':98100, 'FOB':11600, 'Passengers':125, 'LAP':0,
                 'Total Cargo':4416, 'FWD Cargo':0, 'AFT Cargo':4416,
                 'MAX TOW STRUCT':110400, 'MAX ZFW':122000,
                 'ZFW CG':8.1, 'FUEL Change':0}
        runway = dict(id='08R', length=12000, elevation=14, magnetic_course=80,
                      max_weight=110.4, limit_code='C', flex='43', flaps='5',
                      v1='142', vr='144', v2='148', bleed='ON', thr='FLEX',
                      wsvr='---')
        uplink = {'origin_icao':'PHNL', 'origin_iata':'HNL',
                  'destination':'XXXX', 'icaocode':'MD88',
                  'base_type':'MD88', 'engine_designation':'JT8D-219',
                  'temp':'30', 'surface':'dry', 'wind':'000/00', 'qnh':'29.98',
                  'ptow':109700, 'pzfw':98100}
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.pwb.live_speeds', return_value={}), \
             patch('NACCloseout.pwb.get_airport_specific_altitudes', return_value={
                 'eo_acc':'1014', 'EFP':'REACHING RWY END OR D1.1 HNL RT H160 '
                                      '(RT H140 TO H160 AS ASSIGNED BY ATC)'}):
            path = generate_combined_output(sheet, uplink, [runway], False, 500,
                                            folder, 9.6, {}, revision_number=1)
            output = Path(path).read_text()
        self.assertIn('TAKEOFF DATA\nFLT      RLS/WB     TIME', output)
        self.assertIn('1052       1/ 1    2207Z', output)
        self.assertIn('GTOW /CG             PAX', output)
        self.assertIn('FUEL               CARGO', output)
        self.assertIn('REMARKS\nNONE', output)
        self.assertIn('LENGTH    PHNL     SHIFT', output)
        self.assertIn('FLEX - A/C ON', output)
        self.assertIn('FLEX EPR   MRTW/LIM   V1', output)
        self.assertIn('FLAP MAX   MTOW  VRWS/VR', output)
        self.assertIn('E/O ACCEL GTOW/CG     V2', output)
        self.assertIn('F/RET     OS/RET      MM', output)
        self.assertIn('PHNL 08R EFP', output)
        self.assertTrue(all(len(line) <= 24 for line in output.splitlines()))

    def test_tps_uses_engine_specific_airbus_thrust_parameter(self):
        sheet = {'Flight Number':'123', 'TOW':150000, 'PTOW':150000, 'ZFW':130000,
                 'MAX TOW STRUCT':200000, 'MAX TOW':180000, 'MAX ZFW':160000,
                 'MAX LDW':180000, 'LDW':140000, 'Enroute Burn':10000, 'FOB':20000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123'}
        uplink = {'origin_icao':'KAAA', 'origin_iata':'AAA', 'dest_icao':'KBBB',
                  'icaocode':'A320', 'engine_designation':'CFM56-5B4',
                  'engine':'CFM56-5B4', 'AC_name':'A320', 'temp':'20',
                  'surface':'dry', 'qnh':'29.92', 'taxi_fuel':500, 'block_fuel':20500}
        runway = {'id':'09', 'length':10000, 'elevation':0, 'max_weight':180,
                  'limit_code':'AFM', 'flex':'40', 'flaps':'1', 'v1':'130',
                  'vr':'135', 'v2':'140', 'bleed':'ON', 'thr':'FLEX'}
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 25,
                                tlr_tables=self.tables, revision_number=1)
            output = Path(path).read_text()
        self.assertRegex(output, r'\*MAX\*\s+N1')
        self.assertRegex(output, r'APU OFF\s+92\.0')
        self.assertRegex(output, r'APU ON\s+92\.7')
        self.assertIn('ZFW CG', output)
        self.assertRegex(output, r'V1\s+VR\s+V2\n')
        self.assertRegex(output, r'\nRWY\s+AT\s+MTOW\n')
        self.assertRegex(output, r'09\s+02\s+OFF\s+\d{2}\.\d\s+139\s+144\s+148')

    def test_iae_tps_uses_shared_grid_but_preserves_epr(self):
        sheet = {'Flight Number':'123', 'TOW':150000, 'PTOW':150000, 'ZFW':130000,
                 'MAX TOW STRUCT':200000, 'MAX TOW':180000, 'MAX ZFW':160000,
                 'MAX LDW':180000, 'LDW':140000, 'Enroute Burn':10000, 'FOB':20000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123'}
        uplink = {'origin_icao':'KAAA', 'origin_iata':'AAA', 'dest_icao':'KBBB',
                  'icaocode':'A320', 'engine_designation':'IAE V2527-A5',
                  'engine':'IAE V2527-A5', 'AC_name':'A320', 'temp':'20',
                  'surface':'dry', 'qnh':'29.92', 'taxi_fuel':500, 'block_fuel':20500}
        runway = {'id':'09', 'length':10000, 'elevation':0, 'max_weight':180,
                  'limit_code':'AFM', 'flex':'40', 'flaps':'1', 'v1':'130',
                  'vr':'135', 'v2':'140', 'bleed':'ON', 'thr':'FLEX'}
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 25,
                                tlr_tables=self.tables, revision_number=1)
            output = Path(path).read_text()
        self.assertRegex(output, r'\*MAX\*\s+EPR')
        self.assertRegex(output, r'APU OFF\s+1\.39')
        self.assertRegex(output, r'RWY\s+CONF\s+APU\s+EPR\s+V1')
        self.assertEqual(sum(line.startswith('FLT ') for line in output.splitlines()), 1)

    def test_767_tps_prints_cg_and_weight_based_stab(self):
        sheet = {'Flight Number':'1914', 'TOW':218007, 'PTOW':218007, 'ZFW':193892,
                 'MAX TOW STRUCT':420000, 'MAX TOW':400000, 'MAX ZFW':300000,
                 'MAX LDW':320000, 'LDW':210000, 'Enroute Burn':20000, 'FOB':24115,
                 'Time Generated':'23:24 UTC', 'Ship Number':'5FY'}
        tables = parse_tlr_raw_text(RAW.replace('1800', '4000'))
        uplink = {'origin_icao':'KPHX', 'origin_iata':'PHX', 'dest_icao':'KRNO',
                  'dest_iata':'RNO', 'icaocode':'B763',
                  'engine_designation':'CF6-80C2B6F', 'temp':'20',
                  'surface':'dry', 'qnh':'29.92', 'taxi_fuel':500, 'block_fuel':24615}
        runway = {'id':'09', 'length':10000, 'elevation':0, 'max_weight':400,
                  'limit_code':'AFM', 'flex':'40', 'flaps':'1', 'v1':'130',
                  'vr':'135', 'v2':'140', 'bleed':'ON', 'thr':'TO'}
        with tempfile.TemporaryDirectory() as folder:
            path = generate_tps(sheet, uplink, [runway], False, folder, 20.8,
                                tlr_tables=tables, revision_number=1)
            output = Path(path).read_text()
        self.assertIn('TOW CG  STAB', output)
        self.assertRegex(output, r'A/C ON\s+\S+\s+20\.8\s+1\.8')

    def test_e175_pwb_includes_passenger_zone_counts(self):
        sheet = {'Flight Number':'4047', 'Ship Number':'324', 'RLS':1, 'Time Generated':'0113',
                 'TOW':67463, 'PTOW':71321, 'ZFW':55913, 'FOB':12400, 'Passengers':23,
                 'LAP':0, 'Crew Count':4, 'Bag Count':8, 'Total Cargo':256,
                 'FWD Cargo':128, 'AFT Cargo':128, 'OEW':51080, 'Enroute Burn':4393,
                 'MAX TOW STRUCT':79350, 'MAX ZFW':59812}
        runway = dict(id='04R', length=10006, elevation=0, magnetic_course=35,
                      max_weight=88.759, limit_code='C', flex='36', flaps='2',
                      v1='130', vr='130', v2='133', vfs='184', bleed='ON', thr='TO2')
        uplink = {'origin_icao':'KBOS', 'origin_iata':'BOS', 'destination':'KDCA',
                  'icao_airline':'MQ', 'registration':'N324ES', 'icaocode':'E75L',
                  'base_type':'E175', 'temp':'14', 'surface':'dry', 'wind':'064/15',
                  'qnh':'30.54', 'ptow':71321, 'pzfw':59812}
        with tempfile.TemporaryDirectory() as folder, \
             patch('NACCloseout.pwb.live_speeds', return_value={}), \
             patch('NACCloseout.pwb.get_airport_specific_altitudes', return_value={'fra':'1019'}), \
             patch('NACCloseout.pwb.get_trim_setting', return_value={'trim':'3.6'}):
            path = generate_combined_output(sheet, uplink, [runway], False, 500,
                                            folder, 18.5, {}, revision_number=1)
            output = Path(path).read_text()
        self.assertIn('PLDW 63070\nZN/AD/CH/WT       COUNTS\n', output)
        self.assertIn('A / 5/ 0/    0    PAX 23', output)
        self.assertIn('B / 5/ 0/    0    INF  0', output)
        self.assertIn('C / 5/ 0/    0    ACM  0', output)
        self.assertIn('D / 4/ 0/    0    SOB 27', output)
        self.assertIn('E / 4/ 0/    0', output)
        self.assertLess(output.index('ZN/AD/CH/WT'), output.index('ZN/STD/HVY/CRG'))
        self.assertLess(output.index('ZN/STD/HVY/CRG'), output.index('REMARKS'))
        self.assertIn('AUTO CLOSEOUT', output)
        self.assertIn('TKT INF:0 * LAP INF:0', output)

    def test_condition_override_does_not_touch_weights(self):
        sys.modules.setdefault('XPPython3', types.SimpleNamespace(xp=types.SimpleNamespace()))
        plugin = importlib.import_module('PI_NACCloseout')
        p = plugin.CloseoutPlugin.__new__(plugin.CloseoutPlugin)
        p.xml_data={'anti_ice_on':False}; p.w_cond_chk=1; p.w_antiice_chk=2
        p.w_temp=3; p.w_qnh=4; p.w_wind=5
        p._safe_get_button_state=lambda widget: 1
        uplink={'ptow':150000}
        with patch.object(plugin, 'xp', types.SimpleNamespace(getWidgetDescriptor=lambda widget: {3:'25',4:'29.80',5:'180/10'}[widget])):
            self.assertTrue(p._apply_conditions(uplink))
        self.assertEqual(uplink['ptow'],150000)
        self.assertEqual(uplink['temp'],'25')

    def test_fuel_checkbox_uses_optional_exists_and_preserves_cached_state(self):
        sys.modules.setdefault('XPPython3', types.SimpleNamespace(xp=types.SimpleNamespace()))
        plugin = importlib.import_module('PI_NACCloseout')
        p = plugin.CloseoutPlugin.__new__(plugin.CloseoutPlugin)
        p.w_fuel_override = 12
        calls = []
        def read(widget,prop,exists):
            calls.append(exists)
            return 1
        fake = types.SimpleNamespace(getWidgetProperty=read,Property_ButtonState=1,log=lambda msg:None)
        with patch.object(plugin,'xp',fake):
            self.assertTrue(p._fuel_override_active())
            self.assertEqual(calls,[None])
            fake.getWidgetProperty=lambda *args: (_ for _ in ()).throw(SystemError('test'))
            self.assertTrue(p._fuel_override_active())

if __name__ == '__main__':
    unittest.main()
