"""Testes do script de release automática (tools/release.py)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "tools"))

import release  # noqa: E402


class TestReleaseHelpers(unittest.TestCase):
    def test_parse_version_aceita_tres_ou_duas_partes(self):
        self.assertEqual(release.parse_version("1.2.3"), (1, 2, 3))
        self.assertEqual(release.parse_version("v1.2"), (1, 2, 0))
        with self.assertRaises(release.ReleaseError):
            release.parse_version("um.dois")

    def test_bump_version(self):
        self.assertEqual(release.bump_version("1.0.0", "patch"), "1.0.1")
        self.assertEqual(release.bump_version("1.0.0", "minor"), "1.1.0")
        self.assertEqual(release.bump_version("1.0.0", "major"), "2.0.0")
        self.assertEqual(release.bump_version("1.2.3", "keep"), "1.2.3")
        with self.assertRaises(release.ReleaseError):
            release.bump_version("1.0.0", "invalido")

    def test_set_version_in_text_preserva_resto(self):
        text = 'APP_TITLE = "Media Release Manager"\nAPP_VERSION = "1.0.0"\nX = 1\n'
        updated = release.set_version_in_text(text, "1.2.3")
        self.assertIn('APP_VERSION = "1.2.3"', updated)
        self.assertIn('APP_TITLE = "Media Release Manager"', updated)
        self.assertIn("X = 1", updated)
        self.assertEqual(release.read_version(updated), "1.2.3")

    def test_read_version_arquivo_real(self):
        version = release.read_version()
        release.parse_version(version)  # não lança

    def test_dry_run_nao_altera_arquivos(self):
        with mock.patch("builtins.print"), \
             mock.patch.object(release, "read_version", return_value="1.0.0"), \
             mock.patch.object(release, "ensure_clean_worktree") as clean, \
             mock.patch.object(release, "tag_exists", return_value=False):
            tag = release.release(kind="patch", dry_run=True, run_test=False)
        self.assertEqual(tag, "v1.0.1")
        clean.assert_not_called()

    def test_testes_rodam_depois_do_bump_e_falha_faz_rollback(self):
        original = 'APP_VERSION = "1.0.0"\n'
        with mock.patch("builtins.print"), \
             mock.patch.object(release, "read_version", return_value="1.0.0"), \
             mock.patch.object(release, "ensure_clean_worktree"), \
             mock.patch.object(release, "tag_exists", return_value=False), \
             mock.patch.object(release, "HELPERS", Path("/tmp/helpers.py")), \
             mock.patch.object(release.Path, "read_text", return_value=original), \
             mock.patch.object(release.Path, "write_text") as write_mock, \
             mock.patch.object(release, "run_tests", side_effect=release.ReleaseError("falhou")), \
             mock.patch.object(release, "_run") as run_mock:
            with self.assertRaises(release.ReleaseError):
                release.release(kind="patch")
        # primeiro grava a versão nova e depois restaura o conteúdo original
        self.assertEqual(write_mock.call_args_list[0][0][0], 'APP_VERSION = "1.0.1"\n')
        self.assertEqual(write_mock.call_args_list[-1][0][0], original)
        run_mock.assert_not_called()

    def test_tag_existente_falha(self):
        with mock.patch("builtins.print"), \
             mock.patch.object(release, "ensure_clean_worktree"), \
             mock.patch.object(release, "tag_exists", return_value=True):
            with self.assertRaises(release.ReleaseError):
                release.release(kind="patch", run_test=False)

    def test_release_fluxo_completo_com_mocks(self):
        fake_helpers = Path("/tmp/helpers.py")
        with mock.patch("builtins.print"), \
             mock.patch.object(release, "read_version", return_value="1.0.0"), \
             mock.patch.object(release, "ensure_clean_worktree"), \
             mock.patch.object(release, "tag_exists", return_value=False), \
             mock.patch.object(release, "HELPERS", fake_helpers), \
             mock.patch.object(release.Path, "read_text", return_value='APP_VERSION = "1.0.0"\n'), \
             mock.patch.object(release.Path, "write_text") as write_mock, \
             mock.patch.object(release, "_run") as run_mock:
            tag = release.release(kind="minor", run_test=False)
        self.assertEqual(tag, "v1.1.0")
        write_mock.assert_called_once()
        written = write_mock.call_args[0][0]
        self.assertIn('APP_VERSION = "1.1.0"', written)
        cmds = [c.args[0] for c in run_mock.call_args_list]
        self.assertIn(["git", "add", str(fake_helpers)], cmds)
        self.assertTrue(any("commit" in c for c in cmds))
        self.assertTrue(any("tag" in c and "v1.1.0" in c for c in cmds))
        self.assertTrue(any("push" in c for c in cmds))


if __name__ == "__main__":
    unittest.main(verbosity=2)
