"""Offline tests for the combined rating logger and sweep."""
import pathlib
import shutil
import subprocess
import tempfile
import unittest


class TolissRatingTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("lua"), "Lua interpreter not installed")
    def test_merged_logger(self):
        with tempfile.TemporaryDirectory(prefix="toliss-rating-") as output:
            run = subprocess.run(
                [shutil.which("lua"), "tests/lua/test_toliss_rating_logger.lua", output + "/"],
                cwd=pathlib.Path(__file__).resolve().parents[1],
                capture_output=True, text=True,
            )
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
