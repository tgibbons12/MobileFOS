import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from NACCloseout import revisions
from NACCloseout.closeout import generate_closeout
from NACCloseout.trimsetting import get_trim_setting


class CloseoutRevisionAndTrimTests(unittest.TestCase):
    def _sheet(self):
        return {
            'Flight Number':'1914', 'Time Generated':'23:24 UTC', 'Ship Number':'5FY',
            'TOW':218007, 'FOB':24115, 'ZFW':193892, 'Passengers':0, 'LAP':0,
            'Crew Count':2, 'Passenger Weight':0, 'Total Cargo':76392, 'OEW':117500,
            'origin_iata':'PHX', 'destination_iata':'RNO',
        }

    def _uplink(self):
        return {'origin_icao':'KPHX', 'dest_icao':'KRNO', 'icaocode':'B763',
                'engine_designation':'CF6-80C2B6F'}

    def test_767_trim_uses_weight_and_cg_table(self):
        self.assertEqual(get_trim_setting('B763', 20.8, 218007, 'CF6-80C2B6F')['trim'], '1.8')

    def test_md88_trim_uses_cg_and_takeoff_flaps(self):
        self.assertEqual(get_trim_setting('MD83', 20, flap_setting=5)['trim'], '4.0 ANU')
        self.assertEqual(get_trim_setting('MD88', 20, flap_setting=11)['trim'], '4.4 ANU')
        self.assertEqual(get_trim_setting('MD80', 20, flap_setting=18)['trim'], '4.9 ANU')
        self.assertEqual(get_trim_setting('MD83', 20.5, flap_setting=11)['trim'], '4.2 ANU')
        self.assertIsNone(get_trim_setting('MD83', 20, flap_setting=15))

    def test_closeout_has_own_committed_revision_series(self):
        with tempfile.TemporaryDirectory() as folder:
            revision_file = str(Path(folder) / 'revisions.json')
            today = datetime.now().strftime('%Y%m%d')
            with patch.object(revisions, 'REVISION_FILE', revision_file):
                first = generate_closeout(self._sheet(), self._uplink(), folder, 20.8)
                # An unrelated legacy TPS/PWB increment must not affect closeout.
                revisions.get_next_revision('1914', 'KPHX', 'KRNO', today)
                second = generate_closeout(self._sheet(), self._uplink(), folder, 20.8)
                text = Path(second).read_text()
                counters = json.loads(Path(revision_file).read_text())
        self.assertEqual(first, second)
        self.assertIn('LOAD CLOSEOUT RVSN 01', text)
        self.assertIn('STAB 1.8', text)
        self.assertEqual(counters[f'CLOSEOUT:1914_KPHX_KRNO_{today}'], 2)

    def test_closeout_includes_zfw_cg_when_read_from_aircraft(self):
        sheet = self._sheet()
        sheet['ZFW CG'] = 29.6
        sheet['Children'] = 5
        sheet['Special Loads'] = {
            'L/A': {'F': 1, 'A': 0}, 'R/A': {'F': True, 'A': False},
            'W/B': {'F': 0, 'A': 1}, 'D/I': {'F': 1, 'A': 0},
        }
        uplink = dict(self._uplink(), icaocode='A320')
        with tempfile.TemporaryDirectory() as folder:
            path = generate_closeout(sheet, uplink, folder, 31.4, revision_number=0)
            text = Path(path).read_text()
        self.assertIn('STAB N/D   0.6', text)
        self.assertIn('L/A F-1 A-0', text)
        self.assertIn('R/A F-YES A-NO', text)
        self.assertIn('W/B F-0 A-1', text)
        self.assertIn('D/I F-1 A-0', text)
        self.assertLess(text.index('ZFW CG'), text.index('TOW CG'))
        self.assertIn('ZFW CG 29.6 PCT', text)
        self.assertIn('TOW CG 31.4 PCT', text)
        self.assertIn('CHILD 5', text)
        self.assertIn('REVISED CARGO WEIGHTS', text)

    def test_zero_special_loads_only_print_ra(self):
        sheet = self._sheet()
        uplink = dict(self._uplink(), icaocode='A320')
        with tempfile.TemporaryDirectory() as folder:
            path = generate_closeout(sheet, uplink, folder, 31.4, revision_number=0)
            text = Path(path).read_text()
        self.assertIn('R/A F-NO A-NO', text)
        self.assertNotIn('L/A ', text)
        self.assertNotIn('W/B ', text)
        self.assertNotIn('D/I ', text)

    def test_md88_closeout_prints_flap_specific_stab(self):
        sheet = self._sheet()
        sheet['Flaps'] = 11
        uplink = dict(self._uplink(), icaocode='MD83')
        with tempfile.TemporaryDirectory() as folder:
            path = generate_closeout(sheet, uplink, folder, 20.0, revision_number=0)
            text = Path(path).read_text()
        self.assertIn('STAB 4.4 ANU', text)


if __name__ == '__main__':
    unittest.main()
