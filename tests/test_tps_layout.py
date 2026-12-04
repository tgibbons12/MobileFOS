import unittest
from tps_layout import (format_improved_row, format_analysis_header,
                        format_analysis_row, format_airbus_tps_header,
                        format_airbus_tps_row)


class TpsLayoutTests(unittest.TestCase):
    def test_runway_fixed_cells_for_both_parameters(self):
        for label, rating in [('N1','100.2'), ('EPR','1.61')]:
            header = format_airbus_tps_header(label)
            for at in ['38C', 'MAX-WT', 'MAX-IMP', 'MAX-SPCL', 'MAX-TEMP']:
                row = format_airbus_tps_row('25RX','02','ON',rating,'149','156','156',at,'196.1L')
                self.assertEqual(len(row),56)
                self.assertEqual(len(header),56)
                self.assertEqual(row[19:24].strip(),rating)
                self.assertEqual(row[25:28],'149')
                self.assertEqual(row[29:32],'156')
                self.assertEqual(row[33:36],'156')
                self.assertEqual(row[37:49].strip(),at)
                self.assertEqual(row[50:],'196.1L')

    def test_improved_limits_are_under_runways(self):
        row = format_improved_row('01','ON',31,[199.3,198.1])
        self.assertFalse(row[9:14].strip())
        self.assertEqual(row[15:19].strip(),'31')
        self.assertEqual(row[20:26].strip(),'199.3')
        self.assertEqual(row[26:32].strip(),'198.1')
        normal = format_analysis_row('01','OFF',194.1,31,[205.0,194.1])
        header = format_analysis_header(['24L','24R']).splitlines()[1]
        self.assertEqual(len(row),len(normal))
        self.assertEqual(header[20:26].strip(),'24L')


if __name__ == '__main__':
    unittest.main()
