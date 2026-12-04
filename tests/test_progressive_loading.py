import unittest
import importlib
import sys
import types
from unittest.mock import patch
try:
    from NACCloseout.progressive_loading import LoadingPlan
except ImportError:
    from scripts.xppython.progressive_loading import LoadingPlan


class LoadingPlanTests(unittest.TestCase):
    def test_concurrent_rates_and_exact_final_targets(self):
        plan=LoadingPlan(dict(pax=0,forward=0,aft=0,fuel=0),dict(pax=190,forward=3199,aft=2806,fuel=34760))
        for _ in range(60):
            first=plan.step(1)
        self.assertEqual(first['pax'],15)
        self.assertEqual(first['forward']+first['aft'],800)
        self.assertEqual(first['fuel'],3000)
        self.assertFalse(first['done'])
        while not first['done']:
            first=plan.step(5)
        self.assertEqual({k:first[k] for k in plan.target},plan.target)
        self.assertEqual(first['remaining'],0)
        self.assertEqual(first['percent'],100)

    def test_existing_onboard_values_are_not_reset(self):
        start=dict(pax=90,forward=1000,aft=1000,fuel=20000)
        target=dict(pax=100,forward=1000,aft=1000,fuel=20000)
        plan=LoadingPlan(start,target)
        self.assertEqual(plan.duration,40)
        step=plan.step(0)
        self.assertEqual({k:step[k] for k in start},start)
        self.assertFalse(step['done'])

    def test_unloading_is_gradual_without_overshoot(self):
        start=dict(pax=190,forward=3199,aft=2806,fuel=34760)
        target=dict(pax=180,forward=2000,aft=2000,fuel=34000)
        plan=LoadingPlan(start,target)
        prior=start
        for _ in range(1000):
            step=plan.step(1)
            for key in start:
                self.assertGreaterEqual(step[key],target[key])
                self.assertLessEqual(step[key],prior[key])
            prior=step
            if step['done']:
                break
        self.assertTrue(step['done'])

    def test_stalls_do_not_jump_minutes_and_invalid_values_fail(self):
        start=dict(pax=0,forward=0,aft=0,fuel=0)
        plan=LoadingPlan(start,dict(pax=190,forward=3199,aft=2806,fuel=34760))
        plan.step(1000)
        self.assertEqual(plan.elapsed,5)
        with self.assertRaises(ValueError):
            plan.step(float('nan'))
        with self.assertRaises(ValueError):
            LoadingPlan(dict(start,pax=-1),start)


class LoadingControllerTests(unittest.TestCase):
    def setUp(self):
        try:
            with patch.dict(sys.modules,{'XPPython3':types.SimpleNamespace(xp=types.SimpleNamespace())}):
                self.module=importlib.import_module('PI_NACCloseout')
        except ImportError:
            self.skipTest('Complete plugin package required')
        p=self.module.CloseoutPlugin.__new__(self.module.CloseoutPlugin)
        self.p=p
        p.pax_count,p.cargo,p.plan_ramp=2,40,1000
        p.w_pax,p.w_cargo,p.w_ramp=1,2,3
        p._update_workflow_ui=lambda:None
        self.messages=[]; p._set_status=self.messages.append
        self.completed=[]; p._complete_aircraft_load=self.completed.append
        self.fields={1:'2',2:'40',3:'1000'}
        self.live=dict(family='toliss',pax_count=0,cargo_lbs=0,fob_lbs=0)
        self.refs={'sim/flightmodel/failures/onground_any':1,'sim/time/paused':0,
                   'AirbusFBW/FwdCargo':0,'AirbusFBW/AftCargo':0}
        self.calls=[]
        def load(pax,cargo,fuel,**options):
            self.calls.append((pax,cargo,fuel,options))
            self.live.update(pax_count=pax,cargo_lbs=cargo,fob_lbs=fuel)
            return dict(pax_count=pax)
        self.fake=types.SimpleNamespace(getNthAircraftModel=lambda index:('A321','ToLissA321.acf'),
            getWidgetDescriptor=self.fields.__getitem__,log=lambda message:None)
        self.contexts=[patch.object(self.module,'xp',self.fake),
            patch.object(self.module.simdata,'_read_num',side_effect=self.refs.get),
            patch.object(self.module.simdata,'read_from_sim',side_effect=lambda:dict(self.live)),
            patch.object(self.module.simdata,'load_plan_to_toliss',side_effect=load)]
        for context in self.contexts:
            context.start(); self.addCleanup(context.stop)

    def test_nonblocking_loading_finishes_only_after_final_step(self):
        self.p._start_realistic_loading(dict(forward_cargo_lbs=20,aft_cargo_lbs=20))
        self.assertFalse(self.p.aircraft_load_applied)
        self.assertFalse(self.calls)
        self.p._tick_loading(1)
        self.assertFalse(self.completed)
        self.assertLess(self.calls[-1][2],1000)
        for _ in range(25):
            if self.p._loading_task is None:
                break
            self.p._tick_loading(1)
        self.assertIsNone(self.p._loading_task)
        self.assertEqual(self.calls[-1][:3],(2,40,1000))
        self.assertEqual(len(self.completed),1)

    def test_pause_cancel_and_external_mass_changes_do_not_load(self):
        self.p._start_realistic_loading({})
        self.refs['sim/time/paused']=1
        self.p._tick_loading(5)
        self.assertEqual(self.p._loading_task['plan'].elapsed,0)
        self.assertFalse(self.calls)
        self.p._on_load_toliss_clicked()
        self.assertIsNone(self.p._loading_task)
        self.assertFalse(self.p.aircraft_load_applied)
        self.assertFalse(self.calls)
        self.refs['sim/time/paused']=0
        self.p._start_realistic_loading({})
        self.live['cargo_lbs']=1000
        self.p._tick_loading(1)
        self.assertIsNone(self.p._loading_task)
        self.assertFalse(self.calls)

    def test_instant_setting_uses_single_transaction(self):
        p=self.p
        p.instant_loading=True; p.xml_data={'icaocode':'A320'}; p.xml_mode='tps'; p.fetching=False
        p._read_inputs=lambda:None
        p._start_realistic_loading=lambda options:self.fail('Instant must bypass timed loader')
        self.assertTrue(p._on_load_toliss_clicked())
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.calls[0][:3],(2,40,1000))
        self.assertEqual(len(self.completed),1)

    def test_closeout_is_blocked_during_loading(self):
        self.p._start_realistic_loading({})
        self.p._read_inputs=lambda:self.fail('Must stop before reading/generating closeout')
        self.p._on_generate_clicked()
        self.assertIn('loading to complete',self.messages[-1])
