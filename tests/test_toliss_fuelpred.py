"""FUEL PRED command flow with simulator doubles; no live aircraft control."""
import unittest
import importlib
import sys
import types
from unittest.mock import patch
try:
    from NACCloseout.toliss_fuelpred import FuelPredCG
except ImportError:
    from scripts.xppython.toliss_fuelpred import FuelPredCG


class Sim:
    KG_TO_LB = 2.20462262
    def __init__(self):
        self.data = dict(family='toliss',cg_percent=27.2,zfw_lbs=150000,fob_lbs=34000)
        self.refs = {'toliss_airbus/init/ZFW':150000/self.KG_TO_LB,
                     'toliss_airbus/init/BlockFuel':34000/self.KG_TO_LB,
                     'toliss_airbus/init/ZFWCG':23.2,'AirbusFBW/FMSCGLocation':23.0}
    def read_from_sim(self):
        return dict(self.data)
    def _read_num(self,key):
        return self.refs.get(key)


class XP:
    def __init__(self,sim):
        self.sim = sim
        self.scratch = ''
        self.title = 'INIT B'
        self.label = '              GW/CG'
        self.keys = []
        self.aircraft = 'ToLissA321.acf'
        self.accept = True
    def getNthAircraftModel(self,index):
        return 'A321',self.aircraft
    def findCommand(self,key):
        return key
    def commandOnce(self,command):
        key = command.removeprefix('AirbusFBW/MCDU1')
        self.keys.append(key)
        if key == 'FuelPred':
            self.title = 'FUEL PRED'
        elif key.startswith('LSK'):
            if self.accept:
                self.sim.refs['AirbusFBW/FMSCGLocation'] = float(self.scratch[1:])
                self.sim.refs['toliss_airbus/init/ZFWCG'] = 27.9
                self.scratch = ''
            else:
                self.scratch = 'NOT ALLOWED'
        else:
            char = {'KeySlash':'/','KeyDecimal':'.'}.get(key,key[-1])
            self.scratch += char
    def findDataRef(self,path):
        return path
    def getDatab(self,ref,buffer=None):
        key = ref.removeprefix('AirbusFBW/MCDU1')
        value = (self.title if key=='titlew' else self.label if key=='label3w'
                 else self.scratch if key=='spw' else '')
        data = value.encode('ascii')
        if buffer is None:
            return len(data)
        buffer[:] = data


class FuelPredTests(unittest.TestCase):
    def setUp(self):
        self.sim = Sim()
        self.xp = XP(self.sim)
    def run_task(self,task):
        for _ in range(20):
            result = task.step()
            if result:
                return result
        self.fail('Task did not complete')
    def test_real_key_sequence_and_derived_cg(self):
        result = self.run_task(FuelPredCG(self.xp,self.sim))
        self.assertEqual(self.xp.keys,['FuelPred','KeySlash','Key2','Key7','KeyDecimal','Key2','LSK3R'])
        self.assertEqual(result['gw_cg'],27.2)
        self.assertEqual(result['zfw_cg'],27.9)
    def test_left_field_location_is_not_hardcoded(self):
        self.xp.label = ' GW / CG'
        self.run_task(FuelPredCG(self.xp,self.sim))
        self.assertEqual(self.xp.keys[-1],'LSK3L')
    def test_preserves_existing_scratchpad(self):
        self.xp.scratch = 'PILOT TEXT'
        with self.assertRaisesRegex(ValueError,'scratchpad'):
            FuelPredCG(self.xp,self.sim)
        self.assertFalse(self.xp.keys)
    def test_missing_command_fails_before_any_key(self):
        self.xp.findCommand = lambda key:None
        with self.assertRaises(ValueError):
            FuelPredCG(self.xp,self.sim)
        self.assertFalse(self.xp.keys)
    def test_page_change_stops_typing(self):
        task = FuelPredCG(self.xp,self.sim)
        task.step()
        self.xp.title = 'PERF'
        with self.assertRaisesRegex(ValueError,'left FUEL PRED'):
            task.step()
        self.assertEqual(self.xp.keys,['FuelPred'])
    def test_user_scratchpad_change_is_not_cleared(self):
        task = FuelPredCG(self.xp,self.sim)
        task.step()
        self.xp.scratch = 'PILOT'
        with self.assertRaises(ValueError):
            task.step()
        self.assertEqual(self.xp.scratch,'PILOT')
    def test_load_change_and_aircraft_change_stop(self):
        for change in ('mass','aircraft'):
            self.setUp()
            task = FuelPredCG(self.xp,self.sim)
            if change=='mass':
                self.sim.data['zfw_lbs'] += 100
            else:
                self.xp.aircraft = 'other.acf'
            with self.assertRaises(ValueError):
                task.step()
            self.assertFalse(self.xp.keys)
    def test_rejection_does_not_claim_completion(self):
        self.xp.accept = False
        with self.assertRaisesRegex(ValueError,'did not accept'):
            self.run_task(FuelPredCG(self.xp,self.sim))
    def test_missing_or_stale_fms_readback_fails(self):
        self.sim.refs['toliss_airbus/init/ZFW'] = 1
        with self.assertRaisesRegex(ValueError,'not verified'):
            self.run_task(FuelPredCG(self.xp,self.sim))
    def test_timeout_and_missing_label(self):
        now = [0]
        task = FuelPredCG(self.xp,self.sim,clock=lambda:now[0])
        now[0] = 46
        with self.assertRaisesRegex(ValueError,'timed out'):
            task.step()
        self.xp.label = ''
        with self.assertRaisesRegex(ValueError,'not identified'):
            self.run_task(FuelPredCG(self.xp,self.sim))

    def test_tonnes_written_to_kg_accessors_are_rejected(self):
        for key in ('toliss_airbus/init/ZFW','toliss_airbus/init/BlockFuel'):
            self.setUp()
            self.sim.refs[key] /= 1000
            with self.assertRaisesRegex(ValueError,'not verified'):
                self.run_task(FuelPredCG(self.xp,self.sim))

    def test_final_weight_check_allows_200_lb_not_201(self):
        for offset in (200,-200,201,-201):
            self.setUp()
            self.sim.refs['toliss_airbus/init/ZFW'] += offset/self.sim.KG_TO_LB
            if abs(offset)<=200:
                self.run_task(FuelPredCG(self.xp,self.sim))
            else:
                with self.assertRaisesRegex(ValueError,'not verified'):
                    self.run_task(FuelPredCG(self.xp,self.sim))


class PluginCompletionTests(unittest.TestCase):
    def plugin(self):
        try:
            with patch.dict(sys.modules,{'XPPython3':types.SimpleNamespace(xp=types.SimpleNamespace())}):
                return importlib.import_module('PI_NACCloseout')
        except ImportError:
            self.skipTest('Full plugin package needed for integration tests')

    def test_closeout_runs_only_after_verified_backfill(self):
        module = self.plugin()
        p = module.CloseoutPlugin.__new__(module.CloseoutPlugin)
        p._fuelpred_task = types.SimpleNamespace(step=lambda:dict(gw_cg=27.2,zfw_cg=27.9,zfw_lbs=150000))
        p.w_zfw = 1
        p._sync_widgets_from_state = lambda:None
        completed = []
        p._on_generate_clicked = lambda:completed.append((p._fuelpred_done,p.cg_percent,p._sim_zfw_cg,p.zfw_override))
        with patch.object(module,'xp',types.SimpleNamespace(setWidgetDescriptor=lambda *args:None)):
            p._tick_fuelpred()
        self.assertEqual(completed,[(True,27.2,27.9,150000)])
        self.assertFalse(p._fuelpred_done)
        self.assertIsNone(p._fuelpred_task)

    def test_known_zfw_cg_bypasses_all_scratchpad_commands(self):
        module = self.plugin()
        for calculated in (27.9,None):
            p = module.CloseoutPlugin.__new__(module.CloseoutPlugin)
            p._read_inputs = lambda:None
            p.xml_data = {}; p.xml_mode = 'tps'; p.aircraft_load_applied = True
            # Nonempty flight identity only needs to be present on this path.
            p.xml_data = {'icaocode':'A321'}
            p.pax_count,p.cargo,p.plan_ramp = 190,6005,34760
            p._loaded_aircraft_values = (190,6005,34760)
            p._sim_zfw_cg = 27.9
            results = []
            p._finish_mcdu_balance = results.append
            live = dict(cg_percent=27.2,zfw_cg_percent=calculated,zfw_lbs=150000)
            with patch.object(module.simdata,'detect_family',return_value='toliss'), \
                 patch.object(module.simdata,'read_from_sim',return_value=live), \
                 patch.object(module.simdata,'sync_toliss_mcdu_weights',return_value={'zfw_cg':27.9}), \
                 patch.object(module,'FuelPredCG',side_effect=AssertionError('Scratchpad must not be touched')):
                p._on_generate_clicked()
            self.assertEqual(results,[dict(gw_cg=27.2,zfw_cg=27.9,zfw_lbs=150000)])

    def test_pending_and_failed_backfill_cannot_finish_closeout(self):
        module = self.plugin()
        p = module.CloseoutPlugin.__new__(module.CloseoutPlugin)
        p._fuelpred_task = types.SimpleNamespace(step=lambda:None)
        p._on_generate_clicked = lambda:self.fail('Premature closeout')
        p._tick_fuelpred()
        self.assertIsNotNone(p._fuelpred_task)
        p.closeout_completed = True
        p._fuelpred_task.step = lambda:(_ for _ in ()).throw(ValueError('test rejection'))
        p._update_workflow_ui = lambda:None
        messages = []
        p._set_status = messages.append
        with patch.object(module,'xp',types.SimpleNamespace(log=lambda *args:None)):
            p._tick_fuelpred()
        self.assertIsNone(p._fuelpred_task)
        self.assertFalse(p.closeout_completed)
        self.assertIn('not complete',messages[0])


if __name__=='__main__':
    unittest.main()
