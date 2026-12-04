import copy
import unittest
from b737_speed_policy import select_b737_normal_flaps as select


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.row = dict(id='22R', flaps='5', v1='148',vr='150',v2='155',
                        thr='D-TO1',flex='40', max_weight=181.2,limit_code='A')

    def run_case(self, row=None, **changes):
        args=dict(icao_code='B738',family='STANDARD',runway=self.row if row is None else row,
                  weight_lbs=150000,mtow_lbs=181200,oat_c=16,
                  pressure_altitude_ft=-307,assumed_temp_c=40)
        args.update(changes)
        return select(**args)

    def test_eligible_changes_flap_and_speeds_atomically(self):
        original=copy.deepcopy(self.row)
        result=self.run_case()
        self.assertEqual(result['_b737_flaps1_decision'],'converted')
        self.assertEqual(result['flaps'],'1')
        for key in ('thr','flex','max_weight','limit_code'):self.assertEqual(result[key],original[key])
        self.assertEqual(result['_b737_flaps1_source']['flaps'],'5')
        self.assertEqual(self.row,original)
        self.assertFalse(result['_b737_flaps1_lookup']['runway_performance_verified'])

    def test_improved_original_code_survives_display_override(self):
        for code in ('FLD','X','IMP'):
            row=dict(self.row,_xml_limit_code=code,limit_code='S')
            self.assertEqual(self.run_case(row)['_b737_flaps1_decision'],'improved_performance')
        for flag in ('improved','improved_performance','_source_improved'):
            self.assertEqual(self.run_case(dict(self.row,**{flag:True}))['flaps'],'5')

    def test_temperature_boundary_and_missing_values(self):
        for selected in (None,'MAX',16,20,21,float('nan')):
            self.assertEqual(self.run_case(assumed_temp_c=selected)['flaps'],'5')
        self.assertEqual(self.run_case(assumed_temp_c=21.01)['flaps'],'1')
        self.assertEqual(self.run_case(max_thrust_override=True)['flaps'],'5')

    def test_weight_boundary_uses_lowest_mtow(self):
        for weight in (171200,171201,181200,182000):
            self.assertEqual(self.run_case(weight_lbs=weight)['flaps'],'5')
        self.assertEqual(self.run_case(weight_lbs=171199)['flaps'],'1')
        self.assertEqual(self.run_case(mtow_lbs=159000)['flaps'],'5')

    def test_preserve_alternates_intersections_and_missing_tables(self):
        for flap in ('1','10','15','25'):
            self.assertEqual(self.run_case(dict(self.row,flaps=flap))['flaps'],flap)
        for row in (dict(self.row,_base_runway_id='22R'),dict(self.row,runway_message='N/A'),
                    dict(self.row,thr='BUMP'),dict(self.row,limit_code='')):
            self.assertEqual(self.run_case(row)['flaps'],'5')
        self.assertEqual(self.run_case(pressure_altitude_ft=20000)['flaps'],'5')

    def test_other_aircraft_sfp_and_wet_are_unsupported(self):
        for change in (dict(icao_code='B739'),dict(family='SFP'),dict(surface='WET')):
            self.assertEqual(self.run_case(**change)['flaps'],'5')

    def test_current_flight_ng_based_max_uses_adapted_schedule(self):
        # Latest saved flight 2976: planned 22R, 11 C, 30.32, 13 ft,
        # B38M, 162447 lb, TO/SEL53, source limit A 181200 lb.
        row=dict(self.row,thr='D-TO',flex='53',v1='156',vr='159',v2='166')
        result=self.run_case(row,icao_code='B38M',weight_lbs=162447,
                             oat_c=11,pressure_altitude_ft=-387,assumed_temp_c=53)
        self.assertEqual(result['_b737_flaps1_decision'],'converted')
        self.assertEqual(result['flaps'],'1')
        self.assertTrue(result['_b737_flaps1_lookup']['ng_based_max_adaptation'])
        self.assertFalse(result['_b737_flaps1_lookup']['runway_performance_verified'])
        self.assertEqual(result['_b737_flaps1_source']['v1'],'156')

class BackendRenderTests(unittest.TestCase):
    def test_aus_normal_speeds_reach_tps_and_packet(self):
        import xml.etree.ElementTree as ET
        from unittest.mock import patch
        from decs_xml import packet_xml
        from takeoff_payload import collecting, takeoff_data
        from write_tps_section import write_takeoff_performance_string

        root = ET.fromstring(
            '<OFP><aircraft><icaocode>B38M</icaocode></aircraft>'
            '<general><flight_number>2408</flight_number></general>'
            '<origin><icao_code>KAUS</icao_code><iata_code>AUS</iata_code><plan_rwy>18R</plan_rwy></origin>'
            '<weights><max_tow_struct>181200</max_tow_struct><max_ldw>152800</max_ldw></weights>'
            '<fuel><enroute_burn>12600</enroute_burn></fuel></OFP>')
        template = dict(airport='KAUS', icao='B38M', aircraft='737-MAX 8',
            engine='LEAP-1B28', engine_designation='LEAP-1B28', qnh='30.16',
            elevation=542, temp=17, est_tow=152200, est_zfw=132800, fuel=19800,
            taxi_fuel=400, surface_condition='DRY', flaps='5', length=12250,
            HD='0', flight_number='2408', fin='3PJ', dte_time='11/0621Z')
        # Same displayed cap on 18R and 18L. On 36R the field limit binds.
        cases = [('18R', 175000, 44, (151, 154, 161), (144, 145, 149), '165.4L'),
                 ('18L', 167000, 42, (141, 141, 149), (144, 145, 149), '165.4L'),
                 ('36R', 162000, 42, (141, 142, 150), (141, 142, 150), '162.0T')]
        rows, lines = [], []
        for runway, mtow, sel, source, _, _ in cases:
            v1, vr, v2 = map(str, source)
            rows.append(dict(template, id=runway, max_weight=mtow, flex=sel,
                             v1=v1, vr=vr, v2=v2, limit_code='F'))
            lines.append(f'{runway} 5 ON {v1} {vr} {v2} D-TO1 {sel}')
        raw = {'release_id': 'AUS-test', 'revision': 1}
        with collecting(raw), patch('write_tps_section.load_full_runway_index', return_value={}):
            text = write_takeoff_performance_string({}, rows, False, lines,
                                                     icao_code='B38M', xml_root=root)
        self.assertNotEqual(text, 'ERR')
        data = takeoff_data({'takeoff_performance': raw}, {'orig': 'AUS'},
                            {'token': 'AUS-test', 'revision': 1})
        xml = ET.fromstring(packet_xml({'takeoffData': data}))
        for runway, _, sel, _, speeds, mtow_display in cases:
            with self.subTest(runway=runway):
                v1, vr, v2 = speeds
                self.assertRegex(text, rf'{runway}\s+05\s+ON\s+{v1}\s+{vr}\s+{v2}\s+'
                                       rf'[0-9.]+\s+{sel}C\s+{mtow_display}')
                group = next(group for group in data['runways'] if group['runway'] == runway)
                config = next(config for config in group['configurations']
                              if config['dataRole'] == 'CURRENT_TPS')
                self.assertEqual(tuple(config[key] for key in ('v1', 'vr', 'v2')), speeds)
                self.assertEqual(config['flaps'], '5')
                exported = next(item for item in xml.findall('./takeoffData/runways/runway')
                                if item.findtext('runway') == runway)
                self.assertEqual(tuple(int(exported.findtext(f'configurations/configuration/{key}'))
                                       for key in ('v1', 'vr', 'v2')), speeds)


class PluginRenderTests(unittest.TestCase):
    def test_shared_rule_reaches_acars_print(self):
        try:
            from NACCloseout.tlr import parse_tlr_raw_text
            from NACCloseout.tps import generate_tps
        except ImportError:
            self.skipTest('Requires complete staged plugin on PYTHONPATH')
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        sheet={'Flight Number':'123','TOW':150000,'PTOW':150000,'ZFW':125000,
            'MAX TOW STRUCT':181200,'MAX TOW':181200,'MAX ZFW':160000,
            'MAX LDW':180000,'LDW':140000,'Enroute Burn':10000,'FOB':25000,
            'Time Generated':'12:00 UTC','Ship Number':'123'}
        uplink={'origin_icao':'KJFK','origin_iata':'JFK','dest_icao':'KLAX',
            'icaocode':'B738','AC_name':'737-800','engine':'CFM56-7B26',
            'temp':'16','qnh':'30.24','surface':'dry'}
        raw=('---- DRY RWY - PTOW - CALM WIND ----\n'
             '22R 1812 40 TO1 - BLEEDS ON 5 145 150 155 AFM\n'
             '---- DRY RWY - PTOW PLUS 4000 - CALM WIND ----\n'
             '22R 1812 38 TO1 - BLEEDS ON 5 147 152 157 AFM\n')
        tables=parse_tlr_raw_text(raw)
        for icao,code,flap in [('B738','A','01'),('B38M','A','01'),('B38M','X','05')]:
            uplink['icaocode']=icao
            runway=dict(id='22R',length=12079,elevation=13,flaps='5',thr='TO1',
                        flex='40',max_weight=181.2,limit_code=code)
            original=copy.deepcopy(runway)
            with tempfile.TemporaryDirectory() as folder, \
                    patch('NACCloseout.tps.receipt_pdf',return_value=None):
                path=generate_tps(sheet,uplink,[runway],False,folder,25,
                    tlr_tables=tables,revision_number=1,tlr_scenario_active=True)
                text=Path(path).read_text()
            self.assertRegex(text,rf'22R\s+{flap}\s+ON')
            self.assertEqual(runway,original)


if __name__=='__main__':unittest.main()
