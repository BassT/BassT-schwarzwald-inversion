"""Der Installer bleibt im Dry-run ohne systemd lauffähig und ersetzt die Pfade."""

from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InstallScriptTests(unittest.TestCase):
    def test_dry_run_renders_units(self):
        result = subprocess.run(
            ["bash", str(ROOT / "deploy" / "install-systemd.sh"), "--dry-run"],
            check=False,
            capture_output=True,
            text=True,
            cwd=ROOT,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        output = result.stdout
        self.assertIn(str(ROOT), output)
        self.assertNotIn("@REPO_ROOT@", output)
        self.assertNotIn("@PYTHON@", output)
        self.assertIn("schwarzwald-inversion.service", output)
        self.assertIn("07:00:00 Europe/Berlin", output)
        self.assertIn("18:00:00 Europe/Berlin", output)
        self.assertIn("Persistent=true", output)
        self.assertIn("python3", output)
