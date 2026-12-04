"""Run with the complete NACCloseout package on PYTHONPATH."""
import tempfile
from datetime import datetime, timezone
import unittest
from pathlib import Path
from unittest.mock import patch
from NACCloseout.tps import generate_tps
from NACCloseout.tlr import parse_tlr_raw_text


class A339AcarsTests(unittest.TestCase):
    def test_max_and_flex_n1_without_auxiliary_speed_table(self):
        sheet = {'Flight Number':'123', 'TOW':350000, 'PTOW':350000, 'ZFW':300000,
                 'MAX TOW STRUCT':550000, 'MAX TOW':550000, 'MAX ZFW':400000,
                 'MAX LDW':450000, 'LDW':330000, 'Enroute Burn':20000, 'FOB':50000,
                 'Time Generated':'12:00 UTC', 'Ship Number':'123'}
        uplink = {'origin_icao':'KAAA', 'origin_iata':'AAA', 'dest_icao':'KBBB',
                  'dest_iata':'BBB', 'icaocode':'A339', 'temp':'10', 'surface':'dry',
                  'qnh':'29.92', 'taxi_fuel':500, 'block_fuel':50500}
        runway = {'id':'09', 'length':10000, 'elevation':-1000, 'max_weight':550,
                  'limit_code':'AFM', 'flex':'55', 'flaps':'2', 'v1':'130',
                  'vr':'135', 'v2':'140', 'bleed':'ON', 'thr':'FLEX'}
        tables = parse_tlr_raw_text('''---- DRY RWY - PTOW - CALM WIND ----
09 5500 55 FLEX - BLEEDS ON 2 130 135 140 AFM
---- DRY RWY - PTOW PLUS 4000 - CALM WIND ----
09 5500 55 FLEX - BLEEDS ON 2 130 135 140 AFM
''')
        with tempfile.TemporaryDirectory() as folder, \
                patch('NACCloseout.tps.sim_now', return_value=datetime(2026,10,24,tzinfo=timezone.utc)), \
                patch('NACCloseout.tps.get_speed_other', return_value=None), \
                patch('NACCloseout.tps.receipt_pdf'):
            path = generate_tps(sheet, uplink, [runway], False, folder, 27,
                                tlr_tables=tables, revision_number=1)
            text = Path(path).read_text()
        self.assertIn('*MAX*', text)
        self.assertRegex(text, r'APU OFF\s+92\.3')
        self.assertIn('88.8', text)
        self.assertIn('N1', text)
