"""Check version identity without importing the app or touching its database."""
import ast
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


class VersionTests(unittest.TestCase):
    def test_version_sources(self):
        tree = ast.parse((ROOT / "server.py").read_text())
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_resolve_app_version")
        with tempfile.TemporaryDirectory() as directory:
            namespace = {"os": os, "re": re, "__file__": str(Path(directory) / "server.py")}
            exec(compile(ast.Module(body=[function], type_ignores=[]), "server.py", "exec"), namespace)
            resolve = namespace["_resolve_app_version"]
            with patch.dict(os.environ, {"RAILWAY_GIT_COMMIT_SHA": "a" * 40}):
                self.assertEqual(resolve(), "aaaaaaa")
            with patch.dict(os.environ, {"RAILWAY_GIT_COMMIT_SHA": ""}):
                with patch("subprocess.check_output", return_value=b"bbbbbbb123\n"):
                    self.assertEqual(resolve(), "bbbbbbb")
                with patch("subprocess.check_output", side_effect=OSError):
                    self.assertEqual(resolve(), "dev")
                    revision = Path(directory) / ".build-revision"
                    revision.write_text("$Format:%H$\n")
                    self.assertEqual(resolve(), "dev")
                    revision.write_text("c" * 40 + "\n")
                    self.assertEqual(resolve(), "ccccccc")


if __name__ == "__main__":
    unittest.main()
