import unittest
from a330_odm_data import APPROACH_SPEED_ROWS, STABILIZER_ROWS, speeds, stabilizer
from SPEEDOTHER import get_speed_other
from TRIMSETTING import get_trim_setting


class A330OdmTests(unittest.TestCase):
    def test_every_source_cell(self):
        for weight,vls,f,s,o in APPROACH_SPEED_ROWS:
            self.assertEqual(speeds(weight*1000)['speed'],
                             {'VLS':vls,'F':f,'S':s,'GRN DOT':o})
        for cg,trim in STABILIZER_ROWS:
            self.assertEqual(stabilizer(cg)['trim'], f'N/U {trim:.1f}')

    def test_axes_midpoints_and_bounds(self):
        self.assertEqual(speeds(405000)['speed']['GRN DOT'],218)
        self.assertEqual(stabilizer(29.5)['trim'],'N/U 2.8')
        self.assertIsNone(speeds(329999))
        self.assertIsNone(speeds(530001))
        self.assertIsNone(stabilizer(42))

    def test_shared_entry_points(self):
        self.assertEqual(get_speed_other('A339',weight=450000)['speed'],
                         {'VLS':144,'F':155,'S':189,'GRN DOT':230})
        self.assertTrue(get_speed_other('A339',weight=450000)['proxy'])
        self.assertEqual(get_trim_setting('A339',30)['trim'],'N/U 2.5')
