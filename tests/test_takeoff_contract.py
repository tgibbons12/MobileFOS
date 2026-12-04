import json
import unittest
from takeoff_payload import takeoff_data


class TakeoffContractTests(unittest.TestCase):
    def packet(self):
        return {'takeoff_performance':dict(release_id='release',revision='1',generated_at='2026-10-28T14:00:00Z',aircraft='A320',calculated=dict(weight_lbs=153555,trim_data={'trim':'N/U 0.8'},airport_altitudes={'thr_red':1000,'acc':1000,'eo_acc':1000},valid_runways=[dict(id='01',flaps='2',thr='FLEX',surface_condition='DRY',elevation=14)],atis_text='WRONG FULL RELEASE'),runways=[dict(identifier='01',flaps='2',valid=True,invalid_reason=None,speeds={'v1':131,'vr':136,'v2':141},assumed_temperature='52C')],simbrief={'takeoff':{'runway':[dict(identifier='01',flap_setting='2',elevation='14',speeds_v1='130',speeds_vr='135',speeds_v2='140')]}})}

    def convert(self, packet):
        return takeoff_data(packet,dict(flight='1914',orig='KDCA',dest='KMSP',date='2026-10-28'),dict(token='release',revision='1'))

    def test_requested_contract_and_source_speeds(self):
        value=self.convert(self.packet())
        self.assertEqual(value['revision'],1)
        self.assertEqual(value['performanceWeight'],153555)
        self.assertEqual(value['weightUnit'],'LB')
        runway=value['runways'][0]; config=runway['configurations'][0]
        self.assertEqual(runway['condition'],'DRY')
        self.assertIsNone(runway['intersection'])
        self.assertTrue(runway['valid'])
        self.assertEqual(config['id'],'01-CONF2-FLEX')
        self.assertEqual(config['ths'],dict(direction='UP',degrees=0.8))
        self.assertEqual(config['flexTempC'],52)
        self.assertEqual(config['v1'],131)
        self.assertEqual(runway['availableScenarios'][0]['v1'],130)
        self.assertEqual(runway['label'], 'Runway 01 — full length')
        self.assertNotIn('simbrief',value)
        self.assertNotIn('simbriefRunways',value)
        self.assertEqual(config['accelerationAltitudeFtMsl'],1014)
        self.assertNotIn('WRONG FULL RELEASE',json.dumps(value))
        self.assertEqual(value['weights']['plannedTakeoffWeightLb'],153555)
        self.assertNotIn('calculated', value)

    def test_explicit_cg_target_basis_and_trim(self):
        packet = self.packet()
        calculated = packet['takeoff_performance']['calculated']
        calculated['cg_display'] = '21.4'
        value = self.convert(packet)
        self.assertEqual(value['balance']['cgTarget']['basis'], 'TOW')
        self.assertEqual(value['balance']['cgTarget']['value'], 21.4)
        self.assertEqual(value['balance']['takeoffTrim'], dict(direction='UP', degrees=0.8))
        self.assertEqual(value['runways'][0]['configurations'][0]['takeoffCgPercentMac'], 21.4)
        calculated['zfw_cg_display'] = '28.3'
        calculated['cg_display'] = '28.6'
        value = self.convert(packet)
        self.assertEqual(value['balance']['cgTarget']['basis'], 'ZFW')
        self.assertEqual(value['balance']['cgTarget']['value'], 28.3)
        self.assertEqual(value['balance']['plannedTakeoffCgPercentMac'], 28.6)

    def test_surface_weight_scenarios_and_intersection_inventory(self):
        from takeoff_payload import reference_tables
        p = self.packet()
        raw = p['takeoff_performance']
        raw['reference_tables'] = reference_tables(
            '---- DRY RWY - PTOW - CALM WIND ----\n'
            '01 1600 40 TO - BLEEDS ON 5 131 136 141 CLB\n'
            '---- WET RWY - PTOW PLUS 4000 - CALM WIND ----\n'
            '01 1500 -- --- --- --- --- FLD\n')
        raw['departure_options'] = [dict(runway='01',taxiway='K',length_ft=6000)]
        value = self.convert(p)
        full = next(r for r in value['runways'] if r['condition'] == 'DRY')
        reference = next(s for s in full['availableScenarios']
                         if s['dataRole'] == 'CALM_WIND_REFERENCE')
        self.assertEqual(reference['maximumTakeoffWeightLb'], 160000)
        self.assertEqual(reference['limitingFactor'], 'Climb')
        wet = next(r for r in value['runways'] if r['condition'] == 'WET')
        self.assertEqual(wet['availableScenarios'][0]['status'], 'UNAVAILABLE')
        self.assertEqual(wet['availableScenarios'][0]['performanceWeightLb'], 157555)
        intersection = next(r for r in value['runways'] if r['intersection'] == 'K')
        self.assertEqual(intersection['label'], 'Runway 01 — intersection K')
        self.assertEqual(intersection['availableTakeoffRunFt'], 6000)
        self.assertEqual(intersection['status'], 'NOT_CALCULATED')
        self.assertNotIn('simbrief', json.dumps(value).lower())

    def test_invalid_missing_and_release_binding(self):
        p=self.packet(); p['takeoff_performance']['runways'][0].update(valid=False,invalid_reason='WEIGHT LIMIT',speeds={'v1':None,'vr':None,'v2':None})
        row=self.convert(p)['runways'][0]
        self.assertFalse(row['valid']);self.assertEqual(row['invalidReason'],'WEIGHT LIMIT')
        self.assertIsNone(row['configurations'][0]['v1'])
        p['takeoff_performance']['release_id']='other'
        self.assertIsNone(self.convert(p))

    def test_afe_without_known_elevation_is_not_labelled_msl(self):
        p=self.packet(); p['takeoff_performance']['calculated']['valid_runways'][0].pop('elevation')
        p['takeoff_performance']['simbrief']['takeoff']['runway'][0].pop('elevation')
        self.assertIsNone(self.convert(p)['runways'][0]['configurations'][0]['accelerationAltitudeFtMsl'])

if __name__=='__main__':unittest.main()
