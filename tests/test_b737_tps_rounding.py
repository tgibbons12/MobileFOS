import unittest
from calm_wind_tlr import interpolate_to_atow, parse_calm_wind_tables


class B737TpsRoundingTests(unittest.TestCase):
    def tables(self):
        lo=dict(mtow_lb=181200,mt=53,v1=156,vr=159,v2=166,
                config='TO',flp='5',limit='AFM')
        hi=dict(lo,mt=48,v1=161,vr=166,v2=172)
        return {'DRY':dict(base={'22R':lo},upper={'22R':hi},plus=4000)}

    def test_flaps_one_structural_limit_survives_following_wind_table(self):
        tables = parse_calm_wind_tables(
            '---- DRY RWY - PTOW - CALM WIND ----\n'
            '22R 1812 53 TO - BLEEDS ON 1 156 159 166 STRUCT\n'
            '---- DRY RWY - PTOW PLUS 4000 - CALM WIND ----\n'
            '22R 1812 48 TO - BLEEDS ON 1 161 166 172 STRUCT\n'
            '---- DRY RWY - PTOW - WIND ADDITIVE ----\n'
            '22R 1812 55 TO - BLEEDS ON 1 150 155 160 AFM\n'
        )
        rows, _ = interpolate_to_atow(tables, 'DRY', 2000, conservative=True)
        self.assertEqual(
            (rows['22R']['flp'], rows['22R']['limit'], rows['22R']['vr']),
            ('1', 'STRUCT', 163),
        )

    def test_mixed_737_bracket_leaves_structured_runway_available(self):
        tables = self.tables()
        tables['DRY']['upper']['22R'].update(flp='1', config='D-TO1')
        rows, _ = interpolate_to_atow(
            tables, 'DRY', 2000, conservative=True, match_configuration=True,
        )
        self.assertNotIn('22R', rows)

    def test_737_uses_local_worker_rounding(self):
        rows,frac=interpolate_to_atow(self.tables(),'DRY',1953,conservative=True)
        self.assertAlmostEqual(frac,0.48825)
        row=rows['22R']
        self.assertEqual((row['mt'],row['v1'],row['vr'],row['v2']),(50,158,163,169))

    def test_other_fleets_keep_existing_rounding(self):
        rows,_=interpolate_to_atow(self.tables(),'DRY',1953)
        self.assertEqual(rows['22R']['mt'],51)

if __name__=='__main__':unittest.main()
