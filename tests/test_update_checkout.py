"""Fast-Forward vor dem Check: bei Problemen Warnung, nie .env anfassen."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPDATE_SCRIPT = ROOT / "deploy" / "update-checkout.sh"
SECRET = "NTFY_TOPIC=super-secret-topic-value\n"


class UpdateCheckoutTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.gitconfig = base / "gitconfig"
        self.gitconfig.write_text(
            "[user]\n"
            "\tname = Test\n"
            "\temail = test@example.com\n"
            "[commit]\n"
            "\tgpgsign = false\n"
            "[tag]\n"
            "\tgpgsign = false\n",
            encoding="utf-8",
        )
        self.origin = base / "origin"
        self.clone = base / "clone"
        self.origin.mkdir()
        self.git(self.origin, "init", "--object-format=sha256", "-b", "main")
        (self.origin / ".gitignore").write_text(".env\n", encoding="utf-8")
        self.git(self.origin, "add", "--", ".gitignore")
        self.git(self.origin, "commit", "-m", "init")
        self.git(None, "clone", str(self.origin), str(self.clone))

    def env(self) -> dict[str, str]:
        env = os.environ.copy()
        for key in (
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_NAMESPACE",
            "GIT_PREFIX",
            "GIT_COMMON_DIR",
        ):
            env.pop(key, None)
        env.update(
            {
                "GIT_CONFIG_GLOBAL": str(self.gitconfig),
                "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_AUTHOR_NAME": "Test",
                "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test",
                "GIT_COMMITTER_EMAIL": "test@example.com",
                "GIT_TERMINAL_PROMPT": "0",
            }
        )
        return env

    def git(self, repo: Path | None, *args: str) -> subprocess.CompletedProcess[str]:
        command = ["git"]
        if repo is not None:
            command.extend(["-C", str(repo)])
        command.extend(args)
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            env=self.env(),
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        return result

    def commit(self, repo: Path, name: str, content: str, message: str) -> None:
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        self.git(repo, "add", "--", name)
        self.git(repo, "commit", "-m", message)

    def head(self, repo: Path) -> str:
        return self.git(repo, "rev-parse", "HEAD").stdout.strip()

    def run_update(self, repo: Path | None = None, env: dict[str, str] | None = None):
        return subprocess.run(
            ["bash", str(UPDATE_SCRIPT), str(repo or self.clone)],
            check=False,
            capture_output=True,
            text=True,
            env=env or self.env(),
        )

    def test_fast_forward_keeps_ignored_env(self):
        env_file = self.clone / ".env"
        env_file.write_text(SECRET, encoding="utf-8")
        inode = env_file.stat().st_ino
        self.commit(self.origin, "marker.txt", "v2\n", "v2")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("auf origin/main aktualisiert", result.stdout)
        self.assertNotIn("Warnung", result.stderr)
        self.assertEqual((self.clone / "marker.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertEqual(env_file.read_text(encoding="utf-8"), SECRET)
        self.assertEqual(env_file.stat().st_ino, inode)
        self.assertNotIn("super-secret-topic-value", result.stdout)
        self.assertNotIn("super-secret-topic-value", result.stderr)
        self.assertEqual(self.head(self.clone), self.head(self.origin))

    def test_local_modifications_skip_update(self):
        before = self.head(self.clone)
        self.commit(self.origin, "marker.txt", "v2\n", "v2")
        (self.clone / ".gitignore").write_text(".env\n# lokal\n", encoding="utf-8")
        self.git(self.clone, "remote", "set-url", "origin", str(self.tmp.name) + "/missing")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("lokale Änderungen an versionierten Dateien", result.stderr)
        self.assertNotIn("git fetch fehlgeschlagen", result.stderr)
        self.assertEqual(self.head(self.clone), before)
        self.assertFalse((self.clone / "marker.txt").exists())
        self.assertIn("# lokal", (self.clone / ".gitignore").read_text(encoding="utf-8"))

    def test_diverged_history_is_not_reset(self):
        self.commit(self.origin, "marker.txt", "origin\n", "origin side")
        self.commit(self.clone, "other.txt", "local\n", "local side")
        local_head = self.head(self.clone)
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kein Fast-Forward auf origin/main", result.stderr)
        self.assertEqual(self.head(self.clone), local_head)
        self.assertEqual((self.clone / "other.txt").read_text(encoding="utf-8"), "local\n")
        self.assertFalse((self.clone / "marker.txt").exists())

    def test_fetch_failure_keeps_checkout(self):
        before = self.head(self.clone)
        self.git(self.clone, "remote", "set-url", "origin", str(Path(self.tmp.name) / "missing-remote"))
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("git fetch fehlgeschlagen", result.stderr)
        self.assertEqual(self.head(self.clone), before)

    def test_already_contains_origin_keeps_local_commit(self):
        self.commit(self.clone, "local-only.txt", "x\n", "local only")
        local_head = self.head(self.clone)
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("origin/main ist bereits enthalten", result.stdout)
        self.assertNotIn("Warnung", result.stderr)
        self.assertEqual(self.head(self.clone), local_head)
        self.assertEqual((self.clone / "local-only.txt").read_text(encoding="utf-8"), "x\n")

    def test_tracked_env_in_head_skips_even_clean_fast_forward(self):
        (self.origin / ".env").write_text(SECRET, encoding="utf-8")
        self.git(self.origin, "add", "-f", "--", ".env")
        self.git(self.origin, "commit", "-m", "track env")
        tracked = Path(self.tmp.name) / "tracked"
        self.git(None, "clone", str(self.origin), str(tracked))
        self.commit(self.origin, "marker.txt", "v2\n", "v2")
        result = self.run_update(tracked)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(".env ist versioniert", result.stderr)
        self.assertEqual((tracked / ".env").read_text(encoding="utf-8"), SECRET)
        self.assertFalse((tracked / "marker.txt").exists())
        self.assertNotIn("super-secret-topic-value", result.stdout)
        self.assertNotIn("super-secret-topic-value", result.stderr)

    def test_incoming_env_is_not_written(self):
        env_file = self.clone / ".env"
        env_file.write_text(SECRET, encoding="utf-8")
        inode = env_file.stat().st_ino
        (self.origin / ".env").write_text("NTFY_TOPIC=from-origin\n", encoding="utf-8")
        self.git(self.origin, "add", "-f", "--", ".env")
        (self.origin / "marker.txt").write_text("v2\n", encoding="utf-8")
        self.git(self.origin, "add", "--", "marker.txt")
        self.git(self.origin, "commit", "-m", "add env and marker")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("origin/main enthält .env", result.stderr)
        self.assertEqual(env_file.read_text(encoding="utf-8"), SECRET)
        self.assertEqual(env_file.stat().st_ino, inode)
        self.assertFalse((self.clone / "marker.txt").exists())
        self.assertNotEqual(self.head(self.clone), self.head(self.origin))
        self.assertNotIn("super-secret-topic-value", result.stdout)
        self.assertNotIn("from-origin", result.stdout)
        self.assertNotIn("from-origin", result.stderr)

    def test_untracked_collision_is_kept(self):
        (self.clone / "marker.txt").write_text("local-untracked\n", encoding="utf-8")
        before = self.head(self.clone)
        self.commit(self.origin, "marker.txt", "from-origin\n", "add marker")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Warnung", result.stderr)
        self.assertEqual((self.clone / "marker.txt").read_text(encoding="utf-8"), "local-untracked\n")
        self.assertEqual(self.head(self.clone), before)

    def test_unrelated_untracked_file_survives_fast_forward(self):
        (self.clone / "notes.txt").write_text("behalten\n", encoding="utf-8")
        self.commit(self.origin, "marker.txt", "v2\n", "v2")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("auf origin/main aktualisiert", result.stdout)
        self.assertEqual((self.clone / "notes.txt").read_text(encoding="utf-8"), "behalten\n")
        self.assertEqual((self.clone / "marker.txt").read_text(encoding="utf-8"), "v2\n")

    def test_other_branch_is_left_alone(self):
        self.git(self.clone, "checkout", "-b", "feature")
        before = self.head(self.clone)
        self.commit(self.origin, "marker.txt", "v2\n", "v2")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("HEAD ist nicht main (feature)", result.stderr)
        self.assertEqual(self.head(self.clone), before)
        self.assertFalse((self.clone / "marker.txt").exists())

    def test_git_dir_and_work_tree_from_the_environment_are_ignored(self):
        decoy = Path(self.tmp.name) / "decoy"
        decoy.mkdir()
        decoy_env = decoy / ".env"
        decoy_env.write_text("NTFY_TOPIC=other-secret\n", encoding="utf-8")
        inode = decoy_env.stat().st_ino
        self.commit(self.origin, "marker.txt", "v2\n", "v2")
        env = self.env()
        env["GIT_DIR"] = str(self.clone / ".git")
        env["GIT_WORK_TREE"] = str(decoy)
        result = self.run_update(env=env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.clone / "marker.txt").read_text(encoding="utf-8"), "v2\n")
        self.assertFalse((decoy / "marker.txt").exists())
        self.assertEqual(decoy_env.read_text(encoding="utf-8"), "NTFY_TOPIC=other-secret\n")
        self.assertEqual(decoy_env.stat().st_ino, inode)
        self.assertNotIn("other-secret", result.stdout)
        self.assertNotIn("other-secret", result.stderr)

    def test_missing_directory_and_non_repo_warn(self):
        missing = self.run_update(Path(self.tmp.name) / "missing")
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertIn("Repo-Verzeichnis nicht erreichbar", missing.stderr)

        empty = Path(self.tmp.name) / "empty"
        empty.mkdir()
        not_repo = self.run_update(empty)
        self.assertEqual(not_repo.returncode, 0, not_repo.stderr)
        self.assertIn("kein Git-Checkout", not_repo.stderr)

    def test_usage_rejects_extra_arguments(self):
        result = subprocess.run(
            ["bash", str(UPDATE_SCRIPT), "one", "two"],
            check=False,
            capture_output=True,
            text=True,
            env=self.env(),
        )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn("Nutzung:", result.stderr)

    def test_rewritten_upstream_is_not_force_checked_out(self):
        before = self.head(self.clone)
        self.git(self.origin, "commit", "--amend", "-m", "rewritten")
        result = self.run_update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("kein Fast-Forward auf origin/main", result.stderr)
        self.assertEqual(self.head(self.clone), before)

    def test_old_repository_name_is_gone(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("https://github.com/BassT/schwarzwald-inversion.git", readme)
        self.assertIn("~/schwarzwald-inversion", readme)
        offenders = []
        here = Path(__file__).resolve()
        for path in ROOT.rglob("*"):
            if not path.is_file():
                continue
            if any(part in {".git", "__pycache__"} for part in path.parts):
                continue
            if path.resolve() == here:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            if "BassT-schwarzwald-inversion" in text:
                offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [])
