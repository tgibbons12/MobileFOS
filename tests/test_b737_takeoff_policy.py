import copy
import unittest
from b737_takeoff_policy import resolve_b737_takeoff, REQUIRED_LIMITS, REQUIRED_CHECKS
from b737_field_climb import analyze_b737_field_climb


class CompleteCustomPolicyTests(unittest.TestCase):
    def setUp(self):
        self.original=dict(id='22R',flaps='5',thr='D-TO2',flex='40',max_weight=181.2,
            limit_code='X',v1=145,vr=150,v2=155,n1=91,n1_pack_off=92,valid=False)
        self.context=dict(flight_key='test-flight',release_revision='1',aircraft_icao='B738',
            model='B737-800_CFM56-7B26',runway='22R',weight_lbs=150000,oat_c=16,
            pressure_altitude_ft=-307,headwind_kts=0,slope_percent=0,surface='DRY',
            bleed='ON',anti_ice='OFF',tora_ft=12079,toda_ft=12079,asda_ft=11219,lineup='90_DEG')
        # Synthetic complete-result fixture tests the selection contract only.
        # It is not an operational performance calculation or new source data.
        self.custom=dict(complete_takeoff_analysis=True,status='complete',unresolved_limits=[],
            context=copy.deepcopy(self.context),units=dict(weight='LB',row_max_weight='1000LB',
                speed='KIAS',thrust='PERCENT_N1'),
            runway=dict(id='22R',flaps='1',thr='TO1',flex=16.1,max_weight=150.0,
                limit_code='S',v1=146,vr=151,v2=156,n1=97,n1_pack_off=98,valid=True),
            limits={k:dict(limit_lbs=150000,verified=True,source='synthetic test fixture',
                rating='TO1',flaps='1') for k in REQUIRED_LIMITS},
            checks={k:True for k in REQUIRED_CHECKS},thrust_mode='ASSUMED',
            assumed_temperature_validated=True,maximum_assumed_temperature_c=45)

    def resolve(self,custom=None,context=None):
        return resolve_b737_takeoff(self.original,self.custom if custom is None else custom,
                                   self.context if context is None else context)

    def assert_fallback(self,result):
        self.assertEqual(result['_b737_performance_source'],'SIMBRIEF')
        for k,v in self.original.items():self.assertEqual(result[k],v)

    def test_complete_custom_at_limit_and_minimal_temperature_margin_is_used(self):
        r=self.resolve()
        self.assertEqual(r['_b737_performance_source'],'CUSTOM')
        self.assertEqual((r['flaps'],r['thr'],r['max_weight'],r['flex']),('1','TO1',150,16.1))
        self.assertEqual(r['_b737_original_simbrief'],self.original)
        self.assertTrue(r['valid'])

    def test_complete_full_thrust_does_not_require_assumed_temperature(self):
        c=copy.deepcopy(self.custom);c.update(thrust_mode='FULL',assumed_temperature_validated=False)
        c['runway']['flex']=None
        self.assertEqual(self.resolve(c)['_b737_performance_source'],'CUSTOM')

    def test_missing_and_partial_data_are_full_simbrief_fallback(self):
        self.assert_fallback(resolve_b737_takeoff(self.original))
        partial=analyze_b737_field_climb('TO',150000,16,-307,12079,12079,11219)
        self.assert_fallback(self.resolve(partial))
        for name in REQUIRED_LIMITS:
            c=copy.deepcopy(self.custom);del c['limits'][name]
            self.assert_fallback(self.resolve(c))

    def test_source_context_changes_invalidate_cached_custom_result(self):
        for name,value in [('runway','31L'),('weight_lbs',150001),('oat_c',17),
                           ('release_revision','2'),('bleed','OFF'),('asda_ft',10000),
                           ('lineup','180_DEG')]:
            ctx=dict(self.context,**{name:value})
            self.assert_fallback(self.resolve(context=ctx))

    def test_exceeded_limit_invalid_units_and_mixed_ratings_fall_back(self):
        c=copy.deepcopy(self.custom);c['limits']['field']['limit_lbs']=149999
        self.assert_fallback(self.resolve(c))
        c=copy.deepcopy(self.custom);c['limits']['climb']['rating']='TO2'
        self.assert_fallback(self.resolve(c))
        c=copy.deepcopy(self.custom);c['units']['weight']='KG'
        self.assert_fallback(self.resolve(c))

    def test_bad_speeds_thrust_or_unverified_assumed_temp_fall_back(self):
        for key,value in [('v1',160),('vr',float('nan')),('n1',0),('flex',46)]:
            c=copy.deepcopy(self.custom);c['runway'][key]=value
            self.assert_fallback(self.resolve(c))
        c=copy.deepcopy(self.custom);c['assumed_temperature_validated']=False
        self.assert_fallback(self.resolve(c))

    def test_inputs_are_not_mutated_and_source_invalid_flag_survives_fallback(self):
        original=copy.deepcopy(self.original);custom=copy.deepcopy(self.custom)
        self.resolve()
        self.assertEqual(self.original,original);self.assertEqual(self.custom,custom)
        result=resolve_b737_takeoff(self.original)
        self.assertFalse(result['valid'])

if __name__=='__main__':unittest.main()
