"""
NAC Closeout -- XPPython3 plugin.

Ported from the closeout half of TAKEOFF_PERF.py (the Tkinter desktop tool).
Only the closeout/loadsheet path is here: fetch the SimBrief OFP, take a
handful of numbers (pax, cargo, ramp fuel, CG%), write the ACARS-style
closeout .txt. No TLR/runway performance, no Tkinter.

UI is built on X-Plane's native XPWidgets toolkit rather than Tkinter or
ImGui:
  - Tkinter needs macOS's AppKit main thread, which X-Plane's sim loop
    already owns -- a background Tk window would block the sim or crash.
  - ImGui (via XPPython3's xp_imgui helper) needs PyOpenGL, which has a
    known ctypes/find_library breakage on Apple Silicon macOS that needs
    manual patching to fix.
XPWidgets has neither problem: it's X-Plane's own built-in UI toolkit,
no extra Python packages required.

The SimBrief fetch is a blocking network call, so it runs on a background
thread. XPWidgets/XPLM calls are only safe from the main thread, so the
worker thread never touches widgets directly -- it just stores the result,
and a flight loop callback (which always runs on the main thread) picks it
up and updates the window on the next tick.
"""
import os
import copy
import random
import subprocess
import threading
import xml.etree.ElementTree as ET

from XPPython3 import xp

from NACCloseout import core
from NACCloseout import pwb_core
from NACCloseout import simdata
from NACCloseout.loading_controls import resolve_zfw_cg, adjusted_value
from NACCloseout.progressive_loading import LoadingPlan
from NACCloseout.toliss_fuelpred import FuelPredCG
from NACCloseout.tps_scenario import planned_weights
from NACCloseout.closeout import generate_closeout
from NACCloseout.tps import generate_tps
from NACCloseout.pwb import generate_combined_output
from NACCloseout.config import load_config, save_config
from NACCloseout.aim_cg import fetch_aim_cg
from NACCloseout.runway_index import load_runway_index, get_intersection_groups
from NACCloseout.intersection_performance import estimate_intersection

PLUGIN_NAME = "NAC ACARS"
PLUGIN_SIG = "nac.closeout.xppython3"
PLUGIN_DESC = "ACARS flight messages, FPR, PDC, ATIS and takeoff performance."

DEFAULT_OUTPUT_FOLDER = os.path.expanduser(
    "~/Library/Mobile Documents/com~apple~CloudDocs/BRIEFING"
)

WINDOW_LEFT, WINDOW_TOP, WINDOW_RIGHT, WINDOW_BOTTOM = 100, 830, 660, 50
ROW_H = 24
ROW_H_SMALL = 16
LABEL_W = 110
MAX_RUNWAY_ROWS = 8

SCENARIO_LABELS = [
    ('PLANNED', 'Planned OFP weights / conditions'),
    ('DRY_PTOW', 'Dry -- planned weights'),
    ('DRY_CURRENT', 'Dry -- load current weights as new TPS scenario'),
    ('WET_PTOW', 'Wet -- planned weights'),
    ('WET_CURRENT', 'Wet -- load current weights as new TPS scenario'),
]

EDIT_LEFT, EDIT_TOP, EDIT_RIGHT, EDIT_BOTTOM = 700, 830, 1060, 480
MAX_INTXN_ROWS = 3  # matches runway_index.get_intersection_groups' max of 3 bands


class CloseoutPlugin:
    def __init__(self):
        cfg = load_config()
        self.username = cfg.get('username', 'tgibbons')
        self.aim_cg_packet = None
        self.output_folder = cfg.get('output_folder', DEFAULT_OUTPUT_FOLDER)
        self.pax_count = cfg.get('pax_count', 150)
        self.cargo = cfg.get('cargo', 2000)
        self.plan_ramp = cfg.get('plan_ramp', 20000)
        self.fuel_override_enabled = bool(cfg.get('fuel_override_enabled', False))
        self.instant_loading = bool(cfg.get('instant_loading',False))
        self._button_states = {}
        self.cg_percent = cfg.get('cg_percent', 25.0)
        self.toliss_cargo_kg = False  # This installation and CCI use pounds.
        self.zfw_override = cfg.get('zfw_override', 0)

        self.xml_data = None
        self.tps_weight_snapshot = None
        self.xml_mode = 'tps'  # which parser produced self.xml_data: 'tps' or 'aerodata'
        # Explicit picker mode -- 'tps' or 'aerodata'. Set directly and only
        # by _set_picker_mode(), which each picker button calls with its own
        # fixed target value. No boolean/checkbox indirection: each button
        # says outright which mode it is, so there's nothing to toggle or
        # to fall out of sync -- the string here IS the mode.
        cfg_aerodata = cfg.get('aerodata_mode', False)
        self.picker_mode = 'aerodata' if cfg_aerodata else 'tps'
        self.status = "Not fetched yet."
        self.fetching = False
        self._sim_oew_override = None
        self._sim_zfw_cg = None
        self.aircraft_load_applied = False
        self.closeout_completed = False
        self._loaded_aircraft_values = None

        self._lock = threading.Lock()
        self._pending_status = None
        self._pending_xml_data = False  # False = nothing pending
        self._pending_xml_value = None
        self._pending_xml_mode = 'tps'

        # rwy_id -> {'v1','vr','v2','flex','flaps': str, '_intxn_group': dict|None}
        self.runway_overrides = {}
        self.edit_current_runway = None
        self.edit_intxn_groups = []

        self.window = None
        self.edit_window = None
        self._build_ui()
        self._build_edit_window()
        from NACCloseout.acars_ui import AcarsPage
        self.acars = AcarsPage(self)
        xp.hideWidget(self.window)
        self.enabled = True
        self.plugins_menu = xp.findPluginsMenu()
        self.menu_item_idx = xp.appendMenuItem(self.plugins_menu, PLUGIN_NAME, 0)
        self.menu = xp.createMenu(PLUGIN_NAME, self.plugins_menu, self.menu_item_idx, self.menu_handler, None)
        xp.appendMenuItem(self.menu, "Open ACARS", 1)
        xp.appendMenuItem(self.menu, "Performance / Closeout", 2)

        # Named command so the window can be bound to a physical key via
        # X-Plane's own Settings -> Keyboard screen (search "NAC Closeout").
        self.cmd_toggle = xp.createCommand("NACCloseout/toggle_window", "NAC ACARS: Toggle Window")
        xp.registerCommandHandler(self.cmd_toggle, self._cmd_toggle_handler, 1, None)

        self.flight_loop_id = xp.createFlightLoop(self._flight_loop, phase=xp.FlightLoop_Phase_AfterFlightModel)
        xp.scheduleFlightLoop(self.flight_loop_id, 1.0, 1)

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _create_widget(self,*args):
        args = list(args)
        if getattr(self,'_capture_advanced',False) and args[7]==self.window:
            args[0] += 20
            args[2] += 20
            args[1] += self._advanced_y_offset
            args[3] += self._advanced_y_offset
            args[7] = self.advanced_window
        return xp.createWidget(*args)

    def _advanced_callback(self,message,widget_id,param1,param2):
        if message==xp.Message_CloseButtonPushed:
            xp.hideWidget(self.advanced_window)
            return 1
        return self._widget_callback(message,widget_id,param1,param2)

    def _build_ui(self):
        self.window = self._create_widget(
            WINDOW_LEFT, WINDOW_TOP, WINDOW_RIGHT, WINDOW_TOP-500,
            1, PLUGIN_NAME, 1, 0, xp.WidgetClass_MainWindow
        )
        xp.setWidgetProperty(self.window, xp.Property_MainWindowType, xp.MainWindowStyle_MainWindow)
        xp.setWidgetProperty(self.window, xp.Property_MainWindowHasCloseBoxes, 1)
        self.advanced_window = self._create_widget(
            WINDOW_LEFT+20,WINDOW_TOP-40,WINDOW_RIGHT+20,WINDOW_TOP-500,
            0,'NAC ACARS - Advanced',1,0,xp.WidgetClass_MainWindow)
        xp.setWidgetProperty(self.advanced_window,xp.Property_MainWindowType,xp.MainWindowStyle_MainWindow)
        xp.setWidgetProperty(self.advanced_window,xp.Property_MainWindowHasCloseBoxes,1)
        xp.addWidgetCallback(self.advanced_window,self._advanced_callback)

        y = WINDOW_TOP - 30

        # Explicit two-way mode picker (replaces the old single AERODATA
        # checkbox). Two push buttons, side by side; clicking one sets mode
        # to that value outright rather than toggling a shared flag, so
        # there's no ambiguous "checked but nothing changed" state. The
        # active button's caption gets a >> marker and the inactive one
        # doesn't, so the current mode is visually obvious at a glance.
        self._create_widget(WINDOW_LEFT + 10, y, WINDOW_LEFT + 60, y - 20, 1,
                         "Mode:", 0, self.window, xp.WidgetClass_Caption)
        picker_w = (WINDOW_RIGHT - 10 - (WINDOW_LEFT + 65)) // 2
        self.btn_mode_tps = self._create_widget(
            WINDOW_LEFT + 65, y, WINDOW_LEFT + 65 + picker_w - 4, y - 20,
            1, "", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.btn_mode_tps, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_mode_tps, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)
        self.btn_mode_aerodata = self._create_widget(
            WINDOW_LEFT + 65 + picker_w, y, WINDOW_RIGHT - 10, y - 20,
            1, "", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.btn_mode_aerodata, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_mode_aerodata, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)
        y -= ROW_H

        self.w_user = self._add_row("SimBrief user", self.username, y)
        y -= ROW_H

        self._create_widget(WINDOW_LEFT + 10, y, WINDOW_LEFT + LABEL_W, y - 18, 1,
                         "Output folder", 0, self.window, xp.WidgetClass_Caption)
        self.w_folder = self._create_widget(WINDOW_LEFT + LABEL_W + 10, y, WINDOW_RIGHT - 80, y - 18,
                                         1, self.output_folder, 0, self.window, xp.WidgetClass_TextField)
        xp.setWidgetProperty(self.w_folder, xp.Property_TextFieldType, xp.TextEntryField)
        xp.setWidgetProperty(self.w_folder, xp.Property_MaxCharacters, 250)
        self.btn_paste_folder = self._create_widget(WINDOW_RIGHT - 75, y, WINDOW_RIGHT - 10, y - 18,
                                                 1, "Paste", 0, self.window, xp.WidgetClass_Button)
        xp.setWidgetProperty(self.btn_paste_folder, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_paste_folder, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)
        y -= ROW_H

        # Keep the primary ToLiss workflow together and near the top. Fetching
        # only reads the OFP; loading changes ISCS; generating the closeout is
        # the only step that subsequently writes ZFW/ZFWCG to the MCDU.
        self.btn_fetch = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_LEFT + 175, y - 20, 1,
            "1  Fetch OFP", 0, self.window, xp.WidgetClass_Button
        )
        self.btn_load_toliss = self._create_widget(
            WINDOW_LEFT + 185, y, WINDOW_LEFT + 365, y - 20, 1,
            "2  Load Aircraft", 0, self.window, xp.WidgetClass_Button
        )
        self.btn_generate = self._create_widget(
            WINDOW_LEFT + 375, y, WINDOW_RIGHT - 10, y - 20, 1,
            "3  Generate Closeout", 0, self.window, xp.WidgetClass_Button
        )
        for button in (self.btn_fetch, self.btn_load_toliss, self.btn_generate):
            xp.setWidgetProperty(button, xp.Property_ButtonType, xp.PushButton)
            xp.setWidgetProperty(button, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)
        y -= ROW_H + 6

        self._load_step_buttons = {}
        self.w_pax = self._add_load_row('Pax count',self.pax_count,y,(-10,-1,1,10),'pax_count')
        y -= ROW_H
        self.w_cargo = self._add_load_row('Cargo (lb)',self.cargo,y,(-500,-100,100,500),'cargo')
        y -= ROW_H
        self.w_ramp = self._add_load_row('Fuel (lb)',self.plan_ramp,y,(-1000,-100,100,1000),'plan_ramp')
        y -= ROW_H
        self.w_fuel_override = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_LEFT + 30, y - 18, 1, "",
            0, self.window, xp.WidgetClass_Button)
        xp.setWidgetProperty(self.w_fuel_override, xp.Property_ButtonType, xp.RadioButton)
        xp.setWidgetProperty(self.w_fuel_override, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
        xp.setWidgetProperty(self.w_fuel_override, xp.Property_ButtonState, int(self.fuel_override_enabled))
        self._button_states[self.w_fuel_override] = int(self.fuel_override_enabled)
        self._create_widget(WINDOW_LEFT + 35, y, WINDOW_LEFT + 280, y - 18,
                        1, "Use fuel override (otherwise OFP)", 0, self.window, xp.WidgetClass_Caption)
        self.btn_randomize = self._create_widget(
            WINDOW_LEFT + 290, y, WINDOW_RIGHT - 10, y - 20, 1,
            "Use CCI load", 0, self.window, xp.WidgetClass_Button)
        xp.setWidgetProperty(self.btn_randomize, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_randomize, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)
        y -= ROW_H
        self._create_widget(WINDOW_LEFT+10,y,WINDOW_LEFT+105,y-18,1,'GW CG % MAC',0,self.window,xp.WidgetClass_Caption)
        self.w_cg = self._create_widget(WINDOW_LEFT+110,y,WINDOW_LEFT+175,y-18,1,str(self.cg_percent),0,self.window,xp.WidgetClass_TextField)
        self._create_widget(WINDOW_LEFT+185,y,WINDOW_LEFT+275,y-18,1,'ZFW CG',0,self.window,xp.WidgetClass_Caption)
        self.w_zfw_cg = self._create_widget(WINDOW_LEFT+280,y,WINDOW_LEFT+345,y-18,1,'',0,self.window,xp.WidgetClass_TextField)
        self.w_cargo_kg = None
        self._create_widget(WINDOW_LEFT+355,y,WINDOW_RIGHT-10,y-18,1,'Loading units: lb',0,self.window,xp.WidgetClass_Caption)
        y -= ROW_H

        self._capture_advanced = True
        self._advanced_y_offset = WINDOW_TOP-70-y
        self.w_zfw_chk = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_LEFT + 30, y - 18, 1, "", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.w_zfw_chk, xp.Property_ButtonType, xp.RadioButton)
        xp.setWidgetProperty(self.w_zfw_chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
        self._create_widget(WINDOW_LEFT + 35, y, WINDOW_LEFT + LABEL_W + 30, y - 18, 1,
                         "Override ZFW", 0, self.window, xp.WidgetClass_Caption)
        self.w_zfw = self._create_widget(
            WINDOW_LEFT + LABEL_W + 40, y, WINDOW_LEFT+260, y - 18,
            1, str(self.zfw_override), 0, self.window, xp.WidgetClass_TextField
        )
        xp.setWidgetProperty(self.w_zfw, xp.Property_TextFieldType, xp.TextEntryField)
        xp.setWidgetProperty(self.w_zfw, xp.Property_MaxCharacters, 20)
        self.w_instant_load = self._create_widget(WINDOW_LEFT+280,y,WINDOW_LEFT+300,y-18,1,'',0,self.window,xp.WidgetClass_Button)
        xp.setWidgetProperty(self.w_instant_load,xp.Property_ButtonType,xp.RadioButton)
        xp.setWidgetProperty(self.w_instant_load,xp.Property_ButtonBehavior,xp.ButtonBehaviorCheckBox)
        xp.setWidgetProperty(self.w_instant_load,xp.Property_ButtonState,int(getattr(self,'instant_loading',False)))
        self._create_widget(WINDOW_LEFT+315,y,WINDOW_RIGHT-10,y-18,1,'Instant loading',0,self.window,xp.WidgetClass_Caption)
        self._capture_advanced = False

        self.runway_caption = self._create_widget(WINDOW_LEFT + 10, y, WINDOW_RIGHT - 10, y - 14, 1,
                         "Runway (select one for TPS output):",
                         0, self.window, xp.WidgetClass_Caption)
        y -= ROW_H_SMALL

        self.current_runway_ids = []
        self.selected_runway_id = None
        self.pwb_selected_runway_ids = None
        self.runway_rows = []
        for _ in range(MAX_RUNWAY_ROWS):
            chk = self._create_widget(
                WINDOW_LEFT + 15, y, WINDOW_LEFT + 33, y - 14, 0, "", 0, self.window, xp.WidgetClass_Button
            )
            xp.setWidgetProperty(chk, xp.Property_ButtonType, xp.RadioButton)
            xp.setWidgetProperty(chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
            label = self._create_widget(WINDOW_LEFT + 38, y, WINDOW_RIGHT - 10, y - 14, 0, "",
                                     0, self.window, xp.WidgetClass_Caption)
            self.runway_rows.append({'chk': chk, 'label': label})
            y -= ROW_H_SMALL
        y -= 6

        self.btn_edit_runway = self._create_widget(WINDOW_LEFT+10,y,WINDOW_LEFT+220,y-20,1,
            'Runway / Intersection...',0,self.window,xp.WidgetClass_Button)
        self.btn_advanced = self._create_widget(WINDOW_LEFT+230,y,WINDOW_LEFT+350,y-20,1,
            'Advanced...',0,self.window,xp.WidgetClass_Button)
        self.btn_generate_tps = self._create_widget(WINDOW_LEFT+360,y,WINDOW_RIGHT-10,y-20,1,
            'Generate TPS',0,self.window,xp.WidgetClass_Button)
        self.btn_generate_pwb = self._create_widget(WINDOW_LEFT+360,y,WINDOW_RIGHT-10,y-20,0,
            'Generate PWB',0,self.window,xp.WidgetClass_Button)
        for button in (self.btn_edit_runway,self.btn_advanced,self.btn_generate_tps,self.btn_generate_pwb):
            xp.setWidgetProperty(button,xp.Property_ButtonType,xp.PushButton)
            xp.setWidgetProperty(button,xp.Property_ButtonBehavior,xp.ButtonBehaviorPushButton)
        main_status_y = y-34
        self._capture_advanced = True
        self._advanced_y_offset = WINDOW_TOP-106-y

        self._create_widget(WINDOW_LEFT + 10, y, WINDOW_RIGHT - 10, y - 14, 1,
                         "TPS scenario (PWB always uses live weights):", 0, self.window, xp.WidgetClass_Caption)
        y -= ROW_H_SMALL

        self.scenario_key = 'PLANNED'
        self.scenario_chk_widgets = {}
        for key, label in SCENARIO_LABELS:
            chk = self._create_widget(WINDOW_LEFT + 15, y, WINDOW_LEFT + 33, y - 14, 1, "",
                                   0, self.window, xp.WidgetClass_Button)
            xp.setWidgetProperty(chk, xp.Property_ButtonType, xp.RadioButton)
            xp.setWidgetProperty(chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
            xp.setWidgetProperty(chk, xp.Property_ButtonState, 1 if key == 'PLANNED' else 0)
            self._create_widget(WINDOW_LEFT + 38, y, WINDOW_RIGHT - 10, y - 14, 1, label,
                             0, self.window, xp.WidgetClass_Caption)
            self.scenario_chk_widgets[key] = chk
            y -= ROW_H_SMALL
        y -= 6

        self.w_cond_chk = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_LEFT + 30, y - 18, 1, "", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.w_cond_chk, xp.Property_ButtonType, xp.RadioButton)
        xp.setWidgetProperty(self.w_cond_chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
        self._create_widget(WINDOW_LEFT + 35, y, WINDOW_RIGHT - 10, y - 18, 1,
                         "Override conditions (temp/QNH/wind below)", 0, self.window, xp.WidgetClass_Caption)
        y -= ROW_H
        self.w_temp = self._add_row("OAT (C)", "", y)
        y -= ROW_H
        self.w_qnh = self._add_row("QNH (inHg)", "", y)
        y -= ROW_H
        self.w_wind = self._add_row("Wind (ddd/ss)", "", y)
        y -= ROW_H

        self.w_antiice_chk = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_LEFT + 30, y - 18, 1, "", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.w_antiice_chk, xp.Property_ButtonType, xp.RadioButton)
        xp.setWidgetProperty(self.w_antiice_chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
        self._create_widget(WINDOW_LEFT + 35, y, WINDOW_LEFT + 250, y - 18, 1,
                         "Anti-ice ON", 0, self.window, xp.WidgetClass_Caption)

        self.w_forcemax_chk = self._create_widget(
            WINDOW_LEFT + 260, y, WINDOW_LEFT + 280, y - 18, 1, "", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.w_forcemax_chk, xp.Property_ButtonType, xp.RadioButton)
        xp.setWidgetProperty(self.w_forcemax_chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
        self._create_widget(WINDOW_LEFT + 285, y, WINDOW_RIGHT - 10, y - 18, 1,
                         "Force MAX thrust (TOGA)", 0, self.window, xp.WidgetClass_Caption)
        y -= ROW_H

        self.btn_read_sim = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_LEFT + 180, y - 20, 1, "Utility: Read From Sim", 0, self.window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.btn_read_sim, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_read_sim, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)

        self._capture_advanced = False
        y = main_status_y

        self.w_status = self._create_widget(
            WINDOW_LEFT + 10, y, WINDOW_RIGHT - 10, y - 40, 1, self.status, 0, self.window, xp.WidgetClass_Caption
        )

        xp.addWidgetCallback(self.window, self._widget_callback)
        self._apply_mode_visibility()
        self._update_workflow_ui()

    def _update_workflow_ui(self):
        fetched = self.xml_data is not None and self.xml_mode == 'tps'
        xp.setWidgetDescriptor(self.btn_fetch, "1  OFP Loaded" if fetched else "1  Fetch OFP")
        xp.setWidgetDescriptor(
            self.btn_load_toliss,
            "2  Aircraft Loaded" if self.aircraft_load_applied else "2  Load Aircraft",
        )
        if getattr(self,'_loading_task',None) is not None:
            xp.setWidgetDescriptor(self.btn_load_toliss,'2  Cancel loading')
        xp.setWidgetDescriptor(
            self.btn_generate,
            "3  Closeout Complete" if self.closeout_completed else "3  Generate Closeout",
        )

    def _apply_mode_visibility(self):
        """Live-update both halves of the mode UI: the picker buttons'
        captions (so the active mode is visually obvious) and which
        Generate button(s) are shown below. Called immediately on every
        picker click and also every flight-loop tick as a self-heal, so
        the two halves can never end up showing different modes."""
        is_aerodata = (self.picker_mode == 'aerodata')
        xp.setWidgetDescriptor(self.runway_caption,
                               'Runways (select one or more for PWB output):' if is_aerodata
                               else 'Runway (select one for TPS output):')

        xp.setWidgetDescriptor(self.btn_mode_tps, ">> TPS + Closeout" if not is_aerodata else "TPS + Closeout")
        xp.setWidgetDescriptor(self.btn_mode_aerodata, ">> AERODATA (PWB)" if is_aerodata else "AERODATA (PWB)")

        if is_aerodata:
            xp.showWidget(self.btn_fetch)
            xp.hideWidget(self.btn_load_toliss)
            xp.hideWidget(self.btn_generate)
            xp.hideWidget(self.btn_generate_tps)
            xp.showWidget(self.btn_generate_pwb)
        else:
            xp.showWidget(self.btn_fetch)
            xp.showWidget(self.btn_load_toliss)
            xp.showWidget(self.btn_generate)
            xp.showWidget(self.btn_generate_tps)
            xp.hideWidget(self.btn_generate_pwb)

    def _set_picker_mode(self, mode):
        if getattr(self,'_loading_task',None) is not None:
            self._set_status('Cancel loading before switching modes.')
            return
        """Called directly by each picker button's click handler with its
        own fixed target ('tps' or 'aerodata') -- not a toggle, an explicit
        set. Clicking TPS while already in TPS mode is a harmless no-op."""
        if mode not in ('tps', 'aerodata'):
            return
        self.picker_mode = mode
        self._sync_runway_checklist()
        self._apply_mode_visibility()
        self._persist_config()

    @property
    def aerodata_mode(self):
        """Back-compat boolean view of picker_mode, used by the rest of the
        file (fetch, generate handlers, config save)."""
        return self.picker_mode == 'aerodata'

    def _add_row(self, label, value, y):
        self._create_widget(WINDOW_LEFT + 10, y, WINDOW_LEFT + LABEL_W, y - 18, 1,
                         label, 0, self.window, xp.WidgetClass_Caption)
        field = self._create_widget(WINDOW_LEFT + LABEL_W + 10, y, WINDOW_RIGHT - 10, y - 18,
                                 1, value, 0, self.window, xp.WidgetClass_TextField)
        xp.setWidgetProperty(field, xp.Property_TextFieldType, xp.TextEntryField)
        xp.setWidgetProperty(field, xp.Property_MaxCharacters, 250)
        return field

    # ------------------------------------------------------------------
    # Runway performance editor (secondary popup window)
    # ------------------------------------------------------------------
    def _build_edit_window(self):
        self.edit_window = self._create_widget(
            EDIT_LEFT, EDIT_TOP, EDIT_RIGHT, EDIT_BOTTOM,
            0, "Edit Runway Performance", 1, 0, xp.WidgetClass_MainWindow
        )
        xp.setWidgetProperty(self.edit_window, xp.Property_MainWindowType, xp.MainWindowStyle_MainWindow)
        xp.setWidgetProperty(self.edit_window, xp.Property_MainWindowHasCloseBoxes, 1)

        y = EDIT_TOP - 30
        ex_label_w = 80

        self._create_widget(EDIT_LEFT + 10, y, EDIT_RIGHT - 10, y - 14, 1,
                         "Pick a runway to edit:", 0, self.edit_window, xp.WidgetClass_Caption)
        y -= ROW_H_SMALL

        self.edit_runway_ids = []
        self.edit_runway_rows = []
        for _ in range(MAX_RUNWAY_ROWS):
            chk = self._create_widget(EDIT_LEFT + 15, y, EDIT_LEFT + 33, y - 14, 0, "",
                                   0, self.edit_window, xp.WidgetClass_Button)
            xp.setWidgetProperty(chk, xp.Property_ButtonType, xp.RadioButton)
            xp.setWidgetProperty(chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
            label = self._create_widget(EDIT_LEFT + 38, y, EDIT_RIGHT - 10, y - 14, 0, "",
                                     0, self.edit_window, xp.WidgetClass_Caption)
            self.edit_runway_rows.append({'chk': chk, 'label': label})
            y -= ROW_H_SMALL
        y -= 6

        def _edit_field(label_text, yy):
            self._create_widget(EDIT_LEFT + 10, yy, EDIT_LEFT + ex_label_w, yy - 18, 1,
                             label_text, 0, self.edit_window, xp.WidgetClass_Caption)
            f = self._create_widget(EDIT_LEFT + ex_label_w + 10, yy, EDIT_RIGHT - 10, yy - 18,
                                 1, "", 0, self.edit_window, xp.WidgetClass_TextField)
            xp.setWidgetProperty(f, xp.Property_TextFieldType, xp.TextEntryField)
            xp.setWidgetProperty(f, xp.Property_MaxCharacters, 20)
            return f

        self.edit_v1 = _edit_field("V1", y); y -= ROW_H
        self.edit_vr = _edit_field("VR", y); y -= ROW_H
        self.edit_v2 = _edit_field("V2", y); y -= ROW_H
        self.edit_flex = _edit_field("FLEX/AT", y); y -= ROW_H
        self.edit_flaps = _edit_field("Flaps", y); y -= ROW_H + 6

        self._create_widget(EDIT_LEFT + 10, y, EDIT_RIGHT - 10, y - 14, 1,
                         "Intersection (blank until a runway is picked):",
                         0, self.edit_window, xp.WidgetClass_Caption)
        y -= ROW_H_SMALL

        self.edit_intxn_rows = []
        for i in range(1 + MAX_INTXN_ROWS):  # row 0 = FULL, rows 1-3 = X/Y/Z
            chk = self._create_widget(EDIT_LEFT + 15, y, EDIT_LEFT + 33, y - 14, 1, "",
                                   0, self.edit_window, xp.WidgetClass_Button)
            xp.setWidgetProperty(chk, xp.Property_ButtonType, xp.RadioButton)
            xp.setWidgetProperty(chk, xp.Property_ButtonBehavior, xp.ButtonBehaviorCheckBox)
            xp.setWidgetProperty(chk, xp.Property_ButtonState, 1 if i == 0 else 0)
            label = self._create_widget(EDIT_LEFT + 38, y, EDIT_RIGHT - 10, y - 14, 1,
                                     "FULL length" if i == 0 else "",
                                     0, self.edit_window, xp.WidgetClass_Caption)
            self.edit_intxn_rows.append({'chk': chk, 'label': label})
            y -= ROW_H_SMALL
        y -= 6

        self.btn_edit_apply = self._create_widget(
            EDIT_LEFT + 10, y, EDIT_LEFT + 120, y - 20, 1, "Apply", 0, self.edit_window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.btn_edit_apply, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_edit_apply, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)

        self.btn_edit_clear = self._create_widget(
            EDIT_LEFT + 130, y, EDIT_LEFT + 260, y - 20, 1, "Clear Override", 0, self.edit_window, xp.WidgetClass_Button
        )
        xp.setWidgetProperty(self.btn_edit_clear, xp.Property_ButtonType, xp.PushButton)
        xp.setWidgetProperty(self.btn_edit_clear, xp.Property_ButtonBehavior, xp.ButtonBehaviorPushButton)

        xp.addWidgetCallback(self.edit_window, self._edit_widget_callback)

    def _on_edit_runway_clicked(self):
        """Open the runway editor, populated with the currently checked runways."""
        runways = self._get_selected_runways()
        self.edit_runway_ids = [r.get('id', '?') for r in runways[:MAX_RUNWAY_ROWS]]
        for i, row in enumerate(self.edit_runway_rows):
            if i < len(self.edit_runway_ids):
                xp.setWidgetDescriptor(row['label'], self.edit_runway_ids[i])
                xp.setWidgetProperty(row['chk'], xp.Property_ButtonState, 0)
                xp.showWidget(row['chk'])
                xp.showWidget(row['label'])
            else:
                xp.hideWidget(row['chk'])
                xp.hideWidget(row['label'])
        self.edit_current_runway = None
        for f in (self.edit_v1, self.edit_vr, self.edit_v2, self.edit_flex, self.edit_flaps):
            xp.setWidgetDescriptor(f, "")
        for row in self.edit_intxn_rows:
            xp.setWidgetProperty(row['chk'], xp.Property_ButtonState, 0)
        if self.edit_intxn_rows:
            xp.setWidgetProperty(self.edit_intxn_rows[0]['chk'], xp.Property_ButtonState, 1)
        # TPS has exactly one selected runway. Open directly on it so the
        # intersection choices are visible without a second runway click.
        if len(self.edit_runway_ids) == 1:
            self._pick_edit_runway(self.edit_runway_ids[0])
        xp.showWidget(self.edit_window)
        xp.bringRootWidgetToFront(self.edit_window)

    def _pick_edit_runway(self, rwy_id):
        self.edit_current_runway = rwy_id
        for i, row in enumerate(self.edit_runway_rows):
            state = 1 if (i < len(self.edit_runway_ids) and self.edit_runway_ids[i] == rwy_id) else 0
            xp.setWidgetProperty(row['chk'], xp.Property_ButtonState, state)

        rwy = next((r for r in (self.xml_data or {}).get('valid_runways', []) if r.get('id') == rwy_id), None)
        override = self.runway_overrides.get(rwy_id, {})
        for field, key in ((self.edit_v1, 'v1'), (self.edit_vr, 'vr'), (self.edit_v2, 'v2'),
                           (self.edit_flex, 'flex'), (self.edit_flaps, 'flaps')):
            val = override.get(key)
            if val is None:
                val = str(rwy.get(key, '')) if rwy else ''
            xp.setWidgetDescriptor(field, str(val))

        self.edit_intxn_groups = []
        if rwy:
            origin_icao = (self.xml_data or {}).get('origin_icao', '')
            full_tora_ft = float(rwy.get('length', 0))
            dist_reject = int(rwy.get('distance_reject', 0))
            index_data = load_runway_index()
            self.edit_intxn_groups = get_intersection_groups(origin_icao, rwy_id, full_tora_ft, dist_reject, index_data)

        xp.setWidgetDescriptor(self.edit_intxn_rows[0]['label'], "FULL length")
        chosen_group = override.get('_intxn_group')
        for i in range(MAX_INTXN_ROWS):
            row = self.edit_intxn_rows[i + 1]
            if i < len(self.edit_intxn_groups):
                g = self.edit_intxn_groups[i]
                estimate = self._estimate_edit_intersection(rwy, g)
                g['_estimate'] = estimate
                txwy = '/'.join(g['taxiways'])
                flag = '' if g['valid'] else ' [REJECT TOO SHORT]'
                auto = (f" [AUTO V1 {estimate['v1']} AT {estimate['at']} FROM {estimate['source']}]"
                        if estimate else " [MANUAL V1/AT]")
                xp.setWidgetDescriptor(row['label'], f"{g['id']} ({int(g['tora_ft'])}ft TXWY {txwy}){flag}{auto}")
                xp.showWidget(row['chk'])
                xp.showWidget(row['label'])
            else:
                xp.setWidgetDescriptor(row['label'], "")
                xp.hideWidget(row['chk'])
                xp.hideWidget(row['label'])
        for i, row in enumerate(self.edit_intxn_rows):
            is_chosen = (i == 0 and chosen_group is None) or (i > 0 and chosen_group and
                        i - 1 < len(self.edit_intxn_groups) and self.edit_intxn_groups[i - 1]['id'] == chosen_group.get('id'))
            xp.setWidgetProperty(row['chk'], xp.Property_ButtonState, 1 if is_chosen else 0)

    def _estimate_edit_intersection(self, runway, group):
        """Use the same ranked donor method as current FOS TakeoffPerf."""
        if not runway or not group or not group.get('valid', True):
            return None
        candidates = (self.xml_data or {}).get('valid_runways', [])
        oat = (self.xml_data or {}).get('temp')
        return estimate_intersection(runway, group.get('tora_ft'), candidates, oat)

    def _select_edit_intersection(self, index):
        """Select a group and immediately fill its automatic V1/AT estimate."""
        for j, row in enumerate(self.edit_intxn_rows):
            xp.setWidgetProperty(row['chk'], xp.Property_ButtonState, 1 if j == index else 0)
        if index <= 0 or index - 1 >= len(self.edit_intxn_groups):
            # FULL restores the runway/override values.
            if self.edit_current_runway:
                self._pick_edit_runway(self.edit_current_runway)
            return
        estimate = self.edit_intxn_groups[index - 1].get('_estimate')
        if estimate:
            xp.setWidgetDescriptor(self.edit_v1, estimate['v1'])
            xp.setWidgetDescriptor(self.edit_flex, estimate['at'])
            self._set_status(f"Intersection estimate loaded from runway {estimate['source']}.")
        else:
            self._set_status("No comparable donor runway; enter intersection V1 and FLEX/AT manually.")

    def _on_edit_apply_clicked(self):
        if not self.edit_current_runway:
            return
        override = {
            'v1': xp.getWidgetDescriptor(self.edit_v1).strip(),
            'vr': xp.getWidgetDescriptor(self.edit_vr).strip(),
            'v2': xp.getWidgetDescriptor(self.edit_v2).strip(),
            'flex': xp.getWidgetDescriptor(self.edit_flex).strip(),
            'flaps': xp.getWidgetDescriptor(self.edit_flaps).strip(),
            '_intxn_group': None,
        }
        for i in range(MAX_INTXN_ROWS):
            row = self.edit_intxn_rows[i + 1]
            if i < len(self.edit_intxn_groups) and self._safe_get_button_state(row['chk']):
                override['_intxn_group'] = self.edit_intxn_groups[i]
                break
        self.runway_overrides[self.edit_current_runway] = override
        self._sync_runway_checklist()
        selected = override.get('_intxn_group')
        self._set_status(f"Selected {selected['id']}." if selected else
                         f"Selected full runway {self.edit_current_runway}.")

    def _on_edit_clear_clicked(self):
        if self.edit_current_runway and self.edit_current_runway in self.runway_overrides:
            del self.runway_overrides[self.edit_current_runway]
        if self.edit_current_runway:
            self._pick_edit_runway(self.edit_current_runway)

    def _edit_widget_callback(self, message, widget_id, param1, param2):
        if message == xp.Message_CloseButtonPushed:
            xp.hideWidget(self.edit_window)
            return 1
        if message == xp.Msg_PushButtonPressed:
            if param1 == self.btn_edit_apply:
                self._on_edit_apply_clicked()
                return 1
            if param1 == self.btn_edit_clear:
                self._on_edit_clear_clicked()
                return 1
        if message == xp.Msg_ButtonStateChanged:
            for i, row in enumerate(self.edit_runway_rows):
                if param1 == row['chk'] and i < len(self.edit_runway_ids):
                    self._pick_edit_runway(self.edit_runway_ids[i])
                    return 1
            for i, row in enumerate(self.edit_intxn_rows):
                if param1 == row['chk']:
                    self._select_edit_intersection(i)
                    return 1
        return 0

    # ------------------------------------------------------------------
    # Menu / window visibility
    # ------------------------------------------------------------------
    def menu_handler(self, menu_ref, item_ref):
        if item_ref == 1:
            self.toggle_window()
        elif item_ref == 2:
            self.acars.show_performance()

    def _cmd_toggle_handler(self, command_ref, phase, ref_con):
        if phase == 0:  # CommandBegin
            self.toggle_window()
        return 1

    def toggle_window(self):
        self.acars.toggle()

    def _record_acars_output(self, path, kind):
        page = getattr(self, 'acars', None)
        if page:
            page.record_output(path, kind)

    def _safe_get_button_state(self, widget, default=0):
        """Use the SDK's optional exists output correctly; retain state on failure."""
        states = getattr(self, '_button_states', {})
        self._button_states = states
        try:
            value = xp.getWidgetProperty(widget, xp.Property_ButtonState, None)
            states[widget] = value
            return value
        except SystemError as e:
            xp.log(f"[NACCloseout] getWidgetProperty hiccup, retrying: {e}")
            try:
                value = xp.getWidgetProperty(widget, xp.Property_ButtonState, None)
                states[widget] = value
                return value
            except SystemError as e2:
                xp.log(f"[NACCloseout] getWidgetProperty retry failed, using default: {e2}")
                return states.get(widget, default)

    def _fuel_override_active(self):
        widget = getattr(self, 'w_fuel_override', None)
        current = bool(getattr(self, 'fuel_override_enabled', False))
        if widget is not None:
            current = bool(self._safe_get_button_state(widget, int(current)))
        self.fuel_override_enabled = current
        return current

    def _add_load_row(self,label,value,y,deltas,attribute):
        self._create_widget(WINDOW_LEFT+10,y,WINDOW_LEFT+LABEL_W,y-18,1,label,0,self.window,xp.WidgetClass_Caption)
        field = self._create_widget(WINDOW_LEFT+LABEL_W+10,y,WINDOW_RIGHT-160,y-18,1,str(value),0,self.window,xp.WidgetClass_TextField)
        xp.setWidgetProperty(field,xp.Property_TextFieldType,xp.TextEntryField)
        xp.setWidgetProperty(field,xp.Property_MaxCharacters,10)
        for index,delta in enumerate(deltas[1:3]):
            left = WINDOW_RIGHT-150+index*69
            button = self._create_widget(left,y,left+65,y-20,1,f'{delta:+d}',0,self.window,xp.WidgetClass_Button)
            xp.setWidgetProperty(button,xp.Property_ButtonType,xp.PushButton)
            xp.setWidgetProperty(button,xp.Property_ButtonBehavior,xp.ButtonBehaviorPushButton)
            self._load_step_buttons[button] = (field,attribute,delta)
        return field

    def _adjust_load_value(self,field,attribute,delta):
        if getattr(self,'_fuelpred_task',None) is not None or getattr(self,'_loading_task',None) is not None or self.fetching:
            self._set_status('Wait for the current operation before editing loading.')
            return
        try:
            value = adjusted_value(xp.getWidgetDescriptor(field),delta)
        except (TypeError,ValueError,OverflowError):
            self._set_status('Enter a valid whole-number loading value first.')
            return
        setattr(self,attribute,value)
        xp.setWidgetDescriptor(field,str(value))
        if attribute=='plan_ramp':
            self.fuel_override_enabled = True
            xp.setWidgetProperty(self.w_fuel_override,xp.Property_ButtonState,1)
            self._button_states[self.w_fuel_override] = 1
        self._sim_zfw_cg = None
        self.zfw_override = 0
        xp.setWidgetDescriptor(self.w_zfw,'0')
        value,source = self._zfw_cg_for_display()
        xp.setWidgetDescriptor(self.w_zfw_cg,'' if value is None else f'{value:.1f}'+(' CCI' if source=='CCI' else ''))
        self.aircraft_load_applied = False
        self.closeout_completed = False
        self._update_workflow_ui()
        self._set_status('Plan adjusted only; press Load Aircraft to apply.')

    def _zfw_cg_for_display(self):
        try:
            live = simdata.read_from_sim()
        except Exception:
            live = None
        return resolve_zfw_cg(live,getattr(self,'_sim_zfw_cg',None),getattr(self,'aim_cg_packet',None))

    def _widget_callback(self, message, widget_id, param1, param2):
        if message == xp.Message_CloseButtonPushed:
            xp.hideWidget(self.window)
            xp.hideWidget(self.advanced_window)
            return 1
        if message == xp.Msg_PushButtonPressed:
            if param1 == getattr(self,'btn_advanced',None):
                xp.showWidget(self.advanced_window)
                return 1
            step = getattr(self,'_load_step_buttons',{}).get(param1)
            if step:
                self._adjust_load_value(*step)
                return 1
            if param1 == self.btn_mode_tps:
                self._set_picker_mode('tps')
                return 1
            if param1 == self.btn_mode_aerodata:
                self._set_picker_mode('aerodata')
                return 1
            if param1 == self.btn_paste_folder:
                self._on_paste_folder_clicked()
                return 1
            if param1 == self.btn_fetch:
                self._on_fetch_clicked()
                return 1
            if param1 == self.btn_randomize:
                self._on_randomize_clicked()
                return 1
            if param1 == self.btn_read_sim:
                self._on_read_sim_clicked()
                return 1
            if param1 == self.btn_load_toliss:
                self._on_load_toliss_clicked()
                return 1
            if param1 == self.btn_generate_tps:
                self._on_generate_tps_clicked()
                return 1
            if param1 == self.btn_generate:
                self._on_generate_clicked()
                return 1
            if param1 == self.btn_generate_pwb:
                self._on_generate_pwb_clicked()
                return 1
            if param1 == self.btn_edit_runway:
                self._on_edit_runway_clicked()
                return 1
        if message == xp.Msg_ButtonStateChanged:
            if param1 == self.w_fuel_override:
                if getattr(self,'_loading_task',None) is not None:
                    xp.setWidgetProperty(self.w_fuel_override,xp.Property_ButtonState,int(self.fuel_override_enabled))
                    self._set_status('Cancel loading before changing fuel override.')
                    return 1
                self.fuel_override_enabled = bool(param2)
                self._button_states[param1] = int(bool(param2))
                self._persist_config()
                return 1
            if param1 == getattr(self,'w_instant_load',None):
                if getattr(self,'_loading_task',None) is not None:
                    xp.setWidgetProperty(self.w_instant_load,xp.Property_ButtonState,int(self.instant_loading))
                    self._set_status('Cancel loading before changing its mode.')
                else:
                    self.instant_loading = bool(param2)
                    self._persist_config()
                return 1
            for key, chk in self.scenario_chk_widgets.items():
                if param1 == chk:
                    if key.endswith('_CURRENT'):
                        if not self.xml_data or self.xml_mode != 'tps':
                            self._set_status("Fetch a TPS OFP before loading a weight-change scenario.")
                            return 1
                        self._read_inputs()
                        self.tps_weight_snapshot = core.build_weights(
                            self.xml_data, self.pax_count, self.cargo, self.plan_ramp,
                            self.zfw_override if self.zfw_override > 0 else None)
                        self._set_status("TPS weight-change scenario loaded; weights stay fixed until loaded again.")
                    else:
                        self.tps_weight_snapshot = None
                    self.scenario_key = key
                    for k2, w2 in self.scenario_chk_widgets.items():
                        xp.setWidgetProperty(w2, xp.Property_ButtonState, 1 if k2 == key else 0)
                    return 1
            for i, row in enumerate(self.runway_rows):
                if param1 == row['chk'] and i < len(self.current_runway_ids):
                    runway_id = self.current_runway_ids[i]
                    if self.aerodata_mode:
                        if runway_id in self.pwb_selected_runway_ids:
                            self.pwb_selected_runway_ids.remove(runway_id)
                        else:
                            self.pwb_selected_runway_ids.add(runway_id)
                    else:
                        self.selected_runway_id = runway_id
                    self._sync_runway_checklist()
                    return 1
        return 0

    # ------------------------------------------------------------------
    # Actions
    # ------------------------------------------------------------------
    def _read_inputs(self):
        self.username = xp.getWidgetDescriptor(self.w_user).strip()
        self.output_folder = xp.getWidgetDescriptor(self.w_folder).strip()
        self.pax_count = core.safe_int(xp.getWidgetDescriptor(self.w_pax), 0)
        self.cargo = core.safe_int(xp.getWidgetDescriptor(self.w_cargo), 0)
        entered_fuel = core.safe_int(xp.getWidgetDescriptor(self.w_ramp), 0)
        if self.xml_data and entered_fuel != getattr(self,'plan_ramp',entered_fuel):
            self.fuel_override_enabled = True
            xp.setWidgetProperty(self.w_fuel_override,xp.Property_ButtonState,1)
            self._button_states[self.w_fuel_override] = 1
        self.plan_ramp = entered_fuel
        if self.xml_data and not self._fuel_override_active():
            self.plan_ramp = self.xml_data.get('plan_ramp_xml', self.plan_ramp)
            xp.setWidgetDescriptor(self.w_ramp, str(self.plan_ramp))
        try:
            self.cg_percent = float(xp.getWidgetDescriptor(self.w_cg))
        except ValueError:
            self.cg_percent = 0.0
        if getattr(self,'w_zfw_cg',None) is not None:
            value = xp.getWidgetDescriptor(self.w_zfw_cg).strip()
            try:
                cg = float(value) if value else None
                self._sim_zfw_cg = cg if cg is not None and 0 < cg < 100 else None
            except ValueError:
                self._sim_zfw_cg = None
        self.zfw_override = core.safe_int(xp.getWidgetDescriptor(self.w_zfw), 0)

    def _set_status(self, text):
        self.status = text
        xp.setWidgetDescriptor(self.w_status, text)

    def _on_fetch_clicked(self):
        if getattr(self,'_loading_task',None) is not None:
            self._set_status('Cancel loading before fetching a different plan.')
            return
        if getattr(self,'_fuelpred_task',None) is not None:
            self._set_status('MCDU closeout entry in progress; wait before fetching.')
            return
        if self.fetching:
            return
        self.aim_cg_packet = None
        self._read_inputs()
        self.aircraft_load_applied = False
        self.closeout_completed = False
        self._loaded_aircraft_values = None
        self._update_workflow_ui()
        self.fetching = True
        mode = 'aerodata' if self.aerodata_mode else 'tps'
        self._set_status(f"Fetching OFP for '{self.username}' ({mode})...")
        self._persist_config()
        threading.Thread(target=self._fetch_worker, args=(self.username, mode), daemon=True).start()

    def _fetch_worker(self, username, mode):
        # Parse outside the lock; no network or XML work blocks the sim thread.
        xml_data = None
        try:
            tree = core.fetch_xml_from_api(username)
            if tree is None:
                raise ValueError("No OFP returned; check username / network.")
            xml_root = tree.getroot()
            parser = pwb_core.parse_xml_raw if mode == 'aerodata' else core.parse_xml_raw
            xml_data = parser(xml_root, aircraft_type="B738")
            xml_data['_raw_xml'] = ET.tostring(xml_root, encoding='unicode')
            status = f"Loaded {xml_data['flight_number']} {xml_data['origin_icao']}-{xml_data['dest_icao']} ({mode})"
            if xml_data.get('icaocode') in {'A321', 'A21N'}:
                try:
                    packet = fetch_aim_cg(xml_data)
                    xml_data['aim_cg_packet'] = packet
                    status += f"; aim {packet['aim_cg']['basis']} CG {packet['aim_cg']['value']:.1f}% (not applied)"
                except Exception as exc:
                    status += f"; CG target unavailable: {type(exc).__name__}"
        except Exception as exc:
            status = f"OFP request failed: {exc}"
        with self._lock:
            self._pending_status = status
            self._pending_xml_data = True
            self._pending_xml_value = xml_data
            self._pending_xml_mode = mode

    def _flight_loop(self, since_last, elapsed, counter, ref_con):
        if not self.enabled:
            return 1.0
        if getattr(self,'_loading_task',None) is not None:
            self._tick_loading(since_last)
        if getattr(self,'_fuelpred_task',None) is not None:
            self._tick_fuelpred()
        # Self-heal safety net: _set_picker_mode() applies visibility
        # immediately on a picker click, but this re-applies it every tick
        # regardless, so the picker captions and the visible Generate
        # button(s) can never end up disagreeing even in edge cases (e.g.
        # a config reload or a dropped widget message elsewhere).
        self._apply_mode_visibility()

        got_new_xml = False
        with self._lock:
            if self._pending_xml_data:
                self.xml_data = self._pending_xml_value
                self.xml_mode = self._pending_xml_mode
                self._pending_xml_data = False
                self.fetching = False
                got_new_xml = self.xml_data is not None
            status = self._pending_status
            self._pending_status = None
        if got_new_xml:
            self._sim_zfw_cg = None
            self.aim_cg_packet = self.xml_data.get('aim_cg_packet')
            self.tps_weight_snapshot = None
            self.aircraft_load_applied = False
            self.closeout_completed = False
            self._loaded_aircraft_values = None
            self.scenario_key = 'PLANNED'
            for key, widget in self.scenario_chk_widgets.items():
                xp.setWidgetProperty(widget, xp.Property_ButtonState, int(key == 'PLANNED'))
            # Pax count comes from the OFP's planned load, not the sim -- the
            # user can still hand-edit it afterward, but a fresh fetch should
            # reset it to what SimBrief planned rather than leave a stale value.
            self.pax_count = self.xml_data.get('pax_count_xml', self.pax_count)
            self.cargo = self.xml_data.get('cargo_xml', self.cargo)
            self._cci_load = (self.aim_cg_packet or {}).get('wbd_load')
            if self._cci_load:
                self.pax_count = self._cci_load['actual']['pax_count']
                self.cargo = self._cci_load['actual']['cargo_lbs']
            if not self._fuel_override_active():
                self.plan_ramp = self.xml_data.get('plan_ramp_xml', self.plan_ramp)
            self._sync_widgets_from_state()
            self._update_workflow_ui()
            self._sync_runway_checklist()
            try:
                self.acars.load_flight(self.xml_data['_raw_xml'])
            except Exception as exc:
                self.acars.status(f"ACARS flight load failed: {exc}")
        if status is not None:
            self._set_status(status)
            if not got_new_xml:
                self.acars.status(status)
        try:
            self.acars.tick()
        except Exception as exc:
            self.acars.status(f"ACARS: {exc}")
        return 1.0

    def _sync_runway_checklist(self):
        runways = (self.xml_data or {}).get('valid_runways', [])
        self.current_runway_ids = [r.get('id', '?') for r in runways[:MAX_RUNWAY_ROWS]]
        if self.selected_runway_id not in self.current_runway_ids:
            self.selected_runway_id = self.current_runway_ids[0] if self.current_runway_ids else None
        if self.pwb_selected_runway_ids is None:
            self.pwb_selected_runway_ids = set(self.current_runway_ids[:1]) if self.current_runway_ids else None
        else:
            self.pwb_selected_runway_ids.intersection_update(self.current_runway_ids)
        selected_ids = (self.pwb_selected_runway_ids or set()) if self.aerodata_mode else {self.selected_runway_id}
        for i, row in enumerate(self.runway_rows):
            if i < len(self.current_runway_ids):
                rwy = runways[i]
                override = self.runway_overrides.get(rwy.get('id'), {})
                chosen = override.get('_intxn_group')
                display_id = chosen.get('id') if chosen else rwy.get('id', '?')
                txwy = f" TXWY {'/'.join(chosen.get('taxiways', []))}" if chosen else ''
                label = f"{display_id:<5} thr={rwy.get('thr',''):<6} lim={rwy.get('limit_code','')}{txwy}"
                xp.setWidgetDescriptor(row['label'], label)
                xp.setWidgetProperty(row['chk'], xp.Property_ButtonState,
                                     1 if self.current_runway_ids[i] in selected_ids else 0)
                xp.showWidget(row['chk'])
                xp.showWidget(row['label'])
            else:
                xp.setWidgetProperty(row['chk'], xp.Property_ButtonState, 0)
                xp.hideWidget(row['chk'])
                xp.hideWidget(row['label'])
        if len(runways) > MAX_RUNWAY_ROWS:
            xp.log(f"[NACCloseout] OFP has {len(runways)} runways, only showing first {MAX_RUNWAY_ROWS}")

    def _get_selected_runways(self):
        """Use the explicit picker selection, never fall back to all runways."""
        runways = (self.xml_data or {}).get('valid_runways', [])
        if self.aerodata_mode:
            selected = [r for r in runways if r.get('id') in (self.pwb_selected_runway_ids or set())]
            return [self._apply_runway_override(r) for r in selected]
        for runway in runways:
            if runway.get('id') == self.selected_runway_id:
                return [self._apply_runway_override(runway)]
        return []

    def _apply_runway_override(self, runway):
        """Return a copy carrying manual edits and the selected intersection."""
        result = dict(runway)
        override = self.runway_overrides.get(runway.get('id'), {})
        for key in ('v1', 'vr', 'v2', 'flex', 'flaps'):
            if override.get(key) not in (None, ''):
                result[key] = override[key]
        group = override.get('_intxn_group')
        if group:
            result['_base_runway_id'] = runway.get('id')
            result['_full_tora_ft'] = runway.get('length')
            result['id'] = group['id']
            result['length'] = str(int(group['tora_ft']))
            result['_intxn_taxiways'] = list(group.get('taxiways', []))
            estimate = group.get('_estimate')
            if estimate:
                result['_intersection_estimate'] = estimate.get('source')
        return result

    def _on_paste_folder_clicked(self):
        try:
            result = subprocess.run(['pbpaste'], capture_output=True, text=True, timeout=2)
            text = result.stdout.strip()
        except Exception as e:
            xp.log(f"[NACCloseout] Paste failed: {e}")
            self._set_status(f"Paste failed: {e}")
            return
        if not text:
            self._set_status("Clipboard is empty.")
            return
        self.output_folder = text
        xp.setWidgetDescriptor(self.w_folder, text)
        self._set_status(f"Pasted: {text}")


    def _on_read_sim_clicked(self):
        if getattr(self,'_loading_task',None) is not None:
            self._set_status('Cancel loading before replacing the selected values.')
            return False
        data = simdata.read_from_sim()
        if data is None:
            self._set_status("No sim weight data available (nothing loaded, or unsupported aircraft).")
            return False

        self.zfw_override = int(round(data['zfw_lbs']))
        # data['fob_lbs'] is the fuel actually in the tanks right now (ramp
        # fuel, if read before pushback). build_weights() subtracts taxi_fuel
        # from this to get FOB at brake release -- don't add it back in here
        # too, or the subtraction downstream just cancels out to a no-op.
        if not self._fuel_override_active():
            self.plan_ramp = int(round(data['fob_lbs']))
        # Pax count intentionally NOT overwritten here -- it stays whatever
        # SimBrief planned (see _flight_loop), editable by hand in the UI.
        if data['cargo_lbs'] is not None:
            self.cargo = int(round(data['cargo_lbs']))
        if data['cg_percent'] is not None:
            self.cg_percent = round(data['cg_percent'], 1)
        self._sim_zfw_cg = (
            round(data['zfw_cg_percent'], 1)
            if data.get('zfw_cg_percent') is not None else None
        )
        self._sim_oew_override = int(round(data['oew_lbs'])) if data['oew_lbs'] else None

        self._sync_widgets_from_state()
        fam = data['family'] or 'unrecognized aircraft (CG% unavailable)'
        self._set_status(f"Read live values from sim ({fam}).")
        return True

    def _on_randomize_clicked(self):
        if getattr(self,'_loading_task',None) is not None:
            self._set_status('Cancel loading before restoring the CCI plan.')
            return
        if not self.xml_data or self.fetching:
            self._set_status("Fetch the OFP before varying the load.")
            return
        self._read_inputs()
        load = getattr(self, '_cci_load', None)
        if not load:
            self._set_status('Fetch the CCI load packet first; no local variation is generated.')
            return
        self.pax_count = load['actual']['pax_count']
        self.cargo = load['actual']['cargo_lbs']
        self.zfw_override = 0
        self._sim_oew_override = None
        self._sim_zfw_cg = None
        self.aircraft_load_applied = False
        self.closeout_completed = False
        self._loaded_aircraft_values = None
        self._sync_widgets_from_state()
        self._update_workflow_ui()
        self._set_status(
            f"CCI load restored: {self.pax_count} pax, {self.cargo} lb cargo. Load Aircraft next.")

    def _on_load_toliss_clicked(self):
        if getattr(self,'_loading_task',None) is not None:
            self._loading_task = None
            self.aircraft_load_applied = False
            self.closeout_completed = False
            self._update_workflow_ui()
            self._set_status('Loading cancelled; partial onboard load retained. Press Load Aircraft to resume.')
            return False
        if getattr(self,'_fuelpred_task',None) is not None:
            self._set_status('MCDU closeout entry in progress; wait before reloading aircraft.')
            return False
        self._read_inputs()
        if self.xml_data is None:
            self._set_status("Fetch the OFP first so the planned load is current.")
            return False
        if self.fetching:
            self._set_status("Wait for the OFP fetch to finish before loading the aircraft.")
            return False
        if self.xml_mode != 'tps':
            self._set_status("Switch to TPS + Closeout and fetch the OFP before loading.")
            return False
        if self.plan_ramp <= 0:
            self._set_status("Enter positive ramp fuel in pounds before loading.")
            return False
        try:
            load = getattr(self, '_cci_load', None)
            if self.xml_data.get('icaocode') in {'A321','A21N'} and not load:
                raise ValueError('CCI load packet unavailable; fetch the OFP again before loading.')
            options = {}
            if load:
                planned = load['planned']
                ratio = planned['forward_lbs']/planned['cargo_lbs'] if planned['cargo_lbs'] else 0.5
                forward = int(round(self.cargo*ratio))
                options = dict(forward_cargo_lbs=forward, aft_cargo_lbs=self.cargo-forward,
                    expected_zfw_lbs=planned['zfw_lbs'] +
                    (self.pax_count-planned['pax_count'])*planned['pax_weight_lbs'] +
                    self.cargo-planned['cargo_lbs'])
            if not getattr(self,'instant_loading',False):
                self._start_realistic_loading(options)
                return True
            result = simdata.load_plan_to_toliss(
                self.pax_count, self.cargo, self.plan_ramp,
                cargo_units='lb', **options
            )
            self._complete_aircraft_load(result)
            return True
        except Exception as exc:
            xp.log(f"[NACCloseout] ToLiss load failed: {exc}")
            self._set_status(f"ToLiss load failed: {exc}")
            return False

    def _complete_aircraft_load(self,result):
        self._sim_zfw_cg = result.get('zfw_cg_percent')
        if result.get('gw_cg_percent') is not None:
            self.cg_percent = round(result['gw_cg_percent'],1)
        self._sync_widgets_from_state()
        self.aircraft_load_applied = True
        self.closeout_completed = False
        self._loaded_aircraft_values = (
            self.pax_count, self.cargo, self.plan_ramp
        )
        self._persist_config()
        self._update_workflow_ui()
        self._set_status(
            f"Aircraft loaded: {result['pax_count']} pax, "
            f"{result['cargo_kg']*simdata.KG_TO_LB:,.0f} lb cargo, "
            f"{result['block_fuel_kg']*simdata.KG_TO_LB:,.0f} lb fuel."
        )
        if result.get('actual_zfw_lbs') is not None:
            self._set_status(self.status + f" ZFW {result['actual_zfw_lbs']:,.0f} lb.")
        if self._sim_zfw_cg is None:
            self._set_status(self.status+' ZFW CG will be derived through FUEL PRED at closeout.')
        xp.log(f"[NACCloseout] Loaded readback: forward {result.get('forward_cargo_lbs')} lb; "
               f"aft {result.get('aft_cargo_lbs')} lb; ZFW {result.get('actual_zfw_lbs')} lb; "
               f"expected {result.get('expected_zfw_lbs')} lb; delta {result.get('zfw_delta_lbs')} lb")

    def _start_realistic_loading(self,options):
        if simdata._read_num('sim/flightmodel/failures/onground_any') != 1:
            raise ValueError('Realistic loading requires the aircraft on the ground.')
        live = simdata.read_from_sim()
        if not live or live.get('family')!='toliss' or live.get('pax_count') is None or live.get('cargo_lbs') is None:
            raise ValueError('Current aircraft loading is unavailable.')
        forward = simdata._read_num('AirbusFBW/FwdCargo')
        aft = simdata._read_num('AirbusFBW/AftCargo')
        if forward is None or aft is None or min(forward,aft)<0:
            raise ValueError('Current cargo distribution is unavailable.')
        ratio = forward/(forward+aft) if forward+aft else .5
        start = dict(pax=live['pax_count'],forward=round(live['cargo_lbs']*ratio),
                     aft=round(live['cargo_lbs'])-round(live['cargo_lbs']*ratio),fuel=round(live['fob_lbs']))
        target_forward = round(options.get('forward_cargo_lbs',self.cargo/2))
        target = dict(pax=self.pax_count,forward=target_forward,aft=self.cargo-target_forward,fuel=self.plan_ramp)
        self._loading_task = dict(plan=LoadingPlan(start,target),last=start,options=options,
            aircraft=xp.getNthAircraftModel(0)[1],selected=(self.pax_count,self.cargo,self.plan_ramp))
        self.aircraft_load_applied = False
        self.closeout_completed = False
        self._sim_zfw_cg = None
        self._loaded_aircraft_values = None
        self._update_workflow_ui()
        self._set_status('Realistic loading started. Load Aircraft button cancels; no empty/reset operation.')

    def _tick_loading(self,seconds):
        task = self._loading_task
        try:
            if xp.getNthAircraftModel(0)[1] != task['aircraft']:
                raise ValueError('Aircraft changed.')
            if simdata._read_num('sim/flightmodel/failures/onground_any') != 1:
                raise ValueError('Aircraft is no longer on the ground.')
            if simdata._read_num('sim/time/paused'):
                self._set_status('Loading paused with simulator.')
                return
            selected = tuple(core.safe_int(xp.getWidgetDescriptor(widget),-1) for widget in (self.w_pax,self.w_cargo,self.w_ramp))
            if selected != task['selected']:
                raise ValueError('Selected loading values changed; start loading again.')
            live = simdata.read_from_sim()
            last = task['last']
            if not live or live.get('pax_count')!=last['pax'] or abs(live['cargo_lbs']-last['forward']-last['aft'])>200 or abs(live['fob_lbs']-last['fuel'])>200:
                raise ValueError('Onboard load/fuel changed outside this loader.')
            step = task['plan'].step(seconds)
            if step['done'] or any(step[key]!=last[key] for key in ('pax','forward','aft','fuel')):
                result = simdata.load_plan_to_toliss(step['pax'],step['forward']+step['aft'],step['fuel'],
                    forward_cargo_lbs=step['forward'],aft_cargo_lbs=step['aft'],cargo_units='lb',
                    expected_zfw_lbs=task['options'].get('expected_zfw_lbs') if step['done'] else None)
                task['last'] = step
                if step['done']:
                    self._loading_task = None
                    self._complete_aircraft_load(result)
                    return
            self._set_status(f"Loading {step['percent']}%: {step['pax']}/{self.pax_count} pax | Cargo {(step['forward']+step['aft'])/1000:.1f}/{self.cargo/1000:.1f}k lb | Fuel {step['fuel']/1000:.1f}/{self.plan_ramp/1000:.1f}k lb")
        except Exception as exc:
            self._loading_task = None
            self.aircraft_load_applied = False
            self.closeout_completed = False
            self._update_workflow_ui()
            xp.log(f'[NACCloseout] Progressive loading stopped: {exc}')
            self._set_status(f'Loading stopped: {exc} Partial load retained; verify aircraft before retrying.')

    def _sync_widgets_from_state(self):
        if getattr(self,'w_zfw_cg',None) is not None:
            value,source = self._zfw_cg_for_display()
            display = '' if value is None else f'{value:.1f}'+(' CCI' if source=='CCI' else '')
            xp.setWidgetDescriptor(self.w_zfw_cg,display)
        xp.setWidgetDescriptor(self.w_pax, str(self.pax_count))
        xp.setWidgetDescriptor(self.w_cargo, str(self.cargo))
        xp.setWidgetDescriptor(self.w_ramp, str(self.plan_ramp))
        xp.setWidgetDescriptor(self.w_cg, str(self.cg_percent))
        xp.setWidgetDescriptor(self.w_zfw, str(self.zfw_override))

    def _apply_conditions(self, uplink_data):
        """Apply explicitly requested conditions without changing TPS weights."""
        anti_ice = self.xml_data['anti_ice_on']
        if self._safe_get_button_state(self.w_cond_chk):
            for key, widget in [('temp', self.w_temp), ('qnh', self.w_qnh), ('wind', self.w_wind)]:
                value = xp.getWidgetDescriptor(widget).strip()
                if value:
                    uplink_data[key] = value
            anti_ice = bool(self._safe_get_button_state(self.w_antiice_chk))
        uplink_data['anti_ice_on'] = anti_ice
        return anti_ice

    def _on_generate_tps_clicked(self):
        self._read_inputs()
        if self.xml_data is None:
            self._set_status("Fetch the OFP first (needed for flight number / route identity).")
            return
        if self.xml_mode != 'tps':
            self._set_status("Loaded OFP is in AERODATA mode -- uncheck AERODATA mode and Fetch OFP again for TPS/Closeout.")
            return
        if not self.xml_data.get('valid_runways'):
            self._set_status("No runway/TLR data in this OFP -- can't generate a TPS.")
            return
        if not self._get_selected_runways():
            self._set_status("Select a runway before generating output.")
            return
        try:
            if self.scenario_key.endswith('_CURRENT'):
                if self.tps_weight_snapshot is None:
                    raise ValueError("Load a weight-change scenario first.")
                uplink_data, loadsheet_data = copy.deepcopy(self.tps_weight_snapshot)
            else:
                uplink_data, loadsheet_data = planned_weights(self.xml_data, core.build_weights)
            loadsheet_data['TLR PTOW'] = self.xml_data['est_tow_xml']
            zfw_cg,zfw_cg_source = self._zfw_cg_for_display()
            if zfw_cg is not None:
                loadsheet_data['ZFW CG'] = zfw_cg
                loadsheet_data['ZFW CG Source'] = zfw_cg_source
            loadsheet_data['PTOW'] = loadsheet_data['TOW']
            if self.scenario_key != 'PLANNED':
                uplink_data['surface'] = self.scenario_key.split('_')[0].lower()
            anti_ice = self._apply_conditions(uplink_data)
            if not os.path.isdir(self.output_folder):
                os.makedirs(self.output_folder, exist_ok=True)
            path = generate_tps(
                loadsheet_data, uplink_data, self._get_selected_runways(),
                anti_ice, self.output_folder, self.cg_percent,
                tlr_tables=self.xml_data.get('tlr_tables'),
                tlr_scenario_active=True,
            )
            self._record_acars_output(path, 'TPS')
            self._set_status(f"Wrote {os.path.basename(path)}; ZFW CG source {zfw_cg_source}.")
            self._persist_config()
        except Exception as e:
            xp.log(f"[NACCloseout] TPS generate failed: {e}")
            self._set_status(f"Error: {e}")

    def _on_generate_clicked(self):
        if getattr(self,'_loading_task',None) is not None:
            self._set_status('Wait for loading to complete before closeout, or cancel loading.')
            return
        if getattr(self,'_fuelpred_task',None) is not None:
            self._set_status('MCDU closeout entry is already in progress.')
            return
        if getattr(self,'fetching',False):
            self._set_status('Wait for the OFP fetch before generating closeout.')
            return
        self._read_inputs()
        if self.xml_data is None:
            self._set_status("Fetch the OFP first (needed for flight number / route identity).")
            return
        if self.xml_mode != 'tps':
            self._set_status("Loaded OFP is in AERODATA mode -- uncheck AERODATA mode and Fetch OFP again for TPS/Closeout.")
            return
        current_values = (self.pax_count, self.cargo, self.plan_ramp)
        if not self.aircraft_load_applied:
            self._set_status("Load Aircraft before generating the closeout.")
            return
        if current_values != self._loaded_aircraft_values:
            self.aircraft_load_applied = False
            self.closeout_completed = False
            self._update_workflow_ui()
            self._set_status("Load values changed; load the aircraft again before closeout.")
            return
        try:
            if simdata.detect_family() == 'toliss' and not getattr(self,'_fuelpred_done',False):
                live = simdata.read_from_sim()
                known_cg = ((live or {}).get('zfw_cg_percent')
                            or getattr(self,'_sim_zfw_cg',None))
                if known_cg is not None and live:
                    mcdu = simdata.sync_toliss_mcdu_weights(zfw_cg_override=known_cg)
                    self._finish_mcdu_balance(dict(gw_cg=live['cg_percent'],
                        zfw_cg=mcdu['zfw_cg'],zfw_lbs=live['zfw_lbs']))
                    return
                # Preflight page/key/scratchpad access before uploading weights.
                task = FuelPredCG(xp,simdata)
                simdata.sync_toliss_mcdu_weights()
                self._fuelpred_task = task
                self.closeout_completed = False
                self._update_workflow_ui()
                self._set_status('ZFW/fuel uploaded. Entering actual GW CG on MCDU1 FUEL PRED; do not use MCDU1.')
                return
            zfw_override = self.zfw_override if self.zfw_override > 0 else None
            uplink_data, loadsheet_data = core.build_weights(
                self.xml_data, self.pax_count, self.cargo, self.plan_ramp, zfw_override
            )
            if self._sim_oew_override:
                loadsheet_data['OEW'] = self._sim_oew_override
            if getattr(self, '_sim_zfw_cg', None) is not None:
                loadsheet_data['ZFW CG'] = self._sim_zfw_cg
            selected_runways = self._get_selected_runways()
            if selected_runways:
                loadsheet_data['Flaps'] = selected_runways[0].get('flaps')
            if not os.path.isdir(self.output_folder):
                os.makedirs(self.output_folder, exist_ok=True)
            path = generate_closeout(loadsheet_data, uplink_data, self.output_folder, self.cg_percent)
            self._record_acars_output(path, 'CLOSEOUT')
            mcdu = simdata.sync_toliss_mcdu_weights(zfw_cg_override=getattr(self,'_sim_zfw_cg',None))
            self.closeout_completed = True
            self._update_workflow_ui()
            self._set_status(
                f"Closeout complete; MCDU ZFW {mcdu['zfw_tonnes']:.1f}, "
                f"fuel {mcdu['block_fuel_tonnes']:.1f} t. " +
                (f"ZFW CG {mcdu['zfw_cg']:.1f}." if mcdu['cg_uploaded'] else
                 'ZFW CG unchanged: calculated value unavailable.')
            )
            self._persist_config()
        except Exception as e:
            xp.log(f"[NACCloseout] Generate failed: {e}")
            self._set_status(f"Error: {e}")

    def _tick_fuelpred(self):
        try:
            result = self._fuelpred_task.step()
            if result is None:
                return
            self._fuelpred_task = None
            self._finish_mcdu_balance(result)
        except Exception as exc:
            self._fuelpred_task = None
            self.closeout_completed = False
            self._update_workflow_ui()
            xp.log(f'[NACCloseout] FUEL PRED backfill failed: {exc}')
            self._set_status(f'Closeout not complete: {exc} ZFW/fuel may already be uploaded; verify MCDU1.')

    def _finish_mcdu_balance(self,result):
        if result.get('gw_cg') is not None:
            self.cg_percent = round(result['gw_cg'],1)
        self._sim_zfw_cg = result['zfw_cg']
        self.zfw_override = int(round(result['zfw_lbs']))
        xp.setWidgetDescriptor(self.w_zfw,str(self.zfw_override))
        self._sync_widgets_from_state()
        self._fuelpred_done = True
        try:
            self._on_generate_clicked()
        finally:
            self._fuelpred_done = False

    def _on_generate_pwb_clicked(self):
        self._read_inputs()
        if self.xml_data is None:
            self._set_status("Fetch the OFP first (needed for flight number / route identity).")
            return
        if self.xml_mode != 'aerodata':
            self._set_status("Loaded OFP is in TPS mode -- check AERODATA mode and Fetch OFP again for a PWB.")
            return
        if not self._get_selected_runways():
            self._set_status("Select a runway before generating output.")
            return
        if not self._on_read_sim_clicked():
            return
        try:
            zfw_override = self.zfw_override if self.zfw_override > 0 else None
            uplink_data, loadsheet_data = pwb_core.build_weights(
                self.xml_data, self.pax_count, self.cargo, self.plan_ramp,
                cg_percent=self.cg_percent, zfw_override=zfw_override
            )
            anti_ice = self._apply_conditions(uplink_data)
            if self._sim_oew_override:
                loadsheet_data['OEW'] = self._sim_oew_override
            if getattr(self, '_sim_zfw_cg', None) is not None:
                loadsheet_data['ZFW CG'] = self._sim_zfw_cg
            if not os.path.isdir(self.output_folder):
                os.makedirs(self.output_folder, exist_ok=True)
            path = generate_combined_output(
                loadsheet_data, uplink_data, self._get_selected_runways(),
                anti_ice, self.xml_data['taxi_fuel'],
                self.output_folder, self.cg_percent, self.xml_data['acdata'],
                tlr_tables=self.xml_data.get('tlr_tables'),
            )
            if path is None:
                self._set_status("Fuel variance exceeded tolerance -- PWB not generated (see Log.txt).")
            else:
                self._record_acars_output(path, 'PWB')
                self._set_status(f"Wrote {os.path.basename(path)}")
                self._persist_config()
        except Exception as e:
            xp.log(f"[NACCloseout] PWB generate failed: {e}")
            self._set_status(f"Error: {e}")

    def _persist_config(self):
        save_config({
            'username': self.username,
            'output_folder': self.output_folder,
            'pax_count': self.pax_count,
            'cargo': self.cargo,
            'plan_ramp': self.plan_ramp,
            'fuel_override_enabled': bool(getattr(self, 'fuel_override_enabled', False)),
            'instant_loading': bool(getattr(self,'instant_loading',False)),
            'cg_percent': self.cg_percent,
            'toliss_cargo_kg': bool(getattr(self,'toliss_cargo_kg',False)),
            'zfw_override': self.zfw_override,
            'aerodata_mode': self.aerodata_mode,
        })

    def destroy(self):
        self.acars.destroy()
        if getattr(self,'advanced_window',None) is not None:
            xp.destroyWidget(self.advanced_window,1)
        if self.edit_window is not None:
            xp.destroyWidget(self.edit_window, 1)
        if self.flight_loop_id is not None:
            xp.destroyFlightLoop(self.flight_loop_id)
        if self.cmd_toggle is not None:
            xp.unregisterCommandHandler(self.cmd_toggle, self._cmd_toggle_handler, 1, None)
        if self.window is not None:
            xp.destroyWidget(self.window, 1)


class PythonInterface:
    """XPPython3 3.x entry point. The loader introspects this class name
    directly (see the 'Problem getting PythonInterface class' log message),
    so the four lifecycle methods below must live here rather than at
    module level -- that was the old (pre-3.x) XPPython3 API."""

    def __init__(self):
        self.plugin = None

    def XPluginStart(self):
        self.plugin = CloseoutPlugin()
        return PLUGIN_NAME, PLUGIN_SIG, PLUGIN_DESC

    def XPluginStop(self):
        if self.plugin:
            self.plugin.destroy()
        self.plugin = None

    def XPluginEnable(self):
        if self.plugin:
            self.plugin.enabled = True
        return 1

    def XPluginDisable(self):
        if self.plugin:
            self.plugin.enabled = False
