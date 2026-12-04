"""Offline mocked-simulator sweep regression."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


class TolissSweepTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("lua"), "Lua interpreter not installed")
    def test_sweep(self):
        with tempfile.TemporaryDirectory(prefix="toliss-sweep-") as output:
            result = subprocess.run(
                [shutil.which("lua"), "tests/lua/test_toliss_n1_sweep.lua", output + "/"],
                cwd=pathlib.Path(__file__).resolve().parents[1],
                capture_output=True, text=True,
            )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS:", result.stdout)
