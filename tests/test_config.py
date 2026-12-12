"""`.env` überschreibt keine schon gesetzten Variablen."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from schwarzwald_inversion.config import ConfigError, load_dotenv, parse_threshold, resolve_state_file


class ConfigTests(unittest.TestCase):
    def test_dotenv_skips_comments_quotes_and_existing_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / ".env"
            path.write_text(
                "\n".join(
                    [
                        "# Kommentar",
                        "export NTFY_TOPIC=\"from-file\"",
                        "NTFY_SERVER='https://example.test'",
                        "NTFY_TOKEN=",
                        "INVERSION_THRESHOLD=70",
                        "ohne-gleichheitszeichen",
                        "",
                    ]
                ),
                encoding="utf-8",
            )
            environ = {"NTFY_TOPIC": "already"}
            load_dotenv(path, environ)
            self.assertEqual(environ["NTFY_TOPIC"], "already")
            self.assertEqual(environ["NTFY_SERVER"], "https://example.test")
            self.assertEqual(environ["NTFY_TOKEN"], "")
            self.assertEqual(environ["INVERSION_THRESHOLD"], "70")
            load_dotenv(Path(tmp) / "missing.env", environ)

    def test_threshold_and_state_file(self):
        self.assertEqual(parse_threshold(None), 65)
        self.assertEqual(parse_threshold("  70 "), 70)
        with self.assertRaises(ConfigError):
            parse_threshold("hoch")
        with self.assertRaises(ConfigError):
            parse_threshold("140")
        path = resolve_state_file("", {"XDG_STATE_HOME": "/tmp/xdg"})
        self.assertEqual(path, Path("/tmp/xdg/schwarzwald-inversion/state.json"))
        self.assertEqual(resolve_state_file(" ~/state.json ", {}), Path("~/state.json").expanduser())
