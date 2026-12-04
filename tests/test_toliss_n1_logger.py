import csv
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(shutil.which('lua'), 'Lua is needed for the FlyWithLua mock')
class TolissLoggerTests(unittest.TestCase):
    def test_capture_arrays_stability_discovery_and_aircraft_change(self):
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run(['lua', str(ROOT / 'tests/lua/test_toliss_n1_logger.lua'),
                            str(ROOT / 'scripts/flywithlua/Toliss_N1_Logger.lua'), temp],
                           check=True, capture_output=True, text=True)
            files = sorted(Path(temp).glob('Toliss_N1_*.csv'))
            self.assertEqual(len(files), 2)
            rows = []
            for file in files:
                with file.open(newline='') as stream:
                    rows.extend(csv.DictReader(stream))
            self.assertEqual(len(rows), 8)
            self.assertEqual(sum(r['capture_kind'] == 'auto' for r in rows), 2)
            first = rows[0]
            self.assertEqual(first['aircraft_file'], 'ToLiss,"A319".acf')
            self.assertEqual(first['stability'], 'unsettled')
            self.assertEqual(first['rating_n1'], '93.200000;93.400000')
            self.assertEqual(first['engine_antiice_core_raw'], '1.000000;0.000000')
            self.assertAlmostEqual(float(first['pressure_altitude_ft']), 0)
            self.assertEqual(first['oat_c'], '20.000000')
            self.assertEqual(first['verified_limit_n1'], '')
            verified = next(r for r in rows if r['verified_limit_n1'])
            self.assertEqual(verified['verified_limit_n1'], '93.400000')
            fallback = next(r for r in rows if r['capture_kind'] == 'diagnostic')
            self.assertEqual(fallback['oat_c'], '21.000000')
            self.assertTrue(fallback['oat_source'].endswith('temperature_ambient_c'))
            self.assertTrue(any(r['flex_performance'] == '60.000000' for r in rows))
            changed = next(r for r in rows if r['aircraft_file'] == 'OtherAircraft.acf')
            self.assertEqual(changed['engine_label'], 'UNCONFIRMED')
            self.assertEqual(changed['verified_limit_ref'], '')
            changed_flex = [r for r in rows if r['flex_airbus'] == '60.000000']
            self.assertEqual(changed_flex[0]['stability'], 'unsettled')


if __name__ == '__main__':
    unittest.main()
