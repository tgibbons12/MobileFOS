import unittest
from b737_field_climb import analyze_b737_field_climb as analyze


class B737FieldClimbTests(unittest.TestCase):
    def call(self,rating='TO',**changes):
        values=dict(rating=rating,weight_lbs=164666,temperature_c=16,
            pressure_altitude_ft=-307,tora_ft=12079,toda_ft=12079,asda_ft=11219,
            slope_percent=-.01)
        values.update(changes)
        return analyze(**values)

    def test_manual_drawn_worked_example(self):
        # Published arrows on FPPM PDF 25/35: 32 C, PA 4000 ft, 2877 m,
        # +1% slope, +20 kt wind. Field about 69,000 kg; climb about 72,370 kg.
        length_ft=2876.9467613915986/.3048
        r=self.call(weight_lbs=150000,temperature_c=32,pressure_altitude_ft=4000,
            tora_ft=length_ft,toda_ft=length_ft,asda_ft=length_ft,
            headwind_kts=20,slope_percent=1,lineup='NONE')
        self.assertEqual(r['status'],'field_climb_only')
        self.assertAlmostEqual(r['field_limit_lbs']*.45359237,69000,delta=100)
        self.assertAlmostEqual(r['climb_limit_lbs']*.45359237+50,72370,delta=5)

    def test_earlier_user_case_is_rating_specific(self):
        results={rating:self.call(rating) for rating in ('TO','TO1','TO2')}
        for r in results.values():self.assertEqual(r['status'],'field_climb_only')
        self.assertTrue(results['TO']['field_climb_weight_check'])
        self.assertTrue(results['TO1']['field_climb_weight_check'])
        self.assertFalse(results['TO2']['field_climb_weight_check'])
        self.assertGreater(results['TO']['field_limit_lbs'],results['TO1']['field_limit_lbs'])
        self.assertGreater(results['TO1']['climb_limit_lbs'],results['TO2']['climb_limit_lbs'])

    def test_shortest_distance_and_lineup_are_used(self):
        r=self.call()
        self.assertAlmostEqual(r['usable_field_length_m'],(11219-86)*.3048)
        none=self.call(lineup='NONE')
        self.assertGreater(none['field_limit_lbs'],r['field_limit_lbs'])
        same=self.call(tora_ft=11219,toda_ft=20000,asda_ft=20000,lineup='NONE')
        self.assertEqual(same['field_limit_lbs'],none['field_limit_lbs'])

    def test_wind_and_slope_corrections_have_expected_direction(self):
        base=dict(tora_ft=2500/.3048,toda_ft=2500/.3048,asda_ft=2500/.3048,lineup='NONE',slope_percent=0)
        calm=self.call(**base)
        for wind in (-10,20):
            r=self.call(**base,headwind_kts=wind)
            self.assertEqual(r['status'],'field_climb_only')
            self.assertEqual(r['climb_limit_lbs'],calm['climb_limit_lbs'])
            if wind<0:self.assertLess(r['field_limit_lbs'],calm['field_limit_lbs'])
            else:self.assertGreater(r['field_limit_lbs'],calm['field_limit_lbs'])
        uphill=self.call(**dict(base,slope_percent=1))
        self.assertLess(uphill['field_limit_lbs'],calm['field_limit_lbs'])

    def test_source_configuration_corrections(self):
        base=self.call('TO1')
        packs=self.call('TO1',packs_off=True)
        # Both may retain the chart's conservative high-weight boundary.
        self.assertAlmostEqual((packs['field_limit_lbs']-base['field_limit_lbs'])*.45359237,400,delta=1)
        self.assertAlmostEqual((packs['climb_limit_lbs']-base['climb_limit_lbs'])*.45359237,1450,delta=1)
        ice=self.call('TO1',anti_ice='ENGINE_WING')
        self.assertAlmostEqual((base['climb_limit_lbs']-ice['climb_limit_lbs'])*.45359237,1400,delta=1)

    def test_dense_runway_length_grid_is_monotone(self):
        comparisons=0
        for rating in ('TO','TO1','TO2'):
            for oat in (0,16,35):
                for pa in (-1000,0,5000):
                    previous=None
                    for length in range(1400,4100,100):
                        r=self.call(rating,temperature_c=oat,pressure_altitude_ft=pa,
                            tora_ft=length/.3048,toda_ft=length/.3048,asda_ft=length/.3048,
                            slope_percent=0,lineup='NONE')
                        if r['status']!='field_climb_only':continue
                        if previous is not None:
                            self.assertGreaterEqual(r['field_limit_lbs'],previous)
                            comparisons+=1
                        previous=r['field_limit_lbs']
        self.assertGreater(comparisons,500)

    def test_known_caps_do_not_hide_unknown_limits(self):
        r=self.call(structural_mtow_lbs=181200,landing_limited_tow_lbs=174100)
        self.assertEqual(r['known_limit_lbs'],174100)
        self.assertNotIn('structural',r['unresolved_limits'])
        self.assertNotIn('landing_weight',r['unresolved_limits'])
        self.assertIn('obstacle',r['unresolved_limits'])
        self.assertFalse(r['complete_takeoff_analysis'])
        self.assertEqual(self.call(structural_mtow_lbs=-1)['status'],'unavailable')

    def test_unavailable_inputs_do_not_become_performance_approval(self):
        for changes in [dict(rating='BUMP'),dict(surface='WET'),
                dict(temperature_c=70),dict(pressure_altitude_ft=-2500),
                dict(temperature_c=float('nan')),dict(headwind_kts=100),
                dict(slope_percent=3),dict(asda_ft=None),dict(lineup='UNKNOWN'),
                dict(packs_off='OFF')]:
            r=self.call(**changes)
            self.assertEqual(r['status'],'unavailable')
            self.assertFalse(r['complete_takeoff_analysis'])
        r=self.call()
        self.assertFalse(r['complete_takeoff_analysis'])
        self.assertFalse(r['assumed_temperature_validated'])
        self.assertIn('obstacle',r['unresolved_limits'])
        self.assertIn('brake_energy',r['unresolved_limits'])
        self.assertNotIn('mtow_lbs',r)

if __name__=='__main__':unittest.main()
