"""Deployment preflight repairs omitted local dependencies and rejects bad boot."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('bundle_check', Path(__file__).resolve().parents[1] / 'scripts/check_deploy_bundle.py')
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)


class BundleChecks(unittest.TestCase):
    def test_missing_transitive_runtime_dependency_is_included_and_booted(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'source'; root.mkdir()
            stage = Path(directory) / 'bundle'; stage.mkdir()
            (stage / 'server.py').write_text('import runtime_support\napp = runtime_support.App()\n')
            (root / 'runtime_support.py').write_text('import nested_support\nclass App:\n def test_client(self): return self\n def get(self, path): return nested_support.Response()\n')
            (root / 'nested_support.py').write_text('class Response:\n status_code=200\n json={"version":"test"}\n')
            with patch.object(bundle, 'ROOT', root):
                bundle.prepare(stage)
            self.assertTrue((stage / 'nested_support.py').is_file())

    def test_stale_or_missing_timetable_aborts_before_boot(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'source'; root.mkdir()
            stage = Path(directory) / 'bundle'; stage.mkdir()
            (stage / 'server.py').write_text('')
            (root / 'NAC SMART ROUTES.xlsx').write_bytes(b'updated saved timetable')
            with patch.object(bundle,'ROOT',root), patch.object(bundle.subprocess,'run') as boot:
                for data in (None,b'older timetable'):
                    if data is not None:
                        (stage / 'NAC SMART ROUTES.xlsx').write_bytes(data)
                    with self.assertRaisesRegex(ValueError,'timetable is missing or stale'):
                        bundle.prepare(stage)
                    boot.assert_not_called()
                (stage / 'NAC SMART ROUTES.xlsx').write_bytes((root / 'NAC SMART ROUTES.xlsx').read_bytes())
                bundle.prepare(stage)
                boot.assert_called_once()
                (stage / 'data').mkdir()
                (stage / 'data' / 'NAC SMART ROUTES.xlsx').write_bytes(b'duplicate')
                with self.assertRaisesRegex(ValueError,'Duplicate timetable workbook'):
                    bundle.prepare(stage)
                self.assertEqual(boot.call_count,1)

    def test_cabin_runtime_assets_are_packaged_before_boot(self):
        with tempfile.TemporaryDirectory() as directory:
            root, stage = Path(directory) / 'source', Path(directory) / 'stage'
            root.mkdir(); stage.mkdir()
            (stage / 'server.py').write_text('')
            (stage / 'cabin_zone_report.py').write_text('')
            assets = ('assets/fonts/caveat/Caveat.ttf','assets/fonts/caveat/OFL.txt',
                      'assets/forms/cabin-zone-original.png',
                      'assets/operator-logos/EMY.png','assets/operator-logos/RBD.png')
            for relative in assets:
                source = root / relative
                source.parent.mkdir(parents=True,exist_ok=True)
                source.write_bytes(relative.encode())
            with patch.object(bundle,'ROOT',root), patch.object(bundle.subprocess,'run'):
                bundle.prepare(stage)
                for relative in assets:
                    self.assertEqual((stage / relative).read_bytes(),(root / relative).read_bytes())
                (root / assets[0]).unlink()
                with self.assertRaisesRegex(ValueError,'Missing cabin report asset'):
                    bundle.prepare(stage)

    def test_bad_boot_aborts_before_upload(self):
        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory)
            (stage / 'server.py').write_text('raise RuntimeError("broken package")\n')
            with patch.object(bundle, "ROOT", stage / "source"), self.assertRaises(subprocess.CalledProcessError):
                bundle.prepare(stage)


if __name__ == '__main__':
    unittest.main()
