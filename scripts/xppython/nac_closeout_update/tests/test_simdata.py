import importlib
import sys
import types
import unittest
import struct
from unittest.mock import patch


class LoaderXP:
    Type_Float, Type_Double, Type_Int = 1, 2, 4
    def __init__(self, missing=(), readonly=(), fail_once=None, clamp_fuel=False, cargo_units='lb'):
        self.cargo_units = cargo_units
        self.missing, self.readonly = set(missing), set(readonly)
        self.fail_once, self.clamp_fuel = fail_once, clamp_fuel
        self.values = {'AirbusFBW/NoPax': 70, 'AirbusFBW/PaxDistrib': 0.4,
            'AirbusFBW/FwdCargo': 1000, 'AirbusFBW/AftCargo': 1200,
            'sim/flightmodel/weight/m_fuel_total': 5000}
        self.values['sim/flightmodel/weight/m_fixed'] = 7000 + 2200*(1/2.20462262 if cargo_units=='lb' else 1)
        self.writes, self.commands = [], []
    def findDataRef(self, path):
        return None if path in self.missing else path
    def canWriteDataRef(self, ref):
        return ref not in self.readonly
    def getDataRefTypes(self, ref):
        return self.Type_Float
    def getDataf(self, ref):
        return self.values.get(ref, 0)
    def setDataf(self, ref, value):
        if ref == self.fail_once:
            self.fail_once = None
            raise RuntimeError('injected write failure')
        self.writes.append((ref,value))
        self.values[ref] = value
        if ref in {'toliss_airbus/iscsinterface/setNewBlockFuel','AirbusFBW/WriteFOB'}:
            self.values['sim/flightmodel/weight/m_fuel_total'] = min(value, 10000) if self.clamp_fuel else value
    def findCommand(self, path):
        return None if path in self.missing else path
    def commandOnce(self, command):
        self.commands.append(command)
        factor = 1/2.20462262 if self.cargo_units=='lb' else 1
        self.values['sim/flightmodel/weight/m_fixed'] = self.values['AirbusFBW/NoPax']*100 + factor*(self.values['AirbusFBW/FwdCargo']+self.values['AirbusFBW/AftCargo'])


class SimDataCGTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake_xp = types.SimpleNamespace(
            Type_Float=1,
            Type_Double=2,
            Type_Int=4,
        )
        cls.old_xppython3 = sys.modules.get('XPPython3')
        sys.modules['XPPython3'] = types.SimpleNamespace(xp=cls.fake_xp)
        cls.simdata = importlib.import_module('NACCloseout.simdata')

    @classmethod
    def tearDownClass(cls):
        sys.modules.pop('NACCloseout.simdata', None)
        if cls.old_xppython3 is None:
            sys.modules.pop('XPPython3', None)
        else:
            sys.modules['XPPython3'] = cls.old_xppython3

    def test_a320_family_prefers_actual_aircraft_cg(self):
        values = {
            'toliss_airbus/iscsinterface/currentCG': 31.4,
            'AirbusFBW/CGLocationPercent': 27.0,
        }
        with patch.object(self.simdata, '_read_num', side_effect=values.get):
            self.assertEqual(
                self.simdata._read_first_num(self.simdata._FAMILY_CG['toliss']),
                27.0,
            )

    def test_a320_family_does_not_fall_back_to_iscs_target_cg(self):
        values = {'toliss_airbus/iscsinterface/currentCG': 27.8}
        with patch.object(self.simdata, '_read_num', side_effect=values.get):
            self.assertIsNone(
                self.simdata._read_first_num(self.simdata._FAMILY_CG['toliss'])
            )

    def test_toliss_zfw_cg_never_uses_mcdu_entry(self):
        values = {
            'toliss_airbus/iscsinterface/zfwCG': 29.6,
            'toliss_airbus/init/ZFWCG': 28.1,
        }
        with patch.object(self.simdata, '_read_num', side_effect=values.get):
            self.assertEqual(
                self.simdata._read_first_num(self.simdata._FAMILY_ZFW_CG['toliss']),
                29.6,
            )
        values.pop('toliss_airbus/iscsinterface/zfwCG')
        with patch.object(self.simdata, '_read_num', side_effect=values.get):
            self.assertIsNone(
                self.simdata._read_first_num(self.simdata._FAMILY_ZFW_CG['toliss'])
            )

    def test_detects_rotate_md80_from_aircraft_path(self):
        self.fake_xp.getNthAircraftModel = lambda index: (
            'Rotate-MD-80.acf',
            'Aircraft/Rotate MD-80/Rotate-MD-80.acf',
        )
        with patch.object(self.simdata, 'xp', self.fake_xp):
            self.assertEqual(self.simdata.detect_family(), 'rotate_md80')

    def test_rotate_md80_reads_direct_percent_mac(self):
        values = {'Rotate/md80/systems/cg_percent_mac': 18.7}
        with patch.object(self.simdata, '_read_num', side_effect=values.get):
            self.assertEqual(
                self.simdata._read_first_num(
                    self.simdata._FAMILY_CG['rotate_md80']
                ),
                18.7,
            )

    def test_load_plan_writes_toliss_payload_fuel_and_applies_weight(self):
        fake = LoaderXP()
        with patch.object(self.simdata, 'xp', fake), patch.object(
            self.simdata, 'detect_family', return_value='toliss'
        ):
            result = self.simdata.load_plan_to_toliss(170, 12346, 36763)
        by_path = dict(fake.writes)
        self.assertEqual(by_path['AirbusFBW/NoPax'], 170.0)
        self.assertAlmostEqual(by_path['AirbusFBW/FwdCargo'], 6173)
        self.assertAlmostEqual(by_path['AirbusFBW/AftCargo'], 6173)
        self.assertAlmostEqual(by_path['toliss_airbus/iscsinterface/setNewBlockFuel'], result['block_fuel_kg'])
        self.assertEqual(fake.commands, ['AirbusFBW/SetWeightAndCG'])

    def test_cci_bins_and_zfw_readback(self):
        fake = LoaderXP(cargo_units='kg')
        fake.values['sim/aircraft/weight/acf_m_empty'] = 105337*self.simdata.LB_TO_KG
        fake.values['sim/flightmodel/weight/m_fixed'] = 43998*self.simdata.LB_TO_KG
        with patch.object(self.simdata,'xp',fake), patch.object(self.simdata,'detect_family',return_value='toliss'):
            result = self.simdata.load_plan_to_toliss(187,6090,20000,
                forward_cargo_lbs=3245,aft_cargo_lbs=2845,expected_zfw_lbs=152567,cargo_units='kg')
        self.assertAlmostEqual(fake.values['AirbusFBW/FwdCargo'],3245*self.simdata.LB_TO_KG)
        self.assertAlmostEqual(fake.values['AirbusFBW/AftCargo'],2845*self.simdata.LB_TO_KG)
        self.assertAlmostEqual(result['actual_zfw_lbs'],152653,delta=1)
        self.assertAlmostEqual(result['zfw_delta_lbs'],86,delta=1)

    def test_imperial_cargo_is_not_converted_twice(self):
        fake = LoaderXP()
        fake.values['toliss_airbus/iscsinterface/imp_unit_sel'] = 1
        with patch.object(self.simdata,'xp',fake), patch.object(self.simdata,'detect_family',return_value='toliss'):
            result = self.simdata.load_plan_to_toliss(190,6005,34760,
                forward_cargo_lbs=3199,aft_cargo_lbs=2806)
        self.assertEqual(fake.values['AirbusFBW/FwdCargo'],3199)
        self.assertEqual(fake.values['AirbusFBW/AftCargo'],2806)
        self.assertAlmostEqual(result['cargo_kg']*self.simdata.KG_TO_LB,6005)

    def test_iscs_preference_never_overrides_explicit_pound_units(self):
        for selector in (0,1,2,3):
            fake = LoaderXP()
            fake.values['toliss_airbus/iscsinterface/imp_unit_sel'] = selector
            with patch.object(self.simdata,'xp',fake), patch.object(self.simdata,'detect_family',return_value='toliss'):
                result = self.simdata.load_plan_to_toliss(190,6005,34760,
                    forward_cargo_lbs=3199,aft_cargo_lbs=2806,cargo_units='lb')
            self.assertEqual(fake.values['AirbusFBW/FwdCargo'],3199)
            self.assertEqual(fake.values['AirbusFBW/AftCargo'],2806)
            self.assertAlmostEqual(result['cargo_kg']*self.simdata.KG_TO_LB,6005)

    def test_cargo_tolerance_is_200_pounds_inclusive(self):
        for difference in (7,199,200,201,-200,-201):
            fake = LoaderXP()
            apply = fake.commandOnce
            def apply_with_offset(command):
                apply(command)
                fake.values['sim/flightmodel/weight/m_fixed'] += difference*self.simdata.LB_TO_KG
            fake.commandOnce = apply_with_offset
            with patch.object(self.simdata,'xp',fake), patch.object(self.simdata,'detect_family',return_value='toliss'):
                if abs(difference)<=200:
                    result = self.simdata.load_plan_to_toliss(190,6005,34760)
                    self.assertAlmostEqual(result['cargo_kg']*self.simdata.KG_TO_LB,6005+difference)
                else:
                    with self.assertRaisesRegex(ValueError,'Applied cargo differs'):
                        self.simdata.load_plan_to_toliss(190,6005,34760)

    def test_wrong_unit_selection_cannot_report_success(self):
        fake = LoaderXP(missing=['toliss_airbus/iscsinterface/imp_unit_sel'])
        fake.values['toliss_airbus/iscsinterface/imp_unit_sel'] = 1
        with patch.object(self.simdata,'xp',fake), patch.object(self.simdata,'detect_family',return_value='toliss'):
            with self.assertRaisesRegex(ValueError,'cargo units'):
                self.simdata.load_plan_to_toliss(190,6005,34760,cargo_units='kg')

    def test_bad_bins_do_not_write(self):
        fake = LoaderXP()
        with patch.object(self.simdata,'xp',fake), patch.object(self.simdata,'detect_family',return_value='toliss'):
            for bins in ((3100,3100),(3100,None)):
                with self.assertRaises(ValueError):
                    self.simdata.load_plan_to_toliss(187,6090,20000,forward_cargo_lbs=bins[0],aft_cargo_lbs=bins[1])
        self.assertFalse(fake.writes)

    def load(self, fake, *values):
        with patch.object(self.simdata, 'xp', fake), patch.object(
                self.simdata, 'detect_family', return_value='toliss'):
            return self.simdata.load_plan_to_toliss(*(values or (170,12346,36763)))

    def test_fallback_uses_toliss_core_fuel_setter(self):
        fake = LoaderXP(missing=['toliss_airbus/iscsinterface/setNewBlockFuel'])
        result = self.load(fake)
        self.assertEqual(result['fuel_dataref'], 'AirbusFBW/WriteFOB')
        self.assertAlmostEqual(fake.values['sim/flightmodel/weight/m_fuel_total'],36763*self.simdata.LB_TO_KG)

    def test_readonly_iscs_falls_back(self):
        fake = LoaderXP(readonly=['toliss_airbus/iscsinterface/setNewBlockFuel'])
        self.assertEqual(self.load(fake)['fuel_dataref'], 'AirbusFBW/WriteFOB')

    def test_preflight_missing_or_readonly_target_never_writes(self):
        for fake in [LoaderXP(missing=['AirbusFBW/AftCargo']),
                     LoaderXP(readonly=['AirbusFBW/FwdCargo']),
                     LoaderXP(missing=['AirbusFBW/SetWeightAndCG']),
                     LoaderXP(missing=['toliss_airbus/iscsinterface/setNewBlockFuel','AirbusFBW/WriteFOB']),
                     LoaderXP(missing=['sim/flightmodel/weight/m_fuel_total'])]:
            with self.assertRaises(ValueError):
                self.load(fake)
            self.assertEqual(fake.writes, [])
            self.assertEqual(fake.commands, [])

    def test_bad_inputs_never_write(self):
        for inputs in [(float('nan'),0,0),(1,-1,2),(1,2,float('inf'))]:
            fake = LoaderXP()
            with self.assertRaises(ValueError):
                self.load(fake,*inputs)
            self.assertEqual(fake.writes,[])

    def test_mid_write_failure_restores_previous_values(self):
        fake = LoaderXP(fail_once='AirbusFBW/AftCargo')
        before = dict(fake.values)
        with self.assertRaisesRegex(ValueError,'restored'):
            self.load(fake)
        for path,value in before.items():
            self.assertEqual(fake.values[path],value)

    def test_fuel_clamp_is_failure_and_restores_actual_fuel(self):
        fake = LoaderXP(clamp_fuel=True)
        before = dict(fake.values)
        with self.assertRaisesRegex(ValueError,'fuel'):
            self.load(fake)
        for path,value in before.items():
            self.assertEqual(fake.values[path],value)

    def test_manual_zfw_cg_does_not_use_gross_weight_cg(self):
        fake = LoaderXP(missing=['toliss_airbus/iscsinterface/zfwCG'])
        fake.values.update({'sim/aircraft/weight/acf_m_empty':47780,
                  'sim/flightmodel/weight/m_fixed':22000,
                  'AirbusFBW/CGLocationPercent':27.1})
        with patch.object(self.simdata,'xp',fake):
            result = self.simdata.sync_toliss_mcdu_weights()
            self.assertFalse(result['cg_uploaded'])
            self.assertFalse(any(k.endswith('/ZFWCG') for k,v in fake.writes))
            result = self.simdata.sync_toliss_mcdu_weights(zfw_cg_override=27.9)
        self.assertEqual(result['zfw_cg'],27.9)
        self.assertIn(('toliss_airbus/init/ZFWCG',27.9),fake.writes)
        self.assertFalse(any('CGLocationPercent' in key for key,value in fake.writes))

    def test_separate_cg_fields_are_read_without_cross_assignment(self):
        plugin = importlib.import_module('PI_NACCloseout')
        p = plugin.CloseoutPlugin.__new__(plugin.CloseoutPlugin)
        p.xml_data = None
        for key in ('w_user','w_folder','w_pax','w_cargo','w_ramp','w_cg','w_zfw','w_zfw_cg'):
            setattr(p,key,key)
        values = dict(w_user='test',w_folder='/tmp',w_pax='190',w_cargo='6005',
                      w_ramp='34760',w_cg='27.1',w_zfw='0',w_zfw_cg='27.9')
        fake = types.SimpleNamespace(getWidgetDescriptor=values.__getitem__)
        with patch.object(plugin,'xp',fake):
            p._read_inputs()
            self.assertEqual(p.cg_percent,27.1)
            self.assertEqual(p._sim_zfw_cg,27.9)
            values['w_zfw_cg'] = ''
            p._read_inputs()
            self.assertIsNone(p._sim_zfw_cg)

    def test_live_cargo_uses_applied_payload_not_requested_bins(self):
        values = {'sim/aircraft/weight/acf_m_empty':47780,
                  'sim/flightmodel/weight/m_fixed':19000+6005*self.simdata.LB_TO_KG,
                  'sim/flightmodel/weight/m_fuel_total':15000,
                  'AirbusFBW/NoPax':190,'AirbusFBW/FwdCargo':3199,'AirbusFBW/AftCargo':2806,
                  'AirbusFBW/CGLocationPercent':27.1,
                  'toliss_airbus/iscsinterface/zfwCG':27.9}
        with patch.object(self.simdata,'_read_num',side_effect=values.get), patch.object(self.simdata,'detect_family',return_value='toliss'):
            result = self.simdata.read_from_sim()
        self.assertAlmostEqual(result['cargo_lbs'],6005)
        self.assertEqual(result['cg_percent'],27.1)
        self.assertEqual(result['zfw_cg_percent'],27.9)

    def test_mcdu_sync_uses_iscs_calculated_values(self):
        fake = LoaderXP()
        fake.values.update({
            'sim/aircraft/weight/acf_m_empty':47780,
            'sim/flightmodel/weight/m_fixed':21340,
            'sim/flightmodel/weight/m_fuel_total':15000,
            'toliss_airbus/iscsinterface/zfw': 69120.0,
            'toliss_airbus/iscsinterface/zfwCG': 27.4,
        })
        with patch.object(self.simdata, 'xp', fake):
            result = self.simdata.sync_toliss_mcdu_weights()
        by_path = dict(fake.writes)
        self.assertAlmostEqual(by_path['toliss_airbus/init/ZFW'], 69120)
        self.assertAlmostEqual(by_path['toliss_airbus/init/ZFWCG'], 27.4)
        self.assertAlmostEqual(by_path['toliss_airbus/init/BlockFuel'],15000)
        self.assertAlmostEqual(result['zfw_tonnes'],69.12)
        self.assertAlmostEqual(result['block_fuel_tonnes'],15.0)
        self.assertTrue(result['cg_uploaded'])

    def test_mcdu_accepts_real_single_precision_kg_rounding(self):
        fake = LoaderXP(missing=['toliss_airbus/iscsinterface/zfwCG'])
        fake.values['sim/aircraft/weight/acf_m_empty'] = 47780
        fake.values['sim/flightmodel/weight/m_fixed'] = 21723.822265625
        write = fake.setDataf
        fake.setDataf = lambda ref,value:write(ref,struct.unpack('f',struct.pack('f',value))[0])
        with patch.object(self.simdata,'xp',fake):
            result = self.simdata.sync_toliss_mcdu_weights()
        self.assertAlmostEqual(result['zfw_tonnes'],69.503822265625)

    def test_mcdu_weight_tolerance_is_200_lb_inclusive(self):
        for offset in (7,200,-200,201,-201):
            fake = LoaderXP(missing=['toliss_airbus/iscsinterface/zfwCG'])
            fake.values['sim/aircraft/weight/acf_m_empty'] = 47780
            write = fake.setDataf
            def shifted(ref,value):
                write(ref,value + offset*self.simdata.LB_TO_KG if ref.endswith(('/ZFW','/BlockFuel')) else value)
            fake.setDataf = shifted
            with patch.object(self.simdata,'xp',fake):
                if abs(offset)<=200:
                    self.simdata.sync_toliss_mcdu_weights()
                else:
                    with self.assertRaisesRegex(ValueError,'did not accept'):
                        self.simdata.sync_toliss_mcdu_weights()

    def test_mcdu_preflight_and_failure_restore(self):
        for fake in (LoaderXP(missing=['toliss_airbus/init/BlockFuel']),
                     LoaderXP(fail_once='toliss_airbus/init/BlockFuel')):
            fake.values.update({'sim/aircraft/weight/acf_m_empty':47780,
                                'toliss_airbus/iscsinterface/zfwCG':27.4,
                                'toliss_airbus/init/ZFW':60,
                                'toliss_airbus/init/BlockFuel':10})
            with patch.object(self.simdata,'xp',fake):
                with self.assertRaises(ValueError):
                    self.simdata.sync_toliss_mcdu_weights()
            self.assertEqual(fake.values['toliss_airbus/init/ZFW'],60)
            self.assertEqual(fake.values['toliss_airbus/init/BlockFuel'],10)


if __name__ == '__main__':
    unittest.main()
