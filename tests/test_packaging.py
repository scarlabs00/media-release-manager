"""Testes de empacotamento (PyInstaller), ícone e coerência de configurações."""
from __future__ import annotations

import ast
import json
import sqlite3
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from database.database import Database  # noqa: E402
from utils import helpers  # noqa: E402


class TestPackaging(unittest.TestCase):
    def test_spec_inclui_config_recursos_e_modo_janela(self):
        spec = (PROJECT_ROOT / "MediaReleaseManager.spec").read_text(encoding="utf-8")
        self.assertIn("config", spec)
        self.assertIn("defaults.json", spec)
        self.assertIn("resources", spec)
        self.assertIn("customtkinter", spec)
        self.assertIn("console=False", spec)
        self.assertIn("MediaReleaseManager", spec)

    def test_scripts_de_build_existem(self):
        build = (PROJECT_ROOT / "empacotar.bat").read_text(encoding="utf-8")
        self.assertIn("MediaReleaseManager.spec", build)
        self.assertIn("PyInstaller", build)
        self.assertIn("unittest discover", build)
        self.assertTrue((PROJECT_ROOT / "executar.bat").is_file())
        self.assertTrue((PROJECT_ROOT / "testar.bat").is_file())

    def test_icone_valido(self):
        icon = PROJECT_ROOT / "resources" / "icons" / "app.ico"
        self.assertTrue(icon.is_file(), "rode python tools/gerar_icone.py")
        data = icon.read_bytes()
        reserved, kind, count = struct.unpack("<HHH", data[:6])
        self.assertEqual((reserved, kind), (0, 1))
        self.assertGreaterEqual(count, 4)
        # primeira entrada aponta para um PNG (assinatura \x89PNG) dentro do arquivo
        _, _, _, _, _, _, size, offset = struct.unpack("<BBBBHHII", data[6:22])
        self.assertGreater(size, 0)
        self.assertEqual(data[offset:offset + 8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[offset + size:offset + size + 8], b"\x89PNG\r\n\x1a\n")

    def test_project_root_frozen_usa_meipass(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(sys, "frozen", True, create=True), \
                 mock.patch.object(sys, "_MEIPASS", tmp, create=True):
                self.assertEqual(helpers.project_root(), Path(tmp))
        self.assertEqual(helpers.project_root(), PROJECT_ROOT)


class TestSettingsKeys(unittest.TestCase):
    """Toda chave editável na página Configurações precisa existir em defaults.json."""

    def test_fields_existem_em_defaults(self):
        defaults = json.loads((PROJECT_ROOT / "config" / "defaults.json").read_text(encoding="utf-8"))
        tree = ast.parse((PROJECT_ROOT / "interface" / "settings.py").read_text(encoding="utf-8"))
        fields: list[str] = []
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "FIELDS" for t in node.targets
            ):
                for elt in node.value.elts:  # type: ignore[union-attr]
                    fields.append(elt.elts[0].value)  # type: ignore[union-attr,index]
        self.assertGreater(len(fields), 10)
        unknown = [key for key in fields if key not in defaults]
        self.assertEqual(unknown, [], f"Chaves sem padrão em defaults.json: {unknown}")
        self.assertIn("torrent_output_dir", fields)
        self.assertNotIn("torrents_dir", fields)
        self.assertIn("folder_template", fields)


class TestRenomeacao(unittest.TestCase):
    def test_nome_e_titulo(self):
        self.assertEqual(helpers.APP_NAME, "MediaReleaseManager")
        self.assertEqual(helpers.APP_TITLE, "Media Release Manager")
        app_source = (PROJECT_ROOT / "interface" / "app.py").read_text(encoding="utf-8")
        self.assertNotIn("Media Season", app_source)
        self.assertIn("APP_TITLE", app_source)

    def test_torrent_serie_usa_nome_da_pasta(self):
        src = (PROJECT_ROOT / "interface" / "torrent.py").read_text(encoding="utf-8")
        self.assertNotIn("Sugerir da temporada", src)
        self.assertNotIn("_suggest_name", src)
        self.assertIn("_effective_name", src)


class TestDatabaseFechamento(unittest.TestCase):
    def test_conexoes_sao_fechadas(self):
        opened: list[sqlite3.Connection] = []
        real_connect = sqlite3.connect

        def tracking_connect(*args, **kwargs):
            conn = real_connect(*args, **kwargs)
            opened.append(conn)
            return conn

        with tempfile.TemporaryDirectory() as tmp:
            db_file = Path(tmp) / "history.db"
            with mock.patch("database.database.sqlite3.connect", side_effect=tracking_connect):
                db = Database(db_file)
                entry_id = db.add_history("rename", "ok", series="Serie", season=1, episode_count=3)
                self.assertEqual(db.get_history(entry_id)["series"], "Serie")
                self.assertTrue(db.list_history())
                db.clear_history()
                self.assertEqual(db.list_history(), [])

            self.assertTrue(opened)
            for conn in opened:
                with self.assertRaises(sqlite3.ProgrammingError):
                    conn.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main(verbosity=2)
