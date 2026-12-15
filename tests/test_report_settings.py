"""Testes de relatórios, configurações e redação de dados sensíveis."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.report_generator import export_report  # noqa: E402
from utils.logger import redact  # noqa: E402

SAMPLE = [{
    "id": 1, "created_at": "2026-01-01T10:00:00", "series": "Serie", "season": 1,
    "folder": r"C:\Series\Serie S01", "episode_count": 3, "action": "rename", "status": "ok",
    "torrent_name": "Serie.S01.720p.torrent", "details": "{}", "errors": "[]",
}]


class TestReport(unittest.TestCase):
    def test_export_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            for fmt in ("txt", "csv", "json"):
                with self.subTest(fmt=fmt):
                    path = export_report(SAMPLE, Path(tmp) / f"rel.{fmt}")
                    self.assertTrue(path.is_file())
                    content = path.read_text(encoding="utf-8-sig")
                    self.assertIn("Serie", content)

    def test_invalid_format(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                export_report(SAMPLE, Path(tmp) / "rel.xml")

    def test_redact_passkey(self):
        text = "announce=https://tracker.example/announce?passkey=abc12345 pkey passkey=xyz999"
        redacted = redact(text)
        self.assertNotIn("abc12345", redacted)
        self.assertNotIn("xyz999", redacted)
        self.assertIn("***", redacted)

    def test_export_redacts_tracker(self):
        row = dict(SAMPLE[0], folder="https://tracker.example/announce?passkey=SECRET123")
        with tempfile.TemporaryDirectory() as tmp:
            path = export_report([row], Path(tmp) / "rel.json")
            self.assertNotIn("SECRET123", path.read_text(encoding="utf-8"))


class TestSettings(unittest.TestCase):
    def test_defaults_and_atomic_save(self):
        from config.settings import Settings
        with tempfile.TemporaryDirectory() as tmp:
            user_file = Path(tmp) / "settings.json"
            with mock.patch("config.settings.user_settings_path", return_value=user_file):
                s = Settings()
                self.assertEqual(s.get("screenshot_count"), 6)
                self.assertTrue(s.get("torrent_private"))
                s.set("screenshot_count", 12)
                s.save()
                saved = json.loads(user_file.read_text(encoding="utf-8"))
                self.assertEqual(saved, {"screenshot_count": 12})  # só overrides
                s2 = Settings()
                self.assertEqual(s2.get("screenshot_count"), 12)
                self.assertEqual(s2.get("piece_length"), 4194304)
                s2.reset()
                self.assertEqual(s2.get("screenshot_count"), 6)


if __name__ == "__main__":
    unittest.main(verbosity=2)
