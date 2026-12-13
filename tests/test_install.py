"""Der Installer bleibt im Dry-run ohne systemd lauffähig und ersetzt die Pfade."""

from __future__ import annotations

import os
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPDATE_SCRIPT = ROOT / "deploy" / "update-checkout.sh"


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
        self.assertIn(f"ExecStartPre=-{ROOT}/deploy/update-checkout.sh\n", output)
        self.assertNotIn("ExecStartPre=- ", output)
        self.assertIn(f"EnvironmentFile={ROOT}/.env", output)
        self.assertNotIn("git reset", output)
        self.assertNotIn("--hard", output)

    def test_update_script_is_executable_and_not_destructive(self):
        script = UPDATE_SCRIPT.read_text(encoding="utf-8")
        self.assertTrue(script.startswith("#!/usr/bin/env bash\n"))
        self.assertIn("merge --ff-only", script)
        self.assertIn("cat-file -e", script)
        self.assertIn("ls-files --error-unmatch -- .env", script)
        self.assertNotIn("git reset", script)
        self.assertNotIn("git clean", script)
        self.assertNotIn("git checkout", script)
        self.assertNotIn("git restore", script)
        self.assertNotIn("git stash", script)
        self.assertNotIn("git push", script)
        self.assertNotIn("git rebase", script)
        self.assertNotIn("git commit", script)
        self.assertNotIn("git show", script)
        self.assertNotIn("git rm", script)
        self.assertNotIn("--hard", script)
        self.assertNotIn("chmod", script)
        self.assertNotIn("source ", script)
        self.assertTrue(os.access(UPDATE_SCRIPT, os.X_OK))
        syntax = subprocess.run(
            ["bash", "-n", str(UPDATE_SCRIPT)],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(syntax.returncode, 0, syntax.stderr)
