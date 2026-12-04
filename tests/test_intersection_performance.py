import unittest
from intersection_performance import estimate_intersection
from write_tps_section import (get_intersection_groups,
                               select_display_intersection,
                               usable_intersection_groups)


class IntersectionPerformanceTests(unittest.TestCase):
    def setUp(self):
        self.base = dict(id='28L', length=10000, v1='140', vr='150', v2='155',
                         at='60', HD='0', flaps='5', bld='ON', thr='TO')
        self.donor = dict(self.base, id='28R', length=6000, v1='130', at='40')

    def test_interpolates_shortening_and_preserves_baseline(self):
        result = estimate_intersection(self.base, 8000, [self.donor], 20)
        self.assertEqual(result, dict(v1='135', at='50', source='28R'))
        self.assertEqual(self.base['v1'], '140')
        self.assertEqual(estimate_intersection(self.base, 6000, [self.donor], 20)['at'], '40')
        self.assertEqual(estimate_intersection(self.base, 7000, [self.donor], 20)['v1'], '132')

    def test_no_extrapolation_or_missing_inputs(self):
        for length in (0, 5000, 10000, float('nan')):
            self.assertIsNone(estimate_intersection(self.base, length, [self.donor], 20))
        self.assertIsNone(estimate_intersection(self.base, 8000, [], 20))
        self.assertIsNone(estimate_intersection(self.base, 8000, [self.donor], None))

    def test_rejects_incomparable_and_invented_sources(self):
        for field, value in [('HD', '5'), ('HD', None),
                             ('flaps', '15'), ('bld', 'OFF'), ('thr', 'TO1'),
                             ('vr', '165'), ('v2', '170'),
                             ('v1', '145'), ('at', '65'),
                             ('at', '10'), ('v1', 'XXX'), ('_synthetic', True),
                             ('_synthetic_whole', True), ('runway_message', 'CLOSED')]:
            with self.subTest(field=field, value=value):
                self.assertIsNone(estimate_intersection(
                    self.base, 8000, [dict(self.donor, **{field: value})], 20))

    def test_nearest_shorter_source_wins(self):
        closer = dict(self.donor, length=7000, v1='134', at='48', id='28C')
        self.assertEqual(estimate_intersection(self.base, 8000,
                                              [self.donor, closer], 20)['source'], '28C')

    def test_parallel_donor_allows_small_speed_and_wind_differences(self):
        donor = dict(self.donor, id='28R', vr='154', v2='158', HD='3')
        result = estimate_intersection(self.base, 8000, [donor], 20)
        self.assertEqual(result['source'], '28R')

    def test_other_heading_is_fallback_when_no_parallel_exists(self):
        donor = dict(self.donor, id='19L', vr='154', v2='158')
        result = estimate_intersection(self.base, 8000, [donor], 20)
        self.assertEqual(result['source'], '19L')

    def test_parallel_beats_slightly_closer_crosswind_donor(self):
        parallel = dict(self.donor, id='28R', length=6500, v1='132', at='44')
        crosswind = dict(self.donor, id='19L', length=7000, v1='134', at='48')
        result = estimate_intersection(self.base, 8000, [crosswind, parallel], 20)
        self.assertEqual(result['source'], '28R')

    def test_too_short_intersection_is_returned_as_unusable(self):
        index = {
            ('KJFK', '31L'): [
                {'taxiway': 'JA', 'tora_ft': 14110},
                {'taxiway': 'K', 'tora_ft': 11781},
            ],
        }

        groups = get_intersection_groups('KJFK', '31L', 14511, 13571, index)

        self.assertTrue(any(group['valid'] for group in groups))
        self.assertTrue(any(not group['valid'] for group in groups))

    def test_only_usable_intersection_can_take_a_runway_slot(self):
        groups = [
            {'id': '31LX', 'tora_ft': 13786, 'valid': True},
            {'id': '31LY', 'tora_ft': 11781, 'valid': False},
            {'id': '31LZ', 'tora_ft': 8674, 'valid': False},
        ]
        self.assertEqual(select_display_intersection(groups)['id'], '31LX')
        self.assertIsNone(select_display_intersection([
            {'id': '31LZ', 'tora_ft': 8674, 'valid': False},
        ]))

    def test_airport_notes_list_only_usable_intersections(self):
        groups = [
            {'id': '31LX', 'tora_ft': 13786, 'valid': True},
            {'id': '31LY', 'tora_ft': 11781, 'valid': False},
            {'id': '31LZ', 'tora_ft': 8674, 'valid': False},
        ]
        self.assertEqual(
            [group['id'] for group in usable_intersection_groups(groups)],
            ['31LX'])


if __name__ == '__main__':
    unittest.main()
