import unittest
from scripts.xppython.acars_tps_layout import (
    format_airbus_station_header, format_airbus_weight_block,
    format_airbus_max_thrust_block, format_acars_runway_header,
    format_acars_runway_rows)


class AcarsTpsFormatTests(unittest.TestCase):
    def test_aom_station_header_has_flight_not_flight_date(self):
        text = format_airbus_station_header('CLE','759','100/01','002','01/1948Z')
        self.assertNotIn('FLT/DTE',text)
        self.assertNotIn('100/01',text)
        self.assertIn('01/1948Z',text)

    def test_fuel_has_its_own_block(self):
        text = format_airbus_weight_block('20C','155.0','157.0','121.7','18.9P','0.5','32.7')
        self.assertEqual(len(text.split('\n\n')),2)
        self.assertNotIn('FUEL',text.splitlines()[0])
        self.assertIn('TXI FUEL',text.splitlines()[3])
        self.assertTrue(all(len(row)<=40 for row in text.splitlines()))

    def test_split_runway_tables_for_n1_and_epr(self):
        for label,rating in (('N1','88.0'),('EPR','1.601')):
            self.assertNotIn('MTOW',format_acars_runway_header(label))
            for assumed in ('52C','MAX-WT','MAX-IMP','MAX-SPCL'):
                lines = format_acars_runway_rows('06L','02','OFF',rating,'136','141','146',assumed,'160.2L').splitlines()
                self.assertEqual(len(lines),3)
                self.assertIn(rating,lines[0])
                self.assertIn('MTOW',lines[1])
                self.assertIn(assumed,lines[2])
                self.assertIn('160.2L',lines[2])
                self.assertTrue(all(len(row)<=40 for row in lines))

    def test_max_block_remains_interleaved(self):
        lines = format_airbus_max_thrust_block('N1','30.9','N/D 0.3','90.2','90.8',155,204,226).splitlines()
        self.assertIn('TOW CG',lines[0])
        self.assertIn('30.9',lines[1])
        self.assertTrue(lines[2].startswith('APU OFF'))
        self.assertIn('GRN DOT',lines[3])
        self.assertTrue(all(len(row)<=40 for row in lines))
