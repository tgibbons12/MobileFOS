import unittest
import importlib
import sys
import types
from unittest.mock import patch
try:
    from NACCloseout.loading_controls import resolve_zfw_cg,adjusted_value,closeout_value
except ImportError:
    from scripts.xppython.loading_controls import resolve_zfw_cg,adjusted_value,closeout_value


class LoadingHelperTests(unittest.TestCase):
    def test_zfw_cg_precedence_and_cci_fallback(self):
        packet = {'aim_cg':{'basis':'ZFW','value':23.2}}
        self.assertEqual(resolve_zfw_cg({'zfw_cg_percent':27},26,packet),(27,'SIM'))
        self.assertEqual(resolve_zfw_cg({},26,packet),(26,'SIM/EFB'))
        self.assertEqual(resolve_zfw_cg({},None,packet),(23.2,'CCI'))
        self.assertEqual(resolve_zfw_cg({},None,{'aim_cg':{'basis':'TOW','value':23}}),(None,'UNAVAILABLE'))
        self.assertEqual(resolve_zfw_cg({},None,{'aim_cg':{'basis':'ZFW','value':float('nan')}}),(None,'UNAVAILABLE'))

    def test_steps_are_whole_and_nonnegative(self):
        self.assertEqual(adjusted_value('187',1),188)
        self.assertEqual(adjusted_value('6005',100),6105)
        self.assertEqual(adjusted_value('10',-100),0)

    def test_closeout_value_column(self):
        for label,value in [('TOW',187193),('FOB',34404),('ZFW',152789),('CGO WGT',6092),('CREW',6)]:
            line = closeout_value(label,value)
            self.assertEqual(len(line),15)
            self.assertEqual(line[9:15].strip(),str(value))


class WidgetXP:
    def __init__(self):
        self.widgets = {}; self.props = {}; self.hidden = []
    def __getattr__(self,name):
        return name
    def createWidget(self,*args):
        handle = len(self.widgets)+1
        self.widgets[handle] = args
        return handle
    def setWidgetProperty(self,*args):
        self.props[args[:2]] = args[2]
    def addWidgetCallback(self,*args):
        pass
    def hideWidget(self,widget):
        self.hidden.append(widget)
    def setWidgetDescriptor(self,widget,value):
        args = list(self.widgets[widget]); args[5]=value
        self.widgets[widget] = tuple(args)
    def getWidgetDescriptor(self,widget):
        return self.widgets[widget][5]


class LoadingPluginTests(unittest.TestCase):
    def plugin(self):
        try:
            with patch.dict(sys.modules,{'XPPython3':types.SimpleNamespace(xp=types.SimpleNamespace())}):
                return importlib.import_module('PI_NACCloseout')
        except ImportError:
            self.skipTest('Complete plugin package required')

    def test_compact_ui_geometry_and_advanced_parenting(self):
        module = self.plugin(); p = module.CloseoutPlugin.__new__(module.CloseoutPlugin)
        for name,value in dict(username='test',output_folder='/tmp',pax_count=187,cargo=6005,
             plan_ramp=34760,fuel_override_enabled=False,_button_states={},cg_percent=26.4,
             zfw_override=0,status='Ready').items():
            setattr(p,name,value)
        p._apply_mode_visibility=lambda:None; p._update_workflow_ui=lambda:None
        fake = WidgetXP()
        with patch.object(module,'xp',fake):
            p._build_ui()
        self.assertEqual(len(p._load_step_buttons),6)
        self.assertEqual(fake.widgets[p.advanced_window][4],0)
        self.assertEqual(fake.widgets[p.w_temp][7],p.advanced_window)
        self.assertEqual(fake.widgets[p.w_zfw][7],p.advanced_window)
        self.assertEqual(fake.widgets[p.btn_generate_tps][7],p.window)
        self.assertEqual(fake.widgets[p.btn_advanced][7],p.window)
        for handle,args in fake.widgets.items():
            parent = args[7]
            if not parent:
                continue
            bounds = fake.widgets[parent]
            self.assertGreaterEqual(args[0],bounds[0],args[5])
            self.assertLessEqual(args[2],bounds[2],args[5])
            self.assertLessEqual(args[1],bounds[1],args[5])
            self.assertGreaterEqual(args[3],bounds[3],args[5])

    def test_step_changes_plan_and_enables_fuel_override_without_loading(self):
        module = self.plugin(); p=module.CloseoutPlugin.__new__(module.CloseoutPlugin)
        p.fetching=False; p.w_ramp=1; p.w_fuel_override=2; p.w_zfw=3; p.w_zfw_cg=4
        p._button_states={}; p._update_workflow_ui=lambda:None; p._set_status=lambda value:None
        p._zfw_cg_for_display=lambda:(23.2,'CCI')
        fake=WidgetXP()
        for value in ('34760','','0','27.0'):
            fake.createWidget(0,0,0,0,1,value,0,0,'field')
        with patch.object(module,'xp',fake), patch.object(module.simdata,'load_plan_to_toliss',side_effect=AssertionError('Must not load')):
            p._adjust_load_value(p.w_ramp,'plan_ramp',100)
        self.assertEqual(p.plan_ramp,34860)
        self.assertTrue(p.fuel_override_enabled)
        self.assertFalse(p.aircraft_load_applied)
        self.assertIsNone(p._sim_zfw_cg)
        self.assertEqual(fake.getWidgetDescriptor(4),'23.2 CCI')

    def test_tps_receives_resolved_zfw_cg(self):
        module=self.plugin(); p=module.CloseoutPlugin.__new__(module.CloseoutPlugin)
        p._read_inputs=lambda:None; p.xml_data={'valid_runways':[{'id':'25R'}],'est_tow_xml':150000}
        p.xml_mode='tps'; p.scenario_key='PLANNED'; p.output_folder='/tmp'; p.cg_percent=26.4
        p._loading_task={'active':True}
        p._get_selected_runways=lambda:[{'id':'25R'}]; p._apply_conditions=lambda uplink:False
        p._zfw_cg_for_display=lambda:(27.0,'SIM/EFB')
        p._record_acars_output=lambda *args:None; p._set_status=lambda value:None; p._persist_config=lambda:None
        with patch.object(module,'planned_weights',return_value=({},dict(TOW=150000))), \
             patch.object(module,'generate_tps',return_value='/tmp/preview.txt') as generate:
            p._on_generate_tps_clicked()
        self.assertEqual(generate.call_args.args[0]['ZFW CG'],27.0)
        self.assertEqual(generate.call_args.args[0]['ZFW CG Source'],'SIM/EFB')

    def test_cci_display_is_not_accepted_as_measured_mcdu_cg(self):
        module=self.plugin(); p=module.CloseoutPlugin.__new__(module.CloseoutPlugin)
        p.xml_data=None
        fake=WidgetXP()
        for name,value in [('w_user','test'),('w_folder','/tmp'),('w_pax','187'),
                           ('w_cargo','6005'),('w_ramp','34760'),('w_cg','26.4'),
                           ('w_zfw_cg','23.2 CCI'),('w_zfw','0')]:
            handle=fake.createWidget(0,0,0,0,1,value,0,0,'field')
            setattr(p,name,handle)
        with patch.object(module,'xp',fake):
            p._read_inputs()
        self.assertIsNone(p._sim_zfw_cg)
